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

// Category palette (matches config.CATEGORY_COLORS; shades are in styles.css).
Kanban.CATEGORY_COLORS = ['slate', 'red', 'orange', 'amber', 'green', 'teal',
  'blue', 'indigo', 'purple', 'pink'];

Kanban.categoryColor = function (name) {
  const match = (Kanban.state.categories || []).find(function (c) { return c.name === name; });
  return match && Kanban.CATEGORY_COLORS.indexOf(match.color) >= 0 ? match.color : 'indigo';
};

// A small colored dot, the category's icon.
Kanban.categoryDot = function (color) {
  const dot = document.createElement('span');
  dot.className = 'cat-dot cat-' + color;
  dot.setAttribute('aria-hidden', 'true');
  return dot;
};

// Category badge for cards: colored dot plus the name, tinted in the category's color.
Kanban.categoryBadge = function (name) {
  const color = Kanban.categoryColor(name);
  const badge = document.createElement('span');
  badge.className = 'badge badge-category cat-' + color;
  badge.append(Kanban.categoryDot(color), document.createTextNode(name));
  return badge;
};

// Header filters shared by the board, table and calendar. The category filter
// holds a category id (so it survives a rename), NO_CATEGORY, or '' for all.
Kanban.filters = (function () {
  const NO_CATEGORY = '__none__';

  function value(id) {
    const el = document.getElementById(id);
    return el ? el.value : '';
  }
  function categoryName() {
    const id = value('category-filter');
    if (!id || id === NO_CATEGORY) return '';
    const match = (Kanban.state.categories || []).find(function (c) { return String(c.id) === id; });
    return match ? match.name : '';
  }
  function matchesCategory(card) {
    const id = value('category-filter');
    if (!id) return true;
    if (id === NO_CATEGORY) return !(card && card.category);
    return Boolean(card) && card.category === categoryName();
  }
  function matchesEpic(card) {
    const id = value('epic-filter');
    if (!id) return true;
    if (id === NO_CATEGORY) return !(card && card.epic_id);
    return Boolean(card) && String(card.epic_id) === id;
  }
  // Every dropdown filter (category and epic); the views call this.
  function matches(card) {
    return matchesCategory(card) && matchesEpic(card);
  }
  function epicTitle() {
    const epic = Kanban.epicFor(Number(value('epic-filter')));
    return epic ? epic.title : '';
  }
  function ownerName() {
    const id = value('owner-filter');
    const user = (Kanban.state.users || []).find(function (u) { return String(u.id) === id; });
    return user ? (user.name || user.username) : '';
  }
  function anyActive() {
    return Boolean(value('card-search').trim() || value('owner-filter') ||
      value('category-filter') || value('epic-filter'));
  }
  // One message for every combination of filters. scope: 'board' | 'calendar'.
  function noResultsMessage(scope) {
    const query = value('card-search').trim();
    const category = value('category-filter');
    let text = 'No cards';
    if (query) text += ' match \u201C' + query + '\u201D';
    if (ownerName()) text += (query ? ' and are' : ' are') + ' owned by ' + ownerName();
    if (category === NO_CATEGORY) text += ' without a category';
    else if (category) text += ' in category \u201C' + categoryName() + '\u201D';
    const epic = value('epic-filter');
    if (epic === NO_CATEGORY) text += ' outside any epic';
    else if (epic) text += ' in epic \u201C' + epicTitle() + '\u201D';
    if (scope === 'calendar') text += ' in this month';
    return text + '. Change the filters, or clear them to see the whole ' +
      (scope === 'calendar' ? 'calendar' : 'board') + '.';
  }
  // Rebuild the category options from Kanban.state.categories, keeping the
  // selection if that category still exists.
  function populateCategories() {
    const select = document.getElementById('category-filter');
    if (!select) return;
    const chosen = select.value;
    select.innerHTML = '';
    const add = function (val, label) {
      const option = document.createElement('option');
      option.value = val;
      option.textContent = label;
      select.appendChild(option);
    };
    add('', 'All categories');
    const categories = (Kanban.state.categories || []).slice().sort(function (a, b) {
      return a.name.localeCompare(b.name);
    });
    for (const c of categories) add(String(c.id), c.name);
    add(NO_CATEGORY, 'No category');
    const stillThere = Array.from(select.options).some(function (o) { return o.value === chosen; });
    select.value = stillThere ? chosen : '';
  }
  // Epic options: open epics, then done ones (marked), then "No epic".
  function populateEpics() {
    const select = document.getElementById('epic-filter');
    if (!select) return;
    const chosen = select.value;
    select.innerHTML = '';
    const add = function (val, label) {
      const option = document.createElement('option');
      option.value = val;
      option.textContent = label;
      select.appendChild(option);
    };
    add('', 'All epics');
    for (const e of Kanban.state.epics || []) {
      add(String(e.id), e.status === 'done' ? e.title + ' (done)' : e.title);
    }
    add(NO_CATEGORY, 'No epic');
    const stillThere = Array.from(select.options).some(function (o) { return o.value === chosen; });
    select.value = stillThere ? chosen : '';
  }
  // Show only one epic's cards (from the Epics dialog).
  function showEpic(id) {
    const select = document.getElementById('epic-filter');
    if (!select) return;
    select.value = String(id);
    select.dispatchEvent(new Event('change'));
  }
  return {
    matches: matches,
    anyActive: anyActive,
    noResultsMessage: noResultsMessage,
    populateCategories: populateCategories,
    populateEpics: populateEpics,
    showEpic: showEpic,
  };
})();

// Epic badge for cards: a small square (epics) vs. a dot (categories).
Kanban.epicFor = function (id) {
  return (Kanban.state.epics || []).find(function (e) { return e.id === id; }) || null;
};
Kanban.epicBadge = function (card) {
  const epic = Kanban.epicFor(card.epic_id);
  const color = epic && Kanban.CATEGORY_COLORS.indexOf(epic.color) >= 0 ? epic.color : 'blue';
  const badge = document.createElement('span');
  badge.className = 'badge badge-epic cat-' + color;
  const mark = document.createElement('span');
  mark.className = 'epic-mark';
  mark.setAttribute('aria-hidden', 'true');
  badge.append(mark, document.createTextNode((epic ? epic.title : card.epic_title) || 'Epic'));
  badge.title = 'Epic: ' + ((epic ? epic.title : card.epic_title) || '');
  return badge;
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
  const [cards, epics] = await Promise.all([Kanban.api.getCards(), Kanban.api.getEpics()]);
  Kanban.state.cards = cards;
  Kanban.state.epics = epics;           // progress changes as cards move
  Kanban.filters.populateCategories();  // categories may have been added, renamed or deleted
  Kanban.filters.populateEpics();
  if (Kanban.epics) Kanban.epics.rerender();
  // Findings waiting in the Automation tab stay off the board, table and calendar.
  Kanban.automation.render(cards);
  const shown = Kanban.automation.onBoard(cards);
  Kanban.board.render(Kanban.state.workflows, shown);
  // A re-render rebuilds the DOM with every card visible; if the user has a
  // search, owner or category filter active (or just edited a card) re-apply
  // them to all views.
  const filters = currentFilters();
  if (Kanban.filters.anyActive()) {
    Kanban.board.applyFilter(filters.query, filters.ownerId);
  }
  if (Kanban.archive) Kanban.archive.refreshIfVisible();
  Kanban.table.render(shown, filters.query, filters.ownerId);
  Kanban.calendar.render(shown, filters.query, filters.ownerId);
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
  const workflows = Kanban.state.workflows || [];
  const doneStatus = workflows.length ? workflows[workflows.length - 1].status : 'done';
  const extraActions = [];
  if (card.archived_at) {
    extraActions.push({
      label: 'Restore to board',
      onClick: async function () {
        await Kanban.api.restoreArchived(card.id);
        Kanban.toast('Card restored to the board.');
        await Kanban.refresh();
      },
    });
  } else if (card.status === doneStatus) {
    extraActions.push({
      label: 'Archive',
      title: 'Hide it from the board; it stays in the Archive tab',
      onClick: async function () {
        await Kanban.api.archiveCard(card.id);
        Kanban.toast('Card archived.');
        await Kanban.refresh();
      },
    });
  }
  Kanban.modal.open({
    title: card.archived_at ? 'Archived card' : 'Edit card',
    value: card,
    extraActions: extraActions,
    onSubmit: function (data) { return Kanban.api.updateCard(card.id, data); },
    onSaved: async function () {
      Kanban.toast('Card updated.');
      await Kanban.refresh();
    },
    // Admins can delete any card; everyone else only cards they created.
    onDelete: (Kanban.state.user.role === 'admin' || card.created_by === Kanban.state.user.id) ? async function () {
      await Kanban.api.deleteCard(card.id);
      Kanban.toast('Card moved to the trash.');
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
  const epicsButton = document.getElementById('epics-button');
  if (epicsButton && epicsButton.dataset.wired !== 'true') {
    epicsButton.dataset.wired = 'true';
    epicsButton.addEventListener('click', function () { Kanban.epics.open(); });
  }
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
  for (const id of ['category-filter', 'epic-filter']) {
    const select = document.getElementById(id);
    if (select && select.dataset.wired !== 'true') {
      select.dataset.wired = 'true';
      select.addEventListener('change', applyAllFilters);
    }
  }
}

// ---------------------------------------------------------------------------
// View tabs: Kanban (board) / Table, persisted in the URL hash so reloads
// and the browser back button land on the view the user was looking at.
// ---------------------------------------------------------------------------

const VIEWS = ['kanban', 'table', 'calendar', 'automation', 'archive'];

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
  if (name === 'archive' && Kanban.archive) Kanban.archive.load();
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
    document.getElementById('menu-trash').hidden = !admin;
    Kanban.users.wire();
    Kanban.activity.wire();
    Kanban.trash.wire();
    Kanban.notifications.wire();
    Kanban.profile.wire();
    Kanban.archive.wire();
    const [workflows, cards, categories, users, epics] = await Promise.all([
      Kanban.api.getWorkflow(),
      Kanban.api.getCards(),
      Kanban.api.getCategories(),
      Kanban.api.getUsers(),
      Kanban.api.getEpics(),
    ]);
    Kanban.state.workflows = workflows;
    Kanban.state.cards = cards;
    Kanban.state.categories = categories;
    Kanban.state.users = users;
    Kanban.state.epics = epics;
    populateOwnerFilter(users);
    Kanban.filters.populateCategories();
    Kanban.filters.populateEpics();
    Kanban.automation.render(cards);
    const shown = Kanban.automation.onBoard(cards);
    Kanban.board.render(workflows, shown);
    Kanban.table.render(shown);
    Kanban.calendar.render(shown);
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
