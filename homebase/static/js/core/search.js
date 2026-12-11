/* Search suggestions: as you type in the header search, the cards that match
   drop down under it. Picking one takes you to Kanban, brings the card into
   view with a highlight and opens it. Typing still filters the views as
   before (app.js wireSearch); picking a card clears the search so the whole
   board shows. */
window.Homebase = window.Homebase || {};

Homebase.search = (function () {
  const LIMIT = 8;
  let input = null;
  let list = null;
  let matches = [];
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

  // Cards on the board whose title, description, category or status has the text;
  // title matches first, then those starting with it.
  function find(text) {
    const needle = text.trim().toLowerCase();
    if (!needle) return [];
    return (Homebase.state.cards || []).map(function (card) {
      const title = (card.title || '').toLowerCase();
      const rest = [card.description, card.category, card.status, statusLabel(card.status)].join(' ').toLowerCase();
      const rank = title.indexOf(needle) === 0 ? 0 : title.indexOf(needle) !== -1 ? 1 : rest.indexOf(needle) !== -1 ? 2 : -1;
      return { card: card, rank: rank };
    }).filter(function (m) { return m.rank !== -1; })
      .sort(function (a, b) { return a.rank - b.rank || a.card.title.localeCompare(b.card.title); })
      .map(function (m) { return m.card; });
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
    matches = found.slice(0, LIMIT);
    active = -1;
    list.innerHTML = '';
    input.removeAttribute('aria-activedescendant');
    if (!input.value.trim()) { close(); return; }
    if (!matches.length) {
      list.append(el('li', 'search-empty', 'No cards match.'));
    }
    matches.forEach(function (card, i) {
      const item = el('li', 'search-item');
      item.id = 'search-option-' + i;
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', 'false');
      item.append(el('span', 'search-title', card.title));
      const meta = [statusLabel(card.status)];
      if (card.category) meta.push(card.category);
      if (card.due_date) {
        meta.push('Due ' + new Date(card.due_date + 'T00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' }));
      }
      item.append(el('span', 'search-meta', meta.join(' · ')));
      // mousedown, so the pick happens before the input loses focus.
      item.addEventListener('mousedown', function (event) { event.preventDefault(); pick(card); });
      list.append(item);
    });
    if (found.length > LIMIT) list.append(el('li', 'search-empty', (found.length - LIMIT) + ' more: keep typing to narrow.'));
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

  // Go to the board, clear the search, and show the card.
  function pick(card) {
    close();
    input.value = '';
    input.dispatchEvent(new Event('input'));   // app.js re-filters the views
    input.blur();
    document.body.classList.remove('search-open');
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
    input.addEventListener('focus', function () { if (input.value.trim()) show(); });
    input.addEventListener('blur', close);
    input.addEventListener('keydown', function (event) {
      if (list.hidden) return;
      if (event.key === 'ArrowDown') { event.preventDefault(); highlight(active + 1); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); highlight(active - 1); }
      else if (event.key === 'Enter' && active !== -1) { event.preventDefault(); pick(matches[active]); }
      else if (event.key === 'Escape') { event.stopImmediatePropagation(); close(); }
    });
  }

  return { wire: wire, find: find };
})();
