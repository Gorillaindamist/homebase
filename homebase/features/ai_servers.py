"""The AI servers an admin sets up in Settings → AI, and talking to one.

Any server with the OpenAI-style API works: LM Studio, Ollama, Open WebUI. The
web app calls it directly, because someone is waiting for the answer, so its key
is readable here and in backups, unlike the tools' keys (common/sealed.py). It is
never sent to a browser, nor to an address it wasn't entered for.
"""

import json
import sqlite3
import urllib.error
import urllib.request
from typing import Any, Optional
from urllib.parse import urlsplit

from homebase import database
from homebase.common.errors import ValidationError

NAME_MAX_LENGTH = 50
ADDRESS_MAX_LENGTH = 300
MODEL_MAX_LENGTH = 200
KEY_MAX_LENGTH = 500
SERVERS_MAX = 10
ANSWER_MAX_BYTES = 2 * 1024 * 1024
CHECK_TIMEOUT = 5


class AiError(Exception):
    """The AI couldn't be reached or understood; the text is fit to show."""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None   # a redirect would take the key, and people's tasks, to another address


_opener = urllib.request.build_opener(_NoRedirects)


def _call(url: str, key: str, body: Optional[dict], timeout: float) -> Any:
    headers = {"Content-Type": "application/json", "User-Agent": "Homebase"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(url, headers=headers, data=None if body is None else json.dumps(body).encode())
    try:
        with _opener.open(request, timeout=timeout) as response:
            raw = response.read(ANSWER_MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        error.close()
        if error.code in (401, 403):
            raise AiError("The AI server refused the key.") from error
        raise AiError(f"The AI server answered with error {error.code}.") from error
    except OSError as error:   # refused, no such host, timed out
        raise AiError("The AI isn't answering. Is it running?") from error
    if len(raw) > ANSWER_MAX_BYTES:
        raise AiError("The AI's answer was too long.")
    try:
        return json.loads(raw)
    except ValueError as error:
        raise AiError("That address didn't answer like an AI server. LM Studio's ends in /v1.") from error


def models(address: str, key: str) -> list[str]:
    """The chat models a server offers."""
    answer = _call(f"{address}/models", key, None, CHECK_TIMEOUT)
    try:
        names = [item["id"] for item in answer["data"] if isinstance(item["id"], str)]
    except (KeyError, TypeError) as error:
        raise AiError("That address didn't answer like an AI server. LM Studio's ends in /v1.") from error
    return [name for name in names if "embed" not in name.lower()]


def complete(server: dict, messages: list[dict], tools: list[dict], timeout: float) -> dict:
    """The AI's next message: {"content", "tool_calls"}."""
    body = {"model": server["model"], "messages": messages, "temperature": 0, "stream": False}
    if tools:
        body["tools"] = tools
    answer = _call(f"{server['address']}/chat/completions", server["api_key"], body, timeout)
    try:
        message = answer["choices"][0]["message"]
        content, calls = message.get("content") or "", message.get("tool_calls") or []
        calls = [{"id": str(call["id"]), "type": "function", "function": {
            "name": str(call["function"]["name"]), "arguments": str(call["function"].get("arguments") or "{}")}} for call in calls]
        if not isinstance(content, str):
            raise TypeError
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise AiError("The AI answered in a way Homebase can't read.") from error
    return {"content": content, "tool_calls": calls}


# ------------------------------------------------------------------- settings

def _rows(conn: sqlite3.Connection) -> list[dict]:
    """The default one first. With the keys: for this module and the assistant only."""
    return [dict(row) for row in conn.execute("SELECT * FROM ai_servers ORDER BY is_default DESC, id")]


def public(conn: sqlite3.Connection) -> list[dict]:
    """For the settings page: whether there is a key, never the key."""
    return [{"id": row["id"], "name": row["name"], "address": row["address"], "model": row["model"],
             "has_key": bool(row["api_key"]), "default": i == 0} for i, row in enumerate(_rows(conn))]


def choices(conn: sqlite3.Connection) -> list[dict]:
    """For the chat: what to pick from."""
    return [{"id": row["id"], "name": row["name"]} for row in _rows(conn)]


def pick(conn: sqlite3.Connection, server_id: Any) -> Optional[dict]:
    """That server, or the default one when it's None."""
    rows = _rows(conn)
    if server_id is None:
        return rows[0] if rows else None
    return next((row for row in rows if row["id"] == server_id), None)


def _text(data: dict, key: str, label: str, longest: int) -> str:
    value = data.get(key) or ""
    if not isinstance(value, str) or len(value.strip()) > longest or not value.strip().isprintable():
        raise ValidationError(f"{label} must be text of at most {longest} characters.")
    return value.strip()


def _address(data: dict) -> str:
    address = _text(data, "address", "The address", ADDRESS_MAX_LENGTH).rstrip("/").removesuffix("/chat/completions")
    try:
        parts = urlsplit(address)
        parts.port   # raises for a bad one
    except ValueError as error:
        raise ValidationError("That isn't a valid address.") from error
    if parts.scheme not in ("http", "https") or not parts.hostname or " " in address:
        raise ValidationError("The address must start with http:// or https://.")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValidationError("Leave keys and options out of the address.")
    return address


def save(conn: sqlite3.Connection, data: dict, server_id: Optional[int] = None) -> dict:
    """Add or change one, after trying it. {"models": what it offers, "problem": why it can't be used yet, or ""}.

    An empty key keeps the saved one, but only while the address stays the same.
    """
    address = _address(data)
    key = _text(data, "api_key", "The key", KEY_MAX_LENGTH)
    model = _text(data, "model", "The model", MODEL_MAX_LENGTH)
    if not key.isascii():
        raise ValidationError("The key has characters that keys can't have.")
    old = None
    if server_id is not None:
        old = pick(conn, server_id)
        if old is None:
            raise LookupError
        if not key and old["address"] == address:
            key = old["api_key"]
    offered, problem = [], ""
    try:
        offered = models(address, key)
    except AiError as error:
        if not model:
            raise ValidationError(f"Not saved. {error}") from error
        problem = str(error)
    if not model:
        if not offered:
            raise ValidationError("Not saved. The server has no models.")
        model = offered[0]
    elif offered and model not in offered:
        problem = f"The server has no model called {model}."
    name = _text(data, "name", "The name", NAME_MAX_LENGTH) or model[:NAME_MAX_LENGTH]
    try:
        with database.transaction(conn):
            if old is not None:
                conn.execute("UPDATE ai_servers SET name = ?, address = ?, model = ?, api_key = ? WHERE id = ?",
                             (name, address, model, key, server_id))
            else:
                if conn.execute("SELECT COUNT(*) FROM ai_servers").fetchone()[0] >= SERVERS_MAX:
                    raise ValidationError(f"At most {SERVERS_MAX} AIs can be set up.")
                conn.execute("INSERT INTO ai_servers (name, address, model, api_key) VALUES (?, ?, ?, ?)",
                             (name, address, model, key))
    except sqlite3.IntegrityError as error:
        raise ValidationError(f"There is already an AI called {name}.") from error
    return {"name": name, "models": offered, "problem": problem}


def make_default(conn: sqlite3.Connection, server_id: int) -> str:
    server = pick(conn, server_id)
    if server is None:
        raise LookupError
    with database.transaction(conn):
        conn.execute("UPDATE ai_servers SET is_default = (id = ?)", (server_id,))
    return server["name"]


def delete(conn: sqlite3.Connection, server_id: int) -> str:
    server = pick(conn, server_id)
    if server is None:
        raise LookupError
    with database.transaction(conn):
        conn.execute("DELETE FROM ai_servers WHERE id = ?", (server_id,))
    return server["name"]
