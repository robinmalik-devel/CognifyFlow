"""The list of runs shown to users."""

from collections.abc import Iterator
from contextlib import contextmanager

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


@contextmanager
def lock(run_id: str) -> Iterator[bool]:
    """Held while a server executes a run. Gives False if another server has it.

    PostgreSQL ties the lock to this connection. If the server crashes, the
    connection closes and the lock is gone, so it can never be left behind.
    """
    with connect() as connection:
        # Notice within about a minute if the server vanished from the network.
        connection.execute("SET tcp_keepalives_idle = 30")
        connection.execute("SET tcp_keepalives_interval = 10")
        connection.execute("SET tcp_keepalives_count = 3")
        row = connection.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked", (run_id,)
        ).fetchone()
        connection.commit()  # keeps the lock, but not an open transaction
        yield row["locked"]


def find_quiet() -> list[dict]:
    """Runs that say "processing" but have not changed for a minute."""
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM runs WHERE status = 'processing'"
            " AND updated_at < now() - interval '1 minute'"
        ).fetchall()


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
