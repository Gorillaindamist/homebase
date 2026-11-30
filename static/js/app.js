/* Application bootstrap: state, toasts, confirm dialog, board wiring. */
window.Kanban = window.Kanban || {};

Kanban.state = { workflows: [], cards: [], categories: [] };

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
  // Own root, so the confirm box can appear on top of an already-open dialog
  // (e.g. the Categories dialog) instead of replacing it.
  const rootEl = document.getElementById('confirm-root');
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
  // search or owner filter active (or just edited a card) re-apply them to
  // all views.
  const filters = currentFilters();
  if (filters.query.trim() || filters.ownerId) {
    Kanban.board.applyFilter(filters.query, filters.ownerId);
  }
  Kanban.table.render(cards, filters.query, filters.ownerId);
  Kanban.calendar.render(cards, filters.query, filters.ownerId);
  return cards;
};

function currentFilters() {
  const input = document.getElementById('card-search');
  const ownerSelect = document.getElementById('owner-filter');
  return {
    query: input ? input.value : '',
    ownerId: ownerSelect ? ownerSelect.value : '',
  };
}

function applyAllFilters() {
  const filters = currentFilters();
  Kanban.board.applyFilter(filters.query, filters.ownerId);
  Kanban.table.applyFilter(filters.query, filters.ownerId);
  Kanban.calendar.applyFilter(filters.query, filters.ownerId);
}

Kanban.modal.openEdit = function (card) {
  Kanban.modal.open({
    title: 'Edit card',
    value: card,
    onSubmit: function (data) { return Kanban.api.updateCard(card.id, data); },
    onSaved: async function () {
      Kanban.toast('Card updated.');
      await Kanban.refresh();
    },
    onDelete: Kanban.state.user.role === 'admin' ? async function () {
      await Kanban.api.deleteCard(card.id);
      Kanban.toast('Card deleted.');
      await Kanban.refresh();
    } : null,
  });
};

function populateOwnerFilter(users) {
  const select = document.getElementById('owner-filter');
  if (!select || select.dataset.populated === 'true') return; // boot may retry
  select.dataset.populated = 'true';
  for (const user of users || []) {
    const option = document.createElement('option');
    option.value = String(user.id);
    option.textContent = user.name || user.username;
    select.appendChild(option);
  }
}

function wireCategoriesButton() {
  const button = document.getElementById('categories-button');
  if (!button || button.dataset.wired === 'true') return; // guard against double-binding
  button.dataset.wired = 'true';
  button.addEventListener('click', function () { Kanban.categories.open(); });
}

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

function wireUserMenu() {
  const button = document.getElementById('user-menu-button');
  const menu = document.getElementById('user-menu');
  if (!button || !menu || button.dataset.wired === 'true') return;
  button.dataset.wired = 'true';

  function set(open) {
    menu.hidden = !open;
    button.setAttribute('aria-expanded', open ? 'true' : 'false');
  }
  function closeAndRestore() {
    set(false);
    button.focus();
  }

  button.addEventListener('click', function (event) {
    event.stopPropagation();
    set(menu.hidden);
  });
  document.addEventListener('click', function (event) {
    if (!menu.hidden && !menu.contains(event.target)) set(false);
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && !menu.hidden) closeAndRestore();
  });
  menu.querySelectorAll('.user-menu-item').forEach(function (item) {
    item.addEventListener('click', function () { set(false); });
  });
}

function wireSearch() {
  const input = document.getElementById('card-search');
  const ownerSelect = document.getElementById('owner-filter');
  if (!input || input.dataset.wired === 'true') return; // guard against double-binding on retry
  input.dataset.wired = 'true';

  let debounce = null;

  input.addEventListener('input', function () {
    clearTimeout(debounce);
    debounce = setTimeout(applyAllFilters, 150);
  });

  input.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && input.value) {
      input.value = '';
      clearTimeout(debounce);
      applyAllFilters();
    }
  });

  if (ownerSelect && ownerSelect.dataset.wired !== 'true') {
    ownerSelect.dataset.wired = 'true';
    ownerSelect.addEventListener('change', applyAllFilters);
  }
}

// ---------------------------------------------------------------------------
// View tabs: Kanban (board) / Table, persisted in the URL hash so reloads
// and the browser back button land on the view the user was looking at.
// ---------------------------------------------------------------------------

const VIEWS = ['kanban', 'table', 'calendar'];

function viewFromHash() {
  const name = (location.hash || '').replace(/^#\/?/, '');
  return VIEWS.indexOf(name) !== -1 ? name : 'kanban';
}

function switchView(name) {
  for (const key of VIEWS) {
    const view = document.getElementById('view-' + key);
    const tab = document.getElementById('tab-' + key);
    if (view) view.hidden = key !== name;
    if (tab) {
      tab.classList.toggle('is-active', key === name);
      tab.setAttribute('aria-selected', key === name ? 'true' : 'false');
    }
  }
}

function wireTabs() {
  for (const name of VIEWS) {
    const tab = document.getElementById('tab-' + name);
    if (!tab || tab.dataset.wired === 'true') continue;
    tab.dataset.wired = 'true';
    tab.addEventListener('click', function () {
      if (viewFromHash() !== name) {
        location.hash = name; // the hashchange listener performs the switch
      } else {
        switchView(name);
      }
    });
  }
  window.addEventListener('hashchange', function () { switchView(viewFromHash()); });
  switchView(viewFromHash());
}

async function boot() {
  const board = document.getElementById('board');
  wireTabs();
  wireCategoriesButton();
  wireNewCardButton();
  wireSearch();
  wireUserMenu();
  Kanban.calendar.wire();

  try {
    const identity = await Kanban.api.request('GET', '/api/auth/me');
    Kanban.state.user = identity.user;
    Kanban.csrfToken = identity.csrf_token;
    const menuButton = document.getElementById('user-menu-button');
    if (menuButton) {
      menuButton.title = identity.user.username + ' (' + identity.user.role + ')';
      const menuLabel = document.getElementById('user-menu-label');
      if (menuLabel) menuLabel.textContent = identity.user.name || identity.user.username;
    }
    const admin = identity.user.role === 'admin';
    document.getElementById('categories-button').hidden = !admin;
    document.getElementById('menu-users').hidden = !admin;
    document.getElementById('menu-activity').hidden = !admin;
    Kanban.users.wire();
    Kanban.activity.wire();
    Kanban.profile.wire();
    const [workflows, cards, categories, users] = await Promise.all([
      Kanban.api.getWorkflow(),
      Kanban.api.getCards(),
      Kanban.api.getCategories(),
      Kanban.api.getUsers(),
    ]);
    Kanban.state.workflows = workflows;
    Kanban.state.cards = cards;
    Kanban.state.categories = categories;
    Kanban.state.users = users;
    populateOwnerFilter(users);
    Kanban.board.render(workflows, cards);
    Kanban.table.render(cards);
    Kanban.calendar.render(cards);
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
