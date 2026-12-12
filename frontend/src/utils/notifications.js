/* Web Push API, VAPID key encoding, Service Worker & PWA Notification Manager. */

const DELIVERED_KEY = "ecopulse_browser_notified_ids";
let swRegistrationPromise = null;

export function getBrowserNotificationState() {
  if (typeof window === "undefined") {
    return {
      supported: false,
      pushSupported: false,
      permission: "unsupported",
      serviceWorkerSupported: false,
      isIos: false,
      isStandalone: false,
      needsIosInstallFirst: false,
    };
  }
  const notifSupported = "Notification" in window;
  const swSupported = "serviceWorker" in navigator;
  const pushSupported = swSupported && "PushManager" in window;
  const ua = (navigator.userAgent || "").toLowerCase();
  const isIos = /iphone|ipad|ipod/.test(ua);
  const isStandalone =
    window.matchMedia?.("(display-mode: standalone)")?.matches ||
    window.navigator.standalone === true;

  return {
    supported: notifSupported && swSupported,
    pushSupported: notifSupported && pushSupported,
    permission: notifSupported ? Notification.permission : "unsupported",
    serviceWorkerSupported: swSupported,
    isIos,
    isStandalone,
    needsIosInstallFirst: isIos && !isStandalone,
  };
}

export function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; i += 1) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

function arrayBufferToBase64Url(buffer) {
  if (!buffer) return "";
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return window.btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export async function hashEndpointPrefix(endpoint) {
  if (!endpoint || typeof window === "undefined") return "";
  try {
    if (window.crypto?.subtle) {
      const encoded = new TextEncoder().encode(endpoint.trim());
      const digest = await window.crypto.subtle.digest("SHA-256", encoded);
      return Array.from(new Uint8Array(digest))
        .map((b) => b.toString(16).padStart(2, "0"))
        .join("")
        .slice(0, 24);
    }
  } catch {
    // fallback if subtle crypto unavailable on non-HTTPS localhost edge case
  }
  return "";
}

export async function registerNotificationServiceWorker() {
  if (typeof window === "undefined" || !("serviceWorker" in navigator)) {
    return null;
  }
  if (!swRegistrationPromise) {
    swRegistrationPromise = navigator.serviceWorker
      .register("/sw.js")
      .catch(() => null);
  }
  return swRegistrationPromise;
}

export async function getExistingPushSubscription() {
  const state = getBrowserNotificationState();
  if (!state.pushSupported) return null;
  const reg = await registerNotificationServiceWorker();
  if (!reg) return null;
  try {
    const readyReg = (await navigator.serviceWorker.ready) || reg;
    return await readyReg.pushManager.getSubscription();
  } catch {
    return null;
  }
}

export async function requestBrowserNotificationPermission() {
  const state = getBrowserNotificationState();
  if (!state.supported) {
    return { status: "unsupported", registration: null };
  }
  if (state.permission === "denied") {
    return { status: "denied", registration: null };
  }
  const reg = await registerNotificationServiceWorker();
  if (Notification.permission === "granted") {
    return { status: "granted", registration: reg };
  }
  const result = await Notification.requestPermission();
  return { status: result, registration: result === "granted" ? reg : null };
}

export async function subscribeToWebPush(vapidPublicKey) {
  const state = getBrowserNotificationState();
  if (state.needsIosInstallFirst) {
    throw new Error(
      "On iPhone/iPad, tap Share → Add to Home Screen first, then open the installed GreenPulse app to enable phone notifications."
    );
  }
  if (!state.supported || !state.pushSupported) {
    throw new Error(
      "Web Push API or Service Workers are not supported on this browser."
    );
  }
  if (!vapidPublicKey) {
    throw new Error(
      "Server VAPID public key is unconfigured. Configure VAPID_PUBLIC_KEY in backend/.env first."
    );
  }

  const reg = await registerNotificationServiceWorker();
  if (!reg) {
    throw new Error("Could not register GreenPulse Service Worker (/sw.js).");
  }
  const readyReg = (await navigator.serviceWorker.ready) || reg;

  if (Notification.permission === "denied") {
    throw new Error(
      "Notification permission is blocked in browser settings. Enable Notifications for this site and retry."
    );
  }

  let permission = Notification.permission;
  if (permission !== "granted") {
    permission = await Notification.requestPermission();
  }
  if (permission !== "granted") {
    throw new Error(
      permission === "denied"
        ? "Notification permission was denied. Enable notifications in browser site settings if you change your mind."
        : "Notification permission prompt was dismissed."
    );
  }

  let subscription = await readyReg.pushManager.getSubscription();
  if (!subscription) {
    subscription = await readyReg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(vapidPublicKey),
    });
  }

  const subJson = typeof subscription.toJSON === "function" ? subscription.toJSON() : {};
  const p256dh =
    subJson?.keys?.p256dh || arrayBufferToBase64Url(subscription.getKey?.("p256dh"));
  const auth =
    subJson?.keys?.auth || arrayBufferToBase64Url(subscription.getKey?.("auth"));

  if (!subscription.endpoint || !p256dh || !auth) {
    throw new Error("Browser returned an incomplete Web Push subscription payload.");
  }

  return {
    endpoint: subscription.endpoint,
    keys: { p256dh, auth },
    subscription,
  };
}

export async function unsubscribeFromWebPush() {
  const existing = await getExistingPushSubscription();
  if (!existing) return null;
  const endpoint = existing.endpoint;
  await existing.unsubscribe();
  return endpoint;
}

function getAlreadyDispatchedIds() {
  try {
    const raw = sessionStorage.getItem(DELIVERED_KEY);
    if (raw) return new Set(JSON.parse(raw));
  } catch {
    // ignore storage limits
  }
  return new Set();
}

function markDispatchedId(alertId) {
  try {
    const ids = Array.from(getAlreadyDispatchedIds());
    if (!ids.includes(alertId)) ids.push(alertId);
    sessionStorage.setItem(DELIVERED_KEY, JSON.stringify(ids.slice(-60)));
  } catch {
    // ignore storage limits
  }
}

export async function deliverBrowserNotificationForAlert(alert, { enabled = false } = {}) {
  if (!enabled || !alert || !alert.id) return false;
  const state = getBrowserNotificationState();
  if (!state.supported || state.permission !== "granted") return false;

  const delivered = getAlreadyDispatchedIds();
  if (delivered.has(alert.id)) return false;

  const reg = await registerNotificationServiceWorker();
  if (!reg || typeof reg.showNotification !== "function") return false;

  try {
    await reg.showNotification(`[${alert.severity}] ${alert.title}`, {
      body: `${alert.location_name}: ${alert.explanation?.slice(0, 140) || ""}`,
      icon: "/icons/icon-any.svg",
      badge: "/icons/badge.svg",
      tag: `ecopulse-alert-${alert.id}`,
      renotify: false,
      data: { url: `/?tab=alerts&alertId=${alert.id}`, alertId: alert.id },
    });
    markDispatchedId(alert.id);
    return true;
  } catch {
    return false;
  }
}
