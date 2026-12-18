/* The app shell around the views: the sidebar's fold toggle, the account menu's Settings, and on phones the bottom bar with its More and
   Create menus. app.js owns the views and the URL hash; this file only links
   to them. Also the quick "new reminder" and "new idea" dialogs used by the
   Create menu and Home. */
window.Homebase = window.Homebase || {};

Homebase.shell = (function () {
  // The views besides the main tabs that More lists, with their icon names.
  const BAR = 3;   // views in the phone's bottom bar
  const EXTRAS = [['epics', 'Projects'], ['hall', 'Profile']];   // the Attic is in Tasks   // Settings is in the avatar menu

  function $(id) { return document.getElementById(id); }
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function icon(name) {
    return '<svg class="icon" aria-hidden="true"><use href="#i-' + name + '"></use></svg>';
  }
  function current() { return (location.hash || '').replace(/^#\/?/, '').split('/')[0]; }

  function go(view) {
    if (view === 'epics') { Homebase.epics.open(); return; }
    if (view === 'attic' && current() === 'attic') { Homebase.attic.show(); return; }
    location.hash = view;   // app.js's hashchange listener switches the view
  }

  // A main tab's name as its sidebar button shows it.
  function label(name) {
    const tab = $('tab-' + name);
    const text = tab && tab.querySelector('.tab-label');
    return text ? text.textContent.trim() : name;
  }

  function navButton(name, text, className, role) {
    const button = el('button', className);
    button.type = 'button';
    if (role) button.setAttribute('role', role);
    button.dataset.view = name;
    button.dataset.nav = name;
    button.innerHTML = icon(name);
    button.append(el('span', className === 'mobile-item' ? 'mobile-label' : '', text));
    if (name === 'home') {   // findings waiting for a decision
      const count = el('span', 'tab-count js-automation-count');
      count.hidden = true;
      button.append(count);
    }
    return button;
  }

  // The bottom bar shows your first three tabs (Edit bottom bar, below), two before
  // Create and one after; More lists the rest. Notifications are the header's bell.
  function fillNav(order) {
    const tabs = $('mobile-tabs');
    const end = $('mobile-tabs-end');
    const more = $('more-menu');
    if (!tabs || !end || !more) return;
    tabs.innerHTML = '';
    end.innerHTML = '';
    more.innerHTML = '';
    order.slice(0, 3).forEach(function (name, i) { (i < 2 ? tabs : end).append(navButton(name, label(name), 'mobile-item')); });
    const search = el('button', 'mobile-menu-item');
    search.type = 'button';
    search.setAttribute('role', 'menuitem');
    search.dataset.action = 'search';
    search.innerHTML = icon('search');
    search.append(el('span', '', 'Search & filters'));
    more.append(search);
    order.slice(3).forEach(function (name) {
      more.append(navButton(name, label(name), 'mobile-menu-item', 'menuitem'));
    });
    EXTRAS.forEach(function (pair) { more.append(navButton(pair[0], pair[1], 'mobile-menu-item', 'menuitem')); });
    // Admins only, like the Categories button; applyTabOrder refills this once the user is known.
    const categories = el('button', 'mobile-menu-item');
    categories.type = 'button';
    categories.setAttribute('role', 'menuitem');
    categories.dataset.action = 'categories';
    categories.hidden = !(Homebase.state.user && Homebase.state.user.role === 'admin');
    categories.innerHTML = icon('categories');
    categories.append(el('span', '', 'Categories'));
    more.append(categories);
    const edit = el('button', 'mobile-menu-item mobile-menu-edit');
    edit.type = 'button';
    edit.setAttribute('role', 'menuitem');
    edit.dataset.action = 'edit-bar';
    edit.innerHTML = icon('settings');
    edit.append(el('span', '', 'Edit bottom bar'));
    more.append(edit);
    syncCounts();
    markActive(current());
  }

  function markActive(name) {
    document.querySelectorAll('[data-nav]').forEach(function (item) {
      const on = item.dataset.nav === name;
      item.classList.toggle('is-active', on);
      if (on) item.setAttribute('aria-current', 'page');
      else item.removeAttribute('aria-current');
    });
  }

  // The bottom bar and More repeat the Automation and unread counts.
  function syncCounts() {
    [['automation-count', '.js-automation-count'], ['notif-count', '.js-notif-count']].forEach(function (pair) {
      const source = $(pair[0]);
      if (!source) return;
      document.querySelectorAll(pair[1]).forEach(function (copy) {
        copy.hidden = source.hidden;
        copy.textContent = source.textContent;
      });
    });
  }

  // ---- phone menus (More, Create) ----

  let openMenu = null;   // { menu, button }

  function closeMenu(restoreFocus) {
    if (!openMenu) return;
    openMenu.menu.hidden = true;
    openMenu.button.setAttribute('aria-expanded', 'false');
    if (restoreFocus) openMenu.button.focus();
    openMenu = null;
  }

  function toggleMenu(menu, button) {
    const wasOpen = openMenu && openMenu.menu === menu;
    closeMenu(false);
    if (wasOpen) return;
    menu.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    openMenu = { menu: menu, button: button };
    const first = menu.querySelector('button');
    if (first) first.focus();
  }

  // Phones hide the search row until it is asked for, or while it narrows the views.
  function searchInUse() {
    const input = $('card-search');
    const count = $('filters-count');
    return Boolean((input && input.value) || (count && !count.hidden));
  }
  function toggleSearch() {
    const open = !document.body.classList.contains('search-open') || searchInUse();
    document.body.classList.toggle('search-open', open);
    if (open) $('card-search').focus();
  }

  function create(kind) {
    if (kind === 'card') Homebase.newCard();
    if (kind === 'reminder') quickReminder();
    if (kind === 'idea') quickIdea();
  }

  // ---- quick create ----

  function quickReminder() {
    const frame = Homebase.openDialog({ label: 'New reminder' });
    const form = Homebase.reminders.form({ onSaved: frame.close });
    frame.dialog.append(el('h2', '', 'New reminder'), form);
    Homebase.focusField(frame.dialog, form.querySelector('input'));
  }

  function quickIdea() {
    const frame = Homebase.openDialog({ label: 'New idea' });
    const form = el('form', 'quick-idea');
    const input = el('input');
    input.type = 'text';
    input.maxLength = 200;
    input.required = true;
    input.autocomplete = 'off';
    input.placeholder = 'Jot down an idea…';
    input.setAttribute('aria-label', 'New idea');
    const privacy = el('label', 'ideas-add-private');
    const box = el('input');
    box.type = 'checkbox';
    box.checked = true;
    privacy.append(box, ' Private');
    const actions = el('div', 'form-actions');
    const cancel = el('button', 'btn', 'Cancel');
    cancel.type = 'button';
    cancel.addEventListener('click', frame.close);
    const add = el('button', 'btn btn-primary', 'Add idea');
    add.type = 'submit';
    actions.append(cancel, add);
    form.append(input, privacy, actions);
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      const title = input.value.trim();
      if (!title) return;
      add.disabled = true;
      try {
        await Homebase.api.createIdea({ title: title, private: box.checked });
        frame.close();
        Homebase.toast('Idea added.');
        if (!$('view-ideas').hidden) Homebase.ideas.load();
        if (Homebase.home) Homebase.home.render();
      } catch (error) {
        Homebase.toast(error.message, 'error');
      } finally {
        add.disabled = false;
      }
    });
    frame.dialog.append(el('h2', '', 'New idea'), form);
    Homebase.focusField(frame.dialog, input);
  }

  // Pick the three views in the bottom bar. They go first in your tab order, so the
  // first is also where Homebase opens; the sidebar on wider screens follows too.
  function editBar() {
    const order = (Homebase.state.preferences && Homebase.state.preferences.tab_order) || Homebase.TABS;
    let picked = order.filter(function (name) { return Homebase.TABS.indexOf(name) !== -1; }).slice(0, BAR);
    const frame = Homebase.openDialog({ labelledBy: 'edit-bar-heading' });
    const heading = el('h2', '', 'Edit bottom bar');
    heading.id = 'edit-bar-heading';
    const hint = el('p', 'edit-bar-hint');
    hint.setAttribute('aria-live', 'polite');
    const list = el('div', 'edit-bar-list');
    list.setAttribute('role', 'group');
    list.setAttribute('aria-label', 'Views in the bottom bar');
    const buttons = Homebase.TABS.map(function (name) {
      const button = el('button', 'edit-bar-item');
      button.type = 'button';
      button.dataset.tab = name;
      button.innerHTML = icon(name);
      button.append(el('span', 'edit-bar-name', label(name)), el('span', 'edit-bar-slot'));
      button.addEventListener('click', function () {
        // With three picked, the rest stay off until one is unpicked (show() disables them).
        picked = picked.indexOf(name) !== -1
          ? picked.filter(function (n) { return n !== name; })
          : picked.concat(name);
        show();
      });
      list.append(button);
      return button;
    });
    function show() {
      buttons.forEach(function (button) {
        const at = picked.indexOf(button.dataset.tab);
        button.setAttribute('aria-pressed', String(at !== -1));
        button.querySelector('.edit-bar-slot').textContent = at === -1 ? '' : ['1st', '2nd', '3rd'][at];
        button.disabled = at === -1 && picked.length === BAR;
      });
      hint.textContent = picked.length === BAR
        ? 'Three picked. To swap one, unpick it first. The first is where Homebase opens; the rest stay in More.'
        : 'Pick three views. The first is where Homebase opens; the rest stay in More.';
      save.disabled = picked.length !== BAR;
    }
    const actions = el('div', 'form-actions');
    const cancel = el('button', 'btn', 'Cancel');
    cancel.type = 'button';
    cancel.addEventListener('click', frame.close);
    const save = el('button', 'btn btn-primary', 'Save');
    save.type = 'button';
    save.addEventListener('click', async function () {
      save.disabled = true;
      try {
        // The rest keep the order saved now, which another device may have changed since this page loaded.
        const saved = (await Homebase.api.getPreferences()).tab_order;
        const next = picked.concat(saved.filter(function (n) { return picked.indexOf(n) === -1; }));
        Homebase.state.preferences = await Homebase.api.updatePreferences({ tab_order: next });
        Homebase.applyTabOrder(Homebase.state.preferences.tab_order);
        frame.close();
        Homebase.toast('Bottom bar saved.');
      } catch (error) {
        Homebase.toast(error.message, 'error');
        save.disabled = false;
      }
    });
    actions.append(cancel, save);
    frame.dialog.append(heading, hint, list, actions);
    show();
    buttons[0].focus();
  }

  // The sidebar folded to icons, or with names; remembered on this browser
  // (the inline <head> script applies it before first paint).
  function foldSidebar(folded) {
    document.documentElement.classList.toggle('sidebar-collapsed', folded);
    const button = $('sidebar-toggle');
    button.setAttribute('aria-expanded', String(!folded));
    button.title = folded ? 'Show names' : 'Show icons only';
    button.querySelector('.tab-label').textContent = folded ? 'Expand' : 'Collapse';
    try { localStorage.setItem('homebase.sidebar', folded ? 'collapsed' : 'expanded'); } catch (e) { /* private mode: this visit only */ }
  }

  function wire() {
    const bar = document.querySelector('.mobile-bar');
    if (!bar || bar.dataset.wired === 'true') return;
    bar.dataset.wired = 'true';

    // Every [data-view] button (sidebar, bottom bar, More) goes to its view.
    document.addEventListener('click', function (event) {
      const target = event.target.closest('[data-view], [data-action], [data-create]');
      if (!target) return;
      if (target.dataset.view) go(target.dataset.view);
      if (target.dataset.action === 'search') toggleSearch();
      if (target.dataset.action === 'edit-bar') editBar();
      if (target.dataset.action === 'categories') Homebase.categories.open();
      if (target.dataset.create) create(target.dataset.create);
      if (openMenu && openMenu.menu.contains(target)) closeMenu(false);
    });
    $('menu-settings').addEventListener('click', function () { go('settings'); });
    $('sidebar-toggle').addEventListener('click', function () { foldSidebar(!document.documentElement.classList.contains('sidebar-collapsed')); });
    foldSidebar(document.documentElement.classList.contains('sidebar-collapsed'));
    $('mobile-more').addEventListener('click', function () { toggleMenu($('more-menu'), $('mobile-more')); });
    $('mobile-create').addEventListener('click', function () { toggleMenu($('create-menu'), $('mobile-create')); });
    $('capture-button').addEventListener('click', function () { toggleMenu($('capture-menu'), $('capture-button')); });
    document.addEventListener('click', function (event) {
      if (openMenu && !openMenu.menu.contains(event.target) && !openMenu.button.contains(event.target)) closeMenu(false);
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && openMenu) closeMenu(true);
    });
    $('card-search').addEventListener('keydown', function (event) {
      // Escape on an empty search box puts the phone's search row away.
      if (event.key === 'Escape' && !searchInUse()) document.body.classList.remove('search-open');
    });
    fillNav(Homebase.TABS);
  }

  return {
    wire: wire, fillNav: fillNav, markActive: markActive, syncCounts: syncCounts,
    quickReminder: quickReminder, quickIdea: quickIdea,
  };
})();
