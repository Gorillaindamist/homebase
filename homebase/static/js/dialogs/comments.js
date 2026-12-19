/* Card comments with @mentions (shown in the card edit dialog).
   Typing "@" suggests active users; mentioned users are notified by the
   server (see comments.py). All text is inserted as text, never as HTML. */
window.Homebase = window.Homebase || {};

Homebase.comments = (function () {
  const MENTION_RE = /(^|[^A-Za-z0-9_.@-])@([A-Za-z0-9_.-]{3,50})/g;
  const MAX_SUGGESTIONS = 6;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function users() { return (Homebase.state && Homebase.state.users) || []; }

  function findUser(name) {
    const lower = name.toLowerCase();
    return users().find(function (u) { return u.username.toLowerCase() === lower; });
  }

  // Same rule as the server: drop a trailing . _ - if the name without it exists.
  function resolveMention(name) {
    let candidate = name;
    while (candidate.length >= 3) {
      const user = findUser(candidate);
      if (user) return { user: user, length: candidate.length };
      if ('._-'.indexOf(candidate[candidate.length - 1]) < 0) break;
      candidate = candidate.slice(0, -1);
    }
    return null;
  }

  // Comment text with @mentions of real users highlighted.
  function renderBody(text) {
    const fragment = document.createDocumentFragment();
    const me = Homebase.state.user ? Homebase.state.user.username.toLowerCase() : '';
    let last = 0;
    MENTION_RE.lastIndex = 0;
    let match;
    while ((match = MENTION_RE.exec(text)) !== null) {
      const at = match.index + match[1].length;
      const found = resolveMention(match[2]);
      if (!found) continue;
      fragment.append(text.slice(last, at));
      const chip = el('span', 'mention', '@' + match[2].slice(0, found.length));
      if (found.user.username.toLowerCase() === me) chip.classList.add('is-me');
      chip.title = found.user.name || found.user.username;
      fragment.append(chip);
      last = at + 1 + found.length;
    }
    fragment.append(text.slice(last));
    return fragment;
  }

  function timeLabel(ts) {
    const date = new Date(ts);
    if (isNaN(date)) return ts || '';
    return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  }

  function mount(dialog, card) {
    const section = el('section', 'comments');
    section.setAttribute('aria-label', 'Comments');
    const heading = el('h3', 'comments-heading', 'Comments');
    const list = el('ol', 'comment-list');
    const status = el('p', 'comments-status', 'Loading comments…');

    const form = el('form', 'comment-form');
    const wrap = el('div', 'comment-input-wrap');
    const input = el('textarea', 'comment-input');
    input.rows = 2;
    input.maxLength = 2000;
    input.placeholder = 'Add a comment. Type @ to mention someone.';
    input.setAttribute('aria-label', 'New comment');
    const suggest = el('ul', 'mention-suggest');
    suggest.setAttribute('role', 'listbox');
    suggest.hidden = true;
    wrap.append(input, suggest);
    const submit = el('button', 'btn btn-primary btn-small', 'Comment');
    submit.type = 'submit';
    const hint = el('span', 'comments-hint', 'Ctrl+Enter to post');
    const row = el('div', 'comment-actions');
    row.append(hint, submit);
    form.append(wrap, row);

    section.append(heading, status, list, form);
    dialog.appendChild(section);

    // ---- list -------------------------------------------------------------
    function commentElement(comment) {
      const item = el('li', 'comment');
      const head = el('div', 'comment-head');
      head.append(el('span', 'comment-author', Homebase.displayName(comment)));
      const time = el('time', 'comment-time', timeLabel(comment.created_at));
      time.dateTime = comment.created_at;
      head.append(time);
      const me = Homebase.state.user;
      if (me && (me.id === comment.user_id || me.role === 'admin')) {
        const del = el('button', 'btn btn-small comment-delete', 'Delete');
        del.type = 'button';
        del.setAttribute('aria-label', 'Delete comment by ' + comment.username);
        del.addEventListener('click', async function () {
          del.disabled = true;
          try {
            await Homebase.api.deleteComment(comment.id);
            item.remove();
            updateStatus();
            Homebase.refresh().catch(function () {});
          } catch (err) {
            Homebase.toast(err.message, 'error');
            del.disabled = false;
          }
        });
        head.append(del);
      }
      const body = el('div', 'comment-body');
      body.appendChild(renderBody(comment.body));
      item.append(head, body);
      return item;
    }

    function updateStatus() {
      status.hidden = list.children.length > 0;
      status.textContent = 'No comments yet.';
    }

    Homebase.api.getComments(card.id).then(function (comments) {
      list.innerHTML = '';
      for (const c of comments) list.appendChild(commentElement(c));
      updateStatus();
    }).catch(function (err) { status.textContent = err.message; });

    // ---- @mention suggestions --------------------------------------------
    let options = [];
    let active = 0;
    let tokenStart = -1;

    function closeSuggest() {
      suggest.hidden = true;
      suggest.innerHTML = '';
      options = [];
      tokenStart = -1;
    }

    function choose(user) {
      const before = input.value.slice(0, tokenStart);
      const after = input.value.slice(input.selectionStart);
      const insert = '@' + user.username + ' ';
      input.value = before + insert + after;
      const caret = before.length + insert.length;
      input.setSelectionRange(caret, caret);
      closeSuggest();
      input.focus();
    }

    function showSuggest() {
      const upto = input.value.slice(0, input.selectionStart);
      const match = /(^|[^A-Za-z0-9_.@-])@([A-Za-z0-9_.-]*)$/.exec(upto);
      if (!match) { closeSuggest(); return; }
      const typed = match[2].toLowerCase();
      tokenStart = upto.length - match[2].length - 1;
      options = users().filter(function (u) {
        return u.username.toLowerCase().indexOf(typed) === 0 ||
          (u.name || '').toLowerCase().indexOf(typed) === 0;
      }).slice(0, MAX_SUGGESTIONS);
      if (!options.length) { closeSuggest(); return; }
      active = 0;
      suggest.innerHTML = '';
      options.forEach(function (u, i) {
        const option = el('li', 'mention-option' + (i === active ? ' is-active' : ''));
        option.setAttribute('role', 'option');
        option.append(el('strong', '', '@' + u.username));
        if (u.name) option.append(el('span', 'mention-name', ' ' + u.name));
        // mousedown, not click, so the textarea keeps focus.
        option.addEventListener('mousedown', function (event) { event.preventDefault(); choose(u); });
        suggest.appendChild(option);
      });
      suggest.hidden = false;
    }

    function highlight(index) {
      active = (index + options.length) % options.length;
      Array.from(suggest.children).forEach(function (li, i) { li.classList.toggle('is-active', i === active); });
    }

    input.addEventListener('input', showSuggest);
    input.addEventListener('click', showSuggest);
    input.addEventListener('blur', function () { setTimeout(closeSuggest, 100); });
    input.addEventListener('keydown', function (event) {
      if (!suggest.hidden) {
        if (event.key === 'ArrowDown') { event.preventDefault(); highlight(active + 1); return; }
        if (event.key === 'ArrowUp') { event.preventDefault(); highlight(active - 1); return; }
        if (event.key === 'Enter' || event.key === 'Tab') { event.preventDefault(); choose(options[active]); return; }
        if (event.key === 'Escape') {
          // Close the suggestions only, not the whole card dialog.
          event.preventDefault();
          event.stopPropagation();
          closeSuggest();
          return;
        }
      }
      if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        form.requestSubmit();
      }
    });

    // ---- posting ------------------------------------------------------------
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      const body = input.value.trim();
      if (!body) { input.focus(); return; }
      submit.disabled = true;
      try {
        const comment = await Homebase.api.addComment(card.id, body);
        list.appendChild(commentElement(comment));
        updateStatus();
        input.value = '';
        closeSuggest();
        Homebase.refresh().catch(function () {});  // update the comment count on the card
      } catch (err) {
        Homebase.toast(err.message, 'error');
      } finally {
        submit.disabled = false;
        input.focus();
      }
    });
  }

  return { mount: mount, renderBody: renderBody };
})();
