"""The list of runs shown to users."""

from app.audit import write_deletion
from app.database import connect


def create(run_id: str, file_name: str, document_path: str, user_request: str) -> None:
    with connect() as connection:
        connection.execute(
            "INSERT INTO runs (id, file_name, document_path, user_request)"
            " VALUES (%s, %s, %s, %s)",
            (run_id, file_name, document_path, user_request),
        )


def get(run_id: str) -> dict | None:
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM runs WHERE id = %s", (run_id,)
        ).fetchone()


def find(status: str | None, limit: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM runs WHERE %(status)s::text IS NULL OR status = %(status)s"
            " ORDER BY created_at DESC LIMIT %(limit)s",
            {"status": status, "limit": limit},
        ).fetchall()


def claim(run_id: str, expected_status: str) -> bool:
    """Take a run for processing. Only one of several simultaneous callers can."""
    with connect() as connection:
        result = connection.execute(
            "UPDATE runs SET status = 'processing', updated_at = now()"
            " WHERE id = %s AND status = %s",
            (run_id, expected_status),
        )
        return result.rowcount == 1


def set_status(run_id: str, status: str) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE runs SET status = %s, updated_at = now() WHERE id = %s",
            (status, run_id),
        )


def delete(run: dict, user_id: str, user_name: str) -> None:
    with connect() as connection:
        connection.execute("DELETE FROM runs WHERE id = %s", (run["id"],))
        write_deletion(connection, run, user_id, user_name)
