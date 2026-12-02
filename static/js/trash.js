/* Trash (admins): cards deleted by anyone wait here, with their comments,
   until an admin restores them or deletes them for good. */
window.Homebase = window.Homebase || {};

Homebase.trash = (function () {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function when(ts) {
    const date = new Date(ts);
    if (isNaN(date)) return ts || '';
    return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }

  async function open() {
    const root = document.getElementById('modal-root');
    const previous = document.activeElement;
    root.innerHTML = '';
    const overlay = el('div', 'modal-overlay');
    const dialog = el('div', 'modal modal-wide');
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-label', 'Trash');

    const header = el('div', 'activity-header');
    header.append(el('h2', '', 'Trash'));
    const empty = el('button', 'btn btn-small btn-danger', 'Empty trash');
    empty.type = 'button';
    header.append(empty);
    const intro = el('p', 'trash-intro',
      'Deleted cards stay here, with their comments, until you restore them or delete them for good. ' +
      'Deleting for good can’t be undone in the app; the card and its comments are kept in the activity log.');
    const status = el('p', 'activity-status');
    status.setAttribute('aria-live', 'polite');
    const list = el('ul', 'category-list trash-list');
    const close = el('button', 'btn', 'Close');
    close.type = 'button';
    const footer = el('div', 'form-actions');
    footer.append(close);
    dialog.append(header, intro, status, list, footer);
    overlay.appendChild(dialog);
    root.appendChild(overlay);

    function closeDialog() {
      document.removeEventListener('keydown', onKey);
      root.innerHTML = '';
      if (previous) previous.focus();
    }
    function onKey(event) { if (event.key === 'Escape') closeDialog(); }
    document.addEventListener('keydown', onKey);
    overlay.addEventListener('mousedown', function (event) { if (event.target === overlay) closeDialog(); });
    close.addEventListener('click', closeDialog);

    function action(label, className, handler) {
      const b = el('button', 'btn btn-small' + (className ? ' ' + className : ''), label);
      b.type = 'button';
      b.addEventListener('click', async function () {
        b.disabled = true;
        try { await handler(); } catch (err) { Homebase.toast(err.message, 'error'); b.disabled = false; }
      });
      return b;
    }

    async function load() {
      status.textContent = 'Loading…';
      let cards;
      try { cards = await Homebase.api.getTrash(); } catch (err) { status.textContent = err.message; return; }
      list.innerHTML = '';
      empty.disabled = !cards.length;
      status.textContent = cards.length ? '' : 'The trash is empty.';
      status.hidden = !cards.length ? false : true;
      for (const card of cards) {
        const item = el('li', 'category-item user-item');
        const info = el('div', 'user-info');
        info.append(el('span', 'category-name', card.title));
        const parts = ['Deleted by ' + (card.deleted_by_name || 'unknown') + ', ' + when(card.deleted_at)];
        if (card.comment_count) parts.push(card.comment_count + (card.comment_count === 1 ? ' comment' : ' comments'));
        if (card.epic_title) parts.push('Epic: ' + card.epic_title);
        info.append(el('span', 'user-details', parts.join(' · ')));
        const actions = el('span', 'category-actions');
        actions.append(
          action('Restore', '', async function () {
            await Homebase.api.restoreCard(card.id);
            Homebase.toast('Card restored.');
            await Homebase.refresh();
            await load();
          }),
          action('Delete forever', 'btn-danger', function () {
            Homebase.confirm({
              title: 'Delete forever?',
              message: '“' + card.title + '” and its comments will be removed for good.',
              confirmLabel: 'Delete forever',
              onConfirm: async function () {
                await Homebase.api.purgeCard(card.id);
                Homebase.toast('Card deleted for good.');
                await load();
              },
            });
          })
        );
        item.append(info, actions);
        list.appendChild(item);
      }
    }

    empty.addEventListener('click', function () {
      Homebase.confirm({
        title: 'Empty the trash?',
        message: 'Every card in the trash, and its comments, will be removed for good.',
        confirmLabel: 'Empty trash',
        onConfirm: async function () {
          const result = await Homebase.api.emptyTrash();
          Homebase.toast(result.purged + (result.purged === 1 ? ' card' : ' cards') + ' deleted for good.');
          await load();
        },
      });
    });

    await load();
    close.focus();
  }

  function wire() {
    const item = document.getElementById('menu-trash');
    if (item && !item.dataset.wired) {
      item.dataset.wired = 'true';
      item.addEventListener('click', open);
    }
  }
  return { wire: wire, open: open };
})();
