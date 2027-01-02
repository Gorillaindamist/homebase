/* Settings → AI (admins): the AIs the assistant can use. See features/ai_servers.py. */
window.Homebase = window.Homebase || {};

Homebase.aiServers = (function () {
  const URL = '/api/assistant/servers';

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(text, className, onClick) {
    const node = el('button', 'btn btn-small' + className, text);
    node.type = 'button';
    node.addEventListener('click', onClick);
    return node;
  }

  async function open() {
    const { dialog, close } = Homebase.openDialog({ label: 'AI', wide: true });
    const list = el('ul', 'category-list');
    const form = el('form');
    const heading = el('h3', '', 'Add an AI');
    const told = el('p', 'status-note');
    told.setAttribute('role', 'status');
    const error = el('p', 'category-error');
    error.setAttribute('role', 'alert');
    let editing = null;

    const fields = {};
    const offered = el('datalist');
    offered.id = 'ai-models';
    [['address', 'Address *', 'http://192.168.1.50:1234/v1', 300], ['model', 'Model', 'Empty: the first one it offers', 200],
      ['name', 'Name', 'Empty: the model’s name', 50], ['api_key', 'Key', 'Only if the server needs one', 500]].forEach(function (field) {
      const box = el('div', 'form-field');
      const label = el('label', '', field[1]);
      const input = el('input');
      input.id = label.htmlFor = 'ai-' + field[0];
      input.placeholder = field[2];
      input.maxLength = field[3];
      input.autocomplete = 'off';
      if (field[0] === 'api_key') { input.type = 'password'; input.autocomplete = 'new-password'; }
      if (field[0] === 'model') input.setAttribute('list', offered.id);
      fields[field[0]] = input;
      box.append(label, input);
      form.append(box);
    });
    fields.address.required = true;
    const save = el('button', 'btn btn-primary', 'Save');
    const cancel = button('Cancel', '', function () { edit(null); });
    cancel.className = 'btn';
    const done = button('Close', '', close);
    done.className = 'btn';
    const actions = el('div', 'form-actions');
    actions.append(done, cancel, save);
    form.prepend(heading);
    form.append(offered, el('p', 'status-note', 'Questions, and the tasks, notes and system details that answer them, are sent to this address.'),
      told, error, actions);
    dialog.append(el('h2', '', 'AI'), list, form);

    function edit(server) {
      editing = server;
      heading.textContent = server ? 'Change ' + server.name : 'Add an AI';
      ['address', 'model', 'name'].forEach(function (key) { fields[key].value = server ? server[key] : ''; });
      fields.api_key.value = '';
      fields.api_key.placeholder = server && server.has_key ? 'Saved. Type a new one to replace it' : 'Only if the server needs one';
      cancel.hidden = !server;
      error.textContent = '';
      if (server) fields.address.focus();
    }

    async function draw() {
      const servers = await Homebase.api.request('GET', URL);
      list.innerHTML = '';
      servers.forEach(function (server) {
        const item = el('li', 'category-item user-item');
        const info = el('div', 'user-info');
        info.append(el('strong', '', server.name + (server.default && servers.length > 1 ? ' (default)' : '')),
          el('div', 'status-note', server.model + ' · ' + server.address));
        const buttons = el('div', 'category-actions');
        buttons.append(button('Change', '', function () { told.textContent = ''; edit(server); }));
        if (!server.default) buttons.append(button('Make default', '', function () { change(Homebase.api.request('POST', URL + '/' + server.id + '/default')); }));
        buttons.append(button('Delete', ' btn-danger', function () {
          Homebase.confirm({
            title: 'Delete ' + server.name, message: 'The assistant can no longer use it. Its saved key is deleted too.', confirmLabel: 'Delete',
            onConfirm: async function () {
              await Homebase.api.request('DELETE', URL + '/' + server.id);
              if (editing && editing.id === server.id) edit(null);
              await changed();
            },
          });
        }));
        item.append(info, buttons);
        list.append(item);
      });
    }

    function changed() { return Promise.all([draw(), Homebase.assistant.refresh()]); }
    async function change(promise) {
      try { await promise; await changed(); } catch (err) { error.textContent = err.message; }
    }

    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      const body = {};
      Object.keys(fields).forEach(function (key) { body[key] = fields[key].value; });
      save.disabled = true;
      error.textContent = '';
      told.textContent = 'Trying it…';
      try {
        const saved = await Homebase.api.request(editing ? 'PUT' : 'POST', editing ? URL + '/' + editing.id : URL, body);
        offered.replaceChildren(...saved.models.map(function (name) { const option = el('option'); option.value = name; return option; }));
        edit(null);
        told.textContent = saved.problem ? 'Saved ' + saved.name + ', but it can’t be used yet: ' + saved.problem : 'Saved ' + saved.name + '. It’s answering.';
        await changed();
      } catch (err) {
        told.textContent = '';
        error.textContent = err.message;
      } finally {
        save.disabled = false;
      }
    });

    edit(null);
    Homebase.focusField(dialog, fields.address);
    try { await draw(); } catch (err) { error.textContent = err.message; }
  }

  function wire() {
    const item = document.getElementById('menu-ai');
    if (item.dataset.wired) return;
    item.dataset.wired = 'true';
    item.addEventListener('click', open);
  }

  return { wire: wire };
})();
