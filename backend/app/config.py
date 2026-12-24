"""Reads settings from the environment, or from backend/.env in development."""

import os

from dotenv import load_dotenv

load_dotenv()


def require_env(*names: str) -> list[str]:
    """Return the values, or fail with one message naming everything missing."""
    missing = [name for name in names if not os.getenv(name)]
    if missing:
        raise RuntimeError(f"Missing in backend/.env: {', '.join(missing)}")
    return [os.environ[name] for name in names]
