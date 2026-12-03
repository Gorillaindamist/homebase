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
// Returns { dialog, close }.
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

  function close() {
    if (root.closeDialog !== close) return;   // already closed
    root.closeDialog = null;
    document.removeEventListener('keydown', onKey);
    root.innerHTML = '';
    if (options.onClose) options.onClose();
    if (returnFocus && typeof returnFocus.focus === 'function') returnFocus.focus();
  }
  function onKey(event) {
    // One Escape closes one thing: a field that used it has called preventDefault,
    // and a confirm box on top of this dialog goes first.
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    const confirmRoot = document.getElementById('confirm-root');
    if (root !== confirmRoot && confirmRoot.firstChild) return;
    event.preventDefault();
    close();
  }

  document.addEventListener('keydown', onKey);
  overlay.addEventListener('mousedown', function (event) { if (event.target === overlay) close(); });
  overlay.appendChild(dialog);
  root.appendChild(overlay);
  root.closeDialog = close;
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
