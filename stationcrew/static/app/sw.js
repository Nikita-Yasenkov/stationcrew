// Keeps the page's own files, so that it opens and explains how to start stationcrew when that isn't running.
// The server puts VERSION, FILES and TEXTS above this. While it answers, its files are always used, never the kept ones.
const NAME = "stationcrew ", CACHE = NAME + VERSION;
addEventListener("install", (e) => e.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(FILES.map((path) => new Request(path, { cache: "no-cache" })))).then(() => skipWaiting())));
addEventListener("activate", (e) => e.waitUntil(caches.keys().then((names) => Promise.all(names.filter((name) => name.startsWith(NAME) && name !== CACHE).map((name) => caches.delete(name)))).then(() => clients.claim())));
addEventListener("fetch", (e) => {
  const { origin, pathname } = new URL(e.request.url), page = e.request.mode === "navigate" && pathname === "/";
  if (e.request.method !== "GET" || origin !== location.origin || !(page || pathname.startsWith("/static/app/"))) return;   // chats and files are never kept
  e.respondWith(fetch(e.request).catch(async (error) => {
    const kept = await caches.match(pathname);
    if (kept) return kept;
    throw error;
  }));
});

// On another device of the user. The message that wakes it is empty, so nobody on the way can read anything.
async function tell() {
  let news = null;
  try {
    const res = await fetch("/api/news", { signal: AbortSignal.timeout(4000) });
    if (res.ok) news = await res.json();
  } catch { /* not reachable, for example without the VPN */ }
  // Something has to be shown each time and soon, or the browser takes the permission back.
  const show = (title, body, chat = "") => registration.showNotification(title, { body, tag: chat || "stationcrew", icon: "/static/app/logo/icon-192.png", data: { chat } });
  if (news) try { await (news.count ? navigator.setAppBadge?.(news.count) : navigator.clearAppBadge?.()); } catch { /* not every system has them */ }
  if (!news?.items.length) return show("stationcrew", TEXTS[news ? "nothing" : "away"]);
  // One for each chat: the latest of it.
  await Promise.all([...new Map(news.items.map((item) => [item.chat, item])).values()].slice(-4).map((item) => show(item.title, item.text, item.chat)));
}
addEventListener("push", (e) => e.waitUntil(tell()));
addEventListener("notificationclick", (e) => {
  const { chat } = e.notification.data || {};
  e.notification.close();
  e.waitUntil((async () => {
    const [open] = await clients.matchAll({ type: "window", includeUncontrolled: true });
    if (!open) { await clients.openWindow(chat ? `/#/chat/${chat}` : "/"); return; }
    await open.focus();
    if (chat) open.postMessage({ open: chat });
  })());
});
