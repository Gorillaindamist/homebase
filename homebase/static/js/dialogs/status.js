/* Server status (administrators only; enforced by the API): version, database size,
   uptime, phone notifications and backups, card counts, a check for newer commits on GitHub, Update now, Restart app, and the HTTPS certificate. */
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

  // Uptime for a tile: "4d 12h", "3h 5m", "40s".
  function formatShort(seconds) {
    if (seconds === null || seconds === undefined) return 'Not available';
    const days = Math.floor(seconds / 86400);
    const hours = Math.floor(seconds / 3600) % 24;
    const minutes = Math.floor(seconds / 60) % 60;
    if (days) return days + 'd ' + hours + 'h';
    if (hours) return hours + 'h ' + minutes + 'm';
    return minutes ? minutes + 'm' : seconds + 's';
  }

  // "Today, 3:15 AM", "Yesterday, 3:15 AM" or "Mar 4, 3:15 AM".
  function formatWhen(iso) {
    const when = iso ? new Date(iso) : null;
    if (!when || isNaN(when)) return 'Never';
    const time = when.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    const day = new Date(when); day.setHours(0, 0, 0, 0);
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const ago = Math.round((today - day) / 86400000);
    if (ago === 0) return 'Today, ' + time;
    if (ago === 1) return 'Yesterday, ' + time;
    const date = when.toLocaleDateString([], {
      month: 'short', day: 'numeric',
      year: when.getFullYear() === today.getFullYear() ? undefined : 'numeric',
    });
    return date + ', ' + time;
  }

  // The summary blocks at the top: [label, value, small line under it (optional)].
  function tiles(items) {
    const grid = el('div', 'status-tiles');
    for (const item of items) {
      const tile = el('div', 'status-tile');
      tile.append(el('span', 'status-tile-label', item[0]), el('strong', 'status-tile-value', item[1]));
      if (item[2]) tile.append(el('span', 'status-tile-sub', item[2]));
      grid.append(tile);
    }
    return grid;
  }

  // Rows are [label, value, hover text (optional)].
  function section(title, rows) {
    const box = el('section', 'status-section');
    box.append(el('h3', '', title));
    const list = el('dl', 'status-list');
    for (const row of rows) {
      const line = el('div', 'status-row');
      const value = el('dd', '', typeof row[1] === 'number' ? row[1].toLocaleString() : row[1]);
      if (row[2]) value.title = row[2];
      line.append(el('dt', '', row[0]), value);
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
      box.append(section('HTTPS certificate', [
        ['In use', https.own ? 'Your own' : https.ca ? 'Signed by Homebase’s CA' : 'Self-signed'],
        ['Expires', https.expires + (https.expires_soon ? ' (soon!)' : '')],
      ]), el('p', 'status-note status-fingerprint', 'SHA-256: ' + https.fingerprint));
      if (https.expires_soon) {
        box.append(el('p', 'status-note status-warning', https.own
          ? 'Install a renewed certificate before it expires.'
          : https.ca ? 'Restart the app to renew it. Phones and AIs that trust Homebase’s CA keep working.'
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
        const link = el('a', 'btn btn-small', https.own || https.ca ? 'Download CA certificate' : 'Download certificate');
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
      if (!https.own_installed) box.append(caPart(guarded));
      if (https.can_download) {
        box.append(el('p', 'status-note', 'AIs and scripts need the downloaded file to connect. Save it on the machine ' +
          'that runs them, then set CURL_CA_BUNDLE (curl) or SSL_CERT_FILE (Python) to its path. It isn’t secret.'));
      }
      box.append(actions, form, error);
    }
    // Homebase's own CA: what lets phones trust the board (and get notifications).
    function caPart(guarded) {
      const part = el('div', 'status-ca');
      part.append(el('h4', '', 'Phones'));
      if (!https.ca_made) {
        part.append(el('p', 'status-note', 'Phones only trust a certificate signed by a certificate authority ' +
          'they have installed, and phone notifications need that. Homebase can be its own: it makes a CA that ' +
          'can vouch only for this server’s addresses (HTTPS_HOSTS), signs its certificate with it at every ' +
          'start, and keeps using it for renewals, so each phone installs it once.'),
        button('Make a certificate phones can trust', guarded(async function () {
          https = await Homebase.api.makeCa();
          draw();
        })));
        return part;
      }
      if (!https.ca) {
        part.append(el('p', 'status-note',
          'Homebase’s CA is ready. Restart the app to start using it, then come back here to install it ' +
          'and get the link for everyone else.'));
      } else {
        const link = location.origin + '/homebase-ca.cer';
        const download = el('a', 'btn btn-small', 'Download for this device');
        download.href = '/homebase-ca.cer';
        download.download = '';
        const copy = button('Copy link', async function () {
          try {
            await navigator.clipboard.writeText(link);
            Homebase.toast('Link copied');
          } catch (_err) {
            Homebase.toast('Copy it from the box instead', 'error');
          }
        });
        const shown = el('input', 'status-link');
        shown.type = 'text';
        shown.readOnly = true;
        shown.value = link;
        shown.setAttribute('aria-label', 'Link to Homebase’s CA');
        shown.addEventListener('focus', function () { shown.select(); });
        const mine = el('div', 'status-buttons');
        mine.append(download);
        const theirs = el('div', 'status-buttons');
        theirs.append(shown, copy);
        const steps = el('ol', 'status-note');
        [
          'Open the link in Safari and allow the download.',
          'Settings → General → VPN & Device Management: install the Homebase CA profile.',
          'Settings → General → About → Certificate Trust Settings: turn on full trust for it.',
        ].forEach(function (text) { steps.append(el('li', '', text)); });
        function lead(label, text) {
          const note = el('p', 'status-note');
          note.append(el('strong', '', label), ' ' + text);
          return note;
        }
        part.append(
          el('p', 'status-note', 'Phones and computers that install Homebase’s CA trust this board without ' +
            'warnings, and phones can get notifications.'),
          lead('This device:', 'download it and install it.'),
          mine,
          lead('Everyone else:', 'send them this link. It opens without signing in.'),
          theirs,
          lead('On an iPhone,', 'the steps are:'),
          steps,
          el('p', 'status-note', 'Before turning on trust, check that the profile’s SHA-256 matches this one, ' +
            'so nobody can swap it on the way:'),
          el('p', 'status-note status-fingerprint', 'CA SHA-256: ' + https.ca_fingerprint));
      }
      const actions = el('div', 'status-buttons');
      actions.append(button('Stop using Homebase’s CA', function () {
        Homebase.confirm({
          title: 'Stop using Homebase’s CA?',
          message: 'Its key is deleted, and after a restart the board goes back to a self-signed certificate. ' +
            'Phones stop trusting the board, so phone notifications stop, and making a CA again means ' +
            'installing it on every phone again.',
          confirmLabel: 'Delete the CA',
          onConfirm: async function () { https = await Homebase.api.removeCa(); draw(); },
        });
      }));
      part.append(actions);
      return part;
    }

    draw();
    return box;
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
    let closed = false;
    const { dialog, close: closeDialog } = Homebase.openDialog({
      label: 'Server status',
      onClose: function () { closed = true; },
    });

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
    footer.append(check, restart, close, update);
    dialog.append(el('h2', '', 'Server status'), message, body, result, footer);
    close.focus();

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
      const services = data.services;
      const commit = data.commit
        ? data.commit.sha.slice(0, 7) + (data.commit.modified ? ' + uncommitted changes' : '') : '';
      body.append(
        tiles([
          data.version ? ['Application version', data.version, commit && 'Commit ' + commit]
            : ['Application version', commit || 'Unknown'],
          ['Database', formatBytes(data.database_bytes)],
          ['App uptime', formatShort(data.app_uptime_seconds)],
          ['Machine uptime', formatShort(data.host_uptime_seconds)],
        ]),
        section('Background services', [
          ['Push delivery', services.push_enabled ? 'Enabled' : 'Off', services.push_off_reason],
          ['Registered devices', services.devices],
          ['Pending notifications', services.pending],
          ['Failed deliveries (24h)', services.failed_24h],
          ['Last successful backup', formatWhen(services.last_backup)],
        ]),
        section('Cards', [
          ['Created, all time', cards.created],
          ['Archived', cards.archived],
          ['Deleted for good', cards.purged],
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
