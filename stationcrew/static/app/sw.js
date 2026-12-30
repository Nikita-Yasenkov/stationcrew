// Keeps the page's own files, so that it opens and explains how to start stationcrew when that isn't running.
// The server puts VERSION and FILES above this. While it answers, its files are always used, never the kept ones.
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
