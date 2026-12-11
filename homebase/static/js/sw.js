/* Homebase service worker (served as /sw.js, scope "/"): phone notifications only.
   It caches nothing, so Homebase still needs the server to open. Safari
   revokes push for a site that receives one without showing it, so every
   push shows a notification. */

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (event) { event.waitUntil(self.clients.claim()); });

const ICON = '/static/Bold_Blue_HB_App_Icon_192x192.png?v=3';

function setBadge(count) {
  const nav = self.navigator;
  if (typeof count !== 'number' || !nav || !nav.setAppBadge) return Promise.resolve();
  return (count > 0 ? nav.setAppBadge(count) : nav.clearAppBadge()).catch(function () {});
}

self.addEventListener('push', function (event) {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (_err) {
    data = { body: event.data ? event.data.text() : '' };
  }
  const options = {
    body: data.body || 'You have a new notification.',
    icon: ICON,
    data: { url: data.url || '/' },
  };
  if (data.tag) options.tag = data.tag;
  event.waitUntil(Promise.all([
    // No title by default: the phone already shows the app's name above the text.
    // A title can't be empty, so a blank one stands in.
    self.registration.showNotification(data.title || ' ', options),
    setBadge(data.badge),
  ]));
});

// Only ever a path on this site: anything else opens the board.
function localUrl(raw) {
  try {
    const url = new URL(raw || '/', self.location.origin);
    return url.origin === self.location.origin ? url : new URL('/', self.location.origin);
  } catch (_err) {
    return new URL('/', self.location.origin);
  }
}

self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  const url = localUrl(event.notification.data && event.notification.data.url);
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (windows) {
    const open = windows.find(function (w) { return new URL(w.url).origin === self.location.origin; });
    if (open) {
      // The page opens the notification itself (see push.js), without reloading.
      open.postMessage({ type: 'homebase-open', url: url.pathname + url.search });
      return open.focus();
    }
    return self.clients.openWindow(url.href);
  }));
});

// The browser replaced the subscription. The page sends the new one to the
// server the next time Homebase opens (push.js reconcile); this worker has no
// CSRF token to do it.
self.addEventListener('pushsubscriptionchange', function (event) {
  const options = event.oldSubscription && event.oldSubscription.options;
  if (!options) return;
  event.waitUntil(self.registration.pushManager.subscribe(options).catch(function () {}));
});
