/* Table view: renders every card as a row, in board order (status, then
   position), or sorted by a column: click its heading for ascending, again for
   descending, a third time for board order. Clicking a row opens the shared
   edit modal. The header search box filters rows through the same
   matchesQuery() the board uses. */
window.Homebase = window.Homebase || {};

Homebase.table = (function () {
  let cards = [];
  let activeQuery = '';
  let activeOwner = '';
  let sortKey = null;   // a key of SORTS, or null for board order
  let sortDir = 1;      // 1 ascending, -1 descending

  const PRIORITY = { low: 1, medium: 2, high: 3 };
  function statusIndex(card) {
    return (Homebase.state.workflows || []).findIndex(function (w) { return w.status === card.status; });
  }
  // Each column's value to sort by, in the headings' order; '' or null sorts last either way.
  const SORTS = [
    ['title', function (c) { return c.title; }],
    ['status', statusIndex],
    ['owner', function (c) { return ownerNameFor(c.owner_id); }],
    ['project', function (c) { return c.epic_title; }],
    ['category', function (c) { return c.category; }],
    ['priority', function (c) { return PRIORITY[c.priority]; }],
    ['start', function (c) { return c.start_date; }],
    ['due', function (c) { return c.due_date; }],
    ['description', function (c) { return c.description; }],
  ];

  function sorted(list) {
    const pair = SORTS.find(function (s) { return s[0] === sortKey; });
    if (!pair) return list;
    const value = pair[1];
    return list.slice().sort(function (a, b) {
      const va = value(a), vb = value(b);
      const ea = va === undefined || va === null || va === '', eb = vb === undefined || vb === null || vb === '';
      if (ea || eb) return ea - eb;   // empties last, whichever way
      const diff = typeof va === 'number' ? va - vb : String(va).localeCompare(String(vb), undefined, { sensitivity: 'base', numeric: true });
      return diff * sortDir;
    });   // stable: ties keep board order
  }

  // The headings become buttons once; aria-sort says how the table is sorted.
  function wireHeadings(tableEl) {
    if (tableEl.dataset.sortWired === 'true') return;
    tableEl.dataset.sortWired = 'true';
    tableEl.querySelectorAll('thead th').forEach(function (th, i) {
      const key = SORTS[i] && SORTS[i][0];
      if (!key) return;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'sort-button';
      button.textContent = th.textContent;
      th.textContent = '';
      th.dataset.sort = key;
      th.append(button);
      button.addEventListener('click', function () {
        if (sortKey !== key) { sortKey = key; sortDir = 1; }
        else if (sortDir === 1) sortDir = -1;
        else sortKey = null;
        render();
      });
    });
  }

  function showSort(tableEl) {
    tableEl.querySelectorAll('thead th[data-sort]').forEach(function (th) {
      const on = th.dataset.sort === sortKey;
      if (on) th.setAttribute('aria-sort', sortDir === 1 ? 'ascending' : 'descending');
      else th.removeAttribute('aria-sort');
    });
  }

  function statusLabel(status) {
    const entry = (Homebase.state.workflows || []).find(function (w) { return w.status === status; });
    return entry ? entry.label : status;
  }

  function ordered() {
    const order = {};
    (Homebase.state.workflows || []).forEach(function (w, i) { order[w.status] = i; });
    return (cards || []).slice().sort(function (a, b) {
      const sa = order[a.status] === undefined ? Number.MAX_SAFE_INTEGER : order[a.status];
      const sb = order[b.status] === undefined ? Number.MAX_SAFE_INTEGER : order[b.status];
      if (sa !== sb) return sa - sb;
      return a.position - b.position;
    });
  }

  function matches(card) {
    if (!Homebase.filters.matches(card)) return false;
    if (activeOwner && String(card.owner_id || '') !== String(activeOwner)) return false;
    if (!activeQuery) return true;
    const mq = Homebase.board && Homebase.board.matchesQuery;
    return mq ? mq(card, activeQuery) : true;
  }

  function rowElement(card) {
    const row = document.createElement('tr');
    row.dataset.id = String(card.id);
    row.tabIndex = 0;
    row.setAttribute('role', 'button');
    row.setAttribute('aria-label', 'Edit task: ' + card.title);

    const titleCell = document.createElement('td');
    titleCell.className = 'cell-title';
    titleCell.textContent = card.title;
    titleCell.title = card.title;   // the whole title, when one line cuts it off

    const statusCell = document.createElement('td');
    const statusBadge = document.createElement('span');
    statusBadge.className = 'badge';
    statusBadge.textContent = statusLabel(card.status);
    statusCell.appendChild(statusBadge);

    const ownerCell = document.createElement('td');
    const ownerName = ownerNameFor(card.owner_id);
    if (ownerName) {
      ownerCell.textContent = ownerName;
    } else {
      ownerCell.className = 'cell-muted';
      ownerCell.textContent = '\u2014';
    }

    const epicCell = document.createElement('td');
    if (card.epic_id) {
      epicCell.appendChild(Homebase.epicBadge(card));
    } else {
      epicCell.className = 'cell-muted';
      epicCell.textContent = '\u2014';
    }

    const categoryCell = document.createElement('td');
    if (card.category) {
      categoryCell.appendChild(Homebase.categoryBadge(card.category));
    } else {
      categoryCell.className = 'cell-muted';
      categoryCell.textContent = '\u2014';
    }

    const priorityCell = document.createElement('td');
    if (card.priority) {
      const badge = document.createElement('span');
      badge.className = 'badge badge-' + card.priority;
      badge.textContent = card.priority;
      priorityCell.appendChild(badge);
    } else {
      priorityCell.className = 'cell-muted';
      priorityCell.textContent = '\u2014';
    }

    const startCell = document.createElement('td');
    if (card.start_date) {
      startCell.textContent = card.start_date;
    } else {
      startCell.className = 'cell-muted';
      startCell.textContent = '\u2014';
    }

    const dueCell = document.createElement('td');
    if (card.due_date) {
      const due = document.createElement('span');
      due.className = 'due';
      due.textContent = card.due_date;
      if (card.due_date < Homebase.todayKey()) due.classList.add('overdue');
      dueCell.append(due, Homebase.rainFlag(card));
    } else {
      dueCell.className = 'cell-muted';
      dueCell.textContent = '\u2014';
    }

    const descCell = document.createElement('td');
    if (card.description) {
      descCell.className = 'cell-description';
      descCell.textContent = card.description;
      descCell.title = card.description;
    } else {
      descCell.className = 'cell-muted';
      descCell.textContent = '\u2014';
    }

    row.append(titleCell, statusCell, ownerCell, epicCell, categoryCell, priorityCell, startCell, dueCell, descCell);
    // Names for the phone layout, where each row is a small card (views.css).
    [[statusCell, 'status'], [ownerCell, 'owner', 'Owner'], [epicCell, 'epic'], [categoryCell, 'category'],
      [priorityCell, 'priority'], [startCell, 'start', 'Start'], [dueCell, 'due', 'Due'], [descCell, 'desc']]
      .forEach(function (pair) {
        pair[0].classList.add('cell-' + pair[1]);
        if (pair[2]) pair[0].dataset.label = pair[2];
      });

    row.addEventListener('click', function () { Homebase.morph(row, function () { Homebase.modal.openEdit(card); }); });
    row.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        Homebase.morph(row, function () { Homebase.modal.openEdit(card); });
      }
    });

    return row;
  }

  // newCards (optional) replaces the dataset; newQuery (optional string)
  // and newOwnerId (optional string) update the active filters. Safe to omit.
  function render(newCards, newQuery, newOwnerId) {
    if (newCards) cards = newCards;
    if (typeof newQuery === 'string') activeQuery = newQuery.trim();
    if (typeof newOwnerId === 'string') activeOwner = newOwnerId;

    const tableEl = document.getElementById('card-table');
    const bodyEl = document.getElementById('card-table-body');
    if (!tableEl || !bodyEl) return;

    wireHeadings(tableEl);
    showSort(tableEl);
    const visible = sorted(ordered().filter(matches));
    bodyEl.innerHTML = '';
    for (const card of visible) bodyEl.appendChild(rowElement(card));

    const total = (cards || []).length;
    const showTable = total > 0 && visible.length > 0;
    tableEl.hidden = !showTable;

    const emptyEl = document.getElementById('table-empty');
    if (emptyEl) emptyEl.hidden = total > 0;

    const noResEl = document.getElementById('table-no-results');
    if (noResEl) {
      if (total > 0 && visible.length === 0) {
        noResEl.textContent = Homebase.filters.noResultsMessage('table');
        noResEl.hidden = false;
      } else {
        noResEl.hidden = true;
      }
    }
  }

  function ownerNameFor(ownerId) {
    if (!ownerId) return '';
    const users = (Homebase.state && Homebase.state.users) || [];
    for (const user of users) {
      if (String(user.id) === String(ownerId)) return Homebase.displayName(user);
    }
    return '';
  }

  function applyFilter(query, ownerId) {
    render(null, query, ownerId);
  }

  return {
    render: render,
    applyFilter: applyFilter,
  };
})();