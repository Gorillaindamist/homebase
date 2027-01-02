/* Board rendering + SortableJS drag-and-drop wiring + search filtering. */
window.Homebase = window.Homebase || {};

Homebase.board = (function () {
  let sortables = [];

  function cardElement(card) {
    const el = document.createElement('article');
    el.className = 'card';
    Homebase.accentTop(el, card.category);
    el.dataset.id = card.id;
    el.tabIndex = 0;
    el.setAttribute('role', 'button');
    el.setAttribute('aria-label', 'Card: ' + card.title + '. Press Enter to edit.');

    const title = document.createElement('h3');
    title.className = 'card-title';
    title.textContent = card.title;
    el.appendChild(title);

    if (card.description) {
      const desc = document.createElement('p');
      desc.className = 'card-description';
      desc.textContent = card.description;
      el.appendChild(desc);
    }

    const meta = document.createElement('div');
    meta.className = 'card-meta';

    if (card.owner_name) {
      const owner = document.createElement('span');
      owner.className = 'badge badge-owner';
      owner.textContent = 'Owner: ' + Homebase.personName(card.owner_id, card.owner_name);
      meta.appendChild(owner);
    }

    const creator = document.createElement('span');
    creator.className = 'badge';
    creator.textContent = 'Created by ' + (card.creator_name || 'Unknown');
    meta.appendChild(creator);

    if (card.epic_id) {
      meta.appendChild(Homebase.epicBadge(card));
    }

    if (card.category) {
      meta.appendChild(Homebase.categoryBadge(card.category));
    }

    if (card.priority) {
      const badge = document.createElement('span');
      badge.className = 'badge badge-' + card.priority;
      badge.textContent = card.priority;
      meta.appendChild(badge);
    }

    if (card.due_date) {
      const due = document.createElement('span');
      due.className = 'due';
      due.textContent = 'Due ' + card.due_date;
      if (card.due_date < Homebase.todayKey()) {
        due.classList.add('overdue');
      }
      meta.append(due, Homebase.rainFlag(card));
    }

    if (card.comment_count > 0) {
      const count = document.createElement('span');
      count.className = 'comment-count';
      count.textContent = '\uD83D\uDCAC ' + card.comment_count;
      count.title = card.comment_count + (card.comment_count === 1 ? ' comment' : ' comments');
      count.setAttribute('aria-label', count.title);
      meta.appendChild(count);
    }

    if (meta.childNodes.length > 0) el.appendChild(meta);

    el.addEventListener('click', function () { Homebase.morph(el, function () { Homebase.modal.openEdit(card); }); });
    el.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        Homebase.morph(el, function () { Homebase.modal.openEdit(card); });
      }
    });

    return el;
  }

  // ------------------------------------------------------------------
  // Collapsed columns
  //
  // Each browser remembers which columns are minimized (by status key) in
  // localStorage. A collapsed column keeps its cards in the DOM, only
  // hidden, so it stays a drop target: a card dropped on the strip goes to
  // the end of that column.
  // ------------------------------------------------------------------

  const COLLAPSED_KEY = 'homebase.collapsedColumns';

  function loadCollapsed() {
    try {
      const value = JSON.parse(localStorage.getItem(COLLAPSED_KEY) || '[]');
      return Array.isArray(value) ? value : [];
    } catch (_err) {
      return [];
    }
  }

  function isCollapsed(status) {
    return loadCollapsed().indexOf(status) !== -1;
  }

  function storeCollapsed(status, collapsed) {
    const list = loadCollapsed().filter(function (s) { return s !== status; });
    if (collapsed) list.push(status);
    try {
      localStorage.setItem(COLLAPSED_KEY, JSON.stringify(list));
    } catch (_err) {
      /* Storage unavailable (private mode): the state lasts until reload. */
    }
  }

  function setCollapsed(columnEl, collapsed) {
    columnEl.classList.toggle('column--collapsed', collapsed);
    const toggle = columnEl.querySelector('.column-toggle');
    const label = columnEl.querySelector('.column-header h2');
    const name = label ? label.textContent : 'column';
    if (toggle) {
      toggle.setAttribute('aria-expanded', String(!collapsed));
      toggle.setAttribute('aria-label', (collapsed ? 'Expand ' : 'Minimize ') + name);
      toggle.title = collapsed ? 'Expand column' : 'Minimize column';
    }
    columnEl.title = collapsed ? 'Click to expand ' + name : '';
  }

  function columnElement(workflowEntry, cards) {
    const columnEl = document.createElement('section');
    columnEl.className = 'column';
    columnEl.dataset.status = workflowEntry.status;

    const header = document.createElement('header');
    header.className = 'column-header';
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'column-toggle';
    toggle.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>';
    const h2 = document.createElement('h2');
    h2.textContent = workflowEntry.label;
    const count = document.createElement('span');
    count.className = 'count';
    count.textContent = String(cards.length);
    header.append(toggle, h2, count);
    columnEl.appendChild(header);

    // Phones show one column at a time, so none is minimized there.
    setCollapsed(columnEl, !PHONE.matches && isCollapsed(workflowEntry.status));
    toggle.addEventListener('click', function (event) {
      event.stopPropagation();
      const collapsed = !columnEl.classList.contains('column--collapsed');
      setCollapsed(columnEl, collapsed);
      storeCollapsed(workflowEntry.status, collapsed);
    });
    // A collapsed column is a narrow strip: clicking anywhere on it opens it.
    columnEl.addEventListener('click', function (event) {
      if (!columnEl.classList.contains('column--collapsed')) return;
      if (event.target.closest('.card')) return;
      setCollapsed(columnEl, false);
      storeCollapsed(workflowEntry.status, false);
    });

    const list = document.createElement('div');
    list.className = 'card-list';
    list.dataset.status = workflowEntry.status;

    if (cards.length === 0) {
      const hint = document.createElement('div');
      hint.className = 'empty-hint';
      hint.textContent = 'No tasks yet';
      list.appendChild(hint);
    } else {
      for (const card of cards) list.appendChild(cardElement(card));
    }

    columnEl.appendChild(list);
    return columnEl;
  }

  // ------------------------------------------------------------------
  // Search filtering
  //
  // Non-matching cards are hidden (display: none) instead of removed from
  // the DOM, so the board keeps behaving normally while a search is
  // active: drag-and-drop positions are still computed over the full
  // column order (hidden cards included), which is exactly what the
  // server stores.
  // ------------------------------------------------------------------

  function matchesQuery(card, query, ownerId) {
    if (!Homebase.filters.matches(card)) return false;
    if (ownerId && String((card && card.owner_id) || '') !== String(ownerId)) return false;
    const needle = (query || '').trim().toLowerCase();
    if (!needle) return true;
    const status = (card && card.status) || '';
    const workflow = ((Homebase.state && Homebase.state.workflows) || []).find(
      function (w) { return w.status === status; });
    // Status is searchable by both the stored key ("in_progress") and its
    // display label ("In Progress"); category was already included.
    const text =
      ((card && card.title) || '') + ' ' +
      ((card && card.description) || '') + ' ' +
      ((card && card.category) || '') + ' ' +
      status + ' ' +
      (workflow ? workflow.label : '');
    return text.toLowerCase().indexOf(needle) !== -1;
  }

  function currentQuery() {
    const input = document.getElementById('card-search');
    return input ? input.value : '';
  }

  function currentOwnerFilter() {
    const select = document.getElementById('owner-filter');
    return select ? select.value : '';
  }

  function refreshColumnState(listEl, visibleCount, totalCount, filtering) {
    const hint = listEl.querySelector('.empty-hint');
    if (visibleCount === 0) {
      const text = (filtering && totalCount > 0) ? 'No matches here' : 'No tasks yet';
      if (hint) {
        hint.textContent = text;
      } else {
        const el = document.createElement('div');
        el.className = 'empty-hint';
        el.textContent = text;
        listEl.appendChild(el);
      }
    } else if (hint) {
      hint.remove();
    }

    const columnEl = listEl.closest('.column');
    const countEl = columnEl ? columnEl.querySelector('.count') : null;
    if (countEl) {
      // "n of m" only while filtering a non-empty column; otherwise plain n.
      const filteringWithCards = Boolean(filtering) && totalCount > 0;
      countEl.textContent = filteringWithCards
        ? visibleCount + ' of ' + totalCount
        : String(totalCount);
    }
  }

  function refreshNoResultsBanner(displayQuery, ownerId, totalMatches) {
    const board = document.getElementById('board');
    if (!board) return;
    let banner = board.querySelector('.board-no-results');
    if ((displayQuery || ownerId || Homebase.filters.anyActive()) && totalMatches === 0) {
      if (!banner) {
        banner = document.createElement('div');
        banner.className = 'board-no-results';
        board.appendChild(banner);
      }
      banner.textContent = Homebase.filters.noResultsMessage('board');
    } else if (banner) {
      banner.remove();
    }
  }


  function applyFilter(query, ownerId) {
    const displayQuery = (query || '').trim();
    const needle = displayQuery.toLowerCase();
    const owner = String(ownerId || '');
    const filtering = Boolean(needle) || Boolean(owner) || Homebase.filters.anyActive();
    const cards = (Homebase.state && Homebase.state.cards) || [];
    const byId = {};
    for (const card of cards) byId[String(card.id)] = card;

    let totalMatches = 0;

    for (const listEl of document.querySelectorAll('#board .card-list')) {
      const allCards = listEl.querySelectorAll('.card');
      let visibleCount = 0;
      for (const cardEl of allCards) {
        const visible = matchesQuery(byId[cardEl.dataset.id], needle, owner);
        cardEl.classList.toggle('card--hidden', !visible);
        if (visible) visibleCount += 1;
      }
      if (filtering) totalMatches += visibleCount;
      refreshColumnState(listEl, visibleCount, allCards.length, filtering);
    }

    refreshNoResultsBanner(displayQuery, owner, totalMatches);
    return totalMatches;
  }

  function onEnd(event) {
    const cardEl = event.item;
    const listEl = event.to;
    const status = listEl.dataset.status;
    const cardsInList = Array.from(listEl.querySelectorAll('.card'));
    // The server's position counts every card in the column, including ones
    // not drawn on the board (automated findings still waiting in the
    // Automation tab). So place the card just before whichever card now
    // follows it, counted in the full column, or at the very end.
    const next = cardsInList[cardsInList.indexOf(cardEl) + 1];
    const others = (Homebase.state.cards || [])
      .filter((c) => c.status === status && String(c.id) !== String(cardEl.dataset.id))
      .sort((a, b) => a.position - b.position);
    let position = others.length;
    if (next) {
      const index = others.findIndex((c) => String(c.id) === String(next.dataset.id));
      if (index >= 0) position = index;
    }

    // Keep local state in sync immediately; the DOM is already moved.
    const card = (Homebase.state.cards || []).find(
      (c) => String(c.id) === String(cardEl.dataset.id)
    );
    const was = card && { status: card.status, position: card.position };
    if (card) {
      card.status = status;
      card.position = position;
    }

    syncEmptyHints();

    Homebase.api.moveCard(cardEl.dataset.id, { status: status, position: position })
      .then(function () {
        if (card) Homebase.toast('Moved \u201C' + card.title + '\u201D');
        // The move renumbers every card in both columns server-side; re-sync
        // so the table and calendar views (and local positions) follow it.
        Homebase.refresh().catch(function () {});   // the move is saved; the next refresh catches up
      })
      .catch(function (error) {
        Homebase.toast(error.message, 'error');
        if (card) Object.assign(card, was);
        Homebase.refresh().catch(Homebase.redraw);   // the server's state or, offline, where it was
      });
  }

  // Phones and narrow tablets (≤860px, where the board used to stack): the columns are a sideways strip, one at a time, with a row
  // of status chips above to jump between them (views.css). Dragging only
  // reorders within a column there: with one column on screen there is nowhere
  // to drop, so a card moves to another column with its Status field.
  const PHONE = window.matchMedia('(max-width: 860px)');
  PHONE.addEventListener('change', function () { Homebase.refresh().catch(function () {}); });

  function strip(board, workflows) {
    let nav = document.getElementById('board-strip');
    if (!nav) {
      nav = document.createElement('nav');
      nav.id = 'board-strip';
      nav.className = 'board-strip';
      nav.setAttribute('aria-label', 'Columns');
      board.parentNode.insertBefore(nav, board);
      board.addEventListener('scroll', function () {
        // Once per frame while it scrolls, so the chip follows the swipe instead of waiting for it to stop.
        if (board.stripFrame) return;
        board.stripFrame = requestAnimationFrame(function () { board.stripFrame = 0; markColumn(board); });
      }, { passive: true });
      // A finger on the board takes over from a chip's slide.
      board.addEventListener('touchstart', function () { board.stripTarget = null; }, { passive: true });
    }
    nav.innerHTML = '';
    workflows.forEach(function (entry, i) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.textContent = entry.label;
      chip.addEventListener('click', function () {
        const column = board.children[i];
        // Lit at once, not when the slide gets there (and not the columns it passes).
        board.stripTarget = i;
        markColumn(board);
        if (column) board.scrollTo({ left: column.offsetLeft - board.offsetLeft - 14, behavior: 'smooth' });
      });
      nav.appendChild(chip);
    });
    markColumn(board);
  }

  // The chip of the column most in view.
  function markColumn(board) {
    const nav = document.getElementById('board-strip');
    if (!nav) return;
    const middle = board.scrollLeft + board.clientWidth / 2;
    let current = 0;
    // Drawn while hidden (another view showing), nothing has a size yet: the first column.
    if (board.clientWidth) {
      Array.from(board.children).forEach(function (column, i) {
        if (column.offsetLeft - board.offsetLeft <= middle) current = i;
      });
    }
    if (board.stripTarget != null) {
      if (board.stripTarget === current) board.stripTarget = null;
      else current = board.stripTarget;
    }
    Array.from(nav.children).forEach(function (chip, i) {
      chip.setAttribute('aria-current', i === current ? 'true' : 'false');
    });
  }

  function destroySortables() {
    sortables.forEach((s) => s.destroy());
    sortables = [];
  }

  function render(workflows, cards) {
    const board = document.getElementById('board');
    Homebase.motion.before(board);
    board.innerHTML = '';
    destroySortables();

    for (const workflowEntry of workflows) {
      const columnCards = cards
        .filter((c) => c.status === workflowEntry.status)
        .sort((a, b) => a.position - b.position);
      board.appendChild(columnElement(workflowEntry, columnCards));
    }

    strip(board, workflows);

    for (const listEl of board.querySelectorAll('.card-list')) {
      sortables.push(
        Sortable.create(listEl, {
          group: { name: 'homebase', pull: !PHONE.matches, put: !PHONE.matches },
          draggable: '.card',
          animation: 150,
          ghostClass: 'sortable-ghost',
          chosenClass: 'sortable-chosen',
          dragClass: 'sortable-drag',
          emptyInsertThreshold: 5,
          // Touch screens: hold a card briefly (200 ms) before it can be dragged,
          // so a swipe to scroll the board doesn't move cards. Moving the
          // finger more than a few pixels during the hold cancels it (that's
          // a scroll). Mouse drags start immediately, as before.
          delay: 200,
          delayOnTouchOnly: true,
          touchStartThreshold: 8,
          onEnd: onEnd,
        })
      );
    }
  }

  function syncEmptyHints() {
    // Filter-aware: counts only the visible cards so the empty hints and
    // column counts stay correct after a drag while a filter is active.
    const needle = (currentQuery() || '').trim().toLowerCase();
    const owner = currentOwnerFilter();
    for (const listEl of document.querySelectorAll('#board .card-list')) {
      const allCards = listEl.querySelectorAll('.card');
      let visibleCount = 0;
      for (const cardEl of allCards) {
        if (!cardEl.classList.contains('card--hidden')) visibleCount += 1;
      }
      refreshColumnState(listEl, visibleCount, allCards.length, Boolean(needle) || Boolean(owner));
    }
  }

  return {
    render: render,
    cardElement: cardElement,
    syncEmptyHints: syncEmptyHints,
    matchesQuery: matchesQuery,
    applyFilter: applyFilter,
  };
})();
