# API reference (for AIs and scripts)

Homebase's REST API can be driven by any program — including an LLM
agent — using **API key** authentication instead of a browser session cookie.
This reference is written so that an AI can plan and execute calls directly,
without a browser and without CSRF tokens.

## Setup (one-time, done by a human)

```bash
# On the host running the app (or inside the container):
flask --app app:create_app create-api-key local-ai local-ai
#   (arguments: USERNAME KEY_NAME; defaults admin / default)
# Give each AI its own regular-user account. Keys never have admin rights.
```

The command prints a token of the form `hb_...` **exactly once**. Store it
where the AI can read it (e.g. `~/.config/homebase/keys.env`). Only the
SHA-256 hash of the token is stored in the database.

Management commands:

```bash
flask --app app:create_app list-api-keys      # keys, prefixes, last used
flask --app app:create_app revoke-api-key hb_AbC1234   # the prefix list-api-keys shows
```

### From the web UI

Administrators can do this without the CLI, and choose what a key may do:
**User Mgmt** → **API keys** on an account. An account can have several keys, so
give each program its own, with a name that says what it's for. The new key is
shown once, with a Copy button. **Change** renames a key or changes its
permissions from its next request on; **Revoke** stops that one key at once. All
three are recorded in the activity log (key prefixes only).

| Permission | The key can |
|---|---|
| `read` | read everything its account can see: the board, its own notes and reminders |
| `cards` | add and change tasks, comments and watchers, archive tasks, accept or dismiss findings |
| `epics` | add, change and archive projects |
| `ideas` | add and change its account's notes (starting one also needs `cards` or `epics`) |
| `reminders` | add and change its account's reminders (making a task from one also needs `cards`) |
| `reports` | send `POST /api/automation/report`, and nothing else |

Anything not chosen gets `403`, with the missing permission named. Changing
something returns it, so `cards` without `read` still shows the tasks it changes.
Keys from before permissions, and keys made with `create-api-key`, can do all of
this until an administrator chooses their permissions. A notification shows the
key's name when it differs from the account's: "local-ai (pihole) flagged…".

API (admin signed in with a password; API keys get 403):
`GET /api/users/<id>/api-keys` → `{"keys", "permissions"}`,
`POST /api/users/<id>/api-keys` `{"name", "permissions": ["reports"]}` → `201 {"token", "name", "prefix", "permissions"}`,
`PATCH /api/api-keys/<id>` `{"name"?, "permissions"?}`, `DELETE /api/api-keys/<id>` → `204`.

Deactivating a user deletes all their API keys, and activating them again does
not bring the keys back. A deactivated user can't be given a key (`400`).

## Authentication

Send the key as a Bearer token on every request:

```
Authorization: Bearer hb_your-key-here
```

* No session cookie, no `X-CSRF-Token` — API-key requests are exempt from CSRF.
* Invalid, missing, or revoked key → `401 {"error": "Invalid API key."}`
  (a bad key never falls back to the session cookie).
* The key acts as the account it belongs to, but **always with regular-user
  rights**, even if the account is an administrator. Every key gets 403 on
  deleting tasks its account didn't create, category writes, `/api/users`, and
  everything else marked admin here. Those need a password sign-in.
* `GET /api/auth/me` with a key therefore reports `"role": "user"`.

## Base URL

```
local:            http://localhost:8080
on your network:  http://SERVER_IP:8080
with HTTPS on:    https://SERVER_IP:9443   (HTTP is off; see "Connecting an AI")
```

The examples below use `http://localhost:8080`; replace it with your board's
address.

## Names: tasks, projects, notes

The API uses the app's words: `/api/tasks`, `/api/projects` and `/api/notes`,
with fields such as `task_id`, `project_id`, `project_title` and `task_count`.
They used to be `/api/cards`, `/api/epics` and `/api/ideas` with `card_id`,
`epic_id`, `epic_title` and `card_count`. **The old paths still work for now and
answer in the old names**, so older scripts keep running; move them over, as the
old ones will go. A few places still use the old field names on any path:
reminders (`card_id`, `card_title`, `POST /api/reminders/<id>/card`), the Home
activity feed, categories' `card_count`, achievements' `completed`, automation
reports, and the key permissions `cards`, `epics` and `ideas`.

## Workflow columns

```
GET /api/workflow
→ [{"status": "todo", "label": "To Do"},
   {"status": "in_progress", "label": "In Progress"},
   {"status": "done", "label": "Done"}]
```

Valid `status` values: `todo`, `in_progress`, `done`. Query this endpoint
rather than hard-coding them.

## Task endpoints

| Method & path            | Purpose                          | Auth        |
|--------------------------|----------------------------------|-------------|
| `GET /api/tasks`         | all tasks, in column order       | any user    |
| `POST /api/tasks`        | create a task                    | any user    |
| `GET /api/tasks/<id>`    | fetch one task                   | any user    |
| `PUT /api/tasks/<id>`    | update fields (incl. status)     | any user    |
| `PATCH /api/tasks/<id>`  | move/reorder (status, position)  | any user    |
| `DELETE /api/tasks/<id>` | move a task to the trash         | **admin**, or the task's creator |

### Create

```bash
curl -X POST http://localhost:8080/api/tasks \
  -H "Authorization: Bearer hb_..." -H 'Content-Type: application/json' \
  -d '{"title": "Ship the report", "description": "Q3 numbers for the client",
       "priority": "high", "category": "Work", "due_date": "2026-11-15"}'
```

`201` + the created task, at the end of the column given by `status`
(`todo` if omitted). Body fields:

| Field         | Rules                                                        |
|---------------|--------------------------------------------------------------|
| `title`       | **required**, 1–200 characters                               |
| `status`      | starting column (see `GET /api/workflow`); omitted → `todo`   |
| `description` | optional, ≤ 5000 characters (default `""`)                   |
| `priority`    | `low` \| `medium` \| `high` or omitted                       |
| `owner`       | user id from `GET /api/users/active`, or `null` for unassigned; omitted → defaults to the account creating the task |
| `category`    | name of an existing category (see below) or omitted          |
| `start_date`  | `YYYY-MM-DD` or omitted. Left empty, it's filled with today when the task is created in or moved to `in_progress`. |
| `due_date`    | `YYYY-MM-DD` or omitted                                      |

### Read

```bash
curl http://localhost:8080/api/tasks -H "Authorization: Bearer hb_..."
curl http://localhost:8080/api/tasks/7 -H "Authorization: Bearer hb_..."
```

`200` + list of tasks / one task.

### Update (including status change)

`PUT` applies only the fields present in the body (`title` is auto-filled
from the existing task if omitted). If `status` changes, the task is
**appended to the end** of the new column:

```bash
curl -X PUT http://localhost:8080/api/tasks/7 \
  -H "Authorization: Bearer hb_..." -H 'Content-Type: application/json' \
  -d '{"status": "done"}'
```

`200` + the updated task.

The same `PUT` assigns or clears ownership — `{"owner": 2}` reassigns the
task to user 2 (any signed-in user may do this), `{"owner": null}` clears
it. An `owner` value that is not an existing user id is rejected with `400`.

**Don't overwrite someone else's change.** Send only the fields you mean to change.
To be sure nobody changed them since you read the task, add the old values you saw:

```json
{"description": "New text", "expected": {"description": "Old text"}}
```

If one of them is different now, nothing is saved and you get `409`: read the task
again and decide. `expected` is optional and takes the same field names as `PUT`.

### Move / reorder (explicit position)

`PATCH` moves a task to an exact 0-based `position` in a column (omit
`status` to reorder within the current column; `position` defaults to 0):

```bash
curl -X PATCH http://localhost:8080/api/tasks/7 \
  -H "Authorization: Bearer hb_..." -H 'Content-Type: application/json' \
  -d '{"status": "in_progress", "position": 2}'
```

`200` + the moved task. Columns are renumbered densely, so `position` is a
stable index you can compute from `GET /api/tasks`.

**Rule of thumb:** use `PUT` to change a task's status (appends to the end of
the new column); use `PATCH` when the AI needs a specific slot in a column.

### Delete (to the trash)

An AI can delete only tasks it created; admins can delete any task. A deleted
task goes to the trash, where an admin can restore it, so use this to clean
up your own mistakes (a duplicate you just made, a task in the wrong place).

```bash
curl -X DELETE http://localhost:8080/api/tasks/7 -H "Authorization: Bearer hb_..."
```

`204` no body.

## Task object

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

`owner_id`/`owner_name` are `null` when the task has no owner. The owner is
independent of the creator — any signed-in user can assign or clear it.

`completed_at` / `completed_by` say when a task last went to Done and who
moved it there (`null` outside Done; moving it out clears them). Tasks already
in Done when this arrived got their last change as an estimate, with no
`completed_by`.

## Your settings

Each account's own settings for how Homebase looks to it, the same in every
browser. `GET /api/preferences` returns them all, with defaults for any not
set (`GET /api/auth/me` includes them too, as `preferences`).
`PATCH /api/preferences` changes the ones you send; `null` puts one back to
its default. Unknown settings or bad values answer `400` and change nothing.

| Setting | |
|---|---|
| `tab_order` | The main tabs in your order: `home`, `kanban`, `table`, `calendar`, `ideas`, `automation`, `systems` (shown to admins and users with Automation). The first is where the app opens. Tabs you leave out follow, in the default order. |
| `home_layout` | Where Home's widgets go, one arrangement per column count (`"1"` to `"4"`), each a list of that many columns of widget names: `{"3": [["attention"], ["cards"], ["epics"]]}`. The widgets: `briefing` (shown once an AI is set up), `myday`, `momentum`, `attention`, `systems`, `automation`, `cards`, `epics`, `activity`, `ideas`, `watching`. Only the column counts you send change; `null` for one (`{"3": null}`) puts just that one back to the default. |
| `weather_days` | How many days of the forecast Home's Weather shows, 1 to 5 (3 unless set). |
| `home_hidden` | The widgets you removed from Home, on every screen size, by the same names: `["ideas", "momentum"]`. `[]` or `null` shows them all. |
| `systems_order` | The tiles on the Systems tab, in your order: `homebase`, `integration <id>`, or the name and address of a system a script reports. Ones you leave out come last. `null`: the default order. |
| `avatar_text` | What the round avatar in the top bar says: 1 to 3 letters or digits (`"S"`, `"SJ"`), saved in capitals. Unset (`null`): the first letter of your name. |
| `avatar_color` | The avatar's colour, `"#rrggbb"`. Unset (`null`): the theme's colour. |
| `tour_done` | `true` once the first-run tour was finished or skipped; `false` shows it at the next sign-in. Settings → "Show the tour again" replays it. |
| `account_tour_done` | The same for admins' short tour of User Mgmt, shown the first time they open the avatar menu. "Show the tour again" sets it back to `false`. |

## Users (owner lookup)

```
GET /api/users/active
→ [{"id": 1, "username": "admin", "name": "Alex"},
   {"id": 2, "username": "alice", "name": "Alice"}]
```

Active users only — the ids here are the valid `owner` values for
`POST`/`PUT`. Readable by any signed-in account (the full `/api/users`
management list stays admin-only). Dashboard accounts aren't listed: they
can't own, watch or be @mentioned.

## Dashboard accounts (a shared screen)

An admin adds one in User Mgmt with the role **Dashboard (shared screen)**, for
example "kitchen", and signs it in on the tablet once. It sees one full screen:
the clock, the weather, **Today for everyone** (open tasks someone is on or that
are due within a week, by person), the shared notes board, a month **Calendar** of
dated tasks and whether the watched systems are up. Tapping a task opens it to read. It can **leave a note**: a public note on everyone's Notes
(and Home's Notes widget) that anyone can start, so whoever picks it up owns the
task; a note *for* someone is that person's note. It changes nothing else and
sees nothing private (no reminders, others' notes or addresses). It can't have
API keys. To sign it out remotely, reset its password or deactivate it.

```
GET /api/dashboard
→ {"today": {"date": "2026-12-18", "people": [{"owner_id": 2, "name": "Alice",
     "tasks": [{"id": 7, "title": "Hang shelves", "due_date": "2026-12-20", "started": false}]}]},
   "systems": {"counts": {"ok": 3, "warning": 1}, "trouble": []}}
```

`owner_id` null is the tasks nobody owns. Any signed-in account can read it;
the answer also lists `people` (id, name) a note can be left for.

```
GET  /api/dashboard/tasks/7  → {"id", "title", "description", "status", "due_date", "start_date", "owner", "project", "category"}
POST /api/dashboard/notes    {"title": "Out of milk", "notes": "", "for": 2 or null} → the note (201)
GET  /api/dashboard/calendar?month=2026-12  → {"month", "tasks": [{id, title, date, owner, done}]}: dated tasks, each on its due date (else start date)
```

An admin sets a screen's theme in User Mgmt (`PATCH /api/users/<id>` `{"theme": "frost"}`, `null` for the
tablet's own); `GET /api/dashboard` answers it as `theme` and the screen switches at its next refresh (a minute).

A note from a dashboard has `"everyones": true`: any person may change, start or delete it.

The screensaver's photos, from the shared folders ticked for this screen (see Collections):

```
GET  /api/dashboard/photos     → {"photos": [12, 15, 40]}
GET  /api/dashboard/photos/12  → the photo's JPEG copy (404 if it isn't on this screen)
```

## Categories

| Method & path        | Purpose                              | Auth    |
|----------------------|--------------------------------------|---------|
| `GET /api/categories`  | all categories with `card_count`     | any user |
| `POST /api/categories` | create (`{"name": "Work"}`)          | **admin** |
| `PUT /api/categories/<id>` | rename                              | **admin** |
| `DELETE /api/categories/<id>` | delete (clears the tag from tasks) | **admin** |

A task may only reference an existing category — check `GET /api/categories`
before creating a task with a new name, otherwise the request is `400`.

## Projects

A project groups tasks toward one goal. Any key can create and edit projects;
deleting needs an admin.

```bash
# Create an project (owner defaults to you; color is picked if omitted)
curl -X POST http://localhost:8080/api/projects \
  -H "Authorization: Bearer hb_..." -H 'Content-Type: application/json' \
  -d '{"title": "Garage remodel", "description": "Shelving, lights, workbench", "due_date": "2026-12-20"}'

# Put an existing task in it (or create a task with "project" set)
curl -X PUT http://localhost:8080/api/tasks/7 \
  -H "Authorization: Bearer hb_..." -H 'Content-Type: application/json' \
  -d '{"project": 3}'
```

- `GET /api/projects` lists projects with `task_count` and `done_count`; open
  projects come first, by due date.
- A project is **finished** when it has tasks and every one is Done (trashed
  tasks don't count). Then `finished_at` is when the last one got there,
  `finished_by` who moved it, and `duration_days` the days from its
  `start_date` (else its creation) to then, at least 1; all three are `null`
  otherwise. This is separate from the project's own `status` field.
- `GET /api/achievements`: your hidden achievements. Found ones come first
  with `key`, `name`, `description` and `unlocked_at`; the rest are only
  `{"key": null, "hidden": true}`. Also `found`, `total`, and `new` (keys found
  by this very call: asking records anything newly earned), and `completed`:
  `{"cards": n, "epics": n, "ideas": n}`, the tasks you've finished
  (credited like Momentum), projects whose last task you moved to Done, and your
  notes you've started. Each account has its
  own, an API key's account included.
- Project fields: `title` (required), `description`, `color` (the category
  palette), `owner` (user id or `null`), `status` (`open` | `done`),
  `start_date`, `due_date` (`start_date` can't be after `due_date`).
- `PUT /api/projects/<id>` applies only the fields you send, and takes
  [`expected`](#update-including-status-change) like tasks do (`409` if one changed).
- Tasks carry `project_id` and `project_title`; set `"project": <id>` or
  `"project": null` on `POST`/`PUT /api/tasks`.
- Before creating an project, check `GET /api/projects` for an existing one with
  the same goal.

## Comments and mentions

```bash
curl -X POST http://localhost:8080/api/tasks/7/comments \
  -H "Authorization: Bearer hb_..." -H 'Content-Type: application/json' \
  -d '{"body": "Done the first half. @alice can you check the totals?"}'
```

`201` + the comment. `@username` notifies that user through their bell, so
use it when a person needs to act. `GET /api/tasks/<id>/comments` lists a
task's comments; an AI can delete only its own (`DELETE /api/comments/<id>`).
`GET /api/notifications` returns the AI account's own notifications, for
example when someone @mentions it.

## Watchers

Whoever creates a task watches it. Watchers get the bell for the task's
comments, column moves, owner changes and due date changes, besides the owner's
own notifications (nobody hears about their own changes, or twice about one).

| Endpoint | Does |
|---|---|
| `GET /api/tasks/<id>/watchers` | `[{id, username, name, added_by, created_at}]`. Task objects also carry `watcher_ids`. |
| `POST /api/tasks/<id>/watchers` | `{}` to watch it yourself, or `{"user_id": n}` to add someone (they get a `watch_added` notice). `201` if added, `200` if already watching; the list either way. |
| `DELETE /api/tasks/<id>/watchers/<user_id>` | Stop watching. Others may be removed by the task's creator, whoever added them, or an admin (else `403`). Returns the list. |

Watch notifications have kind `watch`; `detail` is `commented` (with the
comment's excerpt) or changes such as `moved:Done;assigned:alice;due:2027-01-10`
(an empty value means unassigned or no due date).

## Reminders and the Home tab

Reminders are private: each one belongs to the account that made it, and an
API key works on its own account's reminders. Another account's reminder
answers `404`. The Activity log records reminder changes without their title.

```bash
curl -X POST http://localhost:8080/api/reminders \
  -H "Authorization: Bearer hb_..." -H 'Content-Type: application/json' \
  -d '{"title": "Renew the domain", "remind_on": "2027-01-15", "note": "registrar login in the vault"}'
```

| Endpoint | Does |
|---|---|
| `GET /api/reminders` | Your open reminders, soonest first. `?done=1` includes finished ones; `?card_id=` only those on one task. |
| `POST /api/reminders` | `{"title", "remind_on": "YYYY-MM-DD", "note"?, "repeat"?, "card_id"?}` → `201` + the reminder. With `card_id`, `title` may be left out and the task's title is used. |
| `PATCH /api/reminders/<id>` | Any of `title`, `note`, `remind_on`, `repeat`, `card_id`, `done` (true/false). A new date notifies again. |
| `POST /api/reminders/<id>/card` | Turn it into a task: any `POST /api/tasks` field in the body, the rest from the reminder (title, note as description, due on its date; yours). Then mark it done and link it to the task. A refused task changes nothing. `201` + `{"card", "reminder"}`. |
| `DELETE /api/reminders/<id>` | `204`. |
| `GET /api/home/activity?limit=` | Changes other people made to tasks you own or watch, newest first (1-50, default 20): `ts`, `user`, `action`, `card_id`, `title`, `fields` changed, and `status` for moves. Never comment text or old values. |
| `GET /api/home/my-day` | Your day: `{"date": "2026-12-12", "timezone": "America/Chicago", "total": 12, "in_progress": 3, "completed": 8, "remaining": 4, "completion_percent": 66}`. Tasks are your tasks in progress, your tasks and reminders due by `date`, and what you finished on it; findings still in the Automation inbox don't count. `date` is the server's, in its `TIMEZONE`; use it rather than your own. The percentage is rounded down, and 0 without tasks. |
| `GET /api/home/momentum` | Your Momentum: tasks finished each day this week, Monday first (`days`, 7 counts), `today` (0 = Monday), `total`, `last_week_so_far` (finished last week up to this same moment) and `change_percent` (`null` when last week had none yet). A task counts for its owner, or, unowned, for whoever moved it to Done; trashed tasks don't count. Days are in the server's time zone. |

**Repeating:** `repeat` is `daily`, `weekly`, `monthly`, `yearly` or `null`.
Marking a repeating reminder done moves `remind_on` to the next date on its
schedule after both its current date and today, and it stays open. The
schedule counts from `repeat_from` (the date when `repeat` was set), so a
monthly reminder on the 31st lands on the last day of shorter months and goes
back to the 31st after them. **Snoozing** is just a new `remind_on` (send
`"done": false` too so a finished one comes back); it keeps the schedule.

Reminder objects: `id`, `title`, `note`, `remind_on`, `done_at`, `created_at`,
`repeat`, `repeat_from`, `card_id`, `card_title` (`null` if the task is in the
trash).

The bell (`GET /api/notifications`) adds, once each:

- `reminder`: a reminder whose date has come (`detail` is its title,
  `reminder_id` and `reminder_repeat` identify it, and `card_id` is set if it is on a task);
- `due`: a task you own that isn't done and is due tomorrow, today, or up to 7
  days ago (`detail` is the due date). Changing the due date notifies again.

## Notes

Notes (sticky notes in the app) are things someone might do, before
they're committed to the board. A note needs only a title (`notes` is the
note's details). It has no due date, priority or owner, and changing
one never rings anyone's bell.

* **Private** (the default) notes are seen only by the account that wrote them.
  Anyone else, admins and AI accounts included, gets `404`, as if it didn't exist.
* **Public** notes are seen by everyone. Only the account that wrote one can
  change or start it (`403` for others); an admin may delete it.

```bash
curl -X POST http://localhost:8080/api/notes \
  -H "Authorization: Bearer hb_..." -H 'Content-Type: application/json' \
  -d '{"title": "Build a smoker", "notes": "offset, 1/4\" steel", "size": "project", "private": false}'
```

| Endpoint | Does |
|---|---|
| `GET /api/notes` | `?scope=all` (default): your notes and everyone's public ones. `?scope=mine`: only yours. Most recently changed first. |
| `POST /api/notes` | `{"title", "notes"?, "category"?, "size"?, "private"?, "for"?}` → `201` + the note. `private` defaults to `true`. `for` (a username or id) adds it to someone else's notes: it becomes theirs, `added_by` records you, and a private one is hidden from you afterwards. |
| `GET /api/notes/<id>` | One note. |
| `PUT /api/notes/<id>` | Any of `title`, `notes`, `category`, `size`, `private`, `status` (`open` or `parked`). Your own notes only. |
| `POST /api/notes/<id>/start` | `{"as": "task"}` (the default; no body works too): a task in the first column, owned by you (title, notes as description, category) → `201` + `{"note", "task"}`. `{"as": "project"}`: an project for an note too big for one task, owned by you (title, notes as description, the category's color) → `201` + `{"note", "project"}`. The note becomes `started` and links to it. A private note's task or project is on the shared board. |
| `PUT /api/notes/<id>/position` | `{"x": 0-1, "y": pixels}`: where the note sits on **your** Notes canvas, on top of the others. Any note you can see; each person has their own layout, so this never moves it for anyone else. Not logged, rings nobody, and doesn't count as touching it for the nudge. |
| `DELETE /api/notes/<id>` | `204`. Its task, if started, stays. |

`size` is `afternoon`, `weekend`, `project` or `null`; `category` must be an
existing category. Note objects: `id`, `title`, `notes`, `category`, `size`,
`private`, `status` (`open`, `parked`, `started`), `task_id`, `task_title` and
`task_status` (`null` once the task is in the trash), `project_id` and `project_title`
(`null` once the project is deleted; either way it can then be started again), `created_by`, `creator_name`, `added_by`, `added_by_name`, `created_at`,
`updated_at`, and your canvas position `pos_x` (a fraction of the width a tile
can move in), `pos_y` (pixels from the top) and `pos_z` (stacking order), all
`null` until it's placed: the page then puts it in the first free spot. The Activity
log records note changes, but leaves out a private note's title.

**Monthly nudge:** once a month, from 9:00 in the server's time zone, the bell
gets one `ideas` notification for each person with open notes they haven't
touched in 30 days (`detail` is how many). Parked notes don't count.

## Weather

The house's forecast, on Home. An admin sets the town once; the checks container
fetches the forecast from [Open-Meteo](https://open-meteo.com) (no key, no account)
every 30 minutes, so the browser never calls out. Only the town leaves your network:
the place is rounded to 0.1° (about 10 km). Without internet Home keeps the last
reading and says how old it is.

| Method | Path | Who |
|---|---|---|
| GET | `/api/weather` | anyone: `{"place": {...} or null, "reading": {...} or null}` |
| GET | `/api/weather/places?q=Springfield` | admins: up to 5 matching towns |
| PUT | `/api/weather/place` | admins: `{"name", "latitude", "longitude", "units": "fahrenheit" or "celsius"}` |
| DELETE | `/api/weather/place` | admins: turn weather off |

`reading` is `{"fetched_at": <unix time>, "temperature", "code", "days": [{"date", "code", "high", "low", "rain"}]}`;
`code` is a WMO weather code. `days` holds up to 5; `rain` is the chance of it in percent, or null.
In `GET /api/tasks` and `GET /api/tasks/<id>`, `rain` is `{"chance", "code"}` for an outdoor task due on a rainy day, else null.
Elsewhere a task's `rain` is always null.

## Collections (photos)

Folders of photos. A folder is `private` (its owner only) or `public` (everyone with
an account). Anyone who sees a folder can add photos; its owner or an admin renames,
shares or deletes it; a photo is deleted by whoever added it, the folder's owner or an
admin. Only API keys that can do everything may change them. Homebase keeps each
original exactly as uploaded (location included) and makes two JPEG copies without
any metadata: `view` (2560 px at most) and `thumb` (480 px).

| Method | Path | Who |
|---|---|---|
| GET | `/api/collections` | anyone: `{"folders": [...], "storage": {used_bytes, limit_bytes, limit_gb, free_bytes, total_bytes}, "dashboards": [{id, name}]}` |
| POST | `/api/collections` | anyone: `{"name", "visibility", "screens": [dashboard ids]}` |
| GET | `/api/collections/<id>` | `{"folder", "photos": [...]}`, oldest taken first |
| PATCH | `/api/collections/<id>` | owner or admin: any of `name`, `visibility`, `screens` (private folders get none) |
| DELETE | `/api/collections/<id>` | owner or admin: the folder and its photos |
| POST | `/api/collections/<id>/photos` | multipart field `photo`, one per request, 100 MB at most: JPEG, HEIC, PNG, WebP or GIF |
| GET | `/api/collections/<id>/zip` | every original as one zip, or only `?ids=1,2,3` |
| GET | `/api/photos/<id>/thumb`, `/view`, `/original` | the file; `?download` saves the original under its name |
| DELETE | `/api/photos/<id>` | whoever added it, the folder's owner or an admin |
| PUT | `/api/auth/me/photo` | your profile photo, multipart field `photo` (the page sends it cropped; kept as a 256 px square JPEG, no metadata); returns `{"avatar_photo": version}`, also in `/api/preferences` |
| DELETE | `/api/auth/me/photo` | remove it |
| GET | `/api/avatars/<user id>/<version>` | someone's profile photo |
| PUT | `/api/collections/background` | `{"photo_id": id or null}`: your own background photo (in `/api/preferences` as `background`); admins add `"user_id"` for a dashboard's, from a shared folder |
| PUT | `/api/collections/limit` | admins: `{"limit_gb": 20}`, or `null` for the default (40% of the disk) |

An upload is refused (400) when photos would pass the limit, or when the disk would
be left with less than 1 GB free. Admins get a `photos` notification when photos pass
90% of the limit.

## Assistant

For people signed in with a browser. API keys get 403: an AI with a key can use the rest of this API itself.

```
GET    /api/assistant                       {"servers": [{"id", "name"}]}, the default first; empty until one is set up
POST   /api/assistant/ask                   {"question", "history"?, "about"?, "server"?}
GET    /api/assistant/briefing              {"note": {"text", "made_at", "links"}}, or null until today's is written
POST   /api/assistant/briefing              has the AI write today's note (again); answers the same
GET    /api/assistant/servers               the AIs, without their keys                              admin
POST   /api/assistant/servers               {"address", "model"?, "name"?, "api_key"?}; tries it     admin
PUT    /api/assistant/servers/<id>          the same; no api_key keeps the saved one                 admin
POST   /api/assistant/servers/<id>/default                                                           admin
DELETE /api/assistant/servers/<id>                                                                   admin
```

- `history`: earlier messages, `[{"role": "user" | "assistant", "content"}]`; the last 10 are used.
- `about`: `{"kind": "card" | "epic", "id": number}` or, for admins, `{"kind": "system", "id": its title on Systems}`.
- The answer: `{"answer", "looked_up": [{"label", "at"}], "links": [{"kind", "id", "title"}]}`. `at` is when the oldest
  report used was made, or null for what Homebase knows right now.
- 502 when the AI is off, busy or answers nonsense; `error` says which.

## Phone notifications

Browsers only: these need a password sign-in and the CSRF token, like the web
UI. API keys get `403`, because a device belongs to a browser. Someone else's
device answers `404`. Changes are limited to 20 and tests to 5 per 10 minutes
per account (`429` with `Retry-After`).

| Endpoint | Does |
|---|---|
| `GET /api/push/config` | `enabled`, `reason` when it's off, the server's `public_key` (VAPID, base64url) and this session's `device_id`. |
| `GET /api/push/devices` | Your devices: `id`, `label`, `hide_content`, `created_at`, `last_success_at`, `last_failure_at`, plus `current`, this session's device. Never the push endpoint. |
| `POST /api/push/subscribe` | The browser's `PushSubscription` (`{"endpoint", "keys": {"p256dh", "auth"}}`) plus optional `label` and `hide_content` → `201` + the device. The same endpoint again updates it. From another account, the device moves to that account, and alerts still waiting for the old one are dropped. Only Apple, Google, Mozilla and Microsoft push services are accepted. |
| `PATCH /api/push/devices/<id>` | `label` and/or `hide_content`. |
| `DELETE /api/push/devices/<id>` | `204`. |
| `GET /api/push/preferences` | `types`: each kind you can choose (`key`, `label`, `enabled`, `default`). The same for all your devices; the bell always keeps everything. |
| `PUT /api/push/preferences` | `{"moved": true, "mention": false, ...}`: only the kinds given change. Kinds: `mention`, `comment`, `assigned` (tasks and projects), `watch_comment` (comments on tasks you watch, and being added as a watcher), `watch_change` (other changes to them), `moved`, `reminder`, `due`, `automation`, and `certificate` for admins. `watch_change` and `moved` are off until turned on. |
| `POST /api/push/test` | Sends a test alert to this session's device only. `200 {"sent": true}`, or `502` with the push service's answer. |

Every bell notification made after a device was added is sent to it. Signing
out removes this session's device. Deactivating an account, or changing its
password or role, removes all of its devices.

The Activity log gets one line when a device starts getting alerts
(`push.device_add`) and when one stops (`push.device_remove`), with the reason:
turned off on this device, removed in Profile, signed out, the account changed,
or the push service saying the subscription no longer exists (logged by
`system`). Re-registering the same device or renaming it writes nothing.

## Archive

Done tasks that haven't changed in 30 days are archived automatically
(`ARCHIVE_AFTER_DAYS`, `0` = off). Archived tasks are left out of
`GET /api/tasks` but keep their comments and history; `GET /api/tasks/<id>`
still returns them, with `archived_at` set.

* `GET /api/archive?q=&limit=&offset=`: archived tasks, newest first
  (`{"total": n, "items": [...]}`; `limit` up to 200).
* `POST /api/tasks/<id>/archive`: archive a task in Done (400 otherwise).
* `POST /api/archive/<id>/restore`: back to the end of its column. Moving an
  archived task to another column (`PUT` with `status`, or `PATCH`) restores
  it too.
* `POST /api/projects/<id>/archive`: archive an project and its tasks. `400` unless all of
  them are in Done (tasks in the trash don't count). `GET /api/archive/projects` lists
  archived projects; `GET /api/projects` leaves them out.
* `POST /api/projects/<id>/restore`: bring it back, with the tasks archived with it. Both
  return `{"project": {...}, "task_ids": [...]}`.
* An archived project can't be edited or given tasks (`400`). If one of its tasks returns
  to the board, the project comes back too.
* Admins only: `GET /api/archive/purge-preview?before=YYYY-MM-DD`, then
  `POST /api/archive/purge` `{"before": "YYYY-MM-DD"}` deletes tasks archived
  before that date, after saving a JSON export (tasks, comments, finding
  history) and a CSV to `archive-exports/` beside the database.
  `GET /api/archive/exports` lists them; `GET /api/archive/exports/<name>`
  downloads one.

## Automated findings (scanners)

For scan results, don't create tasks one by one: send everything one run
found in a single report, and the board keeps **one task per issue** across
runs.

```bash
curl -X POST http://localhost:8080/api/automation/report \
  -H "Authorization: Bearer hb_..." -H 'Content-Type: application/json' \
  -d '{"source": "ansible", "owner": "admin", "findings": [
        {"fingerprint": "pve2:disk_usage:/var", "title": "[pve2] /var is 94% full",
         "severity": "critical", "description": "..."}]}'
```

| Field | |
|---|---|
| `source` | required; scanner name. Fingerprints are unique per source. |
| `findings` | required list (may be empty, at most 200; the whole report at most 1.2 MB, while other requests are limited to 64 KB). Each: `fingerprint` (stable id of the issue, e.g. `host:check`), `title`, `severity` (`critical`, `high`, `medium`, `low`), optional `description`, `due_date`. |
| `owner` | username or id of who hears about new tasks. A new task is owned by the reporting account (the AI) until someone accepts it, so background updates don't ring anyone; `owner` still gets a bell for a new finding, a task reopening and the reminders. Accepting hands the task to whoever accepted it (unless someone already reassigned it), and from then on its comments ring their bell. |
| `category` | existing category for new tasks. Default: **Security** (created automatically, in red, the first time it's needed). Finding tasks with no category get Security on the next report; a category someone picked by hand is kept. |
| `complete` | default `true`: this is everything the source sees now, so open tasks missing from it get one "no longer reported" comment. They stay open unless you send `close_fixed`. |
| `close_fixed` | default `false`. `true`: an open task missing from a complete report moves to Done instead, and its owner (or the report's `owner`) is told it's fixed. For checks with a clear yes or no, such as "does DNS answer". The task goes back to the reporting account, so if the problem returns it rings as a finding again. |
| `expect_within` | minutes, default none. A promise to report at least this often: if Homebase hears nothing for longer, it adds a "has stopped reporting" task, which closes on the source's next report. Each report replaces the promise; one without it ends it. Nothing new in such a report means no Activity log entry. |
| `system` | default none. The tool this source watches, such as `Pi-hole` (at most 50 characters). Puts it on the **Systems** page and Home's widget, also when it's healthy. Several sources can name the same system. Nothing new in such a report means no Activity log entry. |
| `address` | the system's IP address or name, shown with it (at most 100 characters). Needs `system`. The same tool at two addresses is two systems. |
| `facts` | what the Systems page shows about it: at most 30 `[label, value]` pairs of text, `[["Blocking", "On"], ["Version", "v6.6"]]`. Needs `system`. Put the two most useful first: they show in the system's window. Each report replaces the source's last ones. |
| `remind_after_days` | default 30; `null` turns reminders off. |

What happens to each finding:

* **New fingerprint**: a task is created in the first column, waiting in the
  **Automation** tab (not on the board yet). Priority comes from severity
  (critical and high → high). Due date defaults to 3 days (critical), 14 (high),
  30 (medium), none (low).
* **Task still open**: description, title and priority are refreshed. Before a
  title or description is overwritten, the previous values are kept in a
  comment ("Previous state before the &lt;date&gt; scan (kept for history):"),
  so the task holds a running history until it's closed; a long old
  description is truncated to the comment limit. A comment is also added when
  the severity changes or the issue comes back after going missing, plus a
  reminder comment every `remind_after_days` while it stays open. Comments
  ring the task owner's bell, so they're quiet until someone accepts the task
  (see `owner` above). A scan that finds the task unchanged adds nothing.
* **Task in Done**: it reopens into the first column and back into
  Home's **Needs your decision**, with a comment — and the kept previous state, if its title
  or description changed.
* **Dismissed, or in the trash**: left alone (`suppressed`).

The response lists task ids under `created`, `updated`, `reopened`, `reminded`,
`unchanged`, `missing`, `closed` and `suppressed`. The whole report is validated first; a
`400` means nothing was changed. A report is applied completely or not at all, so
after any error it's safe to send it again.

Tasks from findings carry extra fields: `automation_source`,
`automation_fingerprint`, `automation_severity`, `automation_first_seen`,
`automation_last_seen`, `automation_missing_since`, `automation_reviewed_at`,
`automation_dismissed_at` (all `null` on ordinary tasks).
`POST /api/automation/tasks/<id>/review` accepts a finding onto the board and
hands it to whoever accepted it;
`POST /api/automation/tasks/<id>/dismiss` (`{"dismissed": false}` to undo)
moves it to Done and stops later scans reopening it. Dismissing a task a connected
tool made (Pi-hole, Ansible, Server) needs an administrator signed in with a password,
so an AI or a lost key can't switch an alert off; anyone may undo it. Home's **Needs your
decision** (Create task / Dismiss) uses both.

`GET /api/systems` (admins, signed in with a password) lists the systems. A user with Automation gets only the
Ansible servers, with empty `checks` and `findings` and an `integration` of just `id`, `tool`, `name`, `jobs`,
`asked_at` and `requests`; it may also ask for a job and cancel a waiting one:
`[{"system", "address", "state", "reported_at", "checks": [{"source", "reported_at", "facts"}], "findings": [{"card_id", "title", "severity", "first_seen"}]}]`.
`state` is the first that fits:

| `state` | |
|---|---|
| `silent` | a source that sends `expect_within` stopped reporting. Dismissing its "has stopped reporting" task, for a scanner you retired, takes the system off the list until it reports again. |
| `critical` | a critical finding is open. Dismissed ones count while the scanner still sees them. |
| `warning` | another finding is open. |
| `ok` | none of these. |

A system connected on the Systems page also has `integration` (else `null`):
`{"id", "tool", "name", "every", "owner_id", "owner", "paused", "error", "devices"}`, and its `state` can be
`waiting` (no report yet) or `paused`. To manage them (admins, signed in with a password):

| | |
|---|---|
| `GET /api/integrations/tools` | what can be connected, and whether the checks container is `running` |
| `POST /api/integrations` | `{"tool": "pihole"\|"ansible"\|"server", "address", "name", "secret", "every": minutes, "owner": user id}` |
| `PATCH /api/integrations/<id>` | any of `name`, `secret`, `every`, `owner`, `paused` |
| `DELETE /api/integrations/<id>` | forget it and its key |
| `DELETE /api/systems?system=&address=` | forget one a script reports, until its next report |
| `POST /api/integrations/test` | try `tool`, `address` and `secret` once; answers a `token` |
| `GET /api/integrations/test/<token>` | `{"waiting": true}`, then once `{"error", "problems", "facts"}` |
| `POST /api/integrations/<id>/key` | a new key for sending results, inside the `setup` script (shown once); for Ansible, `{"jobs": {"project", "inventory", "group", "playbook", "variable", "run"}}` makes it set up jobs too (only `project` is needed) |
| `POST`, `GET /api/integrations/<id>/look` | Ansible only: a `script` to paste on the server, then `waiting` or the `projects` it found |
| `POST /api/integrations/found` | `{"projects"}`, sent by that script with its one-time key |
| `POST /api/integrations/<id>/watch` | Ansible: `{"hosts": ["web"]}`, watch these servers of its inventory (`integration.hosts`) at the address they have there, also when that changes |
| `POST /api/integrations/<id>/requests` | Ansible: ask for `{"job", "inputs": {"<input>": "<value>"}}`, one the server offers, as a preview |
| `DELETE /api/integrations/<id>/requests/<request id>` | cancel one still `waiting` (409 once the server took it) |
| `POST /api/integrations/<id>/batches` | the same job for up to 25 servers: `{"job", "inputs": [{"<input>": "<value>"}, ...]}`, as previews in that order, with Homebase's own server moved to the end; answers `{"batch"}` |
| `POST /api/integrations/<id>/batches/<batch>/approve` | run each of its previews that worked, one at a time until one fails; answers the runs' own `{"batch"}` (409 while a preview is still to come) |
| `DELETE /api/integrations/<id>/batches/<batch>` | cancel those still `waiting` |

`POST /api/integrations/report` takes `{"exit_code": 0}` from a script or scheduled job, only with that connection's own key
(0: it worked, up to 255: it failed; `{}` only tests the key).

`POST /api/integrations/runs` takes one playbook's result, only with that key:
`{"playbook", "check", "limited", "seconds", "hosts": {"web": {"result": "ok|failed|unreachable", "changed": 0, "task": ""}}}`.
A host may add `"updates": {"security": ["openssl"], "other": [], "reboot": false}`, its
`"address"` (`ansible_host`) and its `"vmid"` (`proxmox_vmid`). A run may add a Proxmox report:
`"proxmox": {"guests": [{"vmid", "name", "node", "type": "qemu|lxc", "status", "snapshots": {"<name>": <created>},
"expires": {"<name>": <when cleanup may take it>}, "last_backup": <time or null>}], "storage": [{"node", "storage",
"total", "used", "shared", "active"}], "backup_jobs": [{"node", "ended", "ok", "status"}]}`, times in seconds
since 1970 and sizes in bytes, as Proxmox gives them.
An Ansible system's `integration` also has `connected`, `runs` (each playbook's latest result, with its
`proxmox` report or `null`), `updates` (by server), `jobs` (what its checker offers:
`[{"name", "label", "runs", "inputs": [{"name", "label", "values"}]}]`, `runs`: it may run for real), `asked_at` (when it last asked, `""`
never), `scripts_old` (its scripts are older than this Homebase's), `guests`
(`{vmid: name}` from its Proxmox report) and `requests`, newest first: `{"id", "job", "label", "inputs", "status":
"waiting|running|done|failed|cancelled", "asked_by", "asked_at", "taken_at", "finished_at", "exit_code",
"hosts", "messages": [{"task", "message"}], "preview_id", "batch", "can_approve", "steps": [{"step", "at"}]}`. `preview_id` is `null` for a
preview, else this is a real run of that one; `batch` is shared by those asked for, or approved, together (`null`: by itself). `POST /api/integrations/<id>/requests/<request id>/approve` (admins
and Automation, by password) asks for the real run; 409 says why it can't be approved.

The server's checker, with the same key: `POST /api/integrations/requests/take` with `{"jobs": [...], "hosts": {"<name>": "<ansible_host>"}, "version"}`
answers `{"request": {"id", "job", "inputs", "run"}}` (now `running`; `run`: for real) or `{"request": null}`;
`POST /api/integrations/requests/<id>/progress` with `{"step"}` as each step starts;
`POST /api/integrations/requests/<id>/finish` with `{"exit_code"}` (-1: it didn't run). The run it
started sends `"request": <id>` and `"messages"` with its result.

Apart from that script no answer ever holds a key. See [integrations.md](integrations.md).

A ready-made sender for the homelab pipeline is in `scanners/` (see its
README).

## Typical AI workflows

* **"Add a task: …"** → `POST /api/tasks` (check `GET /api/categories` first if
  the user mentions a tag).
* **"What's in progress?"** → `GET /api/tasks`, filter by `status`.
* **"Mark X done"** → find the task by title in `GET /api/tasks`, then
  `PUT /api/tasks/<id>` `{"status": "done"}`.
* **"Put X at the top of To Do"** → `PATCH /api/tasks/<id>`
  `{"status": "todo", "position": 0}`.
* **"Start a project for X"** → `POST /api/projects`, then create or attach its
  tasks with `"project": <id>`.
* **"How far along is X?"** → `GET /api/projects`, read `done_count` of `task_count`.
* **"Assign X to Y"** → find Y's id in `GET /api/users/active`, then
  `PUT /api/tasks/<id>` `{"owner": <id>}` (or pass `owner` at creation).
* **"Add that to my notes"** → `POST /api/notes` with `"for": "<their username>"`,
  so it lands on their list (private unless they say to share it). You see
  only your own and everyone's public notes, so a private one you added for
  them is theirs alone afterwards.
* **"Delete X"** → if you created X, `DELETE /api/tasks/<id>` (it goes to the
  trash). Otherwise you'll get 403: ask the user, or move it to `done`.

## Errors

Browsers send `X-Homebase-Version`, the version their page was loaded with;
after an update, a change sent from an older page gets `409` with
`"reload": true` and is not saved. API keys don't send it and are never
affected.

All errors are JSON with the message under `error`:

```
400  {"error": "category 'Work' does not exist; create it first ..."}
401  {"error": "Invalid API key."}
403  {"error": "Administrator actions need a browser sign-in. API keys can’t do them."}
403  {"error": "This API key isn’t allowed to do this. It needs the “cards” permission: ..."}
404  {"error": "Task not found."}
409  {"error": "Not saved: someone else changed this task's description after you opened it."}
500  {"error": "Something went wrong. Please try again."}
```

After an admin resets a key in User Mgmt, the old key gets `401` at once.
Update `keys.env` with the new key and restart the AI.

## Connecting an AI

Each AI calls this API directly with its own account's key. Keep the keys in
`~/.config/homebase/keys.env` (mode `600`), load them when the AI runs, and send
the AI's own key only:

```bash
set -a; . ~/.config/homebase/keys.env; set +a
curl -s "$HOMEBASE_URL/api/workflow" -H "Authorization: Bearer $HOMEBASE_CLAUDE_KEY"
```

If the board uses HTTPS with its self-signed certificate, the AI must be given
that certificate: an admin downloads it from Settings → HTTPS (or the CA's, if the
board has its own certificate), then set
`CURL_CA_BUNDLE` (curl) or `SSL_CERT_FILE` (Python) to its path. Never turn the
check off (`curl -k`): the key could go to another machine posing as Homebase.

Don't paste a key into an AI client's config file. Each AI uses its own key,
so every change is attributed to the right account. AIs can delete only
tasks they created (403 otherwise).

## Activity log

Every successful task or category change is recorded with the account and
key that made it, and the old and new values (see "Activity log" in
[design.md](design.md)). Admins read it in the UI (`GET /api/activity`); API keys get
403 there.
