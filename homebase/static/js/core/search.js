/* Search suggestions: as you type in the header search, the tasks that match
   drop down under it, then the notes. Picking a task takes you to the board,
   brings it into view with a highlight and opens it; picking a note opens it
   on Notes. Typing still filters the task views as before (app.js wireSearch);
   picking clears the search so everything shows again. */
window.Homebase = window.Homebase || {};

Homebase.search = (function () {
  const LIMIT = 8;
  const NOTE_LIMIT = 5;
  let input = null;
  let list = null;
  let matches = [];   // {task} or {note}, in the order shown
  let notes = [];     // the notes you can see, fetched when the search box gets focus
  let active = -1;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function statusLabel(status) {
    const workflow = (Homebase.state.workflows || []).find(function (w) { return w.status === status; });
    return workflow ? workflow.label : status;
  }

  // Items whose title, or other text, has the words; titles starting with it first.
  function rank(items, text, rest) {
    const needle = text.trim().toLowerCase();
    if (!needle) return [];
    return items.map(function (item) {
      const title = (item.title || '').toLowerCase();
      const r = title.indexOf(needle) === 0 ? 0 : title.indexOf(needle) !== -1 ? 1
        : rest(item).join(' ').toLowerCase().indexOf(needle) !== -1 ? 2 : -1;
      return { item: item, rank: r };
    }).filter(function (m) { return m.rank !== -1; })
      .sort(function (a, b) { return a.rank - b.rank || a.item.title.localeCompare(b.item.title); })
      .map(function (m) { return m.item; });
  }

  // Tasks on the board: title, description, category, project and status.
  function find(text) {
    return rank(Homebase.state.cards || [], text, function (card) {
      return [card.description, card.category, card.epic_title, card.status, statusLabel(card.status)];
    });
  }

  // Notes you can see (yours and the shared ones), not those already started as a task.
  function findNotes(text) {
    return rank(notes.filter(function (n) { return n.status !== 'started'; }), text, function (note) {
      return [note.notes, note.category];
    });
  }

  async function fetchNotes() {
    try {
      notes = await Homebase.api.getIdeas('all');
      if (!list.hidden) show();
    } catch (error) { /* tasks still search; notes come next time */ }
  }

  function option(i, title, meta, onPick) {
    const item = el('li', 'search-item');
    item.id = 'search-option-' + i;
    item.setAttribute('role', 'option');
    item.setAttribute('aria-selected', 'false');
    item.append(el('span', 'search-title', title), el('span', 'search-meta', meta));
    // mousedown, so the pick happens before the input loses focus.
    item.addEventListener('mousedown', function (event) { event.preventDefault(); onPick(); });
    return item;
  }

  function close() {
    list.hidden = true;
    list.innerHTML = '';
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
    matches = [];
    active = -1;
  }

  function show() {
    const found = find(input.value);
    const foundNotes = findNotes(input.value);
    const tasks = found.slice(0, LIMIT);
    const someNotes = foundNotes.slice(0, NOTE_LIMIT);
    matches = tasks.map(function (t) { return { task: t }; }).concat(someNotes.map(function (n) { return { note: n }; }));
    active = -1;
    list.innerHTML = '';
    input.removeAttribute('aria-activedescendant');
    if (!input.value.trim()) { close(); return; }
    if (!matches.length) list.append(el('li', 'search-empty', 'No tasks or notes match.'));
    tasks.forEach(function (card, i) {
      const meta = [statusLabel(card.status)];
      if (card.category) meta.push(card.category);
      if (card.due_date) {
        meta.push('Due ' + new Date(card.due_date + 'T00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' }));
      }
      list.append(option(i, card.title, meta.join(' · '), function () { pick(card); }));
    });
    if (found.length > LIMIT) list.append(el('li', 'search-empty', (found.length - LIMIT) + ' more tasks: keep typing to narrow.'));
    if (someNotes.length) {
      const heading = el('li', 'search-group', 'Notes');
      heading.setAttribute('role', 'presentation');
      list.append(heading);
    }
    someNotes.forEach(function (note, i) {
      const meta = [note.private ? 'Private note' : 'Shared note'];
      if (note.category) meta.push(note.category);
      list.append(option(tasks.length + i, note.title, meta.join(' · '), function () { pickNote(note); }));
    });
    list.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  function highlight(index) {
    const items = list.querySelectorAll('.search-item');
    if (!items.length) return;
    active = (index + items.length) % items.length;
    items.forEach(function (item, i) { item.setAttribute('aria-selected', String(i === active)); });
    input.setAttribute('aria-activedescendant', items[active].id);
    items[active].scrollIntoView({ block: 'nearest' });
  }

  function clear() {
    close();
    input.value = '';
    input.dispatchEvent(new Event('input'));   // app.js re-filters the views
    input.blur();
    document.body.classList.remove('search-open');
  }

  // Go to Notes and open the note.
  function pickNote(note) {
    clear();
    location.hash = '#notes';
    setTimeout(function () { Homebase.ideas.open(note); }, 50);
  }

  // Go to the board, clear the search, and show the card.
  function pick(card) {
    clear();
    location.hash = '#kanban';
    setTimeout(function () {
      Homebase.board.applyFilter('', document.getElementById('owner-filter').value);   // don't wait for the debounce
      const onBoard = document.querySelector('#board .card[data-id="' + card.id + '"]');
      const minimized = onBoard && onBoard.closest('.column--collapsed');
      if (minimized) minimized.querySelector('.column-toggle').click();   // expand it (and remember that), so the card shows
      if (onBoard && onBoard.offsetParent) {
        onBoard.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
        onBoard.classList.remove('search-found');
        void onBoard.offsetWidth;   // restart the animation if it's the same card again
        onBoard.classList.add('search-found');
      }
      Homebase.modal.openEdit(card);
    }, 50);
  }

  function wire() {
    input = document.getElementById('card-search');
    list = document.getElementById('search-results');
    if (!input || !list || list.dataset.wired === 'true') return;
    list.dataset.wired = 'true';
    input.addEventListener('input', show);
    input.addEventListener('focus', function () { fetchNotes(); if (input.value.trim()) show(); });
    input.addEventListener('blur', close);
    input.addEventListener('keydown', function (event) {
      if (list.hidden) return;
      if (event.key === 'ArrowDown') { event.preventDefault(); highlight(active + 1); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); highlight(active - 1); }
      else if (event.key === 'Enter' && active !== -1) {
        event.preventDefault();
        if (matches[active].task) pick(matches[active].task); else pickNote(matches[active].note);
      }
      else if (event.key === 'Escape') { event.stopImmediatePropagation(); close(); }
    });
  }

  return { wire: wire, find: find };
})();
