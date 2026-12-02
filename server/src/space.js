// The map itself: systems, gates, gate distances, wormhole classes, and the open Thera / Turnur holes.
import SYSTEMS from "./systems.json" with { type: "json" };
import GATES from "./gates.json" with { type: "json" };
import WH from "./wormholes.json" with { type: "json" };
import POS from "./positions.json" with { type: "json" };    // system id -> [x, z] in space (EVE's own coordinates / 1e15)

export const BY_ID = new Map(), BY_NAME = new Map(), REGIONS = new Map();
for (const [id, name, region, sec, planets, security, constellation] of SYSTEMS) {
  const at = POS[id];
  const s = { id, name, region, sec, planets, security, constellation, x: at ? at[0] : null, y: at ? at[1] : null };
  BY_ID.set(id, s);
  BY_NAME.set(name.toLowerCase(), s);
  if (!REGIONS.has(region.toLowerCase())) REGIONS.set(region.toLowerCase(), { name: region, systems: [] });
  REGIONS.get(region.toLowerCase()).systems.push(s);
}
const LINKS = new Map();
for (const [a, b] of GATES) {
  if (!LINKS.has(a)) LINKS.set(a, []);
  if (!LINKS.has(b)) LINKS.set(b, []);
  LINKS.get(a).push(b);
  LINKS.get(b).push(a);
}
export const COUNT = SYSTEMS.length;
export const system = key => BY_ID.get(Number(key)) || BY_NAME.get(String(key ?? "").trim().toLowerCase());
export const neighbours = id => LINKS.get(id) || [];

/** Gate jumps from one system to every system it can reach (shortest, any security). */
export function distances(from) {
  const d = new Map([[from, 0]]);
  let edge = [from];
  while (edge.length) {
    const next = [];
    for (const a of edge) for (const b of neighbours(a)) if (!d.has(b)) { d.set(b, d.get(a) + 1); next.push(b); }
    edge = next;
  }
  return d;
}

const WH_LOWER = new Map(Object.keys(WH.systems).map(k => [k.toLowerCase(), k]));
const hull = jump => jump <= 5e6 ? "small" : jump <= 62e6 ? "medium" : jump <= 375e6 ? "large" : jump <= 1e9 ? "xlarge" : "capital";

/** What a J-system is: class, effect at that class's strength, statics. null outside wormhole space. */
export function wormhole(name) {
  const key = WH_LOWER.get(String(name || "").toLowerCase());
  if (!key) return null;
  const [id, cls, effect, statics] = WH.systems[key];
  const c = WH.classes[cls] || {};
  const out = { system: key, system_id: id, class: cls, title: c.title || cls, effect: null, statics: [] };
  if (effect && WH.effects[effect]) {
    const power = Math.max(1, Math.min(6, Number(c.power) || 1));
    out.effect = { name: effect, bonuses: Object.entries(WH.effects[effect]).map(([k, v]) => [k, v[power - 1]]) };
  }
  for (const code of statics) {
    const h = WH.holes[code];
    out.statics.push(h ? { code, dest: h.dest, dest_title: (WH.classes[h.dest] || {}).title || h.dest, hours: h.hours,
      size: hull(h.jump), jump_mass: h.jump, total_mass: h.total } : { code });
  }
  return out;
}

const SIZES = ["small", "medium", "large", "xlarge", "capital"];
const SCOUT = "https://api.eve-scout.com/v2/public/signatures";

/** EVE-Scout's list of open Thera and Turnur wormholes, kept for five minutes at Cloudflare's edge. */
async function signatures(ctx) {
  const key = new Request("https://openeve.internal/eve-scout");
  const hit = await caches.default.match(key);
  if (hit) return { rows: await hit.json(), ok: true };
  try {
    const r = await fetch(SCOUT, { headers: { "user-agent": "openeve-server", accept: "application/json" } });
    if (!r.ok) throw new Error(String(r.status));
    const rows = (await r.json()).filter(x => x.signature_type === "wormhole" && x.completed);
    const keep = new Response(JSON.stringify(rows), { headers: { "cache-control": "max-age=300", "content-type": "application/json" } });
    if (ctx) ctx.waitUntil(caches.default.put(key, keep)); else await caches.default.put(key, keep);
    return { rows, ok: true };
  } catch { return { rows: [], ok: false }; }
}

/** Thera and Turnur from where you are: every open hole with its gate distance from `from`, and,
 *  with a destination, whether going through beats the gates. Same shape for browser and overlay. */
export async function thera(from, to, ctx) {
  const { rows, ok } = await signatures(ctx);
  const here = system(from), dest = to ? system(to) : null;
  const out = { here: here ? here.name : null, dest: dest && (!here || dest.id !== here.id) ? dest.name : null, ok, direct: null, hubs: [] };
  const dFrom = here ? distances(here.id) : new Map(), dTo = out.dest ? distances(dest.id) : new Map();
  const n = (m, id) => m.has(id) ? m.get(id) : null;
  if (out.dest) out.direct = n(dFrom, dest.id);
  for (const hub of [...new Set(rows.map(x => x.out_system_name))].sort()) {
    const holes = rows.filter(x => x.out_system_name === hub).map(x => {
      const sy = BY_ID.get(x.in_system_id);
      return { system: x.in_system_name, region: x.in_region_name, class: x.in_system_class, sec: sy ? sy.security : null,
        from_here: here ? n(dFrom, x.in_system_id) : null, to_dest: out.dest ? n(dTo, x.in_system_id) : null,
        size: x.max_ship_size, hours: x.remaining_hours, sig_out: x.in_signature, sig_in: x.out_signature, type: x.wh_type };
    });
    holes.sort((a, b) => (a.from_here === null) - (b.from_here === null) || (a.from_here ?? 0) - (b.from_here ?? 0) || a.system.localeCompare(b.system));
    let via = null;
    if (out.dest) for (const a of holes) for (const b of holes) {
      if (a === b || a.from_here === null || b.to_dest === null) continue;
      const total = a.from_here + b.to_dest + 2;               // in through one hole, out through the other
      const rank = s => SIZES.includes(s) ? SIZES.indexOf(s) : 9;
      if (!via || total < via.jumps) via = { jumps: total, enter: a.system, exit: b.system, size: rank(a.size) <= rank(b.size) ? a.size : b.size };
    }
    out.hubs.push({ name: hub, holes, via });
  }
  return out;
}

const LOOKALIKE = { "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T", "Х": "X", "У": "Y",
  "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y" };
function near(a, b) {                        // edit distance, given up past 2
  if (Math.abs(a.length - b.length) > 2) return 9;
  let prev = [...Array(b.length + 1).keys()];
  for (let i = 1; i <= a.length; i++) {
    const row = [i];
    for (let j = 1; j <= b.length; j++) row.push(Math.min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)));
    prev = row;
  }
  return prev[b.length];
}

/** The system a line read off the client's Route box names ("Keba 0.5 < Maal < Aridia | 34 Jumps"):
 *  the destination. A system nearer than the route is long cannot be its end (it is the next system,
 *  read when the destination line was missed), so it is refused. null when it cannot be told. */
export function routeDestination(text, from) {
  const lines = String(text || "").split("|").map(x => x.trim()).filter(Boolean);
  if (lines.some(x => /no\s*destination/i.test(x))) return { dest: null, cleared: true };
  const told = lines.map(x => x.match(/^(\d+)\s*Jumps?$/i)).filter(Boolean).map(m => Number(m[1]))[0];
  const here = system(from), d = here ? distances(here.id) : null;
  for (const line of lines) {
    if (/^\d+\s*Jumps?$/i.test(line)) continue;
    const words = [...line].map(ch => LOOKALIKE[ch] || ch).join("").replace(/[^\w' -]/g, " ").split(/\s+/).filter(Boolean);
    let hit = null;
    for (const k of [3, 2, 1]) if (!hit && words.length >= k) hit = BY_NAME.get(words.slice(0, k).join(" ").toLowerCase());
    if (!hit && words.length) {
      const w = words[0].toLowerCase();
      if (w.length >= 4) for (const [name, s] of BY_NAME) if (name[0] === w[0] && near(w, name) <= 1) { hit = s; break; }
    }
    if (!hit || (here && hit.id === here.id)) continue;
    const gap = d && told ? d.get(hit.id) : undefined;
    if (gap !== undefined && (gap > told || (gap === 1 && told > 1))) continue;
    return { dest: hit.name, cleared: false };
  }
  return null;
}

/** What a wormhole type is: {hours it lives, biggest hull, where it leads}, or null ("K162" is the
 *  far side of any hole and says nothing by itself). */
export function hole(code) {
  const h = WH.holes[String(code || "").toUpperCase()];
  return h ? { hours: h.hours, size: hull(h.jump), dest: h.dest, dest_title: (WH.classes[h.dest] || {}).title || h.dest } : null;
}

/** A system as a node of a chain map. */
export function node(s) {
  const w = wormhole(s.name);
  return { id: s.id, name: s.name, region: s.region, security: s.security, sec: s.sec,
    class: w ? w.class : s.sec, title: w ? w.title : null, effect: w && w.effect ? w.effect.name : null,
    statics: w ? w.statics.map(x => x.code + (x.dest ? " " + x.dest : "")) : [] };
}

/** EVE-Scout's Thera and Turnur wormholes as connections, in the shape the chain and system answers
 *  use for holes players went through. Each end carries its signature id: the one a pilot sees on
 *  the scanner in that system. */
export async function scoutLinks(ctx) {
  const { rows } = await signatures(ctx);
  const z = t => String(t || "").replace(/\.\d+Z$/, "Z");
  return rows.filter(x => BY_ID.has(x.out_system_id) && BY_ID.has(x.in_system_id)).map(x => {
    const hub = BY_ID.get(x.out_system_id), sys = BY_ID.get(x.in_system_id), sigs = {};
    if (x.out_signature) sigs[hub.name] = x.out_signature;
    if (x.in_signature) sigs[sys.name] = x.in_signature;
    return { a: sys.name, b: hub.name, a_id: sys.id, b_id: hub.id, hub: hub.name, sigs, code: x.wh_type || null, from: null,
      size: x.max_ship_size || null, mass: null, eol: Number(x.remaining_hours) < 4, leads_to: null, info_at: null,
      first_seen: z(x.created_at), seen_at: z(x.updated_at || x.created_at), hours_left_at_most: Number(x.remaining_hours) || 0,
      agree: 1, source: "EVE-Scout" };
  });
}
