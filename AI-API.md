# AI / Programmatic API Reference

The Kanban board's REST API can be driven by any program — including an LLM
agent — using **API key** authentication instead of a browser session cookie.
This reference is written so that an AI can plan and execute calls directly,
without a browser and without CSRF tokens.

## Setup (one-time, done by a human)

```bash
# On the host running the app (or inside the container):
flask --app app:create_app create-api-key local-ai local-ai
#   (arguments: USERNAME KEY_NAME; defaults admin / default)
# Give each AI its own regular-user account; don't hand AIs an admin key.
```

The command prints a token of the form `kb_...` **exactly once**. Store it
where the AI client can read it (e.g. the MCP server's environment). Only the
SHA-256 hash of the token is stored in the database.

Management commands:

```bash
flask --app app:create_app list-api-keys      # keys, prefixes, last used
flask --app app:create_app revoke-api-key ai-assistant
```

### From the web UI

Administrators can also do this without the CLI. In **User Mgmt**, each user
shows their key status, and a **Create API key** / **Reset API key** button.
A reset deletes every key that user has and creates one new key named after
them. The old keys stop working immediately. The new key is shown once, with
a Copy button. Put it in `~/.config/kanban/keys.env` and restart the AI that
uses it. The reset is recorded in the activity log (key prefixes only).
API: `POST /api/users/<id>/api-key` (admin only) → `201 {"token", "name", "prefix", "revoked"}`.

## Authentication

Send the key as a Bearer token on every request:

```
Authorization: Bearer kb_your-key-here
```

* No session cookie, no `X-CSRF-Token` — API-key requests are exempt from CSRF.
* Invalid, missing, or revoked key → `401 {"error": "Invalid API key."}`
  (a bad key never falls back to the session cookie).
* The key acts as the account it belongs to: a `user`-role key gets 403 on
  deleting cards it didn't create, category writes, and `/api/users`.

## Base URL

```
ai-sandbox deployment:  http://192.168.1.218:8080
local development:      http://127.0.0.1:8080
```

## Workflow columns

```
GET /api/workflow
→ [{"status": "todo", "label": "To Do"},
   {"status": "in_progress", "label": "In Progress"},
   {"status": "done", "label": "Done"}]
```

Valid `status` values: `todo`, `in_progress`, `done`. Query this endpoint
rather than hard-coding them.

## Card endpoints

| Method & path            | Purpose                          | Auth        |
|--------------------------|----------------------------------|-------------|
| `GET /api/cards`         | all cards, in column order       | any user    |
| `POST /api/cards`        | create a card                    | any user    |
| `GET /api/cards/<id>`    | fetch one card                   | any user    |
| `PUT /api/cards/<id>`    | update fields (incl. status)     | any user    |
| `PATCH /api/cards/<id>`  | move/reorder (status, position)  | any user    |
| `DELETE /api/cards/<id>` | move a card to the trash         | **admin**, or the card's creator |

### Create

```bash
curl -X POST http://192.168.1.218:8080/api/cards \
  -H "Authorization: Bearer kb_..." -H 'Content-Type: application/json' \
  -d '{"title": "Ship the report", "description": "Q3 numbers for the client",
       "priority": "high", "category": "Work", "due_date": "2026-11-15"}'
```

`201` + the created card, at the end of the column given by `status`
(`todo` if omitted). Body fields:

| Field         | Rules                                                        |
|---------------|--------------------------------------------------------------|
| `title`       | **required**, 1–200 characters                               |
| `status`      | starting column (see `GET /api/workflow`); omitted → `todo`   |
| `description` | optional, ≤ 5000 characters (default `""`)                   |
| `priority`    | `low` \| `medium` \| `high` or omitted                       |
| `owner`       | user id from `GET /api/users/active`, or `null` for unassigned; omitted → defaults to the account creating the card |
| `category`    | name of an existing category (see below) or omitted          |
| `start_date`  | `YYYY-MM-DD` or omitted                                      |
| `due_date`    | `YYYY-MM-DD` or omitted                                      |

### Read

```bash
curl http://192.168.1.218:8080/api/cards -H "Authorization: Bearer kb_..."
curl http://192.168.1.218:8080/api/cards/7 -H "Authorization: Bearer kb_..."
```

`200` + list of cards / one card.

### Update (including status change)

`PUT` applies only the fields present in the body (`title` is auto-filled
from the existing card if omitted). If `status` changes, the card is
**appended to the end** of the new column:

```bash
curl -X PUT http://192.168.1.218:8080/api/cards/7 \
  -H "Authorization: Bearer kb_..." -H 'Content-Type: application/json' \
  -d '{"status": "done"}'
```

`200` + the updated card.

The same `PUT` assigns or clears ownership — `{"owner": 2}` reassigns the
card to user 2 (any signed-in user may do this), `{"owner": null}` clears
it. An `owner` value that is not an existing user id is rejected with `400`.

### Move / reorder (explicit position)

`PATCH` moves a card to an exact 0-based `position` in a column (omit
`status` to reorder within the current column; `position` defaults to 0):

```bash
curl -X PATCH http://192.168.1.218:8080/api/cards/7 \
  -H "Authorization: Bearer kb_..." -H 'Content-Type: application/json' \
  -d '{"status": "in_progress", "position": 2}'
```

`200` + the moved card. Columns are renumbered densely, so `position` is a
stable index you can compute from `GET /api/cards`.

**Rule of thumb:** use `PUT` to change a card's status (appends to the end of
the new column); use `PATCH` when the AI needs a specific slot in a column.

### Delete (to the trash)

An AI can delete only cards it created; admins can delete any card. A deleted
card goes to the trash, where an admin can restore it, so use this to clean
up your own mistakes (a duplicate you just made, a card in the wrong place).

```bash
curl -X DELETE http://192.168.1.218:8080/api/cards/7 -H "Authorization: Bearer kb_..."
```

`204` no body.

## Card object

```json
{
  "id": 7,
  "title": "Ship the report",
  "description": "Q3 numbers for the client",
  "status": "todo",
  "position": 2,
  "priority": "high",
  "category": "Work",
  "start_date": null,
  "due_date": "2026-11-15",
  "owner_id": 1,
  "owner_name": "admin",
  "created_at": "2026-11-01T10:00:00Z",
  "updated_at": "2026-11-01T10:00:00Z",
  "created_by": 1,
  "creator_name": "admin"
}
```

`owner_id`/`owner_name` are `null` when the card has no owner. The owner is
independent of the creator — any signed-in user can assign or clear it.

## Users (owner lookup)

```
GET /api/users/active
→ [{"id": 1, "username": "admin", "name": "Spencer"},
   {"id": 2, "username": "alice", "name": "Alice"}]
```

Active users only — the ids here are the valid `owner` values for
`POST`/`PUT`. Readable by any signed-in account (the full `/api/users`
management list stays admin-only).

## Categories

| Method & path        | Purpose                              | Auth    |
|----------------------|--------------------------------------|---------|
| `GET /api/categories`  | all categories with `card_count`     | any user |
| `POST /api/categories` | create (`{"name": "Work"}`)          | **admin** |
| `PUT /api/categories/<id>` | rename                              | **admin** |
| `DELETE /api/categories/<id>` | delete (clears the tag from cards) | **admin** |

A card may only reference an existing category — check `GET /api/categories`
before creating a card with a new name, otherwise the request is `400`.

## Epics

An epic groups cards toward one goal. Any key can create and edit epics;
deleting needs an admin.

```bash
# Create an epic (owner defaults to you; color is picked if omitted)
curl -X POST http://192.168.1.218:8080/api/epics \
  -H "Authorization: Bearer kb_..." -H 'Content-Type: application/json' \
  -d '{"title": "Garage remodel", "description": "Shelving, lights, workbench", "due_date": "2026-12-20"}'

# Put an existing card in it (or create a card with "epic" set)
curl -X PUT http://192.168.1.218:8080/api/cards/7 \
  -H "Authorization: Bearer kb_..." -H 'Content-Type: application/json' \
  -d '{"epic": 3}'
```

- `GET /api/epics` lists epics with `card_count` and `done_count`; open
  epics come first, by due date.
- Epic fields: `title` (required), `description`, `color` (the category
  palette), `owner` (user id or `null`), `status` (`open` | `done`),
  `start_date`, `due_date` (`start_date` can't be after `due_date`).
- Cards carry `epic_id` and `epic_title`; set `"epic": <id>` or
  `"epic": null` on `POST`/`PUT /api/cards`.
- Before creating an epic, check `GET /api/epics` for an existing one with
  the same goal.

## Comments and mentions

```bash
curl -X POST http://192.168.1.218:8080/api/cards/7/comments \
  -H "Authorization: Bearer kb_..." -H 'Content-Type: application/json' \
  -d '{"body": "Done the first half. @spencer can you check the totals?"}'
```

`201` + the comment. `@username` notifies that user through their bell, so
use it when a person needs to act. `GET /api/cards/<id>/comments` lists a
card's comments; an AI can delete only its own (`DELETE /api/comments/<id>`).
`GET /api/notifications` returns the AI account's own notifications, for
example when someone @mentions it.

## Typical AI workflows

* **"Add a task: …"** → `POST /api/cards` (check `GET /api/categories` first if
  the user mentions a tag).
* **"What's in progress?"** → `GET /api/cards`, filter by `status`.
* **"Mark X done"** → find the card by title in `GET /api/cards`, then
  `PUT /api/cards/<id>` `{"status": "done"}`.
* **"Put X at the top of To Do"** → `PATCH /api/cards/<id>`
  `{"status": "todo", "position": 0}`.
* **"Start a project for X"** → `POST /api/epics`, then create or attach its
  cards with `"epic": <id>`.
* **"How far along is X?"** → `GET /api/epics`, read `done_count` of `card_count`.
* **"Assign X to Y"** → find Y's id in `GET /api/users/active`, then
  `PUT /api/cards/<id>` `{"owner": <id>}` (or pass `owner` at creation).
* **"Delete X"** → if you created X, `DELETE /api/cards/<id>` (it goes to the
  trash). Otherwise you'll get 403: ask the user, or move it to `done`.

## Errors

All errors are JSON with the message under `error`:

```
400  {"error": "category 'Work' does not exist; create it first ..."}
401  {"error": "Invalid API key."}
403  {"error": "Administrator access required."}
404  {"error": "Card not found."}
500  {"error": "Something went wrong. Please try again."}
```

After an admin resets a key in User Mgmt, the old key gets `401` at once.
Update `keys.env` with the new key and restart the AI.

## MCP server

A ready-made MCP server wrapping this API lives at `~/mcp/kanban` (stdio,
`mcp` SDK `MCPServer` + `httpx2`). It exposes the card CRUD above as tools
(`kanban_ping`, `kanban_get_workflow`, `kanban_list_categories`,
`kanban_list_cards`, `kanban_get_card`, `kanban_create_card`,
`kanban_update_card`, `kanban_move_card`, `kanban_delete_card`) and is
configured with two environment variables:

```
KANBAN_URL       http://192.168.1.218:8080
KANBAN_API_KEY   kb_...
```

Don't put the key in the MCP client's config. Start the server through the
launcher, which reads that AI's key from `~/.config/kanban/keys.env` and passes
only that one key to the server:

```
~/mcp/kanban/run.sh claude      # Claude Code (registered at user scope as "kanban")
~/mcp/kanban/run.sh local-ai    # Qwen (~/.qwen/settings.json)
```

Each AI client starts its own copy with its own key, so every change is
attributed to the right account. `kanban_delete_card` works only on cards
that AI created (403 otherwise).

## Activity log

Every successful card or category change is recorded with the account and
key that made it, and the old and new values (see "Activity log" in the
readme). Admins read it in the UI or through `GET /api/activity`; AI keys get
403 there.
