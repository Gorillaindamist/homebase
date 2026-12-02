/* Server status (administrators only; enforced by the API): database size,
   card counts, uptime, a check for newer commits on GitHub, Update now, Restart app, and the HTTPS certificate. */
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

  function saveFile(name, text) {
    const link = el('a');
    link.href = URL.createObjectURL(new Blob([text], { type: 'application/x-pem-file' }));
    link.download = name;
    link.click();
    setTimeout(function () { URL.revokeObjectURL(link.href); }, 1000);
  }

  function filePicker(id, label, hint) {
    const field = el('div', 'form-field');
    const name = el('label', '', label);
    name.htmlFor = id;
    const input = el('input');
    input.type = 'file';
    input.id = id;
    input.accept = '.pem,.crt,.cer,.key,.txt';
    field.append(name, input);
    if (hint) field.append(el('span', 'status-note', hint));
    return { field: field, text: async function () { return input.files[0] ? input.files[0].text() : ''; } };
  }

  // The certificate in use, its download for AIs, and the owner's own one.
  // https: see certificates.describe().
  function certificateSection(https) {
    const box = el('section', 'status-section');
    function button(label, action) {
      const node = el('button', 'btn btn-small', label);
      node.type = 'button';
      node.addEventListener('click', action);
      return node;
    }

    function draw() {
      box.innerHTML = '';
      const days = (new Date(https.expires) - new Date()) / 86400000;
      box.append(section('HTTPS certificate', [
        ['In use', https.own ? 'Your own' : 'Self-signed'],
        ['Expires', https.expires + (days < 30 ? ' (soon!)' : '')],
      ]), el('p', 'status-note status-fingerprint', 'SHA-256: ' + https.fingerprint));
      if (days < 30) {
        box.append(el('p', 'status-note status-warning', https.own
          ? 'Install a renewed certificate before it expires.'
          : 'Restart the app to renew it. Browsers will warn again, and AIs need the new file.'));
      }
      if (https.restart_needed) {
        box.append(el('p', 'status-note status-warning',
          'The certificate was changed. Restart the app to use it, then reload this page. ' +
          'Your browser may ask you to accept the new certificate.'));
      }

      const error = el('p', 'category-error');
      error.setAttribute('role', 'alert');
      function guarded(action) {
        return async function () {
          error.textContent = '';
          try { await action(); } catch (err) { error.textContent = err.message; }
        };
      }

      const form = el('div');
      form.id = 'own-certificate';
      form.hidden = true;
      const certificate = filePicker('own-crt', 'Certificate', 'PEM (Base-64), followed by any intermediate certificates.');
      const key = filePicker('own-key', 'Private key', 'Leave empty if you used the signing request.');
      const ca = filePicker('own-ca', 'CA certificate (optional)', 'Offered as a download for AIs and scripts to trust.');
      const install = button('Install', guarded(async function () {
        install.disabled = true;
        try {
          https = await Homebase.api.installCertificate({
            certificate: await certificate.text(), key: await key.text(), ca: await ca.text(),
          });
          draw();
        } finally { install.disabled = false; }
      }));
      install.className = 'btn btn-primary';
      form.append(
        el('p', 'status-note', 'Have your CA sign a request made here (the private key never leaves the server), ' +
          'or choose a certificate and key you already have.'),
        button(https.request_waiting ? 'Download signing request again' : 'Download signing request',
          guarded(async function () {
            saveFile('homebase.csr', (await Homebase.api.requestCertificate()).csr);
          })),
        certificate.field, key.field, ca.field, install);

      const actions = el('div', 'status-buttons');
      if (https.can_download) {
        const link = el('a', 'btn btn-small', https.own ? 'Download CA certificate' : 'Download certificate');
        link.href = '/api/status/certificate';
        link.download = '';
        actions.append(link);
      }
      const toggle = button(https.own_installed ? 'Replace your certificate' : 'Use your own certificate', function () {
        form.hidden = !form.hidden;
        toggle.setAttribute('aria-expanded', String(!form.hidden));
      });
      toggle.setAttribute('aria-controls', form.id);
      toggle.setAttribute('aria-expanded', 'false');
      actions.append(toggle);
      if (https.own_installed) {
        actions.append(button('Use the self-signed one', function () {
          Homebase.confirm({
            title: 'Use the self-signed certificate?',
            message: 'Your own certificate and its key are deleted from this server. ' +
              'This takes effect when the app restarts.',
            confirmLabel: 'Delete and switch',
            onConfirm: async function () { https = await Homebase.api.removeCertificate(); draw(); },
          });
        }));
      }
      if (https.can_download) {
        box.append(el('p', 'status-note', 'AIs and scripts need the downloaded file to connect. Save it on the machine ' +
          'that runs them, then set CURL_CA_BUNDLE (curl) or SSL_CERT_FILE (Python) to its path. It isn’t secret.'));
      }
      box.append(actions, form, error);
    }
    draw();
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

  const UPDATE_PROBLEMS = ['failed', 'rolled_back', 'rollback_failed'];

  function progressMessage(update) {
    if (update.state === 'requested') return 'Update requested. Waiting for the server to start it…';
    if (update.state === 'running') return 'Updating: ' + (update.step || 'starting') + '…';
    if (update.state === 'not_responding') return 'The update helper on the server isn’t responding.';
    return update.message || '';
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
    const update = el('button', 'btn btn-primary', 'Update now');
    update.type = 'button';
    update.hidden = true;
    const restart = el('button', 'btn', 'Restart app');
    restart.type = 'button';
    restart.hidden = true;
    let instance = null;     // which run of the app this dialog was opened on
    footer.append(update, check, restart, close);
    dialog.append(el('h2', '', 'Server status'), message, body, result, footer);
    overlay.appendChild(dialog);
    root.appendChild(overlay);
    close.focus();

    let closed = false;
    function closeDialog() {
      closed = true;
      document.removeEventListener('keydown', onKey);
      root.innerHTML = '';
      if (previous) previous.focus();
    }
    function onKey(event) { if (event.key === 'Escape') closeDialog(); }
    document.addEventListener('keydown', onKey);
    overlay.addEventListener('mousedown', function (event) { if (event.target === overlay) closeDialog(); });
    close.addEventListener('click', closeDialog);

    // Follow a running update until it ends. The board restarts on the way, so
    // failed requests are expected.
    let following = false;
    async function follow(progress) {
      if (following) return;
      following = true;
      check.disabled = true;
      restart.disabled = true;
      update.hidden = true;
      while (!closed) {
        if (progress) {
          result.textContent = progressMessage(progress);
          if (progress.state === 'succeeded') {
            result.textContent = 'Updated. Reloading…';
            setTimeout(function () { window.location.reload(); }, 1500);
            return;
          }
          if (progress.state !== 'requested' && progress.state !== 'running') break;
        } else {
          result.textContent = 'Homebase is restarting. Reconnecting…';
        }
        await new Promise(function (resolve) { setTimeout(resolve, 2000); });
        try { progress = await Homebase.api.getUpdate(); } catch (_err) { progress = null; }
      }
      following = false;
      check.disabled = false;
      restart.disabled = false;
    }

    // Wait until a new run of the app answers, then reload.
    async function waitForRestart() {
      const started = Date.now();
      check.disabled = true;
      restart.disabled = true;
      update.hidden = true;
      result.textContent = 'Restarting Homebase…';
      while (!closed) {
        await new Promise(function (resolve) { setTimeout(resolve, 2000); });
        try {
          const now = await Homebase.api.getStatus();
          if (now.app_instance !== instance) {
            result.textContent = 'Restarted. Reloading…';
            setTimeout(function () { window.location.reload(); }, 1000);
            return;
          }
        } catch (_err) { /* expected while it's down */ }
        if (Date.now() - started > 60000) {
          result.textContent = 'Homebase hasn’t restarted yet. Still trying; if this goes on, reload the page ' +
            '(a changed HTTPS certificate may need accepting) or check the server.';
        }
      }
    }

    restart.addEventListener('click', function () {
      Homebase.confirm({
        title: 'Restart Homebase',
        message: 'Restart the app now? The board will be unavailable for a few seconds for everyone. The server itself keeps running.',
        confirmLabel: 'Restart app',
        onConfirm: async function () {
          await Homebase.api.restartApp();
          waitForRestart();   // not awaited, so the confirm box can close
        },
      });
    });

    update.addEventListener('click', function () {
      Homebase.confirm({
        title: 'Update Homebase',
        message: 'Install the latest version now? The database is backed up first. The board will be briefly unavailable for everyone.',
        confirmLabel: 'Update now',
        onConfirm: async function () {
          const progress = await Homebase.api.startUpdate();
          follow(progress);   // not awaited, so the confirm box can close
        },
      });
    });

    check.addEventListener('click', async function () {
      check.disabled = true;
      update.hidden = true;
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
        if (answer.state === 'behind') {
          const ready = await Homebase.api.getUpdate();
          if (ready.state === 'requested' || ready.state === 'running') { follow(ready); return; }
          update.hidden = ready.state === 'off' || ready.state === 'no_helper';
        }
      } catch (err) {
        result.textContent = err.message;
      } finally {
        check.disabled = following;
      }
    });

    try {
      const data = await Homebase.api.getStatus();
      const cards = data.cards;
      instance = data.app_instance;
      restart.hidden = !data.can_restart;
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
      if (data.https) body.append(certificateSection(data.https));
      message.hidden = true;
      const last = await Homebase.api.getUpdate();
      if (last.state === 'requested' || last.state === 'running') follow(last);
      else if (UPDATE_PROBLEMS.indexOf(last.state) >= 0 && !result.textContent) {
        result.textContent = 'Last update: ' + progressMessage(last);
      }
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
