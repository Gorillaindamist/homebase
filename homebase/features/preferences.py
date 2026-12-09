"""Each person's own settings for how Homebase looks to them (Customize, in
the account menu). Stored as one JSON value per (user, key), so a new kind of
setting needs a validator here, not a database change.

- tab_order: the main tabs in the order that person wants them. The first one
  is where the app opens. Tabs missing from a saved order (a tab added in a
  later release, say) come after the saved ones, in the default order.
"""

import json
import sqlite3
from typing import Any

from homebase.common.errors import ValidationError

# The main tabs, in the default order. Must match the tab-<name> buttons in
# templates/index.html (test_preferences.py checks).
TABS = ("home", "kanban", "table", "calendar", "ideas", "automation")


def _tab_order(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(tab, str) for tab in value):
        raise ValidationError("tab_order must be a list of tab names.")
    unknown = [tab for tab in value if tab not in TABS]
    if unknown:
        raise ValidationError(f"tab_order: unknown tab {unknown[0]!r}; the tabs are: {', '.join(TABS)}.")
    if len(set(value)) != len(value):
        raise ValidationError("tab_order lists a tab twice.")
    return _complete(value)


def _complete(order: list[str]) -> list[str]:
    """The saved order, then any tab it doesn't mention, in the default order."""
    kept = [tab for tab in order if tab in TABS]
    return kept + [tab for tab in TABS if tab not in kept]


# key: (validator, default)
SETTINGS = {
    "tab_order": (_tab_order, list(TABS)),
}


def get_preferences(conn: sqlite3.Connection, user_id: int) -> dict:
    """Everything, with defaults for what this person hasn't set."""
    saved = {row["key"]: json.loads(row["value"]) for row in conn.execute(
        "SELECT key, value FROM user_preferences WHERE user_id = ?", (user_id,))}
    out = {key: default for key, (_, default) in SETTINGS.items()}
    for key, value in saved.items():
        if key == "tab_order" and isinstance(value, list):
            out[key] = _complete(value)
        elif key in SETTINGS:
            out[key] = value
    return out


def update_preferences(conn: sqlite3.Connection, user_id: int, data: dict) -> dict:
    """Set the keys given (all checked before any is saved); `null` puts one back to its default."""
    if not data:
        raise ValidationError("Send at least one setting: " + ", ".join(SETTINGS) + ".")
    unknown = sorted(set(data) - set(SETTINGS))
    if unknown:
        raise ValidationError(f"Unknown setting {unknown[0]!r}; the settings are: {', '.join(SETTINGS)}.")
    clean = {key: None if value is None else SETTINGS[key][0](value) for key, value in data.items()}
    for key, value in clean.items():
        if value is None:
            conn.execute("DELETE FROM user_preferences WHERE user_id = ? AND key = ?", (user_id, key))
        else:
            conn.execute(
                "INSERT INTO user_preferences (user_id, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id, key) DO UPDATE SET value = excluded.value",
                (user_id, key, json.dumps(value)),
            )
    conn.commit()
    return get_preferences(conn, user_id)
