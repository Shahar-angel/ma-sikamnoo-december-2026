// Service worker: Web Push and the tap on a notification, nothing else. It caches NOTHING (no offline copy of the app and no API responses),
// so a new version of the app is always the one that opens. Served from the root so its scope is the whole app.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { /* a payload that is not JSON: the generic line below */ }
  const text = (v, n) => (typeof v === "string" ? v.slice(0, n) : "");
  e.waitUntil(self.registration.showNotification("מה סיכמנו", {
    body: text(d.body, 200) || "יש חדש באפליקציה", lang: "he", dir: "rtl", tag: text(d.tag, 64) || "ms",
    icon: "/assets/icon-192.png", badge: "/assets/icon-192.png", data: { url: text(d.url, 200) },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const raw = e.notification.data && e.notification.data.url;
  const url = typeof raw === "string" && /^\/pages\/[\w.-]+\.html(\?[\w=&-]*)?$/.test(raw) ? raw : "/pages/home.html"; // only a page of this app, never an address from the payload
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(async (all) => {
    for (const c of all) { if ("focus" in c) { try { await c.navigate(url); } catch { /* a page that cannot navigate: open a new one */ continue; } return c.focus(); } }
    return self.clients.openWindow(url);
  }));
});
