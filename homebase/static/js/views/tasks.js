/* Tasks as a list: grouped under their project (epics in the API), loose tasks
   last. Each task has a circle you tap to move it along: Not yet ○ → On it ◐ →
   Done ●, and Done back to Not yet. The header search and filters apply, as on
   the board. Board and Table are the same tasks another way (app.js). */
window.Homebase = window.Homebase || {};

Homebase.tasks = (function () {
  const FOLDED_KEY = 'homebase.tasks.folded';
  let cards = [];

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function statuses() { return (Homebase.state.workflows || []).map(function (w) { return w.status; }); }
  function label(status) {
    const entry = (Homebase.state.workflows || []).find(function (w) { return w.status === status; });
    return entry ? entry.label : status;
  }
  // 0 empty, 1 half, 2 full: first status, any in between, last.
  function fill(status) {
    const all = statuses();
    const at = all.indexOf(status);
    return at <= 0 ? 0 : at === all.length - 1 ? 2 : 1;
  }

  function matches(card) {
    if (!Homebase.filters.matches(card)) return false;
    const owner = document.getElementById('owner-filter').value;
    if (owner && String(card.owner_id || '') !== owner) return false;
    const query = document.getElementById('card-search').value.trim();
    return !query || Homebase.board.matchesQuery(card, query);
  }

  function folded() {
    try { return JSON.parse(localStorage.getItem(FOLDED_KEY)) || []; } catch (e) { return []; }
  }
  function setFolded(id, on) {
    const list = folded().filter(function (k) { return k !== id; });
    if (on) list.push(id);
    try { localStorage.setItem(FOLDED_KEY, JSON.stringify(list)); } catch (e) { /* private mode: this visit only */ }
  }

  async function advance(card, button) {
    const all = statuses();
    const next = all[(all.indexOf(card.status) + 1) % all.length];
    button.disabled = true;
    button.dataset.fill = String(fill(next));   // show it at once; refresh confirms
    try {
      await Homebase.api.moveCard(card.id, { status: next, position: 0 });
      card.status = next;
      Homebase.toast('\u201C' + card.title + '\u201D: ' + label(next) + '.');
    } catch (error) {
      Homebase.toast(error.message, 'error');
    }
    // Offline, the refresh fails too: draw what we know, so the circle is right and works again.
    await Homebase.refresh().catch(Homebase.redraw);
  }

  function ownerName(card) {
    const user = (Homebase.state.users || []).find(function (u) { return u.id === card.owner_id; });
    return user ? Homebase.displayName(user) : '';
  }

  // options.project: a quiet "for <project>" line under the title (Home's My day, where tasks aren't grouped).
  function row(card, options) {
    const li = el('li', 'task-row');
    li.dataset.id = String(card.id);
    if (fill(card.status) === 2) li.classList.add('is-done');
    const circle = el('button', 'task-circle');
    circle.type = 'button';
    circle.dataset.fill = String(fill(card.status));
    const all = statuses();
    const next = all[(all.indexOf(card.status) + 1) % all.length];
    circle.setAttribute('aria-label', card.title + ': ' + label(card.status) + '. Mark ' + label(next));
    circle.title = label(card.status) + ' \u2192 ' + label(next);
    circle.addEventListener('click', function () { advance(card, circle); });
    const title = el('button', 'task-title', card.title);
    title.type = 'button';
    title.addEventListener('click', function () { Homebase.morph(li, function () { Homebase.modal.openEdit(card); }); });
    const meta = el('span', 'task-meta');
    if (card.category) meta.append(Homebase.categoryBadge(card.category));
    const who = ownerName(card);
    if (who && (!Homebase.state.user || card.owner_id !== Homebase.state.user.id)) meta.append(el('span', 'task-owner', '\u2192 ' + who));
    if (card.due_date) {
      const due = el('span', 'task-due', Homebase.dates.label(card.due_date));
      if (card.due_date < Homebase.todayKey() && fill(card.status) !== 2) due.classList.add('overdue');
      meta.append(Homebase.rainFlag(card), due);
    }
    const epic = options && options.project && card.epic_id && Homebase.epicFor(card.epic_id);
    if (epic) {
      const words = el('div', 'task-words');
      words.append(title, el('span', 'task-project', 'for ' + epic.title));
      li.append(circle, words, meta);
    } else {
      li.append(circle, title, meta);
    }
    return li;
  }

  function byStatus(a, b) {
    const all = statuses();
    return (all.indexOf(a.status) - all.indexOf(b.status)) || (a.position - b.position);
  }

  function group(key, heading, tasks, epic) {
    const box = el('section', 'task-group');
    const head = el('div', 'task-group-head');
    const toggle = el('button', 'task-group-toggle');
    toggle.type = 'button';
    toggle.append(el('span', 'task-group-caret'), el('span', 'task-group-title', heading));
    head.append(toggle);
    if (epic) {
      head.append(el('span', 'task-group-count', epic.done_count + ' of ' + epic.card_count + ' done'), Homebase.epicBar(epic));
      const add = el('button', 'btn btn-small task-add', '+ Add task');
      add.type = 'button';
      add.addEventListener('click', function () { Homebase.newCard({ epic_id: epic.id, epic_title: epic.title }); });
      head.append(add);
    }
    const list = el('ul', 'task-list');
    tasks.sort(byStatus).forEach(function (card) { list.append(row(card)); });
    if (!tasks.length) list.append(el('li', 'task-empty', 'No tasks yet.'));
    function set(on) {
      box.classList.toggle('is-folded', on);
      toggle.setAttribute('aria-expanded', String(!on));
      list.hidden = on;
    }
    set(folded().indexOf(key) !== -1);
    toggle.addEventListener('click', function () {
      const on = !box.classList.contains('is-folded');
      set(on);
      setFolded(key, on);
    });
    box.append(head, list);
    return box;
  }

  // newCards (optional) replaces the tasks; without it, redraws with the current filters.
  function render(newCards) {
    if (newCards) cards = newCards;
    const root = document.getElementById('tasks-root');
    if (!root) return;
    const filtering = Homebase.filters.anyActive();
    const shown = cards.filter(matches);
    root.innerHTML = '';
    const epics = Homebase.state.epics || [];
    for (const epic of epics) {
      const tasks = shown.filter(function (c) { return c.epic_id === epic.id; });
      // A finished project (marked done, nothing left to do) leaves the list; archiving puts it in the Attic.
      const finished = epic.status === 'done' && tasks.every(function (c) { return fill(c.status) === 2; });
      if (finished || (!tasks.length && filtering)) continue;
      root.append(group('epic-' + epic.id, epic.title, tasks, epic));
    }
    const loose = shown.filter(function (c) { return !c.epic_id || !Homebase.epicFor(c.epic_id); });
    if (loose.length) root.append(group('loose', 'Loose tasks', loose, null));
    if (!root.children.length) {
      root.append(el('p', 'task-none', cards.length ? Homebase.filters.noResultsMessage('list')
        : 'No tasks yet. Use + Capture to add one.'));
    }
  }

  return { render: render, row: row };
})();
