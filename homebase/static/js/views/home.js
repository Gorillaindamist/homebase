/* Home tab: what concerns the signed-in user. Reminders (their cards coming
   due plus private reminders they add here), their open cards, unread
   notifications, and recent changes other people made to their cards.
   Cards come from Homebase.state; the rest is fetched when Home is shown. */
window.Homebase = window.Homebase || {};

Homebase.home = (function () {
  const DUE_SOON_DAYS = 3;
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

  let reminders = [];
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

  function addDays(key, days) {
    const [y, m, d] = key.split('-').map(Number);
    const date = new Date(y, m - 1, d + days);
    const pad = function (v) { return String(v).padStart(2, '0'); };
    return date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate());
  }

  function prettyDate(key) {
    const today = Homebase.todayKey();
    if (key === today) return 'Today';
    if (key === addDays(today, 1)) return 'Tomorrow';
    if (key === addDays(today, -1)) return 'Yesterday';
    const [y, m, d] = key.split('-').map(Number);
    return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
  }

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

  function section(title, count) {
    const box = el('section', 'home-section');
    const head = el('h3', 'home-section-title', title);
    if (count) head.append(el('span', 'home-count', String(count)));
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

  function reminderRow(reminder, today) {
    const row = el('li', 'home-item' + (reminder.remind_on < today ? ' is-overdue' : ''));
    const check = document.createElement('input');
    check.type = 'checkbox';
    check.className = 'home-check';
    check.title = 'Mark done';
    check.setAttribute('aria-label', 'Mark “' + reminder.title + '” done');
    check.addEventListener('change', function () {
      check.disabled = true;
      act(Homebase.api.updateReminder(reminder.id, { done: true }));
    });
    const body = el('div', 'home-item-body');
    body.append(el('span', 'home-item-title', reminder.title));
    if (reminder.note) body.append(el('span', 'home-note', reminder.note));
    const remove = el('button', 'home-remove', '×');
    remove.type = 'button';
    remove.title = 'Delete reminder';
    remove.setAttribute('aria-label', 'Delete reminder “' + reminder.title + '”');
    remove.addEventListener('click', function () {
      act(Homebase.api.deleteReminder(reminder.id));
    });
    row.append(check, body, el('span', 'home-date', prettyDate(reminder.remind_on)), remove);
    return row;
  }

  function dueCardRow(card, today) {
    const row = el('li', 'home-item' + (card.due_date < today ? ' is-overdue' : ''));
    const body = el('div', 'home-item-body');
    body.append(cardButton(card));
    body.append(el('span', 'home-note', card.due_date < today ? 'Card overdue' : 'Card due'));
    row.append(el('span', 'home-icon', '▦'), body, el('span', 'home-date', prettyDate(card.due_date)));
    return row;
  }

  function addForm(today) {
    const form = el('form', 'home-add');
    const title = document.createElement('input');
    title.type = 'text';
    title.required = true;
    title.maxLength = 200;
    title.placeholder = 'Remind me to…';
    title.setAttribute('aria-label', 'Reminder');
    const date = document.createElement('input');
    date.type = 'date';
    date.required = true;
    date.value = today;
    date.setAttribute('aria-label', 'Remind on');
    const note = document.createElement('input');
    note.type = 'text';
    note.maxLength = 2000;
    note.placeholder = 'Note (optional)';
    note.setAttribute('aria-label', 'Note');
    const add = el('button', 'btn btn-primary', 'Add');
    add.type = 'submit';
    form.append(title, date, note, add);
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      add.disabled = true;
      act(Homebase.api.createReminder({ title: title.value, remind_on: date.value, note: note.value }))
        .finally(function () { add.disabled = false; });
    });
    return form;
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

    const box = section('Reminders', entries.length);
    if (entries.length) {
      const list = el('ul', 'home-list');
      for (const entry of entries) {
        list.append(entry.card ? dueCardRow(entry.card, today) : reminderRow(entry.reminder, today));
      }
      box.append(list);
    } else {
      box.append(el('p', 'home-empty', 'Nothing coming up. Cards you own that are due within '
        + DUE_SOON_DAYS + ' days show here too.'));
    }
    box.append(addForm(today));
    return box;
  }

  // ---- My open cards, grouped by column ----

  function cardsSection() {
    const cards = myOpenCards();
    const box = section('My open cards', cards.length);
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

  // ---- Unread notifications ----

  function notificationsSection() {
    const unread = notifications.filter(function (n) { return !n.read_at; });
    const box = section('Unread notifications', unread.length);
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
    const box = section('Recent activity on my cards');
    if (!activity.length) {
      box.append(el('p', 'home-empty', 'No one else has changed your cards lately.'));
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
        line.append(el('span', 'home-note', ' (' + entry.fields.join(', ').replace(/_/g, ' ') + ')'));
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
    main.append(remindersSection(), cardsSection());
    const side = el('div', 'home-col');
    side.append(notificationsSection(), activitySection());
    grid.append(main, side);
    box.append(head, grid);
  }

  // Fetch reminders, notifications and activity, then draw. Overlapping calls share one fetch.
  function load() {
    if (loading) return loading;
    loading = Promise.all([
      Homebase.api.getReminders(),
      Homebase.api.getNotifications(50),
      Homebase.api.getHomeActivity(15),
    ]).then(function (results) {
      reminders = results[0] || [];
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
