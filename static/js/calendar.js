/* Calendar view: one month at a time. Each dated card is drawn as a single
   bar spanning every day from its start date to its due date (one day wide
   when only one date is set). The toolbar navigates months; clicking a bar
   opens the shared edit modal; clicking a day cell opens the create modal
   pre-filled with that date as the start. The header search box filters
   bars through the same matchesQuery() the board uses. Cards with neither
   date do not appear here. */
window.Kanban = window.Kanban || {};

Kanban.calendar = (function () {
  const MONTHS = [
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
  ];

  let cards = [];
  let activeQuery = '';
  let activeOwner = '';
  const initial = new Date();
  let year = initial.getFullYear();
  let month = initial.getMonth(); // 0-11, JS Date convention

  function pad(value) {
    return String(value).padStart(2, '0');
  }

  function dateKey(date) {
    return String(date.getFullYear()) + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate());
  }

  function localTodayKey() {
    // Single source of truth, shared with the board/table overdue highlights.
    return Kanban.todayKey();
  }

  function matches(card) {
    if (activeOwner && String(card.owner_id || '') !== String(activeOwner)) return false;
    if (!activeQuery) return true;
    const mq = Kanban.board && Kanban.board.matchesQuery;
    return mq ? mq(card, activeQuery) : true;
  }

  function ownerNameFor(ownerId) {
    if (!ownerId) return '';
    const users = (Kanban.state && Kanban.state.users) || [];
    for (const user of users) {
      if (String(user.id) === String(ownerId)) return user.name || user.username;
    }
    return '';
  }

  // Board order (workflow status, then position), same as the table view.
  function byCardOrder(a, b) {
    const order = {};
    (Kanban.state.workflows || []).forEach(function (w, i) { order[w.status] = i; });
    const sa = order[a.status] === undefined ? Number.MAX_SAFE_INTEGER : order[a.status];
    const sb = order[b.status] === undefined ? Number.MAX_SAFE_INTEGER : order[b.status];
    if (sa !== sb) return sa - sb;
    return a.position - b.position;
  }

  // A card's occupied span: anchored to its start date, and extended to the
  // due date when both are set (a single day when only one is).
  function cardRange(card) {
    const start = card.start_date || card.due_date;
    if (!start) return null;
    const end = card.due_date || start;
    return start <= end ? [start, end] : [end, start];
  }

  function rangeLabel(card) {
    if (card.start_date && card.due_date && card.start_date !== card.due_date) {
      return 'from ' + card.start_date + ' to ' + card.due_date;
    }
    if (card.start_date) return 'starts ' + card.start_date;
    return 'due ' + card.due_date;
  }

  // A segment of a card's bar within one week row: segStart/segEnd are cell
  // indices (0 = the grid's first day, column-major, 7 per row) and lane
  // stacks overlapping cards below the day number.
  function barElement(card, segStart, segEnd, lane) {
    const el = document.createElement('button');
    el.type = 'button';
    const range = cardRange(card);
    el.className = 'cal-bar' + (card.priority ? ' cal-bar-' + card.priority : '');
    // Overdue once the whole span (up to the due date) is in the past.
    if (range[1] < localTodayKey()) el.classList.add('cal-bar-overdue');
    el.textContent = card.title;
    const label = card.title + ' (' + rangeLabel(card) + ')';
    el.title = label;
    el.setAttribute('aria-label', 'Edit card: ' + label);
    // Week rows start at grid row 2 (row 1 holds the weekday header).
    el.style.gridRow = String(Math.floor(segStart / 7) + 2);
    el.style.gridColumn = (segStart % 7) + 1 + ' / span ' + (segEnd - segStart + 1);
    el.style.marginTop = String(32 + lane * 24) + 'px';
    el.addEventListener('click', function () { Kanban.modal.openEdit(card); });
    return el;
  }

  function openNewForDate(key) {
    Kanban.modal.open({
      title: 'New card',
      saveLabel: 'Create card',
      value: { start_date: key },
      onSubmit: function (data) { return Kanban.api.createCard(data); },
      onSaved: async function () {
        Kanban.toast('Card created.');
        await Kanban.refresh();
      },
    });
  }

  function dayElement(key, dayNum, inMonth, todayKey) {
    const cell = document.createElement('div');
    cell.className = 'cal-day' + (inMonth ? '' : ' cal-day--out');
    cell.dataset.date = key;
    if (inMonth && key === todayKey) cell.classList.add('cal-day--today');

    const num = document.createElement('span');
    num.className = 'cal-daynum';
    num.textContent = String(dayNum);
    cell.appendChild(num);

    // Clicking a day starts a new card on that day.
    // Out-of-month cells are purely decorative.
    if (inMonth) {
      cell.tabIndex = 0;
      cell.setAttribute('role', 'button');
      cell.setAttribute('aria-label', 'New card starting ' + key);
      cell.addEventListener('click', function () { openNewForDate(key); });
      cell.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          openNewForDate(key);
        }
      });
    }

    return cell;
  }

  function refreshHints(monthVisible) {
    const total = (cards || []).length;
    let totalDated = 0;
    for (const card of cards || []) if (card.start_date || card.due_date) totalDated += 1;

    const emptyEl = document.getElementById('calendar-empty');
    const noResEl = document.getElementById('calendar-no-results');

    if (total > 0 && totalDated > 0 && monthVisible === 0 && (activeQuery || activeOwner)) {
      if (emptyEl) emptyEl.hidden = true;
      if (noResEl) {
        const ownerName = ownerNameFor(activeOwner);
        if (activeQuery && ownerName) {
          noResEl.textContent =
            'No cards match \u201C' + activeQuery + '\u201D owned by ' + ownerName +
            ' in this month. Try a different search, or clear it to see the whole calendar.';
        } else if (ownerName) {
          noResEl.textContent =
            'No cards owned by ' + ownerName + ' in this month. ' +
            'Try a different owner, or clear it to see the whole calendar.';
        } else {
          noResEl.textContent =
            'No cards match \u201C' + activeQuery +
            '\u201D. Try a different search, or clear it to see the whole calendar.';
        }
        noResEl.hidden = false;
      }
      return;
    }
    if (noResEl) noResEl.hidden = true;
    if (!emptyEl) return;

    let text = '';
    if (total === 0) {
      text = 'No cards yet';
    } else if (totalDated === 0) {
      text = 'No cards have dates yet. Set a start date on a card to place it here.';
    } else if (monthVisible === 0) {
      text = 'Nothing scheduled in ' + MONTHS[month] + '.';
    }
    emptyEl.textContent = text;
    emptyEl.hidden = !text;
  }

  function buildGrid() {
    const gridEl = document.getElementById('calendar-grid');
    if (!gridEl) return;

    const labelEl = document.getElementById('cal-month-label');
    if (labelEl) labelEl.textContent = MONTHS[month] + ' ' + year;

    for (const el of gridEl.querySelectorAll('.cal-day, .cal-bar')) el.remove();

    const todayKey = localTodayKey();

    const startWeekday = new Date(year, month, 1).getDay(); // 0 = Sunday
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    const totalCells = Math.ceil((startWeekday + daysInMonth) / 7) * 7;
    // Date of the grid's first day cell (leading days are last month's).
    const gridStart = new Date(year, month, 1 - startWeekday);
    const DAY_MS = 86400000;

    for (let i = 0; i < totalCells; i += 1) {
      // Negative/overflowing day numbers roll into the adjacent month.
      const d = new Date(year, month, i - startWeekday + 1);
      const key = dateKey(d);
      const inMonth = d.getMonth() === month;

      const cell = dayElement(key, d.getDate(), inMonth, todayKey);
      // Placed explicitly so CSS Grid auto-placement never flows the day
      // cells around the bars; explicit items may overlap (bars paint on top).
      cell.style.gridRow = String(Math.floor(i / 7) + 2);
      cell.style.gridColumn = String((i % 7) + 1);
      gridEl.appendChild(cell);
    }

    // One bar per card, spanning its date range; a range crossing a week
    // boundary is split into one segment per week row.
    const visible = (cards || []).filter(matches);
    const dayIndex = function (key) {
      const parts = key.split('-').map(Number);
      const d = new Date(parts[0], parts[1] - 1, parts[2]);
      return Math.round((d - gridStart) / DAY_MS);
    };
    const firstOfMonth = dateKey(new Date(year, month, 1));
    const lastOfMonth = dateKey(new Date(year, month, daysInMonth));

    let monthVisible = 0;
    const rows = {};
    for (const card of visible) {
      const range = cardRange(card);
      if (!range) continue;
      if (range[1] < firstOfMonth || range[0] > lastOfMonth) continue;
      monthVisible += 1;

      const s = Math.max(0, dayIndex(range[0]));
      const e = Math.min(totalCells - 1, dayIndex(range[1]));
      if (s > e) continue;
      for (let r = Math.floor(s / 7); r <= Math.floor(e / 7); r += 1) {
        (rows[r] = rows[r] || []).push({
          card: card,
          s: Math.max(s, r * 7),
          e: Math.min(e, r * 7 + 6),
        });
      }
    }

    for (const r of Object.keys(rows)) {
      rows[r].sort(function (a, b) { return byCardOrder(a.card, b.card); });
      rows[r].forEach(function (seg, lane) {
        gridEl.appendChild(barElement(seg.card, seg.s, seg.e, lane));
      });
    }

    refreshHints(monthVisible);
  }

  function shiftMonth(delta) {
    const d = new Date(year, month + delta, 1);
    year = d.getFullYear();
    month = d.getMonth();
    buildGrid();
  }

  function goToday() {
    const d = new Date();
    year = d.getFullYear();
    month = d.getMonth();
    buildGrid();
  }

  function wire() {
    const bindings = [
      ['cal-prev', function () { shiftMonth(-1); }],
      ['cal-next', function () { shiftMonth(1); }],
      ['cal-today', goToday],
    ];
    for (const [id, handler] of bindings) {
      const el = document.getElementById(id);
      if (!el || el.dataset.wired === 'true') continue; // guard against double-binding on retry
      el.dataset.wired = 'true';
      el.addEventListener('click', handler);
    }
  }

  // newCards (optional) replaces the dataset; newQuery (optional string)
  // and newOwnerId (optional string) update the active filters. Safe to omit.
  function render(newCards, newQuery, newOwnerId) {
    if (newCards) cards = newCards;
    if (typeof newQuery === 'string') activeQuery = newQuery.trim();
    if (typeof newOwnerId === 'string') activeOwner = newOwnerId;
    buildGrid();
  }

  function applyFilter(query, ownerId) {
    render(null, query, ownerId);
  }

  return {
    wire: wire,
    render: render,
    applyFilter: applyFilter,
  };
})();