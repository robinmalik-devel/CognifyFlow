import os
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from app.config import require_env

DB = Path(__file__).parent.parent / "db"


@pytest.fixture(scope="session")
def test_database():
    """A temporary database, so tests never touch the development data."""
    name = f"document_intelligence_test_{os.getpid()}"
    try:
        [development_url] = require_env("DATABASE_URL")
        server = psycopg.connect(development_url, autocommit=True, connect_timeout=2)
    except (RuntimeError, psycopg.OperationalError) as error:
        pytest.skip(f"PostgreSQL not available: {error}")

    with server:
        server.execute(f"CREATE DATABASE {name}")
        try:
            yield make_conninfo(development_url, dbname=name)
        finally:
            server.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def fresh_database(test_database, monkeypatch):
    """Point the app at the test database, reset to the sample invoices."""
    monkeypatch.setenv("DATABASE_URL", test_database)
    with psycopg.connect(test_database) as connection:
        connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        for script in [*sorted(DB.glob("0*.sql")), DB / "seed.sql"]:
            connection.execute(script.read_text())
