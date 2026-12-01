# Personal Kanban Board

## Project Goal

Build a lightweight, self-hosted personal Kanban application for managing tasks and small projects.

The application should provide a visual workflow similar to Jira or Monday.com, but with a much simpler interface focused on personal use.

The core workflow is:

**To Do → In Progress → Done**

Users should be able to create cards, organize them into workflow columns, and drag cards between columns as work progresses.

---

# Status

Version 1 is complete and validated end-to-end: a full pass of the API (44 automated checks against a fresh database), persistence across an application restart, and manual browser validation of the board, drag and drop, editing, and deletion.

Since then: card **search** (by title or description) was added to the header bar, and two more views were added behind view tabs (**Kanban** / **Table** / **Calendar**). User-defined **categories** were added: manage them from the **Categories** dialog in the header, tag cards with them, and create new ones inline from the card modal — see the [Categories](#categories) section below. See the [Search](#search), [Table View](#table-view), and [Calendar View](#calendar-view) sections for the earlier additions.

The Definition of Done checklist at the bottom of this document is fully satisfied.

Since version 1: sign-in with admin and user roles, card owners, API keys for
AIs and scripts, an activity log with an in-app viewer, and the hardening
below. The automated test suite (84 tests) and how to run and extend it are
described in [TESTING.md](TESTING.md). To run it on the production server, follow
[PRODUCTION.md](PRODUCTION.md).

## Changes on 2026-11-29

Hardening pass done with Claude Code. Everything below is deployed to the
`ai-sandbox` test box (192.168.1.218:8080) and passes the test suite
(31 tests, 10 new in `tests/test_hardening.py`). Committed on branch
`f/newcode` together with the 2026-11-30 work.

**Code changes**

| Area | File | Change |
|---|---|---|
| Login throttling | `auth.py`, `database.py` | New `login_failures` table. 5 failed sign-ins per username per client IP, or 20 per IP, within 15 minutes → HTTP 429 with `Retry-After`. A successful sign-in clears that username's failures. |
| SQLite settings | `database.py` | WAL journal mode, 5 s busy timeout, foreign keys enforced on every connection. |
| Atomic card edits | `cards.py` | Editing fields and changing a card's column in one `PUT` now commit together or not at all (previously two separate commits). |
| Position race | `cards.py` | Create, move and delete run under `BEGIN IMMEDIATE`, so two cards created at once can no longer get the same position. |

**Scripts and docs**

- `backup.sh` (new): WAL-safe online backup via SQLite's backup API, with an integrity check. Saves `backups/kanban-auto-<timestamp>.db` and keeps the newest 14. Manual backups are never pruned.
- `deploy-verify.sh`: no longer reads `admin-credentials.txt` or a hardcoded path. It takes the password from `$KANBAN_PASSWORD` (or prompts), accepts the base URL as an argument, and sends the password on stdin.
- `deployment.md`: the backup section uses `backup.sh` (a plain `docker cp` is unsafe in WAL mode); the restore step now removes `kanban.db-wal` / `-shm`; the rate-limiting note is updated.

**Test box (`ai-sandbox`)**

- Rebuilt and redeployed twice. Data preserved (3 cards, 5 users). Pre-deploy backups are in `backups/`.
- New regular-user (non-admin) accounts for AI agents: `claude` and `local-ai`, each with its own API key. Both are tested: their actions are attributed to them, and deletes or category/account management return 403.
- Keys are stored on the WSL machine in `~/.config/kanban/keys.env` (mode 600), with a `README.md` there telling AIs which key is theirs.

## Changes on 2026-11-30 (deployed to ai-sandbox, committed on `f/newcode`)

| Area | File | Change |
|---|---|---|
| Activity log | `activity.py`, `routes/cards.py`, `routes/categories.py` | Every card and category change is appended to `activity.log` as JSON: who, browser or which API key, and old → new values. Capped at 20 MB (two rotating 10 MB files), safe across gunicorn workers. See [Activity log](#activity-log). |
| Activity viewer | `routes/activity.py`, `static/js/activity.js` | **Activity Log** in the profile menu (admins): the 500 most recent changes, with a user filter and search. `GET /api/activity`. |
| API key reset | `auth.py`, `static/js/users.js` | **Reset API key** / **Create API key** in User Mgmt replaces a user's keys with one new key, shown once with a Copy button. `POST /api/users/<id>/api-key`. Logged as `apikey.reset` (prefixes only). |
| User Mgmt layout | `static/js/users.js`, `styles.css` | Each user's name and details sit above the action buttons, which wrap instead of cutting the name off. Each user also shows their API key status. |
| Key lookup | `auth.py` | API-key requests carry the key's name, so the log can tell AIs apart. |

Outside this repo: the old admin key `ai-assistant` was revoked; the MCP
server got a launcher (`~/mcp/kanban/run.sh claude|local-ai`) so client
configs hold no keys; Qwen runs it as `local-ai` and Claude Code as `claude`.
Tests: 48 passing (17 new in `tests/test_activity.py` and
`tests/test_api_key_reset.py`).

## Changes on 2026-12-01 (deployed to ai-sandbox, committed on `f/newcode`)

| Area | Change |
|---|---|
| Category colors | 10-color palette; each category shows a colored dot. New categories get the least-used color; admins change it with the swatch in Categories. |
| Category filter | Header dropdown (All / one category / No category), combined with search, owner and epic filters in all views. |
| Comments | Comments on cards, @mentions with suggestions, 💬 counts on the board. |
| Notifications | Bell next to your name: mentions, comments on your cards, cards and epics assigned to you, your cards moved by others. |
| Epics | Epics window with progress bars; anyone creates and edits, admins delete. Epic field, badge, Table column and filter. |
| Trash | Deleting moves a card to the trash (with its comments). Admins restore or delete forever (logged first). |
| Creator delete | Anyone, AIs included, can delete cards they created; admins any card. |
| Revert | Activity Log entries for card edits get a Revert button; deleted cards get Restore. |
| Fix | New cards were always created in To Do, whatever column was chosen. |
| Board | Columns stretch to full height, so a card can be dropped anywhere down a column. |
| Docs | `PRODUCTION.md`, the production deployment runbook. |

Tests: 84 passing (36 new). See [TESTING.md](TESTING.md).

## Outstanding items

1. ~~Revoke the old admin API key `ai-assistant`.~~ Done 2026-11-30: Qwen was switched to `local-ai`, the key was revoked (it now gets 401), and `api-key.txt` on the box was deleted.
2. **Delete the two test cards** "Key check (claude)" and "Key check (local-ai)" as an admin in the UI.
3. ~~Delete `admin-credentials.txt` on the box.~~ Not needed: `ai-sandbox` is a test box, and keeping the generated admin password there is accepted (decided 2026-11-30).
4. **Install the nightly backup cron job** (the line is in `deployment.md` → "Back up the data").
5. **The login throttle can't see real client IPs.** Rootless Docker on the box (`--port-driver=builtin`) makes every client appear as `172.18.0.1`, so the per-IP limits apply to everyone together: 5 bad passwords lock that username out for everyone, and 20 failures in total block all sign-ins, for 15 minutes. Fix it with the HTTPS reverse proxy plus `ProxyFix`, or by switching rootless Docker to `--port-driver=slirp4netns`.
6. **MCP server updates** (`~/mcp/kanban/server.py`):
   - Done 2026-11-30: launcher `~/mcp/kanban/run.sh claude|local-ai` loads `keys.env` and passes only that AI's key, so neither Qwen's nor Claude Code's config holds a key copy. Qwen runs it as `local-ai`, and Claude Code has it registered (user scope) as `claude`.
   - Still to do:
   - An `owner` parameter (default: Spencer) and a `kanban_list_users` tool. MCP-created cards are currently owned by the AI account.
   - Allow clearing fields (empty arguments are currently skipped).
   - `kanban_delete_card` now works for cards the AI created (trash); keep it.
7. **Remaining review items, not yet done:** (the activity log was added on 2026-11-30, see [Activity log](#activity-log)); unique API key names (`revoke-api-key NAME` deletes every key with that name); static-asset caching; login timing that reveals whether a username exists; pinned dependencies; `pytest` in the production image.
8. **Before HTTPS goes live:** bind the container to `127.0.0.1`, add `ProxyFix`, set `SESSION_COOKIE_SECURE=true`, add HSTS and a Content-Security-Policy, and restrict port 8080 to the MCP server's host.
9. **Housekeeping:** ~~commit the 2026-11-29 and 2026-11-30 work~~ (done on `f/newcode`; merge it when ready); remove the duplicate root `Dockerfile` on the box; the box's database has an unused `app_settings` table.

---

# Tech Stack

```text
Backend     Python 3.11+, Flask (application factory in app.py)
Database    SQLite via the standard library sqlite3 module, auto-initialized
Frontend    Vanilla HTML, CSS, and JavaScript - no build step
Drag & drop SortableJS 1.15.3, vendored at static/js/vendor/sortable.min.js
```

The application is self-contained: no external services, no build tools, and no secrets are required.

---

# Core Requirements

## Kanban Board

The primary screen should display a Kanban board containing three columns:

1. **To Do**
2. **In Progress**
3. **Done**

Each column contains task cards.

The board should be visually clean and easy to understand at a glance.

Example:

```text
---------------------------------------------------------
|      TO DO       |    IN PROGRESS    |      DONE      |
---------------------------------------------------------
| Fix login page   | Build dashboard   | Setup database |
|                  |                   |                |
| Add dark mode    |                   | Create repo    |
|                  |                   |                |
---------------------------------------------------------
```

---

# Card Management

Users must be able to create new cards.

Each card should contain at minimum:

* Title
* Description
* Workflow status
* Created date
* Last updated date

Optional fields that may be implemented if useful:

* Priority
* Start Date
* Due Date
* Tags
* Notes

Example card:

```text
Title:
Build dashboard

Description:
Create the main dashboard layout and navigation.

Status:
In Progress

Priority:
Medium
```

---

# Create Cards

The user should be able to create a card from the interface.

A simple **Add Card** or **New Task** button should open a form.

The minimum required fields are:

```text
Title
Description
```

New cards should default to:

```text
Status: To Do
```

The card should immediately appear on the Kanban board after creation.

---

# Edit Cards

Clicking a card should allow the user to view and edit its details.

The user should be able to modify:

* Title
* Description
* Status
* Priority if implemented
* Start Date if implemented
* Due Date if implemented
* Tags if implemented

Changes should persist after refreshing the page.

---

# Delete Cards

Cards should be removable.

Deletion should require confirmation so a card is not accidentally deleted.

Example:

```text
Are you sure you want to delete this task?

[Cancel] [Delete]
```

**As implemented:** deleting moves the card to the **trash**, not out of the
database. Admins can delete any card; everyone else, AIs included, only
cards they created. A trashed card disappears from the board, the views,
epic progress and category counts, but keeps its comments and epic link.
Admins open **Trash** from the profile menu to **Restore** a card (it
returns to the end of its column) or **Delete forever**. Deleting forever,
one card or the whole trash, first copies the card and all its comments into
the activity log (`card.purge`), since it can't be undone in the app.

---

# Drag and Drop

Cards must support drag-and-drop movement between workflow columns.

Example:

```text
To Do
   |
   | drag
   v
In Progress
   |
   | drag
   v
Done
```

When a card is moved to another column, its status must automatically update.

For example:

```text
Card moved from:

To Do

to:

In Progress
```

The application should update the card's stored status to:

```text
in_progress
```

The new status must remain after the page is refreshed.

---

# Workflow

The initial application should support these statuses:

```text
todo
in_progress
done
```

Display names should be:

```text
To Do
In Progress
Done
```

Do not hard-code workflow logic throughout the entire application if it can reasonably be centralized.

The design should allow additional workflow columns to be added later.

Possible future workflows could include:

```text
Backlog
To Do
In Progress
Blocked
Testing
Done
```

The first version does not need a workflow editor.

---

# Card Ordering

Cards should have a defined order within each column.

Users should ideally be able to reorder cards inside the same column using drag and drop.

Example:

```text
TO DO

1. Fix authentication
2. Build dashboard
3. Add dark mode
```

If the user drags **Add dark mode** above **Fix authentication**, the new order should persist.

Card ordering should remain correct after refreshing the browser.

---

# Search

The header bar contains a search box, centered, with the **New Card** button next to it.

* Search matches a card's **title** or **description** (case-insensitive substring).
* While a search is active, non-matching cards are hidden in every column and column counts show `n of m`.
* If a search has no matches at all, a "no cards match" banner is shown above the columns.
* Pressing **Esc** in the box (or clearing it) restores the full board.
* Next to the search box, an **owner** filter and a **category** filter narrow the cards further. The category filter lists every category plus **No category** (cards without one). It keeps its selection when that category is renamed, and resets to **All categories** if it's deleted. The search box and both filters combine: a card must match all of them.
* The same search box also filters the [Table view](#table-view) and the [Calendar view](#calendar-view): matching rows/chips are the only ones shown.
* Filtering is client-side: the board already holds every card, so results update instantly with no extra requests. Hidden cards stay in the DOM, so drag-and-drop still works during a search and positions are computed over the full column order.

---

# Table View

Below the header bar, a tab strip switches between the three views:

* **Kanban** (default) — the column board with drag-and-drop.
* **Table** — every card as a row, in board order (workflow status, then position), with columns for Title, Status, Category, Priority, Start Date, Due Date, and Description.

* Clicking (or pressing **Enter** on) a row opens the same edit modal as a board card.
* The header search box filters the rows with the same title/description matching.
* With no cards at all the table shows a "No cards yet" hint; with a search that matches nothing it shows the same "no cards match" banner as the board.

---

# Calendar View

The **Calendar** tab shows one month at a time, with each card placed on its due date:

* The toolbar has **‹ / ›** month navigation and a **Today** button, with the month label (e.g. "August 2026") between them.
* A day shows up to three card chips (left edge colored by priority); a `+N more` toggle reveals the rest.
* Clicking a chip opens the same edit modal as a board card. Clicking an empty day opens the create modal with that due date pre-filled.
* Today's cell is highlighted; chips on past dates are flagged as overdue.
* The header search box filters chips with the same title/description matching; a search that matches nothing in the month shows the "no cards match" banner.
* Cards without a due date do not appear in the calendar.
* The active view is stored in the URL hash (`#kanban` / `#table` / `#calendar`), so reloading or using the browser back button lands on the view you were looking at.
* All views always show the same data; a card created, edited, or deleted in one view appears (or disappears) in the others.

---

# Categories

User-defined categories let you tag cards. Categories are stored in their own table; cards reference a category by name, and the backend keeps those references consistent when a category is renamed or deleted.

* A **Categories** button in the header bar opens a manager dialog: create categories, rename them inline (click **Rename**, edit, press **Enter** or blur), and delete them. Each entry shows how many cards currently use it, and deleting a category in use asks for confirmation and states that its cards will lose the tag (the cards themselves are never deleted).
* The card create/edit modal has a **Category** field listing every category (plus "No category"). Selecting "+ New category…" reveals an inline row to name and create a new one on the spot; saving the card is blocked until the new category has actually been added.
* Category names are trimmed, limited to 50 characters, and unique case-insensitively ("Work" and "work" are the same name).
* Renaming a category updates every card that uses it; deleting a category clears the tag from every card that used it.
* A card can only reference an existing category — creating or updating a card with an unknown category name is rejected with a 400.
* Category badges appear on board cards next to the priority badge and as a **Category** column in the Table view; the header search also matches a card's category name.
* Categories and their card counts persist in the same SQLite database as the cards, so they survive restarts.

---

# Data Persistence

Application data must persist between application restarts.

Do not store the board only in browser memory.

Use a database.

A simple relational database is preferred.

Possible options include:

```text
SQLite
PostgreSQL
```

For an initial personal application, SQLite is acceptable.

The database schema should be designed cleanly enough that migrating to PostgreSQL later would be reasonable.

The implementation uses SQLite (`data/kanban.db`, or `/app/data/kanban.db` on
the Docker volume). The [activity log](#activity-log) is a separate file,
`activity.log`, in the same folder.

---

# Suggested Data Model

A card could contain fields similar to:

```text
id
title
description
status
position
priority
start_date
due_date
created_at
updated_at
```

Example:

```text
id: 17
title: "Build dashboard"
description: "Create the main dashboard layout"
status: "in_progress"
position: 2
priority: "medium"
start_date: null
due_date: null
created_at: "2026-08-27T10:00:00"
updated_at: "2026-08-27T12:30:00"
```

The exact database implementation is up to the developer.

---

# User Interface

The interface should prioritize simplicity and readability.

The board should use most of the available screen width.

Example layout:

```text
+-------------------------------------------------------------+
| Personal Kanban      [ Search cards by title or description ]  + New Card |
+-------------------------------------------------------------+
| Kanban | Table
+-------------------------------------------------------------+

+----------------+----------------+----------------+
| TO DO          | IN PROGRESS    | DONE           |
|                |                |                |
| Card           | Card           | Card           |
|                |                |                |
| Card           | Card           |                |
|                |                |                |
+----------------+----------------+----------------+
```

Cards should visually look like individual objects and should clearly separate:

* Title
* Description preview
* Priority
* Due Date

Avoid excessive UI complexity.

---

# Responsive Design

The application should work well on a normal desktop browser.

Desktop is the primary target.

Reasonable tablet and mobile usability is desirable but does not need to be the main focus of the first version.

---

# Application Architecture

Keep the application architecture straightforward.

Separate major responsibilities where reasonable.

For example:

```text
Frontend
    UI
    Kanban board
    Drag and drop
    Card forms

Backend
    API
    Business logic
    Validation

Database
    Cards
    Workflow state
    Ordering
```

Avoid placing the entire application inside one very large source file.

Use a logical project structure.

---

# API

The frontend should communicate with the backend through a simple API.

At minimum the application should support operations equivalent to:

```text
GET    /api/cards
POST   /api/cards
GET    /api/cards/:id
PUT    /api/cards/:id
DELETE /api/cards/:id
```

There should also be a way to update card status and position when drag-and-drop occurs.

This could be implemented through the normal update endpoint or through an endpoint specifically designed for moving cards.

Example:

```text
PATCH /api/cards/:id
```

Request:

```json
{
  "status": "in_progress",
  "position": 2
}
```

The implemented API is:

```text
GET    /api/workflow          workflow columns in display order
GET    /api/cards             all cards, ordered by status and position
POST   /api/cards             create a card in "status" (defaults to the first column)
GET    /api/cards/<id>        fetch a single card
PUT    /api/cards/<id>        update card fields
PATCH  /api/cards/<id>        move a card (status and/or position)
DELETE /api/cards/<id>        move a card to the trash (admins: any card; others: cards they created)

GET    /api/categories        all categories, each with its card count
POST   /api/categories        create a category ("name", optional "color") admin
PUT    /api/categories/<id>   rename and/or recolor ("name", "color")     admin
DELETE /api/categories/<id>   delete a category (clears it from cards)     admin

GET    /api/auth/csrf         CSRF token for browser requests              public
POST   /api/auth/login        sign in (throttled, see below)               public
POST   /api/auth/logout       sign out
GET    /api/auth/me           the signed-in user and a fresh CSRF token
PATCH  /api/auth/me           change your own name and email

GET    /api/users             all accounts, with API key status            admin
POST   /api/users             create an account                            admin
PATCH  /api/users/<id>        role, active, password, name, email          admin
POST   /api/users/<id>/api-key  replace the user's API keys with a new one admin
GET    /api/users/active      id/username/name of active users (owner picker)

GET    /api/activity          recent activity, newest first (?limit=1-1000) admin
POST   /api/cards/<id>/revert {"changes": {field: [old, new]}} from a log entry    admin

GET    /api/trash             cards in the trash, newest first            admin
POST   /api/trash/<id>/restore  take a card out of the trash             admin
DELETE /api/trash/<id>        delete a trashed card for good              admin
DELETE /api/trash             empty the trash                             admin

GET    /api/epics             all epics with progress (card_count, done_count)
POST   /api/epics             create an epic ("title"; optional description, color, owner, status, start_date, due_date)
GET    /api/epics/<id>        one epic
PUT    /api/epics/<id>        edit any of those fields
DELETE /api/epics/<id>        delete an epic; its cards stay, unlinked    admin

GET    /api/cards/<id>/comments   comments on a card, oldest first
POST   /api/cards/<id>/comments   add a comment ("body", up to 2000 chars; @username mentions)
DELETE /api/comments/<id>         delete a comment (its author or an admin)
GET    /api/notifications         your newest notifications + unread count (?limit=1-100)
POST   /api/notifications/read    mark read: {"ids": [...]} or {} for all
```

Every `/api/` route except
`/api/auth/csrf` and `/api/auth/login` needs a signed-in session or an API key.

Success responses:

```text
GET    /api/cards             200 - list of card objects
GET    /api/cards/<id>        200 - card object
POST   /api/cards             201 - the created card
PUT    /api/cards/<id>        200 - the updated card
PATCH  /api/cards/<id>        200 - the moved card
DELETE /api/cards/<id>        204 - no body

GET    /api/categories        200 - list of category objects
POST   /api/categories        201 - the created category
PUT    /api/categories/<id>   200 - the renamed category
DELETE /api/categories/<id>   204 - no body
```

Error responses are always JSON with the message under an `error` key:

```text
400 - invalid or missing input (the field name is included in the message)
401 - not signed in, or an invalid API key
403 - admin-only action, or a missing/invalid CSRF token on a browser request
404 - unknown card id or unknown route
405 - unsupported method
429 - too many failed sign-ins (with a Retry-After header)
```

Card object:

```json
{
  "id": 1,
  "title": "Build dashboard",
  "description": "Create the main dashboard layout",
  "status": "in_progress",
  "position": 0,
  "priority": "medium",
  "category": "Work",
  "start_date": null,
  "due_date": null,
  "owner_id": 1,
  "owner_name": "admin",
  "created_by": 1,
  "creator_name": "admin",
  "created_at": "2026-08-27T10:00:00Z",
  "updated_at": "2026-08-27T12:30:00Z"
}
```

Field limits enforced by the backend:

```text
title         required, 1-200 characters
description   optional, max 5000 characters
status        one of: todo, in_progress, done
priority      one of: low, medium, high (or null)
start_date    YYYY-MM-DD (or null)
due_date      YYYY-MM-DD (or null)
position      non-negative integer, clamped to the end of the column
category      name of an existing category (or null/empty); unknown names are rejected with 400
```

Moving a card renumbers the affected column(s) densely from 0, so ordering stays gap-free after deletes and reorders.

Category object (as returned by the list and rename endpoints):

```json
{
  "id": 1,
  "name": "Work",
  "color": "blue",
  "card_count": 3,
  "created_at": "2026-08-27T10:00:00Z"
}
```

The POST response omits `card_count` (it is 0 by definition). Category names follow the same rules as above: required, trimmed, 1–50 characters, unique case-insensitively. `color` is one of `slate`, `red`, `orange`, `amber`, `green`, `teal`, `blue`, `indigo`, `purple`, `pink`. If it's left out on create, the least-used color is picked. Categories from before colors existed are `indigo`. Admins change a color with the swatch next to each category in the Categories dialog. Color changes are logged as `category.recolor`.

### API keys for programs and AI assistants

The same API can be driven by machines (scripts, AI agents) with an API key
instead of a browser session — no CSRF token required. Create, list, and
revoke keys with `flask --app app:create_app create-api-key|list-api-keys|revoke-api-key`,
or, as an admin, with **Create API key** / **Reset API key** in User Mgmt (the
new key is shown once). Each AI has its own regular-user account and key, so
its changes are attributed to it. The MCP server is started per AI through
`~/mcp/kanban/run.sh claude|local-ai`, which reads the key from
`~/.config/kanban/keys.env`. Full reference, including curl examples and an MCP server wrapper: see
[AI-API.md](AI-API.md).

---

# Validation

The backend must validate incoming data.

At minimum:

* Card title cannot be empty.
* Status must be a valid workflow status.
* Invalid card IDs should return an appropriate error.
* Invalid API requests should not crash the application.

Do not rely entirely on frontend validation.

---

# Error Handling

The application should provide understandable errors.

For example:

```text
Unable to create card.
Please try again.
```

Backend errors should return appropriate HTTP status codes.

Avoid exposing unnecessary stack traces or internal implementation details to the browser.

---

# User accounts and setup

The board requires a sign-in. Administrators manage accounts, categories,
and all cards. Users can create, edit, and move any card and use existing
categories, and delete (trash) cards they created, but cannot delete other
people's cards or manage categories or accounts. The
creator is recorded for new cards; cards from before accounts were introduced
remain attributed to “Unknown”. Accounts are deactivated rather than deleted
to preserve attribution. Role, password, and activation changes invalidate
the affected account's existing sessions.

Before upgrading, back up the SQLite database using SQLite's backup API or a
backup made while the application is stopped. Restore a backup by stopping
the application and replacing the configured database file. Test backups
before relying on them. Schema migration runs automatically on startup.

1. Copy `.env.example` to `.env` and replace `SECRET_KEY` with the output of
   `python -c 'import secrets; print(secrets.token_urlsafe(48))'`. Keep this
   value secret and stable across restarts; changing it signs everyone out.
2. Activate the project's virtual environment and run
   `flask --app app:create_app create-admin YOUR_USERNAME`. Enter a password
   of 12–256 characters when prompted. This command only works while the
   user database is empty; thereafter, administrators manage accounts in the
   application. Do not put passwords on the command line.
3. Start the app and sign in. The last active administrator cannot be
   deactivated or demoted. From **User Mgmt** in the profile menu, an
   administrator can create accounts, change roles, deactivate accounts, reset
   passwords, and create or reset API keys.

### Admin accounts in test deployments

The application does **not** create or reset a default Admin at startup. Create
the first Admin once for each new, empty database using the `create-admin`
command above. The command refuses to run if any users already exist. Restarts
that reuse the database preserve its existing accounts and passwords. If a
test deployment uses a fresh database, create a new Admin for that database;
don't assume credentials from another deployment will work.

The current `ai-sandbox` test deployment uses a separate database and its
own generated Admin password, kept in `admin-credentials.txt` in the
deployment folder on the box. That's accepted for this test box only; a
production deployment should keep credentials and API keys in a password
manager, not in files on the server. `deploy-verify.sh` takes the password
from `$KANBAN_PASSWORD` or prompts for it.

The default host is `0.0.0.0`, which listens on all network interfaces. Set
`HOST=127.0.0.1` for local-only access. For network access use HTTPS through a
properly configured production server/reverse proxy and set
`SESSION_COOKIE_SECURE=true`. The development server is not intended
for production. Sign-ins are throttled per client IP: 5 failures for one
username, or 20 in total, within 15 minutes return HTTP 429 until the window
passes. There is no self-service account recovery; apply access restrictions
at a trusted proxy before exposing the service to untrusted networks. Losing all administrator credentials
requires an offline database recovery procedure; protect backups accordingly.

# Security

Authentication and server-side role checks are required for application API access.

However, follow reasonable secure development practices.

At minimum:

* Validate user input.
* Do not directly construct SQL queries using untrusted input.
* Use parameterized database queries or an ORM.
* Do not expose unnecessary backend information.
* Do not store secrets directly in source code.
* Use environment variables for configuration when appropriate.

Authorization must also be enforced on the server, independently of the UI.

---

# Logging

The backend should provide basic useful logging.

Examples:

```text
Application started
Database initialized
Card created
Card updated
Card moved
Card deleted
Unexpected API error
```

Avoid excessive debug logging during normal operation.

## Epics

An **epic** is a larger piece of work, like "Garage remodel", that cards
belong to. Each card belongs to at most one epic. Categories still label
the kind of work; an epic groups the cards toward one goal, across
categories.

- **Anyone** signed in, AIs included, can create and edit epics. Only admins
  can delete one, and its cards stay on the board without an epic.
- Open **Epics** in the header to see every epic with a progress bar ("4 of
  7 done", counting cards in the last column), its owner and dates. Add an
  epic by title, then fill in its description, color, owner, dates and
  status. Mark it **Done** when finished; done epics are hidden unless **Show
  done** is ticked. **Show cards** filters the board to that epic.
- Put a card in an epic with the **Epic** field in the card window. Cards
  show the epic as a badge with a square mark (categories use a round dot),
  and the Table view has an Epic column.
- The **epic filter** in the header (All epics / one epic / No epic) works
  with the search box and the other filters, in all three views.
- New epics get the least-used color. Making someone an epic's owner
  notifies them through the bell. Epic changes are in the activity log
  (`epic.create`, `epic.update`, `epic.delete`; a delete keeps the epic and
  the ids of its cards).

## Comments and notifications

Open a card to see its **comments** under the form. Anyone signed in (AIs
included) can comment, and a comment's author or an admin can delete it.
Cards with comments show a 💬 count on the board.

Typing `@` in a comment suggests usernames. A mention of an active user is
highlighted and notifies them. The **bell** next to your name shows an
unread count and your recent notifications:

| Kind | When |
|---|---|
| mention | someone @mentioned you in a comment |
| comment | someone commented on a card you own (unless they also mentioned you) |
| assigned | a card was assigned to you |
| moved | someone moved a card you own to another column |
| epic_assigned | you were made the owner of an epic |

You're never notified of your own actions. Opening the bell marks
everything read; clicking an entry opens the card. The bell refreshes every
minute while the page is visible. Each user keeps their newest 200
notifications. A card in the trash hides its notifications until it's
restored; deleting it for good, or deleting a comment, removes them.
Comments are in the activity log (`comment.create`, `comment.delete`; a
deleted comment's text is kept there).

## Activity log

Every successful change to a card or category is appended to `activity.log`
(`activity.py`). Each line is one JSON object recording who made the change,
how they connected (`browser`, or `api-key:<key name>` for AIs and scripts),
the action, and the old and new value of each changed field. A card delete
also saves the whole card, so it can be recreated. Reads, failed requests and
updates that change nothing are not logged.

**Undo from the log.** In the Activity Log viewer, card edits and moves have a
**Revert** button that puts back that entry's old values. A field that has
been changed again since is left alone and named in the message, so a later
edit is never overwritten. A card delete has a **Restore** button that takes
the card out of the trash.

```json
{"ts": "2026-11-30T22:54:09Z", "user": "claude", "via": "api-key:claude", "action": "card.update", "card_id": 10, "title": "Key check (claude)", "changes": {"description": ["", "Activity log check via MCP, 2026-11-30"]}}
```

Actions: `card.create`, `card.update`, `card.move`, `card.delete` (to the
trash), `card.restore`, `card.revert`, `card.purge` (deleted for good; keeps the
card and its comments), `comment.create`, `comment.delete`, `epic.create`,
`epic.update`, `epic.delete`,
`category.create`, `category.rename`, `category.recolor`, `category.delete`, and `apikey.reset`
(an admin replaced a user's API key from User Mgmt; key prefixes only).

- **Location:** next to the database (`/app/data/activity.log` in Docker, on
  the data volume, so it survives redeploys). Override with `ACTIVITY_LOG_PATH`.
- **Size cap:** `activity.log` plus one older copy, `activity.log.1`, at most
  20 MB together (`ACTIVITY_LOG_MAX_BYTES`). Each file holds up to half of
  that. When the live file fills up, it replaces `activity.log.1`, and the
  oldest entries are dropped.
- **Safe with several workers:** every write takes a file lock
  (`activity.log.lock`), so gunicorn's worker processes don't interleave
  entries or rotate twice.
- **Never blocks a change:** if a log write fails, the change still goes
  through, and the error is reported on the app log.
- **Viewing it:** admins open **Activity Log** from the profile menu (under
  User Mgmt) to see the 500 most recent changes, filter them by user, and
  search them. The API is `GET /api/activity?limit=N` (admin only, newest
  first, up to 1000).
- **Reading the raw file:**
  `ssh ai-sandbox 'docker exec kanbanapp tail -n 50 /app/data/activity.log'`

---

# Configuration

Application configuration should be separated from application logic.

Configuration may include:

```text
Application port
Database path
Database connection
Debug mode
```

Environment variables may be used where appropriate.

Provide sensible development defaults.

The implemented configuration is:

```text
SECRET_KEY              signs sessions (required)       no default; 32+ random characters
SESSION_COOKIE_SECURE   HTTPS-only session cookie       default off
PORT                    listen port                     default 8080
HOST                    bind address                    default 0.0.0.0
DEBUG                   Flask debug mode                default off
DATABASE_PATH           SQLite database file            default data/kanban.db
ACTIVITY_LOG_PATH       activity log file               default activity.log next to the database
ACTIVITY_LOG_MAX_BYTES  cap for the log + its rotated copy  default 20971520 (20 MB)
```

A `.env` file in the project root is loaded if present (see `.env.example`), and real environment variables always take precedence. Everything except `SECRET_KEY` has a working default; the app refuses to start without a real `SECRET_KEY`.

---

# Setup

Requirements:

```text
Python 3.11 or newer
pip
```

Run from a clean system:

```text
1. Clone the repository.
2. python3 -m venv .venv
3. source .venv/bin/activate          (Windows: .venv\Scripts\activate)
4. pip install -r requirements.txt
5. cp .env.example .env, then set SECRET_KEY (see "User accounts and setup")
6. flask --app app:create_app create-admin YOUR_USERNAME
7. python app.py
8. Open http://localhost:8080 in a browser and sign in.
```

The database file (`data/kanban.db`) is created automatically on first start, so there is no separate database initialization step. The frontend is served by the same process, so there is no separate frontend server to start.

To reset the board, stop the app and delete the database file and `data/activity.log*`, then create a new admin (step 6).

To run the tests: `.venv/bin/python -m pytest -q` (see [TESTING.md](TESTING.md)).

The application should not depend on undocumented manual configuration.

---

# Development Expectations

When implementing this project:

1. Inspect the existing project directory before creating files.

2. Create a sensible directory structure.

3. Build the minimum working application before adding optional features.

4. Keep components modular.

5. Avoid unnecessary frameworks, dependencies, or infrastructure.

6. Do not introduce cloud services unless there is a clear reason.

7. Use maintained libraries rather than implementing common functionality from scratch.

8. Include comments where the reasoning is not obvious, but do not over-comment simple code.

9. Handle errors rather than assuming every operation succeeds.

10. Ensure card state persists correctly after browser refreshes and application restarts.

---

# Implementation Order

Build the application in approximately this order:

## Phase 1 — Project Foundation

Create the project structure and application startup process.

Verify that the application can start successfully.

---

## Phase 2 — Database

Create the database schema for cards.

Implement:

```text
Create card
Read cards
Update card
Delete card
```

Verify persistence.

---

## Phase 3 — API

Create the backend endpoints needed by the frontend.

Test CRUD operations independently of the UI.

---

## Phase 4 — Kanban Interface

Create the three workflow columns:

```text
To Do
In Progress
Done
```

Load cards from the backend and display them in the correct columns.

---

## Phase 5 — Card Management

Implement:

```text
Create card
Edit card
Delete card
View card details
```

---

## Phase 6 — Drag and Drop

Implement drag and drop between columns.

Moving a card must update the backend.

Verify that moved cards remain in the correct column after refreshing the page.

---

## Phase 7 — Card Ordering

Allow cards to be reordered within columns.

Persist card positions in the database.

---

## Phase 8 — Polish

Improve:

* Layout
* Error handling
* Loading states
* Form validation
* Empty-board states
* Basic accessibility

---

# Definition of Done

Version 1 is considered complete when all of the following work:

* [x] Application starts from documented instructions.
* [x] Database initializes correctly.
* [x] User can create a card.
* [x] New cards appear under **To Do**.
* [x] User can edit a card.
* [x] User can delete a card.
* [x] User can drag a card from **To Do** to **In Progress**.
* [x] User can drag a card from **In Progress** to **Done**.
* [x] User can move cards backwards through the workflow.
* [x] Card status persists after browser refresh.
* [x] Card status persists after application restart.
* [x] Cards can be reordered within a column.
* [x] Card ordering persists.
* [x] Invalid requests are handled gracefully.
* [x] Backend performs input validation.
* [x] README explains how to install and run the project.

---

# Future Features

Do not implement these unless the core application is complete.

Potential future additions include (already built: user accounts,
authentication, dark mode, categories as labels, search and owner filters, and
an activity history):

```text
Multiple boards
Projects
Custom workflow columns
Card comments
Attachments
Recurring tasks
Subtasks
Card dependencies
Archive
Board statistics
Due-date notifications
```

Design the initial application so these features could reasonably be added later without requiring the entire application to be rewritten.

---

# Primary Development Principle

Prioritize a small, functional, maintainable application over a large application with unnecessary complexity.

The first milestone is simple:

**Create cards, display them on a Kanban board, drag them between To Do, In Progress, and Done, and persist all changes.**
