/* GreenPulse AI / EcoPulse Service Worker: PWA Offline Fallback + Web Push Notification Delivery */

const SHELL_CACHE = "greenpulse-shell-v2";
const SHELL_ASSETS = ["/", "/offline.html", "/manifest.webmanifest", "/icons/icon-any.svg"];

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_ASSETS).catch(() => undefined))
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k !== SHELL_CACHE).map((k) => caches.delete(k)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  // Never serve stale cached environmental readings or alert feeds from SW
  if (url.pathname.startsWith("/api/")) return;

  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(async () => {
        const cachedOffline = await caches.match("/offline.html");
        return cachedOffline || caches.match("/");
      })
    );
  }
});

self.addEventListener("push", (event) => {
  let payload = {};
  if (event.data) {
    try {
      payload = event.data.json();
    } catch {
      payload = { title: "GREENPULSE AI – ENVIRONMENTAL ALERT", body: event.data.text() };
    }
  }

  const severity = String(payload.severity || "HIGH").toUpperCase();
  const title = payload.title || `GREENPULSE AI – ${severity} ENVIRONMENTAL ALERT`;
  const parts = [];
  if (payload.body) parts.push(payload.body);
  if (payload.action || payload.recommended_action) {
    parts.push(`Action: ${payload.action || payload.recommended_action}`);
  }
  const fullBody =
    parts.join("\n") || "Elevated environmental risk detected in your monitored region.";

  const targetUrl =
    payload.url || (payload.alert_id ? `/?tab=alerts&alertId=${payload.alert_id}` : "/?tab=alerts");

  const options = {
    body: fullBody,
    icon: payload.icon || "/icons/icon-any.svg",
    badge: payload.badge || "/icons/badge.svg",
    tag: payload.tag || `greenpulse-alert-${payload.alert_id || Date.now()}`,
    renotify: severity === "CRITICAL" || severity === "HIGH",
    requireInteraction: severity === "CRITICAL" || severity === "HIGH",
    vibrate: severity === "CRITICAL" ? [220, 90, 220, 90, 260] : [160, 80, 160],
    timestamp: payload.timestamp ? Date.parse(payload.timestamp) || Date.now() : Date.now(),
    data: {
      url: targetUrl,
      alertId: payload.alert_id || null,
      severity,
      category: payload.category || "environmental",
      locationName: payload.location_name || null,
    },
    actions: [
      { action: "open_alert", title: "View Alert Details" },
      { action: "dismiss", title: "Dismiss" },
    ],
  };

  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  if (event.action === "dismiss") return;

  const notifData = event.notification.data || {};
  const targetPath = notifData.url || "/?tab=alerts";
  const resolvedUrl = new URL(targetPath, self.location.origin).href;

  event.waitUntil(
    self.clients
      .matchAll({ type: "window", includeUncontrolled: true })
      .then(async (clientList) => {
        for (const client of clientList) {
          if ("focus" in client) {
            await client.focus();
            client.postMessage({
              type: "ECOPULSE_NOTIFICATION_CLICK",
              alertId: notifData.alertId || null,
              url: targetPath,
            });
            return undefined;
          }
        }
        if (self.clients.openWindow) {
          return self.clients.openWindow(resolvedUrl);
        }
        return undefined;
      })
  );
});
