/* Home tab: what concerns the signed-in user, as a grid of panels (UI
   refresh). Two number tiles (open tasks, ideas), then: My day, Momentum, Needs your attention (their cards coming
   due plus private reminders, by Overdue / Today / Coming up) and Watching;
   Active epics and My open cards; the Automation inbox, Ideas, and Recent
   activity (notifications and other people's changes to their cards, merged).
   Admins whose scanners watch something also get Systems (systems.js).
   With an AI set up, the Briefing comes first (features/briefing.py).
   Cards, epics and findings come from Homebase.state; reminders,
   notifications, activity and ideas are fetched when Home is shown. */
window.Homebase = window.Homebase || {};

Homebase.home = (function () {
  const DUE_SOON_DAYS = 3;
  const DONE_SHOWN_DAYS = 7;
  const DONE_SHOWN_MAX = 10;
  const ACTION_VERBS = {
    'card.create': 'created',
    'card.update': 'edited',
    'card.move': 'moved',
    'card.archive': 'archived',
    'card.unarchive': 'unarchived',
    'card.delete': 'moved to the trash',
    'card.restore': 'restored',
    'card.revert': 'reverted a change to',
    'comment.create': 'commented on',
    'comment.delete': 'deleted a comment on',
  };

  // Log fields that are one thing to a person (an id and its display name).
  const FIELD_NAMES = { owner_id: 'owner', owner_name: 'owner', epic_id: 'project', epic_title: 'project' };

  let reminders = [];
  let done = [];
  let showDone = false;   // the Done recently list stays open across redraws
  let notifications = [];
  let activity = [];
  let ideas = [];
  let momentum = null;   // GET /api/home/momentum
  let weather = null;    // GET /api/weather: {place, reading}
  let pickingPlace = false;   // an admin is choosing the house's place
  let picker = null;          // that form, kept across redraws so a refresh doesn't wipe what's typed
  let myDay = null;      // GET /api/home/my-day
  let briefing = null;   // GET /api/assistant/briefing: {lines, alert, note}
  let briefingLoading = null;
  let briefingWriting = false;   // the AI is at work on its remark
  let briefingTried = false;     // once per page: an AI that is off isn't asked again and again
  let briefingError = '';
  let showAllCards = false;   // My open cards: the first CARDS_SHOWN, or all
  let showAddReminder = false;
  let loading = null;
  const CARDS_SHOWN = 6;
  const PANEL_ROWS = 4;       // Automation inbox and Ideas
  const ACTIVITY_ROWS = 12;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function root() { return document.getElementById('home-root'); }
  function visible() {
    const view = document.getElementById('view-home');
    return view && !view.hidden;
  }

  function addDays(key, days) { return Homebase.dates.addDays(key, days); }
  function prettyDate(key) { return Homebase.dates.label(key); }

  function workflows() { return Homebase.state.workflows || []; }
  function doneStatus() {
    const list = workflows();
    return list.length ? list[list.length - 1].status : 'done';
  }
  function statusLabel(status) {
    const entry = workflows().find(function (w) { return w.status === status; });
    return entry ? entry.label : status;
  }

  function myOpenCards() {
    const me = Homebase.state.user;
    const done = doneStatus();
    const cards = Homebase.automation ? Homebase.automation.onBoard(Homebase.state.cards) : (Homebase.state.cards || []);
    return cards.filter(function (c) { return me && c.owner_id === me.id && c.status !== done; });
  }

  // Minimized sections, remembered in this browser like minimized board columns.
  const COLLAPSED_KEY = 'homebase.collapsedHome';

  function collapsedKeys() {
    try {
      const value = JSON.parse(localStorage.getItem(COLLAPSED_KEY) || '[]');
      return Array.isArray(value) ? value : [];
    } catch (_err) {
      return [];
    }
  }

  function storeCollapsed(key, collapsed) {
    const list = collapsedKeys().filter(function (k) { return k !== key; });
    if (collapsed) list.push(key);
    try { localStorage.setItem(COLLAPSED_KEY, JSON.stringify(list)); } catch (_err) { /* private mode */ }
  }

  // A section whose heading minimizes and expands it; the count stays visible.
  // link (optional): [label, onClick] shown at the heading's right.
  function section(key, title, count, link) {
    const box = el('section', 'home-section home-' + key);
    const head = el('h3', 'home-section-title');
    const toggle = el('button', 'home-toggle');
    toggle.type = 'button';
    toggle.append(el('span', 'home-chevron'), el('span', '', title));
    if (count) toggle.append(el('span', 'home-count', String(count)));
    function set(collapsed) {
      box.classList.toggle('is-collapsed', collapsed);
      toggle.setAttribute('aria-expanded', String(!collapsed));
      toggle.title = collapsed ? 'Expand' : 'Minimize';
    }
    toggle.addEventListener('click', function () {
      const collapsed = !box.classList.contains('is-collapsed');
      set(collapsed);
      storeCollapsed(key, collapsed);
    });
    set(collapsedKeys().indexOf(key) !== -1);
    head.append(toggle);
    if (link) {
      const go = el('button', 'btn btn-small home-head-link', link[0]);
      go.type = 'button';
      go.addEventListener('click', link[1]);
      head.append(go);
    }
    box.append(head);
    return box;
  }

  function cardButton(card) {
    const button = el('button', 'home-link', card.title);
    button.type = 'button';
    button.title = 'Open task';
    button.addEventListener('click', function () { Homebase.morph(button, function () { Homebase.modal.openEdit(card); }); });
    return button;
  }

  async function act(promise) {
    try {
      await promise;
      await load();
    } catch (error) {
      Homebase.toast(error.message, 'error');
    }
  }

  function go(view) { location.hash = view; }

  // Two letters for a badge: "patch-scanner" → "PS", "Jamie Lee" → "JL", "jamie" → "JA".
  function initials(name) {
    const words = String(name || '?').split(/[\s._-]+/).filter(Boolean);
    const text = words.length > 1 ? words[0][0] + words[1][0] : (words[0] || '?').slice(0, 2);
    return text.toUpperCase();
  }
  function badge(text) { return el('span', 'home-source', text); }

  // ---- Number tiles ----

  function tile(label, value, note, tone, onClick) {
    // A div acting as a button, so the cog's × button can sit inside it (a button can't hold one).
    const box = el('div', 'home-tile');
    if (onClick) {
      box.tabIndex = 0;
      box.setAttribute('role', 'button');
      box.addEventListener('click', onClick);
      box.addEventListener('keydown', function (event) {
        if (event.target === box && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); onClick(event); }
      });
    }
    box.append(el('span', 'home-eyebrow', label), el('b', tone ? 'is-' + tone : '', String(value)), el('small', '', note));
    return box;
  }

  // Every tile there is, in the order the cog's shelf offers them; preferences.TILES on the server must match.
  // Homebase isn't work: no due/overdue, decision or unread tiles (the widgets, the Home tab's badge and the bell show those).
  const TILES = ['tasks', 'ideas', 'reminders', 'projects', 'done'];
  const TILE_NAMES = { tasks: 'Open tasks', ideas: 'Notes', reminders: 'Reminders', projects: 'Projects', done: 'Done this week' };
  function tilesNow() { return (Homebase.state.preferences && Homebase.state.preferences.home_tiles) || ['tasks', 'ideas']; }

  function makeTile(name) {
    const today = Homebase.todayKey();
    if (name === 'tasks') {
      const cards = myOpenCards();
      const first = workflows().length ? workflows()[0].status : 'todo';
      const started = cards.filter(function (c) { return c.status !== first; }).length;
      return tile(TILE_NAMES.tasks, cards.length, started + ' on it', '', function () { Homebase.filters.showMine(); go('tasks'); });
    }
    if (name === 'ideas') {
      const someday = ideas.filter(function (i) { return i.status === 'parked'; }).length;
      return tile(TILE_NAMES.ideas, ideas.filter(function (i) { return i.status === 'open'; }).length,
        someday + ' for someday', '', function () { go('notes'); });
    }
    if (name === 'reminders') {
      const due = reminders.filter(function (r) { return r.remind_on <= today; }).length;
      return tile(TILE_NAMES.reminders, reminders.length, due + ' for today', '');
    }
    if (name === 'projects') {
      const open = (Homebase.state.epics || []).filter(function (e) { return e.status !== 'done'; });
      const left = open.reduce(function (sum, e) { return sum + e.card_count - e.done_count; }, 0);
      return tile(TILE_NAMES.projects, open.length, left + (left === 1 ? ' task' : ' tasks') + ' to go', '',
        function () { Homebase.epics.open(); });
    }
    const total = momentum ? momentum.total : 0;
    return tile(TILE_NAMES.done, total, total === 1 ? 'task finished' : 'tasks finished', '');
  }

  function tiles() {
    const row = el('div', 'home-tiles');
    tilesNow().filter(function (name) { return TILES.indexOf(name) !== -1; }).forEach(function (name) {
      const box = makeTile(name);
      box.dataset.tile = name;
      row.append(box);
    });
    return row;
  }

  // ---- Coming up: tasks due soon and your reminders, after today ----

  function dueCardRow(card, today) {
    const row = el('li', 'home-item' + (card.due_date < today ? ' is-overdue' : ''));
    const body = el('div', 'home-item-body');
    body.append(cardButton(card));
    body.append(el('span', 'home-note', card.due_date < today ? 'Task overdue' : 'Task due'));
    row.append(el('span', 'home-icon', '▦'), body, el('span', 'home-date', prettyDate(card.due_date)));
    return row;
  }

  function doneRecently() {
    const since = Date.now() - DONE_SHOWN_DAYS * 24 * 60 * 60 * 1000;
    function at(r) { return r.done_at || r.last_done_at; }
    return done.filter(function (r) { return Date.parse(at(r)) >= since; })
      .sort(function (a, b) { return at(b).localeCompare(at(a)); })
      .slice(0, DONE_SHOWN_MAX);
  }

  // Coming up: what's after today (today and overdue are in My day).
  function attentionSection() {
    const today = Homebase.todayKey();
    const soon = addDays(today, DUE_SOON_DAYS);
    const entries = [];
    for (const card of myOpenCards()) {
      if (card.due_date && card.due_date > today && card.due_date <= soon) entries.push({ date: card.due_date, card: card });
    }
    for (const reminder of reminders) {
      if (reminder.remind_on > today) entries.push({ date: reminder.remind_on, reminder: reminder });
    }
    entries.sort(function (a, b) { return a.date.localeCompare(b.date); });

    // Key 'reminders': keeps the minimized state people had for the old Reminders section.
    const box = section('reminders', 'Coming up', entries.length);
    if (entries.length) {
      const list = el('ul', 'home-list');
      for (const entry of entries) {
        list.append(entry.card ? dueCardRow(entry.card, today) : Homebase.reminders.row(entry.reminder));
      }
      box.append(list);
    } else {
      box.append(el('p', 'home-empty', 'Nothing coming up. Your reminders, and tasks due in the next '
        + DUE_SOON_DAYS + ' days, show here.'));
    }
    const add = el('details', 'home-add-wrap');
    add.open = showAddReminder;
    add.addEventListener('toggle', function () { showAddReminder = add.open; });
    add.append(el('summary', 'btn btn-small home-head-link', '+ Add reminder'), Homebase.reminders.form());
    box.append(add);
    const finished = doneRecently();
    if (finished.length) {
      const more = el('details', 'rem-done-list');
      more.open = showDone;
      more.addEventListener('toggle', function () { showDone = more.open; });
      more.append(el('summary', '', 'Done recently (' + finished.length + ')'));
      const list = el('ul', 'home-list');
      finished.forEach(function (r) { list.append(Homebase.reminders.doneRow(r)); });
      more.append(list);
      box.append(more);
    }
    return box;
  }

  // My day: today's tasks, how many are in progress, and how many you finished. The server
  // counts them all for one date, its own (features/my_day.py).
  function myDaySection() {
    const box = section('myday', 'My day');
    if (!myDay) {
      box.append(el('p', 'home-empty', 'Loading…'));
      return box;
    }
    const total = myDay.total, left = myDay.remaining, finished = myDay.completed, percent = myDay.completion_percent;

    const ring = el('div', 'day-ring', percent + '%');
    ring.style.setProperty('--done', percent + '%');
    ring.setAttribute('role', 'img');
    ring.setAttribute('aria-label', percent + '% of today’s tasks completed');
    const words = el('div');
    words.append(el('strong', '', !total ? 'A clear day' : left ? (finished ? 'Keep it going' : 'Ready when you are') : 'All done for today'),
      el('span', '', !total ? 'Nothing due or in progress.' : left + (left === 1 ? ' more task' : ' more tasks') + ' to complete'));
    const head = el('div', 'day-head');
    head.append(words, ring);

    const numbers = el('div', 'day-numbers');
    [[total, 'Tasks today', 'Tasks you’re on, due today or overdue, reminders due by today, and what you finished today'],
      [myDay.in_progress, 'On it', 'Tasks you’re on, whenever they’re due'],
      [finished, 'Completed', 'Tasks and reminders you finished today']].forEach(function (n) {
      const number = el('div', 'day-number');
      number.title = n[2];
      number.append(el('b', '', String(n[0])), el('span', '', n[1]));
      numbers.append(number);
    });
    box.append(head, numbers);
    // Today's list: the tasks counted above that aren't done yet, and your reminders due by today.
    const today = Homebase.todayKey();
    const first = workflows().length ? workflows()[0].status : 'todo';
    const items = myOpenCards().filter(function (c) { return c.status !== first || (c.due_date && c.due_date <= today); })
      .map(function (c) { return { date: c.due_date || today, row: function () { return Homebase.tasks.row(c, { project: true }); } }; })
      .concat(reminders.filter(function (r) { return r.remind_on <= today; })
        .map(function (r) { return { date: r.remind_on, row: function () { return Homebase.reminders.row(r, { lock: true }); } }; }))
      .sort(function (a, b) { return a.date.localeCompare(b.date); });
    if (items.length) {
      const list = el('ul', 'task-list day-list');
      items.forEach(function (item) { list.append(item.row()); });
      box.append(list);
    }
    if (myDay.date !== Homebase.todayKey()) {
      box.append(el('p', 'momentum-note', 'Counted for ' + prettyDate(myDay.date) + ', the server’s date (' + myDay.timezone + ').'));
    }
    return box;
  }

  // ---- Active epics ----

  // Momentum: cards you finished each day this week, against the same point
  // last week. Only good news is shown: a slower week has no red number.
  const DAY_LETTERS = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];
  const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
  function momentumSection() {
    const box = section('momentum', 'Momentum');
    if (!momentum) {
      box.append(el('p', 'home-empty', 'Loading…'));
      return box;
    }
    const m = momentum;
    const head = el('div', 'momentum-head');
    const words = el('div');
    const headline = m.total === 0 ? 'A fresh week' : (m.change_percent !== null && m.change_percent > 0) ? 'You’re on a roll' : 'Keep it moving';
    words.append(el('strong', '', headline),
      el('span', '', m.total === 0 ? 'Finish a task to get things going.'
        : m.total + (m.total === 1 ? ' task' : ' tasks') + ' completed this week'));
    const flame = el('span', 'momentum-flame');
    flame.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2c1 3.5 5 6 5 11a5 5 0 0 1-10 0c0-2.2 1-3.8 2.3-5 .2 1.6 1 2.8 2.2 3.4C11 8.5 11.4 5 12 2z"/></svg>';
    head.append(flame, words);
    if (m.change_percent !== null && m.change_percent > 0) head.append(el('span', 'momentum-change', '+' + m.change_percent + '%'));
    const most = Math.max.apply(null, m.days.concat([1]));
    const bars = el('div', 'momentum-bars');
    m.days.forEach(function (count, i) {
      const day = el('div', 'momentum-day' + (i === m.today ? ' is-today' : '') + (i > m.today ? ' is-ahead' : ''));
      const track = el('span', 'momentum-track');
      const fill = el('i');
      fill.style.height = Math.round(100 * count / most) + '%';
      track.append(fill);
      day.title = DAY_NAMES[i] + ': ' + count + (count === 1 ? ' task' : ' tasks');
      day.append(track, el('span', 'momentum-letter', DAY_LETTERS[i]));
      bars.append(day);
    });
    bars.setAttribute('role', 'img');
    bars.setAttribute('aria-label', 'Tasks completed: ' + m.days.slice(0, m.today + 1).map(function (n, i) {
      return DAY_NAMES[i] + ' ' + n;
    }).join(', '));
    box.append(head, bars);
    if (m.change_percent !== null) box.append(el('p', 'momentum-note', 'Compared with your progress at this point last week.'));
    return box;
  }

  function epicsSection() {
    const epics = (Homebase.state.epics || []).filter(function (e) { return e.card_count > 0; })
      .sort(function (a, b) { return (b.card_count - b.done_count) - (a.card_count - a.done_count); });
    const box = section('epics', 'Active projects', epics.length, ['All projects', function () { Homebase.epics.open(); }]);
    if (!epics.length) {
      box.append(el('p', 'home-empty', 'No projects with tasks yet.'));
      return box;
    }
    const list = el('ul', 'home-list home-epic-list');
    for (const epic of epics) {
      const row = el('li', 'home-epic');
      const open = el('button', 'home-epic-link');
      open.type = 'button';
      open.title = 'Show this project’s tasks';
      open.addEventListener('click', function () { Homebase.filters.showEpic(epic.id); go('tasks'); });
      const line = el('span', 'home-epic-line');
      line.append(el('strong', '', epic.title), el('span', '', epic.done_count + ' / ' + epic.card_count + ' tasks'));
      open.append(line, Homebase.epicBar(epic));
      row.append(open);
      list.append(row);
    }
    box.append(list);
    return box;
  }

  // ---- My open cards, grouped by column ----

  function cardsSection() {
    const cards = myOpenCards();
    const box = section('cards', 'My open tasks', cards.length, ['All tasks', function () { Homebase.filters.showMine(); go('tasks'); }]);
    if (!cards.length) {
      box.append(el('p', 'home-empty', 'No open tasks assigned to you.'));
      return box;
    }
    const today = Homebase.todayKey();
    let left = showAllCards ? Infinity : CARDS_SHOWN;
    for (const flow of workflows()) {
      const group = cards.filter(function (c) { return c.status === flow.status; });
      if (!group.length || left <= 0) continue;
      box.append(el('h4', 'home-group', flow.label + ' · ' + group.length));
      const list = el('ul', 'home-list');
      for (const card of group.slice(0, left)) {
        const row = el('li', 'home-item');
        const body = el('div', 'home-item-body');
        body.append(cardButton(card));
        const meta = el('span', 'home-meta');
        if (card.priority) meta.append(el('span', 'badge badge-' + card.priority, card.priority));
        if (card.due_date) {
          meta.append(el('span', 'home-due' + (card.due_date < today ? ' is-overdue' : ''),
            'Due ' + prettyDate(card.due_date)));
        }
        body.append(meta);
        row.append(body);
        list.append(row);
      }
      left -= group.length;
      box.append(list);
    }
    if (cards.length > CARDS_SHOWN) {
      const more = el('button', 'btn btn-small home-head-link home-more',
        showAllCards ? 'Show fewer' : 'Show all ' + cards.length + ' open tasks');
      more.type = 'button';
      more.addEventListener('click', function () { showAllCards = !showAllCards; draw(); });
      box.append(more);
    }
    return box;
  }

  // ---- Cards I'm watching (and don't own) ----

  function ownerName(card) {
    const user = (Homebase.state.users || []).find(function (u) { return u.id === card.owner_id; });
    return user ? Homebase.displayName(user) : (card.owner_name || 'Unassigned');
  }

  function watchingSection() {
    const me = Homebase.state.user;
    const done = doneStatus();
    const cards = (Homebase.automation ? Homebase.automation.onBoard(Homebase.state.cards) : (Homebase.state.cards || []))
      .filter(function (c) {
        return c.owner_id !== me.id && c.status !== done && (c.watcher_ids || []).indexOf(me.id) !== -1;
      });
    const box = section('watching', 'Watching', cards.length);
    if (!cards.length) {
      box.append(el('p', 'home-empty', 'Open a task and choose Watch to follow it here. You watch tasks you create.'));
      return box;
    }
    const today = Homebase.todayKey();
    const list = el('ul', 'home-list');
    for (const card of cards) {
      const row = el('li', 'home-item');
      const body = el('div', 'home-item-body');
      body.append(cardButton(card));
      const meta = el('span', 'home-meta');
      meta.append(el('span', '', statusLabel(card.status)), el('span', '', card.owner_id ? ownerName(card) : 'Unassigned'));
      if (card.due_date) {
        meta.append(el('span', 'home-due' + (card.due_date < today ? ' is-overdue' : ''),
          'Due ' + prettyDate(card.due_date)));
      }
      body.append(meta);
      row.append(body);
      list.append(row);
    }
    box.append(list);
    return box;
  }

  // ---- Needs your decision: findings from your systems' scans, waiting for review ----

  function decide(card, row, accept) {
    row.querySelectorAll('button').forEach(function (b) { b.disabled = true; });
    // Accepting makes the finding (already a card the AI owns) an ordinary task; dismissing ignores it in later scans.
    const done = accept ? Homebase.api.reviewFinding(card.id) : Homebase.api.dismissFinding(card.id, true);
    return act(done.then(function () {
      Homebase.toast(accept ? 'Task created from \u201C' + card.title + '\u201D.' : 'Dismissed. Later scans won\u2019t bring it back.');
      return Homebase.refresh();
    }));
  }

  function automationSection() {
    const findings = Homebase.automation ? Homebase.automation.inbox(Homebase.state.cards) : [];
    const box = section('automation', 'Needs your decision', findings.length,
      ['See all', function () { go('automation'); }]);
    if (!findings.length) {
      box.append(el('p', 'home-empty', 'Nothing waiting. When a scan of your systems finds something, you decide here.'));
      return box;
    }
    const list = el('ul', 'home-list');
    for (const card of findings.slice(0, PANEL_ROWS)) {
      const row = el('li', 'home-item');
      const body = el('div', 'home-item-body');
      const open = el('button', 'home-link', card.title);
      open.type = 'button';
      open.title = 'Open';
      open.addEventListener('click', function () { Homebase.modal.openEdit(card); });
      body.append(open, el('span', 'home-note', card.automation_source + ' · ' + card.automation_severity + ' · ' +
        Homebase.notifications.relative(card.automation_first_seen || card.created_at)));
      const actions = el('span', 'home-decide');
      const accept = el('button', 'btn btn-small btn-primary', 'Create task');
      accept.type = 'button';
      accept.addEventListener('click', function () { decide(card, row, true); });
      const dismiss = el('button', 'btn btn-small', 'Dismiss');
      dismiss.type = 'button';
      dismiss.title = "Won't fix or not a problem: later scans won't bring it back";
      dismiss.addEventListener('click', function () { decide(card, row, false); });
      actions.append(accept, dismiss);
      row.append(badge(initials(card.automation_source)), body, actions);
      list.append(row);
    }
    box.append(list);
    return box;
  }

  // ---- Briefing: what waits for you today, and what the AI makes of it ----

  function briefingOn() { return Homebase.assistant.ready() && hiddenNow().indexOf('briefing') < 0; }

  function greeting() {
    const hour = new Date().getHours();
    return (hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening') + ', ' + Homebase.displayName(Homebase.state.user);
  }

  function small(text, onClick) {
    const button = el('button', 'btn btn-small', text);
    button.type = 'button';
    button.addEventListener('click', onClick);
    return button;
  }

  function briefingSection() {
    const box = section('briefing', 'Briefing', 0);
    if (!briefing) {
      box.append(el('p', 'home-empty', briefingError || 'Loading…'));
      return box;
    }
    const list = el('ul', 'brief-lines');
    briefing.lines.forEach(function (line) {
      const item = el('li');
      if (line.view) {
        const link = el('button', 'home-link', line.text);
        link.type = 'button';
        link.addEventListener('click', function () {
          const parts = line.view.split('systems/');
          if (line.view === 'tasks') Homebase.filters.showMine();
          go(parts.length > 1 ? 'systems/' + encodeURIComponent(parts[1]) : line.view);
        });
        item.append(link);
      } else item.textContent = line.text;
      list.append(item);
    });
    box.append(list);
    const note = briefing.note;
    if (briefingWriting) box.append(el('p', 'home-note', 'The AI is looking at it…'));
    else if (briefingError) box.append(el('p', 'home-note', briefingError));
    else if (note && note.text) {
      const remark = el('div', 'brief-note');
      remark.append(el('strong', '', 'AI'), el('p', '', note.text));
      if (note.links.length) {
        const links = el('div', 'ask-links');
        note.links.forEach(function (link) { const b = el('button', 'ask-link', link.title); b.type = 'button'; b.addEventListener('click', function () { Homebase.assistant.openLink(link); }); links.append(b); });
        remark.append(links);
      }
      box.append(remark);
    }
    const actions = el('div', 'brief-actions');
    if (briefing.lines.some(function (line) { return line.view === 'automation'; })) actions.append(small('Review findings', function () { go('automation'); }));
    if (briefing.alert) {
      actions.append(small('Create investigation task', function () {
        Homebase.newCard({
          title: ('Look into: ' + briefing.alert).slice(0, 200),
          description: briefing.lines.filter(function (line) { return line.view.indexOf('systems/') === 0; }).map(function (line) { return '- ' + line.text; }).join('\n')
            + (note && note.text ? '\n\nThe AI’s remark (check it): ' + note.text : ''),
        });
      }));
    }
    const refresh = small('Ask AI again', function () { writeBriefing(); });
    refresh.disabled = briefingWriting;
    actions.append(refresh, small('Turn off', hideBriefing));
    box.append(actions);
    if (note && !briefingWriting) box.append(el('p', 'home-note', 'AI checked ' + Homebase.notifications.relative(note.made_at)));
    return box;
  }

  // Only this widget: redrawing all of Home would wipe what someone is typing in another.
  function redrawBriefing() {
    const old = root().querySelector('[data-widget="briefing"]');
    if (!old || arranging) return;
    const fresh = briefingSection();
    fresh.dataset.widget = 'briefing';
    const focused = old.contains(document.activeElement) ? document.activeElement.textContent : '';
    old.replaceWith(fresh);
    if (focused) Array.from(fresh.querySelectorAll('button')).filter(function (b) { return b.textContent === focused; }).slice(0, 1).forEach(function (b) { b.focus(); });
  }

  // The facts now; then the AI's remark, if it hasn't made today's yet.
  function loadBriefing() {
    if (!briefingOn()) return Promise.resolve();
    if (briefingLoading) return briefingLoading;
    briefingLoading = Homebase.api.request('GET', '/api/assistant/briefing').then(function (found) {
      briefing = found;
      if (!found.note && !briefingTried && visible()) writeBriefing();
      else redrawBriefing();
    }, function (error) {
      briefingError = error.message;
      redrawBriefing();
    }).finally(function () { briefingLoading = null; });
    return briefingLoading;
  }

  async function writeBriefing() {
    if (briefingWriting) return;
    briefingTried = briefingWriting = true;
    briefingError = '';
    redrawBriefing();
    try { briefing = await Homebase.api.request('POST', '/api/assistant/briefing'); } catch (error) { briefingError = error.message; }
    briefingWriting = false;
    redrawBriefing();
  }

  async function hideBriefing() {
    try {
      Homebase.state.preferences = await Homebase.api.updatePreferences({ home_hidden: hiddenNow().concat('briefing') });
      draw();
      Homebase.toast('Briefing turned off. Home’s cog brings it back.');
    } catch (error) { Homebase.toast(error.message, 'error'); }
  }

  // ---- Systems: the health of what your scanners watch (systems.js) ----

  function systemsSection() {
    const rows = Homebase.systems.rows();
    if (!rows) return null;
    const box = section('systems', 'Systems', 0, ['All systems', function () { go('systems'); }]);
    box.append(rows);
    return box;
  }

  // ---- Ideas: the open ones ----

  // ---- Weather ----

  const sky = Homebase.sky;

  function weatherSection() {
    const admin = Homebase.state.user && Homebase.state.user.role === 'admin';
    const place = weather && weather.place;
    const box = section('weather', 'Weather', null, admin && place && !pickingPlace
      ? ['Change place', function () { pickingPlace = true; draw(); }] : null);
    if (pickingPlace || (admin && weather && !place)) {
      picker = picker || placePicker(place);
      box.append(picker);
      return box;
    }
    if (!place) {
      box.append(el('p', 'home-empty', weather ? 'An admin can turn weather on by setting the house’s town.' : 'Loading…'));
      return box;
    }
    const reading = weather.reading;
    if (!reading) {
      box.append(el('p', 'home-empty', 'Fetching the forecast for ' + place.name + '…'));
      return box;
    }
    const degree = place.units === 'celsius' ? '°C' : '°F';
    const now = sky(reading.code);
    const head = el('div', 'weather-now');
    head.append(el('span', 'weather-icon', now[1]), el('b', 'weather-temp', reading.temperature + degree),
      el('span', 'weather-words', now[2] + ' · ' + place.name));
    head.querySelector('.weather-icon').setAttribute('aria-hidden', 'true');
    const days = el('ul', 'weather-days');
    reading.days.forEach(function (d, i) {
      const s = sky(d.code);
      const day = el('li', 'weather-day');
      const name = i === 0 ? 'Today' : new Date(d.date + 'T12:00:00').toLocaleDateString(undefined, { weekday: 'short' });
      day.title = s[2];
      day.append(el('span', 'weather-day-name', name), el('span', 'weather-icon', s[1]),
        el('span', 'weather-range', Math.round(d.high) + '° / ' + Math.round(d.low) + '°'));
      days.append(day);
    });
    box.append(head, days);
    const minutes = Math.round((Date.now() / 1000 - reading.fetched_at) / 60);
    if (minutes > 90) {   // the checks container couldn't reach the internet for a while
      box.append(el('p', 'home-note', 'Last updated ' + (minutes < 120 ? 'over an hour' : Math.floor(minutes / 60) + ' hours') + ' ago.'));
    }
    return box;
  }

  // For admins: find the town, pick one, choose °F or °C. Only the town (rounded to ~10 km) leaves the house.
  function placePicker(place) {
    const form = el('form', 'weather-pick');
    const intro = el('p', 'home-note', 'Show the forecast on everyone’s Home. Type the house’s town; only the town leaves your network.');
    const row = el('div', 'weather-pick-row');
    const input = el('input');
    input.type = 'search';
    input.placeholder = 'Town or city';
    input.setAttribute('aria-label', 'Town or city');
    input.maxLength = 100;
    const units = el('select');
    units.setAttribute('aria-label', 'Units');
    [['fahrenheit', '°F'], ['celsius', '°C']].forEach(function (u) {
      const option = el('option', '', u[1]);
      option.value = u[0];
      units.append(option);
    });
    units.value = (place && place.units) || 'fahrenheit';
    const find = el('button', 'btn', 'Find');
    find.type = 'submit';
    row.append(input, units, find);
    const results = el('ul', 'weather-results');
    form.append(intro, row, results);
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      results.replaceChildren();
      try {
        const found = await Homebase.api.findPlaces(input.value);
        if (!found.length) results.append(el('li', 'home-empty', 'No town by that name. Try the nearest bigger one.'));
        found.forEach(function (p) {
          const pick = el('button', 'home-link', p.name);
          pick.type = 'button';
          pick.addEventListener('click', async function () {
            try {
              weather = await Homebase.api.setWeatherPlace(Object.assign({}, p, { units: units.value }));
              pickingPlace = false; picker = null;
              draw();
            } catch (error) { Homebase.toast(error.message, 'error'); }
          });
          const item = el('li');
          item.append(pick);
          results.append(item);
        });
      } catch (error) { Homebase.toast(error.message, 'error'); }
    });
    const actions = el('div', 'weather-pick-row');
    if (place) {
      const cancel = el('button', 'btn btn-small home-head-link', 'Cancel');
      cancel.type = 'button';
      cancel.addEventListener('click', function () { pickingPlace = false; picker = null; draw(); });
      const off = el('button', 'btn btn-small home-head-link', 'Turn weather off');
      off.type = 'button';
      off.addEventListener('click', async function () {
        try {
          await Homebase.api.clearWeatherPlace();
          weather = { place: null, reading: null };
          pickingPlace = false; picker = null;
          draw();
        } catch (error) { Homebase.toast(error.message, 'error'); }
      });
      actions.append(cancel, off);
      form.append(actions);
    }
    setTimeout(function () { if (form.isConnected && document.activeElement === document.body) input.focus(); });
    return form;
  }

  function ideasSection() {
    const open = ideas.filter(function (i) { return i.status === 'open'; });
    const box = section('ideas', 'Notes', open.length, ['Open canvas', function () { go('notes'); }]);
    if (open.length) {
      const list = el('ul', 'home-list');
      for (const idea of open.slice(0, PANEL_ROWS)) {
        const row = el('li', 'home-item');
        const body = el('div', 'home-item-body');
        const link = el('button', 'home-link', idea.title);
        link.type = 'button';
        link.addEventListener('click', function () { go('notes'); });
        body.append(link, el('span', 'home-note', idea.everyones ? 'From the ' + Homebase.displayName({ username: idea.creator_name })
          : (idea.private ? 'Private' : 'Shared')));
        row.append(badge('◇'), body);
        list.append(row);
      }
      box.append(list);
    } else {
      box.append(el('p', 'home-empty', 'No open notes. Jot one down before it slips away.'));
    }
    const add = el('button', 'btn btn-small home-head-link home-more', '+ Jot down a note');
    add.type = 'button';
    add.addEventListener('click', function () { Homebase.shell.quickIdea(); });
    box.append(add);
    return box;
  }

  // ---- Recent activity: notifications and other people's changes, merged ----

  function displayName(username) {
    const user = (Homebase.state.users || []).find(function (u) { return u.username === username; });
    return Homebase.displayName(user || { username: username }) || 'Someone';
  }

  function notificationRow(item) {
    const row = el('li', 'home-item' + (item.read_at ? '' : ' is-unread'));
    const open = el('button', 'home-notif');
    open.type = 'button';
    open.append(Homebase.notifications.describe(item),
      el('span', 'home-time', Homebase.notifications.relative(item.created_at)));
    open.addEventListener('click', function () {
      if (!item.read_at) {
        Homebase.api.markNotificationsRead([item.id])
          .then(function () { Homebase.notifications.poll(); load(); })
          .catch(function () { /* stays unread */ });
      }
      Homebase.notifications.openItem(item);
    });
    const who = item.actor_name || item.actor;
    row.append(badge(who ? initials(who) : '•'), open);
    if (!item.read_at) {
      const snooze = Homebase.notifications.snoozeFor(item, function () { load(); });
      if (snooze) row.append(snooze);
    }
    return row;
  }

  function activityRow(entry) {
    const row = el('li', 'home-item');
    const line = el('span', 'home-activity');
    line.append(el('strong', '', displayName(entry.user)), ' ' + (ACTION_VERBS[entry.action] || 'changed') + ' ');
    const card = (Homebase.state.cards || []).find(function (c) { return c.id === entry.card_id; });
    line.append(card ? cardButton(card) : el('strong', '', '“' + entry.title + '”'));
    if (entry.action === 'card.move' && entry.status) line.append(' to ' + statusLabel(entry.status));
    else if (entry.action === 'card.update' && entry.fields && entry.fields.length) {
      const names = entry.fields.map(function (f) { return FIELD_NAMES[f] || f.replace(/_/g, ' '); });
      line.append(el('span', 'home-note', ' (' + names.filter(function (n, i) {
        return names.indexOf(n) === i;
      }).join(', ') + ')'));
    }
    row.append(badge(initials(displayName(entry.user))), line,
      el('span', 'home-time', Homebase.notifications.relative(entry.ts)));
    return row;
  }

  // The same change can come back as both a notification (it involves you) and an
  // activity entry (your card changed): same card, same person, within two minutes.
  // Show it once, as the notification, which has the actions.
  function alsoNotified(entry) {
    const at = Date.parse(entry.ts);
    return notifications.some(function (n) {
      return n.card_id === entry.card_id && n.actor === entry.user
        && Math.abs(Date.parse(n.created_at) - at) < 2 * 60 * 1000;
    });
  }

  function activitySection() {
    const unread = notifications.filter(function (n) { return !n.read_at; });
    const entries = notifications.map(function (n) { return { at: n.created_at, row: function () { return notificationRow(n); } }; })
      .concat(activity.filter(function (a) { return !alsoNotified(a); })
        .map(function (a) { return { at: a.ts, row: function () { return activityRow(a); } }; }))
      .sort(function (a, b) { return Date.parse(b.at) - Date.parse(a.at); })
      .slice(0, ACTIVITY_ROWS);
    const link = unread.length ? ['Mark all read', function () {
      act(Homebase.api.markNotificationsRead().then(function () { Homebase.notifications.poll(); }));
    }] : null;
    const box = section('activity', 'Recent activity', unread.length, link);
    if (!entries.length) {
      box.append(el('p', 'home-empty', 'Nothing new. Mentions, reminders and changes to your tasks show here.'));
      return box;
    }
    const list = el('ul', 'home-list');
    entries.forEach(function (e) { list.append(e.row()); });
    box.append(list);
    return box;
  }

  function draw() {
    const box = root();
    const me = Homebase.state.user;
    if (!box || !me || !Homebase.state.cards) return;  // boot draws once both are known
    if (arranging) return;   // don't pull the widgets out from under a drag; Done draws again
    box.innerHTML = '';
    box.classList.remove('is-arranging');
    const head = el('header', 'home-intro');
    const hello = el('div');
    hello.append(el('h2', '', briefingOn() ? greeting() : 'Hi, ' + Homebase.displayName(me)));
    hello.append(el('p', '', new Date().toLocaleDateString(undefined,
      { weekday: 'long', month: 'long', day: 'numeric' })));
    const side = el('div', 'home-side');
    const arrange = el('button', 'home-arrange');
    arrange.type = 'button';
    arrange.title = 'Arrange widgets';
    arrange.setAttribute('aria-label', 'Arrange Home’s widgets');
    arrange.setAttribute('aria-pressed', 'false');
    arrange.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-settings"></use></svg>';
    arrange.addEventListener('click', function () { if (!arranging) startArranging(); });
    const quick = el('div', 'home-quick');
    const reminder = el('button', 'btn', '+ Reminder');
    reminder.type = 'button';
    reminder.addEventListener('click', function () { Homebase.shell.quickReminder(); });
    const idea = el('button', 'btn', '+ Note');
    idea.type = 'button';
    idea.addEventListener('click', function () { Homebase.shell.quickIdea(); });
    quick.append(reminder, idea);
    side.append(arrange, quick);
    head.append(hello, side);

    const panels = {
      myday: myDaySection(), momentum: momentumSection(), attention: attentionSection(), watching: watchingSection(), epics: epicsSection(), cards: cardsSection(),
      automation: automationSection(), ideas: ideasSection(), activity: activitySection(), weather: weatherSection(),
    };
    const systems = systemsSection();
    if (systems) panels.systems = systems;
    if (Homebase.assistant.ready()) panels.briefing = briefingSection();
    Object.keys(panels).forEach(function (name) { panels[name].dataset.widget = name; });
    const grid = el('div', 'home-grid');
    const columns = [];
    for (let i = 0; i < columnCount(); i += 1) columns.push(grid.appendChild(el('div', 'home-col')));
    box.append(head, tiles(), grid);
    place(panels, columns);
    Homebase.motion.cascade(document.getElementById('view-home'));
  }

  // Home's widgets in the default order; preferences.WIDGETS on the server must match.
  const WIDGETS = ['briefing', 'myday', 'momentum', 'attention', 'systems', 'automation', 'cards', 'epics', 'activity', 'ideas', 'watching', 'weather'];

  // The default layout for each number of columns (in the order people check things).
  const DEFAULTS = {
    1: [['briefing', 'myday', 'weather', 'automation', 'attention', 'momentum', 'systems', 'cards', 'epics', 'activity', 'ideas', 'watching']],
    2: [['briefing', 'myday', 'automation', 'attention', 'cards', 'watching'], ['weather', 'momentum', 'systems', 'epics', 'ideas', 'activity']],
    3: [['briefing', 'automation', 'attention', 'watching'], ['myday', 'momentum', 'epics', 'cards'], ['weather', 'systems', 'ideas', 'activity']],
    4: [['briefing', 'automation', 'attention', 'watching'], ['myday', 'momentum', 'epics', 'cards'], ['weather', 'systems', 'ideas'], ['activity']],
  };

  // Where you put them for this many columns (the cog), or the default; then any
  // widget not placed (one added in a later release) into the shortest column.
  // Widgets you removed go on the shelf instead, for the cog to add back.
  function place(panels, columns) {
    shelf = {};
    hiddenNow().forEach(function (name) {
      if (panels[name]) { shelf[name] = panels[name]; delete panels[name]; }
    });
    const layouts = (Homebase.state.preferences && Homebase.state.preferences.home_layout) || {};
    const saved = layouts[String(columns.length)] || DEFAULTS[columns.length];
    const placed = {};
    // On top, also in a layout saved before there was a briefing.
    if (panels.briefing && !saved.flat().includes('briefing')) { columns[0].append(panels.briefing); placed.briefing = true; }
    saved.forEach(function (names, i) {
      names.forEach(function (name) {
        if (panels[name] && !placed[name] && columns[i]) { columns[i].append(panels[name]); placed[name] = true; }
      });
    });
    WIDGETS.filter(function (name) { return panels[name] && !placed[name]; }).forEach(function (name, i) {
      const measured = columns[0].offsetParent !== null;
      const target = measured
        ? columns.reduce(function (a, b) { return b.offsetHeight < a.offsetHeight ? b : a; })
        : columns[i % columns.length];
      target.append(panels[name]);
    });
  }

  // Four columns on wide monitors, three on desktop, two on tablets, one on phones.
  const WIDE = window.matchMedia('(min-width: 1800px)');
  const TABLET = window.matchMedia('(max-width: 1100px)');
  const PHONE = window.matchMedia('(max-width: 700px)');
  function columnCount() {
    if (PHONE.matches) return 1;
    if (TABLET.matches) return 2;
    return WIDE.matches ? 4 : 3;
  }
  [WIDE, TABLET, PHONE].forEach(function (query) {
    query.addEventListener('change', function () {
      if (arranging) stopArranging();   // a different number of columns: start again from what's saved
      if (visible()) draw();
    });
  });

  // ---- Arranging (the cog): drag the widgets where you want them, in place ----

  let arranging = false;
  let shelf = {};   // name: panel, the widgets removed from Home
  function hiddenNow() { return (Homebase.state.preferences && Homebase.state.preferences.home_hidden) || []; }
  let tabsBefore = '';   // the sidebar's order when arranging began
  let sortables = [];

  function grid() { return root().querySelector('.home-grid'); }
  function columnsNow() { return Array.from(grid().querySelectorAll(':scope > .home-col')); }

  function widgetTitle(panel) { return (panel.querySelector('.home-toggle span:nth-child(2)') || {}).textContent || 'widget'; }

  function removeWidget(panel) {
    const name = panel.dataset.widget;
    shelf[name] = panel;
    panel.remove();
    drawShelf();
    root().querySelector('[data-add="' + name + '"]').focus();
  }

  // Back at the top of the shortest column, in sight of the bar; drag it from there.
  function addWidget(name) {
    const panel = shelf[name];
    delete shelf[name];
    columnsNow().reduce(function (a, b) { return b.children.length < a.children.length ? b : a; }).prepend(panel);
    drawShelf();
    panel.querySelector('[data-move="remove"]').focus();
  }

  function tileRow() { return root().querySelector('.home-tiles'); }
  function tileOrderNow() { return Array.from(tileRow().children).map(function (box) { return box.dataset.tile; }); }

  function removeTile(box) {
    box.remove();
    drawShelf();
    root().querySelector('[data-add-tile="' + box.dataset.tile + '"]').focus();
  }
  function addTile(name) {
    const box = makeTile(name);
    box.dataset.tile = name;
    tileButtons(box);
    tileRow().append(box);
    drawShelf();
    box.querySelector('[data-move="remove"]').focus();
  }
  function tileButtons(box) {
    const bar = el('div', 'home-move');
    const remove = el('button', 'home-move-btn', '×');
    remove.type = 'button';
    remove.dataset.move = 'remove';
    remove.title = 'Remove from Home';
    remove.setAttribute('aria-label', 'Remove the ' + TILE_NAMES[box.dataset.tile] + ' tile from Home');
    remove.addEventListener('click', function (event) { event.stopPropagation(); removeTile(box); });   // not the tile's own click
    bar.append(remove);
    box.prepend(bar);
  }
  // While arranging, a tile is something to drag, not a link.
  function holdTile(event) { if (!event.target.closest('[data-move]')) event.stopPropagation(); }

  function drawShelf() {
    const row = root().querySelector('.home-shelf');
    const names = WIDGETS.filter(function (name) { return shelf[name]; });
    const offTiles = TILES.filter(function (name) { return tileOrderNow().indexOf(name) === -1; });
    row.innerHTML = '';
    row.hidden = !names.length && !offTiles.length;
    row.append(el('span', '', 'Removed:'));
    offTiles.forEach(function (name) {
      const button = el('button', 'btn', '+ ' + TILE_NAMES[name] + ' tile');
      button.type = 'button';
      button.dataset.addTile = name;
      button.addEventListener('click', function () { addTile(name); });
      row.append(button);
    });
    names.forEach(function (name) {
      const button = el('button', 'btn', '+ ' + widgetTitle(shelf[name]));
      button.type = 'button';
      button.dataset.add = name;
      button.setAttribute('aria-label', 'Add ' + widgetTitle(shelf[name]) + ' to Home');
      button.addEventListener('click', function () { addWidget(name); });
      row.append(button);
    });
  }

  // On each widget while arranging: arrows (the same moves without a mouse) and ×.
  function moveButtons(panel) {
    const bar = el('div', 'home-move');
    const name = widgetTitle(panel);
    [['←', 'left'], ['↑', 'up'], ['↓', 'down'], ['→', 'right']].forEach(function (pair) {
      const button = el('button', 'home-move-btn', pair[0]);
      button.type = 'button';
      button.dataset.move = pair[1];
      button.setAttribute('aria-label', 'Move ' + name + ' ' + pair[1]);
      button.addEventListener('click', function () { move(panel, pair[1]); button.focus(); });
      bar.append(button);
    });
    const remove = el('button', 'home-move-btn', '×');
    remove.type = 'button';
    remove.dataset.move = 'remove';
    remove.title = 'Remove from Home';
    remove.setAttribute('aria-label', 'Remove ' + name + ' from Home');
    remove.addEventListener('click', function () { removeWidget(panel); });
    bar.append(remove);
    panel.prepend(bar);
  }

  function move(panel, where) {
    const columns = columnsNow();
    const column = panel.parentElement;
    const index = columns.indexOf(column);
    if (where === 'up' && panel.previousElementSibling) column.insertBefore(panel, panel.previousElementSibling);
    if (where === 'down' && panel.nextElementSibling) column.insertBefore(panel.nextElementSibling, panel);
    if (where === 'left' || where === 'right') {
      const target = columns[index + (where === 'left' ? -1 : 1)];
      if (!target) return;
      const at = Array.from(column.children).indexOf(panel);
      target.insertBefore(panel, target.children[at] || null);
    }
  }

  // The sidebar's views can be reordered too while arranging (saved as tab_order,
  // which also orders the phone's bottom bar). A click on one then goes nowhere.
  function sidebarTabs() { return document.querySelector('.sidebar .view-tabs'); }
  function holdTab(event) { if (event.target.closest('.tab')) event.stopPropagation(); }
  // Alt+↑/↓ on a focused view: the same moves without a mouse.
  function tabKey(event) {
    const tab = event.target.closest('.tab');
    if (!tab || !event.altKey || (event.key !== 'ArrowUp' && event.key !== 'ArrowDown')) return;
    event.preventDefault();
    if (event.key === 'ArrowUp' && tab.previousElementSibling) tab.parentElement.insertBefore(tab, tab.previousElementSibling);
    if (event.key === 'ArrowDown' && tab.nextElementSibling) tab.parentElement.insertBefore(tab.nextElementSibling, tab);
    tab.focus();
  }
  function tabOrderNow() {
    return Array.from(sidebarTabs().querySelectorAll('.tab')).map(function (tab) { return tab.id.replace(/^tab-/, ''); });
  }

  function onKey(event) {
    if (event.key === 'Escape' && arranging && !document.querySelector('#modal-root .modal')) stopArranging();
  }

  function startArranging() {
    const box = root();
    arranging = true;
    box.classList.add('is-arranging');
    box.querySelector('.home-arrange').setAttribute('aria-pressed', 'true');

    const bar = el('div', 'home-arrange-bar');
    bar.setAttribute('role', 'region');
    bar.setAttribute('aria-label', 'Arranging Home');
    const text = el('p', '', columnCount() > 1
      ? 'Drag the tiles and widgets where you want them, or use the widgets’ arrows; × removes one on all your devices. The widget layout is kept for screens this wide. '
        + 'Drag the views in the sidebar to reorder them (or Alt+↑/↓).'
      : 'Drag the tiles and widgets into the order you want, or use the widgets’ arrows; × removes one on all your devices. The widget order is kept for phones.');
    const reset = el('button', 'btn', 'Reset');
    reset.type = 'button';
    reset.title = columnCount() > 1 ? 'Go back to the default layout for screens this wide, every widget, and the default sidebar order'
      : 'Go back to the default layout for phones, with every widget';
    reset.addEventListener('click', function () { save(null); });
    const cancel = el('button', 'btn', 'Cancel');
    cancel.type = 'button';
    cancel.addEventListener('click', function () { stopArranging(); });
    const done = el('button', 'btn btn-primary', 'Done');
    done.type = 'button';
    done.addEventListener('click', function () {
      save(columnsNow().map(function (column) {
        return Array.from(column.children).map(function (panel) { return panel.dataset.widget; });
      }));
    });
    const actions = el('div', 'home-arrange-actions');
    actions.append(reset, cancel, done);
    const shelfRow = el('div', 'home-shelf');
    shelfRow.setAttribute('role', 'group');
    shelfRow.setAttribute('aria-label', 'Widgets removed from Home');
    bar.append(text, actions, shelfRow);
    box.querySelector('.home-intro').after(bar);

    box.querySelectorAll('.home-section').forEach(moveButtons);
    tileRow().querySelectorAll('.home-tile').forEach(tileButtons);
    tileRow().addEventListener('click', holdTile, true);
    Object.values(shelf).forEach(moveButtons);
    drawShelf();
    sortables = [Sortable.create(tileRow(), {
      draggable: '.home-tile',
      filter: '.home-move',
      preventOnFilter: false,
      animation: 150,
      ghostClass: 'sortable-ghost',
      chosenClass: 'sortable-chosen',
      delay: 200,
      delayOnTouchOnly: true,
      touchStartThreshold: 8,
    })].concat(columnsNow().map(function (column) {
      return Sortable.create(column, {
        group: 'home-widgets',
        draggable: '.home-section',
        filter: '.home-move',
        preventOnFilter: false,
        animation: 150,
        ghostClass: 'sortable-ghost',
        chosenClass: 'sortable-chosen',
        delay: 200,               // touch: hold briefly first, so a swipe still scrolls
        delayOnTouchOnly: true,
        touchStartThreshold: 8,
      });
    }));
    const tabs = sidebarTabs();
    tabsBefore = tabOrderNow().join();
    tabs.classList.add('is-arranging');
    tabs.addEventListener('click', holdTab, true);
    tabs.addEventListener('keydown', tabKey);
    sortables.push(Sortable.create(tabs, {
      draggable: '.tab',
      animation: 150,
      ghostClass: 'sortable-ghost',
      chosenClass: 'sortable-chosen',
    }));
    document.addEventListener('keydown', onKey);
    done.focus();
  }

  function stopArranging() {
    sortables.forEach(function (sortable) { sortable.destroy(); });
    sortables = [];
    arranging = false;
    document.removeEventListener('keydown', onKey);
    const tabs = sidebarTabs();
    tabs.classList.remove('is-arranging');
    tabs.removeEventListener('click', holdTab, true);
    tabs.removeEventListener('keydown', tabKey);
    // Saved, or put back as it was on Cancel.
    Homebase.applyTabOrder((Homebase.state.preferences && Homebase.state.preferences.tab_order) || Homebase.TABS);
    draw();
  }

  // columns: where the widgets are now, saved with the sidebar's order if it was moved;
  // null forgets the widget layout for this many columns, and the sidebar's order
  // too when the sidebar is showing (phones don't show it, so their bottom bar is left alone).
  // Only this column count is sent: the server keeps the others, which another
  // device may have saved since this page loaded.
  async function save(columns) {
    const layout = {};
    layout[String(columns ? columns.length : columnCount())] = columns;
    try {
      const changes = { home_layout: layout };
      if (columns && tabOrderNow().join() !== tabsBefore) changes.tab_order = tabOrderNow();
      else if (!columns && columnCount() > 1) changes.tab_order = null;
      // Sent only if it changed, like the sidebar. One with no panel here (Systems without any) stays as it was.
      const onHome = columns ? columns.flat() : [];
      const hidden = WIDGETS.filter(function (name) {
        return shelf[name] || (hiddenNow().indexOf(name) >= 0 && onHome.indexOf(name) < 0);
      });
      if (!columns) changes.home_hidden = null;
      else if (hidden.join() !== hiddenNow().join()) changes.home_hidden = hidden;
      if (!columns) changes.home_tiles = null;
      else if (tileOrderNow().join() !== tilesNow().join()) changes.home_tiles = tileOrderNow();
      Homebase.state.preferences = await Homebase.api.updatePreferences(changes);
      stopArranging();
      loadBriefing();   // it may just have been added back
      Homebase.toast(columns ? 'Layout saved.' : 'Back to the default layout.');
    } catch (error) {
      Homebase.toast(error.message, 'error');   // still arranging: nothing is lost
    }
  }

  // Fetch reminders, notifications, activity and ideas, then draw. Overlapping calls share one fetch.
  function load() {
    if (loading) return loading;
    loading = Promise.all([
      Homebase.api.getReminders({ done: true }),
      Homebase.api.getNotifications(50),
      Homebase.api.getHomeActivity(15),
      Homebase.api.getIdeas('all'),
      Homebase.api.getMomentum(),
      Homebase.api.getMyDay(),
      Homebase.systems.load(),
      Homebase.api.getWeather().catch(function () { return null; }),   // weather never blocks Home
    ]).then(function (results) {
      const all = results[0] || [];
      reminders = all.filter(function (r) { return !r.done_at; });
      done = all.filter(function (r) { return r.done_at || r.last_done_at; });   // a repeating one: its last tick
      notifications = (results[1] && results[1].items) || [];
      activity = results[2] || [];
      // Yours, and notes left on a shared screen (they're everyone's to pick up).
      const me = Homebase.state.user || {};
      ideas = (results[3] || []).filter(function (i) { return i.created_by === me.id || i.everyones; });
      momentum = results[4] || null;
      myDay = results[5] || null;
      weather = results[7] || weather;
      draw();
      loadBriefing();   // not waited for: Home never waits for the AI
    }, function (error) {
      draw();
      if (Homebase.state.user) Homebase.toast(error.message, 'error');
    }).finally(function () { loading = null; });
    return loading;
  }

  // Called after cards change: redraw now, and refetch if Home is on screen.
  function render() {
    draw();
    if (visible()) load();
  }

  // The assistant was set up, or its last AI removed (core/assistant.js).
  function assistantChanged() { briefingTried = false; draw(); if (visible()) loadBriefing(); }

  return { render: render, load: load, assistantChanged: assistantChanged };
})();
