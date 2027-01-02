/* The assistant: a panel beside any page (a full screen on phones) that answers
   questions from what Homebase knows. It can't change anything. The conversation
   lives in this page only: reloading, signing out or New chat clears it. */
window.Homebase = window.Homebase || {};

Homebase.assistant = (function () {
  let servers = [];
  let serverId = null;      // null: the default one
  let messages = [];        // {role, content, looked_up, links, failed}
  let about = null;         // {kind, id, title}: what the next question is about
  let asking = 0;           // the question being answered, or 0
  let lastAsk = 0;
  let pushed = false;       // phones: our history entry, so Back closes the panel
  let returnFocus = null;
  let log = null;
  let chip = null;
  let input = null;
  let send = null;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(text, className, onClick) {
    const node = el('button', className, text);
    node.type = 'button';
    node.addEventListener('click', onClick);
    return node;
  }
  function panel() { return document.getElementById('assistant'); }
  function opener() { return document.getElementById('assistant-button'); }
  function narrow() { return window.matchMedia('(max-width: 1100px)').matches; }   // the panel covers the page
  function ready() { return servers.length > 0; }

  function examples() {
    if (about) {
      return about.kind === 'system' ? ['What needs attention here?', 'Is anything in the way of patching tonight?']
        : about.kind === 'epic' ? ['How is this going?', 'What should I do next?'] : ['Sum this up', 'What should I do next?'];
    }
    const all = ['What’s going on today?', 'What’s coming up this week?', 'What did I accomplish this week?', 'What have I been putting off?'];
    return Homebase.state.user.role === 'admin' ? all.concat('What servers need patching?', 'Which systems need attention?') : all;
  }

  // ---- drawing ----

  function openLink(link) {
    if (narrow()) hide();   // (also used by Home's briefing)
    if (link.kind === 'system') location.hash = 'systems/' + encodeURIComponent(link.title);
    else if (link.kind === 'epic') Homebase.epics.open(link.id, { edit: false });
    else if (link.kind === 'idea') {
      Homebase.api.request('GET', '/api/ideas/' + link.id).then(function (note) {
        location.hash = 'notes';
        setTimeout(function () { Homebase.ideas.open(note); }, 50);
      }, function () { Homebase.toast('That note no longer exists.', 'error'); });
    } else {
      Homebase.api.getCard(link.id).then(Homebase.modal.openEdit, function () { Homebase.toast('That task no longer exists.', 'error'); });
    }
  }

  function bubble(message) {
    const box = el('div', 'ask-message ask-' + (message.failed ? 'failed' : message.role));
    if (message.about) box.append(el('span', 'ask-about', message.about));
    box.append(el('p', '', message.content));
    if (message.links && message.links.length) {
      const links = el('div', 'ask-links');
      message.links.forEach(function (link) { links.append(button(link.title, 'ask-link', function () { openLink(link); })); });
      box.append(links);
    }
    if (message.looked_up && message.looked_up.length) {
      box.append(el('p', 'ask-source', 'From: ' + message.looked_up.map(function (source) {
        return source.label + (source.at ? ' (reported ' + Homebase.notifications.relative(source.at) + ')' : '');
      }).join(', ')));
    }
    return box;
  }

  function draw() {
    log.innerHTML = '';
    if (!messages.length) {
      const list = el('div', 'ask-examples');
      examples().forEach(function (text) { list.append(button(text, 'btn', function () { ask(text); })); });
      log.append(list);
    }
    messages.forEach(function (message) { log.append(bubble(message)); });
    if (asking) log.append(el('p', 'ask-waiting', 'Looking it up…'));
    log.scrollTop = log.scrollHeight;
    send.disabled = Boolean(asking);
    chip.hidden = !about;
    chip.firstChild.textContent = about ? about.title : '';
  }

  function build() {
    const head = el('header', 'ask-head');
    head.append(el('h2', '', 'Ask AI'));
    if (servers.length > 1) {
      const pick = el('select', 'owner-filter');
      pick.setAttribute('aria-label', 'AI');
      servers.forEach(function (server) { const option = el('option', '', server.name); option.value = server.id; pick.append(option); });
      if (servers.some(function (s) { return s.id === serverId; })) pick.value = serverId;
      pick.addEventListener('change', function () { serverId = Number(pick.value); });
      head.append(pick);
    }
    const close = button('×', 'ask-close', function () { hide(); });
    close.setAttribute('aria-label', 'Close');
    head.append(button('New chat', 'btn btn-small', function () { messages = []; about = null; asking = 0; draw(); input.focus(); }), close);

    log = el('div', 'ask-log');
    log.setAttribute('role', 'log');

    const form = el('form', 'ask-form');
    chip = el('div', 'ask-chip');
    const remove = button('×', '', function () { about = null; draw(); input.focus(); });
    remove.setAttribute('aria-label', 'Don’t ask about this');
    chip.append(el('span', ''), remove);
    input = el('textarea', 'ask-input');
    input.rows = 2;
    input.maxLength = 2000;
    input.placeholder = 'Ask about your tasks, notes or systems';
    input.setAttribute('aria-label', 'Your question');
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); form.requestSubmit(); }
    });
    send = el('button', 'btn btn-primary', 'Ask');
    form.append(chip, input, send);
    form.addEventListener('submit', function (event) { event.preventDefault(); ask(input.value); });
    panel().replaceChildren(head, log, form);
  }

  // ---- asking ----

  async function ask(text) {
    text = text.trim();
    if (!text || asking) return;
    const history = messages.filter(function (m) { return !m.failed && !m.unanswered; })
      .map(function (m) { return { role: m.role, content: m.content }; });
    const question = { role: 'user', content: text, about: about ? about.title : '' };
    messages.push(question);
    input.value = '';
    const mine = asking = ++lastAsk;
    draw();
    let answer;
    try {
      answer = Object.assign({ role: 'assistant' }, await Homebase.api.request('POST', '/api/assistant/ask', {
        question: text, history: history.slice(-10), server: serverId, about: about && { kind: about.kind, id: about.id } }));
      answer.content = answer.answer;
    } catch (error) {
      question.unanswered = true;
      answer = { role: 'assistant', content: error.message, failed: true };
    }
    if (asking !== mine) return;   // New chat was pressed meanwhile
    asking = 0;
    if (answer.failed && !input.value) input.value = text;   // to try again
    messages.push(answer);
    draw();
  }

  // ---- opening and closing ----

  // `item` (optional): {kind: 'card' | 'epic' | 'system', id, title}, from an Ask AI button.
  function open(item) {
    if (!ready()) return;
    if (item) about = item;
    if (panel().hidden) {
      returnFocus = document.activeElement;
      panel().hidden = false;
      document.documentElement.classList.add('assistant-open');
      opener().setAttribute('aria-expanded', 'true');
      // Later: a dialog that just closed first takes its own entry off the history.
      if (narrow()) setTimeout(function () {
        if (panel().hidden || pushed) return;
        history.pushState({ homebaseAssistant: true }, '');
        pushed = true;
      }, 150);
    }
    draw();
    Homebase.focusField(panel(), input);
  }

  function hide(fromBack) {
    if (panel().hidden) return;
    panel().hidden = true;
    document.documentElement.classList.remove('assistant-open');
    opener().setAttribute('aria-expanded', 'false');
    const ours = pushed && history.state && history.state.homebaseAssistant;
    pushed = false;
    if (ours && !fromBack) history.back();
    if (returnFocus && returnFocus.isConnected) returnFocus.focus();
  }

  // The AIs may have changed in Settings.
  async function refresh() {
    const before = ready();
    try { servers = (await Homebase.api.request('GET', '/api/assistant')).servers; } catch (_err) { servers = []; }
    if (!servers.some(function (s) { return s.id === serverId; })) serverId = null;
    opener().hidden = !ready();
    if (ready() !== before) Homebase.home.assistantChanged();
    if (!ready()) { hide(); return; }
    const typed = input ? input.value : '';
    build();
    input.value = typed;
    draw();
  }

  function wire() {
    if (!opener().dataset.wired) {
      opener().dataset.wired = 'true';
      opener().addEventListener('click', function () { if (panel().hidden) open(); else hide(); });
      panel().addEventListener('keydown', function (event) { if (event.key === 'Escape') { event.preventDefault(); hide(); } });
      window.addEventListener('popstate', function () { if (pushed) hide(true); });
    }
    return refresh();
  }

  return { wire: wire, refresh: refresh, open: open, ready: ready, openLink: openLink };
})();
