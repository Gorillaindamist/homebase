/* Application bootstrap: state, toasts, confirm dialog, board wiring. */
window.Kanban = window.Kanban || {};

Kanban.state = { workflows: [], cards: [] };

Kanban.toast = function (message, kind) {
  const rootEl = document.getElementById('toast-root');
  const toast = document.createElement('div');
  toast.className = 'toast' + (kind === 'error' ? ' toast-error' : '');
  toast.setAttribute('role', 'status');
  toast.textContent = message;
  rootEl.appendChild(toast);
  setTimeout(function () { toast.remove(); }, 3500);
};

Kanban.confirm = function (options) {
  const rootEl = document.getElementById('modal-root');
  rootEl.innerHTML = '';

  const lastFocused = document.activeElement;

  const overlay = document.createElement('div');
  overlay.className = 'modal-overlay';

  const dialog = document.createElement('div');
  dialog.className = 'modal';
  dialog.setAttribute('role', 'alertdialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('aria-labelledby', 'confirm-heading');

  const onKeydown = function (event) {
    if (event.key === 'Escape') close();
  };

  function close() {
    document.removeEventListener('keydown', onKeydown);
    rootEl.innerHTML = '';
    if (lastFocused && typeof lastFocused.focus === 'function') lastFocused.focus();
  }

  const heading = document.createElement('h2');
  heading.id = 'confirm-heading';
  heading.textContent = options.title || 'Are you sure?';

  const message = document.createElement('p');
  message.textContent = options.message || '';

  const actions = document.createElement('div');
  actions.className = 'form-actions';

  const cancelButton = document.createElement('button');
  cancelButton.type = 'button';
  cancelButton.className = 'btn';
  cancelButton.textContent = 'Cancel';
  cancelButton.addEventListener('click', close);

  const confirmButton = document.createElement('button');
  confirmButton.type = 'button';
  confirmButton.className = 'btn btn-danger';
  confirmButton.textContent = options.confirmLabel || 'Confirm';
  confirmButton.addEventListener('click', function () {
    close();
    Promise.resolve(options.onConfirm()).catch(function (error) {
      Kanban.toast(error.message, 'error');
    });
  });

  overlay.addEventListener('mousedown', function (event) {
    if (event.target === overlay) close();
  });

  actions.append(cancelButton, confirmButton);
  dialog.append(heading, message, actions);
  overlay.appendChild(dialog);
  rootEl.appendChild(overlay);

  document.addEventListener('keydown', onKeydown);
  confirmButton.focus();
};

Kanban.refresh = async function () {
  const cards = await Kanban.api.getCards();
  Kanban.state.cards = cards;
  Kanban.board.render(Kanban.state.workflows, cards);
  // A re-render rebuilds the DOM with every card visible; if the user has a
  // search active (or just edited a card's title/description) re-apply it.
  const input = document.getElementById('card-search');
  if (input && input.value.trim()) {
    Kanban.board.applyFilter(input.value);
  }
  return cards;
};

Kanban.modal.openEdit = function (card) {
  Kanban.modal.open({
    title: 'Edit card',
    value: card,
    onSubmit: function (data) { return Kanban.api.updateCard(card.id, data); },
    onSaved: async function () {
      Kanban.toast('Card updated.');
      await Kanban.refresh();
    },
    onDelete: async function () {
      await Kanban.api.deleteCard(card.id);
      Kanban.toast('Card deleted.');
      await Kanban.refresh();
    },
  });
};

function wireNewCardButton() {
  const button = document.getElementById('new-card-button');
  if (button.dataset.wired === 'true') return; // guard against double-binding on retry
  button.dataset.wired = 'true';

  button.addEventListener('click', function () {
    Kanban.modal.open({
      title: 'New card',
      saveLabel: 'Create card',
      onSubmit: function (data) { return Kanban.api.createCard(data); },
      onSaved: async function () {
        Kanban.toast('Card created.');
        await Kanban.refresh();
      },
    });
  });
}

function wireSearch() {
  const input = document.getElementById('card-search');
  if (!input || input.dataset.wired === 'true') return; // guard against double-binding on retry
  input.dataset.wired = 'true';

  let debounce = null;

  input.addEventListener('input', function () {
    clearTimeout(debounce);
    debounce = setTimeout(function () {
      Kanban.board.applyFilter(input.value);
    }, 150);
  });

  input.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && input.value) {
      input.value = '';
      clearTimeout(debounce);
      Kanban.board.applyFilter('');
    }
  });
}

async function boot() {
  const board = document.getElementById('board');
  wireNewCardButton();
  wireSearch();

  try {
    const [workflows, cards] = await Promise.all([
      Kanban.api.getWorkflow(),
      Kanban.api.getCards(),
    ]);
    Kanban.state.workflows = workflows;
    Kanban.state.cards = cards;
    Kanban.board.render(workflows, cards);
  } catch (error) {
    board.innerHTML = '';
    const errorBox = document.createElement('div');
    errorBox.className = 'board-error';
    errorBox.textContent = 'Could not load the board: ' + error.message;

    const retryButton = document.createElement('button');
    retryButton.className = 'btn';
    retryButton.type = 'button';
    retryButton.textContent = 'Try again';
    retryButton.addEventListener('click', boot);

    errorBox.appendChild(retryButton);
    board.appendChild(errorBox);
  } finally {
    board.removeAttribute('aria-busy');
  }
}

document.addEventListener('DOMContentLoaded', boot);
