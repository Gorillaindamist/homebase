/* Board rendering + SortableJS drag-and-drop wiring. */
window.Kanban = window.Kanban || {};

Kanban.board = (function () {
  let sortables = [];

  function cardElement(card) {
    const el = document.createElement('article');
    el.className = 'card';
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
      if (card.due_date < new Date().toISOString().slice(0, 10)) {
        due.classList.add('overdue');
      }
      meta.appendChild(due);
    }

    if (meta.childNodes.length > 0) el.appendChild(meta);

    el.addEventListener('click', function () { Kanban.modal.openEdit(card); });
    el.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        Kanban.modal.openEdit(card);
      }
    });

    return el;
  }

  function columnElement(workflowEntry, cards) {
    const columnEl = document.createElement('section');
    columnEl.className = 'column';
    columnEl.dataset.status = workflowEntry.status;

    const header = document.createElement('header');
    header.className = 'column-header';
    const h2 = document.createElement('h2');
    h2.textContent = workflowEntry.label;
    const count = document.createElement('span');
    count.className = 'count';
    count.textContent = String(cards.length);
    header.append(h2, count);
    columnEl.appendChild(header);

    const list = document.createElement('div');
    list.className = 'card-list';
    list.dataset.status = workflowEntry.status;

    if (cards.length === 0) {
      const hint = document.createElement('div');
      hint.className = 'empty-hint';
      hint.textContent = 'No cards yet';
      list.appendChild(hint);
    } else {
      for (const card of cards) list.appendChild(cardElement(card));
    }

    columnEl.appendChild(list);
    return columnEl;
  }

  function onEnd(event) {
    const cardEl = event.item;
    const listEl = event.to;
    const status = listEl.dataset.status;
    const cardsInList = Array.from(listEl.querySelectorAll('.card'));
    const position = Math.max(0, cardsInList.indexOf(cardEl));

    // Keep local state in sync immediately; the DOM is already moved.
    const card = (Kanban.state.cards || []).find(
      (c) => String(c.id) === String(cardEl.dataset.id)
    );
    if (card) {
      card.status = status;
      card.position = position;
    }

    syncEmptyHints();

    Kanban.api.moveCard(cardEl.dataset.id, { status: status, position: position })
      .then(function () {
        if (card) Kanban.toast('Moved \u201C' + card.title + '\u201D');
      })
      .catch(function (error) {
        Kanban.toast(error.message, 'error');
        Kanban.refresh(); // roll back to the server state
      });
  }

  function destroySortables() {
    sortables.forEach((s) => s.destroy());
    sortables = [];
  }

  function render(workflows, cards) {
    const board = document.getElementById('board');
    board.innerHTML = '';
    destroySortables();

    for (const workflowEntry of workflows) {
      const columnCards = cards
        .filter((c) => c.status === workflowEntry.status)
        .sort((a, b) => a.position - b.position);
      board.appendChild(columnElement(workflowEntry, columnCards));
    }

    for (const listEl of board.querySelectorAll('.card-list')) {
      sortables.push(
        Sortable.create(listEl, {
          group: { name: 'kanban', pull: true, put: true },
          draggable: '.card',
          animation: 150,
          ghostClass: 'sortable-ghost',
          chosenClass: 'sortable-chosen',
          dragClass: 'sortable-drag',
          emptyInsertThreshold: 5,
          onEnd: onEnd,
        })
      );
    }
  }

  function syncEmptyHints() {
    for (const listEl of document.querySelectorAll('.card-list')) {
      const cardCount = listEl.querySelectorAll('.card').length;
      let hint = listEl.querySelector('.empty-hint');
      if (cardCount === 0 && !hint) {
        hint = document.createElement('div');
        hint.className = 'empty-hint';
        hint.textContent = 'No cards yet';
        listEl.appendChild(hint);
      } else if (cardCount > 0 && hint) {
        hint.remove();
      }
      const countEl = listEl.closest('.column').querySelector('.count');
      if (countEl) countEl.textContent = String(cardCount);
    }
  }

  return { render: render, cardElement: cardElement, syncEmptyHints: syncEmptyHints };
})();
