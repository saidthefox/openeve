// The same server (src/index.js), run on a machine of your own instead of on Cloudflare Workers:
//   node node.mjs            (Node 22.5 or newer: it uses Node's built-in SQLite)
// The record is one SQLite file. Settings, all optional:
//   OPENEVE_DB     the file (default ./data/openeve.db; made, and brought up to date, on start)
//   PORT, HOST     where to listen (default 8787 on 127.0.0.1)
//   OPENEVE_SNAPSHOTS  "0" for no daily copy of the record in snapshots/ beside it (the last seven are kept)
//   OPENEVE_FREEPORTS  a file listing the structures open to all (default freeports.json beside the database; see README)
//   OPENEVE_SITE   "0" to answer /v1 and /data only and leave the website's files to something else
// Nothing here is needed on Cloudflare; `wrangler deploy` never reads this file.
// It gives src/index.js the three things Workers gave it: a database with D1's calls, a cache, and the hourly call.
import http from "node:http";
import { DatabaseSync } from "node:sqlite";
import { mkdirSync, readFileSync, readdirSync, existsSync, statSync, rmSync } from "node:fs";
import { dirname, extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const FILE = resolve(process.env.OPENEVE_DB || join(HERE, "data", "openeve.db"));
const PORT = Number(process.env.PORT || 8787), HOST = process.env.HOST || "127.0.0.1";
const STALE = 86400;
const SITE = process.env.OPENEVE_SITE === "0" ? null : join(HERE, "site");

// ---- the database, with the calls src/index.js makes on D1: prepare().bind().all() / first() / run(), and batch()
mkdirSync(dirname(FILE), { recursive: true });
const db = new DatabaseSync(FILE);
db.exec("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA busy_timeout=5000;");

// database changes, in order; the table has the name and shape wrangler gives it, so a copy taken from D1 carries on from where it was
db.exec("CREATE TABLE IF NOT EXISTS d1_migrations (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)");
const applied = new Set(db.prepare("SELECT name FROM d1_migrations").all().map(r => r.name));
for (const name of readdirSync(join(HERE, "migrations")).filter(n => n.endsWith(".sql")).sort()) {
  if (applied.has(name)) continue;
  db.exec("BEGIN");
  try {
    db.exec(readFileSync(join(HERE, "migrations", name), "utf8"));
    db.prepare("INSERT INTO d1_migrations (name) VALUES (?)").run(name);
    db.exec("COMMIT");
    console.log("applied", name);
  } catch (e) { db.exec("ROLLBACK"); throw e; }
}

const plain = v => (typeof v === "boolean" ? Number(v) : v === undefined ? null : v);
const made = new Map();                              // prepared statements, kept by their text
const stmt = sql => { let s = made.get(sql); if (!s) { if (made.size > 500) made.clear(); made.set(sql, (s = db.prepare(sql))); } return s; };
class Statement {
  constructor(sql, args = []) { this.sql = sql; this.args = args; }
  bind(...args) { return new Statement(this.sql, args.map(plain)); }
  allNow() { return { success: true, results: stmt(this.sql).all(...this.args), meta: {} }; }
  runNow() {
    const s = stmt(this.sql);
    if (/^\s*(SELECT|WITH|PRAGMA)\b/i.test(this.sql)) return this.allNow();
    const r = s.run(...this.args);
    return { success: true, results: [], meta: { changes: Number(r.changes), last_row_id: Number(r.lastInsertRowid) } };
  }
  async all() { return this.allNow(); }
  async run() { return this.runNow(); }
  async first(column) {
    const row = stmt(this.sql).get(...this.args);
    return row === undefined ? null : column ? row[column] : row;
  }
  async raw() { return stmt(this.sql).all(...this.args).map(r => Object.values(r)); }
}
const DB = {
  prepare: sql => new Statement(sql),
  async batch(list) {                                // all or nothing, as on D1
    db.exec("BEGIN");
    try { const out = list.map(s => s.runNow()); db.exec("COMMIT"); return out; }
    catch (e) { db.exec("ROLLBACK"); throw e; }
  },
  async exec(sql) { db.exec(sql); return { count: 0 }; },
};

// ---- the cache: answers kept in memory for as long as their own cache-control says
const shelf = new Map();
const keyOf = k => (typeof k === "string" ? k : k.url);
globalThis.caches = { default: {
  async match(k) {
    const hit = shelf.get(keyOf(k));
    if (!hit) return undefined;
    if (hit.until < Date.now()) { shelf.delete(keyOf(k)); return undefined; }
    return new Response(hit.body, { status: hit.status, headers: hit.headers });
  },
  async put(k, res) {
    const cc = res.headers.get("cache-control") || "";
    const age = Number((/s-maxage=(\d+)/.exec(cc) || /max-age=(\d+)/.exec(cc) || [])[1] || 0);
    if (!age || res.status !== 200) return;
    if (shelf.size > 5000) for (const [key, v] of shelf) if (v.until < Date.now() || shelf.size > 4000) shelf.delete(key);
    shelf.set(keyOf(k), { until: Date.now() + age * 1000, status: res.status, headers: [...res.headers], body: await res.arrayBuffer() });
  },
} };

const { default: worker } = await import("./src/index.js");
const { putFreeports } = await import("./src/feeds.js");
const env = { DB, TOTALS_SECONDS: process.env.TOTALS_SECONDS || "60" };       // counting every row costs nothing here: totals a minute old at most
const later = () => ({ waitUntil: p => { Promise.resolve(p).catch(e => console.error("after the answer:", e && e.message || e)); }, passThroughOnException() {} });

// ---- the website's files (what Workers' assets did): a known file, or index.html for any other path
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8" };
function file(url) {
  let p = normalize(join(SITE, decodeURIComponent(url.pathname)));
  if (!p.startsWith(SITE) || !existsSync(p) || !statSync(p).isFile()) p = join(SITE, "index.html");
  const page = p.endsWith("index.html");
  // files are asked for with ?v=N and never change under one N; the page that names N is kept a minute at most
  return new Response(readFileSync(p), { headers: { "content-type": TYPES[extname(p)] || "application/octet-stream",
    "cache-control": page ? "public, max-age=60" : url.searchParams.has("v") ? "public, max-age=31536000, immutable" : "public, max-age=300" } });
}

const body = req => new Promise((ok, bad) => {
  const parts = []; let size = 0;
  req.on("data", c => { size += c.length; if (size > 2e6) { bad(new Error("too large")); req.destroy(); } else parts.push(c); });
  req.on("end", () => ok(Buffer.concat(parts))); req.on("error", bad);
});

http.createServer(async (req, res) => {
  try {
    const proto = req.headers["x-forwarded-proto"] || "http";
    const url = new URL(req.url, `${proto}://${req.headers.host || "localhost"}`);
    const own = url.pathname.startsWith("/v1/") || url.pathname.startsWith("/data/");
    let out;
    if (!own) out = SITE && (req.method === "GET" || req.method === "HEAD") ? file(url) : new Response("not found", { status: 404 });
    else {
      const headers = new Headers();
      for (const [k, v] of Object.entries(req.headers)) if (v != null) headers.set(k, Array.isArray(v) ? v.join(", ") : v);
      const has = req.method !== "GET" && req.method !== "HEAD";
      out = await worker.fetch(new Request(url, { method: req.method, headers, body: has ? await body(req) : undefined }), env, later());
    }
    const buf = Buffer.from(await out.arrayBuffer());
    const h = {}; for (const [k, v] of out.headers) h[k] = v;
    // a cache in front (a CDN) may go on giving its last copy for a day when this machine cannot be reached
    if (/^public\b/.test(h["cache-control"] || "") && !/stale-if-error/.test(h["cache-control"])) h["cache-control"] += `, stale-if-error=${STALE}`;
    res.writeHead(out.status, h); res.end(req.method === "HEAD" ? undefined : buf);
  } catch (e) {
    console.error(req.method, req.url, e && e.message || e);
    if (!res.headersSent) res.writeHead(500, { "content-type": "application/json" });
    res.end('{"error":"server error"}');
  }
}).listen(PORT, HOST, () => console.log(`OpenEVE record on http://${HOST}:${PORT}  (database ${FILE})`));

// ---- once an hour, at seven minutes past: what the Worker's schedule did
// ---- once a day: a clean copy of the record beside it (snapshots/), the last seven kept. A copy of the live file
// taken by a backup program can catch it mid-write; these cannot.
const SNAPS = process.env.OPENEVE_SNAPSHOTS === "0" ? null : join(dirname(FILE), "snapshots");
function snapshot() {
  if (!SNAPS) return;
  const to = join(SNAPS, `openeve-${new Date().toISOString().slice(0, 10)}.db`);
  if (existsSync(to)) return;
  mkdirSync(SNAPS, { recursive: true });
  db.exec(`VACUUM INTO '${to.replace(/'/g, "''")}'`);
  for (const old of readdirSync(SNAPS).filter(n => /^openeve-\d{4}-\d\d-\d\d\.db$/.test(n)).sort().slice(0, -7)) rmSync(join(SNAPS, old), { force: true });
  console.log("snapshot", to);
}
const daily = () => { try { snapshot(); } catch (e) { console.error("snapshot:", e && e.message || e); } };
daily();

// ---- freeports: a list someone with an EVE login made, left as a file beside the database; read when it changes
const FREE = resolve(process.env.OPENEVE_FREEPORTS || join(dirname(FILE), "freeports.json"));
let freeRead = 0;
async function freeports() {
  try {
    if (!existsSync(FREE)) return;
    const changed = statSync(FREE).mtimeMs;
    if (changed === freeRead) return;
    const n = await putFreeports(env, JSON.parse(readFileSync(FREE, "utf8")));
    freeRead = changed;
    console.log("freeports", n);
  } catch (e) { console.error("freeports:", e && e.message || e); }
}
freeports(); setInterval(freeports, 10 * 60e3).unref();

const hourly = () => { daily(); return worker.scheduled({ scheduledTime: Date.now(), cron: "7 * * * *" }, env, later()).catch(e => console.error("hourly:", e && e.message || e)); };
const next = () => { const d = new Date(); d.setUTCMinutes(7, 0, 0); if (d <= new Date()) d.setUTCHours(d.getUTCHours() + 1); return d - Date.now(); };
(function wait() { setTimeout(() => { hourly(); wait(); }, next()); })();
if (process.env.OPENEVE_HOURLY_NOW === "1") hourly();
