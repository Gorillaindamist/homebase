/* Home tab: what concerns the signed-in user. Reminders (their cards coming
   due plus private reminders they add here), their open cards, unread
   notifications, and recent changes other people made to their cards.
   Cards come from Homebase.state; the rest is fetched when Home is shown. */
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
  const FIELD_NAMES = { owner_id: 'owner', owner_name: 'owner', epic_id: 'epic', epic_title: 'epic' };

  let reminders = [];
  let done = [];
  let showDone = false;   // the Done recently list stays open across redraws
  let notifications = [];
  let activity = [];
  let loading = null;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function root() { return document.getElementById('home'); }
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
  function section(key, title, count) {
    const box = el('section', 'home-section');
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
    box.append(head);
    return box;
  }

  function cardButton(card) {
    const button = el('button', 'home-link', card.title);
    button.type = 'button';
    button.title = 'Open card';
    button.addEventListener('click', function () { Homebase.modal.openEdit(card); });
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

  // ---- Reminders: due-soon cards and personal reminders, merged by date ----

  function dueCardRow(card, today) {
    const row = el('li', 'home-item' + (card.due_date < today ? ' is-overdue' : ''));
    const body = el('div', 'home-item-body');
    body.append(cardButton(card));
    body.append(el('span', 'home-note', card.due_date < today ? 'Card overdue' : 'Card due'));
    row.append(el('span', 'home-icon', '▦'), body, el('span', 'home-date', prettyDate(card.due_date)));
    return row;
  }

  function doneRecently() {
    const since = Date.now() - DONE_SHOWN_DAYS * 24 * 60 * 60 * 1000;
    return done.filter(function (r) { return Date.parse(r.done_at) >= since; })
      .sort(function (a, b) { return b.done_at.localeCompare(a.done_at); })
      .slice(0, DONE_SHOWN_MAX);
  }

  function remindersSection() {
    const today = Homebase.todayKey();
    const soon = addDays(today, DUE_SOON_DAYS);
    const entries = [];
    for (const card of myOpenCards()) {
      if (card.due_date && card.due_date <= soon) entries.push({ date: card.due_date, card: card });
    }
    for (const reminder of reminders) entries.push({ date: reminder.remind_on, reminder: reminder });
    entries.sort(function (a, b) { return a.date.localeCompare(b.date); });

    const box = section('reminders', 'Reminders', entries.length);
    if (entries.length) {
      const list = el('ul', 'home-list');
      for (const entry of entries) {
        list.append(entry.card ? dueCardRow(entry.card, today) : Homebase.reminders.row(entry.reminder));
      }
      box.append(list);
    } else {
      box.append(el('p', 'home-empty', 'Nothing coming up. Cards you own that are due within '
        + DUE_SOON_DAYS + ' days show here too.'));
    }
    box.append(Homebase.reminders.form());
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

  // ---- My open cards, grouped by column ----

  function cardsSection() {
    const cards = myOpenCards();
    const box = section('cards', 'My open cards', cards.length);
    if (!cards.length) {
      box.append(el('p', 'home-empty', 'No open cards assigned to you.'));
      return box;
    }
    const today = Homebase.todayKey();
    for (const flow of workflows()) {
      const group = cards.filter(function (c) { return c.status === flow.status; });
      if (!group.length) continue;
      box.append(el('h4', 'home-group', flow.label));
      const list = el('ul', 'home-list');
      for (const card of group) {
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
      box.append(list);
    }
    return box;
  }

  // ---- Cards I'm watching (and don't own) ----

  function ownerName(card) {
    const user = (Homebase.state.users || []).find(function (u) { return u.id === card.owner_id; });
    return user ? (user.name || user.username) : (card.owner_name || 'Unassigned');
  }

  function watchingSection() {
    const me = Homebase.state.user;
    const done = doneStatus();
    const cards = (Homebase.automation ? Homebase.automation.onBoard(Homebase.state.cards) : (Homebase.state.cards || []))
      .filter(function (c) {
        return c.owner_id !== me.id && c.status !== done && (c.watcher_ids || []).indexOf(me.id) !== -1;
      });
    const box = section('watching', 'Cards I’m watching', cards.length);
    if (!cards.length) {
      box.append(el('p', 'home-empty', 'Open a card and choose Watch to follow it here. You watch cards you create.'));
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

  // ---- Unread notifications ----

  function notificationsSection() {
    const unread = notifications.filter(function (n) { return !n.read_at; });
    const box = section('notifications', 'Unread notifications', unread.length);
    if (!unread.length) {
      box.append(el('p', 'home-empty', 'You’re all caught up.'));
      return box;
    }
    const list = el('ul', 'home-list');
    for (const item of unread) {
      const row = el('li', 'home-item');
      const open = el('button', 'home-notif');
      open.type = 'button';
      open.append(Homebase.notifications.describe(item),
        el('span', 'home-time', Homebase.notifications.relative(item.created_at)));
      open.addEventListener('click', function () {
        Homebase.api.markNotificationsRead([item.id])
          .then(function () { Homebase.notifications.poll(); load(); })
          .catch(function () { /* stays unread */ });
        Homebase.notifications.openItem(item);
      });
      row.append(open);
      const snooze = Homebase.notifications.snoozeFor(item, function () { load(); });
      if (snooze) row.append(snooze);
      list.append(row);
    }
    box.append(list);
    const all = el('button', 'btn btn-small', 'Mark all read');
    all.type = 'button';
    all.addEventListener('click', function () {
      act(Homebase.api.markNotificationsRead().then(function () { Homebase.notifications.poll(); }));
    });
    box.append(all);
    return box;
  }

  // ---- Recent changes others made to my cards ----

  function displayName(username) {
    const user = (Homebase.state.users || []).find(function (u) { return u.username === username; });
    return (user && user.name) || username || 'Someone';
  }

  function activitySection() {
    const box = section('activity', 'Recent activity on my cards');  // owned or watched
    if (!activity.length) {
      box.append(el('p', 'home-empty', 'No one else has changed your cards or cards you watch lately.'));
      return box;
    }
    const list = el('ul', 'home-list');
    for (const entry of activity) {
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
      row.append(line, el('span', 'home-time', Homebase.notifications.relative(entry.ts)));
      list.append(row);
    }
    box.append(list);
    return box;
  }

  function draw() {
    const box = root();
    const me = Homebase.state.user;
    if (!box || !me || !Homebase.state.cards) return;  // boot draws once both are known
    box.innerHTML = '';
    const head = el('header', 'home-intro');
    head.append(el('h2', '', 'Hi, ' + (me.name || me.username)));
    head.append(el('p', '', new Date().toLocaleDateString(undefined,
      { weekday: 'long', month: 'long', day: 'numeric' })));
    const grid = el('div', 'home-grid');
    const main = el('div', 'home-col');
    main.append(remindersSection(), cardsSection(), watchingSection());
    const side = el('div', 'home-col');
    side.append(notificationsSection(), activitySection());
    grid.append(main, side);
    box.append(head, grid);
  }

  // Fetch reminders, notifications and activity, then draw. Overlapping calls share one fetch.
  function load() {
    if (loading) return loading;
    loading = Promise.all([
      Homebase.api.getReminders({ done: true }),
      Homebase.api.getNotifications(50),
      Homebase.api.getHomeActivity(15),
    ]).then(function (results) {
      const all = results[0] || [];
      reminders = all.filter(function (r) { return !r.done_at; });
      done = all.filter(function (r) { return r.done_at; });
      notifications = (results[1] && results[1].items) || [];
      activity = results[2] || [];
      draw();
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

  return { render: render, load: load };
})();
