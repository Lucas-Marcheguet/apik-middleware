import os
import sys
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from pydantic import ValidationError

from config.settings import Settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
ENCRYPTION_KEY_VAR = "APP_ENCRYPTION_KEY"


def _load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        sys.exit(f"[cli] invalid configuration (.env / APP_* variables):\n{exc}")


def _generate_encryption_key() -> None:
    """Create a Fernet key, append it to .env and export it to this process.

    The env export makes it visible to the uvicorn reload subprocess as well.
    """
    key = Fernet.generate_key().decode()
    # Create .env readable by the owner only if it does not exist yet.
    fd = os.open(ENV_FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as env_file:
        if ENV_FILE.stat().st_size and not ENV_FILE.read_bytes().endswith(b"\n"):
            env_file.write("\n")
        env_file.write(f"{ENCRYPTION_KEY_VAR}={key}\n")
    os.environ[ENCRYPTION_KEY_VAR] = key
    print(
        f"[cli] {ENCRYPTION_KEY_VAR} was missing: generated a new key in {ENV_FILE}.\n"
        f"[cli] Back it up: losing it makes encrypted data unreadable.",
        file=sys.stderr,
    )


def _ensure_encryption_key(settings: Settings, generate: bool) -> Settings:
    if settings.encryption_key is not None:
        return settings
    if not generate:
        # Production: a key generated here would live in an ephemeral .env and
        # be replaced at the next restart -> encrypted data lost. Fail instead.
        sys.exit(
            f"[cli] {ENCRYPTION_KEY_VAR} is not set. Provide it (env var or Docker "
            f"secret). Generate one with:\n"
            f'  python -c "from cryptography.fernet import Fernet; '
            f'print(Fernet.generate_key().decode())"'
        )
    _generate_encryption_key()
    return _load_settings()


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
    _ensure_encryption_key(_load_settings(), generate=True)
    _run_migrations()

    uvicorn.run(
        "main:app",
        host="127.0.0.1",
        port=8000,
        reload=True,
        reload_dirs=[str(PROJECT_ROOT / "src")],
        log_level="info",
        # The app logs every request itself (main.py): uvicorn's access log would
        # print each request a second time.
        access_log=False,
        use_colors=True,
    )


def start():
    _ensure_encryption_key(_load_settings(), generate=False)
    _run_migrations()
    uvicorn.run("main:app", host="0.0.0.0", port=8000, workers=4, access_log=False)
