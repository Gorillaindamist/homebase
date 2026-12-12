/* Automation tab: cards created by automated scans (POST /api/automation/report).
   New findings wait here under "Needs review" and stay off the board until
   someone accepts them; dismissed ones are suppressed from later scans.
   The tab shows a count of findings waiting for review. */
window.Homebase = window.Homebase || {};

Homebase.automation = (function () {
  const SEVERITY_ORDER = { critical: 0, high: 1, medium: 2, low: 3 };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function isFinding(card) { return Boolean(card.automation_source); }
  function needsReview(card) {
    return isFinding(card) && !card.automation_reviewed_at && !card.automation_dismissed_at;
  }

  // Cards the Kanban, Table and Calendar views draw: everything except
  // findings still waiting in the Automation inbox.
  function onBoard(cards) {
    return (cards || []).filter(function (c) { return !needsReview(c); });
  }

  function day(ts) { return ts ? String(ts).slice(0, 10) : ''; }

  function bySeverity(a, b) {
    const sa = SEVERITY_ORDER[a.automation_severity] ?? 9;
    const sb = SEVERITY_ORDER[b.automation_severity] ?? 9;
    if (sa !== sb) return sa - sb;
    return String(a.automation_first_seen).localeCompare(String(b.automation_first_seen));
  }

  function statusLabel(status) {
    const entry = (Homebase.state.workflows || []).find(function (w) { return w.status === status; });
    return entry ? entry.label : status;
  }

  async function act(promise, message) {
    try {
      await promise;
      Homebase.toast(message);
      await Homebase.refresh();
    } catch (error) {
      Homebase.toast(error.message, 'error');
    }
  }

  function item(card, kind) {
    const row = el('li', 'auto-item' + (kind === 'closed' ? ' is-closed' : ''));
    Homebase.accentTop(row, card.category);

    const head = el('div', 'auto-head');
    const sev = el('span', 'badge auto-sev auto-sev-' + card.automation_severity, card.automation_severity);
    const title = el('button', 'auto-title', card.title);
    title.type = 'button';
    title.title = 'Open card';
    title.addEventListener('click', function () { Homebase.modal.openEdit(card); });
    head.append(sev, title);
    row.append(head);

    if (card.description) row.append(el('p', 'auto-desc', card.description));

    const meta = el('div', 'auto-meta');
    meta.append(el('span', '', card.automation_source + ' · ' + card.automation_fingerprint));
    meta.append(el('span', '', 'First seen ' + day(card.automation_first_seen)));
    meta.append(el('span', '', 'Last seen ' + day(card.automation_last_seen)));
    if (kind !== 'inbox') meta.append(el('span', '', statusLabel(card.status)));
    if (card.due_date) {
      const due = el('span', 'due', 'Due ' + card.due_date);
      if (card.due_date < Homebase.todayKey() && card.status !== 'done') due.classList.add('overdue');
      meta.append(due);
    }
    if (card.automation_missing_since) {
      meta.append(el('span', 'badge auto-missing', 'Not detected since ' + day(card.automation_missing_since)));
    }
    if (card.automation_dismissed_at) meta.append(el('span', 'badge', 'Dismissed'));
    if (card.comment_count > 0) meta.append(el('span', 'comment-count', '💬 ' + card.comment_count));
    row.append(meta);

    const actions = el('div', 'auto-actions');
    if (kind === 'inbox') {
      const accept = el('button', 'btn btn-primary', 'Accept to board');
      accept.type = 'button';
      accept.addEventListener('click', function () {
        act(Homebase.api.reviewFinding(card.id), 'Added to the board.');
      });
      actions.append(accept);
    }
    if (!card.automation_dismissed_at && kind !== 'closed') {
      const dismiss = el('button', 'btn', 'Dismiss');
      dismiss.type = 'button';
      dismiss.title = "Won't fix or false positive: move to Done and ignore it in later scans";
      dismiss.addEventListener('click', function () {
        Homebase.confirm({
          title: 'Dismiss this finding?',
          message: '“' + card.title + '” moves to Done, and later scans won’t reopen it. You can undo this from the Closed list.',
          confirmLabel: 'Dismiss',
          onConfirm: function () { return act(Homebase.api.dismissFinding(card.id, true), 'Finding dismissed.'); },
        });
      });
      actions.append(dismiss);
    }
    if (card.automation_dismissed_at) {
      const undo = el('button', 'btn', 'Stop ignoring');
      undo.type = 'button';
      undo.title = 'Let later scans reopen this card again';
      undo.addEventListener('click', function () {
        act(Homebase.api.dismissFinding(card.id, false), 'Later scans will reopen it if it comes back.');
      });
      actions.append(undo);
    }
    const open = el('button', 'btn', 'Open');
    open.type = 'button';
    open.addEventListener('click', function () { Homebase.modal.openEdit(card); });
    actions.append(open);
    row.append(actions);
    return row;
  }

  function section(titleText, hint, cards, kind, collapsed) {
    const wrap = collapsed ? el('details', 'auto-section') : el('section', 'auto-section');
    const heading = el(collapsed ? 'summary' : 'h2', 'auto-section-title', titleText + ' (' + cards.length + ')');
    wrap.append(heading);
    if (!cards.length) {
      wrap.append(el('p', 'auto-empty', hint));
      return wrap;
    }
    const list = el('ul', 'auto-list');
    for (const card of cards) list.append(item(card, kind));
    wrap.append(list);
    return wrap;
  }

  function setCount(count) {
    const badge = document.getElementById('automation-count');
    if (!badge) return;
    badge.hidden = count <= 0;
    badge.textContent = count > 99 ? '99+' : String(count);
    const tab = document.getElementById('tab-automation');
    if (tab) tab.setAttribute('aria-label', count > 0 ? 'Automation, ' + count + ' to review' : 'Automation');
    if (Homebase.shell) Homebase.shell.syncCounts();
  }

  function render(cards) {
    const findings = (cards || []).filter(isFinding);
    const inbox = findings.filter(needsReview).sort(bySeverity);
    const open = findings.filter(function (c) {
      return !needsReview(c) && !c.automation_dismissed_at && c.status !== 'done';
    }).sort(bySeverity);
    const closed = findings.filter(function (c) {
      return !needsReview(c) && (c.automation_dismissed_at || c.status === 'done');
    }).sort(function (a, b) { return String(b.updated_at).localeCompare(String(a.updated_at)); });

    setCount(inbox.length);
    const root = document.getElementById('automation-root');
    if (!root) return;
    root.innerHTML = '';
    root.append(
      section('Needs review', 'Nothing waiting. New findings from automated scans show up here first.', inbox, 'inbox'),
      section('On the board', 'No accepted findings are open.', open, 'open'),
      section('Closed', 'Nothing closed yet.', closed, 'closed', true),
    );
  }

  // Findings waiting in Needs review, most severe first (Home's Automation inbox).
  function inbox(cards) { return (cards || []).filter(needsReview).sort(bySeverity); }

  // One open finding with its buttons, for the Systems page.
  function findingItem(card) {
    return item(card, card.automation_dismissed_at ? 'closed' : needsReview(card) ? 'inbox' : 'open');
  }

  return { render: render, onBoard: onBoard, inbox: inbox, findingItem: findingItem };
})();
