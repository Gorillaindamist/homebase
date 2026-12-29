/* Tasks: "Select" picks several tasks in List, Board or Table, to archive or
   delete together. While it's on, a click anywhere on a task picks it instead of
   opening or advancing it: the clicks are caught here before the views see them.
   Only tasks shown by the current view and filters are ever acted on. */
window.Homebase = window.Homebase || {};

Homebase.select = (function () {
  const ITEM = '.card, .task-row, #card-table-body tr';
  const MODES = ['tasks', 'kanban', 'table'];
  let on = false;
  let busy = false;
  let mode = null;              // the Tasks view on screen, or null
  let chosen = new Set();       // task ids

  const byId = function (id) { return document.getElementById(id); };
  function doneStatus() { return (Homebase.state.workflows.slice(-1)[0] || {}).status; }
  function count(n) { return n + (n === 1 ? ' task' : ' tasks'); }

  function items() {
    if (!mode) return [];
    return Array.from(byId('view-' + mode).querySelectorAll(ITEM))
      .filter(function (el) { return !el.classList.contains('card--hidden'); });
  }
  function shownCards() {
    const ids = new Set(items().map(function (el) { return Number(el.dataset.id); }));
    return (Homebase.state.cards || []).filter(function (c) { return ids.has(c.id); });
  }
  function picked() { return shownCards().filter(function (c) { return chosen.has(c.id); }); }

  // The same rules as a task's own Archive and Delete buttons (app.js); the server checks them too.
  function canArchive(card) { return card.status === doneStatus(); }
  function canDelete(card) {
    return Homebase.state.user.role === 'admin' || card.created_by === Homebase.state.user.id;
  }

  function paint() {
    for (const el of items()) {
      const picks = on && chosen.has(Number(el.dataset.id));
      el.classList.toggle('is-picked', picks);
      const button = el.querySelector('.task-title') || el;
      if (on) button.setAttribute('aria-pressed', String(picks));
      else button.removeAttribute('aria-pressed');
    }
    byId('select-start').hidden = on || !mode;
    byId('select-bar').hidden = !on;
    if (!on) return;
    const cards = picked();
    const archive = cards.filter(canArchive).length;
    const remove = cards.filter(canDelete).length;
    byId('select-count').textContent = count(cards.length) + ' selected';
    byId('select-done').textContent = 'Select all ' + Homebase.state.workflows.slice(-1)[0].label;
    byId('select-archive').textContent = 'Archive ' + archive;
    byId('select-archive').disabled = busy || !archive;
    byId('select-delete').textContent = 'Delete ' + remove;
    byId('select-delete').disabled = busy || !remove;
  }

  function stop() {
    on = false;
    chosen = new Set();
    paint();
  }

  // One request per task, so each keeps its own permission check and Activity entry.
  async function run(cards, call, done) {
    busy = true;
    paint();
    let ok = 0;
    let failure = null;
    for (const card of cards) {
      try {
        await call(card.id);
        chosen.delete(card.id);
        ok += 1;
      } catch (error) { failure = error; }
    }
    busy = false;
    if (failure) Homebase.toast(count(ok) + ' ' + done + ', ' + (cards.length - ok) + ' not: ' + failure.message, 'error');
    else { Homebase.toast(count(ok) + ' ' + done + '.'); stop(); byId('select-start').focus(); }
    await Homebase.refresh();
  }

  function pick(event) {
    const el = on && event.target.closest(ITEM);
    if (!el) return;
    // Enter and Space on a card or table row; the list's own buttons turn them into clicks.
    if (event.type === 'keydown' && (event.target !== el || (event.key !== 'Enter' && event.key !== ' '))) return;
    event.preventDefault();
    event.stopPropagation();
    if (busy) return;
    const id = Number(el.dataset.id);
    if (!chosen.delete(id)) chosen.add(id);
    paint();
  }

  // Called by app.js with every page change; leaving Tasks ends the selection.
  function viewChanged(name) {
    mode = MODES.indexOf(name) === -1 ? null : name;
    if (!mode) stop();
    else paint();
  }

  for (const name of MODES) {
    const view = byId('view-' + name);
    view.addEventListener('click', pick, true);
    view.addEventListener('keydown', pick, true);
    // Mark the new elements after every refresh, filter and sort. The board only hides
    // cards when filtering, but the list redraws then too, so this still runs.
    new MutationObserver(function () { if (on) paint(); }).observe(view, { childList: true, subtree: true });
  }
  byId('select-start').addEventListener('click', function () { on = true; paint(); byId('select-done').focus(); });
  byId('select-cancel').addEventListener('click', function () { stop(); byId('select-start').focus(); });
  byId('select-done').addEventListener('click', function () {
    shownCards().filter(canArchive).forEach(function (c) { chosen.add(c.id); });
    paint();
  });
  byId('select-archive').addEventListener('click', function () {
    run(picked().filter(canArchive), Homebase.api.archiveCard, 'archived');
  });
  byId('select-delete').addEventListener('click', function () {
    const cards = picked().filter(canDelete);
    Homebase.confirm({
      title: 'Delete ' + count(cards.length) + '?',
      message: 'They move to the trash, where an admin can restore them.',
      confirmLabel: 'Delete ' + count(cards.length),
      onConfirm: function () { return run(cards, Homebase.api.deleteCard, 'moved to the trash'); },
    });
  });

  return { viewChanged: viewChanged };
})();
