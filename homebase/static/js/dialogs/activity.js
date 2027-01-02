/* Activity log viewer (administrators only; enforced by the API). */
window.Homebase = window.Homebase || {};
Homebase.activity = (function () {
  const ACTIONS = {
    'card.create': 'Created task',
    'card.update': 'Edited task',
    'card.move': 'Moved task',
    'card.delete': 'Deleted task',
    'category.create': 'Created category',
    'category.rename': 'Renamed category',
    'category.delete': 'Deleted category',
    'category.recolor': 'Recolored category',
    'apikey.reset': 'Reset API key for',
    'apikey.remove': 'Removed API keys of',
    'apikey.create': 'Created API key',
    'apikey.update': 'Changed API key',
    'apikey.revoke': 'Revoked API key',
    'user.create': 'Created user',
    'user.update': 'Edited user',
    'card.restore': 'Restored task',
    'card.purge': 'Deleted task forever',
    'card.revert': 'Reverted task',
    'comment.create': 'Commented on',
    'comment.delete': 'Deleted a comment on',
    'epic.create': 'Created project',
    'epic.update': 'Edited project',
    'epic.delete': 'Deleted project',
    'epic.archive': 'Archived project',
    'epic.unarchive': 'Restored project',
    'integration.create': 'Connected',
    'integration.update': 'Changed the connection to',
    'integration.delete': 'Removed the connection to',
    'assistant.server.save': 'Set up the AI',
    'assistant.server.default': 'Made the default AI',
    'assistant.server.delete': 'Removed the AI',
    'app.restart': 'Restarted Homebase',
    'https.request': 'Made a certificate signing request',
    'collection.create': 'Made a photo folder',
    'collection.update': 'Changed a photo folder',
    'collection.delete': 'Deleted a photo folder',
    'collection.limit': 'Set the photo limit (GB)',
    'photo.upload': 'Added a photo',
    'photo.delete': 'Deleted a photo',
    'https.install': 'Installed an HTTPS certificate:',
    'https.remove': 'Went back to the self-signed HTTPS certificate',
    'https.ca': 'Made Homebase’s own CA for phones to trust:',
    'https.ca_remove': 'Deleted Homebase’s own CA',
    'update.request': 'Requested a Homebase update',
    'update.finish': 'Homebase update finished:',
    'push.device_add': 'Turned on phone notifications:',
    'push.device_remove': 'Phone notifications stopped:',
  };
  const FIELD_LABELS = {
    owner_name: 'owner', start_date: 'start', due_date: 'due', epic_title: 'project', epic_archived_at: 'project archived',
  };
  // Shown elsewhere or redundant with another field.
  const HIDDEN_FIELDS = { owner_id: true, epic_id: true };
  const MAX_VALUE = 80;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function statusLabel(value) {
    const columns = (Homebase.state && Homebase.state.workflows) || [];
    const match = columns.find(function (c) { return c.status === value; });
    return match ? match.label : value;
  }

  function show(field, value) {
    if (value === null || value === undefined || value === '') return '(none)';
    if (field === 'status') value = statusLabel(value);
    if (field === 'active') value = value ? 'yes' : 'no';
    const text = String(value);
    return text.length > MAX_VALUE ? text.slice(0, MAX_VALUE - 1) + '…' : text;
  }

  function formatTime(ts) {
    const date = new Date(ts);
    if (isNaN(date)) return ts || '';
    return date.toLocaleString(undefined, {
      month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
    });
  }

  function changeLines(entry) {
    const changes = entry.changes || {};
    const fields = Object.keys(changes).filter(function (f) { return !HIDDEN_FIELDS[f]; });
    // Position only matters for a reorder within the same column.
    const statusChanged = 'status' in changes;
    return fields
      .filter(function (f) {
        if (f === 'position') return !statusChanged && entry.action === 'card.move';
        // On create, list only the fields that were actually set.
        if (entry.action === 'card.create') {
          const value = changes[f][1];
          return f !== 'title' && f !== 'status' && value !== null && value !== '' && f !== 'position';
        }
        return true;
      })
      .map(function (f) {
        const name = FIELD_LABELS[f] || f;
        const [before, after] = changes[f];
        if (entry.action === 'card.create') return { name: name, after: show(f, after) };
        if (f === 'position') return { name: name, before: String(before + 1), after: String(after + 1) };
        return { name: name, before: show(f, before), after: show(f, after), full: [before, after] };
      });
  }

  function subject(entry) {
    if (entry.action.indexOf('epic.') === 0) return (entry.title || '(untitled)') + (entry.epic_id ? '  #' + entry.epic_id : '');
    if (entry.action.indexOf('card.') === 0 || entry.action.indexOf('comment.') === 0) {
      return (entry.title || '(untitled)') + (entry.card_id ? '  #' + entry.card_id : '');
    }
    if (entry.action === 'category.rename') return (entry.changes && entry.changes.name) ? entry.changes.name[1] : '';
    if (entry.action === 'category.recolor') return entry.name || '';
    if (entry.action === 'apikey.reset') {
      return (entry.target_user || '') + '  (new ' + (entry.new_prefix || '') + '…' +
        ((entry.revoked_prefixes || []).length ? ', replaced ' + entry.revoked_prefixes.join(', ') + '…' : '') + ')';
    }
    if (['apikey.create', 'apikey.update', 'apikey.revoke'].indexOf(entry.action) >= 0) {
      return entry.name + ' of ' + entry.target_user + '  (' + entry.prefix + '…' +
        (entry.permissions ? ', can: ' + entry.permissions.split(',').join(', ') : '') + ')';
    }
    if (entry.action.indexOf('user.') === 0) {
      return (entry.target_user || '') + (entry.password_changed ? '  (new password)' : '');
    }
    if (entry.action === 'apikey.remove') {
      return (entry.target_user || '') + '  (' + (entry.revoked_prefixes || []).join('…, ') + '…)';
    }
    if (entry.action === 'update.finish') return entry.message || entry.name || '';
    return entry.name || '';
  }

  // Undo buttons: Revert for card edits, Restore for deleted cards.
  function undoButton(entry, onDone) {
    const editable = ['card.update', 'card.move', 'card.revert'].indexOf(entry.action) >= 0 &&
      entry.changes && Object.keys(entry.changes).length;
    const restorable = entry.action === 'card.delete';
    if (!entry.card_id || (!editable && !restorable)) return null;
    const btn = el('button', 'btn btn-small activity-undo', restorable ? 'Restore' : 'Revert');
    btn.type = 'button';
    btn.title = restorable ? 'Take this task out of the trash'
      : 'Put back the old values from this change (fields edited again since are left alone)';
    btn.addEventListener('click', async function () {
      btn.disabled = true;
      try {
        if (restorable) {
          await Homebase.api.restoreCard(entry.card_id);
          Homebase.toast('Task restored.');
        } else {
          const result = await Homebase.api.revertCard(entry.card_id, entry.changes);
          Homebase.toast(result.skipped && result.skipped.length
            ? 'Reverted. Left alone (changed again since): ' + result.skipped.join(', ') + '.'
            : 'Change reverted.');
        }
        await Homebase.refresh();
        onDone();
      } catch (err) {
        Homebase.toast(err.message, 'error');
        btn.disabled = false;
      }
    });
    return btn;
  }

  function renderEntry(entry, onDone) {
    const row = el('li', 'activity-item');
    const head = el('div', 'activity-head');
    const time = el('time', 'activity-time', formatTime(entry.ts));
    time.dateTime = entry.ts || '';
    time.title = entry.ts ? new Date(entry.ts).toString() : '';
    const who = el('span', 'activity-user', entry.user || 'unknown');
    const via = entry.via || '';
    const badge = el('span', 'activity-via ' + (via.indexOf('api-key:') === 0 ? 'is-api' : 'is-browser'),
      via.indexOf('api-key:') === 0 ? 'API · ' + via.slice(8) : 'Browser');
    head.append(time, who, badge);

    const what = el('div', 'activity-what');
    what.append(el('span', 'activity-action', ACTIONS[entry.action] || entry.action), ' ');
    what.append(el('span', 'activity-subject', subject(entry)));

    row.append(head, what);
    const undo = undoButton(entry, onDone || function () {});
    if (undo) head.appendChild(undo);
    const lines = changeLines(entry);
    if (lines.length) {
      const list = el('ul', 'activity-changes');
      for (const line of lines) {
        const item = el('li');
        item.append(el('span', 'activity-field', line.name + ': '));
        if (line.before !== undefined) {
          item.append(el('span', 'activity-old', line.before), ' → ');
        }
        item.append(el('span', 'activity-new', line.after));
        if (line.full) {
          const full = line.full.map(function (v) { return (v === null || v === undefined || v === '') ? '(none)' : String(v); });
          item.title = line.name + ':\n' + full[0] + '\n→\n' + full[1];
        }
        list.appendChild(item);
      }
      row.appendChild(list);
    }
    return row;
  }

  async function open() {
    const { dialog, close: closeDialog } = Homebase.openDialog({ label: 'Activity log', wide: true });

    const header = el('div', 'activity-header');
    header.append(el('h2', '', 'Activity log'));
    const refresh = el('button', 'btn btn-small', 'Refresh');
    refresh.type = 'button';
    header.appendChild(refresh);

    const filters = el('div', 'activity-filters');
    const userFilter = el('select', 'owner-filter');
    userFilter.setAttribute('aria-label', 'Filter by user');
    const search = el('input', 'search-input');
    search.type = 'search';
    search.placeholder = 'Search titles and changes';
    search.setAttribute('aria-label', 'Search activity');
    search.autocomplete = 'off';
    filters.append(userFilter, search);

    const status = el('p', 'activity-status');
    status.setAttribute('aria-live', 'polite');
    const list = el('ol', 'activity-list');
    const close = el('button', 'btn', 'Close');
    close.type = 'button';

    const footer = el('div', 'form-actions');
    footer.append(close);
    dialog.append(header, filters, status, list, footer);

    let entries = [];

    close.addEventListener('click', closeDialog);

    function fillUsers() {
      const chosen = userFilter.value;
      const names = Array.from(new Set(entries.map(function (e) { return e.user || 'unknown'; }))).sort();
      userFilter.innerHTML = '';
      const all = el('option', '', 'All users');
      all.value = '';
      userFilter.appendChild(all);
      for (const name of names) {
        const opt = el('option', '', name);
        opt.value = name;
        userFilter.appendChild(opt);
      }
      userFilter.value = names.indexOf(chosen) >= 0 ? chosen : '';
    }

    function render() {
      const who = userFilter.value;
      const term = search.value.trim().toLowerCase();
      const shown = entries.filter(function (e) {
        if (who && (e.user || 'unknown') !== who) return false;
        if (!term) return true;
        return JSON.stringify([e.title, e.name, e.target_user, e.changes, ACTIONS[e.action]]).toLowerCase().indexOf(term) >= 0;
      });
      list.innerHTML = '';
      for (const entry of shown) list.appendChild(renderEntry(entry, load));
      if (!entries.length) status.textContent = 'No activity recorded yet.';
      else if (!shown.length) status.textContent = 'No activity matches these filters.';
      else status.textContent = 'Showing ' + shown.length + ' of the ' + entries.length + ' most recent changes.';
    }

    async function load() {
      refresh.disabled = true;
      status.textContent = 'Loading…';
      try {
        entries = await Homebase.api.request('GET', '/api/activity?limit=500');
        fillUsers();
        render();
      } catch (err) {
        status.textContent = err.message;
      } finally {
        refresh.disabled = false;
      }
    }

    refresh.addEventListener('click', load);
    userFilter.addEventListener('change', render);
    search.addEventListener('input', render);
    await load();
    if (dialog.isConnected) Homebase.focusField(dialog, search);
  }

  function wire() {
    const item = document.getElementById('menu-activity');
    if (item && !item.dataset.wired) {
      item.dataset.wired = 'true';
      item.addEventListener('click', open);
    }
  }
  return { wire: wire, open: open };
})();
