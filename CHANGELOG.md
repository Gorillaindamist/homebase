# Changelog

Newest first. Dates are when the work was done.

## Unreleased

| Area | Change |
|---|---|
| Ask AI | **Ask Homebase a question:** a chat button in the top bar opens a panel beside any page. It answers from your tasks (also what's coming up), notes, reminders, finished work and the weather, can search them, and for admins from Systems, and names what it looked up, with links. **Ask AI** on a task, project or system asks about that one. It can't change anything, and the chat isn't saved. Off until an admin adds an AI in **Settings → AI** (LM Studio, or any server with the same API). |
| Home | **Briefing:** with an AI set up, a small box on Home says in a sentence or two how things stand, and picks up to three things you may have lost sight of. Written once a day, or when you press **Ask again**. Home's cog removes it, like any widget. |
| Weather | The forecast is 5 days, with the chance of rain; pick how many days the tile shows, 1 to 5 (each person their own, 3 to start with). |
| Tasks | **Rain flag:** with weather and an AI set up, an outdoor task such as "Trim tree" that is due on a day with at least 50% chance of rain says so beside its date, on Home, List, Board and Table. The briefing names the driest day. Homebase never moves the task. |
| Server | Without HTTPS, each worker now has 16 threads, as it already had with HTTPS, so a slow request doesn't hold up others. |
| Tasks | **Select several tasks at once:** *Select*, beside List / Board / Table, then tap tasks or use **Select all Done**, and archive or delete them together. Archive takes Done tasks only; deleted ones go to the trash. |
| Collections | **Photos load faster:** browsers keep them for a day instead of fetching them again each time. Large photos take far less of the server's memory to upload, and anything over 80 megapixels (after a JPEG is scaled down) is refused. |
| Trash | Deleting for good saves the task to the activity log first, and keeps the task if that can't be done. |
| Offline | When the server can't be reached, a tapped circle, a dragged task and a dragged note go back to how they were, and a shared screen's calendar buttons keep working. |
| Checks | A damaged weather file no longer stops every check. |

## 3.0.0 (2026-12-28)

| Area | Change |
|---|---|
| Layout | **A new shape: six tabs down the left** (Home, Notes, Tasks, Collections, Calendar and, for admins, Systems) with Settings, and a top bar with search, Filters, Categories, **+ Capture**, the bell and your avatar. A short **first-run tour** shows each person around once; admins get a second one for User Mgmt the first time they open their avatar menu (Settings → *Show the tour again*). |
| Words | **Cards are tasks, epics are projects, ideas are notes** everywhere you read them, and in the API: `/api/tasks`, `/api/projects`, `/api/notes`. The old paths and field names still work for now. |
| Tasks | **Tasks** has List (grouped by project, with a tap-to-advance circle: Not yet, On it, Done), Board, Table and the Attic. The **Table sorts by any column**, and long titles stay on one line. |
| Home | Tiles you can reorder, remove and add; **My day**, **Needs your decision** (scan findings, was the Automation tab), and **weather** from Open-Meteo once an admin sets the town. |
| Notes | Sticky notes with a pushpin for shared and a lock for private. On a phone they're a list that fits the screen. **Search finds notes** as well as tasks. |
| Collections | **Family photos in folders:** upload from a phone or computer (HEIC included), a Photos-style viewer with swipe, Save to phone, and zips. Copies shown in Homebase carry no location. Use one as your **wallpaper**, or as a **profile photo**. |
| Dashboard | **Dashboard accounts** for a shared screen such as a kitchen tablet: clock, weather, today's tasks for everyone, a calendar, the shared notes board (leave a note, mark one done), and a photo screensaver. An admin picks its background and **theme** in User Mgmt. |
| Themes | **Frosted Glass** and **Frosted Glass Dark**, after Wessam Lauf's Home Assistant theme (MIT): see-through panels over a colour wash or your wallpaper. |
| Systems | **Homebase is the first tile**, with version, backups, HTTPS, push and one disk bar (Photos, Homebase, Everything else, Free). Updates and HTTPS moved to **Settings**. |
| Accounts | **User Mgmt filters by role:** All, Admins, Users, Automation, Dashboards. |
| Look | One spacing rule down every page; the calendar fits the window; action links are now proper buttons. |
| Look | **The board shows what changed:** a new card slides in, a moved one glides to its column, a finished one gets a checkmark and a short glow, and a deleted or archived one folds up. Ticking off a reminder gets the checkmark too. Finishing an epic fills a progress ring around its trophy before the confetti. Cards under the pointer rise a little with a brighter border. Devices set to reduce motion skip the animations. |
| Look | **Changing page moves:** the old page sinks back while the new one comes forward, and the sidebar's highlight glides to the new tab. On Home and Systems the boxes rise into place one after another. Devices set to reduce motion just switch. |
| Home | **My day**, a new widget: how many tasks you have today, how many are in progress and completed, and a ring for how much of the day's work is done. Everything in it is counted for the server's date, so set `TIMEZONE` (also at `GET /api/home/my-day`). If you've arranged Home yourself, it starts at the bottom of the shortest column; move it with the cog. |
| Home | **Remove widgets you don't use:** click the cog, then × on a widget. The bar at the top adds it back. It applies to your account on every device; Reset brings them all back. |
| Epics | **Progress bars have one segment per card**, in the epic's colour: filled when done, striped when started, an empty slot when not. Epics with more than 40 cards share segments. |
| Systems | **Ask the Ansible server for a preview:** an admin picks a job and its values on the Ansible page and reads what the playbook would do. The server's checker asks Homebase for work, runs only the jobs and values its own `jobs.json` allows, with `--check`. Homebase still never connects to the server. |
| Systems | **Approve & run:** a preview that worked can be approved, once and within an hour, and the Ansible server then runs the same job with the same values for real. Only jobs with `run` in the server's own `jobs.json`; the rest stay previews. A running job shows its steps live, from tasks named `step: ...`. |
| Everywhere | **The + Capture menu opens under its button** instead of at the right edge of the screen. |
| Systems | **Maintain button per server:** in the servers table, for servers with updates or a restart waiting. The preview, the approval and the live steps open right under the table. For a job named `maintain`. |
| Systems | **Set up Ansible jobs in one go:** Homebase asks where your project, inventory and playbook are before it makes the key, and the script then sets up everything: a schedule, a first `jobs.json`, and two playbooks if you have none. **Find them for me** gives a command that finds the answers on the server, so you only pick from lists. The script checks your answers there first and only allows previews unless you say otherwise. |
| Systems | **Scripts and scheduled jobs can report:** put one command in front of a backup script or cron job, and Homebase alerts when it fails or stops running. |
| Automation | **Something that reports weekly or less often is now missed in time** when Homebase itself restarts in between. |
| Systems | **Watch a web address:** not only whether a port opens, but whether the page behind it gives a good answer. Works for most applications, without a special integration. |
| Systems | **Watch the servers Ansible knows:** one click per server, or all at once, from the servers table. Homebase follows a server that gets a new address. Needs the newest scripts on the Ansible server (**New key**) to follow within minutes. |
| Systems | **Put the systems in your own order:** click the cog on the Systems tab and drag them. Kept for your account; Home's list follows. |
| Systems | **A tidier page per system:** a cog holds New key, Pause, Change and Delete, and an Ansible server shows Updates beside Playbooks, with Jobs under them and older requests folded away. |
| Systems | **Less waiting between jobs:** the Ansible server takes the next job right after one ends, still one at a time. Needs the setup script again (cog, **New key**). |
| Systems | **Maintain all:** one button above the servers table previews every server with something waiting, and one approval runs them one at a time. It stops at the first that fails, does a Pi-hole after the others, and the server Homebase itself is on last. |
| Systems | **Clearer Proxmox table:** the Proxmox host itself is named as one, and Last backup only shows once a guest has a backup. |
| Systems | **Job values can come from the inventory:** `"values": {"group": "web"}` in `jobs.json`, so new servers are offered without editing it. |
| Systems | **Jobs show guest names:** `web (102)` instead of only the ID, from the Proxmox report. |
| Systems | **Says when the scripts on the Ansible server are old,** so you know to run the setup script again. The script no longer puts an older version over a newer one. |
| Accounts | **Automation, on top of someone's role:** an admin gives it to a user in User Mgmt, who stays a user and can also ask for the Ansible server's previews, approve them, see everyone's requests and cancel waiting ones. On Systems they see nothing else. It's never an AI's: an account with API keys can't have it, and it can't get any. |
| Systems | **Proxmox, through Ansible:** a read-only playbook sends a report of guests, snapshots, storage and backup jobs; the table under the windows shows a row per guest with its snapshots, when the next one expires, its last backup and the updates Ansible found for it, then storage; full storage and failed backups are cards. Homebase never holds a Proxmox token. |
| Systems | **One Ansible server, several Homebases:** each Homebase's setup script writes its own settings file, so a test copy and the real one both get results. |
| Systems | **Servers at a glance:** a table under the windows with each server's waiting updates, security updates, restart and health, from your Ansible playbooks and the systems watched here. |
| Themes | **The dark themes have more depth:** the higher something is, the lighter it is (page, columns and panels, cards, dialogs), so cards no longer blend into their column, with a soft gradient in the theme's colour. Text colours are adjusted to stay readable. |
| Themes | **A second colour in every theme**, for information rather than buttons and links: My day's ring, Momentum's flame and bars, and the owner badge on cards. Amber now only means a warning. |
| Themes | **Color intensity:** choose how strong the gradient on cards, panels and dialogs is, in every theme: Minimal (flat), Subtle, Balanced or Vibrant, under **Themes**. It starts at Balanced and is kept per browser. |
| Systems | **Fewer false alarms:** a new problem is checked again a minute later, and only becomes an alert if something is still wrong. A restart or a moment without network no longer alerts. |
| Ansible | **Know when a scheduled playbook stops running:** open it on the server's page and choose every day, week or month beside **Alert if it doesn't run**. Homebase adds a card when no result came, and closes it at the next one. Off until you choose. |
| Ansible | **Fixed: missed alerts.** Resuming a paused server now opens cards for what failed or became overdue during the pause, and closes what was fixed. A server with many playbooks no longer loses a new failure, or closes the card of an old one, when Homebase makes room. |

## 2.1.0 (2026-12-12)

| Area | Change |
|---|---|
| API keys | An account can have **several API keys**, each with a name and only the permissions you tick (read, cards, epics, ideas, reminders, automation reports): **User Mgmt → API keys**. Add, change or revoke one without touching the others. Existing keys keep working as they did until you change them. Alerts name the key that sent them, such as "local-ai (pihole)". **Reset API key** is gone: add a new key, then revoke the old one. |
| Integrations | **Connect a tool from the Systems tab** with the **+**: pick it, enter its address and key, read what Homebase will and won't do, test, connect. Pause, change or delete it on its page. The checks run in a small **second container** (`homebase-checks`), the only place that can open the keys; it starts and updates with Homebase (docs/integrations.md). |
| Pi-hole | The first integration: whether DNS answers and reaches the internet, blocking, blocklists, updates, its own warnings, and **new devices** on the network, one card each to review. Its page also shows the **DHCP setup** and which device has which address. |
| Ansible | Connect an Ansible server: whether it's up, and how each playbook went, host by host, with one card for a playbook that failed or couldn't reach a host. Playbooks that run `apt list --upgradable` also show **each server's pending updates**, with a card for security updates and needed restarts. The server sends the results itself after you paste one script there, with a key that can do nothing else. Homebase can't sign in to it or start playbooks. |
| Server | Watch any machine (is it on?) or application (does its port answer?). Needs only an address, no password. Every connection can have a name of its own. |
| Systems | Home has a **Systems** widget for admins: one light per system. Green is healthy with no alerts, yellow works but has an alert, red is a critical problem, grey has stopped reporting. The new **Systems** tab shows each tool as a window with its state, address and two facts. Clicking a tool opens its page: open alerts with their buttons, and what the tool last reported (for a Pi-hole: blocking, blocklists, version, queries, devices). Your own scanners join by sending `system`, `address` and `facts`. |
| Automation | Reports can send `close_fixed` (cards close by themselves when the problem is gone, and you're told) and `expect_within` (Homebase adds a card when a scanner stops reporting). Findings are sent to phones as urgent, so they aren't held back while the phone sleeps. |
| Look | Cards, Home's tiles and widgets, dialogs, menus and other popups have more depth: a softer, deeper shadow and a lit top edge, in every theme. Kanban cards, ideas and Home's clickable tiles rise when you point at them. |
| Dialogs | Clicking a card, idea, table row, calendar entry or card on Home **morphs** it into its dialog; closing or saving morphs it back. Browsers without View Transitions, and devices set to reduce motion, open it as before. |
| Spacing | One spacing standard (CONTRIBUTING.md, Spacing), checked by a test: every page has the same margin on a given screen size, and cards, panels, buttons and lists share one set of sizes. On phones the × no longer covers what's under a dialog's heading (Themes, Activity log, Profile, cards). |
| Alignment | Every page starts at the same left edge, so titles no longer jump sideways between pages, and fills the screen: Automation, the Attic, Settings, achievements and the calendar's Day and Agenda lay their cards out in as many columns as fit, and Kanban's columns widen. Kanban columns and the month calendar reach down to the page's bottom margin. |
| Fixes | Refreshing Home no longer opens it scrolled down a little, with the greeting under the top bar. In the Table, a card's status and dates stay on one line. |

## 2.0.0 (2026-12-10)

| Area | Change |
|---|---|
| Automation | A scan report may now be up to 1.2 MB (200 findings with long descriptions). Before, anything over 64 KB was refused and the whole run was lost. Other requests keep the 64 KB limit. |
| Sign-in | A wrong username takes as long to refuse as a wrong password, so failed sign-ins no longer show which accounts exist. |
| Epics | A new epic shows at the top of the Epics dialog, with its details open, instead of in its sorted place further down. It stays there while the dialog is open (also when you come back from **+ Add card**); next time it's in the usual order. On phones, tapping one of an epic's fields no longer zooms the page in (they use 16px text on touch screens, like the reminder boxes on Home). |
| Attic | Archived cards have a **Delete** button in the list (it moves the card to the trash; restoring it from there puts it back in the Attic). Same rule as the card dialog: admins any card, everyone else the cards they created. |
| Accomplishments | What you've finished is kept: deleting or purging a card, deleting an epic or idea no longer lowers the Hall's medals, Momentum or the card counts behind achievements (a new `accomplishments` table, filled from what's already Done on first use). Reopening a card still takes it off the count; a finished epic or started idea stays counted. |
| API keys | `revoke-api-key` takes the key's prefix (as `list-api-keys` shows it, e.g. `hb_AbC1234`) instead of its name. Names can repeat, and revoking by name removed every key with that name. |
| Look | A new colour scheme (violet, light and dark) and rounder panels throughout. The installed app's status bar and the app icon (white HB on violet; tab, Home Screen and notifications) follow it. |
| Layout | The tab bar and header are replaced by a **sidebar** (Home, Kanban, Table, Calendar, Ideas, Automation) and a **top bar** with search, **Filters**, **Epics**, **Categories**, **New card**, the bell and your **avatar**. The sidebar shows names; **Collapse** at its bottom folds it to icons (remembered on that browser). |
| Filters | Owner, category and epic are behind one **Filters** button: a dropdown on wider screens, a panel from the bottom on phones. Mix and match; the button counts the filters that are on; **Clear filters** resets them. |
| Phones | Below 700px: no sidebar, and a **bottom bar** with three views you pick (**More → Edit bottom bar**; the first is where Homebase opens), **+** (New card, Reminder, Idea) and **More** (search and filters, the other views, Epics, Attic and, for admins, Categories). Notifications are the header's bell; Settings is in the avatar menu. |
| Search | Typing in the search box lists the matching cards underneath (arrow keys and Enter work too). Picking one goes to Kanban, highlights the card and opens it (expanding its column if it was minimized). The views still filter as you type. |
| Settings | A **Settings** page (`#settings`) holds Profile and, for admins, User Mgmt, Activity Log and Server Status. The Customize dialog is gone: the bottom bar is picked from More, and Home is arranged with its cog. The avatar's menu is now Settings, Attic, **Hall of Accomplishments**, **Themes** and Logout. |
| Home | Redesigned: four number tiles (open cards, due/overdue, automation findings, unread), then **Needs your attention** (reminders and cards coming due, grouped Overdue / Today / Coming up), **Watching**, **Active epics** with progress bars, **My open cards** (first six, then Show all), the **Automation inbox**, **Ideas** and **Recent activity**, which merges notifications with other people's changes to your cards. Four columns on wide monitors (1800px and up), three on desktop, two on tablets, one on phones. The cog at the top right lets you drag the widgets where you want them, in place (or use their arrows); the layout is saved to your account, once for each screen size; **Reset** goes back to the default layout and, on wider screens, the default sidebar order. While arranging you can also drag the sidebar's views into a new order (or Alt+↑/↓), which also orders the phone's bottom bar. The **Open cards** tile and My open cards' **Open board** open Kanban filtered to your cards (other filters cleared), so the board matches the count. **+ Reminder** and **+ Idea** add one from anywhere. Every action is kept: tick, snooze and Make card on reminders, Done recently, marking notifications read, and minimized sections stay minimized. |
| Dialogs | On phones every dialog (cards, the notification inbox, settings) fills the screen with a × to close. **Back** (button or swipe) now closes the dialog instead of leaving the page underneath. On a card with unsaved edits, Back, Escape, a click outside and × all ask before discarding them. |
| Kanban | On phones and narrow tablets (860px and narrower) the columns are a sideways strip, one at a time, with status chips above to jump between them. Dragging there reorders within a column; to move a card to another column, change its **Status**. |
| Table | On phones each row is a small card (no sideways scrolling); empty fields are left out. |
| New card | The New card dialog starts with a **Card / Epic** switch: Epic opens the Epics dialog with the title you'd typed. |
| Calendar | A fourth mode, **Agenda**: four weeks from the day shown, listing the days that have something planned; a card spanning several days is listed once, with its range. When the four weeks include today, open cards that went overdue before them are listed first, under **Overdue**. The calendar still remembers the mode you used last. |
| Momentum | A new Home widget: the cards you finished each day this week, Monday to Sunday, and how far ahead you are of the same point last week. No streaks: a day off costs nothing, and a slower week shows no percentage. A card counts for its owner, or, unowned, for whoever moved it to Done. Cards now record when they went to Done and who moved them (`completed_at`, `completed_by`); cards already in Done get their last change as an estimate. |
| Epics | **Epic complete:** move the last open card of an epic to Done and a trophy card celebrates it: cards, how many days it took (from its start date, else when it was made) and 100%. Only for the person who finished it. **Hall of Accomplishments** (account menu, or More on phones): three medal cards with the trophy (gold: epics completed, silver: cards completed, bronze: ideas turned into cards), then your achievements. In the API, epics gain `finished_at`, `finished_by` and `duration_days`. |
| Achievements | 14 **hidden achievements**, each person's own, shown as "???" until found (first card, 10 and 100 cards, 5 in a day, on time, 3+ days late, a month-old card, early bird, night owl, weekend, beating last week, finishing an epic, starting an idea, finishing a card that started as an idea). A toast announces each as it's found; the Hall of Accomplishments lists them under **Your achievements**, below the medals. Found ones stay, even if the card is reopened. `GET /api/achievements`. |
| Tests | The browser checks (about 230, Playwright) are in the repo: `tests/browser/`, run by hand as `docs/testing.md` describes. They also cover Themes, the avatar, Momentum, the epic celebration, the Hall and achievements. |
| Avatar | **Settings → Profile** sets your avatar: a letter or your initials (up to 3; empty is the first letter of your name) and any colour (**Theme colour** goes back to the theme's), with a live preview. Saved per account (`avatar_text`, `avatar_color` in `/api/preferences`), so every browser shows it. |
| Themes | Six colour themes, picked from **Themes** in the account menu, each shown with a preview of its colours: Workshop Light, Workshop (dark), and four more dark ones, Deep Ocean (blue), Evergreen (green), Ember (amber) and Obsidian (red). Saved per browser. Buttons in the light-coloured themes use dark text so they stay readable. |
| Sign-in | The sign-in page follows your theme (your choice in the app, else the device's light or dark). |
| Reminders | Ticking a **repeating** reminder now shows under **Done recently** too (the date it was done for, and its next date), so you can see it was done. **Undo** puts it back on that date. Only the latest tick is kept; changing how it repeats clears it. |
| Docs | `CONTRIBUTING.md` UI conventions: the two screen widths (1100px, 700px), the shell, and dialogs and Back. |

## 1.3.0 (2026-12-08)

| Area | Change |
|---|---|
| Customize | A **Customize** item in the account menu: drag the main tabs (or use the arrows) into your own order. It's saved to your account, so it's the same on every device, and the first tab is where Homebase opens. More personal settings can be added to the same dialog later. API: `GET`/`PATCH /api/preferences`. |
| Ideas | A new **Ideas** tab: a scratch pad for things you might do, before they're on the board. An idea needs only a title; notes, a category and a rough size (an afternoon, a weekend, a project) are optional. Each is **private** (only you) or **public** (everyone, AI accounts included); **Mine / All** switches between your own and everyone's shared ones. Open ideas sit on a **free canvas**: drag a tile anywhere to group your thoughts and it stays there (each person has their own layout, saved on the server). On a phone they're a plain list in the canvas's reading order. **Start it** asks whether it becomes **a card** in To Do or, for an idea too big for one card, **an epic** to fill with cards; **Not now** sets it aside under Someday. An AI can add an idea to someone's list for them (`for`). Once a month the bell (and your phone, if you want) nudges you about open ideas you haven't touched in 30 days. The header **search** and the **category filter** work on Ideas too: ideas that don't match vanish as you type, and on the canvas the rest stay where they are. API: `/api/ideas`. |
| Attic | **Archive** and **Trash** are one page, the **Attic**, opened from the account menu where Trash was, with an **Archived / Trash** switch. The Archive tab is gone from the tab bar (old `#archive` links open the Attic). Everyone sees Archived; Trash stays admin-only. Trashed cards are listed like archived ones, with their category stripe. |
| Calendar | On a bigger screen the Month view fills the window: the weeks share the height instead of leaving the bottom empty. Week, Day and phones are unchanged. |
| Epics | Each epic in the Epics dialog has **+ Add card**: a new card already in that epic, and back to the epic after saving, ready for the next one. An idea started as an epic opens there too. **Show cards** now takes you to the Kanban board, filtered to that epic's cards, from whatever tab you were on. |
| Accent stripe | Kanban cards, idea tiles and the Attic and Automation lists have a colored stripe across the top in their category's color (blue without one). It's one shared style (`Homebase.accentTop`, `css/accent.css`) for anything card-like added later. |
| Docs | Test counts in `docs/testing.md` match the suite again (572), with `test_access.py` listed. The full endpoint list in `docs/design.md` now includes Ideas, preferences, phone push and the CA routes. A **UI conventions** section in `CONTRIBUTING.md` writes down the shared patterns (accent stripe, headings with a switch, screen sizes, personal settings). "Profile menu" is now "account menu" throughout. |
| Fixes | Renaming a category now renames it on ideas too, and deleting one clears it from them; before, an idea kept the old name and **Start it** failed with "category does not exist". |
| Fixes | Recoloring, renaming or deleting a category, or deleting an epic, no longer counts as changing its cards, so Done cards are still archived 30 days after their last real change. |
| Fixes | A card's "due" notice no longer comes back (on the bell and the phone) after a busy week pushes it past the 200 notifications each person keeps. |
| Sign-in | A browser that has signed in to an account before is a **known device** for it (a signed cookie, kept a year). Its wrong passwords count on their own, so when every client shares one address (rootless Docker), someone else's wrong passwords can no longer lock you out of the devices you use. Only a first sign-in on a new or cleared browser still shares the count. A password, role or active change ends it. |
| Code | Writes that changed several rows each used their own copy of the start/commit/undo code; they now all use `database.transaction()`. Archiving a card, and renaming or deleting a category, now check the card or category after taking the write lock, so a change at the same moment can't slip in between (a card moved out of Done can no longer be archived, and a rename can no longer leave cards on an old name). |
| Dependencies | `urllib3` and `certifi`, which phone notifications use directly, are listed in `requirements.txt` instead of arriving only through `pywebpush`. |
| Privacy | The Activity log no longer records reminder titles. Reminders are private, but admins read the log. Older entries keep their titles. |
| Ideas | On an idea tile, **Delete** sits on the left and **Not now** / **Start it** on the right, like Save in a dialog. Opening your own idea now offers **Start it** beside Save; it saves what you changed first, then asks card or epic. |
| Reminders | **Make card** opens a **New card** dialog filled in from the reminder, and nothing is made until **Create card**: Cancel leaves the reminder as it was, so a stray tap no longer turns it into a card. API: `POST /api/reminders/<id>/card` takes any `POST /api/cards` field; the reminder fills in the rest. |
| Reminders | **Snooze** picks a date from a **Calendar** button (it was a blank square on iPhone). Opening it on an iPhone no longer snoozes the reminder to today by itself. |
| Phones | Tapping the reminder boxes on Home (add, date, repeat, snooze) no longer zooms the page on iPhone and iPad. The Attic's **Empty trash** button has room below it on a phone. |
| Buttons | One placement rule everywhere (written down in `CONTRIBUTING.md`): what finishes things on the right, the main action last; Delete and Reset on the left. Confirm dialogs (Delete idea, Delete card…) keep Cancel and Delete on the right, and **Update now** in Server status is last. |
| Fixes | Starting an idea checks it under the write lock, so two clicks (or two devices) make one card, not two; starting one as an epic is all-or-nothing, never an epic with the idea left unstarted. |
| Privacy | A phone that changes hands mid-send (someone else signs in on that browser) no longer gets the previous owner's alert: each send re-checks the device's owner first. |
| Automation | When a scan changes a card's title or description, the previous values are kept in a comment first ("Previous state before the … scan (kept for history):"), so each card holds a running history until it's closed. A long old description is truncated to the comment limit. A Done card that reopens keeps its old state the same way; a scan that finds the card unchanged still adds nothing. |
| Automation | A new finding's card is owned by the AI that reported it until you accept it, so background updates don't ring your bell. The report's `owner` still hears about new findings, reopened cards and reminders. Accepting makes the card yours (unless someone already reassigned it), and from then on its updates ring your bell like any card you own. Cards that already exist keep their owner. |

## 1.2.0 (2026-12-04)

| Area | Change |
|---|---|
| Calendar week and day | The Calendar has a **Month / Week / Day** switch. Week lists every card planned on each day of the week in full; Day lists one day's cards with their details. Click a day's number in Month (or its heading in Week) to open it; each day has **+ Add card**. |
| Server Status | Tiles at the top for the release version (with the commit underneath), database size, app uptime and machine uptime. A **Background services** list shows phone push delivery, registered devices, pending and recently failed deliveries, and the last successful backup, which `backup.sh` now records. Cards keeps created, archived and deleted for good; the per-column and "Everything else" rows are gone. |
| Reminder dates | Reminders take their date from a calendar button (it starts on today), with the chosen day shown beside it; typing a date in words is gone. On phones only the calendar icon shows. |
| Snooze on Home | Snooze on an unread reminder notice on Home opens its choices below the button, leaving the notice its full width. |
| Setup asks about phone notifications | With HTTPS on, `./setup.sh` offers phone notifications and asks for the contact address (`PUSH_CONTACT`), checked by the same rule as the app, then says how to make phones trust the board. Turning HTTPS off leaves a hand-set `PUSH_CONTACT` alone, for Tailscale or a proxy. |
| Uninstall | `./uninstall.sh` now offers, last, to delete the Homebase folder, so a fresh `git clone` and `./setup.sh` work straight after. `backups/` and `.env` are moved to `~/homebase-saved-<date>` first, changes not in git are named before you answer, and the folder is kept unless you say yes. |

## 1.1.0 (2026-12-04)

| Area | Change |
|---|---|
| Home tab | A new first tab, now the default: your reminders, your open cards by column, unread notifications, and recent changes other people made to your cards. `#kanban` and the other tab links still work. |
| Reminders | Private dated reminders, added and ticked off on Home (`/api/reminders`). Cards you own that are due within 3 days show alongside them. |
| Notifications | The bell tells you once when a reminder's date comes and when a card you own is coming due or overdue. |
| Repeating reminders | Daily, weekly, monthly or yearly. Ticking one off moves it to its next date; month-end and leap-day dates stay put. |
| Snooze | Tomorrow, Next week or a date, from Home or straight from the bell. |
| Card reminders | "My reminders" in each card lets you set a reminder about that card. A reminder's **Make card** turns it into a card you own, due on its date. |
| Watchers | Each card has Watchers: you watch cards you create, can watch any card, and can add other people. Watchers hear about comments, moves, owner and due date changes. Home lists cards you watch, and Recent activity includes them. After the upgrade, creators watch their existing open cards. |
| Home on phones | Each Home section minimizes from its heading (remembered in that browser), and the view tabs scroll sideways on narrow screens instead of being cut off. |
| Filters on phones | The header is one row: search, a **Filters** button showing how many filters are on, and **+**. Filters opens a panel from the bottom with large Owner, Category and Epic pickers, Clear filters, and the Epics and Categories buttons. Wide screens are unchanged. |
| Phone notifications | Homebase installs from Safari's **Add to Home Screen** and sends lock-screen alerts (Web Push, iOS 16.4+, also Android and desktop browsers): comments, watched-card changes, assignments, reminders and due dates. Turned on per device under **Profile**, where each person also picks which kinds reach their phone (the bell keeps everything), with a test, a device list and an option to hide alert text. Needs `PUSH_CONTACT` and a trusted https address; nothing has to reach the server from outside. The Activity log notes each device turned on or stopped, and why. Retries with backoff, never sends notifications from before a device was added, and refuses push endpoints outside the known push services. |
| Certificate phones can trust | **Server Status → Make a certificate phones can trust** makes Homebase its own certificate authority, limited by name constraints to the addresses in `HTTPS_HOSTS` (host names and IP addresses both, even when `HTTPS_HOSTS` has only one kind; a CA made before that is made again at the next start), and signs the server's certificate with it at every start. Phones, browsers and AIs install the CA once (phones from `/homebase-ca.cer`, no sign-in needed) and keep trusting the board through renewals. `backup.sh` copies its key; restoring it is two files. Needed for phone notifications without a public certificate. |
| Notifications on phones | The bell opens its own pop-up over the page, with a close button and only the list scrolling, instead of a drop-down attached to the header that could run off the screen. Computers keep the drop-down. |
| Updates reach open pages | Every answer says which version the server runs. A page or Home Screen app that is out of date reloads itself when you come back to it, or shows **Reload** if a dialog is open or you are typing. Until it reloads, the server refuses changes from it (409), so nothing is saved by an old version. API keys are unaffected. |
| Background worker | Reminders and due cards now reach the bell on time, not only when a bell asks. One worker does it, with another taking over if it stops; `HOMEBASE_SCHEDULER=0` turns it off. |
| Backups | `backup.sh` also saves the phone notification key (`homebase-auto-<TS>.vapid.pem`). |
| Faster entry | Type when: "tomorrow", "fri", "in 2 weeks", "dec 20", "12/20", with a preview of the date. Home lists reminders done in the last week, with Undo. |

## 1.0.0 (2026-12-02)

The first release.

| Area | Change |
|---|---|
| Name | The project is now **Homebase**, inside and out. "Kanban" stays only as the name of the board view. |
| Rename (breaking) | Docker service and container `homebase`, volume `homebase-data`, database `homebase.db`, backups `homebase-auto-*.db`, env vars `HOMEBASE_*`, keys folder `~/.config/homebase`, JS namespace `Homebase`, logger `homebase`. |
| API keys | New keys start with `hb_`. Existing `kb_` keys keep working. |
| Repo | Moved into its own repository, with its history. Docs moved to `docs/`, with a new README, CONTRIBUTING and this changelog. |
| Requirements | `pytest` moved to `requirements-dev.txt`, so the Docker image no longer installs it. |
| CI | GitHub Actions runs the test suite on every push and pull request. |
| AI access | AIs call the REST API directly with their own account's key (an earlier MCP wrapper was dropped). |
| Automation tab | `POST /api/automation/report` turns scan findings into cards in a review inbox (one card per fingerprint, reopen on recurrence, monthly reminders). An example sender is in `scanners/`. |
| Archive | Done cards are archived after 30 days (can be turned off). Admins search the archive, restore cards, and export-then-purge to JSON and CSV. |
| Start dates | Moving a card into In Progress fills an empty start date with today. |
| Category colors | 10-color palette; each category shows a colored dot. New categories get the least-used color; admins change it with the swatch in Categories. |
| Category filter | Header dropdown (All / one category / No category), combined with search, owner and epic filters in all views. |
| Comments | Comments on cards, @mentions with suggestions, 💬 counts on the board. |
| Notifications | Bell next to your name: mentions, comments on your cards, cards and epics assigned to you, your cards moved by others. |
| Epics | Epics window with progress bars; anyone creates and edits, admins delete. Epic field, badge, Table column and filter. |
| Trash | Deleting moves a card to the trash (with its comments). Admins restore or delete forever (logged first). |
| Creator delete | Anyone, AIs included, can delete cards they created; admins any card. |
| Revert | Activity Log entries for card edits get a Revert button; deleted cards get Restore. |
| Fix | New cards were always created in To Do, whatever column was chosen. |
| Fix | Auto-archive skipped its first runs on a machine booted less than 5 minutes ago. |
| Fix | On touch screens, opening Categories no longer focuses the name box and pops up the keyboard. |
| Board | On touch screens, hold a card briefly (200 ms) before dragging it, so scrolling doesn't move cards. Mouse drags are unchanged. |
| Icon | Browser tabs and home-screen shortcuts show the HB icon, on the board and the sign-in page. PNG icons may be cached for a day so bookmarks can keep them; everything else is still `no-store`. |
| Server Status | Admins: profile menu → **Server Status** shows the database size, card counts (created, archived, trash, deleted for good), uptime and the installed commit. **Check for updates** compares it with `main` on GitHub; the check never installs anything. `UPDATE_REPO` sets or turns off the repo. |
| Board | Minimize a column to just its header row with the chevron; still a drop target. Remembered per browser. |
| Board | Columns stretch to full height, so a card can be dropped anywhere down a column. |
| Updates | `update.sh` updates a git-clone install to the latest `main`: backup, build, health check, and rollback of the code if it fails. `install-updater.sh` (optional) lets a request file start it through systemd. See [Update with `update.sh`](docs/deployment.md#update-with-updatesh). |
| Update now | Admins can install the latest `main` from Server Status, with progress and the result shown. Off by default; needs the host helper and `UI_UPDATES=true`. See [Turn on Update now](docs/deployment.md#turn-on-update-now-optional). |
| Restart app | Admins can restart the app (not the machine) from Server Status in the Docker setup. |
| Fix | A refused update request could log the previous update's outcome twice. |
| Fix | Two workers starting together on an older database could both add the same column, and one crashed. The migration now runs in one `BEGIN IMMEDIATE` transaction, so it happens once and completely or not at all. A database left with only half of a column pair is repaired at startup. |
| API keys | A key's "last used" time is saved at most every 5 minutes instead of on every write request, and skipped if the database is busy. Before, waiting to save it could fail the request with a 500. The activity log still records every change. |
| API keys | Deactivating a user deletes their API keys (logged as `apikey.remove`). Before, the keys were only blocked, and worked again if the account was reactivated. A deactivated user can't be given a new key. |
| User Mgmt | **Active** and **Deactivated** tabs with counts. It opens on Active. **Create user** is on that tab, and its fields open when you click it. |
| Fix | On touch screens, swiping in a pop-up no longer scrolls the page behind it, which could leave the pop-up stuck. |
| Fix | A scan report is now one database transaction. Before, two reports sent at once could create a stray duplicate card and fail with a 500, and a report that failed midway stayed half applied. |
| Docs | Checked against the code: `hb_` keys in examples, every setting and endpoint listed, git-clone installs. |
| Docs | [docs/self-hosting.md](docs/self-hosting.md), a runbook for a long-running server. |
| API keys (breaking) | API keys never have administrator rights, even on an administrator's account. Before, making an account an admin also gave its key admin access. Scripts that used an admin's key for admin actions now get 403. |
| Fix (docs) | The restore steps in [docs/deployment.md](docs/deployment.md#restore-the-data) could fail with "Permission denied" after already removing the write-ahead log. They now run as root in the container and replace the database only after the copy succeeded. |
| Docs | [docs/self-hosting.md](docs/self-hosting.md) covers following `main` with `update.sh` as well as a fixed version. [docs/design.md](docs/design.md) lists every tab and notification. |
| HTTPS | Optional HTTPS with no proxy: `HTTPS_PORT=9443` and `HTTPS_HOSTS` in `.env` make Homebase serve HTTPS on that port (instead of HTTP on 8080) and create its own self-signed certificate, or use yours. In Server Status, admins download the certificate for AIs and scripts, and can install their own: from a signing request for their CA, or with its key. The bell reminds admins before a certificate expires. Off by default. See [Turn on HTTPS](docs/deployment.md#turn-on-https-optional). |
| Ports | The port line in `docker-compose.yml` changed. If you edited it, run `git checkout docker-compose.yml` before updating, then put your port back. Nothing changes for other plain-HTTP installs. |
| Setup | `./setup.sh` sets up Homebase with Docker by asking a few questions, with a list of common time zones (Central is the suggestion), including HTTPS and **Update now**. Run it again to change settings; data, `SECRET_KEY` and other settings are kept. |
| Setup | `install-updater.sh` stops with an explanation, before changing anything, when run with `sudo`, when files belong to another user, or when the background helper can't use Docker. |
| Setup | `.env.example` no longer sets `PORT` and `HOST`, which do nothing in Docker. The app logs a warning if `PORT` is changed there. |
| Backups | `./setup.sh` can turn on nightly backups (a systemd timer, `install-backups.sh`) and runs the first one right away. `BACKUP_KEEP` in `.env` sets how many to keep (default 14), and setup asks for it. |
| Uninstall | `./uninstall.sh` removes Homebase. Data is kept unless you type `delete`, after a last backup. It also cleans up the `update/` folder and systemd leftovers, and offers to turn off lingering and leave the `docker` group. |
| Startup | Two workers creating a new database at the same moment could fail with "database is locked" and stop the app. They now wait for each other. |
| Layout | The application code moved into `homebase/`: `features/`, `routes/`, `system/`, `static/` and `templates/`. Nothing changes for existing installs: the scripts, compose files, settings and `flask --app app:create_app` commands stay where they were. |
| Scripts (moved) | `install-updater.sh`, `install-backups.sh`, `deploy-verify.sh` and `host-checks.sh` are now in `scripts/`. Background services already set up keep working. `setup.sh`, `update.sh`, `backup.sh` and `uninstall.sh` stay where they were. |
| Code | `auth.py` is split into sign-in, users, API keys and commands; shared helpers are in `homebase/common/`. The JavaScript is grouped into `core/`, `views/` and `dialogs/`, and `styles.css` is split by area. No behavior changes. |
| Tests | Grouped into `tests/app/` and `tests/scripts/`, with one shared `app` fixture. |
| Fix | Saving a card or an epic no longer overwrites what someone else (often an AI) changed since you loaded the page. Only the fields you edited are sent; if the same field was changed, the save is refused with a message. The API has an optional `expected` for this. |
| Activity log | Account changes are recorded: new users, role, active, name and email changes, and that a password was changed. |
| Updates | When extra or edited files stop an update, the message names them and says what to do. |
| CI | Every push and pull request also builds the Docker image, waits until it's healthy, and signs in, with HTTP and with HTTPS. |
| Docs | All settings are in one table, in the README. The self-hosting guide links to the deployment guide instead of repeating its steps. |
| Code | All pop-ups share one frame (`static/js/core/dialog.js`). They work as before. **Close** is now the same size and at the bottom right in User Mgmt, Activity Log and Epics too, and Profile and Create user have **Cancel** before the main button. |
| Fix | On touch screens, opening Profile or Activity Log no longer pops up the keyboard. |
| Fix | Escape on a confirm box, or while renaming a category, no longer closes the pop-up behind it too. |
| Epics | **Archive** an epic once all of its cards are in Done: its cards move to the Archive tab with it. **Restore epic** brings them back. |
| Removed | The code and instructions for moving over from a Kanban-named install (`kanban.db`, `kanban-auto-*` backups). API keys starting with `kb_` still work. |
| License | MIT. |

Tests: 302 passing. See [docs/testing.md](docs/testing.md).

## 2026-11-30: activity log and API key reset

| Area | File | Change |
|---|---|---|
| Activity log | `activity.py`, `routes/cards.py`, `routes/categories.py` | Every card and category change is appended to `activity.log` as JSON: who, browser or which API key, and old → new values. Capped at 20 MB (two rotating 10 MB files), safe across gunicorn workers. See [Activity log](docs/design.md#activity-log). |
| Activity viewer | `routes/activity.py`, `static/js/activity.js` | **Activity Log** in the profile menu (admins): the 500 most recent changes, with a user filter and search. `GET /api/activity`. |
| API key reset | `auth.py`, `static/js/users.js` | **Reset API key** / **Create API key** in User Mgmt replaces a user's keys with one new key, shown once with a Copy button. `POST /api/users/<id>/api-key`. Logged as `apikey.reset` (prefixes only). |
| User Mgmt layout | `static/js/users.js`, `styles.css` | Each user's name and details sit above the action buttons, which wrap instead of cutting the name off. Each user also shows their API key status. |
| Key lookup | `auth.py` | API-key requests carry the key's name, so the log can tell AIs apart. |

Tests: 48 passing (17 new in `tests/test_activity.py` and `tests/test_api_key_reset.py`).

## 2026-11-29: hardening

| Area | File | Change |
|---|---|---|
| Login throttling | `auth.py`, `database.py` | New `login_failures` table. 5 failed sign-ins per username per client IP, or 20 per IP, within 15 minutes → HTTP 429 with `Retry-After`. A successful sign-in clears that username's failures. |
| SQLite settings | `database.py` | WAL journal mode, 5 s busy timeout, foreign keys enforced on every connection. |
| Atomic card edits | `cards.py` | Editing fields and changing a card's column in one `PUT` now commit together or not at all (previously two separate commits). |
| Position race | `cards.py` | Create, move and delete run under `BEGIN IMMEDIATE`, so two cards created at once can no longer get the same position. |

Scripts and docs:

- `backup.sh` (new): WAL-safe online backup via SQLite's backup API, with an integrity check. Saves `backups/kanban-auto-<timestamp>.db` and keeps the newest 14. Manual backups are never pruned.
- `deploy-verify.sh`: no longer reads a credentials file or a hardcoded path. It takes the password from `$KANBAN_PASSWORD` (or prompts), accepts the base URL as an argument, and sends the password on stdin.
- `docs/deployment.md`: the backup section uses `backup.sh` (a plain `docker cp` is unsafe in WAL mode); the restore step now removes `kanban.db-wal` / `-shm`.
- Regular-user (non-admin) accounts for AI agents, each with its own API key: their actions are attributed to them, and admin actions return 403.

Tests: 31 passing (10 new in `tests/test_hardening.py`).

## Earlier: version 1 and follow-ups

Version 1 was validated end to end: a full pass of the API (44 automated
checks against a fresh database), persistence across an application restart,
and manual browser checks of the board, drag and drop, editing, and deletion.
The [Definition of Done](docs/design.md#definition-of-done) checklist is
fully satisfied.

Then came card **search**, the **Table** and **Calendar** views, user-defined
**categories**, start dates, sign-in with admin and user roles, card owners,
API keys for AIs and scripts, and dark mode.
