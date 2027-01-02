/* Application bootstrap: state, toasts, confirm dialog, board wiring. */
window.Homebase = window.Homebase || {};

Homebase.state = { workflows: [], cards: [], categories: [] };

Homebase.toast = function (message, kind) {
  const rootEl = document.getElementById('toast-root');
  const toast = document.createElement('div');
  toast.className = 'toast' + (kind === 'error' ? ' toast-error' : '');
  toast.setAttribute('role', 'status');
  toast.textContent = message;
  rootEl.appendChild(toast);
  setTimeout(function () { toast.remove(); }, 3500);
};

// What an edit form should send: only the fields edited in it, so a change someone
// else made to the others since this page loaded stays. `expected` has the old
// values of the edited ones: the server refuses the save (409) if those were
// changed too. Returns null if nothing was edited.
Homebase.editedFields = function (item, opened, now) {
  const edited = {};
  const expected = {};
  for (const field of Object.keys(now)) {
    if (now[field] === opened[field]) continue;
    edited[field] = now[field];
    const seen = item[{ owner: 'owner_id', epic: 'epic_id' }[field] || field];
    expected[field] = seen === undefined ? null : seen;
  }
  if (!Object.keys(edited).length) return null;
  edited.expected = expected;
  return edited;
};

// A person's name as the page shows it: their name, else their username, first letter capitalized
// (only on screen; what they saved stays as typed).
Homebase.displayName = function (user) {
  const name = (user && (user.name || user.username)) || '';
  return name.charAt(0).toUpperCase() + name.slice(1);
};

// The display name of the person with this id; `username` (an item's owner_name) if they aren't known here.
Homebase.personName = function (id, username) {
  const user = (Homebase.state.users || []).find(function (u) { return u.id === id; });
  return Homebase.displayName(user || { username: username });
};

// Category palette (matches config.CATEGORY_COLORS; shades are in dialogs.css).
Homebase.CATEGORY_COLORS = ['slate', 'red', 'orange', 'amber', 'green', 'teal',
  'blue', 'indigo', 'purple', 'pink'];

Homebase.categoryColor = function (name) {
  const match = (Homebase.state.categories || []).find(function (c) { return c.name === name; });
  return match && Homebase.CATEGORY_COLORS.indexOf(match.color) >= 0 ? match.color : 'indigo';
};

// A small colored dot, the category's icon.
Homebase.categoryDot = function (color) {
  const dot = document.createElement('span');
  dot.className = 'cat-dot cat-' + color;
  dot.setAttribute('aria-hidden', 'true');
  return dot;
};

// The accent stripe (css/accent.css): the standard colored bar across the top
// of a card or tile, in the category's color, or blue without one. Use it on
// anything new that looks like a card, so they all match.
Homebase.accentTop = function (element, category) {
  element.classList.add('accent-top');
  if (category) element.classList.add('accent-cat', 'cat-' + Homebase.categoryColor(category));
};

// Category badge for cards: colored dot plus the name, tinted in the category's color.
Homebase.categoryBadge = function (name) {
  const color = Homebase.categoryColor(name);
  const badge = document.createElement('span');
  badge.className = 'badge badge-category cat-' + color;
  badge.append(Homebase.categoryDot(color), document.createTextNode(name));
  return badge;
};

// Header filters shared by the board, table and calendar. The category filter
// holds a category id (so it survives a rename), NO_CATEGORY, or '' for all.
Homebase.filters = (function () {
  const NO_CATEGORY = '__none__';

  function value(id) {
    const el = document.getElementById(id);
    return el ? el.value : '';
  }
  function categoryName() {
    const id = value('category-filter');
    if (!id || id === NO_CATEGORY) return '';
    const match = (Homebase.state.categories || []).find(function (c) { return String(c.id) === id; });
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
    const epic = Homebase.epicFor(Number(value('epic-filter')));
    return epic ? epic.title : '';
  }
  function ownerName() {
    const id = value('owner-filter');
    const user = (Homebase.state.users || []).find(function (u) { return String(u.id) === id; });
    return user ? Homebase.displayName(user) : '';
  }
  function anyActive() {
    return Boolean(value('card-search').trim() || value('owner-filter') ||
      value('category-filter') || value('epic-filter'));
  }
  // One message for every combination of filters. scope: 'board' | 'table' | 'calendar';
  // where (calendar only) is the period shown, e.g. "in December", "this week".
  function noResultsMessage(scope, where) {
    const query = value('card-search').trim();
    const category = value('category-filter');
    let text = 'No tasks';
    if (query) text += ' match \u201C' + query + '\u201D';
    if (ownerName()) text += (query ? ' and are' : ' are') + ' owned by ' + ownerName();
    if (category === NO_CATEGORY) text += ' without a category';
    else if (category) text += ' in category \u201C' + categoryName() + '\u201D';
    const epic = value('epic-filter');
    if (epic === NO_CATEGORY) text += ' outside any project';
    else if (epic) text += ' in project \u201C' + epicTitle() + '\u201D';
    if (scope === 'calendar') text += ' ' + (where || 'in this month');
    if (scope === 'list') return text + '. Change the filters, or clear them to see every task.';
    return text + '. Change the filters, or clear them to see the whole ' +
      (scope === 'calendar' || scope === 'table' ? scope : 'board') + '.';
  }
  // Rebuild the category options from Homebase.state.categories, keeping the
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
    const categories = (Homebase.state.categories || []).slice().sort(function (a, b) {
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
    add('', 'All projects');
    for (const e of Homebase.state.epics || []) {
      add(String(e.id), e.status === 'done' ? e.title + ' (done)' : e.title);
    }
    add(NO_CATEGORY, 'No project');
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
  // Home's Open cards: only the signed-in person's cards, other filters off so the board matches the count.
  function showMine() {
    const owner = document.getElementById('owner-filter');
    if (!owner || !Homebase.state.user) return;
    ['card-search', 'category-filter', 'epic-filter'].forEach(function (id) {
      const field = document.getElementById(id);
      if (field) field.value = '';
    });
    owner.value = String(Homebase.state.user.id);
    owner.dispatchEvent(new Event('change'));   // re-filters every view and updates the Filters count
  }
  return {
    matches: matches,
    matchesCategory: matchesCategory,   // Ideas use the category filter only
    categoryName: categoryName,
    anyActive: anyActive,
    noResultsMessage: noResultsMessage,
    populateCategories: populateCategories,
    populateEpics: populateEpics,
    showEpic: showEpic,
    showMine: showMine,
  };
})();

// Epic badge for cards: a small square (epics) vs. a dot (categories).
Homebase.epicFor = function (id) {
  return (Homebase.state.epics || []).find(function (e) { return e.id === id; }) || null;
};
Homebase.epicBadge = function (card) {
  const epic = Homebase.epicFor(card.epic_id);
  const color = epic && Homebase.CATEGORY_COLORS.indexOf(epic.color) >= 0 ? epic.color : 'blue';
  const badge = document.createElement('span');
  badge.className = 'badge badge-epic cat-' + color;
  const mark = document.createElement('span');
  mark.className = 'epic-mark';
  mark.setAttribute('aria-hidden', 'true');
  badge.append(mark, document.createTextNode((epic ? epic.title : card.epic_title) || 'Project'));
  badge.title = 'Project: ' + ((epic ? epic.title : card.epic_title) || '');
  return badge;
};

// An epic's progress, one segment per card: done, then started (past the first column), then
// the rest. Above EPIC_SEGMENTS they'd be too thin to see, so each stands for several cards.
const EPIC_SEGMENTS = 40;
Homebase.epicBar = function (epic) {
  const workflows = Homebase.state.workflows || [];
  const open = workflows.slice(1, -1).map(function (w) { return w.status; });
  const started = (Homebase.state.cards || []).filter(function (c) {
    return c.epic_id === epic.id && open.indexOf(c.status) >= 0;
  }).length;
  const total = epic.card_count;
  const bar = document.createElement('span');
  const color = Homebase.CATEGORY_COLORS.indexOf(epic.color) >= 0 ? epic.color : 'blue';
  bar.className = 'epic-bar cat-' + color + (total > 15 ? ' is-many' : '');
  bar.setAttribute('role', 'progressbar');
  bar.setAttribute('aria-valuemin', '0');
  bar.setAttribute('aria-valuemax', String(total));
  bar.setAttribute('aria-valuenow', String(epic.done_count));
  bar.setAttribute('aria-label', epic.title + ' progress');
  const text = [epic.done_count + ' done', started + ' started', total - epic.done_count - started + ' to do'].join(', ');
  bar.setAttribute('aria-valuetext', text);
  bar.title = text;
  const shown = Math.min(total, EPIC_SEGMENTS);
  const upTo = function (count) { return Math.floor(shown * count / total); };   // rounded down: full means finished
  for (let i = 0; i < (shown || 1); i += 1) {
    const segment = document.createElement('i');
    if (i < upTo(epic.done_count)) segment.className = 'is-done';
    else if (i < upTo(epic.done_count + started)) segment.className = 'is-started';
    bar.append(segment);
  }
  return bar;
};

Homebase.confirm = function (options) {
  // Own root, so the confirm box can appear on top of an already-open dialog
  // (e.g. the Categories dialog) instead of replacing it.
  const { dialog, close } = Homebase.openDialog({
    rootId: 'confirm-root',
    role: 'alertdialog',
    labelledBy: 'confirm-heading',
  });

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
      Homebase.toast(error.message, 'error');
    });
  });

  actions.append(cancelButton, confirmButton);
  dialog.append(heading, message, actions);
  confirmButton.focus();
};

Homebase.refresh = async function () {
  // Also waits for a dialog that is still shrinking back into its card: redrawing would cut that off.
  const [cards, epics] = await Promise.all([Homebase.api.getCards(), Homebase.api.getEpics(), Homebase.morphing]);
  Homebase.state.cards = cards;
  const epicsBefore = Homebase.state.epics;
  Homebase.state.epics = epics;           // progress changes as cards move
  Homebase.hall.check(epicsBefore, epics);   // you just finished an epic: celebrate
  Homebase.hall.checkAchievements();          // and anything that earned an achievement
  Homebase.filters.populateCategories();  // categories may have been added, renamed or deleted
  Homebase.filters.populateEpics();
  Homebase.filterPanel.updateCount();      // a deleted category or epic clears its filter
  if (Homebase.epics) Homebase.epics.rerender();
  Homebase.redraw();
  return cards;
};

// Every view from the cards in Homebase.state, without asking the server.
Homebase.redraw = function () {
  const cards = Homebase.state.cards;
  // Findings waiting in the Automation tab stay off the board, table and calendar.
  Homebase.automation.render(cards);
  const shown = Homebase.automation.onBoard(cards);
  Homebase.board.render(Homebase.state.workflows, shown);
  // A re-render rebuilds the DOM with every card visible; if the user has a
  // search, owner or category filter active (or just edited a card) re-apply
  // them to all views.
  const filters = currentFilters();
  if (Homebase.filters.anyActive()) {
    Homebase.board.applyFilter(filters.query, filters.ownerId);
  }
  Homebase.motion.after(document.getElementById('board'), (Homebase.state.workflows.slice(-1)[0] || {}).status);
  if (Homebase.archive) Homebase.archive.refreshIfVisible();
  if (Homebase.attic) Homebase.attic.refreshTrashIfVisible();
  Homebase.table.render(shown, filters.query, filters.ownerId);
  Homebase.calendar.render(shown, filters.query, filters.ownerId);
  Homebase.tasks.render(shown);
  Homebase.home.render();
  if (viewFromHash() === 'systems') Homebase.systems.show();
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
  Homebase.board.applyFilter(filters.query, filters.ownerId);
  Homebase.table.applyFilter(filters.query, filters.ownerId);
  Homebase.calendar.applyFilter(filters.query, filters.ownerId);
  Homebase.tasks.render();
  if (Homebase.ideas) Homebase.ideas.applyFilter();
}

Homebase.modal.openEdit = function (card) {
  const workflows = Homebase.state.workflows || [];
  const doneStatus = workflows.length ? workflows[workflows.length - 1].status : 'done';
  const extraActions = [];
  if (Homebase.assistant.ready()) {
    extraActions.push({
      label: 'Ask AI',
      keepsEdits: true,
      onClick: function () { Homebase.assistant.open({ kind: 'card', id: card.id, title: card.title }); },
    });
  }
  if (card.archived_at) {
    extraActions.push({
      label: 'Restore to Tasks',
      onClick: async function () {
        await Homebase.api.restoreArchived(card.id);
        Homebase.toast('Task restored.');
        await Homebase.refresh();
      },
    });
  } else if (card.status === doneStatus) {
    extraActions.push({
      label: 'Archive',
      title: 'Hide it from Tasks; it stays in the Attic',
      onClick: async function () {
        await Homebase.api.archiveCard(card.id);
        Homebase.toast('Task archived.');
        await Homebase.refresh();
      },
    });
  }
  Homebase.modal.open({
    title: card.archived_at ? 'Archived task' : 'Edit task',
    value: card,
    extraActions: extraActions,
    onSubmit: async function (data) {
      try {
        return await Homebase.api.updateCard(card.id, data);
      } catch (error) {
        // Someone else's change: load it, so reopening the card shows it.
        if (error.status === 409) Homebase.refresh().catch(function () {});
        throw error;
      }
    },
    onSaved: async function () {
      Homebase.toast('Task updated.');
      await Homebase.refresh();
    },
    // Admins can delete any card; everyone else only cards they created.
    onDelete: (Homebase.state.user.role === 'admin' || card.created_by === Homebase.state.user.id) ? async function () {
      await Homebase.api.deleteCard(card.id);
      Homebase.toast('Task moved to the trash.');
      await Homebase.refresh();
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
    option.textContent = Homebase.displayName(user);
    select.appendChild(option);
  }
}

function wireCategoriesButton() {
  const button = document.getElementById('categories-button');
  if (!button || button.dataset.wired === 'true') return; // guard against double-binding
  button.dataset.wired = 'true';
  button.addEventListener('click', function () { Homebase.categories.open(); });
}

// "+ Capture" → Task (shell.js), and Tasks' "+ Add task".
Homebase.newCard = function (value) {
  Homebase.modal.open({
    title: 'New task',
    saveLabel: 'Create task',
    value: value,
    onEpic: function (title) { Homebase.epics.open(null, { title: title }); },
    onSubmit: function (data) { return Homebase.api.createCard(data); },
    onSaved: async function () {
      Homebase.toast('Task created.');
      await Homebase.refresh();
    },
  });
};

// The round avatar: your letters (avatar_text, else your name's first letter)
// in your colour (avatar_color, else the theme's). `prefs` and `name` override
// the saved ones, for Profile's live preview.
Homebase.renderAvatar = function (el, prefs, name) {
  if (!el) return;
  const user = Homebase.state.user;
  const saved = prefs || Homebase.state.preferences || {};
  const text = saved.avatar_text || (name || user.name || user.username).charAt(0).toUpperCase();
  el.textContent = text;
  el.style.fontSize = text.length > 2 ? '0.72rem' : '';
  const color = saved.avatar_color;
  el.style.background = color || '';
  el.style.color = color ? Homebase.textOn(color) : '';
  const photo = saved.avatar_photo;
  el.classList.toggle('has-photo', Boolean(photo));
  if (photo) {
    el.textContent = '';
    el.style.background = '';   // an inline colour would reset the class's background-size
    el.style.backgroundImage = 'url("/api/avatars/' + user.id + '/' + photo + '")';
  }
};

// Black or white, whichever reads better on a "#rrggbb" background.
Homebase.textOn = function (hex) {
  const n = parseInt(hex.slice(1), 16);
  const brightness = ((n >> 16) * 299 + ((n >> 8) & 255) * 587 + (n & 255) * 114) / 1000;
  return brightness >= 150 ? '#111111' : '#ffffff';
};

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
// View tabs: Home / Kanban (board) / Table / ..., persisted in the URL hash so reloads
// and the browser back button land on the view the user was looking at.
// ---------------------------------------------------------------------------

// 'hall' (Profile) and 'settings' have no tab: the avatar menu opens them (and More, for Profile). The Attic is Tasks' fourth view. Old #archive links land in the Attic.
// 'kanban' and 'table' are Tasks shown as a board or table; 'automation' is the full findings list behind Home's "Needs your decision".
const VIEWS = ['home', 'ideas', 'collections', 'tasks', 'kanban', 'table', 'calendar', 'automation', 'systems', 'attic', 'hall', 'settings'];
const TASK_MODES = ['tasks', 'kanban', 'table', 'attic'];
// The main tabs in their default order (preferences.TABS on the server). boot drops systems for non-admins.
Homebase.TABS = ['home', 'ideas', 'tasks', 'collections', 'calendar', 'systems'];
// The sidebar tab a view belongs to.
Homebase.tabFor = function (view) {
  if (TASK_MODES.indexOf(view) !== -1) return 'tasks';
  return view === 'automation' ? 'home' : view;
};
let firstView = 'home';   // where the app opens: the first tab in your order

function viewFromHash() {
  let name = (location.hash || '').replace(/^#\/?/, '').split('/')[0];   // "systems/Pi-hole" is in systems
  if (name === 'archive') name = 'attic';
  if (name === 'profile') name = 'hall';
  if (name === 'notes') name = 'ideas';   // Notes is the Ideas view's name now; #ideas still works
  return VIEWS.indexOf(name) !== -1 ? name : firstView;
}

// Put the tab bar in your order (Edit bottom bar, in More on phones); the first tab becomes where the app opens.
Homebase.applyTabOrder = function (order) {
  const bar = document.querySelector('.view-tabs');
  if (!bar || !order || !order.length) return;
  order = order.filter(function (name) { return Homebase.TABS.indexOf(name) !== -1; });
  for (const name of order) {
    const tab = document.getElementById('tab-' + name);
    if (tab) bar.appendChild(tab);
  }
  firstView = order[0];
  Homebase.shell.fillNav(order);   // the phone bottom bar follows the same order
};

// On a phone the tab bar scrolls sideways: bring the chosen tab into sight.
// Only the bar scrolls (scrollIntoView could move the whole page too).
function revealTab(tab) {
  const bar = tab.parentElement;
  if (!bar || bar.scrollWidth <= bar.clientWidth) return;
  const left = tab.offsetLeft - bar.offsetLeft;
  if (left < bar.scrollLeft) bar.scrollLeft = left - 12;
  else if (left + tab.offsetWidth > bar.scrollLeft + bar.clientWidth) {
    bar.scrollLeft = left + tab.offsetWidth - bar.clientWidth + 12;
  }
}

let currentView = null;

function switchView(name) {
  const moved = Homebase.motion.page(document.getElementById('view-' + currentView), document.getElementById('view-' + name));
  currentView = name;
  const active = Homebase.tabFor(name);
  for (const key of VIEWS) {
    const view = document.getElementById('view-' + key);
    const tab = document.getElementById('tab-' + key);
    if (view) view.hidden = key !== name;
    if (tab) {
      tab.classList.toggle('is-active', key === active);
      tab.setAttribute('aria-selected', key === active ? 'true' : 'false');
      if (key === active) revealTab(tab);
    }
  }
  const modes = document.getElementById('tasks-tools');
  if (TASK_MODES.indexOf(name) !== -1) {
    document.getElementById('view-' + name).prepend(modes);
    modes.querySelectorAll('a').forEach(function (a) {
      if (a.dataset.mode === name) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
  }
  Homebase.select.viewChanged(name);
  Homebase.shell.markActive(active);
  moved();
  if (name === 'attic' && Homebase.attic) Homebase.attic.show();
  if (name === 'hall') Homebase.hall.show();
  if (name === 'systems') { window.scrollTo(0, 0); Homebase.systems.show(); }   // opened from further down Home
  if (name === 'ideas' && Homebase.ideas) Homebase.ideas.load();
  if (name === 'collections') { window.scrollTo(0, 0); Homebase.collections.show(); }
  if (name === 'home' && Homebase.home) Homebase.home.load();
}

function wireTabs() {
  for (const name of VIEWS) {
    const tab = document.getElementById('tab-' + name);
    if (!tab || tab.dataset.wired === 'true') continue;
    tab.dataset.wired = 'true';
    const address = name === 'ideas' ? 'notes' : name;
    tab.addEventListener('click', function () {
      if (location.hash !== '#' + address) {
        location.hash = address; // the hashchange listener performs the switch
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
  Homebase.shell.wire();
  Homebase.search.wire();
  wireTabs();
  wireCategoriesButton();
  wireSearch();
  Homebase.filterPanel.wire();
  wireUserMenu();
  Homebase.calendar.wire();

  try {
    const identity = await Homebase.api.request('GET', '/api/auth/me');
    Homebase.state.user = identity.user;
    Homebase.csrfToken = identity.csrf_token;
    Homebase.state.preferences = identity.preferences;
    const admin = identity.user.role === 'admin';
    const systemsTab = document.getElementById('tab-systems');
    if (admin || identity.user.automation) systemsTab.hidden = false;
    else if (systemsTab) {   // gone already when "Try again" runs this twice
      systemsTab.remove();
      Homebase.TABS = Homebase.TABS.filter(function (name) { return name !== 'systems'; });
    }
    Homebase.applyTabOrder(identity.preferences && identity.preferences.tab_order);
    // Opened without a tab in the address: go to your first tab.
    if (!location.hash && firstView !== 'home') switchView(firstView);
    const menuButton = document.getElementById('user-menu-button');
    if (menuButton) {
      menuButton.title = identity.user.username + ' (' + identity.user.role + ')';
      const displayName = Homebase.displayName(identity.user);
      const menuLabel = document.getElementById('user-menu-label');
      if (menuLabel) menuLabel.textContent = 'Account: ' + displayName;
      Homebase.renderAvatar(document.getElementById('user-avatar'));
    }
    document.getElementById('categories-button').hidden = !admin;
    document.getElementById('menu-users').hidden = !admin;
    document.getElementById('menu-activity').hidden = !admin;
    document.getElementById('menu-updates').hidden = !admin;
    document.getElementById('menu-https').hidden = !admin;
    document.getElementById('menu-storage').hidden = !admin;
    document.getElementById('menu-ai').hidden = !admin;
    Homebase.users.wire();
    Homebase.activity.wire();
    Homebase.attic.wire();
    Homebase.hall.wire();
    Homebase.systems.wire();
    Homebase.status.wire();
    Homebase.collections.wire();
    Homebase.notifications.wire();
    Homebase.push.wire();
    Homebase.profile.wire();
    Homebase.archive.wire();
    Homebase.tour.wire();
    Homebase.assistant.wire();
    Homebase.aiServers.wire();
    const [workflows, cards, categories, users, epics] = await Promise.all([
      Homebase.api.getWorkflow(),
      Homebase.api.getCards(),
      Homebase.api.getCategories(),
      Homebase.api.getUsers(),
      Homebase.api.getEpics(),
    ]);
    Homebase.state.workflows = workflows;
    Homebase.state.cards = cards;
    Homebase.state.categories = categories;
    Homebase.state.users = users;
    Homebase.state.epics = epics;
    populateOwnerFilter(users);
    Homebase.filters.populateCategories();
    Homebase.filters.populateEpics();
    Homebase.filterPanel.updateCount();
    Homebase.automation.render(cards);
    const shown = Homebase.automation.onBoard(cards);
    Homebase.board.render(workflows, shown);
    Homebase.motion.after(document.getElementById('board'));   // from now on changes are animated
    Homebase.table.render(shown);
    Homebase.calendar.render(shown);
    Homebase.tasks.render(shown);
    Homebase.home.render();
    // A page opened straight onto Ideas or the Attic drew it before we knew who
    // is signed in and the categories (wireTabs runs first): draw it again, so
    // admins get the Trash switch and your own ideas get their buttons.
    const opened = viewFromHash();
    if (opened === 'attic') Homebase.attic.show();
    if (opened === 'hall') Homebase.hall.show();
    if (opened === 'systems') Homebase.systems.show();
    Homebase.hall.checkAchievements();   // found since last time (another device, or before this release)
    if (opened === 'ideas') Homebase.ideas.load();
    Homebase.push.handleLaunch();   // opened from a phone notification
    Homebase.tour.maybeStart();   // first sign-in only
  } catch (error) {
    board.innerHTML = '';
    const errorBox = document.createElement('div');
    errorBox.className = 'board-error';
    errorBox.textContent = 'Could not load your tasks: ' + error.message;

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
