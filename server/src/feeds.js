// What EVE's own public API (ESI) says about every system: jumps and kills of the last hour, who
// holds sovereignty, faction warfare, incursions. Fetched about once an hour and kept as whole
// documents (five database writes an hour, not one per system).
const ESI = "https://esi.evetech.net/latest";
const HEAD = { "user-agent": "openeve-server", accept: "application/json" };
const MAX_AGE = 65 * 60e3;
const FACTIONS = { 500001: "Caldari State", 500002: "Minmatar Republic", 500003: "Amarr Empire", 500004: "Gallente Federation",
  500010: "Guristas Pirates", 500011: "Angel Cartel" };
let memo = { at: 0, data: null };

const get = async path => { const r = await fetch(ESI + path, { headers: HEAD }); if (!r.ok) throw new Error(path + " " + r.status); return r.json(); };

async function names(ids) {
  const out = {};
  for (let i = 0; i < ids.length; i += 900) {
    const r = await fetch(ESI + "/universe/names/", { method: "POST", headers: { ...HEAD, "content-type": "application/json" }, body: JSON.stringify(ids.slice(i, i + 900)) });
    if (r.ok) for (const x of await r.json()) out[x.id] = x.name;
  }
  return out;
}

/** Fetch everything again and store it. One failed source leaves the old copy of that source. */
export async function refresh(env) {
  const at = new Date().toISOString().slice(0, 19) + "Z", docs = {};
  try {
    const [kills, jumps] = await Promise.all([get("/universe/system_kills/"), get("/universe/system_jumps/")]);
    const a = {};
    for (const j of jumps) a[j.system_id] = [j.ship_jumps, 0, 0, 0];
    for (const k of kills) { (a[k.system_id] ||= [0, 0, 0, 0])[1] = k.ship_kills; a[k.system_id][2] = k.pod_kills; a[k.system_id][3] = k.npc_kills; }
    docs.activity = a;                       // system id -> [jumps, ship kills, pod kills, npc kills]
  } catch {}
  try {
    const sov = (await get("/sovereignty/map/")).filter(s => s.alliance_id || s.faction_id);
    const who = await names([...new Set(sov.map(s => s.alliance_id).filter(Boolean))]);
    docs.sov = Object.fromEntries(sov.map(s => [s.system_id, s.alliance_id ? who[s.alliance_id] || String(s.alliance_id) : FACTIONS[s.faction_id] || ""]).filter(x => x[1]));
  } catch {}
  try {
    docs.fw = Object.fromEntries((await get("/fw/systems/")).map(s => [s.solar_system_id,
      [FACTIONS[s.occupier_faction_id] || "", s.contested, s.victory_points_threshold ? Math.round(100 * s.victory_points / s.victory_points_threshold) : 0]]));
  } catch {}
  try {
    const inc = {};
    for (const i of await get("/incursions/")) for (const id of i.infested_solar_systems || []) inc[id] = i.state;
    docs.incursions = inc;
  } catch {}
  for (const [name, body] of Object.entries(docs))
    await env.DB.prepare("INSERT OR REPLACE INTO feeds(name, at, body) VALUES(?,?,?)").bind(name, at, JSON.stringify(body)).run();
  memo = { at: 0, data: null };
  return Object.keys(docs);
}

/** {activity, sov, fw, incursions, at}: read once and remembered for a few minutes. When the copy
 *  is over an hour old a fresh one is fetched in the background; this answer does not wait for it. */
export async function feeds(env, ctx) {
  if (memo.data && Date.now() - memo.at < 5 * 60e3) return memo.data;
  const rows = (await env.DB.prepare("SELECT name, at, body FROM feeds").all()).results;
  const data = { activity: {}, sov: {}, fw: {}, incursions: {}, freeports: {}, at: null };
  for (const r of rows) { data[r.name] = JSON.parse(r.body); if (r.name === "activity") data.at = r.at; }
  if (data.at) memo = { at: Date.now(), data };         // an empty copy is not worth remembering
  if ((!data.at || Date.now() - Date.parse(data.at) > MAX_AGE) && ctx) ctx.waitUntil(refresh(env).catch(() => {}));
  return data;
}

/** The public-API facts of one system, in words. */
export function about(data, id) {
  const a = data.activity[id], fw = data.fw[id];
  return { at: data.at, jumps: a ? a[0] : 0, ship_kills: a ? a[1] : 0, pod_kills: a ? a[2] : 0, npc_kills: a ? a[3] : 0,
    sov: data.sov[id] || null, fw: fw ? { occupier: fw[0], contested: fw[1], percent: fw[2] } : null,
    incursion: data.incursions[id] || null };
}

// ---- freeports: the structures EVE lists as open for anyone to dock at ----
// EVE's public API gives that list as bare ids; a structure's name, system and type are only told to a
// logged-in character, and this server has no logins. So the list comes from outside, already looked up,
// and is kept whole as one more document: system id -> [[name, type], ...].
const letters = s => String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");

/** Store a looked-up list: {structures: [{system_id, name, type}, ...]}. Returns how many were kept. */
export async function putFreeports(env, doc) {
  const by = {};
  let n = 0;
  for (const x of (doc && doc.structures) || []) {
    const id = Number(x && x.system_id), name = String((x && x.name) || "").trim().slice(0, 120);
    if (!Number.isInteger(id) || !name || n >= 20000) continue;
    (by[id] ||= []).push([name, String(x.type || "").trim().slice(0, 40).replace(/^Metenox\b.*/, "Metenox")]); n++;      // the record's own name for a "Metenox Moon Drill"
  }
  await env.DB.prepare("INSERT OR REPLACE INTO feeds(name, at, body) VALUES(?,?,?)").bind("freeports", new Date().toISOString().slice(0, 19) + "Z", JSON.stringify(by)).run();
  memo = { at: 0, data: null };
  return n;
}

/** Is a structure of this name, as a program read it in a system, on that system's list? The overview
 *  cuts long names short, so a long enough beginning counts. */
export function isFreeport(list, name) {
  const want = letters(name);
  return !!want && (list || []).some(([n]) => { const have = letters(n); return have === want || (want.length >= 12 && have.startsWith(want)); });
}
