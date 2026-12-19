"""Checks for fields that several features have."""

import sqlite3
from datetime import date
from typing import Any, Optional

from homebase import config
from homebase.common.errors import ConflictError, ValidationError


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


def validate_color(color: Any) -> str:
    """A palette color (categories and epics share one)."""
    if color not in config.CATEGORY_COLORS:
        raise ValidationError("color must be one of: " + ", ".join(config.CATEGORY_COLORS) + ".")
    return color


def least_used_color(in_use) -> str:
    """The palette color least used in `in_use` (earliest on a tie), so new ones stay distinct."""
    counts = {color: 0 for color in config.CATEGORY_COLORS}
    for color in in_use:
        if color in counts:
            counts[color] += 1
    return min(config.CATEGORY_COLORS, key=lambda color: counts[color])


def validate_owner(conn: sqlite3.Connection, owner: Any) -> Optional[int]:
    """Resolve an owner against the users table.

    None/empty clears ownership; any other value must be an id of an
    existing user (deactivated users may still own cards and epics).
    """
    if owner in (None, ""):
        return None
    if isinstance(owner, bool) or not isinstance(owner, int):
        raise ValidationError("owner must be a user id (integer).")
    if conn.execute("SELECT id FROM users WHERE id = ? AND role != 'dashboard'", (owner,)).fetchone() is None:
        raise ValidationError(f"owner {owner} does not exist.")   # a dashboard account is a screen, not a person
    return owner


def check_expected(kind: str, row: dict, expected: Any, columns: dict[str, str]) -> None:
    """Refuse an edit if a field no longer has the value the caller last saw.

    `expected` is {API field: value seen}, or None to skip the check; `columns`
    maps the fields that can be checked to their columns. Call it under the
    write lock, so nothing can change between the check and the save.
    """
    if expected is None:
        return
    if not isinstance(expected, dict) or set(expected) - set(columns):
        raise ValidationError(f"expected must be an object of {kind} fields and the values you last saw.")
    changed = [field for field, seen in expected.items() if (row[columns[field]] or None) != (seen or None)]
    if changed:
        names = ", ".join(field.replace("_", " ") for field in changed)
        raise ConflictError(f"Not saved: someone else changed this {kind}'s {names} after you opened it.")
