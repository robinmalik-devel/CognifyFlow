"""Bring the database up to date. Run once per deployment, before the API starts.

    python -m app.migrate                  (tables only)
    python -m app.migrate --sample-data    (plus the sample invoices)
"""

import sys
from pathlib import Path

from langgraph.checkpoint.postgres import PostgresSaver

from app import documents
from app.config import require_env
from app.database import connect

SCRIPTS = Path(__file__).parent.parent / "db"


def migrate(sample_data: bool = False) -> None:
    with connect() as connection:
        # If two deployments overlap, the second waits here for the first.
        connection.execute("SELECT pg_advisory_xact_lock(1)")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations"
            " (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        rows = connection.execute("SELECT name FROM schema_migrations").fetchall()
        applied = {row["name"] for row in rows}
        for script in sorted(SCRIPTS.glob("0*.sql")):
            if script.name not in applied:
                connection.execute(script.read_text())
                connection.execute(
                    "INSERT INTO schema_migrations (name) VALUES (%s)", (script.name,)
                )
        if sample_data:
            connection.execute((SCRIPTS / "seed.sql").read_text())

    with PostgresSaver.from_conn_string(*require_env("DATABASE_URL")) as checkpointer:
        checkpointer.setup()  # LangGraph's own tables


if __name__ == "__main__":
    migrate(sample_data="--sample-data" in sys.argv[1:])
    documents.create_local_container()
    print("Database is up to date")
