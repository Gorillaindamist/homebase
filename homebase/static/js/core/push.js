/* Phone notifications in the browser: the service worker, this device's
   subscription, opening a tapped notification, and the app icon badge.
   The server side is features/push.py; the controls are in Profile.

   localStorage 'homebase.push' remembers {user, device} for this browser: who
   turned notifications on here, and the server's id for this device. */
window.Homebase = window.Homebase || {};

Homebase.push = (function () {
  const STORE = 'homebase.push';
  const CHECKED = 'homebase.push.checked';
  const RECONCILE_EVERY_MS = 10 * 60 * 1000;
  let config = null;

  function supported() {
    return window.isSecureContext && 'serviceWorker' in navigator && 'PushManager' in window
      && 'Notification' in window;
  }

  function isIOS() {
    return /iPhone|iPad|iPod/.test(navigator.userAgent)
      || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  }

  function standalone() {
    return (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches)
      || navigator.standalone === true;
  }

  function saved() {
    try { return JSON.parse(localStorage.getItem(STORE) || 'null'); } catch (_e) { return null; }
  }
  function save(value) {
    try {
      if (value) localStorage.setItem(STORE, JSON.stringify(value)); else localStorage.removeItem(STORE);
    } catch (_e) { /* private mode: reconcile just does less */ }
  }

  function deviceLabel() {
    const ua = navigator.userAgent;
    if (/iPhone/.test(ua)) return 'iPhone';
    if (/iPad/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)) return 'iPad';
    if (/Android/.test(ua)) return 'Android';
    if (/Windows/.test(ua)) return 'Windows';
    if (/Mac/.test(ua)) return 'Mac';
    return 'Browser';
  }

  function keyBytes(base64url) {
    const pad = '='.repeat((4 - base64url.length % 4) % 4);
    const raw = atob((base64url + pad).replace(/-/g, '+').replace(/_/g, '/'));
    const out = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }

  async function registration() {
    if (!supported()) return null;
    try {
      return await navigator.serviceWorker.register('/sw.js', { scope: '/' });
    } catch (_err) {
      return null;  // e.g. an untrusted certificate: the Profile hint explains
    }
  }

  async function currentSubscription() {
    const reg = await registration();
    return reg ? reg.pushManager.getSubscription() : null;
  }

  async function loadConfig() {
    config = await Homebase.api.request('GET', '/api/push/config');
    return config;
  }

  function subscriptionBody(sub, extra) {
    const json = sub.toJSON();
    return Object.assign({ endpoint: json.endpoint, keys: json.keys }, extra || {});
  }

  /* Why this browser can't turn notifications on, or '' if it can. */
  function blocker() {
    if (!window.isSecureContext) {
      return 'Phone notifications need Homebase on a trusted https:// address. '
        + 'See “iPhone notifications” in the README.';
    }
    if (isIOS() && !standalone()) {
      return 'On iPhone, tap Share → Add to Home Screen, then open Homebase from the Home Screen and come back here.';
    }
    if (!supported()) return 'This browser can’t get notifications from websites.';
    if (Notification.permission === 'denied') {
      return 'Notifications are blocked for Homebase. Allow them in your device’s settings, then try again.';
    }
    if (config && !config.enabled) return config.reason || 'Phone notifications are off on this server.';
    return '';
  }

  /* Call straight from a tap: iOS only asks for permission during one. */
  async function enable(hideContent) {
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') throw new Error('Notifications weren’t allowed.');
    if (!config || !config.enabled) await loadConfig();
    if (!config.enabled) throw new Error(config.reason || 'Phone notifications are off on this server.');
    const reg = await registration();
    if (!reg) throw new Error('This browser couldn’t start notifications. Is the address trusted https?');
    await navigator.serviceWorker.ready;
    let sub = await reg.pushManager.getSubscription();
    if (sub) {
      // Made with another key (the server's key was replaced): start over.
      const old = sub.options && sub.options.applicationServerKey;
      const wanted = keyBytes(config.public_key);
      if (old && !sameBytes(new Uint8Array(old), wanted)) { await sub.unsubscribe(); sub = null; }
    }
    if (!sub) {
      sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(config.public_key) });
    }
    const device = await Homebase.api.request('POST', '/api/push/subscribe',
      subscriptionBody(sub, { label: deviceLabel(), hide_content: !!hideContent }));
    save({ user: Homebase.state.user.id, device: device.id });
    return device;
  }

  function sameBytes(a, b) {
    if (a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
    return true;
  }

  /* Turn notifications off on this browser. */
  async function disable() {
    const mine = saved();
    if (mine && mine.device) {
      try { await Homebase.api.request('DELETE', '/api/push/devices/' + mine.device); } catch (_e) { /* gone already */ }
    }
    await forget();
  }

  /* Signing out: the server drops this device; the browser drops its subscription. */
  async function forget() {
    save(null);
    try {
      const sub = await currentSubscription();
      if (sub) await sub.unsubscribe();
    } catch (_e) { /* nothing to undo */ }
    setBadge(0);
  }

  function thisDevice() {
    const mine = saved();
    return mine && Homebase.state.user && mine.user === Homebase.state.user.id ? mine.device : null;
  }

  /* Make the server's list match this browser. Runs on load and on resume.
     The account checks happen every time; the server round trip at most every
     RECONCILE_EVERY_MS (kept across reloads, so reopening the app often doesn't
     use up the server's rate limit). */
  async function reconcile(force) {
    if (!supported() || !Homebase.state.user) return;
    try {
      const me = Homebase.state.user.id;
      const mine = saved();
      const sub = await currentSubscription();
      if (!mine || mine.user !== me) {
        // Nobody turned it on here, or someone else did and another account is
        // signed in now: never deliver one person's alerts to another. The old
        // subscription stops working and the server forgets it on the next send.
        if (sub) await sub.unsubscribe();
        save(null);
        return;
      }
      if (!sub || Notification.permission !== 'granted') {
        try { await Homebase.api.request('DELETE', '/api/push/devices/' + mine.device); } catch (_e) { /* gone */ }
        if (sub) await sub.unsubscribe();
        save(null);
        return;
      }
      let last = 0;
      try { last = Number(localStorage.getItem(CHECKED)) || 0; } catch (_e) { /* private mode */ }
      if (!force && Date.now() - last < RECONCILE_EVERY_MS) return;
      try { localStorage.setItem(CHECKED, String(Date.now())); } catch (_e) { /* private mode */ }
      if (!config) await loadConfig();
      if (!config.enabled) return;
      // An upsert: re-adds this device if the server lost it, and follows a changed endpoint.
      const device = await Homebase.api.request('POST', '/api/push/subscribe', subscriptionBody(sub));
      if (device.id !== mine.device) {
        try { await Homebase.api.request('DELETE', '/api/push/devices/' + mine.device); } catch (_e) { /* gone */ }
      }
      save({ user: me, device: device.id });
    } catch (_err) {
      /* tried again next time */
    }
  }

  function setBadge(count) {
    if (!navigator.setAppBadge) return;
    (count > 0 ? navigator.setAppBadge(count) : navigator.clearAppBadge()).catch(function () {});
  }

  /* Open what a tapped notification points at: "/?notification=ID". */
  async function openNotification(id) {
    try {
      const result = await Homebase.api.getNotifications(100);
      const item = (result.items || []).find(function (n) { return n.id === id; });
      if (!item) {
        document.getElementById('notif-button').click();  // pruned or hidden: show the bell instead
        return;
      }
      if (!item.read_at) {
        Homebase.api.markNotificationsRead([item.id]).then(function () {
          Homebase.notifications.poll();
        }, function () {});
      }
      Homebase.notifications.openItem(item);
    } catch (_err) {
      /* the bell still has it */
    }
  }

  function idFrom(search) {
    const raw = new URLSearchParams(search || '').get('notification');
    const id = raw && /^\d{1,12}$/.test(raw) ? Number(raw) : null;
    return id;
  }

  /* After the board has loaded: handle a notification tap that opened the app. */
  function handleLaunch() {
    const id = idFrom(location.search);
    if (location.search) history.replaceState(null, '', location.pathname + location.hash);
    if (id) openNotification(id);
  }

  function wire() {
    if (!supported()) return;
    registration();
    navigator.serviceWorker.addEventListener('message', function (event) {
      const data = event.data || {};
      if (data.type !== 'homebase-open' || typeof data.url !== 'string') return;
      const id = idFrom(data.url.split('?')[1]);
      if (id) openNotification(id);
    });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') reconcile(false);
    });
    reconcile(false);
  }

  return {
    supported: supported, standalone: standalone, isIOS: isIOS, blocker: blocker, loadConfig: loadConfig,
    enable: enable, disable: disable, forget: forget, thisDevice: thisDevice, reconcile: reconcile,
    setBadge: setBadge, handleLaunch: handleLaunch, wire: wire,
    config: function () { return config; },
  };
})();
