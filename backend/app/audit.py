"""The business audit log: who did what, when, and with what result."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from uuid import uuid4

from langgraph.config import get_config
from langgraph.errors import GraphInterrupt
from psycopg.types.json import Jsonb

from app.database import connect
from app.state import InvoiceState

logger = logging.getLogger(__name__)

# An allowlist, so a sensitive field added to the state later stays out of this
# permanent log until someone deliberately adds it here.
AUDITED_FIELDS = {
    "document_path",
    "document_type",
    "extracted_data",
    "extraction_errors",
    "extraction_attempts",
    "database_record",
    "discrepancies",
    "review",
    "approval_status",
}

INSERT = """
    INSERT INTO audit_log
        (thread_id, execution_id, node_name, status, input_data, output_data,
         error_message, started_at, completed_at)
    VALUES
        (%(thread_id)s, %(execution_id)s, %(node_name)s, %(status)s, %(input_data)s,
         %(output_data)s, %(error_message)s, %(started_at)s, now())
"""


def audited(node_name: str, node: Callable[[InvoiceState], dict]):
    """Wrap a node so that every attempt at running it is logged."""

    def run_node(state: InvoiceState) -> dict:
        ids = get_config()["configurable"]
        entry = {
            "thread_id": ids["thread_id"],
            "execution_id": ids["execution_id"],
            "node_name": node_name,
            "input_data": _sanitise(state),
            "output_data": None,
            "error_message": None,
            "started_at": datetime.now(UTC),
        }
        try:
            output = node(state)
        except GraphInterrupt:  # how interrupt() pauses; not a failure
            write(entry | {"status": "paused"})
            raise
        except Exception as error:
            message = f"{type(error).__name__}: {error}"[:500]
            try:
                write(entry | {"status": "failed", "error_message": message})
            except Exception:
                # Do not let this hide the original error.
                logger.exception("Could not write the audit log")
            raise
        # If this write fails the step fails too: nothing proceeds unrecorded.
        write(entry | {"status": "success", "output_data": _sanitise(output)})
        return output

    return run_node


def write(entry: dict) -> None:
    with connect() as connection:
        connection.execute(INSERT, entry)


def write_deletion(connection, run: dict, user_id: str, user_name: str) -> None:
    """Uses the caller's connection, so that deleting and logging happen in one
    transaction: a run can never disappear without a record of who removed it."""
    connection.execute(
        INSERT,
        {
            "thread_id": str(run["id"]),
            "execution_id": uuid4(),
            "node_name": "delete_run",
            "status": "success",
            "input_data": Jsonb({"file_name": run["file_name"], "status": run["status"]}),
            "output_data": Jsonb({"deleted_by": user_name, "deleted_by_id": user_id}),
            "error_message": None,
            "started_at": datetime.now(UTC),
        },
    )


def history(thread_id: str) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM audit_log WHERE thread_id = %s ORDER BY id", (thread_id,)
        ).fetchall()


def _sanitise(values: dict) -> Jsonb:
    kept = {key: value for key, value in values.items() if key in AUDITED_FIELDS}
    # default=str: JSON has no Decimal or date.
    return Jsonb(kept, dumps=partial(json.dumps, default=str))
