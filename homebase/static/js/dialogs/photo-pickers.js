/* Profile's photo pickers (dialogs/profile.js):
   - crop(file): drag and zoom a photo inside the round frame your avatar shows,
     with a live preview at icon size; resolves to a square JPEG Blob, or null.
   - chooseBackground(): pick a photo from Collections as your background.
   Both open on top of the Profile dialog. */
window.Homebase = window.Homebase || {};

Homebase.photoPickers = (function () {
  const OUT_PX = 512;   // what's sent; the server keeps 256 px

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(className, text, action) {
    const b = el('button', className, text);
    b.type = 'button';
    b.addEventListener('click', action);
    return b;
  }

  function crop(file) {
    return new Promise(function (resolve) {
      let settled = false;
      function finish(value) { if (!settled) { settled = true; resolve(value); } }
      const { dialog, close } = Homebase.openDialog({
        label: 'Crop your photo', rootId: 'confirm-root',
        onClose: function () { URL.revokeObjectURL(img.src); finish(null); },
      });
      dialog.classList.add('crop-dialog');
      const stage = el('div', 'crop-stage');
      const img = el('img', 'crop-image');
      img.alt = '';
      img.draggable = false;
      stage.append(img, el('div', 'crop-ring'));
      const zoom = el('input', 'crop-zoom');
      zoom.type = 'range';
      zoom.min = '1';
      zoom.max = '4';
      zoom.step = '0.01';
      zoom.value = '1';
      zoom.setAttribute('aria-label', 'Zoom');
      const previews = el('div', 'crop-previews');
      const big = el('canvas', 'crop-preview');
      const small = el('canvas', 'crop-preview is-small');
      big.width = big.height = 128;
      small.width = small.height = 68;
      previews.append(big, small, el('span', 'status-note', 'How it will look'));
      const error = el('p', 'category-error');
      error.setAttribute('role', 'alert');
      const use = button('btn btn-primary', 'Use photo', function () {
        const out = el('canvas');
        out.width = out.height = OUT_PX;
        draw(out);
        out.toBlob(function (blob) { finish(blob); close(); }, 'image/jpeg', 0.9);
      });
      use.disabled = true;
      const actions = el('div', 'form-actions');
      actions.append(button('btn', 'Cancel', close), use);
      dialog.append(el('h2', '', 'Crop your photo'),
        el('p', 'status-note', 'Drag to move it, and zoom to fit your face in the circle.'),
        stage, zoom, previews, error, actions);

      // The image's place in the square stage: scale (stage px per image px) and its top-left corner.
      let size = 0, base = 1, x = 0, y = 0;
      function scale() { return base * Number(zoom.value); }
      function clamp() {
        const w = img.naturalWidth * scale(), h = img.naturalHeight * scale();
        x = Math.min(0, Math.max(size - w, x));
        y = Math.min(0, Math.max(size - h, y));
      }
      function place() {
        clamp();
        img.style.width = img.naturalWidth * scale() + 'px';
        img.style.transform = 'translate(' + x + 'px, ' + y + 'px)';
        draw(big);
        draw(small);
      }
      // The part inside the stage, onto a square canvas (a circle for the previews).
      function draw(canvas) {
        const c = canvas.getContext('2d');
        const s = scale();
        c.clearRect(0, 0, canvas.width, canvas.height);
        c.save();
        if (canvas === big || canvas === small) {   // the upload itself stays square
          c.beginPath();
          c.arc(canvas.width / 2, canvas.height / 2, canvas.width / 2, 0, Math.PI * 2);
          c.clip();
        }
        c.drawImage(img, -x / s, -y / s, size / s, size / s, 0, 0, canvas.width, canvas.height);
        c.restore();
      }

      img.onload = function () {
        size = stage.clientWidth;
        base = size / Math.min(img.naturalWidth, img.naturalHeight);
        x = (size - img.naturalWidth * base) / 2;
        y = (size - img.naturalHeight * base) / 2;
        use.disabled = false;
        place();
      };
      img.onerror = function () {
        error.textContent = 'This browser can’t open that photo. Try a JPEG or PNG.';
      };
      img.src = URL.createObjectURL(file);

      // Zoom around the middle of the circle.
      let lastScale = 1;
      zoom.addEventListener('input', function () {
        const before = base * lastScale, after = scale();
        x = size / 2 - (size / 2 - x) * after / before;
        y = size / 2 - (size / 2 - y) * after / before;
        lastScale = Number(zoom.value);
        place();
      });
      let drag = null;
      stage.addEventListener('pointerdown', function (event) {
        drag = { px: event.clientX, py: event.clientY, x: x, y: y };
        stage.setPointerCapture(event.pointerId);
      });
      stage.addEventListener('pointermove', function (event) {
        if (!drag) return;
        x = drag.x + event.clientX - drag.px;
        y = drag.y + event.clientY - drag.py;
        place();
      });
      stage.addEventListener('pointerup', function () { drag = null; });
      stage.addEventListener('pointercancel', function () { drag = null; });
      zoom.focus();
    });
  }

  // Every photo you can see, a folder at a time; tapping one makes it your background.
  async function chooseBackground() {
    const { dialog, close } = Homebase.openDialog({ label: 'Choose a background', rootId: 'confirm-root', wide: true });
    const select = el('select');
    select.setAttribute('aria-label', 'Folder');
    const grid = el('div', 'col-photos bg-pick-grid');
    const error = el('p', 'category-error');
    error.setAttribute('role', 'alert');
    const actions = el('div', 'form-actions');
    actions.append(button('btn', 'Cancel', close));
    dialog.append(el('h2', '', 'Choose a background'), select, grid, error, actions);
    let folders;
    try { folders = (await Homebase.api.request('GET', '/api/collections')).folders.filter(function (f) { return f.photo_count; }); } catch (err) {
      error.textContent = err.message;
      return;
    }
    if (!folders.length) {
      select.hidden = true;
      grid.append(el('p', 'auto-empty', 'No photos yet. Add some in Collections first.'));
      return;
    }
    folders.forEach(function (f) { select.add(new Option(f.name + ' (' + f.photo_count + ')', f.id)); });
    async function fill() {
      grid.innerHTML = '';
      try {
        const photos = (await Homebase.api.request('GET', '/api/collections/' + select.value)).photos;
        photos.forEach(function (p) {
          const tile = button('col-photo', '', async function () {
            try {
              await Homebase.collections.setBackground(p.id);
              Homebase.toast('Background set');
              close();
            } catch (err) { error.textContent = err.message; }
          });
          tile.setAttribute('aria-label', 'Use ' + p.name);
          const img = el('img');
          img.src = '/api/photos/' + p.id + '/thumb';
          img.alt = '';
          img.loading = 'lazy';
          tile.append(img);
          grid.append(tile);
        });
      } catch (err) { error.textContent = err.message; }
    }
    select.addEventListener('change', fill);
    fill();
    select.focus();
  }

  return { crop: crop, chooseBackground: chooseBackground };
})();
