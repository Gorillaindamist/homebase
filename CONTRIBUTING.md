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
