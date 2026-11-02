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
POST   /api/cards             create a card (defaults to the first column)
GET    /api/cards/<id>        fetch a single card
PUT    /api/cards/<id>        update card fields
PATCH  /api/cards/<id>        move a card (status and/or position)
DELETE /api/cards/<id>        delete a card

GET    /api/categories        all categories, each with its card count
POST   /api/categories        create a category ("name": "Work")
PUT    /api/categories/<id>   rename a category ("name": "Career")
DELETE /api/categories/<id>   delete a category (clears it from cards)
```

Success responses:

```text
GET    /api/cards             200 - list of card objects
GET    /api/cards/<id>        200 - card object
POST   /api/cards             200 - the created card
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
404 - unknown card id or unknown route
405 - unsupported method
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
  "card_count": 3,
  "created_at": "2026-08-27T10:00:00Z"
}
```

The POST response omits `card_count` (it is 0 by definition). Category names follow the same rules as above: required, trimmed, 1–50 characters, unique case-insensitively.

### API keys for programs and AI assistants

The same API can be driven by machines (scripts, AI agents) with an API key
instead of a browser session — no CSRF token required. Create, list, and
revoke keys with `flask --app app:create_app create-api-key|list-api-keys|revoke-api-key`.
Full reference, including curl examples and an MCP server wrapper: see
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
categories, but cannot delete cards or manage categories or accounts. The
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
   deactivated or demoted. An administrator can reset another user's password
   from the Users screen.

### Admin accounts in test deployments

The application does **not** create or reset a default Admin at startup. Create
the first Admin once for each new, empty database using the `create-admin`
command above. The command refuses to run if any users already exist. Restarts
that reuse the database preserve its existing accounts and passwords. If a
test deployment uses a fresh database, create a new Admin for that database;
don't assume credentials from another deployment will work.

The current `ai-sandbox` test deployment uses a separate database and a
generated Admin password, stored in `admin-credentials.txt` inside that
deployment's directory with restricted permissions. This file is specific to
that deployment, is not part of the application, and must not be committed.
Other deployments should manage their own credentials securely.

The default host is `0.0.0.0`, which listens on all network interfaces. Set
`HOST=127.0.0.1` for local-only access. For network access use HTTPS through a
properly configured production server/reverse proxy and set
`SESSION_COOKIE_SECURE=true`. The development server is not intended
for production. There is no built-in login rate limiting or account recovery;
apply access restrictions and rate limiting at a trusted proxy before exposing
the service to untrusted networks. Losing all administrator credentials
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
PORT           listen port                     default 8080
HOST           bind address                    default 0.0.0.0
DEBUG          Flask debug mode                default off
DATABASE_PATH  SQLite database file            default data/kanban.db
```

A `.env` file in the project root is loaded if present (see `.env.example`), and real environment variables always take precedence. Every value has a working default, so no configuration is required to start the app.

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
5. python app.py
6. Open http://localhost:8080 in a browser.
```

The database file (`data/kanban.db`) is created automatically on first start, so there is no separate database initialization step. The frontend is served by the same process, so there is no separate frontend server to start.

To reset the board, stop the app and delete the database file.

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

Potential future additions include:

```text
Multiple boards
Projects
Custom workflow columns
User accounts
Authentication
Card comments
Attachments
Labels
Filters
Dark mode
Activity history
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
