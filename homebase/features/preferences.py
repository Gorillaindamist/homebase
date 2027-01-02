"""Each person's own settings for how Homebase looks to them (Home's cog,
Edit bottom bar, and the avatar in Settings → Profile). Stored as one JSON value per (user, key), so a new kind of
setting needs a validator here, not a database change.

- tab_order: the main tabs in the order that person wants them. The first one
  is where the app opens. Tabs missing from a saved order (a tab added in a
  later release, say) come after the saved ones, in the default order.
- home_layout: where that person put Home's widgets (the cog on Home), one
  arrangement per column count, since Home shows 4, 3, 2 or 1 columns by
  screen width: {"3": [["attention", "watching"], ["epics"], ...], "1": [...]}.
  A column count with no arrangement uses the default. Widgets missing from
  one (added in a later release, say) are placed by the page. Saving changes
  only the column counts sent (null forgets one), so a page open since before
  another device saved doesn't erase that device's layout.
- home_hidden: the widgets that person removed from Home, on every screen.
- home_tiles: the number tiles across the top of Home, in order; the ones left
  out are off (the cog adds them back). Same on every screen.
- systems_order: the tiles on the Systems tab, in order, by the names systems.js gives them.
  One that isn't listed (new since) comes after the rest; one that's gone is ignored.
- weather_days: how many days of the forecast Home's Weather shows, 1 to 5.
- avatar_text: what the round avatar in the top bar says, 1 to 3 letters or
  digits (a letter or initials). Unset: the first letter of the person's name.
- avatar_color: the avatar's colour, "#rrggbb". Unset: the theme's colour.
- tour_done: true once the first-run tour was finished or skipped (core/tour.js).
- account_tour_done: the same for admins' tour of the avatar menu and Settings.
- theme (read-only here): a dashboard account's theme, set by an admin in User Mgmt
  through set_theme (people keep theirs in the browser). Unset: the screen's browser's own.
"""

import json
import re
import sqlite3
from typing import Any

from homebase.common.errors import ValidationError
from homebase.features import weather

# The main tabs, in the default order. Must match the tab-<name> buttons in
# templates/index.html (test_preferences.py checks). The page shows systems to admins only.
TABS = ("home", "ideas", "tasks", "collections", "calendar", "systems")
# Tabs from before 3.0 that live on inside another one; a saved order keeps their place.
OLD_TABS = {"kanban": "tasks", "table": "tasks"}

# Home's widgets, in the default order. Must match the panels in views/home.js.
WIDGETS = ("briefing", "myday", "momentum", "attention", "systems", "automation", "cards", "epics", "activity", "ideas", "watching",
           "weather")

# Home's number tiles; the first ones are on by default. Must match TILES in views/home.js.
TILES = ("tasks", "ideas", "reminders", "projects", "done")
DEFAULT_TILES = ["tasks", "ideas"]

COLUMN_COUNTS = ("1", "2", "3", "4")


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
    kept = list(dict.fromkeys(OLD_TABS.get(tab, tab) for tab in order))
    kept = [tab for tab in kept if tab in TABS]
    return kept + [tab for tab in TABS if tab not in kept]


def _home_layout(value: Any) -> dict:
    if not isinstance(value, dict):
        raise ValidationError('home_layout must be an object like {"3": [["attention"], ["cards"], []]}.')
    for count, columns in value.items():
        if count not in COLUMN_COUNTS:
            raise ValidationError(f"home_layout: {count!r} is not a column count (1 to 4).")
        if columns is None:   # forget this count's layout
            continue
        if (not isinstance(columns, list) or len(columns) != int(count)
                or not all(isinstance(column, list) for column in columns)):
            raise ValidationError(f"home_layout[{count!r}] must be a list of {count} columns.")
        names = [name for column in columns for name in column]
        unknown = [name for name in names if name not in WIDGETS]
        if unknown:
            raise ValidationError(f"home_layout: unknown widget {unknown[0]!r}; the widgets are: {', '.join(WIDGETS)}.")
        if len(set(names)) != len(names):
            raise ValidationError(f"home_layout[{count!r}] places a widget twice.")
    return value


def _home_hidden(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise ValidationError("home_hidden must be a list of widget names.")
    unknown = [name for name in value if name not in WIDGETS]
    if unknown:
        raise ValidationError(f"home_hidden: unknown widget {unknown[0]!r}; the widgets are: {', '.join(WIDGETS)}.")
    return [name for name in WIDGETS if name in value]


def _home_tiles(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise ValidationError("home_tiles must be a list of tile names.")
    unknown = [name for name in value if name not in TILES]
    if unknown:
        raise ValidationError(f"home_tiles: unknown tile {unknown[0]!r}; the tiles are: {', '.join(TILES)}.")
    if len(set(value)) != len(value):
        raise ValidationError("home_tiles lists a tile twice.")
    return value


def _systems_order(value: Any) -> list[str]:
    if (not isinstance(value, list) or len(value) > 500
            or not all(isinstance(name, str) and 0 < len(name) <= 300 for name in value)):
        raise ValidationError("systems_order must be a list of system names.")
    if len(set(value)) != len(value):
        raise ValidationError("systems_order lists a system twice.")
    return value


def _weather_days(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= weather.DAYS:
        raise ValidationError(f"weather_days must be 1 to {weather.DAYS}.")
    return value


def _avatar_text(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\w{1,3}", value.strip()) or "_" in value:
        raise ValidationError("avatar_text must be 1 to 3 letters or digits, like \"S\" or \"SJ\".")
    return value.strip().upper()


# The themes in Themes (static/js/core/theme.js and the templates' first-paint scripts).
THEMES = ("light", "dark", "slate", "forest", "ember", "obsidian", "frost", "frost-dark")


def set_theme(conn: sqlite3.Connection, user_id: int, theme: Any) -> None:
    """A dashboard's theme (routes/users.py checks the account); None unsets it. The caller commits."""
    if theme is not None and theme not in THEMES:
        raise ValidationError(f"theme must be one of: {', '.join(THEMES)}.")
    if theme is None:
        conn.execute("DELETE FROM user_preferences WHERE user_id = ? AND key = 'theme'", (user_id,))
    else:
        conn.execute("INSERT INTO user_preferences (user_id, key, value) VALUES (?, 'theme', ?) "
                     "ON CONFLICT (user_id, key) DO UPDATE SET value = excluded.value", (user_id, json.dumps(theme)))


def _tour_done(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValidationError("tour_done and account_tour_done must be true or false.")
    return value


def _avatar_color(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValidationError("avatar_color must be a colour like \"#6352ad\".")
    return value.lower()


# key: (validator, default)
SETTINGS = {
    "tab_order": (_tab_order, list(TABS)),
    "home_layout": (_home_layout, {}),
    "home_hidden": (_home_hidden, []),
    "home_tiles": (_home_tiles, DEFAULT_TILES),
    "systems_order": (_systems_order, []),
    "weather_days": (_weather_days, 3),
    "avatar_text": (_avatar_text, None),
    "avatar_color": (_avatar_color, None),
    "tour_done": (_tour_done, False),
    "account_tour_done": (_tour_done, False),
}


def get_preferences(conn: sqlite3.Connection, user_id: int) -> dict:
    """Everything, with defaults for what this person hasn't set."""
    saved = {row["key"]: json.loads(row["value"]) for row in conn.execute(
        "SELECT key, value FROM user_preferences WHERE user_id = ?", (user_id,))}
    out = {key: default for key, (_, default) in SETTINGS.items()}
    out["background"] = saved.get("background")   # a photo id; set through PUT /api/collections/background
    out["avatar_photo"] = saved.get("avatar_photo")
    out["theme"] = saved.get("theme")   # dashboards only; set through PATCH /api/users/<id>   # a version; set through PUT /api/auth/me/photo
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
    if clean.get("home_layout") is not None:
        saved = {**get_preferences(conn, user_id)["home_layout"], **clean["home_layout"]}
        clean["home_layout"] = {count: columns for count, columns in saved.items() if columns is not None}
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
