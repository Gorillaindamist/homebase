/* Table view: renders every card as a row, in board order (status, then
   position). Clicking a row opens the shared edit modal. The header search
   box filters rows through the same matchesQuery() the board uses. */
window.Homebase = window.Homebase || {};

Homebase.table = (function () {
  let cards = [];
  let activeQuery = '';
  let activeOwner = '';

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
    row.setAttribute('aria-label', 'Edit card: ' + card.title);

    const titleCell = document.createElement('td');
    titleCell.className = 'cell-title';
    titleCell.textContent = card.title;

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
      dueCell.appendChild(due);
    } else {
      dueCell.className = 'cell-muted';
      dueCell.textContent = '\u2014';
    }

    const descCell = document.createElement('td');
    if (card.description) {
      descCell.className = 'cell-description';
      descCell.textContent = card.description;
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

    const visible = ordered().filter(matches);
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
        noResEl.textContent = Homebase.filters.noResultsMessage('board');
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
      if (String(user.id) === String(ownerId)) return user.name || user.username;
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