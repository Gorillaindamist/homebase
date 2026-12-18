/* Notification bell next to the user menu: unread count, and a list of
   recent activity that involves you. Opening it marks everything read;
   clicking an entry opens its card. Polls every minute while visible. */
window.Homebase = window.Homebase || {};

Homebase.notifications = (function () {
  const POLL_MS = 60 * 1000;
  const EXCERPT_CHARS = 90;  // a preview; the full comment is on the card
  let items = [];
  let timer = null;
  let sheet = null;   // on phones, the pop-up the list is shown in: {body, close}

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button() { return document.getElementById('notif-button'); }
  function pop() { return document.getElementById('notif-pop'); }

  function setCount(unread) {
    const badge = document.getElementById('notif-count');
    if (!badge) return;
    badge.hidden = unread <= 0;
    badge.textContent = unread > 9 ? '9+' : String(unread);
    button().setAttribute('aria-label', unread > 0 ? 'Notifications, ' + unread + ' unread' : 'Notifications');
    if (Homebase.shell) Homebase.shell.syncCounts();
    // The Home Screen app's icon shows the same count.
    if (Homebase.push) Homebase.push.setBadge(unread);
  }

  async function poll() {
    try {
      const result = await Homebase.api.getNotifications(20);
      items = result.items || [];
      setCount(result.unread || 0);
      return result;
    } catch (_err) {
      return null;  // a missed poll is retried on the next tick
    }
  }

  function relative(ts) {
    const date = new Date(ts);
    if (isNaN(date)) return '';
    const minutes = Math.round((Date.now() - date.getTime()) / 60000);
    if (minutes < 1) return 'just now';
    if (minutes < 60) return minutes + 'm ago';
    const hours = Math.round(minutes / 60);
    if (hours < 24) return hours + 'h ago';
    return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  // "moved:Done;assigned:bob;due:2027-01-10" (see routes/cards.py) as words.
  // "local-ai (pihole)": the key's name tells one account's programs apart.
  function actorName(item) {
    return (Homebase.displayName({ name: item.actor_name, username: item.actor }) || 'Someone') + (item.actor_key ? ' (' + item.actor_key + ')' : '');
  }

  function watchChanges(detail) {
    return String(detail || '').split(';').filter(Boolean).map(function (part) {
      const at = part.indexOf(':');
      const field = part.slice(0, at);
      const value = part.slice(at + 1);
      if (field === 'moved') return 'moved to ' + value;
      if (field === 'assigned') return value ? 'assigned to ' + value : 'unassigned';
      if (field === 'due') return value ? 'due ' + Homebase.dates.label(value) : 'due date removed';
      return part;
    }).join(', ') || 'updated';
  }

  // "alice mentioned you on “Fix the gate”", built from text nodes only.
  function describe(item) {
    const line = el('span', 'notif-text');
    if (item.kind === 'certificate') {
      // "30 2029-03-06 self-signed AB:CD:..." (see routes/comments.py)
      const [notice, expires, type] = (item.detail || '').split(' ');
      line.append(el('strong', '', notice === '0' ? 'The HTTPS certificate expired on ' + expires + '. '
        : 'The HTTPS certificate expires on ' + expires + '. '),
        type === 'own' ? 'Install a renewed one in Settings → HTTPS.'
          : 'Restart the app in Settings → Updates to renew it, then give AIs and scripts the new file.');
      return line;
    }
    if (item.kind === 'ideas') {
      // Twin of _ideas_words in push.py.
      const count = parseInt(item.detail, 10) || 0;
      line.append(el('strong', '', 'You have ' + count + (count === 1 ? ' note' : ' notes') +
        ' you haven’t touched in a month. '), 'Start one, park it, or let it go?');
      return line;
    }
    if (item.kind === 'note') {
      // Twin of describe() in push.py: detail is "done|<title>" or "removed|<title>".
      const detail = item.detail || '';
      const how = detail.slice(0, detail.indexOf('|'));
      const title = el('strong', '', '“' + detail.slice(detail.indexOf('|') + 1) + '”');
      line.append(el('strong', '', actorName(item)), how === 'done' ? ' marked your note ' : ' removed your note ', title,
        how === 'done' ? ' done' : '');
      return line;
    }
    if (item.kind === 'photos') {
      // Twin of describe() in push.py: detail is "<used>|<limit>", e.g. "5.8 GB|6.4 GB".
      const parts = (item.detail || '').split('|');
      line.append(el('strong', '', 'Photos are nearly full: '), parts[0] + ' of ' + parts[1] + ' used. ',
        'Raise the limit in Settings → Storage, or delete some.');
      return line;
    }
    if (item.kind === 'reminder') {
      line.append(el('strong', '', 'Reminder: '), item.detail || '');
      if (item.reminder_repeat) line.append(' ↻');
      return line;
    }
    if (item.kind === 'due') {
      // detail is the due date (see features/reminders.py)
      const due = item.detail || '';
      const today = Homebase.todayKey();
      const label = due ? Homebase.dates.label(due) : '';
      // "is due tomorrow", "was due yesterday", "is due on Fri, Dec 11"
      const when = !label ? 'soon' : /^(Today|Tomorrow|Yesterday)$/.test(label) ? label.toLowerCase() : 'on ' + label;
      line.append(el('strong', '', '“' + (item.card_title || 'a deleted task') + '”'),
        due && due < today ? ' was due ' + when : ' is due ' + when);
      return line;
    }
    if (item.kind === 'watch' || item.kind === 'watch_added') {
      const actor = el('strong', '', actorName(item));
      const title = el('strong', '', '“' + (item.card_title || 'a deleted task') + '”');
      if (item.kind === 'watch_added') {
        line.append(actor, ' added you as a watcher on ', title);
      } else if (item.detail === 'commented') {
        line.append(actor, ' commented on ', title);
      } else {
        line.append(actor, ' changed ', title, ': ' + watchChanges(item.detail));
      }
      line.append(el('span', 'notif-tag', 'watching'));
      return line;
    }
    const who = el('strong', '', actorName(item));
    const card = el('strong', '', '“' + (item.kind === 'epic_assigned'
      ? (item.epic_title || 'a deleted project')
      : (item.card_title || 'a deleted task')) + '”');
    const verbs = {
      mention: [' mentioned you on '],
      comment: [' commented on your task '],
      assigned: [' assigned you '],
      moved: [' moved your task ', ' to ' + (item.detail || 'another column')],
      epic_assigned: [' made you the owner of the project '],
      automation: [item.detail === 'fixed' ? ' reports this fixed: '
        : ' flagged a ' + (item.detail || 'new') + ' finding: '],
    };
    const parts = verbs[item.kind] || [' updated '];
    line.append(who, parts[0], card);
    if (parts[1]) line.append(parts[1]);
    return line;
  }

  function render() {
    const panel = sheet ? sheet.body : pop();
    panel.innerHTML = '';
    if (!sheet) panel.append(el('div', 'notif-title', 'Notifications'));   // the pop-up has its own heading
    if (!items.length) {
      panel.append(el('p', 'notif-empty', 'Nothing yet. You’ll see mentions, comments on your tasks, and tasks assigned to you here.'));
      return;
    }
    const list = el('ul', 'notif-list');
    for (const item of items) {
      const entry = el('li');
      const open = el('button', 'notif-item' + (item.read_at ? '' : ' is-unread'));
      open.type = 'button';
      open.append(describe(item));
      if (item.excerpt) {
        const text = item.excerpt.replace(/\s+/g, ' ').trim();
        open.append(el('span', 'notif-excerpt',
          text.length > EXCERPT_CHARS ? text.slice(0, EXCERPT_CHARS).trimEnd() + '…' : text));
      }
      open.append(el('span', 'notif-time', relative(item.created_at)));
      open.addEventListener('click', function () {
        close();
        openItem(item);
      });
      entry.appendChild(open);
      const snooze = snoozeFor(item, function () { poll().then(function () { if (isOpen()) render(); }); });
      if (snooze) entry.appendChild(snooze);
      list.appendChild(entry);
    }
    panel.append(list);
  }

  // A reminder's notice can be snoozed right from the list: the reminder gets the
  // new date and this notice is marked read. `after` redraws the list.
  function snoozeFor(item, after) {
    if (item.kind !== 'reminder' || !item.reminder_id || !Homebase.reminders) return null;
    const menu = Homebase.reminders.snooze({ id: item.reminder_id, title: item.detail }, function () {
      Homebase.api.markNotificationsRead([item.id]).catch(function () {}).then(after);
    });
    menu.classList.add('notif-snooze');
    return menu;
  }

  // What clicking a notification does, in the bell or on the Home tab.
  function openItem(item) {
    if (item.kind === 'reminder' && !item.card_id) { location.hash = 'home'; return; }
    if (item.kind === 'epic_assigned') {
      if (item.epic_id && Homebase.epicFor(item.epic_id)) Homebase.epics.open(item.epic_id);
      else Homebase.toast('That project was archived or deleted.', 'error');
      return;
    }
    if (item.kind === 'certificate') { Homebase.status.openHttps(); return; }
    if (item.kind === 'photos') { Homebase.collections.openStorage(); return; }
    if (item.kind === 'automation') { location.hash = 'automation'; return; }
    if (item.kind === 'ideas' || item.kind === 'note') { location.hash = 'notes'; return; }
    const card = (Homebase.state.cards || []).find(function (c) { return c.id === item.card_id; });
    if (card) { Homebase.modal.openEdit(card); return; }
    // Not on the board: it may be archived.
    Homebase.api.getCard(item.card_id).then(Homebase.modal.openEdit, function () {
      Homebase.toast('That task no longer exists.', 'error');
    });
  }

  function isOpen() { return !!sheet || !pop().hidden; }

  function close() {
    if (sheet) sheet.close();   // its onClose clears `sheet`
    pop().hidden = true;
    button().setAttribute('aria-expanded', 'false');
  }

  // Phones: the list is its own pop-up over the page (the shared dialog frame:
  // a backdrop, the page behind locked, closed by a tap outside, Escape or ×),
  // instead of a drop-down attached to the header.
  function phone() { return window.matchMedia('(max-width: 700px)').matches; }

  function openSheet() {
    const frame = Homebase.openDialog({
      label: 'Notifications',
      returnFocus: button(),
      onClose: function () {
        sheet = null;
        button().setAttribute('aria-expanded', 'false');
      },
    });
    frame.dialog.classList.add('notif-sheet');
    const head = el('div', 'notif-sheet-head');
    const shut = el('button', 'notif-sheet-close', '×');
    shut.type = 'button';
    shut.setAttribute('aria-label', 'Close notifications');
    shut.addEventListener('click', function () { frame.close(); });
    head.append(el('h2', '', 'Notifications'), shut);
    const body = el('div', 'notif-sheet-body');
    frame.dialog.append(head, body);
    sheet = { body: body, close: frame.close };
    Homebase.focusField(frame.dialog);
  }

  async function open() {
    if (phone()) openSheet();
    else pop().hidden = false;
    button().setAttribute('aria-expanded', 'true');
    render();                 // show what we have right away
    const result = await poll();
    if (!isOpen()) return;
    render();                 // unread entries stay highlighted in this view
    if (result && result.unread > 0) {
      try {
        await Homebase.api.markNotificationsRead();
        setCount(0);
      } catch (_err) { /* stays unread; retried next time */ }
    }
  }

  function wire() {
    const btn = button();
    if (!btn || btn.dataset.wired === 'true') return;
    btn.dataset.wired = 'true';
    btn.addEventListener('click', function (event) {
      event.stopPropagation();
      if (isOpen()) close(); else open();
    });
    document.addEventListener('click', function (event) {
      // The phone pop-up closes on its own backdrop; this is for the drop-down.
      if (!sheet && isOpen() && !pop().contains(event.target)) close();
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && isOpen()) { close(); btn.focus(); }
    });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') poll();
    });
    poll();
    timer = setInterval(function () {
      if (document.visibilityState === 'visible') poll();
    }, POLL_MS);
  }

  return { wire: wire, poll: poll, describe: describe, relative: relative, openItem: openItem,
    snoozeFor: snoozeFor };
})();
