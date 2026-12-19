/* Calendar view, in four modes picked from the toolbar (remembered in this
   browser):
   - Month: each dated card is a single bar spanning every day from its start
     date to its due date (one day wide when only one date is set).
   - Week: seven day columns, Sunday to Saturday, each listing every card
     planned that day in full, so nothing is cut off as in the month grid.
   - Day: one list of every card planned that day, with more detail.
   - Agenda: four weeks from the day shown, as a list of the days that have
     something planned. A card spanning several days is listed once, on its
     first day in those weeks, with its range. When the weeks include today,
     open cards overdue from before them come first, under Overdue. Made for phones.
   A card is "planned" on a day when the day falls within its range. The
   arrows and Today move by the period shown. Clicking a card opens the
   shared edit modal; clicking a month day cell (or a day's "+ Add task")
   opens the create modal with that date as the start; clicking a day number
   or a week column's heading opens that day. The header search box and
   filters narrow every mode through the same matchesQuery() the board uses.
   Cards with neither date do not appear here. */
window.Homebase = window.Homebase || {};

Homebase.calendar = (function () {
  const MONTHS = [
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
  ];
  const MODES = ['month', 'week', 'day', 'agenda'];
  const AGENDA_DAYS = 28;
  const MODE_KEY = 'homebase.calendarMode';
  const PERIOD = { month: 'Month', week: 'Week', day: 'Day', agenda: '4 weeks' };

  let cards = [];
  let activeQuery = '';
  let activeOwner = '';
  let mode = storedMode();
  // The date the calendar is looking at; its month, week or day is shown.
  let anchor = Homebase.todayKey();

  function storedMode() {
    try {
      const value = localStorage.getItem(MODE_KEY);
      return MODES.indexOf(value) >= 0 ? value : 'month';
    } catch (_err) {
      return 'month';  // private mode
    }
  }

  function pad(value) {
    return String(value).padStart(2, '0');
  }

  function dateKey(date) {
    return String(date.getFullYear()) + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate());
  }

  function fromKey(key) {
    const parts = key.split('-').map(Number);
    return new Date(parts[0], parts[1] - 1, parts[2]);
  }

  function localTodayKey() {
    // Single source of truth, shared with the board/table overdue highlights.
    return Homebase.todayKey();
  }

  function matches(card) {
    if (!Homebase.filters.matches(card)) return false;
    if (activeOwner && String(card.owner_id || '') !== String(activeOwner)) return false;
    if (!activeQuery) return true;
    const mq = Homebase.board && Homebase.board.matchesQuery;
    return mq ? mq(card, activeQuery) : true;
  }

  // Board order (workflow status, then position), same as the table view.
  function byCardOrder(a, b) {
    const order = {};
    (Homebase.state.workflows || []).forEach(function (w, i) { order[w.status] = i; });
    const sa = order[a.status] === undefined ? Number.MAX_SAFE_INTEGER : order[a.status];
    const sb = order[b.status] === undefined ? Number.MAX_SAFE_INTEGER : order[b.status];
    if (sa !== sb) return sa - sb;
    return a.position - b.position;
  }

  function statusLabel(status) {
    const entry = (Homebase.state.workflows || []).find(function (w) { return w.status === status; });
    return entry ? entry.label : status;
  }

  function ownerNameFor(ownerId) {
    if (!ownerId) return '';
    const users = (Homebase.state && Homebase.state.users) || [];
    const user = users.find(function (u) { return String(u.id) === String(ownerId); });
    return user ? Homebase.displayName(user) : '';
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

  // Visible cards whose range overlaps [first, last] (inclusive keys), in
  // board order.
  function cardsBetween(first, last) {
    return (cards || []).filter(function (card) {
      if (!matches(card)) return false;
      const range = cardRange(card);
      return Boolean(range) && range[0] <= last && range[1] >= first;
    }).sort(byCardOrder);
  }

  function isOverdue(card) {
    // Overdue once the whole span (up to the due date) is in the past.
    return cardRange(card)[1] < localTodayKey();
  }

  function openNewForDate(key) {
    Homebase.modal.open({
      title: 'New task',
      saveLabel: 'Create task',
      value: { start_date: key },
      onSubmit: function (data) { return Homebase.api.createCard(data); },
      onSaved: async function () {
        Homebase.toast('Task created.');
        await Homebase.refresh();
      },
    });
  }

  function showDay(key) {
    anchor = key;
    setMode('day');
  }

  function longDate(key) {
    return fromKey(key).toLocaleDateString(undefined, {
      weekday: 'long', month: 'long', day: 'numeric', year: 'numeric',
    });
  }

  function shortDate(key) {
    return fromKey(key).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  // Sunday of the anchor's week.
  function weekStart(key) {
    return Homebase.dates.addDays(key, -fromKey(key).getDay());
  }

  /* ----- Month ----- */

  const LANE_TOP = 32;   // below the day number
  const LANE_H = 24;     // one bar and its gap
  const FITS = window.matchMedia('(min-width: 861px)');   // views.css: the month fills the window there

  // On a bigger screen the weeks share the window's height, so a busy week can hold fewer bars
  // than it has: its last lane becomes "+N more" on each day with bars that didn't fit, and
  // that opens the day. Phones keep their natural height and show every bar.
  function fitMonth(gridEl) {
    for (const el of gridEl.querySelectorAll('.cal-more')) el.remove();
    const bars = Array.from(gridEl.querySelectorAll('.cal-bar'));
    bars.forEach(function (b) { b.hidden = false; });
    const cells = gridEl.querySelectorAll('.cal-day');
    if (!FITS.matches || !cells.length || !cells[0].getBoundingClientRect().height) return;   // phones; a hidden tab
    const lanes = Math.max(1, Math.floor((cells[0].getBoundingClientRect().height - LANE_TOP - 4) / LANE_H));
    const rows = {};
    bars.forEach(function (b) { (rows[Math.floor(b.dataset.s / 7)] = rows[Math.floor(b.dataset.s / 7)] || []).push(b); });
    Object.keys(rows).forEach(function (r) {
      const row = rows[r];
      if (Math.max.apply(null, row.map(function (b) { return Number(b.dataset.lane); })) < lanes) return;
      const hiddenOn = {};
      row.forEach(function (b) {
        if (Number(b.dataset.lane) < lanes - 1) return;
        b.hidden = true;
        for (let d = Number(b.dataset.s); d <= Number(b.dataset.e); d += 1) hiddenOn[d] = (hiddenOn[d] || 0) + 1;
      });
      Object.keys(hiddenOn).forEach(function (d) {
        const key = cells[d].dataset.date;
        const more = document.createElement('button');
        more.type = 'button';
        more.className = 'cal-more';
        more.textContent = '+' + hiddenOn[d] + ' more';
        more.setAttribute('aria-label', hiddenOn[d] + ' more on ' + longDate(key));
        more.style.gridRow = String(Math.floor(d / 7) + 2);
        more.style.gridColumn = String((d % 7) + 1);
        more.style.marginTop = String(LANE_TOP + (lanes - 1) * LANE_H) + 'px';
        more.addEventListener('click', function () { showDay(key); });
        gridEl.appendChild(more);
      });
    });
  }

  // A segment of a card's bar within one week row: segStart/segEnd are cell
  // indices (0 = the grid's first day, column-major, 7 per row) and lane
  // stacks overlapping cards below the day number.
  function barElement(card, segStart, segEnd, lane) {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'cal-bar' + (card.priority ? ' cal-bar-' + card.priority : '');
    if (isOverdue(card)) el.classList.add('cal-bar-overdue');
    el.textContent = card.title;
    const label = card.title + ' (' + rangeLabel(card) + ')';
    el.title = label;
    el.setAttribute('aria-label', 'Edit task: ' + label);
    // Week rows start at grid row 2 (row 1 holds the weekday header).
    el.style.gridRow = String(Math.floor(segStart / 7) + 2);
    el.style.gridColumn = (segStart % 7) + 1 + ' / span ' + (segEnd - segStart + 1);
    el.style.marginTop = String(LANE_TOP + lane * LANE_H) + 'px';
    el.dataset.lane = String(lane);
    el.dataset.s = String(segStart);
    el.dataset.e = String(segEnd);
    el.addEventListener('click', function () { Homebase.morph(el, function () { Homebase.modal.openEdit(card); }); });
    return el;
  }

  function dayElement(key, dayNum, inMonth, todayKey) {
    const cell = document.createElement('div');
    cell.className = 'cal-day' + (inMonth ? '' : ' cal-day--out');
    cell.dataset.date = key;
    if (inMonth && key === todayKey) cell.classList.add('cal-day--today');

    // The day number opens that day; the rest of the cell starts a new card
    // on it. Out-of-month cells are purely decorative.
    const num = document.createElement(inMonth ? 'button' : 'span');
    num.className = 'cal-daynum';
    num.textContent = String(dayNum);
    cell.appendChild(num);

    if (inMonth) {
      num.type = 'button';
      num.setAttribute('aria-label', 'Show ' + longDate(key));
      num.addEventListener('click', function (event) {
        event.stopPropagation();
        showDay(key);
      });
      num.addEventListener('keydown', function (event) { event.stopPropagation(); });

      cell.tabIndex = 0;
      cell.setAttribute('role', 'button');
      cell.setAttribute('aria-label', 'New task starting ' + key);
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

  function buildMonth(gridEl) {
    const start = fromKey(anchor);
    const year = start.getFullYear();
    const month = start.getMonth();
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
    const dayIndex = function (key) {
      return Math.round((fromKey(key) - gridStart) / DAY_MS);
    };
    const inMonth = cardsBetween(dateKey(new Date(year, month, 1)), dateKey(new Date(year, month, daysInMonth)));

    const rows = {};
    for (const card of inMonth) {
      const range = cardRange(card);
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
      // Each bar takes the first lane free on its start day, so bars that
      // don't overlap share a line. Stable sort keeps board order on ties.
      const laneEnds = [];
      rows[r].sort(function (a, b) { return a.s - b.s; }).forEach(function (seg) {
        let lane = laneEnds.findIndex(function (end) { return end < seg.s; });
        if (lane < 0) lane = laneEnds.length;
        laneEnds[lane] = seg.e;
        gridEl.appendChild(barElement(seg.card, seg.s, seg.e, lane));
      });
    }

    return inMonth.length;
  }

  /* ----- Week and Day ----- */

  function badge(text, extraClass) {
    const el = document.createElement('span');
    el.className = 'badge' + (extraClass ? ' ' + extraClass : '');
    el.textContent = text;
    return el;
  }

  // One card in a week column or the day list. `detailed` (Day) adds the
  // date range, epic, category and description.
  function itemElement(card, key, detailed) {
    const item = document.createElement('button');
    item.type = 'button';
    item.className = 'cal-item' + (card.priority ? ' cal-item-' + card.priority : '');
    if (isOverdue(card)) item.classList.add('cal-item-overdue');
    item.setAttribute('aria-label', 'Edit task: ' + card.title + ' (' + rangeLabel(card) + ')');
    item.addEventListener('click', function () { Homebase.morph(item, function () { Homebase.modal.openEdit(card); }); });

    const title = document.createElement('span');
    title.className = 'cal-item-title';
    title.textContent = card.title;
    item.appendChild(title);

    const meta = document.createElement('span');
    meta.className = 'cal-item-meta';
    meta.appendChild(badge(statusLabel(card.status)));
    if (card.priority) meta.appendChild(badge(card.priority, 'badge-' + card.priority));
    const owner = ownerNameFor(card.owner_id);
    if (owner) meta.appendChild(badge(owner, 'badge-owner'));
    if (detailed) {
      if (card.epic_id) meta.appendChild(Homebase.epicBadge(card));
      if (card.category) meta.appendChild(Homebase.categoryBadge(card.category));
    }
    item.appendChild(meta);

    // Where this day sits in the card's span.
    const range = cardRange(card);
    const when = document.createElement('span');
    when.className = 'cal-item-when';
    if (range[0] === range[1]) {
      when.textContent = card.due_date ? 'Due' : 'Starts';
    } else if (key === range[0]) {
      when.textContent = 'Starts · due ' + shortDate(range[1]);
    } else if (key === range[1]) {
      when.textContent = 'Due · started ' + shortDate(range[0]);
    } else {
      when.textContent = 'Ongoing · ' + shortDate(range[0]) + ' – ' + shortDate(range[1]);
    }
    if (isOverdue(card)) when.textContent += ' · overdue';
    item.appendChild(when);

    if (detailed && card.description) {
      const desc = document.createElement('span');
      desc.className = 'cal-item-desc';
      desc.textContent = card.description;
      item.appendChild(desc);
    }
    return item;
  }

  function addButton(key) {
    const add = document.createElement('button');
    add.type = 'button';
    add.className = 'cal-add';
    add.textContent = '+ Add task';
    add.setAttribute('aria-label', 'New task starting ' + key);
    add.addEventListener('click', function () { openNewForDate(key); });
    return add;
  }

  function buildWeek(listEl) {
    const first = weekStart(anchor);
    const todayKey = localTodayKey();
    const wrap = document.createElement('div');
    wrap.className = 'cal-week';
    let count = 0;
    const counted = {};

    for (let i = 0; i < 7; i += 1) {
      const key = Homebase.dates.addDays(first, i);
      const dayCards = cardsBetween(key, key);
      dayCards.forEach(function (card) {
        if (!counted[card.id]) { counted[card.id] = true; count += 1; }
      });

      const col = document.createElement('section');
      col.className = 'cal-week-day' + (key === todayKey ? ' cal-week-day--today' : '');
      col.dataset.date = key;

      const head = document.createElement('button');
      head.type = 'button';
      head.className = 'cal-week-head';
      head.setAttribute('aria-label', 'Show ' + longDate(key));
      const d = fromKey(key);
      const weekday = document.createElement('span');
      weekday.className = 'cal-week-weekday';
      weekday.textContent = d.toLocaleDateString(undefined, { weekday: 'short' });
      const num = document.createElement('span');
      num.className = 'cal-week-num';
      num.textContent = String(d.getDate());
      head.append(weekday, num);
      head.addEventListener('click', function () { showDay(key); });
      col.appendChild(head);

      const list = document.createElement('div');
      list.className = 'cal-week-list';
      dayCards.forEach(function (card) { list.appendChild(itemElement(card, key, false)); });
      if (!dayCards.length) {
        const none = document.createElement('p');
        none.className = 'cal-none';
        none.textContent = 'Nothing planned';
        list.appendChild(none);
      }
      col.append(list, addButton(key));
      wrap.appendChild(col);
    }

    listEl.appendChild(wrap);
    return count;
  }

  function buildDay(listEl) {
    const dayCards = cardsBetween(anchor, anchor);
    const wrap = document.createElement('div');
    wrap.className = 'cal-dayview';

    const list = document.createElement('div');
    list.className = 'cal-dayview-list';
    dayCards.forEach(function (card) { list.appendChild(itemElement(card, anchor, true)); });
    wrap.append(list, addButton(anchor));
    listEl.appendChild(wrap);
    return dayCards.length;
  }

  function buildAgenda(listEl) {
    const last = Homebase.dates.addDays(anchor, AGENDA_DAYS - 1);
    const todayKey = localTodayKey();
    const byDay = {};
    const visible = cardsBetween(anchor, last);
    visible.forEach(function (card) {
      const range = cardRange(card);
      const key = range[0] < anchor ? anchor : range[0];   // its first day in these weeks
      (byDay[key] = byDay[key] || []).push(card);
    });
    const wrap = document.createElement('div');
    wrap.className = 'cal-agenda';
    // Still open and overdue from before these weeks: listed first, or they'd show nowhere.
    const flows = Homebase.state.workflows || [];
    const done = flows.length ? flows[flows.length - 1].status : 'done';
    const late = anchor <= todayKey && todayKey <= last ? (cards || []).filter(function (card) {
      const range = cardRange(card);
      return range && range[1] < anchor && card.status !== done && matches(card);
    }).sort(byCardOrder) : [];
    if (late.length) {
      const day = document.createElement('section');
      day.className = 'cal-agenda-day cal-agenda-day--overdue';
      const head = document.createElement('h3');
      head.className = 'cal-week-head cal-agenda-head';
      head.textContent = 'Overdue';
      const list = document.createElement('div');
      list.className = 'cal-dayview-list';
      late.forEach(function (card) {
        const item = itemElement(card, cardRange(card)[1], false);
        item.querySelector('.cal-item-when').textContent = 'Due ' + shortDate(cardRange(card)[1]) + ' · overdue';
        list.appendChild(item);
      });
      day.append(head, list);
      wrap.appendChild(day);
    }
    Object.keys(byDay).sort().forEach(function (key) {
      const day = document.createElement('section');
      day.className = 'cal-agenda-day' + (key === todayKey ? ' cal-agenda-day--today' : '');
      day.dataset.date = key;
      const head = document.createElement('button');
      head.type = 'button';
      head.className = 'cal-week-head cal-agenda-head';
      head.textContent = (key === todayKey ? 'Today · ' : '') + longDate(key);
      head.setAttribute('aria-label', 'Show ' + longDate(key));
      head.addEventListener('click', function () { showDay(key); });
      const list = document.createElement('div');
      list.className = 'cal-dayview-list';
      byDay[key].forEach(function (card) { list.appendChild(itemElement(card, key, false)); });
      day.append(head, list);
      wrap.appendChild(day);
    });
    const more = document.createElement('div');
    more.className = 'cal-agenda-more';
    const add = addButton(anchor);
    const next = document.createElement('button');
    next.type = 'button';
    next.className = 'btn';
    next.textContent = 'Next 4 weeks';
    next.addEventListener('click', function () { shift(1); window.scrollTo(0, 0); });
    more.append(add, next);
    wrap.appendChild(more);
    listEl.appendChild(wrap);
    return visible.length;
  }

  /* ----- Shared ----- */

  function periodLabel() {
    if (mode === 'day') return longDate(anchor);
    if (mode === 'agenda') {
      const end = fromKey(Homebase.dates.addDays(anchor, AGENDA_DAYS - 1));
      return fromKey(anchor).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) + ' – '
        + end.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
    }
    const d = fromKey(anchor);
    if (mode === 'month') return MONTHS[d.getMonth()] + ' ' + d.getFullYear();
    const first = weekStart(anchor);
    const last = Homebase.dates.addDays(first, 6);
    const a = fromKey(first);
    const b = fromKey(last);
    const sameYear = a.getFullYear() === b.getFullYear();
    const left = a.toLocaleDateString(undefined, sameYear
      ? { month: 'short', day: 'numeric' }
      : { month: 'short', day: 'numeric', year: 'numeric' });
    const right = b.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
    return left + ' – ' + right;
  }

  // Where "nothing here" points, e.g. "in December", "this week".
  function periodPhrase() {
    if (mode === 'day') return 'on ' + Homebase.dates.label(anchor);
    if (mode === 'week') return 'this week';
    if (mode === 'agenda') return 'in these four weeks';
    return 'in ' + MONTHS[fromKey(anchor).getMonth()];
  }

  function refreshHints(visibleCount) {
    const total = (cards || []).length;
    let totalDated = 0;
    for (const card of cards || []) if (card.start_date || card.due_date) totalDated += 1;

    const emptyEl = document.getElementById('calendar-empty');
    const noResEl = document.getElementById('calendar-no-results');

    if (total > 0 && totalDated > 0 && visibleCount === 0 && (activeQuery || activeOwner || Homebase.filters.anyActive())) {
      if (emptyEl) emptyEl.hidden = true;
      if (noResEl) {
        noResEl.textContent = Homebase.filters.noResultsMessage('calendar', periodPhrase());
        noResEl.hidden = false;
      }
      return;
    }
    if (noResEl) noResEl.hidden = true;
    if (!emptyEl) return;

    let text = '';
    if (total === 0) {
      text = 'No tasks yet';
    } else if (totalDated === 0) {
      text = 'No tasks have dates yet. Set a start date on a task to place it here.';
    } else if (visibleCount === 0 && mode !== 'week') {
      // The week view already says "Nothing planned" under each day.
      text = 'Nothing scheduled ' + periodPhrase() + '.';
    }
    emptyEl.textContent = text;
    emptyEl.hidden = !text;
  }

  function syncToolbar() {
    for (const m of MODES) {
      const btn = document.getElementById('cal-mode-' + m);
      if (btn) btn.setAttribute('aria-pressed', String(m === mode));
    }
    const prev = document.getElementById('cal-prev');
    const next = document.getElementById('cal-next');
    if (prev) prev.setAttribute('aria-label', 'Previous ' + PERIOD[mode].toLowerCase());
    if (next) next.setAttribute('aria-label', 'Next ' + PERIOD[mode].toLowerCase());
    const labelEl = document.getElementById('cal-month-label');
    if (labelEl) labelEl.textContent = periodLabel();
  }

  function build() {
    const gridEl = document.getElementById('calendar-grid');
    const listEl = document.getElementById('calendar-list');
    if (!gridEl || !listEl) return;

    syncToolbar();
    for (const el of gridEl.querySelectorAll('.cal-day, .cal-bar, .cal-more')) el.remove();
    listEl.replaceChildren();
    gridEl.hidden = mode !== 'month';
    listEl.hidden = mode === 'month';

    let count;
    if (mode === 'month') { count = buildMonth(gridEl); fitMonth(gridEl); }
    else if (mode === 'week') count = buildWeek(listEl);
    else if (mode === 'agenda') count = buildAgenda(listEl);
    else count = buildDay(listEl);
    refreshHints(count);
  }

  function setMode(next) {
    if (MODES.indexOf(next) < 0) return;
    mode = next;
    try { localStorage.setItem(MODE_KEY, mode); } catch (_err) { /* private mode */ }
    build();
  }

  function shift(delta) {
    if (mode === 'month') {
      // From the 1st, so short months never skip one.
      anchor = Homebase.dates.addMonths(anchor.slice(0, 8) + '01', delta);
    } else {
      anchor = Homebase.dates.addDays(anchor, delta * ({ week: 7, agenda: AGENDA_DAYS }[mode] || 1));
    }
    build();
  }

  function goToday() {
    anchor = localTodayKey();
    build();
  }

  function wire() {
    // Refit when the window changes size or the tab is opened (the grid goes from 0 to its height).
    const gridEl = document.getElementById('calendar-grid');
    if (gridEl && !gridEl.dataset.observed) {
      gridEl.dataset.observed = 'true';
      let lastHeight = 0;
      new ResizeObserver(function () {
        const height = Math.round(gridEl.getBoundingClientRect().height);
        if (height === lastHeight) return;   // our own +N more buttons don't change it
        lastHeight = height;
        if (mode === 'month') fitMonth(gridEl);
      }).observe(gridEl);
    }
    const bindings = [
      ['cal-prev', function () { shift(-1); }],
      ['cal-next', function () { shift(1); }],
      ['cal-today', goToday],
    ];
    MODES.forEach(function (m) {
      bindings.push(['cal-mode-' + m, function () { setMode(m); }]);
    });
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
    build();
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
