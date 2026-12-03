// OpenEVE server: takes in what players' programs read in space, and gives the combined picture
// back to anyone. Runs as a Cloudflare Worker with a D1 database (binding DB).
//
//   POST /v1/report            {install, client, reports: [{kind, system, subject, value, at}]}
//   GET  /v1/system/<name|id>  everything known about one system
//   GET  /v1/panel/<name>?to=  one system, its chain and the Thera distances together: what the program's panels ask for
//   GET  /v1/pilots            pilots in Local per system, reports of the last hour
//   GET  /v1/offices?owner=    customs offices and skyhooks of one corporation
//   GET  /v1/stats             how much is on record (counted every few hours)
//   GET  /v1/recent            the latest changes of owner and new structures
//   GET  /v1/region/<name>     a region's systems, gates and what is known in each
//   GET  /v1/regions           the regions
//   GET  /v1/systems           every system's name, region and security (for search boxes)
//   GET  /v1/thera?from=&to=   open Thera / Turnur holes by distance, and the shortcut to a destination
//   GET  /v1/wormhole/<name>   class, effect and statics of a J-system
//   GET  /v1/route?text=&from= the destination a line read off the client's Route box names
//   GET  /v1/chain/<name>      the wormhole chain around a system (open connections players went through)
//   GET  /v1/chains            every open connection, grouped into chains
//   GET  /v1/scanned?from=     scanned-down DED complexes and higher relic and data sites, while they last
//   GET  /data/latest.json     the daily file: every customs office, skyhook and structure on record. THE way for others to get the data
//   GET  /v1/activity          jumps and kills of the last hour in every system (EVE's public API)
//   GET  /v1/overview          for the front page: busiest systems, and what is on record per region (counts worked out every few hours)
//
// What is public is the combined picture only. Pilot NAMES are never accepted: the 'pilots' kind is
// a number. Who reported what is stored as a one-way hash of the program's install id.
import { BY_ID, COUNT, REGIONS, distances, hole, neighbours, node, routeDestination, scoutLinks, system, thera, wormhole } from "./space.js";
import { about, feeds, refresh, isFreeport } from "./feeds.js";
import { DED_NAMES, notable } from "./notable.js";
import CAPITALS from "./capitals.json" with { type: "json" };
import RELEASE from "./release.json" with { type: "json" };     // the newest version of the program that is out: programs ask once a day             // hull -> group, for every capital hull: made from EVE's public list of ships

const ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV", "XVI",
  "XVII", "XVIII", "XIX", "XX", "XXI", "XXII", "XXIII", "XXIV", "XXV"];
const UPWELL = ["Astrahus", "Fortizar", "Keepstar", "Raitaru", "Azbel", "Sotiyo", "Athanor", "Tatara", "Metenox",
  "Ansiblex", "Pharolux", "Tenebrex"];
const SIG_GROUPS = ["Wormhole", "Data Site", "Relic Site", "Gas Site", "Combat Site", "Ore Site", "Ice Belt"];
const LINK_HOURS = 24;             // how long a connection of unknown type is shown
const SCANNED_HOURS = 72;           // how long a scanned site stays on the public list after it was last seen
const SIG_HOURS = 36;              // how long a signature is shown after it was last seen
const CONFIRMED = 2;                // programs that must agree before a confirmed fact is overturned or removed
const VOTE_HOURS = 48;
const KEPT = ["office", "structure", "link"];   // report kinds kept one by one, as the record
const MAX_REPORTS = 60;            // per request
const MAX_PER_HOUR = 1500;         // per program install
const CAPITAL_FRESH = 900;         // seconds a capital seen on grid stays on the site; the daily file keeps every sighting
const CAPITAL_LOW = new Map(Object.keys(CAPITALS).map(h => [h.toLowerCase(), h]));
const FRESH_PILOTS = 3600;         // seconds a pilot count stays on the map
const CORS = { "access-control-allow-headers": "content-type", "access-control-allow-methods": "GET, POST, OPTIONS" };
// Which web pages may read an answer from inside a browser: our own (the site at any of its addresses, and a
// local copy). Everybody else is pointed at the daily file under /data/, which any page may read. This keeps
// other sites from building live on the addresses the pages use, whose every uncached answer costs database rows.
const OWN_PAGES = /^https:\/\/((www\.)?openeve\.space|(www\.)?openhud\.space)$|^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/;
function readableBy(res, req, path) {
  const from = req.headers.get("origin");
  const allow = path.startsWith("/data/") ? "*" : from && OWN_PAGES.test(from) ? from : null;
  if (!allow) return res;
  const r = new Response(res.body, res);
  r.headers.set("access-control-allow-origin", allow);
  if (allow !== "*") r.headers.append("vary", "Origin");
  return r;
}

const json = (body, status = 200, cache = 0) => new Response(JSON.stringify(body), { status, headers: {
  "content-type": "application/json; charset=utf-8", ...CORS,
  "cache-control": cache ? `public, max-age=${cache}` : "no-store" } });
const iso = d => d.toISOString().slice(0, 19) + "Z";

// ---- keeping the database's daily allowance (rows read) for what needs it ----
// An answer that says it may be kept (cache-control max-age) is kept at Cloudflare's edge for that
// long, so a page many people watch asks the database once, not once per visitor. One system and
// one chain are never kept: they cost a few rows, and a pilot wants to see a report at once.
const FRESH_PATHS = ["/v1/system/", "/v1/chain/", "/v1/panel/"];
const KEY_PARAMS = ["owner", "from", "to", "text", "full", "depth"];   // any other ?x=y does not make a new copy
const DUMP_AGE = 23 * 3600e3;        // the daily file is made again by the hourly job once it is this old
// The front page's totals count every row: counted this often, and saved. Hours on a database that charges by the row
// read; a server of your own (node.mjs) sets TOTALS_SECONDS to a minute, since its rows cost nothing.
const TOTALS_AGE = 3 * 3600e3;
const totalsAge = env => (Number(env.TOTALS_SECONDS) > 0 ? Number(env.TOTALS_SECONDS) * 1000 : TOTALS_AGE);
function address(url) {          // what was asked, spelled one way
  const q = KEY_PARAMS.filter(k => url.searchParams.has(k)).map(k => k + "=" + encodeURIComponent(url.searchParams.get(k).trim().toLowerCase().slice(0, 200)));
  return url.pathname.replace(/\/+$/, "").toLowerCase() + (q.length ? "?" + q.join("&") : "");
}
function edgeKey(url) {
  if (url.hostname === "127.0.0.1" || url.hostname === "localhost") return null;      // tests and local runs: always fresh
  if (FRESH_PATHS.some(p => url.pathname.startsWith(p))) return null;
  return new Request("https://openeve.internal" + address(url));
}
// When an answer cannot be worked out (the database's daily allowance is used up, or the database
// is down) the last good answer to the same question is given instead, marked with when it was
// true (header x-openeve-as-of), so pages and panels show what was known and not an error. Every
// good answer that changes within the hour is put aside for this, at Cloudflare's edge, for a day.
const LAST_AGE = 86400;
const lastKey = url => new Request("https://openeve.internal/last" + address(url));
async function remember(url, res) {
  const r = new Response(res.body, res);
  r.headers.set("cache-control", `public, max-age=${LAST_AGE}`);
  r.headers.set("x-openeve-as-of", iso(new Date()));
  await caches.default.put(lastKey(url), r);
}
async function lastGood(url) {
  const old = await caches.default.match(lastKey(url));
  if (!old) return null;
  const r = new Response(old.body, old);
  r.headers.set("cache-control", "no-store");
  return r;
}
async function kept(url, ctx, make) {
  const key = edgeKey(url);
  if (key) {
    const hit = await caches.default.match(key);
    if (hit) { const r = new Response(hit.body, hit); r.headers.set("x-openeve-kept", "yes"); return r; }
  }
  let res = null, failed = null;
  try { res = await make(); } catch (e) { failed = e; }
  if (res && res.status === 200) {
    const age = Number((/max-age=(\d+)/.exec(res.headers.get("cache-control") || "") || [])[1] || 0);
    if (key && age > 0) ctx.waitUntil(caches.default.put(key, res.clone()));
    if (age < 3600) ctx.waitUntil(remember(url, res.clone()).catch(() => {}));       // (what is kept for hours needs no second copy)
    return res;
  }
  if (!res || res.status >= 500) {
    const old = await lastGood(url).catch(() => null);
    if (old) return old;
  }
  if (!res) throw failed;
  return res;
}
/** A document that is costly to work out, saved in the database (table feeds) and worked out again
 *  when the saved copy is older than `age` ms: reading it back is one row. */
async function saved(env, name, age, make) {
  const row = await env.DB.prepare("SELECT at, body FROM feeds WHERE name=?").bind(name).first();
  if (row && Date.now() - Date.parse(row.at) < age) return { ...JSON.parse(row.body), at: row.at };
  const body = await make(), at = iso(new Date());
  await env.DB.prepare("INSERT OR REPLACE INTO feeds(name, at, body) VALUES(?,?,?)").bind(name, at, JSON.stringify(body)).run();
  return { ...body, at };
}

// ---- the daily file: everything slow-changing on record, for anyone who wants the data ----
// Made once a day from one read of the customs offices and structures, and stored in pieces (a database
// value may not exceed 2 MB), so that handing it out costs a few rows however many people fetch it.
// Pilot counts, signatures and wormhole connections are left out: they are stale within the hour.
async function makeDump(env) {
  const rows = (await env.DB.prepare("SELECT kind, system_id, subject, value, extra, since, seen_at, agree FROM facts WHERE kind IN ('office','structure') ORDER BY kind, system_id, subject").all()).results;
  const caps = (await env.DB.prepare("SELECT system_id, hull, most, first_at, last_at, agree FROM capitals ORDER BY first_at").all()).results.filter(r => BY_ID.has(r.system_id))
    .map(r => { const s = BY_ID.get(r.system_id); return [s.name, s.region, r.hull, CAPITALS[r.hull] || "", r.most, r.first_at, r.last_at, r.agree]; });
  const at = iso(new Date()), of = k => rows.filter(r => r.kind === k && BY_ID.has(r.system_id))
    .map(r => { const s = BY_ID.get(r.system_id); return [s.name, s.region, r.subject, r.value, r.since, r.seen_at, r.agree]; });
  const text = JSON.stringify({ made_at: at, made: "once a day", times: "EVE time (UTC)",
    note: "agree = how many different players' programs reported the current value. EVE Online and its data are property of Fenris Creations (FC, formerly CCP).",
    // (what: "office", or "skyhook" for an Orbital Skyhook standing in the customs office's place)
    offices: { columns: ["system", "region", "planet", "owner", "since", "seen_at", "agree", "what"],
      rows: rows.filter(r => r.kind === "office" && BY_ID.has(r.system_id)).map(r => { const s = BY_ID.get(r.system_id); return [s.name, s.region, r.subject, r.value, r.since, r.seen_at, r.agree, r.extra === "skyhook" ? "skyhook" : "office"]; }) },
    structures: { columns: ["system", "region", "name", "type", "first_seen", "seen_at", "agree"], rows: of("structure") },
    // every sighting of a capital ship on grid: hulls and counts only, never a pilot's or a ship's name
    capitals: { columns: ["system", "region", "hull", "group", "most", "first_seen", "last_seen", "agree"], rows: caps } });
  const ops = [env.DB.prepare("DELETE FROM dump")];
  for (let i = 0, n = 0; i < text.length || !n; i += 400000, n++) ops.push(env.DB.prepare("INSERT INTO dump(part, at, body) VALUES(?,?,?)").bind(n, at, text.slice(i, i + 400000)));
  await env.DB.batch(ops);
  return text;
}
async function dumpAge(env) {
  const row = await env.DB.prepare("SELECT at FROM dump WHERE part=0").first();
  return row ? Date.now() - Date.parse(row.at) : Infinity;
}
async function dump(env) {
  const parts = (await env.DB.prepare("SELECT body FROM dump ORDER BY part").all()).results;
  return parts.length ? parts.map(p => p.body).join("") : makeDump(env);      // the very first request makes it
}

async function sha(text) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(d)].slice(0, 12).map(b => b.toString(16).padStart(2, "0")).join("");
}

/** The exact name of a real corporation, or null. Asked of EVE once per name and remembered. */
async function realCorp(env, name) {
  const row = await env.DB.prepare("SELECT exact, checked FROM corps WHERE name=?").bind(name).first();
  if (row && (row.exact || Date.now() - Date.parse(row.checked) < 7 * 86400e3)) return row.exact;
  let exact = null, id = null;
  try {
    const r = await fetch("https://esi.evetech.net/latest/universe/ids/", { method: "POST", body: JSON.stringify([name]),
      headers: { "content-type": "application/json", "user-agent": "openeve-server" } });
    if (!r.ok) return row ? row.exact : undefined;          // EVE did not answer: undecided, try again later
    const hit = ((await r.json()).corporations || []).find(c => c.name.toLowerCase() === name.toLowerCase());
    if (hit) { exact = hit.name; id = hit.id; }
  } catch { return undefined; }
  await env.DB.prepare("INSERT OR REPLACE INTO corps(name, exact, corp_id, checked) VALUES(?,?,?,?)")
    .bind(name, exact, id, iso(new Date())).run();
  return exact;
}

// Characters a screen reader mixes up. Two signature ids in one system that differ only by such a
// pair in one place are one signature read two ways, not two signatures.
const MIXED = ["08", "0O", "0D", "0Q", "OQ", "OD", "5S", "1I", "6G", "8B", "2Z", "38", "69", "UV", "CG"];
const sameSig = (x, y) => {
  if (x === y || x.length !== y.length) return false;
  let diff = 0;
  for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) { diff++; if (!MIXED.includes(x[i] + y[i]) && !MIXED.includes(y[i] + x[i])) return false; }
  return diff === 1;
};

/** What a wormhole's Show Info window said, made safe: {life, mass, size, dest} or null. */
function holeInfo(raw) {
  if (!raw || typeof raw !== "object") return null;
  const life = Number.isInteger(raw.life) && raw.life >= 1 && raw.life <= 48 ? raw.life : 0;
  const mass = ["stable", "reduced", "critical"].includes(raw.mass) ? raw.mass : "";
  const size = ["small", "medium", "large", "xlarge", "capital"].includes(raw.size) ? raw.size : "";
  const dest = String(raw.dest || "").replace(/[^\w '\-]/g, "").replace(/\s+/g, " ").trim().slice(0, 60);
  return life || mass || size || dest ? { life, mass, size, dest } : null;
}

/** One report made safe, or a string saying why it is refused. */
async function clean(env, r, now) {
  const s = system(r.system);
  if (!s) return "unknown system";
  const at = Date.parse(r.at || "");
  if (!at || at > now + 300e3 || at < now - 6 * 3600e3) return "seen too long ago, or in the future";
  const seen = iso(new Date(at));
  const value = String(r.value ?? "").trim().replace(/\s+/g, " ");
  let subject = String(r.subject ?? "").trim().replace(/\s+/g, " ");
  // A planet has a customs office or, in sovereign null, an Orbital Skyhook in its place: never both.
  // Both are the one fact about the planet (kind 'office'); extra says when it is a skyhook.
  if (r.kind === "office" || r.kind === "skyhook") {
    const m = subject.match(/^(.+) ([IVX]+)$/);
    const n = m ? ROMAN.indexOf(m[2]) + 1 : 0;
    if (!m || m[1].toLowerCase() !== s.name.toLowerCase() || !n || (s.planets && n > s.planets)) return "not a planet of that system";
    if (value.length < 2 || value.length > 60) return "owner name too short or long";
    const exact = await realCorp(env, value);
    if (exact === undefined) return "EVE could not be asked about the owner, try again";
    if (!exact) return "no corporation of that name";
    return { kind: "office", s, subject: `${s.name} ${m[2]}`, value: exact, extra: r.kind === "skyhook" ? "skyhook" : "", seen };
  }
  if (r.kind === "structure") {
    if (!subject.toLowerCase().startsWith(s.name.toLowerCase() + " - ") || subject.length > 120) return "not a structure name of that system";
    subject = s.name + subject.slice(s.name.length);
    const type = UPWELL.find(t => t.toLowerCase() === value.toLowerCase()) || "";
    // Read off an overview, the star and the route line can look like a structure ("X - Star",
    // "X - < Isoma"). A structure report must say which kind of structure it is and read like a name.
    const rest = subject.slice(s.name.length + 3).trim();
    if (!type) return "a structure report needs its type";
    if (rest.length < 3 || /[<>\u2039\u203a|]/.test(rest) || /^(sta[rn]|sun)\b/i.test(rest)) return "not a structure name";
    // The overview cuts long names short ("Sopleb's Grey Ha"). A name that is the start of one on
    // record, or that one on record is the start of, is the same structure: the longer name is kept.
    const known = (await env.DB.prepare("SELECT subject FROM facts WHERE kind='structure' AND system_id=?").bind(s.id).all()).results.map(x => x.subject);
    const low = subject.toLowerCase();
    const longer = known.find(k => k.toLowerCase().startsWith(low) && k.length > subject.length);
    const shorter = known.find(k => low.startsWith(k.toLowerCase()) && k.length < subject.length && k.length >= s.name.length + 8);
    if (longer) subject = longer;
    else if (shorter) await env.DB.prepare("UPDATE facts SET subject=? WHERE kind='structure' AND system_id=? AND subject=?").bind(subject, s.id, shorter).run();
    return { kind: "structure", s, subject, value: type, seen };
  }
  if (r.kind === "pilots") {
    if (s.sec === "wh") return "Local says nothing in wormhole space";
    const n = Number(value);
    if (!Number.isInteger(n) || n < 0 || n > 9999) return "not a count";
    return { kind: "pilots", s, subject: "", value: String(n), seen };
  }
  if (r.kind === "checked") {         // somebody looked at the overview: how many customs offices and skyhooks showed
    const n = Number(value);
    if (!Number.isInteger(n) || n < 0 || n > 30) return "not a count";
    return { kind: "checked", s, subject: "", value: String(n), seen };
  }
  if (r.kind === "link") {            // a wormhole the reporter went through: from `system` into `subject`
    const to = system(subject);
    if (!to || to.id === s.id) return "not a second system";
    if (neighbours(s.id).includes(to.id)) return "those two are joined by a gate";
    const code = /^[A-Z]\d{3}$/i.test(value) ? value.toUpperCase() : "";
    const sig = /^[A-Z]{3}-\d{3}$/i.test(String(r.sig || "")) ? String(r.sig).toUpperCase() : "";
    return { kind: "link", s, to, subject: to.name, value: code, sig, info: holeInfo(r.info), seen };
  }
  if (r.kind === "hole") {            // a wormhole's info window, read while sitting on the hole with that signature
    if (!/^[A-Z]{3}-\d{3}$/i.test(subject)) return "not a signature id";
    const info = holeInfo(r.info);
    if (!info) return "nothing said about the wormhole";
    return { kind: "hole", s, subject: subject.toUpperCase(), value: /^[A-Z]\d{3}$/i.test(value) ? value.toUpperCase() : "", info, seen };
  }
  if (r.kind === "sig") {             // a cosmic signature on the probe scanner
    if (!/^[A-Z]{3}-\d{3}$/i.test(subject)) return "not a signature id";
    const group = SIG_GROUPS.find(g => g.toLowerCase() === value.toLowerCase()) || "";
    // the site's name, known once scanned down; plain text of sensible length, and only with its group
    let name = group ? String(r.name || "").replace(/[^\w '&.,:()\-]/g, "").replace(/\s+/g, " ").trim().slice(0, 60) : "";
    // what a reader may leave on the end: the signal ("100"), the group again, stray punctuation
    // (a wormhole's own name ends in its group's word: "Unstable Wormhole" is kept whole)
    if (/^unstable wormhole/i.test(name)) name = "Unstable Wormhole";
    else for (let i = 0; i < 3; i++) name = name.replace(/[\s,;:.\-]*\d{1,3}([.,]\d)?$/, "").replace(/[\s,;:.\-]+$/, "").replace(new RegExp("\\s+" + group + "$", "i"), "");
    const partial = SIG_GROUPS.some(g => name.toLowerCase().startsWith(g.toLowerCase())) || /^cosmic (signature|anomaly)/i.test(name);
    // an id that is a misreading of one already on record there is that one
    let id = subject.toUpperCase();
    const there = (await env.DB.prepare("SELECT subject FROM facts WHERE kind='sig' AND system_id=?").bind(s.id).all()).results.map(x => x.subject);
    if (!there.includes(id)) id = there.find(k => sameSig(k, id)) || id;
    return { kind: "sig", s, subject: id, value: group, extra: partial ? "" : name, seen };
  }
  if (r.kind === "gone") {            // a signature the probe scanner no longer lists in that system
    if (!/^[A-Z]{3}-\d{3}$/i.test(subject)) return "not a signature id";
    return { kind: "gone", s, subject: subject.toUpperCase(), value: "", seen };
  }
  if (r.kind === "capital") {         // a capital ship on grid: the hull and how many, never whose
    const hull = CAPITAL_LOW.get(subject.toLowerCase());
    const n = Number(value);
    if (!hull) return "not a capital hull";
    if (!Number.isInteger(n) || n < 1 || n > 500) return "not a count";
    if (at < now - CAPITAL_FRESH * 1e3) return "seen too long ago to be on grid still";
    return { kind: "capital", s, subject: hull, value: String(n), seen };
  }
  return "unknown kind";
}

/** The capitals seen on grid in the last quarter of an hour, newest first; in some systems only, or everywhere. */
async function capitalsNow(env, ids) {
  const after = iso(new Date(Date.now() - CAPITAL_FRESH * 1e3)), out = [];
  const row = r => ({ system_id: r.system_id, hull: r.hull, group: CAPITALS[r.hull] || "", count: r.now, most: r.most, first_seen: r.first_at, seen_at: r.last_at, agree: r.agree });
  if (!ids) return (await env.DB.prepare("SELECT * FROM capitals WHERE last_at>? ORDER BY last_at DESC LIMIT 500").bind(after).all()).results.map(row);
  for (let i = 0; i < ids.length; i += 90) {
    const part = ids.slice(i, i + 90);
    out.push(...(await env.DB.prepare(`SELECT * FROM capitals WHERE last_at>? AND system_id IN (${part.map(() => "?").join(",")}) ORDER BY last_at DESC`).bind(after, ...part).all()).results.map(row));
  }
  return out;
}

async function report(req, env, ctx) {
  let body;
  try { body = await req.json(); } catch { return json({ error: "not JSON" }, 400); }
  const install = String(body.install || "");
  if (!/^[A-Za-z0-9-]{16,64}$/.test(install)) return json({ error: "install id missing" }, 400);
  const list = Array.isArray(body.reports) ? body.reports.slice(0, MAX_REPORTS) : [];
  if (!list.length) return json({ error: "no reports" }, 400);
  const reporter = await sha("openeve:" + install), now = Date.now(), received = iso(new Date(now));
  const hour = received.slice(0, 13);
  const used = await env.DB.prepare("INSERT INTO quota(reporter, hour, n) VALUES(?1, ?2, ?3) ON CONFLICT(reporter, hour) DO UPDATE SET n=n+?3 RETURNING n")
    .bind(reporter, hour, list.length).first();
  if (used.n > MAX_PER_HOUR) return json({ error: "too many reports this hour" }, 429);
  if (Math.random() < 0.02) ctx.waitUntil(env.DB.prepare("DELETE FROM quota WHERE hour<?").bind(iso(new Date(now - 2 * 86400e3)).slice(0, 13)).run());
  const taken = [], refused = [];
  for (const raw of list) {
    const r = raw && typeof raw === "object" ? await clean(env, raw, now) : "not a report";
    if (typeof r === "string") { refused.push({ subject: raw && raw.subject, why: r }); continue; }
    if (r.kind === "hole") {
      const l = await env.DB.prepare("SELECT a, b, code FROM links WHERE closed_at='' AND ((a=?1 AND sig_a=?2) OR (b=?1 AND sig_b=?2)) ORDER BY seen_at DESC LIMIT 1").bind(r.s.id, r.subject).first();
      if (!l) { refused.push({ subject: r.subject, why: "no connection on record through that signature" }); continue; }
      await setInfo(env, l.a, l.b, r.info, r.s.id, r.seen);
      if (r.value && r.value !== "K162" && (!l.code || l.code === "K162")) await env.DB.prepare("UPDATE links SET code=?, from_id=? WHERE a=? AND b=?").bind(r.value, r.s.id, l.a, l.b).run();
      taken.push({ kind: "hole", subject: r.subject, value: r.value });
      continue;
    }
    if (r.kind === "gone") {
      // The signature goes, and so does the wormhole connection it was one end of.
      // On record for a while and seen again in the last minute and a half: it is not gone, its id
      // was read differently for a moment (the misreading was just counted as a sighting of it).
      const fresh = await env.DB.prepare("SELECT 1 FROM facts WHERE kind='sig' AND system_id=?1 AND subject=?2 AND seen_at>?3 AND since<?3").bind(r.s.id, r.subject, iso(new Date(Date.parse(r.seen) - 90e3))).first();
      if (fresh) { refused.push({ subject: r.subject, why: "seen there a moment ago" }); continue; }
      const there = await env.DB.prepare("SELECT agree, last_reporter FROM facts WHERE kind='sig' AND system_id=? AND subject=?").bind(r.s.id, r.subject).first();
      if (there && there.agree >= CONFIRMED && await vote(env, "gone", r.s.id, r.subject, "", reporter, r.seen) < CONFIRMED) {
        refused.push({ subject: r.subject, why: "seen by more than one program: a second must report it gone" });
        continue;
      }
      await unvote(env, "gone", r.s.id, r.subject);
      const was = await env.DB.prepare("DELETE FROM facts WHERE kind='sig' AND system_id=? AND subject=? AND seen_at<=? RETURNING value").bind(r.s.id, r.subject, r.seen).first();
      await env.DB.prepare("UPDATE links SET closed_at=?1 WHERE closed_at='' AND ((a=?2 AND sig_a=?3) OR (b=?2 AND sig_b=?3))").bind(r.seen, r.s.id, r.subject).run();
      if (was) taken.push({ kind: "gone", subject: r.subject, value: was.value }); else refused.push({ subject: r.subject, why: "not on record" });
      continue;
    }
    if (r.kind === "capital") {
      // the same hull in the same system within the quarter hour is the same sighting, carried on
      const open = await env.DB.prepare("SELECT id, last_reporter FROM capitals WHERE system_id=? AND hull=? AND last_at>? ORDER BY last_at DESC LIMIT 1")
        .bind(r.s.id, r.subject, iso(new Date(Date.parse(r.seen) - CAPITAL_FRESH * 1e3))).first();
      if (open) await env.DB.prepare("UPDATE capitals SET now=?1, most=MAX(most, ?1), last_at=MAX(last_at, ?2), agree=MIN(99, agree+?3), last_reporter=?4 WHERE id=?5")
        .bind(Number(r.value), r.seen, open.last_reporter === reporter ? 0 : 1, reporter, open.id).run();
      else await env.DB.prepare("INSERT INTO capitals(system_id, hull, most, now, first_at, last_at, agree, last_reporter) VALUES(?1,?2,?3,?3,?4,?4,1,?5)")
        .bind(r.s.id, r.subject, Number(r.value), r.seen, reporter).run();
      taken.push({ kind: "capital", subject: r.subject, value: r.value });
      continue;
    }
    if (r.kind === "link") {
      await saveLink(env, r, reporter, received);
      if (r.sig) {                    // the hole's signature in the system the pilot left is a wormhole, for certain
        await env.DB.prepare("INSERT INTO facts(kind, system_id, subject, value, since, seen_at, agree, last_reporter) VALUES('sig',?1,?2,'Wormhole',?3,?3,1,?4) ON CONFLICT(kind, system_id, subject) DO UPDATE SET value='Wormhole', seen_at=?3")
          .bind(r.s.id, r.sig, r.seen, reporter).run();
      }
      taken.push({ kind: "link", subject: `${r.s.name} - ${r.to.name}`, value: r.value });
      continue;
    }
    const old = await env.DB.prepare("SELECT value, seen_at, last_reporter, agree FROM facts WHERE kind=? AND system_id=? AND subject=?")
      .bind(r.kind, r.s.id, r.subject).first();
    // Counts and looks come every minute and only the newest matters: they are not kept one by one.
    const ops = KEPT.includes(r.kind) ? [env.DB.prepare("INSERT INTO reports(received, seen_at, reporter, kind, system_id, subject, value) VALUES(?,?,?,?,?,?,?)")
      .bind(received, r.seen, reporter, r.kind, r.s.id, r.subject, r.value)] : [];
    if (!old) {
      ops.push(env.DB.prepare("INSERT INTO facts(kind, system_id, subject, value, since, seen_at, agree, last_reporter, extra) VALUES(?,?,?,?,?,?,1,?,?)")
        .bind(r.kind, r.s.id, r.subject, r.value, r.seen, r.seen, reporter, r.extra || ""));
    } else if (r.seen >= old.seen_at) {               // an older sighting never overwrites a newer one
      const same = old.value === r.value || (r.kind === "structure" && !r.value);
      if (r.kind === "sig") {
        // A signature only ever gains detail (its group, then its name) as it is scanned down;
        // a later look that has not scanned it takes nothing away.
        ops.push(env.DB.prepare("UPDATE facts SET seen_at=?1, last_reporter=?2, agree=MIN(9, agree+?7), value=CASE WHEN ?3!='' THEN ?3 ELSE value END, extra=CASE WHEN ?4!='' THEN ?4 ELSE extra END WHERE kind='sig' AND system_id=?5 AND subject=?6")
          .bind(r.seen, reporter, r.value, r.extra || "", r.s.id, r.subject, old.last_reporter === reporter ? 0 : 1));
      } else if (same) {
        // agree counts different reporters, so one program repeating itself proves nothing more
        const before = !KEPT.includes(r.kind) ? old.last_reporter === reporter : await env.DB.prepare("SELECT 1 FROM reports WHERE kind=? AND system_id=? AND subject=? AND value=? AND reporter=? AND seen_at>=(SELECT since FROM facts WHERE kind=? AND system_id=? AND subject=?) LIMIT 1")
          .bind(r.kind, r.s.id, r.subject, old.value, reporter, r.kind, r.s.id, r.subject).first();
        // (the same owner with a skyhook where the office was, or the other way round: extra follows the newest look)
        ops.push(env.DB.prepare("UPDATE facts SET seen_at=?1, last_reporter=?2, agree=agree+?3, value=CASE WHEN ?4!='' AND value='' THEN ?4 ELSE value END, extra=CASE WHEN kind='office' THEN ?8 ELSE extra END WHERE kind=?5 AND system_id=?6 AND subject=?7")
          .bind(r.seen, reporter, before ? 0 : 1, r.value, r.kind, r.s.id, r.subject, r.extra || ""));
      } else if (KEPT.includes(r.kind) && old.agree >= CONFIRMED && await vote(env, r.kind, r.s.id, r.subject, r.value, reporter, r.seen) < CONFIRMED) {
        // Two programs agree on what is on record; one program saying otherwise is a claim, shown
        // beside it, until a second program says the same.
        await env.DB.batch(ops);
        taken.push({ kind: r.kind, subject: r.subject, value: r.value, held: "needs a second report to replace " + old.value });
        continue;
      } else {
        if (KEPT.includes(r.kind)) await unvote(env, r.kind, r.s.id, r.subject);
        // (overturned by two programs' word, the new value starts out confirmed by those two)
        ops.push(env.DB.prepare("UPDATE facts SET value=?, since=?, seen_at=?, agree=?, last_reporter=?, extra=CASE WHEN kind='office' THEN ? ELSE extra END WHERE kind=? AND system_id=? AND subject=?")
          .bind(r.value, r.seen, r.seen, KEPT.includes(r.kind) && old.agree >= CONFIRMED ? CONFIRMED : 1, reporter, r.extra || "", r.kind, r.s.id, r.subject));
      }
    }
    await env.DB.batch(ops);
    taken.push({ kind: r.extra === "skyhook" && r.kind === "office" ? "skyhook" : r.kind, subject: r.subject, value: r.value, changed: !!old && old.value !== r.value && r.seen >= old.seen_at && !["pilots", "checked"].includes(r.kind) ? old.value : undefined });
  }
  return json({ taken: taken.length, refused, changes: taken.filter(t => t.changed !== undefined) });
}

/** Count one program's vote for a claim and say how many different programs now make it (votes of
 *  the last two days). */
async function vote(env, kind, systemId, subject, value, reporter, at) {
  await env.DB.prepare("INSERT OR REPLACE INTO votes(kind, system_id, subject, value, reporter, at) VALUES(?,?,?,?,?,?)").bind(kind, systemId, subject, value, reporter, at).run();
  const n = await env.DB.prepare("SELECT COUNT(*) n FROM votes WHERE kind=? AND system_id=? AND subject=? AND value=? AND at>?")
    .bind(kind, systemId, subject, value, iso(new Date(Date.now() - VOTE_HOURS * 3600e3))).first();
  return n.n;
}
const unvote = (env, kind, systemId, subject) => env.DB.prepare("DELETE FROM votes WHERE kind=? AND system_id=? AND subject=?").bind(kind, systemId, subject).run();

const lifetime = code => ((hole(code) || {}).hours || LINK_HOURS) * 3600e3;
/** The moment a connection is gone at the latest: by its type's lifetime from first sight, and by
 *  what its info window said ("less than 4 hours") from when that was read, whichever is sooner. */
const endsBy = l => Math.min(Date.parse(l.first_at) + lifetime(l.code), l.life_h && l.info_at ? Date.parse(l.info_at) + l.life_h * 3600e3 : Infinity);
const open = (l, now = Date.now()) => !l.closed_at && now < endsBy(l) && now - Date.parse(l.seen_at) < 48 * 3600e3;

/** Bring a connection's info up to date. Mass only ever goes down, so a worse state is never undone
 *  by an older or milder report; a shorter lifetime replaces a longer one. */
async function setInfo(env, a, b, info, fromId, at) {
  if (!info) return;
  await env.DB.prepare(`UPDATE links SET
      life_h = CASE WHEN ?1>0 THEN ?1 ELSE life_h END,
      info_at = CASE WHEN ?1>0 OR info_at='' THEN ?6 ELSE info_at END,
      mass = CASE WHEN ?2='' THEN mass WHEN mass='critical' THEN mass WHEN mass='reduced' AND ?2='stable' THEN mass ELSE ?2 END,
      size = CASE WHEN ?3!='' THEN ?3 ELSE size END,
      dest = CASE WHEN ?4!='' THEN ?4 ELSE dest END,
      info_from = CASE WHEN ?4!='' THEN ?5 ELSE info_from END
    WHERE a=?7 AND b=?8`).bind(info.life, info.mass, info.size, info.dest, fromId, at, a, b).run();
}

async function saveLink(env, r, reporter, received) {
  const [a, b] = r.s.id < r.to.id ? [r.s.id, r.to.id] : [r.to.id, r.s.id];
  const old = await env.DB.prepare("SELECT * FROM links WHERE a=? AND b=?").bind(a, b).first();
  const ops = [env.DB.prepare("INSERT INTO reports(received, seen_at, reporter, kind, system_id, subject, value) VALUES(?,?,?,?,?,?,?)")
    .bind(received, r.seen, reporter, "link", r.s.id, r.subject, r.value)];
  if (!old || !open(old, Date.parse(r.seen))) {          // first sight, or a new hole between the same two
    ops.push(env.DB.prepare("INSERT OR REPLACE INTO links(a, b, code, from_id, first_at, seen_at, agree, last_reporter, sig_a, sig_b, closed_at) VALUES(?,?,?,?,?,?,1,?,?,?,'')")   // (a new hole: what was known of the old one's life and mass does not carry over)
      .bind(a, b, r.value, r.s.id, r.seen, r.seen, reporter, r.s.id === a ? r.sig : "", r.s.id === b ? r.sig : ""));
  } else if (r.seen >= old.seen_at) {
    // A real type beats "K162" and beats none: it says how long the hole lives and what fits through.
    const better = r.value && r.value !== "K162" && (!old.code || old.code === "K162");
    ops.push(env.DB.prepare("UPDATE links SET seen_at=?1, agree=agree+?2, last_reporter=?3, code=CASE WHEN ?4 THEN ?5 ELSE code END, from_id=CASE WHEN ?4 THEN ?6 ELSE from_id END, sig_a=CASE WHEN ?9!='' THEN ?9 ELSE sig_a END, sig_b=CASE WHEN ?10!='' THEN ?10 ELSE sig_b END WHERE a=?7 AND b=?8")
      .bind(r.seen, old.last_reporter === reporter ? 0 : 1, reporter, better ? 1 : 0, r.value, r.s.id, a, b, r.s.id === a ? r.sig : "", r.s.id === b ? r.sig : ""));
  }
  await env.DB.batch(ops);
  await setInfo(env, a, b, r.info, r.s.id, r.seen);
}

const linkOut = l => {
  const h = hole(l.code), left = endsBy(l) - Date.now();
  const sigs = {};
  if (l.sig_a) sigs[BY_ID.get(l.a).name] = l.sig_a;
  if (l.sig_b) sigs[BY_ID.get(l.b).name] = l.sig_b;
  return { a: BY_ID.get(l.a).name, b: BY_ID.get(l.b).name, sigs, code: l.code || null, from: l.from_id ? BY_ID.get(l.from_id).name : null,
    size: l.size || (h ? h.size : null), mass: l.mass || null, eol: left < 4 * 3600e3,
    leads_to: l.dest ? { from: BY_ID.get(l.info_from || l.from_id || l.a).name, text: l.dest } : null,
    info_at: l.info_at || null, first_seen: l.first_at, seen_at: l.seen_at, hours_left_at_most: Math.max(0, Math.round(left / 360e3) / 10), agree: l.agree };
};

const scoutOut = ({ a_id, b_id, hub, ...l }) => l;      // a Thera / Turnur hole as it goes out: the same fields as linkOut

async function openLinks(env) {
  const rows = (await env.DB.prepare("SELECT * FROM links WHERE seen_at>?").bind(iso(new Date(Date.now() - 48 * 3600e3))).all()).results;
  return rows.filter(l => open(l));
}

/** The chain around one system: every system reachable through open connections within `depth`. */
async function chain(env, key, depth, ctx) {
  const s = system(decodeURIComponent(key));
  if (!s) return json({ error: "no such system" }, 404);
  const links = await openLinks(env), by = new Map();
  for (const l of links) for (const [x, y] of [[l.a, l.b], [l.b, l.a]]) { if (!by.has(x)) by.set(x, []); by.get(x).push([y, l]); }
  // Thera and Turnur (EVE-Scout) join the map as connections too. Each has dozens of holes, so a
  // chain does not run on THROUGH them (it would swallow half of space): they are shown as an end,
  // unless the chain is asked for from Thera or Turnur itself.
  const scout = await scoutLinks(ctx), scoutHubs = new Set(scout.map(l => l.b_id));
  for (const l of scout) for (const [x, y] of [[l.a_id, l.b_id], [l.b_id, l.a_id]]) { if (!by.has(x)) by.set(x, []); by.get(x).push([y, l]); }
  const seen = new Map([[s.id, 0]]), used = new Set();
  let edge = [s.id];
  for (let d = 1; d <= depth && edge.length; d++) {
    const next = [];
    for (const x of edge) {
      if (scoutHubs.has(x) && x !== s.id) continue;
      for (const [y, l] of by.get(x) || []) { used.add(l); if (!seen.has(y)) { seen.set(y, d); next.push(y); } }
    }
    edge = next;
  }
  const hubs = { Jita: distances(30000142), Amarr: distances(30002187) };
  const nodes = [...seen].map(([id, d]) => {
    const n = node(BY_ID.get(id));
    if (n.sec !== "wh") n.jumps_to = Object.fromEntries(Object.entries(hubs).map(([k, m]) => [k, m.has(id) ? m.get(id) : null]));
    return { ...n, depth: d };
  });
  const ids = nodes.map(n => n.id);
  const counts = ids.length ? (await env.DB.prepare(`SELECT system_id, value, seen_at FROM facts WHERE kind='pilots' AND seen_at>? AND system_id IN (${ids.slice(0, 90).map(() => "?").join(",")})`)
    .bind(iso(new Date(Date.now() - FRESH_PILOTS * 1e3)), ...ids.slice(0, 90)).all()).results : [];
  for (const c of counts) nodes.find(n => n.id === c.system_id).pilots = Number(c.value);
  return json({ system: s.name, depth, nodes, links: [...used].map(l => l.source ? scoutOut(l) : linkOut(l)) }, 200, 30);
}

/** Every open connection, grouped into the chains they form. */
async function chains(env) {
  const links = await openLinks(env), parent = new Map();
  const find = x => { while (parent.get(x) !== x) { parent.set(x, parent.get(parent.get(x))); x = parent.get(x); } return x; };
  for (const l of links) { for (const x of [l.a, l.b]) if (!parent.has(x)) parent.set(x, x); parent.set(find(l.a), find(l.b)); }
  const groups = new Map();
  for (const l of links) { const g = find(l.a); if (!groups.has(g)) groups.set(g, { systems: new Set(), links: 0, latest: "" }); const o = groups.get(g); o.systems.add(l.a); o.systems.add(l.b); o.links++; if (l.seen_at > o.latest) o.latest = l.seen_at; }
  return json({ chains: [...groups.values()].map(g => ({ systems: [...g.systems].map(id => { const n = node(BY_ID.get(id)); return { name: n.name, class: n.class, security: n.security }; }), links: g.links, latest: g.latest }))
    .sort((x, y) => y.latest.localeCompare(x.latest)), links: links.length }, 200, 30);
}

/** A system's signatures: what players' programs read there, plus the Thera and Turnur holes
 *  EVE-Scout lists there (their ids are known without anyone here having scanned them). */
function sigRows(rows, scout, s) {
  const out = rows.map(r => ({ id: r.subject, group: r.value, name: r.extra || "", first_seen: r.since, seen_at: r.seen_at }));
  for (const l of scout) {
    const id = l.sigs[s.name];
    if (!id) continue;
    const have = out.find(x => x.id === id);
    if (have) { have.group ||= "Wormhole"; have.name ||= "Unstable Wormhole"; have.source = "EVE-Scout"; }
    else out.push({ id, group: "Wormhole", name: "Unstable Wormhole", first_seen: l.first_seen, seen_at: l.seen_at, source: "EVE-Scout" });
  }
  return out.sort((x, y) => x.id.localeCompare(y.id));
}

async function oneSystem(env, key, ctx) {
  const s = system(decodeURIComponent(key));
  if (!s) return json({ error: "no such system" }, 404);
  const rows = (await env.DB.prepare("SELECT kind, subject, value, extra, since, seen_at, agree FROM facts WHERE system_id=? ORDER BY kind, subject")
    .bind(s.id).all()).results;
  const p = rows.find(r => r.kind === "pilots");
  const fresh = p && Date.now() - Date.parse(p.seen_at) < FRESH_PILOTS * 1e3;
  const order = r => ROMAN.indexOf(r.subject.split(" ").pop());
  const scout = (await scoutLinks(ctx)).filter(l => l.a_id === s.id || l.b_id === s.id);
  const links = (await openLinks(env)).filter(l => l.a === s.id || l.b === s.id).map(linkOut).concat(scout.map(scoutOut));
  const sigAfter = iso(new Date(Date.now() - SIG_HOURS * 3600e3));
  // an owner one program reports against what two agreed on: shown as a claim until a second agrees
  const claims = (await env.DB.prepare("SELECT subject, value FROM votes WHERE kind='office' AND system_id=? AND at>? ORDER BY at DESC")
    .bind(s.id, iso(new Date(Date.now() - VOTE_HOURS * 3600e3))).all()).results;
  const api = await feeds(env, ctx), fp = api.freeports[s.id] || [], listed = Object.keys(api.freeports).length > 0;
  const onRecord = rows.filter(r => r.kind === "structure").map(r => r.subject);
  return json({ system: s, wormhole: wormhole(s.name), eve: about(api, s.id),
    connections: links,
    checked: (c => c ? { offices_seen: Number(c.value), seen_at: c.seen_at, agree: c.agree } : null)(rows.find(r => r.kind === "checked")),
    signatures: sigRows(rows.filter(r => r.kind === "sig" && r.seen_at > sigAfter), scout, s),
    gates: neighbours(s.id).map(id => ({ name: BY_ID.get(id).name, security: BY_ID.get(id).security, sec: BY_ID.get(id).sec, region: BY_ID.get(id).region })),
    pilots: p ? { count: Number(p.value), seen_at: p.seen_at, fresh } : null,
    offices: rows.filter(r => r.kind === "office").sort((a, b) => order(a) - order(b))
      .map(r => ({ planet: r.subject, owner: r.value, skyhook: r.extra === "skyhook", since: r.since, seen_at: r.seen_at, agree: r.agree,
        claimed: (claims.find(c => c.subject === r.subject && c.value !== r.value) || {}).value || null })),
    capitals: (await capitalsNow(env, [s.id])).map(({ system_id, ...c }) => c),
    structures: rows.filter(r => r.kind === "structure")
      .map(r => ({ name: r.subject, type: r.value, first_seen: r.since, seen_at: r.seen_at, agree: r.agree, ...(listed ? { freeport: isFreeport(fp, r.subject) } : {}) })),
    // on EVE's list of structures open to all, and not yet seen here by a program
    ...(listed ? { freeports: fp.filter(x => !onRecord.some(n => isFreeport([x], n))).map(([name, type]) => ({ name, type })) } : {}) }, 200, 30);
}

export default {
  async scheduled(event, env, ctx) {       // once an hour: EVE's public API
    ctx.waitUntil(refresh(env));
    ctx.waitUntil(dumpAge(env).then(age => (age > DUMP_AGE ? makeDump(env) : null)).catch(() => {}));      // and once a day: the file under /data/
  },
  async fetch(req, env, ctx) {
    const url = new URL(req.url), path = url.pathname.replace(/\/+$/, "");
    try {
      if (req.method === "OPTIONS") return readableBy(new Response(null, { status: 204, headers: CORS }), req, path);
      if (req.method === "POST" && path === "/v1/report") return await report(req, env, ctx);
      if (req.method !== "GET") return json({ error: "method" }, 405);
      return readableBy(await kept(url, ctx, () => answer(url, path, env, ctx)), req, path);
    } catch (e) {
      return readableBy(json({ error: "server error", detail: String(e && e.message || e).slice(0, 200) }, 500), req, path);
    }
  },
};

async function answer(url, path, env, ctx) {
    {
      if (path === "/data/latest.json") {       // the daily file (see makeDump)
        return new Response(await dump(env), { headers: { "content-type": "application/json; charset=utf-8", "cache-control": "public, max-age=3600" } });
      }
      if (path.startsWith("/v1/panel/")) {      // what the program's panels show for one system, in ONE answer (one request, not three)
        const key = path.slice(10), sys = await oneSystem(env, key, ctx);
        if (sys.status !== 200) return sys;
        const ch = await chain(env, key, 5, ctx);
        return json({ system: await sys.json(), chain: ch.status === 200 ? await ch.json() : null,
          thera: await thera(decodeURIComponent(key), url.searchParams.get("to"), ctx) }, 200, 30);
      }
      if (path.startsWith("/v1/system/")) return await oneSystem(env, path.slice(11), ctx);
      if (path.startsWith("/v1/chain/")) return await chain(env, path.slice(10), Math.max(1, Math.min(8, Number(url.searchParams.get("depth")) || 5)), ctx);
      if (path === "/v1/chains") return await chains(env);
      if (path === "/v1/notable") return json({ ded: DED_NAMES }, 200, 86400);       // for the program: which combat sites to share
      if (path === "/v1/scanned") {           // scanned-down sites worth the trip, while they last
        const rows = (await env.DB.prepare("SELECT system_id, subject, value, extra, since, seen_at FROM facts WHERE kind='sig' AND extra!='' AND value IN ('Combat Site','Data Site','Relic Site','Gas Site','Ore Site','Ice Belt') AND seen_at>? ORDER BY since DESC LIMIT 2000")
          .bind(iso(new Date(Date.now() - SCANNED_HOURS * 3600e3))).all()).results;
        const from = system(url.searchParams.get("from")), d = from ? distances(from.id) : null;
        const sites = [];
        for (const r of rows) {
          const n = notable(r.value, r.extra), s = BY_ID.get(r.system_id);
          if (!n) continue;
          sites.push({ system: s.name, region: s.region, security: s.security, sec: s.sec, id: r.subject, group: r.value, name: n.name,
            kind: n.kind, rating: n.rating ?? null, level: n.level ?? null, first_seen: r.since, seen_at: r.seen_at,
            jumps: d ? (d.has(s.id) ? d.get(s.id) : null) : undefined });
        }
        return json({ from: from ? from.name : null, shown_for_hours: SCANNED_HOURS, sites: sites.slice(0, 400) }, 200, 30);
      }
      if (path === "/v1/pilots") {
        const rows = (await env.DB.prepare("SELECT system_id, value, seen_at FROM facts WHERE kind='pilots' AND seen_at>?")
          .bind(iso(new Date(Date.now() - FRESH_PILOTS * 1e3))).all()).results;
        return json({ within_seconds: FRESH_PILOTS, systems: rows.map(r => ({ id: r.system_id, name: BY_ID.get(r.system_id).name, count: Number(r.value), seen_at: r.seen_at })) }, 200, 30);
      }
      if (path === "/v1/offices") {
        const owner = (url.searchParams.get("owner") || "").trim();
        if (!owner) return json({ error: "owner= is needed" }, 400);
        const rows = (await env.DB.prepare("SELECT system_id, subject, value, extra, since, seen_at, agree FROM facts WHERE kind='office' AND value=? COLLATE NOCASE ORDER BY subject LIMIT 2000")
          .bind(owner).all()).results;      // (index facts_owner: without it this read every office)
        return json({ owner, offices: rows.map(r => ({ planet: r.subject, system: BY_ID.get(r.system_id).name, region: BY_ID.get(r.system_id).region, skyhook: r.extra === "skyhook", since: r.since, seen_at: r.seen_at, agree: r.agree })) }, 200, 60);
      }
      if (path === "/v1/recent") {
        const rows = (await env.DB.prepare("SELECT kind, system_id, subject, value, extra, since, agree FROM facts WHERE kind IN ('office','structure') ORDER BY since DESC LIMIT 60").all()).results;
        return json({ recent: rows.map(r => ({ kind: r.kind, system: BY_ID.get(r.system_id).name, region: BY_ID.get(r.system_id).region, subject: r.subject, value: r.value,
          ...(r.kind === "office" ? { skyhook: r.extra === "skyhook" } : {}), since: r.since, agree: r.agree })) }, 200, 30);
      }
      if (path === "/v1/regions") {
        return json({ regions: [...REGIONS.values()].map(r => ({ name: r.name, systems: r.systems.length, space: r.systems[0].sec === "wh" ? "wormhole" : "known" })).sort((a, b) => a.name.localeCompare(b.name)) }, 200, 86400);
      }
      if (path === "/v1/overview") {          // for the front page: the busiest systems of the last hour, and what is on record in each region
        // Counting per region reads every row of facts, so it is done every few hours and the answer saved.
        const c = await saved(env, "overview", totalsAge(env), async () => {
          const rows = (await env.DB.prepare("SELECT system_id, SUM(kind='office') offices, SUM(kind='structure') structures FROM facts WHERE kind IN ('office','structure','checked') GROUP BY system_id").all()).results;
          const per = {};
          for (const r of rows) {
            const s = BY_ID.get(r.system_id);
            if (!s) continue;
            const e = per[s.region] ||= { offices: 0, structures: 0, covered: 0 };
            e.offices += r.offices; e.structures += r.structures; e.covered++;
          }
          return { per };
        });
        const api = await feeds(env, ctx);
        const busiest = Object.entries(api.activity || {}).filter(([id, a]) => BY_ID.has(+id) && a[0] > 0).sort((p, q) => q[1][0] - p[1][0]).slice(0, 8)
          .map(([id, a]) => { const s = BY_ID.get(+id); return { name: s.name, region: s.region, security: s.security, sec: s.sec, jumps: a[0], ship_kills: a[1] }; });
        const band = list => { const n = {}; for (const s of list) n[s.sec] = (n[s.sec] || 0) + 1; return Object.keys(n).sort((a, b) => n[b] - n[a])[0]; };
        return json({ eve_at: api.at, counted_at: c.at, busiest, regions: [...REGIONS.values()].map(r => ({ name: r.name, systems: r.systems.length, band: band(r.systems),
          ...(c.per[r.name] || { offices: 0, structures: 0, covered: 0 }) })).sort((a, b) => a.name.localeCompare(b.name)) }, 200, api.at ? 300 : 0);
      }
      if (path.startsWith("/v1/region/")) {
        const reg = REGIONS.get(decodeURIComponent(path.slice(11)).trim().toLowerCase());
        if (!reg) return json({ error: "no such region" }, 404);
        const ids = reg.systems.map(s => s.id), inside = new Set(ids);
        const facts = {};
        for (let i = 0; i < ids.length; i += 90) {            // D1 allows about a hundred values in one question
          const part = ids.slice(i, i + 90);
          const rows = (await env.DB.prepare(`SELECT system_id, kind, COUNT(*) n, MAX(seen_at) latest, MAX(CASE WHEN kind='pilots' THEN value END) pilots, SUM(kind='office' AND extra='skyhook') skyhooks FROM facts WHERE system_id IN (${part.map(() => "?").join(",")}) GROUP BY system_id, kind`).bind(...part).all()).results;
          for (const r of rows) (facts[r.system_id] ||= {})[r.kind] = r;
        }
        // which kinds of structure each system has on record ({Astrahus: 2, Athanor: 1}): the map can show a kind.
        // With a list of freeports to hand: free = what EVE lists as open to all there, shut = on record and not on that list.
        const api = await feeds(env, ctx), listed = Object.keys(api.freeports).length > 0;
        const types = {}, free = {}, shut = {};
        const count = (into, id, kind) => { const e = into[id] ||= {}; e[kind || "Structure"] = (e[kind || "Structure"] || 0) + 1; };
        for (let i = 0; i < ids.length; i += 90) {
          const part = ids.slice(i, i + 90);
          const rows = (await env.DB.prepare(`SELECT system_id, subject, value FROM facts WHERE kind='structure' AND system_id IN (${part.map(() => "?").join(",")})`).bind(...part).all()).results;
          for (const r of rows) {
            if (r.value) count(types, r.system_id, r.value);
            if (listed && !isFreeport(api.freeports[r.system_id], r.subject)) count(shut, r.system_id, r.value);
          }
        }
        if (listed) for (const id of ids) for (const [, kind] of api.freeports[id] || []) count(free, id, kind);
        const fresh = iso(new Date(Date.now() - FRESH_PILOTS * 1e3));
        const caps = {};                    // capitals on grid in the last quarter hour: system id -> {hull: how many}
        for (const c of await capitalsNow(env, ids)) (caps[c.system_id] ||= {})[c.hull] = c.count;
        const gates = [], out = [];
        for (const s of reg.systems) for (const b of neighbours(s.id)) {
          if (inside.has(b)) { if (s.id < b) gates.push([s.id, b]); }
          else out.push({ from: s.id, to: b, name: BY_ID.get(b).name, region: BY_ID.get(b).region, x: BY_ID.get(b).x, y: BY_ID.get(b).y });
        }
        return json({ region: reg.name, eve_at: api.at, freeports: listed, gates, out, systems: reg.systems.map(s => {
          const f = facts[s.id] || {};
          return { id: s.id, name: s.name, x: s.x, y: s.y, security: s.security, sec: s.sec, constellation: s.constellation, planets: s.planets,
            offices: f.office ? f.office.n : 0, skyhooks: f.office ? f.office.skyhooks : 0, structures: f.structure ? f.structure.n : 0, types: types[s.id] || {}, capitals: caps[s.id] || {},
            ...(listed ? { free: free[s.id] || {}, shut: shut[s.id] || {} } : {}),
            pilots: f.pilots && f.pilots.latest > fresh ? Number(f.pilots.pilots) : null,
            jumps: about(api, s.id).jumps, ship_kills: about(api, s.id).ship_kills, pod_kills: about(api, s.id).pod_kills,
            npc_kills: about(api, s.id).npc_kills, sov: about(api, s.id).sov,
            checked: f.checked ? f.checked.latest : null,
            latest: [f.office, f.structure, f.pilots, f.sig, f.checked].filter(Boolean).map(x => x.latest).sort().pop() || null };
        }) }, 200, 30);
      }
      if (path === "/v1/version") return json({ version: RELEASE.version, page: "/?get" }, 200, 600);
      if (path === "/v1/capitals") {        // every capital seen on grid in the last quarter of an hour
        return json({ within_seconds: CAPITAL_FRESH, capitals: (await capitalsNow(env)).map(({ system_id, ...c }) => {
          const s = BY_ID.get(system_id); return { system: s.name, region: s.region, security: s.security, sec: s.sec, ...c }; }) }, 200, 30);
      }
      if (path === "/v1/systems") {
        if (url.searchParams.get("full")) return json({ systems: [...BY_ID.values()].map(s => ({ id: s.id, name: s.name, planets: s.planets, region: s.region, sec_class: s.sec })) }, 200, 86400);
        return json({ systems: [...BY_ID.values()].map(s => [s.name, s.region, s.security, s.sec]) }, 200, 86400);
      }
      if (path === "/v1/thera") {
        return json(await thera(url.searchParams.get("from"), url.searchParams.get("to"), ctx), 200, 60);
      }
      if (path.startsWith("/v1/wormhole/")) {
        const w = wormhole(decodeURIComponent(path.slice(13)));
        return w ? json(w, 200, 86400) : json({ error: "not a wormhole system" }, 404);
      }
      if (path === "/v1/route") {
        const got = routeDestination(url.searchParams.get("text"), url.searchParams.get("from"));
        return json(got || { dest: null, cleared: false, unsure: true }, 200, 300);
      }
      if (path === "/v1/activity") {          // every system's last hour, for maps: {id: [jumps, ship kills, pod kills, npc kills]}
        const api = await feeds(env, ctx);
        return json({ at: api.at, activity: api.activity }, 200, 300);
      }
      if (path === "/v1/stats") {
        // Counting reads every row on record, so it is done every few hours and the answer saved.
        const t = await saved(env, "totals", totalsAge(env), async () => {
          const rows = (await env.DB.prepare("SELECT kind, COUNT(*) n, COUNT(DISTINCT system_id) systems, MAX(seen_at) latest FROM facts GROUP BY kind").all()).results;
          const r = await env.DB.prepare("SELECT COUNT(*) n, (SELECT COUNT(DISTINCT reporter) FROM quota) reporters FROM reports").first();
          return { facts: rows, reports: r.n, reporters: r.reporters };
        });
        return json({ facts: t.facts, reports: t.reports, reporters: t.reporters, systems_known: COUNT, counted_at: t.at }, 200, 300);
      }
      return json({ name: "OpenEVE", data: "/data/latest.json" }, path && path !== "/v1" ? 404 : 200);
    }
}
