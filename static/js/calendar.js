/* Calendar view: one month at a time, with each card placed on its due date.
   The toolbar navigates months; clicking a chip opens the shared edit modal;
   clicking an empty day opens the create modal pre-filled with that date.
   The header search box filters chips through the same matchesQuery() the
   board uses. Cards without a due date do not appear here. */
window.Kanban = window.Kanban || {};

Kanban.calendar = (function () {
  const MONTHS = [
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
  ];
  const MAX_VISIBLE_PER_DAY = 3;

  let cards = [];
  let activeQuery = '';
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
    if (!activeQuery) return true;
    const mq = Kanban.board && Kanban.board.matchesQuery;
    return mq ? mq(card, activeQuery) : true;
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

  function groupByDueDate() {
    const byDay = {};
    for (const card of cards || []) {
      if (!card.due_date) continue;
      (byDay[card.due_date] = byDay[card.due_date] || []).push(card);
    }
    for (const key of Object.keys(byDay)) byDay[key].sort(byCardOrder);
    return byDay;
  }

  function chip(card, key, todayKey) {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'cal-chip' + (card.priority ? ' cal-chip-' + card.priority : '');
    if (key < todayKey) el.classList.add('cal-chip-overdue');
    el.textContent = card.title;
    el.setAttribute('aria-label', 'Edit card: ' + card.title + ' (due ' + key + ')');
    el.addEventListener('click', function (event) {
      event.stopPropagation();
      Kanban.modal.openEdit(card);
    });
    return el;
  }

  function openNewForDate(key) {
    Kanban.modal.open({
      title: 'New card',
      saveLabel: 'Create card',
      value: { due_date: key },
      onSubmit: function (data) { return Kanban.api.createCard(data); },
      onSaved: async function () {
        Kanban.toast('Card created.');
        await Kanban.refresh();
      },
    });
  }

  function dayElement(key, dayNum, inMonth, dayCards, todayKey) {
    const cell = document.createElement('div');
    cell.className = 'cal-day' + (inMonth ? '' : ' cal-day--out');
    cell.dataset.date = key;
    if (inMonth && key === todayKey) cell.classList.add('cal-day--today');

    const num = document.createElement('span');
    num.className = 'cal-daynum';
    num.textContent = String(dayNum);
    cell.appendChild(num);

    if (dayCards.length > 0) {
      const chips = document.createElement('div');
      chips.className = 'cal-chips';
      for (const card of dayCards) chips.appendChild(chip(card, key, todayKey));

      const hiddenCount = dayCards.length - MAX_VISIBLE_PER_DAY;
      if (hiddenCount > 0) {
        const more = document.createElement('button');
        more.type = 'button';
        more.className = 'cal-more';
        more.textContent = '+' + hiddenCount + ' more';
        more.addEventListener('click', function (event) {
          event.stopPropagation();
          const expanded = cell.classList.toggle('cal-day--expanded');
          more.textContent = expanded ? 'Show less' : '+' + hiddenCount + ' more';
        });
        chips.appendChild(more);
      }
      cell.appendChild(chips);
    }

    // Clicking the empty space of a day starts a new card due on that day.
    // Out-of-month cells are purely decorative.
    if (inMonth) {
      cell.tabIndex = 0;
      cell.setAttribute('role', 'button');
      cell.setAttribute('aria-label', 'New card due ' + key);
      cell.addEventListener('click', function () { openNewForDate(key); });
      cell.addEventListener('keydown', function (event) {
        if (event.target !== cell) return; // chips own their keyboard events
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
    let totalDue = 0;
    for (const card of cards || []) if (card.due_date) totalDue += 1;

    const emptyEl = document.getElementById('calendar-empty');
    const noResEl = document.getElementById('calendar-no-results');

    if (total > 0 && totalDue > 0 && monthVisible === 0 && activeQuery) {
      if (emptyEl) emptyEl.hidden = true;
      if (noResEl) {
        noResEl.textContent =
          'No cards match \u201C' + activeQuery +
          '\u201D. Try a different search, or clear it to see the whole calendar.';
        noResEl.hidden = false;
      }
      return;
    }
    if (noResEl) noResEl.hidden = true;
    if (!emptyEl) return;

    let text = '';
    if (total === 0) {
      text = 'No cards yet';
    } else if (totalDue === 0) {
      text = 'No cards have due dates yet. Set a due date on a card to place it here.';
    } else if (monthVisible === 0) {
      text = 'Nothing due in ' + MONTHS[month] + '.';
    }
    emptyEl.textContent = text;
    emptyEl.hidden = !text;
  }

  function buildGrid() {
    const gridEl = document.getElementById('calendar-grid');
    if (!gridEl) return;

    const labelEl = document.getElementById('cal-month-label');
    if (labelEl) labelEl.textContent = MONTHS[month] + ' ' + year;

    for (const el of gridEl.querySelectorAll('.cal-day')) el.remove();

    const byDay = groupByDueDate();
    const todayKey = localTodayKey();

    const startWeekday = new Date(year, month, 1).getDay(); // 0 = Sunday
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    const totalCells = Math.ceil((startWeekday + daysInMonth) / 7) * 7;

    let monthVisible = 0;

    for (let i = 0; i < totalCells; i += 1) {
      // Negative/overflowing day numbers roll into the adjacent month.
      const d = new Date(year, month, i - startWeekday + 1);
      const key = dateKey(d);
      const inMonth = d.getMonth() === month;

      const all = byDay[key] || [];
      const visible = all.filter(matches);
      if (inMonth) monthVisible += visible.length;

      gridEl.appendChild(dayElement(key, d.getDate(), inMonth, visible, todayKey));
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
  // updates the active filter. Both are safe to omit.
  function render(newCards, newQuery) {
    if (newCards) cards = newCards;
    if (typeof newQuery === 'string') activeQuery = newQuery.trim();
    buildGrid();
  }

  function applyFilter(query) {
    render(null, query);
  }

  return {
    wire: wire,
    render: render,
    applyFilter: applyFilter,
  };
})();