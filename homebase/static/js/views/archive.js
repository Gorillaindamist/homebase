/* Archived, in the Attic (see attic.js): search and restore archived cards; admins can export and purge
   old ones. Loaded when the tab is opened (archived cards aren't part of
   GET /api/cards). */
window.Homebase = window.Homebase || {};

Homebase.archive = (function () {
  const PAGE = 50;
  let items = [];
  let epics = [];    // archived epics
  let total = 0;
  let query = '';
  let loading = 0;   // request counter, so a slow old search can't overwrite a newer one

  function $(id) { return document.getElementById(id); }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function day(ts) { return ts ? String(ts).slice(0, 10) : ''; }

  function isVisible() {
    const view = $('view-attic');
    return Boolean(view) && !view.hidden && !$('attic-archived').hidden;
  }

  function row(card) {
    const li = el('li', 'auto-item');
    Homebase.accentTop(li, card.category);
    const head = el('div', 'auto-head');
    const title = el('button', 'auto-title', card.title);
    title.type = 'button';
    title.title = 'Open task';
    head.append(title);
    // The whole row opens the card (the title stays the keyboard way in); its buttons do their own thing.
    li.classList.add('is-clickable');
    li.addEventListener('click', function (event) {
      if (event.target.closest('button') !== title && event.target.closest('button, a')) return;
      Homebase.modal.openEdit(card);
    });
    li.append(head);

    const meta = el('div', 'auto-meta');
    meta.append(el('span', '', 'Archived ' + day(card.archived_at)));
    if (card.category) meta.append(Homebase.categoryBadge(card.category));
    if (card.epic_id) meta.append(Homebase.epicBadge(card));
    if (card.owner_name) meta.append(el('span', '', 'Owner: ' + Homebase.personName(card.owner_id, card.owner_name)));
    meta.append(el('span', '', 'Created ' + day(card.created_at)));
    if (card.automation_source) {
      meta.append(el('span', 'badge auto-sev auto-sev-' + card.automation_severity, card.automation_severity));
    }
    if (card.comment_count > 0) meta.append(el('span', 'comment-count', '💬 ' + card.comment_count));
    li.append(meta);

    const actions = el('div', 'auto-actions');
    const restore = el('button', 'btn', 'Restore');
    restore.type = 'button';
    restore.addEventListener('click', async function () {
      try {
        await Homebase.api.restoreArchived(card.id);
        Homebase.toast('Task restored.');
        await Homebase.refresh();
        await load();
      } catch (error) {
        Homebase.toast(error.message, 'error');
      }
    });
    actions.append(restore);
    // Same rule as the card dialog: admins any card, everyone else cards they created.
    const user = Homebase.state.user;
    if (user && (user.role === 'admin' || card.created_by === user.id)) {
      const remove = el('button', 'btn btn-danger', 'Delete');
      remove.type = 'button';
      remove.addEventListener('click', function () {
        Homebase.confirm({
          title: 'Delete task',
          message: 'Move “' + card.title + '” to the trash?',
          confirmLabel: 'Delete',
          onConfirm: async function () {
            await Homebase.api.deleteCard(card.id);
            Homebase.toast('Task moved to the trash.');
            await load();
          },
        });
      });
      actions.append(remove);
    }
    li.append(actions);
    return li;
  }

  function epicRow(epic) {
    const li = el('li', 'auto-item');
    const head = el('div', 'auto-head');
    const mark = el('span', 'epic-mark cat-' + epic.color);
    mark.setAttribute('aria-hidden', 'true');
    head.append(mark, el('strong', '', epic.title));
    const meta = el('div', 'auto-meta');
    meta.append(el('span', '', 'Archived ' + day(epic.archived_at)),
      el('span', '', epic.card_count + (epic.card_count === 1 ? ' card' : ' cards')));
    if (epic.owner_name) meta.append(el('span', '', 'Owner: ' + Homebase.personName(epic.owner_id, epic.owner_name)));

    const actions = el('div', 'auto-actions');
    const restore = el('button', 'btn', 'Restore project');
    restore.type = 'button';
    restore.addEventListener('click', async function () {
      restore.disabled = true;
      try {
        const count = (await Homebase.api.restoreEpic(epic.id)).card_ids.length;
        Homebase.toast('Project restored' + (count ? ' with ' + count + (count === 1 ? ' task.' : ' tasks.') : '.'));
        await Homebase.refresh();   // reloads this tab too
      } catch (error) {
        Homebase.toast(error.message, 'error');
        restore.disabled = false;
      }
    });
    actions.append(restore);
    if (Homebase.state.user && Homebase.state.user.role === 'admin') {
      const remove = el('button', 'btn btn-danger', 'Delete');
      remove.type = 'button';
      remove.addEventListener('click', function () {
        Homebase.confirm({
          title: 'Delete project',
          message: 'Delete “' + epic.title + '”? ' + (epic.card_count
            ? 'Its tasks stay in the archive without a project.' : 'It has no tasks.'),
          confirmLabel: 'Delete',
          onConfirm: async function () {
            await Homebase.api.deleteEpic(epic.id);
            Homebase.toast('Project deleted.');
            await Homebase.refresh();
          },
        });
      });
      actions.append(remove);
    }
    li.append(head, meta, actions);
    return li;
  }

  function render() {
    const list = $('archive-list');
    if (!list) return;
    const shownEpics = epics.filter(function (e) { return e.title.toLowerCase().indexOf(query.toLowerCase()) >= 0; });
    $('archive-epics').hidden = !shownEpics.length;
    $('archive-epic-list').replaceChildren.apply($('archive-epic-list'), shownEpics.map(epicRow));
    list.innerHTML = '';
    for (const card of items) list.append(row(card));
    let summary;
    if (!total) summary = query ? 'No archived tasks match “' + query + '”.' : 'The archive is empty.';
    else summary = 'Showing ' + items.length + ' of ' + total + ' archived task' + (total === 1 ? '' : 's') +
      (query ? ' matching “' + query + '”' : '') + '.';
    $('archive-summary').textContent = summary;
    $('archive-more').hidden = items.length >= total;
  }

  async function load(more) {
    const ticket = ++loading;
    try {
      const [page, archivedEpics] = await Promise.all([
        Homebase.api.getArchive(query, PAGE, more ? items.length : 0),
        Homebase.api.getArchivedEpics(),
      ]);
      if (ticket !== loading) return;
      epics = archivedEpics;
      items = more ? items.concat(page.items) : page.items;
      total = page.total;
      render();
    } catch (error) {
      if (ticket === loading) Homebase.toast(error.message, 'error');
    }
  }

  function refreshIfVisible() {
    if (isVisible()) load();
  }

  // ---- purge (admins) ----------------------------------------------------

  function download(name) {
    const link = document.createElement('a');
    link.href = '/api/archive/exports/' + encodeURIComponent(name);
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
  }

  async function loadExports() {
    const list = $('purge-exports');
    list.innerHTML = '';
    try {
      const exports = await Homebase.api.getExports();
      if (!exports.length) {
        list.append(el('li', 'auto-empty', 'None yet.'));
        return;
      }
      for (const entry of exports) {
        const li = el('li');
        const link = el('a', '', entry.name);
        link.href = '/api/archive/exports/' + encodeURIComponent(entry.name);
        link.download = entry.name;
        li.append(link, el('span', 'auto-empty', ' · ' + Math.max(1, Math.round(entry.bytes / 1024)) + ' KB'));
        list.append(li);
      }
    } catch (error) {
      list.append(el('li', 'auto-empty', 'Could not list exports: ' + error.message));
    }
  }

  function defaultCutoff() {
    const d = new Date();
    d.setMonth(d.getMonth() - 6);
    const pad = function (v) { return String(v).padStart(2, '0'); };
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  }

  function wirePurge() {
    const box = $('archive-purge');
    if (!box || box.dataset.wired === 'true') return;
    box.dataset.wired = 'true';
    box.hidden = false;
    const before = $('purge-before');
    const status = $('purge-status');
    const run = $('purge-run');
    before.value = defaultCutoff();
    let checked = null;

    before.addEventListener('change', function () { run.disabled = true; checked = null; status.textContent = ''; });
    box.addEventListener('toggle', function () { if (box.open) loadExports(); });

    $('purge-check').addEventListener('click', async function () {
      if (!before.value) { status.textContent = 'Pick a date first.'; return; }
      try {
        const preview = await Homebase.api.purgePreview(before.value);
        checked = preview;
        run.disabled = preview.count === 0;
        status.textContent = preview.count === 0
          ? 'No archived tasks were archived before ' + preview.before + '.'
          : preview.count + ' archived task' + (preview.count === 1 ? '' : 's') +
            ' archived before ' + preview.before + ' would be exported and deleted.';
      } catch (error) {
        status.textContent = error.message;
      }
    });

    run.addEventListener('click', function () {
      if (!checked || !checked.count) return;
      Homebase.confirm({
        title: 'Purge ' + checked.count + ' archived task' + (checked.count === 1 ? '' : 's') + '?',
        message: 'They are saved to a JSON and CSV export first (downloaded to you and kept on the server), ' +
          'then deleted for good with their comments. This can’t be undone in the app.',
        confirmLabel: 'Export and purge',
        onConfirm: async function () {
          const result = await Homebase.api.purgeArchive(checked.before);
          run.disabled = true;
          checked = null;
          status.textContent = 'Purged ' + result.purged + ' card' + (result.purged === 1 ? '' : 's') +
            (result.files.length ? '. Export: ' + result.files.join(', ') : '.');
          result.files.forEach(download);
          await loadExports();
          await load();
        },
      });
    });
  }

  function wire() {
    const search = $('archive-search');
    if (search && search.dataset.wired !== 'true') {
      search.dataset.wired = 'true';
      let debounce = null;
      search.addEventListener('input', function () {
        clearTimeout(debounce);
        debounce = setTimeout(function () { query = search.value.trim(); load(); }, 200);
      });
      $('archive-more').addEventListener('click', function () { load(true); });
    }
    if (Homebase.state.user && Homebase.state.user.role === 'admin') wirePurge();
  }

  return { wire: wire, load: load, refreshIfVisible: refreshIfVisible };
})();
