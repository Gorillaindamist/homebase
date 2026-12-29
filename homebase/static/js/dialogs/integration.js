/* Connect a tool (the + on the Systems page), or change a connection's key, how
   often it's checked and who is told. Says what the connection can and can't do
   before it's saved. The key is never shown again: see features/integrations.py. */
window.Homebase = window.Homebase || {};

Homebase.integration = (function () {
  const EVERY = [[5, '5 minutes'], [15, '15 minutes'], [60, 'hour'], [1440, 'day']];
  const REPORT_EVERY = [[60, 'hour'], [1440, 'day'], [10080, 'week'], [44640, 'month'], [0, 'Never alert']];   // a script reports by itself
  const LOOK_MINUTES = 15;   // as integrations.LOOK_WITHIN
  const TEST_SECONDS = 90;   // a tool that doesn't answer takes a while to give up on

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function field(id, label, input) {
    const box = el('div', 'form-field');
    const name = el('label', '', label);
    name.htmlFor = input.id = id;
    box.append(name, input);
    return box;
  }

  function select(options, value) {
    const input = el('select');
    options.forEach(function (option) {
      const item = el('option', '', option[1]);
      item.value = option[0];
      input.append(item);
    });
    input.value = value;
    return input;
  }

  function list(title, className, items) {
    const box = el('div', className);
    const points = el('ul');
    items.forEach(function (item) { points.append(el('li', '', item)); });
    box.append(el('strong', '', title), points);
    return box;
  }

  // Ask the checks container to try it, and wait for its answer while the dialog is open.
  async function test(body, stillOpen) {
    const token = (await Homebase.api.request('POST', '/api/integrations/test', body)).token;
    const until = Date.now() + TEST_SECONDS * 1000;
    while (stillOpen() && Date.now() < until) {
      const answer = await Homebase.api.request('GET', '/api/integrations/test/' + token);
      if (!answer.waiting) return answer;
      await new Promise(function (resolve) { setTimeout(resolve, 1000); });
    }
    throw new Error('No answer from the checks container.');
  }

  // A box with something to paste in a terminal, and the button that copies it.
  function toPaste(script, kind) {
    const text = el('textarea', 'integration-script');
    text.readOnly = true;
    text.rows = 8;
    text.value = script.split('HOMEBASE_URL').join(location.origin);
    text.setAttribute('aria-label', 'Command to paste');
    const copy = el('button', 'btn ' + kind, 'Copy');
    copy.type = 'button';
    copy.addEventListener('click', async function () {
      let copied = false;
      try {
        await navigator.clipboard.writeText(text.value);
        copied = true;
      } catch (_err) {   // plain-HTTP pages can't use the clipboard API; this older call still works
        text.focus();
        text.select();
        copied = document.execCommand('copy');
      }
      copy.textContent = copied ? 'Copied' : 'Select and copy manually';
    });
    return { text: text, copy: copy };
  }

  // Before an Ansible server's key is made: what should its script set up? Nothing changes until the last button.
  function askSetup(system, id) {
    const it = system.integration || {};
    const frame = Homebase.openDialog({ labelledBy: 'setup-heading' });
    const heading = el('h2', '', 'Set up your Ansible server');
    heading.id = 'setup-heading';
    const form = el('form', 'integration');
    form.noValidate = true;
    const withJobs = el('input');
    withJobs.type = 'checkbox';
    const jobsField = el('label', 'integration-jobs');
    jobsField.append(withJobs, el('span', '', 'Also set up jobs, so you can check and update your servers from here'));
    const text = function (placeholder, value) {
      const input = el('input');
      input.placeholder = placeholder;
      input.value = value || '';
      input.maxLength = 200;
      input.autocomplete = 'off';
      input.spellcheck = false;
      return input;
    };
    const project = text('/home/ansible/my-project');
    const inventory = text('inventory/hosts.ini');
    const group = text('', 'all');
    const playbook = select([['', 'Homebase’s own'], ['own', 'One of mine']], '');
    const path = text('playbooks/maintain.yml');
    const variable = text('', 'target');
    const run = select([['', 'No, previews only'], ['yes', 'Yes, once someone approved the preview']], '');
    const noted = function (box, note) { box.append(el('p', 'home-note', note)); return box; };
    // A list of what the server said it has, in front of a field; its last choice shows the field to type in.
    function offer(input, options, picked) {
      const old = input.parentNode.querySelector('select');
      if (old) old.remove();
      input.hidden = options.length > 0;
      if (!options.length) { picked('?'); return; }   // so what depends on it is emptied too
      const list_ = select(options.concat([['?', 'Something else…']]), options[0][0]);
      list_.setAttribute('aria-label', input.parentNode.querySelector('label').textContent);
      const pick = function () {
        input.hidden = list_.value !== '?';
        if (list_.value !== '?') input.value = list_.value;
        else input.focus();
        picked(list_.value);
      };
      list_.addEventListener('change', pick);
      input.before(list_);
      if (options.some(function (o) { return o[0] === input.value; })) list_.value = input.value;
      pick();
    }
    let playbooks = [];   // found in the chosen project
    function offerProject(projects) {
      offer(project, projects.map(function (p) { return [p.path, p.path]; }), function (chosen) {
        const it = projects.find(function (p) { return p.path === chosen; }) || { inventories: [], playbooks: [] };
        inventory.value = '';
        offer(inventory, it.inventories.map(function (i) { return [i.path, i.path || 'The one in ansible.cfg']; }), function (path_) {
          const groups = (it.inventories.find(function (i) { return i.path === path_; }) || { groups: {} }).groups;
          group.value = 'all';
          offer(group, Object.keys(groups).map(function (name) {
            return [name, name + ' (' + groups[name] + (groups[name] === 1 ? ' server)' : ' servers)')];
          }), function () {});
        });
        playbooks = it.playbooks;
        playbook.innerHTML = '';
        [['', 'Homebase’s own']].concat(playbooks.map(function (p) { return [p.path, p.path]; }), [['own', playbooks.length ? 'Another one of mine' : 'One of mine']])
          .forEach(function (option) { playbook.add(new Option(option[1], option[0])); });
        describe();
      });
    }
    const pathField = field('setup-path', 'Its path in the project', path);
    const variableField = noted(field('setup-variable', 'Its variable for the server', variable),
      'The playbook gets one server’s name in it. If yours needs more variables, add them to jobs.json afterwards.');
    const playbookNote = el('p', 'home-note');
    const playbookField = field('setup-playbook', 'Which playbook maintains a server?', playbook);
    playbookField.append(playbookNote);
    const questions = el('div', 'integration');
    const finder = el('div', 'integration-find');
    const find = el('button', 'btn', 'Find them for me');
    find.type = 'button';
    find.addEventListener('click', async function () {
      find.disabled = true;
      problem.textContent = '';
      const url = '/api/integrations/' + id + '/look';
      try {
        const paste = toPaste((await Homebase.api.request('POST', url)).script, '');
        const waiting = el('p', 'home-note', 'Waiting for your server…');
        waiting.setAttribute('role', 'status');
        paste.text.rows = 4;
        finder.replaceChildren(el('p', 'home-note', 'Paste this in a terminal on that server, as the user that runs Ansible. It looks for projects, prints what it '
          + 'found and sends only that: paths of projects, inventories and playbooks, names of groups, and which variable a playbook takes. It changes nothing.'),
        paste.text, paste.copy, waiting);
        paste.copy.focus();
        const until = Date.now() + LOOK_MINUTES * 60 * 1000;
        while (form.isConnected && Date.now() < until) {
          const answer = await Homebase.api.request('GET', url);
          if (answer.projects) {
            finder.replaceChildren(el('p', 'home-note', 'Found ' + answer.projects.length + (answer.projects.length === 1 ? ' project' : ' projects')
              + '. Pick from the lists below.'));
            offerProject(answer.projects);
            return;
          }
          await new Promise(function (resolve) { setTimeout(resolve, 2000); });
        }
        if (!form.isConnected) return;
        finder.replaceChildren(el('p', 'home-note', 'No answer came. Fill it in yourself, or try again.'), find);
      } catch (error) {
        finder.replaceChildren(el('p', 'home-note', error.message), find);
      }
      find.disabled = false;
    });
    finder.append(find, el('p', 'home-note', 'With one command on that server. Or fill it in yourself:'));
    questions.append(finder, noted(field('setup-project', 'Where is your Ansible project?', project), 'The folder with your ansible.cfg or inventory, on that server.'),
      noted(field('setup-inventory', 'Inventory (optional)', inventory), 'Its path in the project. Empty: ansible.cfg decides.'),
      noted(field('setup-group', 'Which servers?', group), 'A group in your inventory, or all.'),
      playbookField, pathField, variableField,
      field('setup-run', 'May it make changes?', run),
      el('p', 'home-note', 'Homebase can’t look on that server, so the script checks your answers there first and says what’s wrong. It adds a jobs.json, '
        + 'two playbooks in ~/.config/homebase and a line or two in that user’s crontab. Your project isn’t changed, and neither is a jobs.json you already have.'));
    function describe() {
      questions.hidden = !withJobs.checked;
      const known = playbooks.find(function (p) { return p.path === playbook.value; });
      if (known) {
        path.value = known.path;
        variable.value = known.variable || 'target';
      }
      pathField.hidden = playbook.value !== 'own';
      variableField.hidden = !playbook.value;
      playbookNote.textContent = playbook.value ? 'It must work with --check, and change nothing then.'
        : 'Updates, a restart if needed, and a health check. It makes no backup or snapshot.';
    }
    withJobs.addEventListener('change', describe);
    playbook.addEventListener('change', describe);
    const problem = el('div', 'integration-result is-bad');
    problem.setAttribute('aria-live', 'polite');
    const cancel = el('button', 'btn', 'Cancel');
    cancel.type = 'button';
    cancel.addEventListener('click', frame.close);
    const make = el('button', 'btn btn-primary', it.connected ? 'Make a new key' : 'Make the script');
    make.type = 'submit';
    const actions = el('div', 'form-actions');
    actions.append(cancel, make);
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      make.disabled = true;
      problem.textContent = '';
      const own = Boolean(playbook.value);
      try {
        if (withJobs.checked && own && !path.value.trim()) throw new Error('Give the path of your playbook.');
        const made = await Homebase.api.request('POST', '/api/integrations/' + id + '/key', withJobs.checked ? { jobs: {
          project: project.value, inventory: inventory.value, group: group.value,
          playbook: own ? path.value : '', variable: own ? variable.value : '', run: run.value === 'yes' } } : {});
        form.remove();
        showScript(frame, heading, made.setup, false);
      } catch (error) {
        problem.append(el('strong', '', error.message));
        make.disabled = false;
      }
    });
    if (it.connected) form.append(el('p', '', 'The key on the server stops working when you make a new one. No results arrive until you run the new script there.'));
    form.append(jobsField);
    if (it.asked_at) form.append(el('p', 'home-note', 'This server takes jobs already. Leave it unticked to keep them as they are.'));
    form.append(questions, problem, actions);
    frame.dialog.append(heading, form);
    describe();
    withJobs.focus();
  }

  // What to paste to make a tool send its own results. Making it makes a new key.
  async function setup(system, reports) {
    const id = system.integration ? system.integration.id : system.id;
    if (!(reports || (system.integration && system.integration.reports))) { askSetup(system, id); return; }
    let script;
    try {
      script = (await Homebase.api.request('POST', '/api/integrations/' + id + '/key')).setup;
    } catch (error) {
      Homebase.toast(error.message, 'error');
      return;
    }
    const frame = Homebase.openDialog({ labelledBy: 'setup-heading' });
    const heading = el('h2');
    heading.id = 'setup-heading';
    frame.dialog.append(heading);
    showScript(frame, heading, script, true);
  }

  function showScript(frame, heading, script, reporting) {
    heading.textContent = reporting ? 'Let your script report' : 'Run this on your Ansible server';
    const steps = el('ol', 'integration-steps');
    (reporting ? ['Sign in to the machine it runs on, as the user that runs it (for a job in root’s crontab, that is root).',
      'Paste this in its terminal and press Enter. It needs curl, and adds a few small files to that user’s home folder.',
      'It answers “Connected to Homebase” and shows a command. Put that in front of your own, in the script, crontab or timer: /home/me/.config/homebase/scripts/backup /usr/local/bin/backup.sh',
    ] : ['Sign in to the Ansible server as the user that runs your playbooks.',
      'Paste this in its terminal and press Enter. It only adds Homebase’s own files to that user’s home folder, and needs no admin rights.',
      'It should answer “Connected to Homebase”. From then on every playbook shows up here by itself.',
    ]).forEach(function (step) { steps.append(el('li', '', step)); });
    const paste = toPaste(script, 'btn-primary');
    const close = el('button', 'btn', 'Close');
    close.type = 'button';
    close.addEventListener('click', frame.close);
    const actions = el('div', 'form-actions');
    actions.append(close, paste.copy);
    frame.dialog.append(steps, paste.text,
      el('p', 'home-note', 'It sends to ' + location.origin + '. The key inside can only send these results. It’s shown '
        + 'once: opening this again makes a new one, and the old one stops working.'), actions);
    paste.copy.focus();
  }

  // system: the one to change (from GET /api/systems), or nothing to add one.
  async function open(system) {
    const existing = system && system.integration;
    let info;
    try {
      info = await Homebase.api.request('GET', '/api/integrations/tools');
    } catch (error) {
      Homebase.toast(error.message, 'error');
      return;
    }
    const frame = Homebase.openDialog({ labelledBy: 'integration-heading' });
    const heading = el('h2', '', existing ? 'Change ' + system.system + (existing.reports ? '' : ' ' + system.address) : 'Add an integration');
    heading.id = 'integration-heading';
    const form = el('form', 'integration');
    form.noValidate = true;

    const kind = select(info.tools.map(function (t) { return [t.key, t.name]; }),
      existing ? existing.tool : info.tools[0].key);
    const name = el('input');
    name.autocomplete = 'off';
    name.maxLength = 40;
    name.value = existing ? existing.name : '';
    const address = el('input');
    address.placeholder = '192.168.1.2';
    address.autocomplete = 'off';
    address.maxLength = 90;
    const port = el('input');
    port.type = 'number';
    port.min = 1;
    port.max = 65535;
    port.placeholder = '8080';
    const portField = field('integration-port', 'Port (optional)', port);
    portField.append(el('p', 'home-note', 'Empty: is the machine on? With a port: does an application answer there?'));
    const secret = el('input');
    secret.type = 'password';
    secret.autocomplete = 'new-password';
    secret.maxLength = 1000;
    if (existing) secret.placeholder = 'Leave empty to keep the one saved';
    const help = el('p', 'home-note');
    const every = el('select');
    let choices = null;
    function offerEvery(reports) {   // how often to check it, or how often it should report
      const wanted = reports ? REPORT_EVERY : EVERY;
      if (choices === wanted) return;
      choices = wanted;
      every.innerHTML = '';
      wanted.forEach(function (option) { every.add(new Option(option[1], option[0])); });
      every.value = existing ? existing.every : reports ? 1440 : 5;
      if (every.selectedIndex === -1) {   // set through the API to something else
        every.prepend(new Option(existing.every + ' minutes', existing.every, true, true));
      }
      everyField.querySelector('label').textContent = reports ? 'Alert if it doesn’t run every' : 'Check every';
    }
    const everyField = field('integration-every', 'Check every', every);
    const owner = select((Homebase.state.users || []).filter(function (u) { return u.username !== 'integrations'; })
      .map(function (u) { return [u.id, Homebase.displayName(u)]; }), existing ? existing.owner_id : Homebase.state.user.id);
    const terms = el('div', 'integration-terms');
    const secretField = field('integration-secret', '', secret);
    secretField.append(help);
    const addressField = field('integration-address', 'Address', address);
    const nameField = field('integration-name', 'Name (optional)', name);

    function tool() { return info.tools.find(function (t) { return t.key === kind.value; }); }
    // "host" or "host:port"; an IPv6 address gets brackets then.
    function target() {
      if (tool().address === 'none') return '';
      const host = address.value.trim();
      if (tool().address !== 'port' || !port.value) return host;
      return (host.indexOf(':') >= 0 ? '[' + host + ']' : host) + ':' + port.value;
    }
    function describe() {
      const t = tool();
      const where = existing && t.address !== 'none' ? system.address : target();
      name.placeholder = t.address === 'none' ? 'Nightly backup' : t.name;
      nameField.querySelector('label').textContent = t.address === 'none' ? 'Name' : 'Name (optional)';
      addressField.hidden = t.address === 'none';
      tryIt.hidden = t.reports;
      offerEvery(t.reports);
      portField.hidden = t.address !== 'port';
      address.placeholder = t.address === 'url' ? 'http://192.168.1.2:3000/health' : '192.168.1.2';
      secretField.hidden = !t.secret;
      secretField.querySelector('label').textContent = t.secret;
      help.textContent = t.secret_help;
      terms.innerHTML = '';
      terms.append(el('p', 'integration-title', t.reports ? 'This lets something of yours report to Homebase' : 'This connects Homebase to ' + t.name + (where ? ' at ' + where : '')),
        ...(t.about ? [el('p', '', t.about)] : []), list('Homebase will', 'is-will', t.will), list('Homebase won’t', 'is-wont', t.wont),
        el('p', 'home-note', t.secret ? 'The password is locked so that only the checks container on this server can open it. '
          + 'Nobody can see it here again, and a backup can’t open it. Deleting the integration deletes it too.'
          : 'Homebase stores no password for it.' + (t.sets_up ? ' After connecting you get something to paste where it runs, so it can report.' : '')));
    }
    kind.addEventListener('change', describe);
    address.addEventListener('input', describe);
    port.addEventListener('input', describe);

    const result = el('div', 'integration-result');
    result.setAttribute('aria-live', 'polite');
    function say(text, tone, lines) {
      result.className = 'integration-result' + (tone ? ' is-' + tone : '');
      result.innerHTML = '';
      if (text) result.append(el('strong', '', text));
      (lines || []).forEach(function (line) { result.append(el('span', '', line)); });
    }
    if (!info.running) {
      say('The checks container isn’t running.', 'bad', ['On the server, in Homebase’s folder, run: docker compose up -d']);
    }

    const actions = el('div', 'form-actions');
    const cancel = el('button', 'btn', 'Cancel');
    cancel.type = 'button';
    cancel.addEventListener('click', frame.close);
    const save = el('button', 'btn btn-primary', existing ? 'Save' : 'Connect');
    save.type = 'submit';
    const tryIt = el('button', 'btn', 'Test connection');
    tryIt.type = 'button';
    tryIt.addEventListener('click', async function () {
      tryIt.disabled = true;
      say('Testing… this can take a minute if it doesn’t answer.');
      try {
        const answer = await test({ tool: kind.value, address: target(), secret: secret.value },
          function () { return form.isConnected; });
        if (answer.error) say('It didn’t work.', 'bad', [answer.error]);
        else if (answer.problems.length) say('The test found a problem:', 'warn', answer.problems);
        else say('It works.', 'good', [answer.facts.map(function (f) { return f[0] + ': ' + f[1]; }).join(' · ')]);
      } catch (error) {
        say(error.message, 'bad');
      }
      tryIt.disabled = false;
    });
    actions.append(cancel);
    if (!existing) actions.append(tryIt);   // a saved key can't be read back to test it
    actions.append(save);

    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      const body = { name: name.value, every: Number(every.value), owner: Number(owner.value) };
      if (!existing) Object.assign(body, { tool: kind.value, address: target(), secret: secret.value });
      else if (secret.value) body.secret = secret.value;
      save.disabled = true;
      try {
        const saved = await Homebase.api.request(existing ? 'PATCH' : 'POST', '/api/integrations' + (existing ? '/' + existing.id : ''), body);
        frame.close();
        Homebase.toast(existing ? 'Saved.' : tool().reports ? 'Added. It shows up as healthy once it has reported.' : 'Connected. The first check runs in a few seconds.');
        if (existing && name.value.trim() !== existing.name) location.hash = 'systems';   // its page is named after it
        Homebase.systems.show();
        if (!existing && tool().sets_up) setup(saved, tool().reports);
      } catch (error) {
        say(error.message, 'bad');
        save.disabled = false;
      }
    });

    if (!existing) form.append(field('integration-tool', 'Tool', kind), addressField, portField);
    form.append(nameField, secretField, everyField,
      field('integration-owner', 'Who gets the alerts', owner), terms, result, actions);
    frame.dialog.append(heading, form);
    describe();
    Homebase.focusField(frame.dialog, !existing ? address : tool().secret ? secret : every);
  }

  return { open: open, setup: setup, REPORT_EVERY: REPORT_EVERY };
})();
