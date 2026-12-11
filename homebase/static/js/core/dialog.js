/* The frame every pop-up shares: the overlay, closing with Escape or a click
   outside, and giving the focus back. The caller fills `dialog` and picks what
   to focus. */
window.Homebase = window.Homebase || {};

// Options:
//   label / labelledBy   the dialog's name for screen readers (text / heading id)
//   wide                 a wider box
//   role, rootId         for Homebase.confirm, which opens on top of a dialog
//   returnFocus          element to focus on close (default: what had the focus)
//   onClose              called on close, however it was closed
//   unsaved              () => true while there are edits closing would lose: Back, Escape,
//                        a click outside and × ask first (the dialog's own buttons don't)
// Returns { dialog, close }.
//
// On phones (≤700px, shell.css) a dialog in #modal-root fills the screen, so
// people close it with Back (button or swipe). Every open dialog therefore owns
// one history entry: Back closes the dialog instead of changing the view or
// leaving the app. Closing it any other way removes that entry again.
Homebase.dialogHistory = (function () {
  let entry = false;   // our entry is on top of the history

  function anyOpen() {
    return Boolean(document.getElementById('modal-root').closeDialog
      || document.getElementById('confirm-root').closeDialog);
  }
  function opened() {
    if (entry) return;
    history.pushState({ homebaseDialog: true }, '');
    entry = true;
  }
  // Deferred: a dialog that opens another (or replaces itself) keeps the entry.
  function closed() {
    setTimeout(function () {
      if (!entry || anyOpen()) return;
      entry = false;
      // Only when it is still on top: a dialog that moved to another view left it behind.
      if (history.state && history.state.homebaseDialog) history.back();
    }, 0);
  }
  window.addEventListener('popstate', function () {
    if (!entry) return;
    entry = false;
    const confirmRoot = document.getElementById('confirm-root');
    const modalRoot = document.getElementById('modal-root');
    const top = confirmRoot.closeDialog ? confirmRoot : modalRoot;
    if (top.closeDialog) top.closeDialog({ fromBack: true });
    if (anyOpen()) opened();   // one Back, one dialog: the one underneath keeps an entry
  });
  return { opened: opened, closed: closed };
})();

Homebase.openDialog = function (options) {
  const root = document.getElementById(options.rootId || 'modal-root');
  if (root.closeDialog) root.closeDialog();   // one at a time in each root
  const returnFocus = options.returnFocus || document.activeElement;

  const overlay = document.createElement('div');
  overlay.className = 'modal-overlay';
  const dialog = document.createElement('div');
  dialog.className = options.wide ? 'modal modal-wide' : 'modal';
  dialog.setAttribute('role', options.role || 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  if (options.labelledBy) dialog.setAttribute('aria-labelledby', options.labelledBy);
  else dialog.setAttribute('aria-label', options.label);

  const closeButton = document.createElement('button');
  closeButton.type = 'button';
  closeButton.className = 'sheet-close';
  closeButton.setAttribute('aria-label', 'Close');
  closeButton.textContent = '×';   // phones only (shell.css): a full-screen sheet has no outside to tap
  closeButton.addEventListener('click', function () { close({ ask: true }); });

  function close(how) {
    if (root.closeDialog !== close) return;   // already closed
    if (how && (how.fromBack || how.ask) && options.unsaved && options.unsaved()) {
      if (how.fromBack) Homebase.dialogHistory.opened();   // stay open (and closable by Back) until they choose
      Homebase.confirm({
        title: 'Discard your changes?',
        message: 'You have edits that are not saved.',
        confirmLabel: 'Discard',
        onConfirm: function () { close(); },
      });
      return;
    }
    root.closeDialog = null;
    document.removeEventListener('keydown', onKey);
    root.innerHTML = '';
    if (options.onClose) options.onClose();
    if (returnFocus && typeof returnFocus.focus === 'function') returnFocus.focus();
    Homebase.dialogHistory.closed();
  }
  function onKey(event) {
    // One Escape closes one thing: a field that used it has called preventDefault,
    // and a confirm box on top of this dialog goes first.
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    const confirmRoot = document.getElementById('confirm-root');
    if (root !== confirmRoot && confirmRoot.firstChild) return;
    event.preventDefault();
    close({ ask: true });
  }

  document.addEventListener('keydown', onKey);
  overlay.addEventListener('mousedown', function (event) { if (event.target === overlay) close({ ask: true }); });
  dialog.appendChild(closeButton);
  overlay.appendChild(dialog);
  root.appendChild(overlay);
  root.closeDialog = close;
  Homebase.dialogHistory.opened();
  return { dialog: dialog, close: close };
};

// Start in a text field, except on touch screens, where that would pop up the
// on-screen keyboard: focus the dialog itself there and let a tap bring it up.
Homebase.focusField = function (dialog, field) {
  if (window.matchMedia('(pointer: coarse)').matches) {
    dialog.tabIndex = -1;
    dialog.focus({ preventScroll: true });
  } else if (field) {
    field.focus();
  }
};
