"""Checks for fields that several features have."""

import sqlite3
from datetime import date
from typing import Any, Optional

from homebase import config
from homebase.common.errors import ValidationError


def validate_title(title: Any) -> str:
    if not isinstance(title, str) or not title.strip():
        raise ValidationError("title is required and must be a non-empty string.")
    title = title.strip()
    if len(title) > config.TITLE_MAX_LENGTH:
        raise ValidationError(f"title must be at most {config.TITLE_MAX_LENGTH} characters.")
    return title


def validate_description(description: Any) -> str:
    if description is None:
        return ""
    if not isinstance(description, str):
        raise ValidationError("description must be a string.")
    description = description.strip()
    if len(description) > config.DESCRIPTION_MAX_LENGTH:
        raise ValidationError(
            f"description must be at most {config.DESCRIPTION_MAX_LENGTH} characters."
        )
    return description


def validate_date(value: Any, field: str) -> Optional[str]:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be a YYYY-MM-DD date string.")
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError as exc:
        raise ValidationError(f"{field} must be a valid YYYY-MM-DD date.") from exc


def validate_owner(conn: sqlite3.Connection, owner: Any) -> Optional[int]:
    """Resolve an owner against the users table.

    None/empty clears ownership; any other value must be an id of an
    existing user (deactivated users may still own cards and epics).
    """
    if owner in (None, ""):
        return None
    if isinstance(owner, bool) or not isinstance(owner, int):
        raise ValidationError("owner must be a user id (integer).")
    if conn.execute("SELECT id FROM users WHERE id = ?", (owner,)).fetchone() is None:
        raise ValidationError(f"owner {owner} does not exist.")
    return owner
