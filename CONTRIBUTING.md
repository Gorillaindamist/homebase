# Contributing

Homebase is a small personal project. You're welcome to clone it, run it and
change your copy. If you build something you'd like merged back, open an issue
or a pull request and describe what it does.

## Development setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env            # then set SECRET_KEY (see the README)
.venv/bin/flask --app app:create_app create-admin admin
.venv/bin/python app.py         # http://localhost:8080
```

There's no build step: edit the Python, HTML, CSS or JavaScript and reload.
The browser always gets fresh CSS and JS (`Cache-Control: no-store`).

## Before you send a change

- Run the tests: `.venv/bin/python -m pytest -q`. They all must pass; CI runs
  them on every push and pull request.
- Add tests for new behavior. [docs/testing.md](docs/testing.md) has the
  patterns and a checklist.
- Update the docs the change affects: [docs/api.md](docs/api.md) for API
  changes, [docs/design.md](docs/design.md) for behavior, and
  [CHANGELOG.md](CHANGELOG.md).
- Never commit `.env`, `data/`, `backups/` or API keys. `.gitignore` covers
  them; keep it that way.

## Where things are

| Path | What |
|---|---|
| `homebase/` | All the application code |
| `homebase/app.py` | Application factory |
| `homebase/config.py` | Settings from environment variables and `.env` |
| `homebase/database.py` | SQLite schema and automatic migrations |
| `homebase/cli.py` | Commands: `create-admin`, API keys |
| `homebase/common/` | Helpers the rest shares: errors, times, field checks, reading JSON |
| `homebase/features/` | Rules and SQL of each feature: cards, epics, comments, sign-in and so on |
| `homebase/routes/` | HTTP endpoints (Flask blueprints) |
| `homebase/system/` | Container start and health check (`serve.py`), HTTPS, restarts, updates, Server Status |
| `homebase/templates/` | The two HTML pages. They list the CSS and JavaScript files, and the order matters |
| `homebase/static/js/` | `core/` (API client, startup, bell), `views/` (the tabs), `dialogs/` (the pop-ups) |
| `homebase/static/css/` | Styles by area |
| `app.py` | Starts the app, and keeps `flask --app app:create_app` working |
| `tests/app/`, `tests/scripts/` | pytest suite |
| `docker/`, `docker-compose.yml`, `docker-compose.updates.yml` | Container image and compose setup |
| `setup.sh`, `update.sh`, `backup.sh`, `uninstall.sh` | The scripts people run |
| `scripts/` | Helpers the others use (`host-checks.sh`, `install-updater.sh`, `install-backups.sh`), and `deploy-verify.sh` |
| `scanners/` | Optional example: send scan findings to the Automation tab |

**Don't move `update.sh`, `backup.sh`, the compose files or `app.py`.** Existing
installs point to them from systemd units, crontabs, `.env` and commands.

## UI conventions

Keep new screens consistent with these, so the app feels like one thing:

- **Anything that looks like a card** (Kanban cards, idea tiles, Automation
  findings, archived and trashed cards) gets the accent stripe:
  `Homebase.accentTop(element, category)` from `core/app.js`, styled in
  `css/accent.css`. It's the category's color, or blue without one. Don't
  hand-roll a `border-top`.
- **A page with a switch beside its heading** (Ideas: Mine / All; Attic:
  Archived / Trash) uses `<header class="auto-intro intro-row">` and the
  `.cal-modes` / `.cal-mode` buttons. The switch drops under the heading,
  full width, on phones. Rules meant for one page's copy of a shared class
  must be scoped to that page (the calendar's are under `.calendar-toolbar`):
  an unscoped tablet rule once crushed the Ideas and Attic headings.
- **Screen sizes:** 860px and narrower is the phone/tablet layout (stacked
  columns, no Ideas canvas, the bell as a sheet); 640px and narrower stacks
  page headings. Check a change at a tablet width (641-860px) as well as a
  phone and a desktop.
- **Views drawn from the URL at startup** (`wireTabs` in `app.js`) run before
  the signed-in account and the categories have loaded. A view that depends on
  them must be drawn again once they have: see the end of `boot()`.
- **Personal settings** (Customize in the account menu) are one key each in
  `features/preferences.py` `SETTINGS` and one section of
  `dialogs/customize.js`. No database change is needed.
- **A new main tab** goes in `templates/index.html`, `VIEWS` and
  `Homebase.TABS` in `app.js`, and `preferences.TABS`; a test checks the last
  matches the page.
- **Button placement:** what finishes or moves things on goes right, the main
  action (Save, Start it, Create card) last; what removes or resets (Delete,
  Reset) goes left, away from it (`.form-actions` in `css/controls.css`). Rows
  in a list keep their Delete at the end.
- **Inputs on phones:** iPhone Safari zooms into any text box under 16px when
  it's tapped. Give touch screens 16px (`@media (pointer: coarse)`, see the end
  of `css/home.css`). A date input that may be empty draws as a blank square on
  iPhone: put it, invisible, over a button or icon (`.rem-picker`,
  `.rem-snooze-date`), and give it a starting date, since iPhone fills an empty
  one with today and reports that as a change.
- **The account menu** is called that in the docs (not "profile menu").
- **Private data** (private ideas, reminders) never goes in the Activity log by
  title or text.

A new API endpoint also needs a line in `tests/app/test_access.py` `POLICY`
(who may call it); the suite fails until it has one.

The guidelines below were written for whoever (human or AI) builds features
here. They still apply.

## Development expectations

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

## Primary development principle

Prioritize a small, functional, maintainable application over a large application with unnecessary complexity.

The first milestone is simple:

**Create cards, display them on a Kanban board, drag them between To Do, In Progress, and Done, and persist all changes.**
