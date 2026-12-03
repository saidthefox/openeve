// Starts the server locally (wrangler dev, a throwaway local database; or node.mjs with SERVER=node) and plays reports at it the
// way the program does. Asks EVE's public API whether owner names are real corporations.
import { spawn, execSync } from "node:child_process";
import assert from "node:assert/strict";
import { rmSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";

// SERVER=node runs the same checks against node.mjs, the server as it runs on a machine of your own.
const port = 8791, base = `http://127.0.0.1:${port}`;
let dev;
if (process.env.SERVER === "node") {
  const db = join(mkdtempSync(join(tmpdir(), "openeve-")), "test.db");
  // a list of freeports beside the database, as someone with an EVE login would leave it: one seen by a program, one not
  writeFileSync(join(dirname(db), "freeports.json"), JSON.stringify({ structures: [
    { system_id: 30004295, name: "Keba - Test Fort", type: "Astrahus" }, { system_id: 30004295, name: "Keba - Open Market", type: "Fortizar" },
    { system_id: 30002053, name: "Hek - Open Yard For Everyone", type: "Athanor" }] }));
  dev = spawn(process.execPath, ["node.mjs"], { stdio: "ignore", detached: true, env: { ...process.env, PORT: String(port), OPENEVE_DB: db } });
} else {
  rmSync(".wrangler/state", { recursive: true, force: true });
  execSync("npx wrangler d1 migrations apply openeve --local", { stdio: "ignore" });
  dev = spawn("npx", ["wrangler", "dev", "--local", "--port", String(port)], { stdio: "ignore", detached: true });
}
const stop = () => { try { process.kill(-dev.pid); } catch {} };
process.on("exit", stop);
const get = async p => (await fetch(base + p)).json();
const post = async (install, reports) => { const r = await fetch(base + "/v1/report", { method: "POST", body: JSON.stringify({ install, client: "test", reports }) }); return { status: r.status, ...(await r.json()) }; };
for (let i = 0; ; i++) { try { await fetch(base + "/"); break; } catch { if (i > 60) throw new Error("server did not start"); await new Promise(r => setTimeout(r, 500)); } }

const now = () => new Date().toISOString(), A = "install-aaaaaaaaaaaaaaaa", B = "install-bbbbbbbbbbbbbbbb";
let r = await post(A, [
  { kind: "office", system: "Keba", subject: "Keba VI", value: "interbus", at: now() },
  { kind: "office", system: "Keba", subject: "Keba XXV", value: "InterBus", at: now() },      // no such planet
  { kind: "office", system: "Keba", subject: "Keba V", value: "Zxqv Garbled Name 1l1", at: now() },   // not a corporation
  { kind: "structure", system: "Keba", subject: "Keba - Test Fort", value: "astrahus", at: now() },
  { kind: "structure", system: "Keba", subject: "Jita - Wrong", value: "", at: now() },
  { kind: "pilots", system: "Keba", subject: "", value: 13, at: now() },
  { kind: "pilots", system: "Nowhere", subject: "", value: 3, at: now() },
  { kind: "pilots", system: "Keba", subject: "", value: "Some Pilot Name", at: now() },                // names are never taken
]);
assert.equal(r.status, 200); assert.equal(r.taken, 3, JSON.stringify(r)); assert.equal(r.refused.length, 5);
let s = await get("/v1/system/Keba");
assert.deepEqual(s.offices.map(o => [o.planet, o.owner, o.agree]), [["Keba VI", "InterBus", 1]]);   // EVE's own spelling
assert.deepEqual(s.structures.map(x => [x.name, x.type]), [["Keba - Test Fort", "Astrahus"]]);
if (process.env.SERVER === "node") {            // the freeport list: only the server on a machine of your own reads one
  assert.equal(s.structures[0].freeport, true);
  assert.deepEqual(s.freeports, [{ name: "Keba - Open Market", type: "Fortizar" }]);
} else assert.equal(s.freeports, undefined);
assert.equal(s.pilots.count, 13); assert.equal(s.pilots.fresh, true);

r = await post(A, [{ kind: "office", system: "Keba", subject: "Keba VI", value: "InterBus", at: now() }]);
assert.equal((await get("/v1/system/Keba")).offices[0].agree, 1, "the same program repeating itself adds nothing");
r = await post(B, [{ kind: "office", system: "Keba", subject: "Keba VI", value: "InterBus", at: now() }]);
assert.equal((await get("/v1/system/Keba")).offices[0].agree, 2, "a second program agreeing counts");

r = await post(B, [{ kind: "office", system: "Keba", subject: "Keba VI", value: "Ngai Tahu", at: now() },
                   { kind: "pilots", system: 30000142, subject: "", value: 1400, at: now() }]);
assert.deepEqual(r.changes, [], "two programs agreed on the old owner: one saying otherwise is held as a claim");
r = await post(A, [{ kind: "office", system: "Keba", subject: "Keba VI", value: "Ngai Tahu", at: now() }]);
assert.deepEqual(r.changes.map(c => [c.subject, c.changed, c.value]), [["Keba VI", "InterBus", "Ngai Tahu"]]);
s = await get("/v1/system/Keba");
assert.deepEqual([s.offices[0].owner, s.offices[0].agree], ["Ngai Tahu", 2], "the newest sighting, said by two, is the picture");
r = await post(A, [{ kind: "office", system: "Keba", subject: "Keba VI", value: "InterBus", at: new Date(Date.now() - 3600e3).toISOString() }]);
assert.equal((await get("/v1/system/Keba")).offices[0].owner, "Ngai Tahu", "an older sighting does not overwrite a newer one");

assert.deepEqual((await get("/v1/offices?owner=ngai tahu")).offices.map(o => o.planet), ["Keba VI"]);
assert.deepEqual((await get("/v1/pilots")).systems.map(x => [x.name, x.count]).sort(), [["Jita", 1400], ["Keba", 13]]);
const st = await get("/v1/stats");
assert.equal(st.reporters, 2); assert.equal(st.systems_known, 7779);
assert.equal(st.reports, 7, "offices and structures are kept one by one; pilot counts are not");
assert.equal((await post("short", [{}])).status, 400);
assert.equal((await fetch(base + "/v1/system/Nope")).status, 404);
// the map: gate distances, Thera, wormholes, regions, the route line off the client
s = await get("/v1/system/Jita");
assert.equal(s.system.security, 0.9); assert.ok(s.gates.some(g => g.name === "Perimeter")); assert.equal(s.wormhole, null);
const wh = await get("/v1/wormhole/J104351");
assert.equal(wh.class, "c3"); assert.ok(wh.statics.length && wh.statics[0].code);
assert.equal((await fetch(base + "/v1/wormhole/Jita")).status, 404);
assert.equal((await get("/v1/system/J104351")).wormhole.class, "c3");
const th = await get("/v1/thera?from=Jita&to=Keba");
assert.equal(th.here, "Jita"); assert.equal(th.dest, "Keba"); assert.ok(th.direct > 20 && th.direct < 45, "Jita to Keba by gate: " + th.direct);
if (th.ok) { assert.ok(th.hubs.length); const k = th.hubs.flatMap(h => h.holes).find(h => ["hs", "ls", "ns"].includes(h.class)); assert.ok(k && k.from_here !== null && k.to_dest !== null); }
const reg = await get("/v1/region/Aridia");
assert.ok(reg.systems.length > 40 && reg.gates.length > 40 && reg.out.length > 0);
assert.equal(reg.systems.find(x => x.name === "Keba").offices, 1);
assert.equal(reg.systems.find(x => x.name === "Keba").pilots, 13);
const forge = await get("/v1/region/The Forge");
assert.ok(forge.systems.find(x => x.name === "Jita").latest, "a pilot count alone is a report of that system");
assert.equal(forge.systems.find(x => x.name === "Perimeter").latest, null);
assert.ok(forge.systems.every(x => typeof x.x === "number" && typeof x.y === "number"), "every system has its place in space");
assert.equal((await get("/v1/regions")).regions.length, 98);
assert.equal((await get("/v1/systems")).systems.length, 7779);
assert.deepEqual((await get("/v1/recent")).recent.map(x => x.subject).sort(), ["Keba - Test Fort", "Keba VI"]);
const route = (t, f) => get(`/v1/route?text=${encodeURIComponent(t)}&from=${f}`);
assert.equal((await route(`Keba 0.5 \u2039 Maal < Aridia | ${th.direct} Jumps`, "Jita")).dest, "Keba");
assert.equal((await route("Keba 0.5 < Maal < Aridia | 3 Jumps", "Jita")).dest, null, "farther away than the route is long");
assert.equal((await route("Тama 9.3 < Isoma < The Citadel | 6 Jumps", "Jita")).dest, "Tama", "a Cyrillic look-alike letter and a misread security");
assert.equal((await route("Perimeter 1.0 < Kimotoro < The Forge | 31 Jumps", "Jita")).dest, null, "one jump away on a 31-jump route is the next system");
assert.equal((await route("No Destination", "Jita")).cleared, true);
// wormholes: connections players went through, signatures, chains
r = await post(A, [
  { kind: "link", system: "Jita", subject: "J104351", value: "B274", sig: "yct-800", at: now() },
  { kind: "link", system: "J104351", subject: "Keba", value: "K162", at: now() },
  { kind: "link", system: "Jita", subject: "Perimeter", value: "", at: now() },            // a gate, not a wormhole
  { kind: "sig", system: "J104351", subject: "abc-123", value: "wormhole", at: now() },
  { kind: "sig", system: "J104351", subject: "not a sig", value: "Wormhole", at: now() },
]);
assert.equal(r.taken, 3, JSON.stringify(r)); assert.equal(r.refused.length, 2);
r = await post(B, [{ kind: "link", system: "J104351", subject: "Jita", value: "K162", sig: "QQQ-111", at: now() }]);   // the far side, by someone else
const ch = await get("/v1/chain/Keba");
assert.deepEqual(ch.nodes.map(n => [n.name, n.depth]).sort(), [["J104351", 1], ["Jita", 2], ["Keba", 0]]);
const jl = ch.links.find(l => [l.a, l.b].includes("Jita"));
assert.deepEqual([jl.code, jl.from, jl.agree, jl.size !== null], ["B274", "Jita", 2, true], "a real type is kept over K162; a second pilot counts");
assert.deepEqual(jl.sigs, { Jita: "YCT-800", J104351: "QQQ-111" }, "each end keeps the signature seen in its own system");
assert.equal(ch.nodes.find(n => n.name === "J104351").class, "c3");
assert.equal(ch.nodes.find(n => n.name === "Jita").jumps_to.Jita, 0);
assert.equal((await get("/v1/chains")).chains[0].systems.length, 3);
assert.deepEqual([(await get("/v1/stats")).reports, (await get("/v1/stats")).counted_at], [7, st.counted_at], "the totals are counted every few hours and saved, not counted on every visit");
s = await get("/v1/system/J104351");
assert.deepEqual(s.signatures.map(x => [x.id, x.group]).sort(), [["ABC-123", "Wormhole"], ["QQQ-111", "Wormhole"]]);
assert.equal(s.connections.length, 2);
assert.ok("jumps" in s.eve && "sov" in s.eve);
assert.ok(!(await get("/v1/recent")).recent.some(x => x.kind === "sig"));
// structures read off an overview: junk is refused, cut-off names are the same structure
r = await post(A, [
  { kind: "structure", system: "Tama", subject: "Tama - Star", value: "Astrahus", at: now() },
  { kind: "structure", system: "Tama", subject: "Tama - < Isoma < The Citadel", value: "Astrahus", at: now() },
  { kind: "structure", system: "Tama", subject: "Tama - No Type Given", value: "", at: now() },
  { kind: "structure", system: "Tama", subject: "Tama - Sopleb's Grey Ha", value: "Astrahus", at: now() },
]);
assert.equal(r.taken, 1, JSON.stringify(r));
r = await post(B, [{ kind: "structure", system: "Tama", subject: "Tama - Sopleb's Grey Harbour", value: "Astrahus", at: now() }]);
r = await post(A, [{ kind: "structure", system: "Tama", subject: "Tama - Sopleb's Grey", value: "Astrahus", at: now() }]);
assert.deepEqual((await get("/v1/system/Tama")).structures.map(x => x.name), ["Tama - Sopleb's Grey Harbour"]);
// "somebody looked": a system with no player offices still shows as checked
r = await post(A, [{ kind: "checked", system: "Amarr", subject: "", value: 0, at: now() }, { kind: "checked", system: "Amarr", subject: "", value: "many", at: now() }]);
assert.equal(r.taken, 1);
s = await get("/v1/system/Amarr");
assert.deepEqual([s.checked.offices_seen, s.offices.length], [0, 0]);
assert.ok((await get("/v1/region/Domain")).systems.find(x => x.name === "Amarr").checked);
// signatures: names once scanned down, and gone when the scanner no longer lists them
r = await post(A, [{ kind: "sig", system: "J104351", subject: "ABC-123", value: "Wormhole", name: "Unstable Wormhole", at: now() },
                   { kind: "sig", system: "J104351", subject: "DAT-001", value: "Data Site", name: "Unsecured Frontier <b>Database</b>", at: now() },
                   { kind: "sig", system: "J104351", subject: "ABC-123", value: "", name: "", at: now() }]);   // a later look, not scanned down
s = await get("/v1/system/J104351");
assert.deepEqual(s.signatures.map(x => [x.id, x.group, x.name]).sort(), [["ABC-123", "Wormhole", "Unstable Wormhole"], ["DAT-001", "Data Site", "Unsecured Frontier bDatabaseb"], ["QQQ-111", "Wormhole", ""]]);
assert.equal(s.connections.length, 2);
r = await post(B, [{ kind: "gone", system: "J104351", subject: "QQQ-111", value: "", at: now() }, { kind: "gone", system: "J104351", subject: "ZZZ-999", value: "", at: now() }]);
assert.equal(r.taken, 1); assert.equal(r.refused[0].why, "not on record");
s = await get("/v1/system/J104351");
assert.ok(!s.signatures.some(x => x.id === "QQQ-111"), "the signature is gone");
assert.deepEqual(s.connections.map(c => [c.a, c.b].sort().join("-")), ["J104351-Keba"], "and so is the connection it was one end of (to Jita)");
r = await post(A, [{ kind: "link", system: "Jita", subject: "J104351", value: "B274", sig: "NEW-777", at: now() }]);   // a new hole between the same two
assert.equal((await get("/v1/system/J104351")).connections.length, 2);
// the public list of scanned sites: DED complexes, and relic and data sites of level 3 and up
r = await post(A, [
  { kind: "sig", system: "Tama", subject: "DED-005", value: "Combat Site", name: "Angels Red Light District", at: now() },      // apostrophe lost in reading
  { kind: "sig", system: "Tama", subject: "CMB-000", value: "Combat Site", name: "Angel Hideout", at: now() },                  // not a DED complex
  { kind: "sig", system: "Keba", subject: "REL-001", value: "Relic Site", name: "Crumbling Sansha Crystal Quarry", at: now() },   // level 1
  { kind: "sig", system: "1DQ1-A", subject: "REL-003", value: "Relic Site", name: "Ruined Serpentis Temple Site", at: now() },    // level 3
  { kind: "sig", system: "J104351", subject: "DAT-004", value: "Data Site", name: "Unsecured Frontier Database", at: now() },     // level 4
  { kind: "sig", system: "Jita", subject: "UNK-000", value: "", name: "", at: now() },
  { kind: "sig", system: "1DQ1-A", subject: "ORE-001", value: "Ore Site", name: "Colossal Asteroid Cluster", at: now() },
  { kind: "sig", system: "Tama", subject: "GAS-001", value: "gas site", name: "Bandit Nebula Gas Site, 100", at: now() },   // what a reader may leave on the end
  { kind: "sig", system: "Tama", subject: "ICE-001", value: "Ice Belt", name: "Clear Icicle Belt", at: now() },
]);
assert.ok((await get("/v1/notable")).ded.includes("angels red light district"));
let sc = await get("/v1/scanned?from=Jita");
assert.deepEqual(sc.sites.map(x => [x.id, x.kind, x.rating ?? x.level, x.name]).sort(), [
  ["DAT-001", "data", 4, "Unsecured Frontier bDatabaseb"], ["DAT-004", "data", 4, "Unsecured Frontier Database"],
  ["DED-005", "ded", 5, "Angel's Red Light District"], ["GAS-001", "gas", null, "Bandit Nebula"], ["ICE-001", "ice", null, "Clear Icicle Belt"],
  ["ORE-001", "ore", null, "Colossal Asteroid Cluster"], ["REL-003", "relic", 3, "Ruined Serpentis Temple Site"]]);
assert.ok(sc.sites.find(x => x.id === "DED-005").jumps > 0); assert.equal(sc.sites.find(x => x.id === "DAT-004").jumps, null);
r = await post(B, [{ kind: "gone", system: "Tama", subject: "DED-005", value: "", at: now() }]);
assert.ok(!(await get("/v1/scanned")).sites.some(x => x.id === "DED-005"), "a site that is gone drops off the list");
// a wormhole's info window: lifetime, mass, size, where it leads
r = await post(A, [{ kind: "link", system: "Amarr", subject: "J100001", value: "", sig: "INF-001", at: now(),
                     info: { dest: "Class 1-3 wormhole systems", size: "medium", life: 24, mass: "stable" } }]);
assert.equal(r.taken, 1, JSON.stringify(r));
let li = (await get("/v1/chain/Amarr")).links[0];
assert.deepEqual([li.size, li.mass, li.eol, li.leads_to.from, li.leads_to.text, li.hours_left_at_most], ["medium", "stable", false, "Amarr", "Class 1-3 wormhole systems", 24]);
r = await post(B, [{ kind: "hole", system: "Amarr", subject: "INF-001", value: "P060", at: now(), info: { life: 4, mass: "critical", size: "", dest: "" } },
                   { kind: "hole", system: "Amarr", subject: "NOP-000", value: "", at: now(), info: { mass: "stable" } }]);
assert.equal(r.taken, 1); assert.equal(r.refused.length, 1);
li = (await get("/v1/chain/Amarr")).links[0];
assert.deepEqual([li.code, li.mass, li.size, li.hours_left_at_most <= 4, li.eol], ["P060", "critical", "medium", true, true]);
r = await post(A, [{ kind: "hole", system: "Amarr", subject: "INF-001", value: "", at: now(), info: { mass: "stable" } }]);
assert.equal((await get("/v1/chain/Amarr")).links[0].mass, "critical", "mass never recovers");
// one signature read two ways (0 for 8) is one signature, and is not "gone" a moment after it was seen
const old = new Date(Date.now() - 600e3).toISOString();
r = await post(A, [{ kind: "sig", system: "Hek", subject: "TRP-560", value: "Wormhole", name: "", at: old }]);
r = await post(A, [{ kind: "sig", system: "Hek", subject: "TRP-568", value: "", name: "", at: now() }]);
assert.deepEqual((await get("/v1/system/Hek")).signatures.map(x => x.id), ["TRP-560"]);
r = await post(A, [{ kind: "gone", system: "Hek", subject: "TRP-560", value: "", at: now() }]);
assert.equal(r.refused[0].why, "seen there a moment ago");
assert.equal((await get("/v1/system/Hek")).signatures.length, 1);
// Thera and Turnur holes (EVE-Scout) as connections with their signature ids
if (th.ok) {
  const hole = th.hubs.flatMap(h => h.holes.map(x => ({ ...x, hub: h.name }))).find(x => ["hs", "ls", "ns"].includes(x.class));
  const sy = await get("/v1/system/" + encodeURIComponent(hole.system));
  const c = sy.connections.find(x => x.source === "EVE-Scout");
  assert.ok(c && c.b === hole.hub && c.sigs[hole.system] === hole.sig_out && c.sigs[hole.hub] === hole.sig_in, JSON.stringify(c));
  assert.ok(sy.signatures.some(x => x.id === hole.sig_out && x.source === "EVE-Scout"));
  const chn = await get("/v1/chain/" + encodeURIComponent(hole.system));
  assert.ok(chn.nodes.some(n => n.name === hole.hub) && chn.nodes.length <= 12, "the hub is an end: the chain does not run on through it (" + chn.nodes.length + ")");
  assert.ok((await get("/v1/chain/Thera?depth=1")).nodes.length > 5, "asked from Thera itself, its holes are shown");
}
// what two programs agree on, one alone does not undo
const C = "install-cccccccccccccccc";
await post(A, [{ kind: "office", system: "Hek", subject: "Hek I", value: "InterBus", at: now() }, { kind: "sig", system: "Hek", subject: "TWO-222", value: "Wormhole", name: "", at: new Date(Date.now() - 300e3).toISOString() }]);
await post(B, [{ kind: "office", system: "Hek", subject: "Hek I", value: "InterBus", at: now() }, { kind: "sig", system: "Hek", subject: "TWO-222", value: "", name: "", at: new Date(Date.now() - 200e3).toISOString() }]);
r = await post(C, [{ kind: "office", system: "Hek", subject: "Hek I", value: "Ngai Tahu", at: now() }, { kind: "gone", system: "Hek", subject: "TWO-222", value: "", at: now() }]);
assert.ok(r.refused.some(x => /second/.test(x.why)), JSON.stringify(r));
s = await get("/v1/system/Hek");
assert.deepEqual([s.offices[0].owner, s.offices[0].agree, s.offices[0].claimed], ["InterBus", 2, "Ngai Tahu"], "one program's word is a claim");
assert.ok(s.signatures.some(x => x.id === "TWO-222"));
r = await post(C, [{ kind: "office", system: "Hek", subject: "Hek I", value: "Ngai Tahu", at: now() }]);            // the same program again: still one
assert.equal((await get("/v1/system/Hek")).offices[0].owner, "InterBus");
r = await post(A, [{ kind: "office", system: "Hek", subject: "Hek I", value: "Ngai Tahu", at: now() }, { kind: "gone", system: "Hek", subject: "TWO-222", value: "", at: now() }]);
s = await get("/v1/system/Hek");
assert.deepEqual([s.offices[0].owner, s.offices[0].agree, s.offices[0].claimed], ["Ngai Tahu", 2, null], "a second program settles it");
assert.ok(!s.signatures.some(x => x.id === "TWO-222"), "and two programs make a signature gone");
const ov = await get("/v1/overview");
const hek = ov.regions.find(x => x.name === "Metropolis"), aridia = ov.regions.find(x => x.name === "Aridia");
assert.ok(ov.regions.length > 60 && Array.isArray(ov.busiest), "the front page's overview lists every region");
assert.deepEqual([hek.band, hek.offices, hek.covered], ["high", 1, 1], JSON.stringify(hek));
assert.ok(aridia.offices >= 1 && aridia.structures >= 1 && aridia.covered >= 1 && aridia.systems > 50, JSON.stringify(aridia));
const pn = await get("/v1/panel/Hek?to=Jita");
assert.deepEqual([pn.system.system.name, pn.chain.system, pn.thera.here, pn.thera.dest], ["Hek", "Hek", "Hek", "Jita"], "the panels' bundle holds the system, its chain and the Thera distances");
assert.deepEqual(pn.system.offices, (await get("/v1/system/Hek")).offices);
assert.equal((await fetch(base + "/v1/panel/Nowhere")).status, 404);
// the daily file, and which web pages may read what from a browser
const file = await get("/data/latest.json");
assert.deepEqual(file.offices.columns.slice(0, 4), ["system", "region", "planet", "owner"]);
assert.ok(file.offices.rows.some(x => x[0] === "Hek" && x[2] === "Hek I" && x[3] === "Ngai Tahu"), "the file holds the offices on record");
assert.ok(file.structures.rows.some(x => x[2] === "Keba - Test Fort" && x[3] === "Astrahus") && file.made_at);
assert.equal((await get("/data/latest.json")).made_at, file.made_at, "and is handed out as made, not made again");
const who = async (p, origin) => (await fetch(base + p, { headers: origin ? { origin } : {} })).headers.get("access-control-allow-origin");
assert.equal(await who("/v1/system/Keba", "https://example.com"), null, "another website's pages may not read the pages' own addresses");
assert.equal(await who("/v1/system/Keba", "https://openeve.space"), "https://openeve.space");
assert.equal(await who("/v1/system/Keba"), null);
assert.equal(await who("/data/latest.json", "https://example.com"), "*", "any page may read the daily file");
if (process.env.SERVER === "node") {            // the map's freeport figures: what EVE lists there, and what is on record and not listed
  r = await post(A, [{ kind: "structure", system: "Hek", subject: "Hek - Private Yard", value: "raitaru", at: now() },
    { kind: "structure", system: "Hek", subject: "Hek - Open Yard F", value: "athanor", at: now() }]);          // a name the overview cut short
  assert.equal(r.taken, 2, JSON.stringify(r));
  const k = (await get("/v1/region/Metropolis")).systems.find(x => x.name === "Hek");
  assert.deepEqual([k.types, k.free, k.shut], [{ Raitaru: 1, Athanor: 1 }, { Athanor: 1 }, { Raitaru: 1 }], JSON.stringify(k));
}
// capitals on grid: hulls and numbers only, on the site for a quarter of an hour, every sighting in the daily file
r = await post(A, [{ kind: "capital", system: "Amamake", subject: "nyx", value: 1, at: now() },
  { kind: "capital", system: "Amamake", subject: "Rifter", value: 3, at: now() },                      // not a capital
  { kind: "capital", system: "Amamake", subject: "Avatar", value: "Some Pilot", at: now() },            // not a count
  { kind: "capital", system: "Amamake", subject: "Revelation", value: 2, at: new Date(Date.now() - 1800e3).toISOString() }]);   // too long ago
assert.equal(r.taken, 1, JSON.stringify(r)); assert.equal(r.refused.length, 3);
r = await post(B, [{ kind: "capital", system: "Amamake", subject: "Nyx", value: 3, at: now() }]);
s = await get("/v1/system/Amamake");
assert.deepEqual(s.capitals.map(c => [c.hull, c.group, c.count, c.most, c.agree]), [["Nyx", "Supercarrier", 3, 3, 2]]);
assert.deepEqual((await get("/v1/capitals")).capitals.map(c => [c.system, c.hull, c.count]), [["Amamake", "Nyx", 3]]);
assert.deepEqual((await get("/v1/region/Heimatar")).systems.find(x => x.name === "Amamake").capitals, { Nyx: 3 });
assert.match((await get("/v1/version")).version, /^\d+\.\d+\.\d+$/);

// skyhooks: a planet in sovereign null has an Orbital Skyhook where its customs office would be, one or the other
r = await post(A, [{ kind: "skyhook", system: "UDVW-O", subject: "UDVW-O VI", value: "interbus", at: now() },
  { kind: "office", system: "UDVW-O", subject: "UDVW-O I", value: "InterBus", at: now() },
  { kind: "skyhook", system: "UDVW-O", subject: "UDVW-O IX", value: "InterBus", at: now() },          // no such planet
  { kind: "checked", system: "UDVW-O", subject: "", value: 2, at: now() }]);
assert.equal(r.taken, 3, JSON.stringify(r)); assert.equal(r.refused.length, 1);
s = await get("/v1/system/UDVW-O");
assert.deepEqual(s.offices.map(o => [o.planet, o.owner, o.skyhook]), [["UDVW-O I", "InterBus", false], ["UDVW-O VI", "InterBus", true]]);
assert.equal(s.checked.offices_seen, 2);
assert.equal((await get("/v1/system/Keba")).offices[0].skyhook, false, "a customs office says so");
// the owner puts a skyhook where its office was: the same fact about the planet, now a skyhook, its owner unchanged
r = await post(B, [{ kind: "skyhook", system: "UDVW-O", subject: "UDVW-O I", value: "InterBus", at: now() }]);
s = await get("/v1/system/UDVW-O");
assert.deepEqual(s.offices.map(o => [o.planet, o.skyhook, o.agree]), [["UDVW-O I", true, 2], ["UDVW-O VI", true, 1]]);
// a skyhook changes hands as an office does, and stays a skyhook
r = await post(B, [{ kind: "skyhook", system: "UDVW-O", subject: "UDVW-O VI", value: "Ngai Tahu", at: now() }]);
assert.equal(r.changes.length, 1, JSON.stringify(r));
s = await get("/v1/system/UDVW-O");
assert.deepEqual(s.offices.map(o => [o.planet, o.owner, o.skyhook]), [["UDVW-O I", "InterBus", true], ["UDVW-O VI", "Ngai Tahu", true]]);
assert.deepEqual((await get("/v1/offices?owner=ngai tahu")).offices.filter(o => o.system === "UDVW-O").map(o => [o.planet, o.skyhook]), [["UDVW-O VI", true]]);
const udvw = (await get("/v1/region/The Kalevala Expanse")).systems.find(x => x.name === "UDVW-O");
assert.deepEqual([udvw.offices, udvw.skyhooks], [2, 2], JSON.stringify(udvw));
assert.ok((await get("/v1/recent")).recent.some(x => x.kind === "office" && x.subject === "UDVW-O VI" && x.skyhook === true));
console.log("all server checks passed");
stop(); process.exit(0);
