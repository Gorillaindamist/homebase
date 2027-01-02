# Homebase design and reference

This is the original design spec Homebase was built from, kept up to date as a
reference for how each feature behaves. For setup, start with the
[README](../README.md). The project history is in [CHANGELOG.md](../CHANGELOG.md).


## Project Goal

Build Homebase: a lightweight, self-hosted personal Kanban-style task board for managing tasks and small projects.

The application should provide a visual workflow similar to Jira or Monday.com, but with a much simpler interface focused on personal use.

The core workflow is:

**To Do → In Progress → Done**

Users should be able to create cards, organize them into workflow columns, and drag cards between columns as work progresses.

---

---

# Tech Stack

```text
Backend     Python 3.11+, Flask (application factory in homebase/app.py)
Database    SQLite via the standard library sqlite3 module, auto-initialized
Frontend    Vanilla HTML, CSS, and JavaScript - no build step
Drag & drop SortableJS 1.15.3, vendored at homebase/static/js/vendor/sortable.min.js
```

The application is self-contained: no external services, and no build tools. The only required setting is `SECRET_KEY`.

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
Admins open the **Attic** (Tasks → **Attic**) and pick **Trash** to **Restore** a card (it
returns to the end of its column) or **Delete forever**. Deleting forever,
one card or the whole trash, first copies the card and all its comments into
the activity log (`card.purge`), since it can't be undone in the app.

---

# Drag and Drop

Cards must support drag-and-drop movement between workflow columns.

On touch screens a card must be held briefly (200 ms) before it can be dragged; a swipe that starts on a card scrolls the page instead. Mouse drags start immediately.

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

The top bar contains the search box, **Filters**, **Categories** (admins) and **+ Capture** (Task, Note, Reminder). There's no Projects button: projects open from Home's **Active projects** (*All projects*), and on phones from **More**.

* As you type, a dropdown (`static/js/core/search.js`) lists matching **tasks** (title, description, category, project or status; titles first), then matching **notes** under a *Notes* heading (yours and shared ones not yet started; fetched when the box gets focus). Picking a task opens it on the board; picking a note opens it on Notes. Arrow keys and **Enter** work too.
* Search filters a card's **title** or **description** (case-insensitive substring) in the task views.
* While a search is active, non-matching cards are hidden in every column and column counts show `n of m`.
* If a search has no matches at all, a "no cards match" banner is shown above the columns.
* Pressing **Esc** in the box (or clearing it) restores the full board.
* Next to the search box, an **owner**, a **category** and an **epic** filter narrow the cards further. The category filter lists every category plus **No category** (cards without one). It keeps its selection when that category is renamed, and resets to **All categories** if it's deleted. The search box and the filters combine: a card must match all of them. Filters start fresh on every visit.
* **On phones** (700px wide or less) search and **Filters** are opened from **More** in the bottom bar. Filters opens a panel from the bottom of the screen with the same Owner, Category and Epic pickers and **Clear filters** (`static/js/core/filter-panel.js`). The panel moves the same `<select>` elements, so filtering works the same at any width.
* The same search box also filters the [Table view](#table-view) and the [Calendar view](#calendar-view): matching rows/chips are the only ones shown.
* Filtering is client-side: the board already holds every card, so results update instantly with no extra requests. Hidden cards stay in the DOM, so drag-and-drop still works during a search and positions are computed over the full column order.


## Minimizing columns

* Each column header has a chevron button that **minimizes** the column to just its header row (chevron, name and card count), sized to fit and sitting at the top of the board, so the other columns get the space. Click the chevron or the header to expand it again. At 860px and narrower, where the board shows one column at a time, columns have no chevron.
* A minimized column still accepts drops: a card dragged onto the strip goes to the end of that column.
* Which columns are minimized is remembered per browser (`localStorage` key `homebase.collapsedColumns`), not per account.

---

# Table View

Below the header bar, a tab strip switches between the views. On a narrow screen it scrolls sideways, and the chosen tab is scrolled into sight.

These are the default order; each person can change it (see their settings below).

* **Home** (the default first tab, where Homebase opens) — what concerns you (see [Home tab](#home-tab)), including **Needs your decision** (scan findings to accept or dismiss, see [api.md](api.md#automated-findings-scanners)).
* **Notes** (`#notes`; `#ideas` still works) — sticky notes for things you might do, before they're tasks (see [api.md](api.md#notes)). Each is private or shared. Open notes sit on a free canvas: drag them anywhere and they stay there, in a layout each person keeps for themselves; on a phone they're a list in the canvas's reading order, and a note's saved spot is ignored there. **Start it** turns one into a task or, for a bigger idea, a project; **Not now** parks it under Someday. The header search lists matching notes too.
* **Tasks** — a switch between **List** (tasks grouped by project, with the tap-to-advance circle), **Board** (`#kanban`, the column board with drag-and-drop), **Table** (`#table`, below) and the **Attic**.
* **Collections** — photos (see [Collections](#collections-photos)).
* **Calendar** — dated tasks by month, week, day or agenda (see [Calendar View](#calendar-view)).
* **Systems** (admins) — Homebase itself and the systems you run (see [Server status](#server-status)).

A **first-run tour** (`static/js/core/tour.js`) shows each person the left column
tab by tab, then the top row, once (`tour_done`); steps with nothing on screen are
skipped, so phones get the bottom bar. An admin's first click on the avatar starts
a short tour of Settings, User Mgmt and the Activity Log (`account_tour_done`).
**Settings → Show the tour again** brings back both. Dashboard screens never get it.

Each person's own settings are saved to their account, so they follow them to
every device (`homebase/features/preferences.py`, one validator per key):

* **Tab order** (`tab_order`): **More → Edit bottom bar** on a phone, or the
  cog on Home. The first tab is where Homebase opens.
* **Home layout** (`home_layout`): Home's cog, one arrangement per column count.
* **Removed widgets** (`home_hidden`): × on a widget while arranging; the bar at
  the top adds it back. One list for every screen size.
* **Systems order** (`systems_order`): the cog on Systems; Home's list follows it.
* **Avatar** (`avatar_text`, `avatar_color`): **Settings → Profile**. One to
  three letters (empty: the first letter of your name) and any colour (unset:
  the theme's). Only you see it; it isn't shown to anyone else.

**Themes** (avatar menu → **Themes**) are kept per browser instead
(`localStorage` key `homebase.theme`), applied by an inline script before the
page draws, so there is no flash. A picker shows each one with five swatches:
Workshop Light, Workshop (dark), Deep Ocean, Evergreen, Ember, Obsidian, Frosted
Glass and Frosted Glass Dark. All but Workshop Light and Frosted Glass are dark:
`data-theme="dark"`, and the palettes add `data-palette` on the page, so every
dark-mode rule still applies. The two **Frosted Glass** themes (after Wessam
Lauf's MIT-licensed Home Assistant theme) have a see-through `--surface`;
`css/glass.css` blurs the sidebar, top bar, big panels and popups over a colour
wash or your wallpaper, and turns them solid without `backdrop-filter` or with
reduced transparency. A **dashboard account's** theme is set by an admin in
User Mgmt instead (its `theme`, see [api.md](api.md#dashboard-accounts-a-shared-screen)). Each sets nine base colours in
`css/base.css` and a shared block works out the rest. The sign-in page follows
the same choice (`static/js/core/theme.js`).

Each theme has two colours: the **primary** is for what you can click and where
you are (buttons, links, the open tab), the **secondary** for information (My
day's ring, Momentum, owner badges). Amber is left for warnings.

**Color intensity**, in the same dialog and also per browser (`homebase.intensity`,
`data-intensity` on the page), sets how strong the gradient on raised boxes is:
Minimal 0%, Subtle 5%, Balanced 10% (the default) or Vibrant 20%.

The **Attic** isn't a tab: it's the fourth view of **Tasks** (List | Board | Table | Attic). It holds **Archived** cards
(old Done cards, see [api.md](api.md#archive)) and, for admins, the **Trash**. Old
`#archive` links open it. The **Hall of Accomplishments** isn't a tab either
(see [Hall of Accomplishments](#hall-of-accomplishments-and-achievements)).

In the Table view:

* Clicking (or pressing **Enter** on) a row opens the same edit modal as a board card.
* The header search box filters the rows with the same title/description matching.
* Clicking a column heading sorts by it: ascending, then descending, then back to board order (`aria-sort` and an arrow on the heading; empty cells always last; status in workflow order, priority Low → High). The sort lasts until the page reloads.
* Every row is one line: long titles and descriptions end in "…" with the whole text on hover, and badges don't wrap. On phones the rows are cards and wrap as usual.
* With no cards at all the table shows a "No cards yet" hint; with a search that matches nothing it shows the same "no cards match" banner as the board.

---

# Calendar View

The **Calendar** tab has four views, picked with the **Month / Week / Day / Agenda** switch in its toolbar (remembered in that browser). A card is planned on every day from its start date to its due date, or on its one date when only one is set:

* **Month** draws each card as a bar across the days it spans. Clicking a day's number opens that day in the Day view; clicking anywhere else in the day opens the create modal with that start date. On a computer the month fits the window exactly (5- and 6-week months alike); a week with more bars than fit shows **+N more** on each day with hidden bars, which opens that day (`fitMonth`, refitted by a ResizeObserver). Phones keep their natural height and show every bar.
* **Week** shows Sunday to Saturday as seven columns (one list on phones), each listing every card planned that day in full: title, status, priority and owner, and where the day sits in the card's span (Starts, Due, Ongoing). Clicking a day's heading opens it in the Day view.
* **Day** lists every card planned that day, with its epic, category and description as well, side by side where they fit.
* **Agenda** covers four weeks from the day shown: only the days with something planned, each a list, side by side where they fit. A card spanning several days is listed once. When today is in the four weeks, open cards overdue from before come first, under **Overdue**.
* **‹ / ›** move by the month, week, day or four weeks shown, and **Today** comes back to today. The label between them names the period (e.g. "August 2026", "Nov 29 – Dec 5, 2026", "Friday, December 4, 2026").
* In Week and Day, each day has **+ Add card**, which opens the create modal with that start date.
* Clicking a card opens the same edit modal as a board card. Today is highlighted; cards whose due date has passed are flagged as overdue.
* The header search box and filters narrow every view with the same matching as the board; a search that matches nothing in the period shown says so.
* Cards with neither a start nor a due date do not appear in the calendar.
* The active view is stored in the URL hash (`#home` / `#notes` / `#tasks` / `#kanban` / `#table` / `#attic` / `#collections` / `#calendar` / `#systems` / `#settings`; old `#automation`, `#archive` and `#ideas` links still land), so reloading or using the browser back button lands on the view you were looking at. With no hash, Home opens.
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

The implementation uses SQLite (`data/homebase.db`, or `/app/data/homebase.db` on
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
| Home        | [ Search tasks and notes ] Filters Categories + Capture  🔔 (S) |
| Notes       +---------------------------------------------------------------+
| Tasks       |  List | Board | Table | Attic                                 |
| Collections |                                                               |
| Calendar    |                                                               |
| Systems     |                                                               |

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

**Accent stripe.** Anything that looks like a card (Kanban cards, idea tiles,
Automation findings, archived and trashed cards)
has a 4px colored bar across its top: its category's color, or the theme's
primary color without a category. It comes from one place, `Homebase.accentTop(element,
category)` in `app.js` with the styles in `css/accent.css`; use it for any new
card-like element so they stay consistent. The other UI conventions (spacing,
alignment, depth, headings with a switch, screen sizes, personal settings) are
in [CONTRIBUTING.md](../CONTRIBUTING.md#ui-conventions).

**Depth.** Cards and panels look raised: a lit top edge, a solid lower edge and
a soft shadow. A card you can click rises when pointed at, and dialogs, menus
and other popups float highest. The three levels are set once per light and
dark in `css/base.css`, so every theme has them.

**Morph.** Clicking a card, idea, table row, calendar entry or a card on Home
grows it into its dialog; closing or saving shrinks it back, into its new place
if it moved (`Homebase.morph` in `core/dialog.js`, with the browser's View
Transitions). Without browser support, or with reduced motion, the dialog just
opens.

**Changing page.** The old page sinks back and fades while the new one comes
forward, and the sidebar's highlight glides to the new tab (250 ms, `Homebase.motion.page` in
`core/motion.js`). On Home and Systems the boxes also rise into place one after
another, in reading order (25 ms apart, all within 450 ms; `Homebase.motion.cascade`). With reduced motion the page just changes.

---

# Responsive Design

The application should work well on a normal desktop browser.

Desktop is the primary target.

Reasonable tablet and mobile usability is desirable but does not need to be the main focus of the first version.

Since then, phones (700px and narrower) get a bottom bar instead of the sidebar,
dialogs that fill the screen, the Table as cards and the filter panel (see
[Search](#search)). At 860px and narrower the board is a sideways strip, one
column at a time. Wide monitors are filled too: every page uses the whole width,
and lists of cards flow into as many columns as fit.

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

Inside, the code still says
cards, epics and ideas; `homebase/api_names.py` gives them the app's words
outside: `/api/tasks`, `/api/projects` and `/api/notes` (plus
`/api/archive/projects` and `/api/automation/tasks/…`) are sent on to these
routes, with JSON fields renamed both ways (`task_id` ↔ `card_id`, `project` ↔
`epic`…). The old paths answer exactly as before; the web page still uses them.
[api.md](api.md) documents the new names.

The implemented API, by its route names:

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
GET    /api/preferences       your own settings (tab_order, home_layout, home_hidden, avatar_text, avatar_color)
PATCH  /api/preferences       change some of them; null resets one

GET    /api/users             all accounts, with API key status            admin
POST   /api/users             create an account                            admin
PATCH  /api/users/<id>        role, automation, active, password, name, email  admin
GET    /api/users/<id>/api-keys  the account's keys, and every permission  admin
POST   /api/users/<id>/api-keys  add a key with a name and permissions     admin
PATCH  /api/api-keys/<id>     rename a key or change its permissions       admin
DELETE /api/api-keys/<id>     revoke one key                               admin
GET    /api/users/active      id/username/name of active users (owner picker)

GET    /api/activity          recent activity, newest first (?limit=1-1000) admin
GET    /api/status            database size, disk (with photos_bytes, homebase_bytes), counts, uptime, installed commit  admin
GET    /api/status/certificate  what AIs should trust: the self-signed certificate or your CA's  admin
POST   /api/status/certificate/request  a signing request for your own CA  admin
PUT    /api/status/certificate  install your own ("certificate", optional "key", "ca")  admin
DELETE /api/status/certificate  back to the self-signed one                admin
POST   /api/status/certificate/ca  make Homebase's own CA (used after a restart)  admin
DELETE /api/status/certificate/ca  back to self-signed after a restart     admin
POST   /api/status/check-update  compare the installed commit with GitHub  admin
GET    /api/status/update     progress or last result of an update        admin
POST   /api/status/update     ask the host to install the latest main      admin
POST   /api/status/restart    restart the app, not the machine (Docker)    admin
POST   /api/cards/<id>/revert {"changes": {field: [old, new]}} from a log entry    admin

GET    /api/trash             cards in the trash, newest first            admin
POST   /api/trash/<id>/restore  take a card out of the trash             admin
DELETE /api/trash/<id>        delete a trashed card for good              admin
DELETE /api/trash             empty the trash                             admin

GET    /api/archive           archived cards, newest first (?q=&limit=&offset=)
POST   /api/cards/<id>/archive    archive a card in Done
POST   /api/archive/<id>/restore  back to the end of its column
GET    /api/archive/epics     archived epics, newest first
POST   /api/epics/<id>/archive    archive an epic and its cards, if all are in Done
POST   /api/epics/<id>/restore    bring back an epic and the cards archived with it
GET    /api/archive/purge-preview what a purge would delete (?before=YYYY-MM-DD)  admin
POST   /api/archive/purge     export, then delete, cards archived before a date   admin
GET    /api/archive/exports   purge exports                                       admin
GET    /api/archive/exports/<name>  download one                                  admin

POST   /api/automation/report scan findings (see api.md)
POST   /api/automation/cards/<id>/review   accept a finding onto the board
POST   /api/automation/cards/<id>/dismiss  dismiss a finding, or undo it
GET    /api/systems           watched tools and their health                      admin
*      /api/integrations      connect, test, change and remove tools (see api.md) admin

GET    /api/epics             all epics with progress (card_count, done_count, finished_at)
GET    /api/achievements      your hidden achievements, and the Hall's counts
POST   /api/epics             create an epic ("title"; optional description, color, owner, status, start_date, due_date)
GET    /api/epics/<id>        one epic
PUT    /api/epics/<id>        edit any of those fields
DELETE /api/epics/<id>        delete an epic; its cards stay, unlinked    admin

GET    /api/cards/<id>/comments   comments on a card, oldest first
POST   /api/cards/<id>/comments   add a comment ("body", up to 2000 chars; @username mentions)
DELETE /api/comments/<id>         delete a comment (its author or an admin)
GET    /api/notifications         your newest notifications + unread count (?limit=1-100)
POST   /api/notifications/read    mark read: {"ids": [...]} or {} for all

GET    /api/cards/<id>/watchers           a card's watchers
POST   /api/cards/<id>/watchers           watch it ({}), or add someone ({"user_id"})
DELETE /api/cards/<id>/watchers/<user>    stop watching / remove a watcher (see Watchers)

GET    /api/reminders             your reminders (?done=1, ?card_id=)
POST   /api/reminders             add one ("title", "remind_on"; optional note, repeat, card_id)
PATCH  /api/reminders/<id>        edit, snooze (remind_on), or tick off ("done")
POST   /api/reminders/<id>/card   turn it into a card you own
DELETE /api/reminders/<id>        delete it
GET    /api/home/activity         others' changes to cards you own or watch (?limit=1-50)
GET    /api/home/my-day           today's tasks: total, in progress, completed, remaining
GET    /api/home/momentum         your cards finished each day this week, against last week

GET    /api/ideas                 your ideas and everyone's public ones (?scope=all|mine)
POST   /api/ideas                 add one ("title"; optional notes, category, size, private, for)
GET    /api/ideas/<id>            one idea (someone else's private one answers 404)
PUT    /api/ideas/<id>            edit your own (title, notes, category, size, private, status)
PUT    /api/ideas/<id>/position   where it sits on your canvas ({"x": 0-1, "y": px})
POST   /api/ideas/<id>/start      make a card, or {"as": "epic"} an epic, from your own
DELETE /api/ideas/<id>            delete your own (admins: also someone's public one)

GET    /api/push/config           whether phone notifications are on here     browser
POST   /api/push/subscribe        register this browser for notifications    browser
GET    /api/push/devices          your devices                               browser
PATCH  /api/push/devices/<id>     rename one, or hide notification text      browser
DELETE /api/push/devices/<id>     stop notifications to one                  browser
GET    /api/push/preferences      which kinds reach your phones              browser
PUT    /api/push/preferences      change them ({type: true/false})           browser
POST   /api/push/test             a test notification to this browser        browser
```

Every `/api/` route except
`/api/auth/csrf` and `/api/auth/login` needs a signed-in session or an API key.
"admin" means an administrator signed in with a password; "browser" means any
account signed in with a password (API keys are refused). API keys always have
regular-user rights, even when their account is an administrator.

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
revoke keys with `flask --app app:create_app create-api-key|list-api-keys|revoke-api-key` (revoke takes the key's prefix, since names can repeat),
or, as an admin, with **API keys** in User Mgmt (the new key is shown once).
An account can have several, each with its own permissions (`read`, `cards`, `epics`,
`ideas`, `reminders`, `reports`; see `features/api_keys.py`). A change no permission
covers is refused, so a new feature starts closed to them. Each AI has its own regular-user account and key, so
its changes are attributed to it. A key never has administrator rights, so
promoting an account doesn't promote its key. Each AI calls the API directly, loading its
key from `~/.config/homebase/keys.env`. Full reference, including curl examples: see
[api.md](api.md).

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
   deactivated or demoted. From **Settings → User Mgmt**, an
   administrator can create accounts, change roles, deactivate accounts, reset
   passwords, manage API keys and pick a dashboard's theme. It opens on the
   **Active** tab; deactivated accounts are on the **Deactivated** tab, where
   they can be activated again. **All | Admins | Users | Automation |
   Dashboards** narrows either tab by role. **Automation** is extra, on top of the role (`users.automation`),
   for a person who may use the Ansible server's jobs, never an AI: an account with API keys can't have it, and it can't
   get any.

### Admin accounts in test deployments

The application does **not** create or reset a default Admin at startup. Create
the first Admin once for each new, empty database using the `create-admin`
command above. The command refuses to run if any users already exist. Restarts
that reuse the database preserve its existing accounts and passwords. If a
test deployment uses a fresh database, create a new Admin for that database;
don't assume credentials from another deployment will work.

Keep admin passwords and API keys in a password manager, not in files on the
server. `scripts/deploy-verify.sh` takes the password from `$HOMEBASE_PASSWORD` or
prompts for it.

The default host is `0.0.0.0`, which listens on all network interfaces. Set
`HOST=127.0.0.1` for local-only access. To encrypt network access, turn on
[HTTPS](#https), or use a reverse proxy and set `SESSION_COOKIE_SECURE=true`.
The development server is not intended
for production. Sign-ins are throttled per client IP: 5 failures for one
username, or 20 in total, within 15 minutes return HTTP 429 until the window
passes. A browser that has signed in to an account before gets a signed
`known_device` cookie (a year, ended by a password, role or active change), and
its failures for that account count on their own instead of with its IP, so
others at the same address (rootless Docker, a proxy) can't lock it out. The
cookie never signs anyone in. There is no self-service account recovery; apply access restrictions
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
  done** is ticked. **Show cards** opens the Kanban board filtered to that epic.
- **+ Add card** on an epic in the Epics dialog opens a new card already in it,
  and brings you back to the epic afterwards for the next one. Or put any card
  in an epic with the **Epic** field in the card window. Cards
  show the epic as a badge with a square mark (categories use a round dot),
  and the Table view has an Epic column.
- **Archive** moves an epic and its cards to the Attic. All of its cards
  must be in Done first; cards in the trash don't count. **Restore epic** there
  brings back the epic and the cards archived with it. If one of its cards
  returns to the board some other way, the epic comes back too. A purge deletes
  archived cards, never epics; admins can delete those in the Attic.
- The **epic filter** in the header (All epics / one epic / No epic) works
  with the search box and the other filters, in Kanban, Table and Calendar.
- New epics get the least-used color. Making someone an epic's owner
  notifies them through the bell. Epic changes are in the activity log
  (`epic.create`, `epic.update`, `epic.archive`, `epic.unarchive`, `epic.delete`; a delete keeps the epic and
  the ids of its cards).

## Editing at the same time

The card and epic edit forms send only the fields you changed, with the values they showed you
(`expected`). Changes others made to the other fields stay. If someone changed the
same field after you opened the page, nothing is saved, and the form stays open
with a message (`409`), so you can copy your text and open it again.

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
| automation | a scan report created a card for you |
| watch | something changed on a card you watch: a comment, a move, a new owner or due date |
| watch_added | someone added you as a watcher of a card |
| reminder | one of your reminders has come due (snooze it from the bell) |
| due | a card you own and haven't finished is due tomorrow, today, or up to 7 days ago |
| certificate | admins: the HTTPS certificate expires within 30 days, within 7 days, or has expired |

You're never notified of your own actions, and one change notifies you once
(an owner or mention notice wins over a watch notice). `reminder` and `due`
notices, like `certificate`, are added when the bell asks for news, so they
need no background job; they appear only once someone has Homebase open. Opening the bell marks
everything read; clicking an entry opens the card. The bell refreshes every
minute while the page is visible. Each user keeps their newest 200
notifications. A card in the trash hides its notifications until it's
restored; deleting it for good, or deleting a comment, removes them.
Comments are in the activity log (`comment.create`, `comment.delete`; a
deleted comment's text is kept there).

## Watchers

A card's **Watchers** (in its dialog, above your reminders and the comments)
hear about its comments, column moves, owner changes and due date changes,
besides its owner. Whoever creates a card watches it; upgrading to this version
made creators watch their existing open cards, once. Anyone can **Watch** a
card or add someone else (who gets a notice). A watcher can be removed by
themselves, the card's creator, whoever added them, or an admin. Deactivated
accounts aren't notified. Stored in `card_watchers`
(`homebase/features/watchers.py`); card objects carry `watcher_ids`.

## Reminders

Reminders are private: nobody else sees yours, admins included, and an API key
sees only its own account's. Each has a title, a date, an optional note, and
optionally a **repeat** (daily, weekly, monthly, yearly) and a **card**.

* Add them on Home, or under **My reminders** in a card. Pick the date from
  the calendar button (it starts on today); the chosen day shows beside it.
* Ticking a reminder off finishes it, or, for a repeating one, moves it to its
  next date. Repeats count from the date the schedule started, so a monthly
  reminder on the 31st falls on the last day of shorter months and returns to
  the 31st.
* **Snooze** (Tomorrow, Next week, or **Calendar** for a date) moves it without changing its
  schedule, from Home or from its bell notice.
* **Make card** opens a New card dialog filled in from the reminder (yours, due
  on its date, the note as the description). Nothing is made until **Create
  card**; Cancel leaves the reminder as it was.
* Home lists reminders finished in the last week, with **Undo**.

The bell notifies once when a reminder comes due (`notified_at` records it, so
pruning old notifications never brings one back). Stored in `reminders`
(`homebase/features/reminders.py`; dates in `static/js/core/dates.js`).

## Home tab

The first tab, and the one that opens by default. Four number tiles (open
cards, due/overdue, automation findings, unread notifications), then these
widgets for the signed-in user (`views/home.js`; `preferences.WIDGETS` lists
them and must match):

* **My day:** today's tasks, how many are in progress and how many you finished,
  with a ring for the share that's done. Today's tasks are your cards in
  progress (whenever they're due), your cards and reminders due today or
  overdue, and what you finished today. The server counts them all for one
  date, its own (`TIMEZONE`), in `features/my_day.py`; the widget says so when
  the browser is on another date.
* **Needs your attention:** your reminders and your unfinished cards coming
  due, grouped Overdue / Today / Coming up, with the add form and **Done
  recently** underneath.
* **My open cards**, by column.
* **Watching:** cards you watch but don't own.
* **Active epics** with their progress.
* **Systems** (admins, once a scanner names a `system`): a light per watched
  tool: green, yellow (an alert), red (critical) or grey (stopped reporting).
  Clicking one opens its own page (`#systems/<name>`). The **Systems** tab
  (`#systems`, admins) has a window per system with its address and two facts,
  which opens the same page (`views/systems.js`, `automation.list_systems`).
  Under the windows, a table of the servers Ansible checked for updates; with a
  Proxmox report it becomes one row per guest, with snapshots, next expiry and
  last backup beside the updates, then storage
  ([integrations.md](integrations.md)). An Ansible server's page has **Jobs**:
  previews an admin or a user with Automation asks for (all such a user sees of Systems),
  which the server's checker takes when it asks. A preview that worked can be approved to
  run for real, if the server's own file allows that job to
  (`features/jobs.py`, `tools/ansible_jobs.py`).
  All update every minute.
* **Automation inbox:** findings waiting for review.
* **Ideas:** your open ones.
* **Recent activity:** unread notifications, and what other people did to
  cards you own or watch, from the activity log, but only the action, who,
  when and which fields, never comment text or old values
  (`GET /api/home/activity`).
* **Momentum:** the cards you finished each day this week (Monday first) and
  the change from the same point last week. No streaks: a day off costs
  nothing, and a slower week shows no percentage instead of a red one. A card
  counts for its owner, else whoever moved it to Done (`cards.completed_at` /
  `completed_by`, set by `cards._place`; `GET /api/home/momentum`).

Each section minimizes from its heading; which ones are minimized is remembered
per browser (`localStorage` key `homebase.collapsedHome`).

## Hall of Accomplishments and achievements

**Finished epics** (`views/hall.js`): an epic whose cards are all Done is
finished (`finished_at`, `finished_by`, `duration_days` in the epic, worked
out from its cards, so nothing extra is stored). When a refresh after your own
change shows an epic newly finished by you, a trophy card celebrates it (after
any open dialog closes; confetti only without reduced motion). The **Hall of
Accomplishments** (`#hall`, on your **Profile** from the avatar menu and More) shows three
medal cards with the trophy: gold for epics you finished, silver for cards you
finished (credited like Momentum) and bronze for your ideas you started (as a
card or an epic). A reopened card comes off the silver count; finished epics and started ideas
stay counted, and deleting something never lowers a medal.
Then your achievements. All of it is private to each person.

**Hidden achievements** (`features/achievements.py`, one list in
`ACHIEVEMENTS`): worked out from finished cards (credited like Momentum),
epics you finished and ideas you started whenever `GET /api/achievements` is
asked, then kept in `user_achievements` with when they were found, so none is
lost when a card is reopened. The page asks after each of your own changes
and once on opening, and a toast announces what's new. The Hall page lists
them under **Your achievements**: found ones in full, the rest "???" (the
server sends nothing about those). Private to each person. Keys are stored, so
never rename one.

## Activity log

Every successful change to a card, category or user account is appended to `activity.log`
(`homebase/features/activity.py`). Each line is one JSON object recording who made the change,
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
{"ts": "2026-11-30T22:54:09Z", "user": "claude", "via": "api-key:claude", "action": "card.update", "card_id": 10, "title": "Renew car registration", "changes": {"description": ["", "Form is in the glovebox"]}}
```

Actions: `card.create`, `card.update`, `card.move`, `card.delete` (to the
trash), `card.restore`, `card.revert`, `card.purge` (deleted for good; keeps the
card and its comments), `comment.create`, `comment.delete`, `epic.create`,
`epic.update`, `epic.archive`, `epic.unarchive`, `epic.delete`,
`category.create`, `category.rename`, `category.recolor`, `category.delete`, `apikey.reset`
(older entries: an admin replaced a user's API key), `apikey.create`, `apikey.update` and
`apikey.revoke` (from User Mgmt; key names and prefixes only),
`user.create` and `user.update` (accounts: role, active, name and email; a new password
is noted but never logged), `apikey.remove` (a user's keys were deleted because the account was deactivated
or activated; key prefixes only),
`https.request`, `https.install` and `https.remove` (your own certificate; fingerprint only),
`app.restart`, `update.request` and `update.finish` (the result, under whoever asked for it).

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
- **Viewing it:** admins open **Settings → Activity Log** to see the 500 most recent changes, filter them by user, and
  search them. The API is `GET /api/activity?limit=N` (admin only, newest
  first, up to 1000).
- **Reading the raw file:**
  `docker exec homebase tail -n 50 /app/data/activity.log`

## Assistant (Ask AI)

- **Where:** `features/assistant.py` holds the conversation with the AI, `assistant_lookups.py` what it can look
  up, `ai_servers.py` the AIs from Settings → AI. The panel is `core/assistant.js`.
- **It acts as the person asking.** Every lookup takes the signed-in user, never one the AI names, and returns only
  what they could open themselves. The two about systems are offered to admins only, and refused if an AI calls them anyway.
- **It can only look things up.** There is no lookup that changes anything, so text hidden in a finding or a comment
  can't make it do something.
- **Homebase counts, the AI words it.** Dates, ages, order, "put off" (overdue, or unchanged for 30 days) and what
  stands in the way of patching are worked out in code. What isn't known is listed too, and the AI is told never to
  say all is clear while that list has something in it. Its words can still be wrong: that is why each answer names its
  sources and links to them. Links are made by Homebase, from titles the answer contains.
- **Nothing is kept** but the briefing's last remark. The page holds the conversation and sends the last 10 messages along with a question. The
  activity log records changes to the AIs, not questions.
- **Browser only.** API keys are refused: through an admin's session an AI could otherwise read what its key may not.
- **The AI's key is readable** by the web app, and so in the database and its backups, unlike the tools' keys: someone is
  waiting for the answer, so the web app calls the AI itself. It is never sent to a browser, and is dropped when the
  address changes. Redirects aren't followed.
- **Briefing on Home** (`features/briefing.py`): a sentence or two by the AI, and up to three things to look at. It lists
  nothing itself, since Home's other boxes do. The AI picks from a numbered list that leaves out what My day and Needs your decision
  show, so a peek is always a real thing, and one you wouldn't have seen. Kept per person for that day only, or until an
  update changes its prompt. It is written when Home is first opened that day, so nobody's is written for nothing.
  Someone whose role changed doesn't see the one from before.
- **Rain flag** (`features/outdoor.py`): the AI only answers which tasks are outdoor work. Homebase compares the due date with
  the forecast each time tasks are listed, so the AI can't make up rain and a flag goes when the forecast clears up. The background
  worker asks, in a thread of its own so reminders don't wait, and sends only the title, category and project of open tasks
  due on a rainy day (50% or more, within the 5 days). The answer is kept per task until one of those three changes. After a
  failure it waits 15 minutes. A forecast older than a day flags nothing.
- **Limits:** 180 seconds and 5 rounds of lookups per question, 4 questions at once per worker (of its 16 threads), 60
  per person in 10 minutes.

## Server status

`GET /api/status` (`homebase/system/status.py`) feeds the **Homebase** tile, first on the
Systems tab, and its page `#systems/homebase`: version, uptime, disk, database, last backup,
HTTPS, push and task counts. Systems shows; Settings changes: **Settings → Updates** (check,
update, restart) and **Settings → HTTPS** (certificates), linked from the page.

- **Needs attention** (yellow) lists `warnings`: free disk under 2 GB, no backup or one
  older than two days, the certificate expiring soon, push off or 20+ notifications waiting.
- **Disk bar:** one stacked bar, Photos | Homebase | Everything else | Free. `disk.photos_bytes`
  is the photos table's total; `disk.homebase_bytes` is the data folder without `photos/`.
  The Docker image and `backups/` aren't visible from the container, so they count as
  "Everything else".

- **Created, all time** comes from SQLite's AUTOINCREMENT counter, so it
  includes cards deleted for good. Created = on the board + archived + trash +
  deleted for good (which includes purged archive cards).
- **Database size** includes the write-ahead log.
- **Uptime** is shown for the app (since the gunicorn master started) and the
  machine.
- **Check for updates** runs only when pressed. The server sends GitHub the
  installed commit id and gets back how many commits `main` has that this
  install doesn't. The check itself changes nothing. `UPDATE_REPO` sets the repo; empty
  turns the check off.
- **Update now** (`homebase/system/updates.py`, off by default) appears when a check finds newer
  commits and the host helper is set up. The app creates an empty request file
  in a shared folder; a systemd unit on the host runs `update.sh` and reports in
  `status.json`, which the container can only read. The app never gets the
  Docker socket. API keys are refused, even an admin's.
- **Update outcomes** are logged the first time an admin opens the Homebase page or Settings → Updates
  afterwards, because the app restarts during an update.
- **Restart app** (`homebase/system/restart.py`) appears only in the Docker setup. The app asks
  gunicorn to stop, and Docker's restart policy starts the container again. It
  doesn't reboot the machine, rebuild the image or re-read `.env` (that takes
  `docker compose up -d`). Refused for API keys and while an update is running.
- **Installed commit:** read from `.git` in a clone (the Docker image gets only
  `HEAD` and the refs), or from the `COMMIT` file an rsync deploy writes.

## Collections (photos)

`homebase/features/collections.py`; the tab is `views/collections.js`.

- **Files:** in `photos/` next to the database, as `<id>.<ext>` (the original, byte for
  byte), `<id>.view.jpg` and `<id>.thumb.jpg`. The copies are re-encoded without
  metadata, so they never carry a location; originals keep theirs (only people who can
  open the folder can download them). HEIC needs `pillow-heif`.
- **Nothing half-saved:** the row and files are written inside one transaction (which
  also holds the write lock, so two uploads can't both squeeze under the limit); files
  are written as `.part` and renamed, and removed again if anything fails.
- **Storage:** photos (all three files) may use `photo_limit_gb` from `app_settings`, or
  40% of the disk, leaving room for backups. An upload that would leave under 1 GB free
  is refused whatever the limit, because a full disk stops SQLite saving anything.
- **Save to phone** uses the Web Share API: originals are fetched in batches of 20, then
  a second tap opens the share sheet ("Save Images" puts them in the camera roll). A web
  page can't make a Photos album. Computers use **Download zip**, streamed as it is made.
- **Background photo:** each person can put a photo behind their own Homebase, and admins
  one behind each dashboard (shared folders only; it drops off if the folder goes private).
  Stored as `background` in `user_preferences`, set only through
  `PUT /api/collections/background`, which checks who can see the photo. Veiled in the
  theme's colour so text stays readable; Themes has "Remove the background photo".
- **Profile photo:** cropped in the browser (drag + zoom inside the round frame), stored as
  `photos/avatar-<user>-<version>.jpg`; a new photo is a new version (and the old file goes), so
  addresses can be cached forever. Profile also picks the wallpaper (the background photo above).
- **Backups:** `backup.sh` keeps one shared copy in `backups/photos/` and only adds to it.
- **Screensaver:** `photo_folder_screens` lists the dashboards whose screensaver rotates a
  folder; private folders get none. After 5 idle minutes the dashboard fades through those
  photos (20 s each, shuffled, a fresh list every round) with the time, date and weather
  along the bottom; a tap wakes it. It gets only the JPEG copies, through
  `/api/dashboard/photos/<id>`, never an original. With no folders ticked it shows just
  the clock and weather. On HTTPS it asks the browser to keep the screen on (Wake Lock).

## Dashboard accounts

A role, `dashboard`, for a shared screen such as the kitchen tablet (`features/dashboard.py`,
`templates/dashboard.html`, `static/js/dashboard.js`). It isn't a person: it can't own, watch,
be @mentioned or have API keys, and `auth.DASHBOARD_ENDPOINTS` lists every endpoint it may call.

- **One screen, three views:** *Today for everyone* (open tasks someone is on or due within a
  week, by person), *Shared notes* (public ideas; Done or Remove, and the writer is told) and
  *Calendar* (the month's dated tasks, each on its due date or else its start date; overdue in
  red, done struck through; "+N more" lists a busy day). Tapping a task reads it; it changes
  no task. **Leave a note** makes a public idea anyone can start.
- **Today** is the screen's own date (the server may keep UTC).
- **Left on for weeks:** it refreshes every minute, reloads itself after an update and asks
  to keep the screen on (Wake Lock, HTTPS only).
- **Photos:** the screensaver and an admin-chosen background, both from shared folders only
  (see Collections).

## HTTPS

Off by default; `HTTPS_PORT=9443` turns it on (setup:
[deployment.md](deployment.md#turn-on-https-optional)).

- `homebase/system/serve.py` is the container's command and health check. With HTTPS it asks
  `certificates.py` for a certificate, then becomes gunicorn. A bad setting stops
  the start with a message; it never falls back to HTTP.
- One setting turns it on and picks the port, so `docker-compose.yml` publishes
  only the port in use: 8080 for HTTP, or `HTTPS_PORT`. They never run together.
- The certificate and key are in `https/` next to the database, so they survive
  updates. `backup.sh` doesn't copy them. The self-signed certificate is not a CA.
- Admins download the self-signed certificate, or their CA's, from Settings → HTTPS
  for AIs and scripts to trust. Private keys can be uploaded, never downloaded.
- Admins can install their own certificate there. It is checked first, and used
  after a restart: gunicorn reads its certificate files for every connection, so it
  is given `active.*` copies made at startup. These endpoints don't exist on plain
  HTTP, so a key is never sent unencrypted.
- `gunicorn_https.py` uses threaded workers with a 10-second limit on silent
  connections. Plain HTTP keeps the settings it always had.
- The session cookie is called `session_https`. Browsers don't let an `http://`
  page replace a Secure cookie, so one name would block sign-in after turning
  HTTPS off.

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

All settings and their defaults are in the [README](../README.md#configuration).
Everything except `SECRET_KEY` has a working default; the app refuses to start
without a real one.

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
4. pip install -r requirements-dev.txt   (or requirements.txt to skip the test tools)
5. cp .env.example .env, then set SECRET_KEY (see "User accounts and setup")
6. flask --app app:create_app create-admin YOUR_USERNAME
7. python app.py
8. Open http://localhost:8080 in a browser and sign in.
```

The database file (`data/homebase.db`) is created automatically on first start, so there is no separate database initialization step. The frontend is served by the same process, so there is no separate frontend server to start.

To reset the board, stop the app and delete the database file and `data/activity.log*`, then create a new admin (step 6).

To run the tests: `.venv/bin/python -m pytest -q` (see [testing.md](testing.md)).

The application should not depend on undocumented manual configuration.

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
authentication, dark mode, categories as labels, search and owner filters, an
activity history, card comments, epics, an archive, watchers, reminders and
due-date notifications in the bell):

```text
Multiple boards
Projects
Custom workflow columns
Attachments
Recurring tasks (reminders repeat; cards don't yet)
Subtasks
Card dependencies
Board statistics
Notifications outside the app (SMS, push or email)
```

Design the initial application so these features could reasonably be added later without requiring the entire application to be rewritten.
