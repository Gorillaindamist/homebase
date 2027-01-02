# Testing

How this project is tested, and what a change needs before it's deployed.
There are three layers:

1. **Automated tests** (`tests/`, pytest). They run in seconds, need no
   network, and must pass before every deploy.
2. **Deployment checks** against the running container, after each deploy.
3. **Browser checks** (`tests/browser/`, Playwright, run by hand) for the
   frontend, then **manual checks** for anything visual, done by a person on
   a test deployment.

---

## 1. Automated tests

### Running them

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt   # once
.venv/bin/python -m pytest -q                          # everything (1092 tests, under two minutes)
.venv/bin/python -m pytest -q tests/app/test_activity.py   # one file
.venv/bin/python -m pytest -q -k reset                 # tests whose name matches
```

All tests must pass before a deploy. A failing test is never skipped or
deleted to get a deploy through. Fix the code, or fix the test if the test was
wrong, and say which it was.

### What's covered

`tests/app/` tests the application; `tests/scripts/` tests the shell scripts and the
scanner example (the `*_script.py` files below).

| File | Tests | Covers |
|---|---|---|
| `test_access.py` | 9 | Who may call every endpoint, checked for all of them at once: each route must have a hand-written policy (public, signed in, admin, or browser-only), reads need a sign-in, writes need the CSRF token, admin endpoints refuse regular users and people with Automation, browser-only ones refuse API keys |
| `test_achievements.py` | 8 | Hidden achievements: nothing about unfound ones sent, found and announced once, kept after the card is reopened, each person's own, the card ones in local time (on time, late, slow burn, early bird, night owl, weekend, beating a week), five in a day without beating an empty week, epics (whoever moved the last card) and started ideas, the Hall's completed counts, which deleting or purging cards, epics and ideas never lowers and reopening a card does, unique keys |
| `test_activity.py` | 12 | Account changes without passwords, Activity log attribution (browser vs each API key), old → new diffs, the 20 MB cap and rotation, four processes writing at once, write failures not blocking changes, the `/api/activity` endpoint, reading backwards across rotated files |
| `test_api_key.py` | 15 | Bearer-key auth without CSRF, only the hash stored, revoked and invalid keys rejected, role limits for user keys, `last_used` updated on writes only, at most every 5 minutes, and skipped when the database is busy, the key CLI commands (revoke by prefix, so a repeated name revokes only one key), `kb_` keys from before the rename still working, keys never getting admin rights when their account is promoted (every `admin_required` endpoint is found and tried) |
| `test_api_names.py` | 2 | The app's words in the API: `/api/tasks`, `/api/projects` and `/api/notes` take and answer `task_id`, `project`, `task_count`…, starting a note as a project, the old paths answering unchanged for the same task, and paths that aren't renamed left alone |
| `test_archive.py` | 15 | Archiving hides but keeps cards, deleting an archived card (back to the Attic from the trash), the board, Attic and trash returning the same card fields, Done only, restore and move-to-restore, dense positions, 30-day auto-archive (logged as system, throttled, can be off), search and paging, export-then-purge (JSON and CSV contents, files listed and downloadable, logged), nothing written when nothing qualifies, admin-only and path checks, recurring findings leave the archive, upgrading an older database |
| `test_archive_epics.py` | 8 | Archiving an epic with its cards and restoring both, refused unless all are in Done, no cards added to an archived epic, the epic returns with any of its cards, logging, upgrading an older database |
| `test_assistant.py` | 53 | Ask AI and Home's briefing, against a fake AI server: keys never shown, logged or sent to another address, bad addresses, the default AI; nobody's private things in someone else's answer, systems for admins only whatever the AI asks for, nothing changed by asking; put off, periods, patching problems and what isn't known; an AI that is off, slow, busy, redirects, answers nonsense or never stops looking things up |
| `test_auth.py` | 17 | Sign-in and CSRF, unknown usernames refused as slowly as wrong passwords, admin vs user permissions, last-admin protection, session invalidation on password/role changes, profile edits, schema migrations from older databases, card owners, `/api/users/active` |
| `test_automation.py` | 61 | Scan reports: a report up to 1.2 MB while other requests keep 64 KB, all-or-nothing in one commit, two sent at once, one card per fingerprint, no duplicate or noise on repeats, kept previous title and description (truncated to fit when long), the AI owning a card until it's accepted (quiet updates, the report's owner told about new, reopened and reminded cards, accepting hands it over unless already reassigned), severity changes, the default Security category (created once, backfilled, never overriding a chosen one), separate sources, "no longer reported" once and never auto-closing, partial reports, done cards reopening into the inbox, monthly reminders, `close_fixed` closing cards and ringing again if the problem returns, a source that stops reporting, frequent reports kept out of the Activity log, the Systems page (health from the worst open finding, a dismissed critical one, silence, retiring), review and dismiss, trash suppression, whole-report validation, logging, upgrading an older database |
| `test_backup_script.py` | 17 | `backup.sh` with a fake docker: how many backups are kept, a typo deleting nothing, and the phone notification key and Homebase's own CA copied and pruned with their database |
| `test_category_colors.py` | 8 | Palette validation, automatic least-used colors, recolor and rename, cards keeping their `updated_at` through category and epic changes, admin-only, color changes logged, upgrading a database from before colors |
| `test_clock.py` | 3 | The one stored timestamp format: round trip in UTC, other time zones turned into UTC, naive times taken as UTC, other text refused |
| `test_collections.py` | 19 | Photos: the original kept and copies made without location, HEIC to JPEG, photos only, private folders, who may change and delete, deleting a folder deletes its files, which folders a dashboard rotates, the storage limit and the 90% bell, zips (whole folder, chosen photos, unique names), a photo as your background or a dashboard's, the profile photo, browsers keeping photos for a day, a big sideways photo, refusing a small file that unpacks huge |
| `test_comments.py` | 10 | Comments, @mention parsing (trailing punctuation, emails, inactive users), who gets notified and never yourself, notification privacy and read status, delete permissions, trash hiding, pruning, logging |
| `test_dashboard.py` | 12 | Dashboard accounts: the role on an older database, seeing only the dashboard, no API keys, not offered as a person, Today for everyone, notes left on the screen (everyone's, or someone's), opening a task, shared notes only, Done/Remove telling the writer, the screen's calendar, an admin setting the screen's theme |
| `test_edit_conflicts.py` | 10 | Two people editing one card or epic: other fields kept, the same field refused with nothing saved, bad `expected` values |
| `test_epics.py` | 9 | Anyone creates and edits, only admins delete, validation, linking cards and progress counts, deleting keeps cards, list order, colors, owner notifications, logging, upgrading an older database |
| `test_hall.py` | 3 | Finished epics: only when every card is Done (none yet, one open, a trashed one not blocking), who finished it, reopening making it unfinished, duration from the start date else creation, archived epics still counting, latest first |
| `test_hardening.py` | 15 | Login throttling (per username, per IP, expiry, pruning, known devices keeping their own count), SQLite WAL and foreign keys, atomic edits, dense card positions, concurrent creates, new cards landing in the chosen column, only icons cacheable |
| `test_https.py` | 47 | Optional HTTPS: host names checked, a certificate that isn't a CA, kept or remade, your own certificate, the separate cookie name, off by default, admins downloading the certificate but never the key, installing their own with a throwaway CA (signing request, renewal, bad uploads changing nothing, nothing until a restart), expiry reminders for admins only, Homebase's own CA (limited to `HTTPS_HOSTS` and refusing to vouch for other sites, with addresses only or host names only too, an older CA limiting only one kind made again, verified TLS connections, renewals keeping it, new addresses making a new one, a restored CA used again, a mismatched key ignored, the public `/homebase-ca.cer` download, admins only, nothing over plain HTTP), and the real gunicorn: verified connections, and idle ones closed |
| `test_ideas.py` | 31 | Ideas: only a title needed and private by default, validation, an AI adding one for someone, private ones hidden from everyone else (admins and AIs included, 404 like a missing one), Mine and All, only the writer changes or starts a public one and admins may delete it, park and bring back, starting makes a card or an epic (the category's color; again once its card is in the trash or its epic deleted; two starts from the same read make one card; a failed epic start leaves no epic), following a category rename or delete, upgrading an older ideas table, no bell for changes, private titles kept out of the Activity log, each person's own canvas layout (positions, stacking, validation, dropped with the idea, moving isn't touching), the monthly nudge (not before 9:00, once a month, parked and recent ideas left out) |
| `test_integrations.py` | 55 | A second look before a new problem alerts. Connecting a tool, with the web app and the checks process both running: the key never readable again (database, log, shared folder), locked to its address, a report counting only for its own integration, bad reports and links in the shared folder, pause, change, remove, a lost keys volume, trying settings, and no Homebase secrets in the container's setup |
| `test_key_permissions.py` | 22 | An account's API keys: a new one leaving the others working, a reports key doing nothing else, refusals naming the missing permission, changes and revokes taking effect at once, two permissions for making a card from an idea or reminder, bad names and permissions, deactivated accounts, older keys unchanged by the upgrade |
| `test_migrations.py` | 5 | Two worker processes migrating an old database or creating a new one at once, an interrupted migration leaving nothing half-done, completing a half-added column pair |
| `test_momentum.py` | 5 | Finished cards: when and who recorded on drag, edit and create into Done, kept when reordering inside Done, cleared when leaving it; credit to the owner else the mover, trashed cards still counted; Momentum's days in the local time zone, the same point last week, no percentage without last week; upgrading a 1.3.0 database estimates cards already done and fills the accomplishments log |
| `test_my_day.py` | 4 | My day: an afternoon's card and an evening's reminder count for one date, the server's; what counts as today's and what doesn't; the API's fields |
| `test_playbooks.py` | 53 | Playbooks that should have run and didn't. Resuming a paused server opens and closes the cards it missed; schedules and newer playbooks never push out a problem. Server checks, with and without a port, and Ansible: results and their cards, `--limit` and `--check`, its key doing nothing else, bad and huge results, the setup script in a real shell, the plugin with a stand-in for Ansible, and only an administrator signed in dismissing a tool's card |
| `test_outdoor.py` | 6 | The rain flag: only outdoor tasks due on a rainy day, the AI asked once per task and again after a rename, the flag following the date and the forecast, an old forecast ignored, an AI that fails left alone for a while, dry days in the briefing |
| `test_preferences.py` | 46 | Each person's own settings: the default tab order, each person's own order (also in `/api/auth/me`), tabs left out coming last, `null` resetting, bad settings changing nothing, the server's tab list matching the page's tabs, Home's layout per column count, removed widgets, avatar letters (1 to 3, saved in capitals) and colour (`#rrggbb`), the first-run tours seen once per person (`tour_done`, `account_tour_done`) |
| `test_push.py` | 48 | Phone notifications API: the manifest and service worker served without signing in, a tapped notification surviving sign-in (`?next=`, never another site), on only with a usable `PUSH_CONTACT` (the signer's own rule), a signing failure reported as Homebase's and nothing sent, API keys refused, devices (add, re-add, rename, hide text, remove, limit), bad subscriptions, others' devices answering 404, CSRF on every write, rate limits, tests going only to the asking device, sign-out, another account on the same browser taking the device, deactivation and password or role changes removing devices, inactive accounts getting nothing, one Activity log line each time a device starts or stops getting alerts (with why) and none for re-registering or renaming |
| `test_push_security.py` | 51 | Where pushes may go: only https on 443 at known push services, no user info or look-alike hosts; names resolving to private, loopback, link-local or reserved addresses refused before connecting; connecting to the checked address with TLS verifying the real name, time limits, redirects never followed; Retry-After in seconds and as a date |
| `test_push_worker.py` | 59 | Sending: what an alert says (no title of its own) (and hidden text), its link, tag and badge, fresh VAPID claims per request, no transaction open during a request, partial failures, backoff with `Retry-After`, the attempt limit, permanent errors, 404/410 removing devices, nothing of the previous owner's sent to a device that moved mid-batch, the TTL, recovering a dead worker's sends, pruning, trashed cards; queueing: nothing from before a device, nothing old after an upgrade or while off; the worker: due reminders sent once without a poll, never started by `create_app()` or tests, started per gunicorn worker, one active process and another taking over when it's killed (real `flock`); the VAPID key made once by racing processes, `0600`/`0700`, reused and restorable; wording matching the bell; which kinds reach the phone (defaults, admins-only certificate alerts, bad choices, API keys and CSRF, turned-off kinds still in the bell, watched-card comments on and other changes off) |
| `test_reminders.py` | 28 | Private reminders (create, list, edit, done, delete, other accounts get 404, titles kept out of the Activity log), validation, one bell notice per due reminder and a new one after a date change, due-card notices only for your own open cards in the window and again after the due date moves but not after old notifications are pruned, repeat dates (month ends, leap days, no drift), done moving a repeating reminder on and snoozing keeping its schedule, reminders on cards (default title, filter, trashed cards), turning a reminder into a card (the New card dialog's fields win; a refused card leaves the reminder alone), upgrading an older reminders table, the Home activity feed showing only others' changes to your cards without comment text |
| `test_report_script.py` | 3 | `scanners/report_findings.py`: JSON out of a chatty AI answer, fingerprints, severity aliases and threshold, duplicates and warnings, the sample file |
| `test_restart.py` | 6 | Restart app: signed-in admins only (API keys and missing CSRF refused), gunicorn told to stop once and logged, refused outside Docker and during an update, shown only when supported |
| `test_setup_script.py` | 27 | `setup.sh` against a throwaway folder and fake system commands: first install, everything on, running it again, hand-written `.env` files, keeping the data volume, bad answers, stopping before changing anything, `sudo` refused, failures reported, nightly backups on and off |
| `test_spacing.py` | 1 | Every margin, padding and gap in the CSS is on the spacing scale (CONTRIBUTING.md) |
| `test_start_date.py` | 6 | An empty start date filled with today on drag, edit or create into In Progress; set dates kept; other moves, reorders and a cleared date left alone; the configured time zone and its UTC fallback |
| `test_status.py` | 10 | Admin-only, card counts through archive, trash and purge, where the installed commit is read from, the update check with a stubbed GitHub (current, behind, unpublished, errors, turned off) |
| `test_tool_pihole.py` | 20 | `homebase/tools/pihole.py`: the DNS test against a small fake server, one alert for a dead Pi-hole, a wrong password never hiding DNS, what counts as a problem in the API's answers, the facts for the Systems page, new devices reported once and not lost |
| `test_trash_and_revert.py` | 9 | Creator-only delete, trashed cards vanishing from every view and count, restore with comments, delete forever and empty trash (logged first, and nothing deleted if the log can't be written), Revert including skipped fields, status, owner and epic |
| `test_uninstall_script.py` | 25 | `uninstall.sh` with fake commands: data kept by default, deleted only on request and after a last backup, unclear answers and failed backups changing nothing, other installs left alone, leftovers cleaned up, system settings changed only on a clear yes; the folder deleted only on a clear yes, after its backups and `.env` are moved out, and changes not in git named first; `install-backups.sh` |
| `test_update_script.py` | 15 | `update.sh` against throwaway git repos and a fake `docker`: a normal update, up to date, finishing a cut-off update, refusals (branch, uncommitted changes, local commits), unreachable remote, failed backup and build, rollback, failed rollback, one at a time |
| `test_updates.py` | 10 | Update now: signed-in admins only (API keys and missing CSRF refused), off or no helper, one request at a time, running and stalled updates, a silent helper, an old result never mistaken for a new one, outcome logged once under the requester |
| `test_version.py` | 6 | Reloading after an update: a version that is the same in every worker and changes with each commit or edit, on every answer and in every page, changes from an old page refused (409) and nothing saved, reading and signing in and out still working, API keys never affected |
| `test_watchers.py` | 8 | Creators watching new cards, watching yourself and adding others (who are notified), who may remove a watcher, watchers hearing about comments, moves, owner and due date changes but not their own or twice, mentions winning over watch notices, deactivated watchers skipped, watched cards in the Home activity feed, the one-time upgrade making creators watch their live cards |
| `test_weather.py` | 15 | Weather: nothing until an admin sets a place, the place rounded and handed to the checks container, bad readings ignored, turning it off, bad places refused, town search (and when the service is down), the container's schedule and last reading offline, a damaged reading fetched again, reading Open-Meteo |

### How the tests are written

Follow these patterns in new tests:

- **Every test gets a fresh, throwaway database.** The `app` fixture
  (`tests/conftest.py`) calls
  `create_app(tmp_path / 'test.db')`, sets a test `SECRET_KEY`, and creates the
  first admin through the real `create-admin` CLI command. The activity log
  lands in the same temporary folder. Tests never touch `data/`, a running
  board, or the network.
- **Test through the HTTP API, the way clients use it.** Use Flask's test
  client (`app.test_client()`) and check status codes and JSON bodies. Call
  internal functions directly only for things with no endpoint, such as the
  log rotation or the backwards file reader.
- **Cover both ways of signing in** when a feature is reachable from both:
  a browser session (log in, then send `X-CSRF-Token`) and an API key
  (`Authorization: Bearer hb_...`, no CSRF). Keys never have admin rights, so
  act as an admin with `admin_session(app)` from `tests/helpers.py`, and make a
  key with `key_for(app, username)`.
- **Test the permission boundary, not just the happy path.** For each admin
  feature, check that a regular user (or user key) gets 403, and that the
  refused request changed nothing.
- **Check attribution.** Anything an AI can do should have a test showing
  the change is recorded against the account that made it.
- **Assert the security properties directly.** For example: the full
  API key never appears in the database or the activity log; a revoked key
  gets 401; a bad request returns JSON, not a stack trace.
- **Test concurrency for anything shared between workers.** Production runs
  two gunicorn workers. Code that writes shared state (positions, the log file)
  gets a test with several threads or processes writing at once.
- **Test migrations against an old-schema database.** When `database.py`
  gains a column or table, add a test that builds the previous schema, runs
  `create_app` on it, and checks that the existing data survived.
- **Make each assertion able to fail.** Avoid checks that pass whatever the
  code does, such as `assert x or len(y) <= 4`. Before relying on a new test,
  make sure it would catch the bug it's meant to catch.

### Adding a feature: test checklist

- [ ] Happy path through the API, including the response status and body.
- [ ] Invalid input returns 400 with a useful `error`.
- [ ] Unknown ids return 404.
- [ ] Permissions: the right roles get 403, and the refused request changed nothing.
- [ ] Browser path needs CSRF; API-key path doesn't.
- [ ] Activity log entry recorded, if the feature changes cards, categories or keys.
- [ ] Concurrency, if it writes shared state.
- [ ] Migration test, if the schema changed.
- [ ] Docs updated: `docs/design.md` (API list), the README (settings), `docs/api.md`
      if AIs can use it, `docs/deployment.md` if operations change, and
      `CHANGELOG.md`.

---

## 2. Deployment checks

Deploy with `./update.sh` (a git clone on `main`) or the rsync steps, both in
[deployment.md](deployment.md). Either way keeps the data volume, so
accounts, API keys and the activity log survive. Then run these checks:

```bash
# 1. Container is healthy (on the server)
docker ps --filter name=homebase --format "{{.Status}}"   # "Up ... (healthy)"

# 2. AI keys survived and still work (expect 200 for each).
#    keys.env holds HOMEBASE_URL and one key per AI; see api.md.
set -a; . ~/.config/homebase/keys.env; set +a
for v in HOMEBASE_CLAUDE_KEY HOMEBASE_LOCAL_AI_KEY; do
  echo "$v: $(curl -s -o /dev/null -w '%{http_code}' "$HOMEBASE_URL/api/workflow" -H "Authorization: Bearer ${!v}")"
done

# 3. Admin-only endpoints still refuse AI keys (expect 403)
curl -s -o /dev/null -w '%{http_code}\n' "$HOMEBASE_URL/api/activity" -H "Authorization: Bearer $HOMEBASE_CLAUDE_KEY"
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$HOMEBASE_URL/api/status/update" -H "Authorization: Bearer $HOMEBASE_CLAUDE_KEY"

# 4. Keys present (on the server)
docker exec homebase flask --app app:create_app list-api-keys
```

Add a check like step 3 for any new endpoint whose permissions matter.

**Full smoke test (needs the admin password, so a person runs it):**
`scripts/deploy-verify.sh http://SERVER_IP:8080` signs in, creates a card,
moves it, deletes it, and leaves the board as it found it.

**With HTTPS on,** use `https://SERVER_IP:9443`, and set
`CURL_CA_BUNDLE=/path/to/homebase.crt` for all of these checks.

Reads don't show in `list-api-keys` "last used", which only changes on
writes, at most every 5 minutes per key.

### Rules for AIs testing against a live board

- An AI tests only with its own key (`claude` or `local-ai`), never with the
  admin login.
- Don't create throwaway cards when an existing test card will do. If you
  do create one, delete it with the same key afterwards (an AI can delete
  cards it created). It goes to the trash, where an admin can empty it.
- Never print a full API key. Compare keys inside the shell, or show only
  the prefix (`hb_AbCdEfG…`).
- Take a backup (`./backup.sh` on the server) before a deploy that changes the
  database schema.

---

## 3. Browser checks, then manual checks

### Browser checks (`tests/browser/`)

`check.js` drives a real Chromium through the app: about 550 checks in groups
`desktop`, `phone`, `sheets`, `home`, `calendar`, `kanban`, `offline`, `arrange`, `search`,
`bar`, `stale`, `motion`, `surfaces`, `hall`, `achievements`, `keys`, `avatar`, `systems`, `dashboard`,
`screensaver`, `collections` and `tour` (the sidebar and top bar, the avatar menu and
Themes, Momentum, the epic celebration, the Hall and achievements, phone sheets and Back, Home's Reset, the card morph, page edges up to a 1440p screen, the card dialog's unsaved-edits
question, search (tasks and notes), the Table's sorting and one-line rows, notes on a phone, User Mgmt's role filter and a dashboard's theme, the bottom bar, the first-run tours, and more). Every other group
starts with the tour already seen; `tour` asks for it (`{ tour: true }`). It runs by hand, not in CI. Run it
after any frontend change, before deploying.

Each run expects fresh sample data: restart `serve.sh` before running the whole suite again,
or counts and "a note for everyone" checks trip over the last run's leftovers.

```bash
cd tests/browser && npm install && npx playwright-core install chromium   # once
sh serve.sh &              # Homebase on 127.0.0.1:8091 with fresh sample data
node check.js              # everything; or a few groups: node check.js search bar
```

- `serve.sh` seeds a new throwaway database (`seed.py`: admin `admin` /
  `password-12345` named Sam, user `jamie`, categories, epics, 13 cards,
  reminders, ideas, a mention, 3 automation findings, a healthy Pi-hole) in
  `$SANDBOX` (default `/tmp/homebase-browser-checks`). The checks change that
  data as they run, so restart `serve.sh` for a clean slate, and after any
  template or Python change (Flask caches templates).
- Exit code 1 if any check fails; each line says PASS or FAIL.
- `CHROMIUM=/path/to/chrome` uses another Chromium.
- **WSL / minimal Linux:** if Chromium is missing `libnspr4`, `libnss3` or
  `libasound2`, install them, or, without root, fetch them into a folder
  (`apt-get download libnspr4 libnss3 libasound2t64`, then
  `for f in *.deb; do dpkg-deb -x $f root; done`) and run with
  `LD_LIBRARY_PATH=$PWD/root/usr/lib/x86_64-linux-gnu`.
- A new UI feature gets checks in the matching group (or a new one), written
  the same way: `ok('group: what it shows', condition, detail)`.

### Manual checks

The browser checks don't judge how things look. After a UI change, check on a
test deployment:

- [ ] The feature works as an **admin**, and admin-only items (Categories,
      User Mgmt, Activity Log, Updates, HTTPS, and Trash in the Attic) are
      hidden for a **regular user**.
- [ ] **Every theme** looks right (avatar menu → **Themes**: Workshop Light,
      Workshop, Deep Ocean, Evergreen, Ember, Obsidian, Frosted Glass, Frosted Glass Dark),
      at **Minimal** and **Vibrant** intensity. The Frosted ones blur smoothly on
      the slowest device (an older tablet), with and without a wallpaper.
- [ ] With **HTTPS on**: sign-in works after the browser warning, **Restart app**
      reconnects, and sign-in works over HTTP again after turning it off.
- [ ] A **narrow window** or phone: nothing is cut off, and buttons wrap. The
      bottom bar and **More** reach every view, the **Filters** panel opens,
      filters and closes (tapping outside, Escape), and Home sections
      minimize.
- [ ] A **wide monitor** (2560px, or zoom out to 50%): pages fill the width.
- [ ] **Depth and morph:** cards look raised in light and dark themes, and a
      card grows into its dialog and back.
- [ ] A **tablet width** (641-860px, e.g. an iPad held upright): headings with
      a switch beside them (Notes, Attic) keep their text readable.
- [ ] **On a real iPhone**: Notes is a list that fits the screen (no sideways
      scroll), even for notes dragged far right on a PC.
- [ ] **Opened straight onto the page** (a refresh, or a link with `#notes` or
      `#attic`): it looks the same as when reached by clicking, with the
      account's own buttons and switches.
- [ ] New **card-like** elements have the accent stripe (see the UI
      conventions in [CONTRIBUTING.md](../CONTRIBUTING.md)).
- [ ] **Keyboard:** dialogs close with Escape, and focus returns to where it
      was.
- [ ] Changes **survive a page refresh** (the data really reached the server).
- [ ] The browser **console** shows no errors.
- [ ] Text with HTML in it (for example a card titled `<b>x</b>`) shows as
      plain text, not markup.

A plain reload picks up new CSS and JS, because the app sends
`Cache-Control: no-store`.

---

## Known gaps

- **Browser checks aren't in CI.** `tests/browser/` runs by hand (it needs
  Node and Chromium), so a frontend break only shows up when someone runs it.
- **Card validation, categories and search** have no dedicated test files.
  The version 1 checks (44 API checks) aren't in `tests/`. Validation is
  partly covered through other tests; a `test_cards.py` would close this.
