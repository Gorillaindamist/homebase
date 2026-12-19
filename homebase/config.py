"""Application configuration.

Values are read from environment variables (optionally via a `.env` file in
the project root) with sensible development defaults, so the app runs with
zero configuration.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# The repo folder, which holds .env, data/ and update/ (/app in Docker).
BASE_DIR = Path(__file__).resolve().parent.parent

# Real environment variables always win (override=False).
load_dotenv(BASE_DIR / ".env", override=False)


def _env_bool(name: str) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "on"}


PORT = int(os.getenv("PORT", "8080"))
# Listen on all interfaces by default; use 127.0.0.1 for local-only access.
HOST = os.getenv("HOST", "0.0.0.0")
DEBUG = _env_bool("DEBUG")
SECRET_KEY = os.getenv("SECRET_KEY", "")
DATABASE_PATH = Path(os.getenv("DATABASE_PATH") or BASE_DIR / "data" / "homebase.db")

# Optional built-in HTTPS (see certificates.py). HTTPS_HOSTS: the addresses
# people use to reach the board, for the self-signed certificate.
# HTTPS_PORT turns it on; docker-compose.yml publishes the same port.
HTTPS_PORT = int(os.getenv("HTTPS_PORT") or 0)
HTTPS = HTTPS_PORT != 0
HTTPS_HOSTS = os.getenv("HTTPS_HOSTS", "")
HTTPS_DIR = DATABASE_PATH.parent / "https"
# Only needed for HTTPS through a reverse proxy; HTTPS_PORT turns it on too.
SESSION_COOKIE_SECURE = HTTPS or _env_bool("SESSION_COOKIE_SECURE")

# Activity log (see activity.py). Empty path -> activity.log next to the database.
ACTIVITY_LOG_PATH = os.getenv("ACTIVITY_LOG_PATH", "")
# Cap for activity.log plus its one rotated copy, together.
ACTIVITY_LOG_MAX_BYTES = int(os.getenv("ACTIVITY_LOG_MAX_BYTES", str(20 * 1024 * 1024)))

# Time zone for "today" on the server (e.g. the start date filled in when a
# card moves to In Progress). An IANA name such as America/Chicago.
TIMEZONE = os.getenv("TIMEZONE", "UTC")

# Done cards untouched this many days are archived automatically (0 = never).
ARCHIVE_AFTER_DAYS = int(os.getenv("ARCHIVE_AFTER_DAYS", "30"))

# GitHub "owner/name" that Settings → Updates compares this install with when an
# admin presses "Check for updates". Empty turns the check off.
UPDATE_REPO = os.getenv("UPDATE_REPO", "Gorillaindamist/homebase").strip()

# "Update now" in Settings → Updates (see updates.py). Needs the host helper too.
UI_UPDATES = _env_bool("UI_UPDATES")
# The folder shared with the host helper.
UPDATE_DIR = Path(os.getenv("UPDATE_DIR") or BASE_DIR / "update")

# Phone notifications (Web Push, see features/push.py). PUSH_CONTACT is the
# contact address push services see: "mailto:you@example.org" or an https URL.
# Push is off until it is set; PUSH_ENABLED=false turns it off again.
PUSH_CONTACT = os.getenv("PUSH_CONTACT", "").strip()
PUSH_ENABLED = os.getenv("PUSH_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"}
# How long a push service keeps an alert for a phone that is off (seconds).
PUSH_TTL = int(os.getenv("PUSH_TTL", "86400"))
# The VAPID key and the background worker's lock live here, next to the database.
PUSH_DIR = DATABASE_PATH.parent / "push"
# The background worker (due reminders on time, sending pushes). HOMEBASE_SCHEDULER=0 turns it off.
SCHEDULER = os.getenv("HOMEBASE_SCHEDULER", "1").strip().lower() not in {"0", "false", "no", "off"}

# The folder shared with the checks container (see common/exchange.py).
CHECKS_DIR = Path(os.getenv("CHECKS_DIR") or DATABASE_PATH.parent / "checks")

# Field limits shared by the API layer and the repository.
TITLE_MAX_LENGTH = 200
DESCRIPTION_MAX_LENGTH = 5000
CATEGORY_MAX_LENGTH = 50
PRIORITIES = ("low", "medium", "high")
# Category colors: palette names; the CSS defines a light and dark shade of each.
CATEGORY_COLORS = ("slate", "red", "orange", "amber", "green", "teal",
                   "blue", "indigo", "purple", "pink")
# (Categories created before colors existed get "indigo", the original badge
# color; see the categories table default in database.py.)
