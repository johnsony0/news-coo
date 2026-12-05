// News Coo offline cache (copied to site/sw.js by render.py).
//
// Pages: network first, so you always get the newest edition when online;
// the cached copy is only used when the network fails. Opening any page also
// saves every section of that edition (the page sends their links below), so
// you can tap through the sections offline.
//
// Lives in the browser's Cache Storage for this site, never on a server.
// It holds the undated pages (index.html, world.html ...), which each night's
// edition overwrites, plus dated pages, which are dropped after KEEP_DAYS.
// Clearing the site's data in the browser removes it all; a new CACHE name
// here makes every browser drop the old cache on its next visit.
const CACHE = "newscoo-pages-v1";
const KEEP_DAYS = 7;

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name !== CACHE) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});

const isPage = (url) =>
  url.origin === self.location.origin &&
  (url.pathname.endsWith(".html") || url.pathname.endsWith("/"));

// Strip ?query and #hash so each page has one cache entry.
const key = (url) => url.origin + url.pathname;

async function save(cache, url) {
  const res = await fetch(url, { cache: "no-cache" });
  if (res.ok) await cache.put(key(new URL(url)), res);
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || !isPage(url)) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    try {
      const res = await fetch(req);
      if (res.ok) cache.put(key(url), res.clone());
      return res;
    } catch (err) {
      const hit = await cache.match(key(url)) ||
        (url.pathname.endsWith("/") && await cache.match(key(new URL("index.html", url))));
      if (hit) return hit;
      return new Response(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>" +
        "<title>Offline · News Coo</title><body style='font:16px system-ui;padding:2em'>" +
        "<h1>You're offline</h1><p>This page wasn't saved. Pages from editions you've " +
        "opened are kept for reading offline; <a href='index.html'>try the latest one</a>.</p>",
        { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } });
    }
  })());
});

// The page sends {save: [urls]}: its edition's section pages and the archive.
self.addEventListener("message", (event) => {
  const urls = event.data && event.data.save;
  if (!Array.isArray(urls)) return;
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    await Promise.all(urls
      .map((u) => new URL(u, self.location.href))
      .filter(isPage)
      .map((u) => save(cache, u.href).catch(() => {})));
    await trim(cache);
  })());
});

// Drop dated pages (2026-12-03.html, 2026-12-03-world.html) older than KEEP_DAYS.
async function trim(cache) {
  const cutoff = Date.now() - KEEP_DAYS * 864e5;
  for (const req of await cache.keys()) {
    const m = new URL(req.url).pathname.match(/(\d{4}-\d{2}-\d{2})[^/]*\.html$/);
    if (m && Date.parse(m[1]) < cutoff) await cache.delete(req);
  }
}
