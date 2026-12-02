/* Server status (administrators only; enforced by the API): database size,
   card counts, uptime, and a check for newer commits on GitHub. */
window.Homebase = window.Homebase || {};

Homebase.status = (function () {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function plural(n, word) { return n.toLocaleString() + ' ' + word + (n === 1 ? '' : 's'); }

  function formatBytes(bytes) {
    const units = ['bytes', 'KB', 'MB', 'GB'];
    let i = 0;
    while (bytes >= 1024 && i < units.length - 1) { bytes /= 1024; i += 1; }
    return (i ? bytes.toFixed(1) : bytes) + ' ' + units[i];
  }

  function formatDuration(seconds) {
    if (seconds === null) return 'Not available';
    const days = Math.floor(seconds / 86400);
    const hours = Math.floor(seconds / 3600) % 24;
    const minutes = Math.floor(seconds / 60) % 60;
    if (days) return plural(days, 'day') + ', ' + plural(hours, 'hour');
    if (hours) return plural(hours, 'hour') + ', ' + plural(minutes, 'minute');
    return minutes ? plural(minutes, 'minute') : 'Less than a minute';
  }

  function section(title, rows) {
    const box = el('section', 'status-section');
    box.append(el('h3', '', title));
    const list = el('dl', 'status-list');
    for (const row of rows) {
      const line = el('div', 'status-row');
      line.append(el('dt', '', row[0]), el('dd', '', typeof row[1] === 'number' ? row[1].toLocaleString() : row[1]));
      list.append(line);
    }
    box.append(list);
    return box;
  }

  function statusLabel(key) {
    const match = (Homebase.state.workflows || []).find(function (w) { return w.status === key; });
    return match ? match.label : key;
  }

  function updateMessage(result) {
    if (result.state === 'disabled') return 'Update checks are turned off on this server (UPDATE_REPO is empty).';
    if (result.state === 'unknown') return 'This install doesn’t record which commit it runs, so it can’t be compared.';
    if (result.state === 'unpublished') return 'GitHub doesn’t have the installed commit, so it can’t be compared.';
    const extra = result.extra_commits
      ? ' This install also has ' + plural(result.extra_commits, 'commit') + ' that ' + result.branch + ' doesn’t.' : '';
    if (result.state === 'current') return 'Up to date with ' + result.branch + '.' + extra;
    return 'Update available: ' + plural(result.missing_commits, 'new commit') + ' on ' + result.branch + '.' + extra;
  }

  async function open() {
    const root = document.getElementById('modal-root');
    const previous = document.activeElement;
    root.innerHTML = '';
    const overlay = el('div', 'modal-overlay');
    const dialog = el('div', 'modal');
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-label', 'Server status');

    const message = el('p', 'activity-status', 'Loading…');
    message.setAttribute('aria-live', 'polite');
    const body = el('div');
    const result = el('p', 'status-result');
    result.setAttribute('aria-live', 'polite');
    const check = el('button', 'btn btn-primary', 'Check for updates');
    check.type = 'button';
    const close = el('button', 'btn', 'Close');
    close.type = 'button';
    const footer = el('div', 'form-actions');
    footer.append(check, close);
    dialog.append(el('h2', '', 'Server status'), message, body, result, footer);
    overlay.appendChild(dialog);
    root.appendChild(overlay);
    close.focus();

    function closeDialog() {
      document.removeEventListener('keydown', onKey);
      root.innerHTML = '';
      if (previous) previous.focus();
    }
    function onKey(event) { if (event.key === 'Escape') closeDialog(); }
    document.addEventListener('keydown', onKey);
    overlay.addEventListener('mousedown', function (event) { if (event.target === overlay) closeDialog(); });
    close.addEventListener('click', closeDialog);

    check.addEventListener('click', async function () {
      check.disabled = true;
      result.textContent = 'Checking GitHub…';
      try {
        const answer = await Homebase.api.checkUpdate();
        result.textContent = updateMessage(answer) + ' ';
        const url = answer.state === 'behind' ? answer.compare_url
          : (answer.state === 'current' ? null : answer.repo_url);
        if (url) {
          const link = el('a', '', answer.state === 'behind' ? 'See what’s new' : 'Open the repo');
          link.href = url;
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          result.append(link);
        }
      } catch (err) {
        result.textContent = err.message;
      } finally {
        check.disabled = false;
      }
    });

    try {
      const data = await Homebase.api.getStatus();
      const cards = data.cards;
      const version = data.commit
        ? data.commit.sha.slice(0, 7) + (data.commit.modified ? ' + uncommitted changes' : '') : 'Unknown';
      const active = Object.keys(cards.by_status).map(function (key) {
        return ['On the board: ' + statusLabel(key), cards.by_status[key]];
      });
      body.append(
        section('Server', [
          ['App running for', formatDuration(data.app_uptime_seconds)],
          ['Machine running for', formatDuration(data.host_uptime_seconds)],
          ['Database size', formatBytes(data.database_bytes)],
          ['Installed version', version],
        ]),
        section('Cards', [['Created, all time', cards.created]].concat(active, [
          ['Archived', cards.archived],
          ['In the trash', cards.trash],
          ['Deleted for good', cards.purged],
        ])),
        section('Everything else', [
          ['Epics', data.epics],
          ['Comments', data.comments],
          ['Active users', data.active_users],
        ])
      );
      message.hidden = true;
    } catch (err) {
      message.textContent = err.message;
    }
  }

  function wire() {
    const item = document.getElementById('menu-status');
    if (item && !item.dataset.wired) {
      item.dataset.wired = 'true';
      item.addEventListener('click', open);
    }
  }
  return { wire: wire, open: open };
})();
