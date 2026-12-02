// Which scanned-down signatures are worth a place on the public "scanned sites" page, and how they
// rank. Names are as the probe scanner shows them once a site is scanned to 100%.
//
// DED complexes: names and ratings from the EVE University wiki ("Combat site", read 2026-11-30).
// There are no 9/10 sites; Rogue Drones have only 2, 3, 4, 5 and 10.
const DED = {
  1: ["Minmatar Contracted Bio-Farm", "Old Meanie - Cultivation Center", "Pith Robux Asteroid Mining & Co.", "Sansha Military Outpost", "Serpentis Drug Outlet"],
  2: ["Angel Creo-Corp Mining", "Blood Raider Human Farm", "Pith Merchant Depot", "Sansha Acclimatization Facility", "Serpentis Live Cargo Distribution Facilities", "Rogue Drone Infestation Sprout"],
  3: ["Angel Repurposed Outpost", "Blood Raider Intelligence Collection Point", "Guristas Guerilla Grounds", "Sansha's Command Relay Outpost", "Serpentis Narcotic Warehouses", "Rogue Drone Asteroid Infestation"],
  4: ["Angel Cartel Occupied Mining Colony", "Mul-Zatah Monastery", "Guristas Scout Outpost", "Sansha's Nation Occupied Mining Colony", "Serpentis Phi-Outpost", "Drone Infested Mine"],
  5: ["Angel's Red Light District", "Blood Raider Psychotropics Depot", "Guristas Hallucinogen Supply Waypoint", "Sansha's Nation Neural Paralytic Facility", "Serpentis Corporation Hydroponics Site"],
  6: ["Angel Mineral Acquisition Outpost", "Crimson Hand Supply Depot", "Guristas Troop Reinvigoration Camp", "Sansha War Supply Complex", "Serpentis Logistical Outpost"],
  7: ["Angel Military Operations Complex", "Blood Raider Coordination Center", "Gurista Military Operations Complex", "Sansha Military Operations Complex", "Serpentis Paramilitary Complex"],
  8: ["Cartel Prisoner Retention", "Blood Raider Prison Camp", "Pith's Penal Complex", "Sansha Prison Camp", "Serpentis Prison Camp"],
  10: ["Angel Cartel Naval Shipyard", "Blood Raider Naval Shipyard", "The Maze", "Centus Assembly T.P. Co.", "Serpentis Fleet Shipyard"],
};
// The reader may drop or change an apostrophe, a dot or an ampersand: names are compared without them.
const plain = s => String(s || "").toLowerCase().replace(/['\u2019`]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
const DED_BY_NAME = new Map();
for (const [rating, names] of Object.entries(DED)) for (const n of names) DED_BY_NAME.set(plain(n), { name: n, rating: Number(rating) });

// Relic and data sites carry their tier in the first word. The game gives these no number; the
// levels here are OpenEVE's own ladder, by where the site is found and how hard it is:
//   1 high-sec pirate sites        Local (data) / Crumbling (relic)
//   2 low-sec pirate sites         Regional / Decayed
//   3 null-sec pirate sites        Central / Ruined
//   4 sleeper sites                Unsecured (data) / Forgotten (relic) in wormholes; Limited and
//                                  Standard Sleeper Caches; Covert Research Facilities (ghost sites)
//   5 Superior Sleeper Cache
const TIERS = [
  [5, /^superior sleeper cache\b/],
  [4, /^(limited|standard) sleeper cache\b/], [4, /\bcovert research facility\b/], [4, /^(unsecured|forgotten)\b/],
  [3, /^(detected )?(central|ruined)\b/], [2, /^(regional|decayed)\b/], [1, /^(local|crumbling)\b/],
];
export const MIN_LEVEL = 3;          // relic and data sites below this are not listed

/** Lower-case, punctuation-free names of the DED complexes, so a program can tell them from the
 *  everyday combat anomalies that fill a scanner and are not worth sharing. */
export const DED_NAMES = [...DED_BY_NAME.keys()];

/** {kind: "ded", rating} | {kind: "data" | "relic", level} | {kind: "ore" | "ice" | "gas"} | null. */
export function notable(group, name) {
  const p = plain(name);
  if (!p) return null;
  if (group === "Combat Site") {
    const hit = DED_BY_NAME.get(p) || DED_BY_NAME.get(p.replace(/ \d+ 10$/, ""));     // "… Hive (5/10)" style suffixes
    if (hit) return { kind: "ded", rating: hit.rating, name: hit.name };
    if (/^outgrowth rogue drone hive/.test(p)) return { kind: "ded", rating: /10 10/.test(p) ? 10 : 5, name };
    return null;
  }
  // Mineral spawns (ore anomalies: on the scanner without probing), ice belts and gas sites (which
  // have to be scanned down) are listed whatever they are called.
  if (group === "Ore Site") return { kind: "ore", name };
  if (group === "Ice Belt") return { kind: "ice", name };
  if (group === "Gas Site") return { kind: "gas", name };
  if (group === "Data Site" || group === "Relic Site") {
    const tier = TIERS.find(([, re]) => re.test(p));
    return tier && tier[0] >= MIN_LEVEL ? { kind: group === "Data Site" ? "data" : "relic", level: tier[0], name } : null;
  }
  return null;
}
