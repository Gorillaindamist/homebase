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
| `homebase/tools/` | The tools people can connect, one module each. They run in the checks container (`system/checks.py`) |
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
  `css/accent.css`. It's the category's color, or the theme's primary without one. Don't
  hand-roll a `border-top`.
- **Depth** comes from three variables in `css/base.css`, never a shadow of your
  own: `--shadow-card` (cards and panels), `--shadow-lift` (a clickable card,
  pointed at) and `--shadow-pop` (dialogs, menus, popups).
  A clickable card under the pointer also rises 2px and gets `--border-lift`, with
  `transition: var(--lift-transition)`, inside `@media (hover: hover)`.
- **Height** in the dark themes is lightness, as shadows hardly show there: page, then
  panels and columns, then cards, then dialogs and menus. Use `var(--surface)` as usual
  and add a new card or popup to the list in `css/base.css` (Height), which sets
  its surface, lines, fills and text colours together. The list under it adds the gradient.
- **An epic's progress** is `Homebase.epicBar(epic)`: one segment per card.
- **Motion** shows what just changed, in about a third of a second (a second for
  something finished), and never with reduced motion. The board's is in one place:
  `core/motion.js` compares the cards before and after each redraw, so a new way to
  change a card needs nothing extra. Something else that gets done can use
  `Homebase.motion.complete(element)`.
- **A card that opens a dialog** opens it through `Homebase.morph(element, open)`
  (`core/dialog.js`), so it grows into the dialog. Give the element a `data-id`
  so it can morph back after a save redraws it. `open` runs a frame later, so
  don't rely on the dialog existing right after the call. Buttons inside a
  dialog that dismiss or save call `close({})`; plain `close()` skips the morph
  (deleted, archived, or another dialog follows).
- **A page with a switch beside its heading** (Ideas: Mine / All; Attic:
  Archived / Trash) uses `<header class="auto-intro intro-row">` and the
  `.cal-modes` / `.cal-mode` buttons. The switch drops under the heading,
  full width, on phones. Rules meant for one page's copy of a shared class
  must be scoped to that page (the calendar's are under `.calendar-toolbar`):
  an unscoped tablet rule once crushed the Ideas and Attic headings.
- **Screen sizes:** new rules use two widths. **1100px** and narrower is a
  tablet (narrower sidebar, Home in two columns, New card shrinks to +); **700px** and narrower is a
  phone (no sidebar; the bottom bar with More and Create; dialogs fill the
  screen; the Table as cards; Home in one column). Kanban is one column at a
  time at **860px** and narrower, so narrow tablets swipe too. Older rules at
  860px and 640px (the Ideas canvas, page headings) move to the two widths as
  they're touched. Check a
  change at a phone, a tablet and a desktop width.
- **Spacing:** every margin, padding and gap is one of **2, 4, 6, 8, 12, 16, 20,
  24, 32, 40, 48px** (`tests/app/test_spacing.py` fails on anything else).

  | Where | Space |
  |---|---|
  | Around a page, and the top bar's sides | `var(--page-pad)`: 24px, tablet 20px, phone 16px |
  | Between panels or columns | `var(--panel-gap)`: 16px, phone 12px |
  | Inside a panel or Home widget | 16px |
  | Inside a card | 12px top and bottom, 16px at the sides |
  | Between cards in a list, and between buttons | 12px |
  | Inside a table cell | 8px top and bottom, 12px at the sides |
  | Inside a button or field | 8px top and bottom, 12 or 16px at the sides |
  | Between an icon or label and what it belongs to | 4, 6 or 8px |
  | Between the blocks stacked down a page (heading, text, search, a count, a list, a section) | 16px, from the page flow |

  **Page flow:** a page's wrapper (`.auto-wrap`, or `.page-flow` for a group inside it, like the
  Attic's Archived and Trash) spaces its blocks 16px apart, and nothing else does: a block on a page
  never sets its own top or bottom margin. The rule outranks a block's own class, so a stray margin
  can't break it, and the browser checks measure the gaps on every page.

  A new page gets its margin from its wrapper (`.auto-wrap`), not its own rule.
  In a dialog, put the heading first, as an `h2` or an `.activity-header`: on
  phones that row makes room for the ×.
- **Alignment:** every page starts at the same left edge (`--page-pad`) and
  fills the screen at any width: no `max-width` on a page. Lists of cards flow into
  more columns (`repeat(auto-fill, minmax(min(100%, 420px), 1fr))`); only running
  text is limited (80ch). A panel that
  fills the window uses `min-height: var(--page-fill)`, never a counted-out
  `100vh - Npx`. Keep a component's rules, with its screen-size variants, in one file.
- **The shell** (`css/shell.css`, `js/core/shell.js`): the sidebar holds only
  the main tabs (keep their `tab-<name>` ids and `.tab-label`) and its Collapse
  toggle (`html.sidebar-collapsed`, localStorage `homebase.sidebar`, applied by
  the `<head>` script). Settings and Attic are in the avatar menu; Epics and
  Categories in the top bar. On phones the bottom bar shows each person's first
  three tabs (picked with **Edit bottom bar** in More; saved as `tab_order`) and
  More lists the rest, Epics, Attic and (admins) Categories. Icons are inline SVG from
  the sprite at the top of `index.html`: `<svg class="icon"><use
  href="#i-name"></use></svg>`.
- **Dialogs and Back:** every dialog from `Homebase.openDialog` owns one history
  entry, so Back closes it instead of changing the view (it fills the screen on
  a phone). A dialog with edits closing would lose passes `unsaved` (see
  `dialogs/card-modal.js`): Back, Escape, a click outside and × then ask first.
- **Views drawn from the URL at startup** (`wireTabs` in `app.js`) run before
  the signed-in account and the categories have loaded. A view that depends on
  them must be drawn again once they have: see the end of `boot()`.
- **Personal settings** are one key each in `features/preferences.py`
  `SETTINGS`, edited where they apply: `tab_order` from Edit bottom bar
  (`shell.js`) or by dragging the sidebar while arranging Home, `home_layout`
  from the cog on Home (`home.js`). No database
  change is needed. Send only what this page changed (a page can be open for
  days while another device saves): `home_layout` merges per column count on
  the server, and `tab_order` goes only if the order was moved.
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
- **The account menu** (the avatar) holds only Settings, Attic, Hall of
  Accomplishments, Themes and Logout; account and admin settings are on the
  **Settings** page (`#settings`).
  It is called the account menu in the docs (not "profile menu").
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
