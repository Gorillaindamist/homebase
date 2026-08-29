"""Application configuration.

Values are read from environment variables (optionally via a `.env` file in
the project root) with sensible development defaults, so the app runs with
zero configuration.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

# Real environment variables always win (override=False).
load_dotenv(BASE_DIR / ".env", override=False)


def _env_bool(name: str) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "on"}


PORT = int(os.getenv("PORT", "8080"))
# 0.0.0.0 by default so other devices on the local network can reach the
# board (e.g. http://<host-ip>:8080); set HOST=127.0.0.1 for local-only.
HOST = os.getenv("HOST", "0.0.0.0")
DEBUG = _env_bool("DEBUG")
DATABASE_PATH = Path(os.getenv("DATABASE_PATH") or BASE_DIR / "data" / "kanban.db")

# Field limits shared by the API layer and the repository.
TITLE_MAX_LENGTH = 200
DESCRIPTION_MAX_LENGTH = 5000
CATEGORY_MAX_LENGTH = 50
PRIORITIES = ("low", "medium", "high")
