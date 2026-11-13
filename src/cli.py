import os
import sys
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from pydantic import ValidationError

from config.settings import Settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        sys.exit(f"[cli] invalid configuration (.env / APP_* variables):\n{exc}")


def _run_migrations():
    """Apply pending Alembic migrations (equivalent to `alembic upgrade head`).

    Runs once in the parent process, before uvicorn spawns reload/worker processes.
    """
    config = Config(
        file_=str(PROJECT_ROOT / "alembic.ini"),
        toml_file=str(PROJECT_ROOT / "pyproject.toml"),
    )
    command.upgrade(config, "head")


def dev():
    """Local development: Postgres container + API with auto-reload."""
    # Inherited by the uvicorn reload subprocess, so main.py's Settings() sees it too.
    os.environ["APP_ENV"] = "dev"
    _load_settings()
    _run_migrations()

    uvicorn.run(
        "main:app",
        host="127.0.0.1",
        port=8000,
        reload=True,
        reload_dirs=[str(PROJECT_ROOT / "src")],
        log_level="debug",
        use_colors=True,
    )


def start():
    _load_settings()
    _run_migrations()
    uvicorn.run("main:app", host="0.0.0.0", port=8000, workers=4)
