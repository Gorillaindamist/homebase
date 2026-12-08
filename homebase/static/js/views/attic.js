/* The Attic: cards that are off the board but not gone. One page, opened from
   the account menu, with two sections: Archived (everyone; see archive.js) and
   Trash (admins: cards deleted by anyone wait here, with their comments, until
   an admin restores them or deletes them for good). */
window.Homebase = window.Homebase || {};

Homebase.attic = (function () {
  let mode = 'archived';

  function $(id) { return document.getElementById(id); }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function admin() { return !!(Homebase.state.user && Homebase.state.user.role === 'admin'); }

  function when(ts) {
    const date = new Date(ts);
    if (isNaN(date)) return ts || '';
    return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }

  function action(label, className, handler) {
    const b = el('button', 'btn btn-small' + (className ? ' ' + className : ''), label);
    b.type = 'button';
    b.addEventListener('click', async function () {
      b.disabled = true;
      try { await handler(); } catch (err) { Homebase.toast(err.message, 'error'); b.disabled = false; }
    });
    return b;
  }

  // ------------------------------------------------------------------ trash

  async function loadTrash() {
    const status = $('trash-status');
    const list = $('trash-list');
    status.textContent = 'Loading…';
    let cards;
    try { cards = await Homebase.api.getTrash(); } catch (err) { status.textContent = err.message; return; }
    list.innerHTML = '';
    $('trash-empty').disabled = !cards.length;
    status.textContent = cards.length ? '' : 'The trash is empty.';
    for (const card of cards) {
      const item = el('li', 'auto-item');
      Homebase.accentTop(item, card.category);
      item.append(el('div', 'auto-head', ''));
      item.firstChild.append(el('strong', '', card.title));
      const meta = el('div', 'auto-meta');
      meta.append(el('span', '', 'Deleted by ' + (card.deleted_by_name || 'unknown') + ', ' + when(card.deleted_at)));
      if (card.category) meta.append(Homebase.categoryBadge(card.category));
      if (card.epic_title) meta.append(el('span', '', 'Epic: ' + card.epic_title));
      if (card.comment_count) meta.append(el('span', 'comment-count', '💬 ' + card.comment_count));
      const actions = el('div', 'auto-actions');
      actions.append(
        action('Restore', '', async function () {
          await Homebase.api.restoreCard(card.id);
          Homebase.toast('Card restored.');
          await Homebase.refresh();
          await loadTrash();
        }),
        action('Delete forever', 'btn-danger', function () {
          Homebase.confirm({
            title: 'Delete forever?',
            message: '“' + card.title + '” and its comments will be removed for good.',
            confirmLabel: 'Delete forever',
            onConfirm: async function () {
              await Homebase.api.purgeCard(card.id);
              Homebase.toast('Card deleted for good.');
              await loadTrash();
            },
          });
        })
      );
      item.append(meta, actions);
      list.append(item);
    }
  }

  // ------------------------------------------------------------------ the page

  function setMode(next) {
    mode = next === 'trash' && admin() ? 'trash' : 'archived';
    $('attic-archived').hidden = mode !== 'archived';
    $('attic-trash').hidden = mode !== 'trash';
    for (const b of document.querySelectorAll('#attic-modes button')) {
      b.setAttribute('aria-pressed', b.dataset.mode === mode ? 'true' : 'false');
    }
    if (mode === 'trash') loadTrash();
    else Homebase.archive.load();
  }

  /* Called when the Attic view is shown (see switchView in app.js). */
  function show() {
    // Only admins get the switch; everyone else just sees Archived.
    $('attic-modes').hidden = !admin();
    document.querySelector('#attic-modes [data-mode="trash"]').hidden = !admin();
    setMode(mode);
  }

  function wire() {
    const item = $('menu-attic');
    if (item && !item.dataset.wired) {
      item.dataset.wired = 'true';
      item.addEventListener('click', function () {
        if (location.hash.replace(/^#\/?/, '') === 'attic') show();
        else location.hash = 'attic';
      });
    }
    const modes = $('attic-modes');
    if (modes && !modes.dataset.wired) {
      modes.dataset.wired = 'true';
      for (const b of modes.querySelectorAll('button')) {
        b.addEventListener('click', function () { setMode(b.dataset.mode); });
      }
      $('trash-empty').addEventListener('click', function () {
        Homebase.confirm({
          title: 'Empty the trash?',
          message: 'Every card in the trash, and its comments, will be removed for good.',
          confirmLabel: 'Empty trash',
          onConfirm: async function () {
            const result = await Homebase.api.emptyTrash();
            Homebase.toast(result.purged + (result.purged === 1 ? ' card' : ' cards') + ' deleted for good.');
            await loadTrash();
          },
        });
      });
    }
  }

  function isTrashVisible() {
    const view = $('view-attic');
    return !!view && !view.hidden && mode === 'trash';
  }

  return { wire: wire, show: show, refreshTrashIfVisible: function () { if (isTrashVisible()) loadTrash(); } };
})();
