// Every module is loaded with the same ?v= value as this file (set once, in index.html). Plain `import ... from './map.js'`
// let a cache pair a new app.js with an old map.js after a deploy, which drew one layout in the other's style.
const V = new URL(import.meta.url).search;
const { h, a, PART, href, sysLink, regLink, ownLink, secEl, secColor, secText, classInfo, timeEl, fmt, agreeEl, reportsEl, table, section, empty, sigOf, rel, eveTime } = await import('./util.js' + V);
const { regionMap, METRICS, typesText } = await import('./map.js' + V);
const { chainMap, leftText, closing } = await import('./chain.js' + V);

const API = '/v1';
const view = document.getElementById('view');
let mapMetric = 'jumps';
let mapLayout = 'schematic';
let mapPick = '';                  // which structures the map picks systems out by: '' (off), 'any', or a type ("Fortizar")
try { mapPick = localStorage.getItem('openeve.pick') || ''; } catch {}
let mapFree = '';                  // and by who may dock: '' (either), 'free' (EVE lists it as open to all) or 'shut' (it does not)
try { mapFree = localStorage.getItem('openeve.free') || ''; } catch {}
const some = o => !!o && Object.keys(o).length > 0;
// does a system have a structure of this kind ('any' for every kind) that fits the freeport choice?
// the three classes of Upwell structure, each a choice of its own beside the single kinds
const CLASSES = { citadel: ['Citadel', /Astrahus|Fortizar|Keepstar/], engineering: ['Engineering complex', /Raitaru|Azbel|Sotiyo/], refinery: ['Refinery', /Athanor|Tatara/] };
const hasKind = (sy, v, fr) => {
  const cls = CLASSES[v];
  const one = o => (v === 'any' ? some(o) : cls ? !!o && Object.keys(o).some(k => cls[1].test(k)) : !!(o && o[v]));
  return fr === 'free' ? one(sy.free) : fr === 'shut' ? one(sy.shut) : (v === 'any' ? sy.structures > 0 : one(sy.types)) || one(sy.free);
};
const picker = (v, fr) => (!v && !fr ? null : sy => hasKind(sy, v || 'any', fr));
try { if (localStorage.getItem('openeve.layout') === 'space') mapLayout = 'space'; } catch {}
try { const m = localStorage.getItem('openeve.metric'); if (m && m in METRICS) mapMetric = m; } catch {}

// ---------- data ----------
// Set when an answer shown in this drawing of the page is an old one: the server could not work out a new one
// and gave its last good answer (header x-openeve-as-of), or a panel fell back on what it had stored.
// The page then says "not updating" (the panels' dot turns amber) while still showing what was known.
let sawOld = false;
async function ask(path) {
  // 'no-cache': the browser asks every time instead of trusting its own copy. How long an answer may be kept is the
  // record's and its front cache's business (seconds); a browser told otherwise would show hours-old answers.
  const r = await fetch(API + path, { headers: { accept: 'application/json' }, cache: 'no-cache' });
  if (r.ok && r.headers.get('x-openeve-as-of')) sawOld = true;
  if (!r.ok) {
    const e = new Error(r.status === 404 ? 'not found' : `The server answered ${r.status}.`);
    e.status = r.status;
    throw e;
  }
  return r;
}
// The program shows several panels at once, each its own page, and five of them want the same system. They share
// one browser profile, so they can share answers: the first panel to ask fetches (a lock makes the others wait
// for it), and stores the answer where all of them find it. One request to the server, not one per panel.
//   keepMs:   an answer stored this recently is good enough (set per panel in render(), just under its clock)
//   notBefore: after the program asked for a refresh, only an answer stored since then will do
const SHARE = PART && typeof caches !== 'undefined' && navigator.locks ? 'openeve-panels' : null;
let keepMs = 25000, notBefore = 0;
async function api(path) {
  if (!SHARE) return (await ask(path)).json();
  const keep = keepMs, since = notBefore;
  try {
    return await navigator.locks.request('openeve:' + path, async () => {
      const store = await caches.open(SHARE), key = API + path;
      const hit = await store.match(key), at = hit ? Number(hit.headers.get('x-stored')) : 0;
      if (hit && at >= since && Date.now() - at < keep) { if (hit.headers.get('x-old')) sawOld = true; return hit.json(); }
      const before = sawOld;
      sawOld = false;
      let text;
      try { text = await (await ask(path)).text(); }
      catch (e) {
        sawOld = before;
        // the record cannot be reached or cannot answer: what this computer last had, up to a day old, is better than nothing
        if (hit && (!e.status || e.status >= 500) && Date.now() - at < 86400e3) { sawOld = true; return hit.json(); }
        throw e;
      }
      const old = sawOld;
      sawOld = before || old;
      await store.put(key, new Response(text, { headers: { 'content-type': 'application/json', 'x-stored': String(Date.now()), ...(old ? { 'x-old': '1' } : {}) } }));
      if (Math.random() < 0.03) for (const k of await store.keys()) {       // now and then: drop answers nobody will ask for again
        const old = await store.match(k);
        if (old && Date.now() - Number(old.headers.get('x-stored')) > 3600e3) await store.delete(k);
      }
      return JSON.parse(text);
    });
  } catch (e) {
    if (e && e.status) throw e;                // the server's own answer (404, 500): not a sharing problem
    return (await ask(path)).json();           // storage refused or full: ask directly
  }
}
// optional data: a failed side request must not take the page down
const soft = p => p.catch(e => ({ _error: e }));
const enc = encodeURIComponent;

let systemsP = null;
function systems() {
  if (!systemsP) {
    systemsP = api('/systems').then(d => (d.systems || []).map(r => ({ name: String(r[0]), region: String(r[1] ?? ''), security: r[2], sec: r[3], lc: String(r[0]).toLowerCase() })));
    systemsP.catch(() => { systemsP = null; });
  }
  return systemsP;
}

// ---------- search box ----------
function searchBox({ placeholder, value, big, onPick, systemsOnly, name }) {
  const input = h('input', { type: 'search', placeholder, value: value || null, name, autocomplete: 'off', spellcheck: 'false', 'aria-label': placeholder, role: 'combobox', 'aria-expanded': 'false' });
  const list = h('ul', { role: 'listbox', hidden: true });
  let items = [], active = 0, n = 0;
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); };
  const pick = it => { close(); if (it) onPick(it, input); };
  const paint = () => {
    list.replaceChildren(...items.map((it, i) => h('li', { role: 'option', 'aria-selected': i === active ? 'true' : 'false', onmousedown: e => { e.preventDefault(); pick(it); } },
      h('span', null, it.name),
      it.kind === 'region' ? h('span', null, 'region') : h('span', null, secEl(it.security, it.sec), ' ', it.region))));
    list.hidden = !items.length;
    input.setAttribute('aria-expanded', String(!!items.length));
  };
  const update = async () => {
    const my = ++n, q = input.value.trim().toLowerCase();
    if (!q) { items = []; return paint(); }
    let all;
    try { all = await systems(); } catch { return; }
    if (my !== n) return;
    const pre = [], sub = [], regs = new Set();
    for (const sy of all) {
      const p = sy.lc.indexOf(q);
      if (p === 0) pre.push(sy); else if (p > 0 && sub.length < 12) sub.push(sy);
      if (!systemsOnly && sy.region.toLowerCase().includes(q)) regs.add(sy.region);
    }
    pre.sort((x, y) => x.name.length - y.name.length || x.lc.localeCompare(y.lc));
    const rl = [...regs].sort().slice(0, 3).map(r => ({ kind: 'region', name: r }));
    items = [...pre.slice(0, 10), ...rl, ...sub].slice(0, 12);
    active = 0;
    paint();
  };
  input.addEventListener('input', update);
  input.addEventListener('focus', () => { systems().catch(() => {}); });
  input.addEventListener('blur', close);
  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (!items.length) return;
      e.preventDefault();
      active = (active + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length;
      paint();
    } else if (e.key === 'Enter') {
      if (!list.hidden && items[active]) { e.preventDefault(); pick(items[active]); }
      else if (!systemsOnly && input.value.trim()) { e.preventDefault(); pick({ kind: 'system', name: input.value.trim() }); }
    } else if (e.key === 'Escape') close();
  });
  return h('div', { class: 'search' + (big ? ' big' : '') }, input, list);
}
const goPick = (it, input) => { input.value = ''; input.blur(); go(it.kind === 'region' ? href.region(it.name) : href.system(it.name)); };

// ---------- shared pieces ----------
const SIZE = { small: 'frigate', medium: 'cruiser', large: 'battleship', xlarge: 'freighter' };
const sizeText = sz => (sz ? (SIZE[sz] ? `${sz} (${SIZE[sz]})` : String(sz)) : null);
const CLS = { hs: 'High', ls: 'Low', ns: 'Null' };
function holeClass(hole) {
  const c = String(hole.class || '');
  if (typeof hole.sec === 'number') return secEl(hole.sec, { hs: 'high', ls: 'low', ns: 'null' }[c] || null);
  const wh = /^c\d+$/i.test(c) || !CLS[c];
  return h('span', { class: 'sec', style: `color:${wh ? secColor(null, 'wh') : secColor(null, { hs: 'high', ls: 'low', ns: 'null' }[c])}` }, CLS[c] || c.toUpperCase() || '?');
}
const jumps = n => (n == null ? null : String(n));
const shortPlanet = (planet, system) => (system && String(planet).startsWith(system + ' ') ? String(planet).slice(system.length + 1) : String(planet));
const shortStruct = (name, system) => (system && String(name).startsWith(system + ' - ') ? String(name).slice(system.length + 3) : String(name));
function mass(kg) {
  if (typeof kg !== 'number') return null;
  return kg >= 1e9 ? `${+(kg / 1e9).toFixed(2)} B kg` : `${+(kg / 1e6).toFixed(1)} M kg`;
}
function pilotsText(p) {
  if (!p || !p.fresh) return null;
  return h('span', null, h('b', null, fmt(p.count)), ` in Local `, h('span', { class: 'small' }, '(', timeEl(p.seen_at), ')'));
}
// "Nyx, 2 Revelation" from a list of sightings or from {hull: how many}
const capsText = c => (Array.isArray(c) ? c.map(x => [x.hull, x.count]) : Object.entries(c || {})).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  .map(([hull, n]) => (n > 1 ? `${n} ${hull}` : hull)).join(', ');
const CAPS_NOTE = 'Capital ships a player\u2019s program saw on grid in the last 15 minutes: hulls and numbers only, never whose';
// the capitals on grid in a system, as a table; `where` adds the system's own column
function capitalsTable(rows, where) {
  return table('capitals', [
    where ? { label: 'System', val: r => r.system, cell: r => [sysLink(r.system), secEl(r.security, r.sec)] } : null,
    where ? { label: 'Region', val: r => r.region, cell: r => regLink(r.region) } : null,
    { label: 'Hull', val: r => r.hull, cell: r => h('span', { class: 'danger' }, r.count > 1 ? `${r.count} ${r.hull}` : String(r.hull)) },
    { label: 'Group', val: r => r.group, cell: r => r.group || null },
    { label: 'First seen', val: r => r.first_seen, cell: r => timeEl(r.first_seen) },
    { label: 'Last seen', val: r => r.seen_at, cell: r => timeEl(r.seen_at) },
    { label: 'Reports', num: true, val: r => r.agree, cell: r => agreeEl(r.agree) },
  ].filter(Boolean), rows);
}
function sysHead(d, compact) {
  const sy = d.system;
  const sub = h('div', { class: 'sub' });
  if (sy.region) sub.append(h('span', null, regLink(sy.region)));
  if (sy.constellation) sub.append(h('span', null, sy.constellation));
  if (!compact && sy.planets != null) sub.append(h('span', null, `${sy.planets} planets`));
  const p = pilotsText(d.pilots);
  if (p) sub.append(p);
  if ((d.capitals || []).length) sub.append(h('span', { class: 'danger', title: CAPS_NOTE }, `capital on grid: ${capsText(d.capitals)} (`, timeEl(d.capitals[0].seen_at), ')'));
  return h('div', { class: 'head' },
    h('h1', null, compact ? sysLink(sy.name) : sy.name),
    h('span', { class: 'badge', style: `color:${secColor(sy.security, sy.sec)}` }, sy.sec === 'wh' ? 'WH' : secText(sy.security, sy.sec)),
    sub);
}
function gateChips(gates) {
  if (!gates || !gates.length) return null;
  return h('div', { class: 'chips' }, gates.map(g => h('span', { class: 'chip' }, sysLink(g.name), secEl(g.security, null))));
}
// what a system's list is called: by what stands at its planets
function officesTitle(rows) {
  const hooks = (rows || []).filter(r => r.skyhook).length;
  return !hooks ? 'Customs offices' : hooks === rows.length ? 'Skyhooks' : 'Customs offices and skyhooks';
}
function officesTable(d, compact) {
  const rows = d.offices || [];
  if (!rows.length) {
    const c = d.checked;
    if (c && c.offices_seen === 0) return h('p', { class: 'empty' }, 'Looked at ', timeEl(c.seen_at), ': no customs offices or skyhooks showed on the overview.', c.agree > 1 ? ` \u00b7 ${c.agree} agree` : null);
    return empty('No customs offices or skyhooks on record for this system yet.');
  }
  const name = d.system && d.system.name;
  // a planet in sovereign null has an Orbital Skyhook in its customs office's place: marked where there is one
  const hook = r => (r.skyhook ? h('span', { class: 'small dim', title: 'An Orbital Skyhook stands at this planet in the customs office\u2019s place' }, compact ? ' hook' : ' skyhook') : null);
  const cols = [
    { label: 'Planet', val: r => r.planet, cell: r => [compact ? shortPlanet(r.planet, name) : r.planet, hook(r)] },
    { label: 'Owner', val: r => r.owner, wrap: true, cell: r => [ownLink(r.owner), r.claimed ? h('div', { class: 'small claim', title: 'One program reports this owner. A second must agree before it replaces the one on record.' }, 'claimed: ', ownLink(String(r.claimed))) : null] },
    { label: 'Since', val: r => r.since, cell: r => timeEl(r.since), title: 'When this owner was first reported' },
  ];
  if (!compact) cols.push({ label: 'Last seen', val: r => r.seen_at, cell: r => timeEl(r.seen_at) });
  cols.push({ label: compact ? '' : 'Reports', num: true, val: compact ? null : r => r.agree, cell: r => agreeEl(r.agree) });
  return table('offices', cols, rows);
}
// a system's structures: those a program has seen, then the ones only EVE's list of freeports names
const structRows = d => [...(d.structures || []), ...(d.freeports || []).map(x => ({ ...x, freeport: true, listed: true }))];
function structuresTable(d, compact) {
  const rows = structRows(d);
  if (!rows.length) return empty('No structures on record for this system yet.');
  const name = d.system && d.system.name;
  const cols = [
    { label: 'Structure', val: r => r.name, wrap: true, cell: r => (compact ? shortStruct(r.name, name) : String(r.name)) },
    { label: 'Type', val: r => r.type || null, cell: r => r.type || null },
  ];
  if (rows.some(r => r.freeport)) cols.push({ label: 'Docking', val: r => (r.freeport ? 'freeport' : null),
    cell: r => (r.freeport ? h('span', { class: 'tag', title: 'EVE lists it as open for anyone to dock at' }, 'freeport') : null) });
  if (!compact) cols.push({ label: 'First seen', val: r => r.first_seen, cell: r => (r.listed ? null : timeEl(r.first_seen)) });
  cols.push({ label: 'Last seen', val: r => r.seen_at || null, cell: r => (r.listed ? h('span', { class: 'small', title: 'On EVE\'s list of structures open to all; no program has seen it here yet' }, 'EVE\'s list') : timeEl(r.seen_at)) });
  cols.push({ label: compact ? '' : 'Reports', num: true, val: compact ? null : r => r.agree || null, cell: r => (r.listed ? null : agreeEl(r.agree)) });
  return table('structures', cols, rows);
}
function wormholeBlock(w, compact) {
  const out = [];
  out.push(h('p', null, h('b', null, w.title || String(w.class || '').toUpperCase()),
    w.effect ? [' · ', w.effect.name] : h('span', { class: 'dim' }, ' · no system effect')));
  if (w.effect && w.effect.bonuses && w.effect.bonuses.length) {
    out.push(compact
      ? h('p', { class: 'dim' }, w.effect.bonuses.map(b => `${b[0]} ${b[1]}`).join(', '))
      : table('wh-effect', [{ label: 'Effect', cell: b => String(b[0]) }, { label: '', num: true, cell: b => String(b[1]) }], w.effect.bonuses));
  }
  const st = w.statics || [];
  if (!st.length) out.push(empty('No static connections on record.'));
  else {
    const cols = [
      { label: 'Static', cell: r => String(r.code) },
      { label: 'Leads to', cell: r => r.dest_title || String(r.dest || '').toUpperCase() },
      { label: 'Life', num: true, cell: r => (r.hours != null ? `${r.hours} h` : null) },
      { label: 'Max hull', cell: r => (compact ? r.size : sizeText(r.size)) },
    ];
    if (!compact) cols.push({ label: 'Per jump', num: true, cell: r => mass(r.jump_mass) }, { label: 'Total mass', num: true, cell: r => mass(r.total_mass) });
    out.push(table('wh-statics', cols, st));
  }
  return out;
}
function viaLine(t, hub) {
  if (!hub.via) return null;
  const v = hub.via;
  return h('p', { class: 'via' }, h('b', null, `${v.jumps} via ${hub.name}`), ' (enter ', sysLink(v.enter), ', exit ', sysLink(v.exit), v.size ? `, max hull ${v.size}` : '', ')');
}
function holesTable(id, hub, t, { compact, limit } = {}) {
  let rows = [...(hub.holes || [])].sort((p, q) => (p.from_here ?? 1e9) - (q.from_here ?? 1e9));
  if (limit) rows = rows.slice(0, limit);
  if (!rows.length) return empty(`No open ${hub.name} connections listed.`);
  const cols = [
    { label: 'System', val: r => r.system, cell: r => sysLink(r.system) },
    !compact && { label: 'Region', val: r => r.region, cell: r => (r.region ? regLink(r.region) : null) },
    { label: 'Sec', val: r => r.sec ?? null, cell: r => holeClass(r) },
    t.here && { label: compact ? 'Jumps' : `From ${t.here}`, num: true, val: r => r.from_here, cell: r => jumps(r.from_here) },
    t.dest && { label: compact ? 'To dest' : `To ${t.dest}`, num: true, val: r => r.to_dest, cell: r => jumps(r.to_dest) },
    { label: compact ? 'Hull' : 'Max hull', val: r => r.size, cell: r => (compact ? r.size : sizeText(r.size)) },
    { label: 'Left', num: true, val: r => r.hours, cell: r => (r.hours != null ? `${r.hours} h` : null), title: 'Estimated hours until the hole closes' },
    !compact && { label: 'Sig out / in', cell: r => [r.sig_out, r.sig_in].filter(Boolean).join(' / ') || null, title: `Signature in the k-space system / inside ${hub.name}` },
    !compact && { label: 'Type', val: r => r.type, cell: r => r.type || null },
  ].filter(Boolean);
  return table(id, cols, rows);
}
function theraBlocks(t, opts) {
  if (t._error) return [empty('Thera and Turnur connections could not be loaded.')];
  if (t.ok === false) return [empty('EVE-Scout could not be reached; the hole list is unavailable right now.')];
  const out = [];
  if (t.here && t.dest) {
    const p = h('p', { class: 'via' });
    p.append(t.direct != null ? h('b', null, `${t.direct} jumps by gate`) : 'No gate route', ` from ${t.here} to ${t.dest}.`);
    out.push(p);
    for (const hub of t.hubs || []) out.push(viaLine(t, hub) || h('p', { class: 'via dim' }, `No route via ${hub.name}.`));
  }
  for (const hub of t.hubs || [])
    out.push(section(opts.limit ? `Nearest ${hub.name} holes` : `${hub.name} · ${(hub.holes || []).length} open`, holesTable('holes-' + hub.name, hub, t, opts)));
  if (!(t.hubs || []).length) out.push(empty('No Thera or Turnur connections listed.'));
  return out;
}
const isJ = d => !!d.system && d.system.sec === 'wh';
function leftEl(hours) {
  const t = leftText(hours);
  return t ? h('span', { class: closing(hours) ? 'amber' : null, style: 'white-space:nowrap' }, t) : null;
}
// links: wormhole connections. here = the system the list belongs to (shows the other end), or null (shows both ends).
// What the hole's info window said. EOL and CRIT are the warnings; "half mass" is quiet; stable or unknown shows nothing.
// The "leads to" hint is shown only on the end it was read from (here = that system, or null on a list of both ends).
function stateEl(l, here, compact) {
  const bits = [];
  if (l.eol) bits.push(h('span', { class: 'warn' }, 'EOL'));
  if (l.mass === 'critical') bits.push(h('span', { class: 'warn crit' }, 'CRIT'));
  else if (l.mass === 'reduced') bits.push(h('span', { class: 'dim' }, 'half mass'));
  const lt = l.leads_to && l.leads_to.text ? l.leads_to : null;
  const mine = lt && (!here || String(lt.from).toLowerCase() === String(here).toLowerCase());
  const hint = mine ? (here ? `leads to ${lt.text}` : `from ${lt.from}: leads to ${lt.text}`) : null;
  if (hint && !compact) bits.push(h('span', { class: 'small' }, hint));
  if (!bits.length && !(hint && compact)) return null;
  const title = [l.info_at ? `Info window read ${rel(l.info_at)} (${eveTime(l.info_at)})` : null, compact ? hint : null].filter(Boolean).join('; ');
  const out = h('span', { class: 'state', title: title || null });
  bits.forEach((b, i) => out.append(i ? ' ' : '', b));
  if (!bits.length) out.append(h('span', { class: 'dim' }, '\u2026'));
  return out;
}
const stateRank = l => (l.mass === 'critical' ? 4 : 0) + (l.eol ? 2 : 0) + (l.mass === 'reduced' ? 1 : 0);
// Wormholes tab: warnings per chain. /v1/chains has no link states, so each row asks /v1/chain/<first system> once
// and the answer is kept until that chain changes.
const chainWarn = new Map();
function chainWarnEl(c) {
  const el = h('span', { class: 'chainwarn' });
  const first = c.systems && c.systems[0] && c.systems[0].name;
  if (!first) return el;
  const k = `${first}|${c.latest}|${c.links}`;
  if (!chainWarn.has(k)) {
    if (chainWarn.size > 300) chainWarn.clear();
    chainWarn.set(k, api('/chain/' + enc(first) + '?depth=5').then(d => {
      const ls = Array.isArray(d.links) ? d.links : [];
      return [ls.filter(l => l.eol).length, ls.filter(l => l.mass === 'critical').length];
    }).catch(() => { chainWarn.delete(k); return [0, 0]; }));
  }
  chainWarn.get(k).then(([eol, crit]) => {
    if (eol) el.append(h('span', { class: 'warn' }, `${eol} EOL`));
    if (crit) el.append(eol ? ' ' : '', h('span', { class: 'warn crit' }, `${crit} crit`));
  });
  return el;
}
const sigEl = id => (id ? h('span', { class: 'mono' }, id) : null);
function connTable(id, links, here, compact) {
  const other = l => String(String(l.a).toLowerCase() === String(here).toLowerCase() ? l.b : l.a);
  const cols = [
    ...(here ? [
      { label: 'Sig', val: l => sigOf(l, here), cell: l => sigEl(sigOf(l, here)), title: `Signature id on the scanner in ${here}` },
      { label: 'To', val: other, cell: l => [h('span', { class: 'dim' }, '\u2192 '), sysLink(other(l))] },
      !compact && { label: 'Sig there', val: l => sigOf(l, other(l)), cell: l => sigEl(sigOf(l, other(l))), title: 'Signature id on the far side' },
    ] : [
      { label: 'System', val: l => l.a, cell: l => sysLink(String(l.a)) }, { label: 'Sig', val: l => sigOf(l, l.a), cell: l => sigEl(sigOf(l, l.a)), title: 'Signature id on the scanner in that system' },
      { label: 'System', val: l => l.b, cell: l => sysLink(String(l.b)) }, { label: 'Sig', val: l => sigOf(l, l.b), cell: l => sigEl(sigOf(l, l.b)), title: 'Signature id on the scanner in that system' },
    ]),
    { label: 'Type', val: l => l.code, cell: l => (l.code ? (compact || !l.from ? String(l.code) : `${l.code} (seen in ${l.from})`) : null), title: 'Wormhole type and the side it was read on; the other side shows K162' },
    { label: compact ? 'Hull' : 'Max hull', val: l => l.size, cell: l => (compact ? l.size || null : sizeText(l.size)) },
    { label: 'State', val: l => stateRank(l), num: false, wrap: !compact, cell: l => stateEl(l, here, compact), title: 'From the hole\u2019s Show Info window: EOL = under 4 hours left, CRIT = under a tenth of its mass left' },
    !compact && { label: 'First seen', val: l => l.first_seen, cell: l => timeEl(l.first_seen) },
    !compact && { label: 'Last seen', val: l => l.seen_at, cell: l => timeEl(l.seen_at) },
    { label: 'Left', num: true, val: l => l.hours_left_at_most ?? null, cell: l => leftEl(l.hours_left_at_most), title: 'Upper bound, from the hole type\u2019s lifetime and when it was first seen' },
    !compact && { label: 'Reports', num: true, val: l => l.agree, cell: l => reportsEl(l) },
  ].filter(Boolean);
  if (compact) { const i = cols.findIndex(c => c.label === 'State'), st = cols.splice(i, 1)[0]; cols.splice(2, 0, st); } // overlay: warnings right after the destination
  return table(id, cols, links);
}
function eveStrip(e) {
  const kv = (k, v) => h('span', { class: 'kv' }, h('span', null, k), ' ', h('b', null, v));
  const row = h('div', { class: 'kvs' }, kv('Jumps', fmt(e.jumps ?? 0)), kv('Ship kills', fmt(e.ship_kills ?? 0)), kv('Pod kills', fmt(e.pod_kills ?? 0)), kv('NPC kills', fmt(e.npc_kills ?? 0)));
  if (e.sov) row.append(kv('Sovereignty', String(e.sov)));
  if (e.fw) row.append(kv('Faction warfare', [e.fw.occupier, e.fw.contested ? e.fw.contested + (typeof e.fw.percent === 'number' ? ` ${e.fw.percent}%` : '') : null].filter(Boolean).join(', ') || 'yes'));
  if (e.incursion) row.append(kv('Incursion', String(e.incursion)));
  return section(null, h('h2', null, 'Last hour (EVE\u2019s public API)', ' \u00b7 ', e.at ? timeEl(e.at) : 'not fetched yet'), row);
}
const sysChip = sy => { const ci = classInfo(sy.class, sy.security, sy.sec); return h('span', { class: 'chip', title: ci.title || null }, String(sy.name), h('span', { class: 'sec', style: `color:${ci.color}` }, ci.label)); };
async function chainView(name, part) {
  let d;
  try {
    d = part ? (await panel(name)).chain : await api('/chain/' + enc(name) + '?depth=5');
    if (!d) throw Object.assign(new Error('not found'), { status: 404 });
  } catch (e) {
    if (e.status !== 404) throw e;
    return { node: part ? empty(`No such system: ${name}`) : noSystem(name), title: 'No such system' };
  }
  if (!Array.isArray(d.nodes)) throw new Error('The chain could not be read.');
  const links = d.links || [], root = String(d.system || name);
  const avail = view.clientWidth - (part ? 14 : 32);
  const svg = chainMap(d, { narrow: part || avail < 700, width: avail, sysHref: href.system, newTab: part });
  const none = links.length ? null : empty(`No open wormhole connections on record for ${root}.`);
  if (part) return { node: h('div', null, h('div', { class: 'chainwrap' }, svg), none) };
  const out = h('div', null, h('div', { class: 'head' }, h('h1', null, `Chain from ${root}`), h('div', { class: 'sub' },
    h('span', null, sysLink(root)), h('span', null, `${d.nodes.length || 1} ${d.nodes.length > 1 ? 'systems' : 'system'}`), h('span', null, `${links.length} ${links.length === 1 ? 'connection' : 'connections'}`),
    d.depth ? h('span', null, `up to ${d.depth} jumps deep`) : null, h('span', null, a(href.wormholes(), 'All chains')))));
  out.append(section('Map', h('div', { class: 'chainwrap' }, svg), none));
  if (links.length) out.append(section('Connections', connTable('chain-links', links, null)));
  return { node: out, title: `Chain from ${root} \u00b7 OpenEVE` };
}
// Scanned sites: what a site is, as a small badge. DED 7+ and level 5 stand out a little.
function siteBadge(st) {
  let text, hot = false;
  if (st.kind === 'ded') { text = st.rating != null ? `DED ${st.rating}/10` : 'DED'; hot = st.rating >= 7; }
  else { text = `${{ relic: 'Relic', data: 'Data', gas: 'Gas', ore: 'Ore', ice: 'Ice' }[st.kind] || String(st.kind || st.group || 'Site')}${st.level != null ? ' L' + st.level : ''}`; hot = st.level >= 5; }
  return h('span', { class: hot ? 'tag hot' : 'tag' }, text);
}
const scanF = { ded: true, relic: true, data: true, gas: true, ore: false, min: 0 }; // ore: ore anomalies and ice belts; common, so off by default
try { const o = JSON.parse(localStorage.getItem('openeve.scanned') || 'null'); if (o) { for (const k of ['ded', 'relic', 'data', 'gas', 'ore']) if (typeof o[k] === 'boolean') scanF[k] = o[k]; if ([0, 3, 5, 7].includes(o.min)) scanF.min = o.min; } } catch {}
const theraPath = (from, to) => '/thera' + (from || to ? '?' + [from && 'from=' + enc(from), to && 'to=' + enc(to)].filter(Boolean).join('&') : '');
// The program's panels: one request brings the system, its chain and the Thera distances, and every panel reads
// its share of it (api() lets the panels share the one answer). The website asks for each thing by itself.
const panel = name => api('/panel/' + enc(name) + (route.dest ? '?to=' + enc(route.dest) : ''));
async function getSystem(name) {
  try { return PART ? (await panel(name)).system : await api('/system/' + enc(name)); }
  catch (e) { if (e.status === 404) return null; throw e; }
}
const noSystem = name => h('div', null, h('div', { class: 'head' }, h('h1', null, 'No such system')), empty(`"${name}" is not a system name the server knows.`));
const needSystem = () => empty('Waiting for the current system.');

// ---------- the program's downloads ----------
// Addresses of the public zips, per system: the newest release of the program's public repository. While one is
// null the buttons lead to the "Get the program" page, which then says that public downloads are not open yet.
const RELEASES = 'https://github.com/saidthefox/openeve/releases/latest';
const DOWNLOADS = { windows: RELEASES + '/download/OpenEVE-windows.zip', macos: RELEASES + '/download/OpenEVE-macos.zip' };
// Pictures on the HUD page: name -> { alt, v }, for a file site/hud/<name>.png. Names the page knows: overview,
// detached, attached, arranging, menu, previews.
const HUD_SHOTS = {};
const OSNAME = { windows: 'Windows', macos: 'macOS' };
const INAPP = document.documentElement.classList.contains('inapp');     // shown inside the program's own window
const OS = (() => {
  const p = String((navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || '');
  return /win/i.test(p) ? 'windows' : /mac/i.test(p) && !navigator.maxTouchPoints ? 'macos' : null;
})();
function getButtons(onGetPage) {
  const order = OS === 'macos' ? ['macos', 'windows'] : ['windows', 'macos'];
  const have = order.filter(k => DOWNLOADS[k]);
  if (!have.length) return onGetPage ? h('p', { class: 'empty' }, 'Public downloads are not open yet.')
    : [h('a', { class: 'btn pri big', href: href.get(), 'data-nav': true }, 'Get the program'), h('span', { class: 'small' }, 'Windows and macOS')];
  return have.map((k, i) => h('a', { class: i === 0 && (OS === k || !OS || have.length === 1) ? 'btn pri big' : 'btn big', href: DOWNLOADS[k], download: true },
    i === 0 ? `↓ Download for ${OSNAME[k]}` : OSNAME[k]));
}

// ---------- regions ----------
const BANDS = [['high', 'High-sec'], ['low', 'Low-sec'], ['null', 'Null-sec'], ['wh', 'Wormhole space']];
const REG_HINT = 'Number: structures and customs offices on record. Bar: share of the region’s systems somebody’s program has looked at.';
let homeBand = 'high';
// [{name, systems, band, offices?, covered?}] from /v1/overview, or without the counts from the systems list
async function regionList(ov) {
  if (ov && Array.isArray(ov.regions)) return ov.regions.map(r => ({ ...r, band: BANDS.some(b => b[0] === r.band) ? r.band : 'null' }));
  try {
    const m = new Map();
    for (const sy of await systems()) {
      const e = m.get(sy.region) || { name: sy.region, systems: 0, n: {} };
      e.systems++; e.n[sy.sec] = (e.n[sy.sec] || 0) + 1;
      m.set(sy.region, e);
    }
    return [...m.values()].map(e => { const b = Object.keys(e.n).sort((p, q) => e.n[q] - e.n[p])[0]; return { name: e.name, systems: e.systems, band: BANDS.some(x => x[0] === b) ? b : 'null' }; })
      .sort((p, q) => p.name.localeCompare(q.name));
  } catch { return null; }
}
const regionGrid = list => h('div', { class: 'regs' }, list.map(r => h('a', { class: 'reg', href: href.region(r.name), 'data-nav': true,
  title: r.offices != null ? `${r.name}: ${fmt(r.structures || 0)} structures and ${fmt(r.offices)} customs offices on record; ${fmt(r.covered || 0)} of ${fmt(r.systems)} systems looked at` : `${r.name}: ${fmt(r.systems)} systems` },
  h('span', null, r.name), h('small', null, r.offices != null ? (r.offices + (r.structures || 0) ? fmt(r.offices + (r.structures || 0)) : '') : fmt(r.systems)),
  r.covered ? h('i', { style: `width:${Math.max(3, Math.round(100 * r.covered / (r.systems || 1)))}%` }) : null)));
function regionPicker(regs) {
  const holder = h('div'), tabs = h('div', { class: 'tabs' });
  const draw = () => {
    for (const b of tabs.children) b.setAttribute('aria-pressed', String(b.value === homeBand));
    holder.replaceChildren(regionGrid(regs.filter(r => r.band === homeBand)));
  };
  for (const [k, title] of BANDS) if (regs.some(r => r.band === k)) tabs.append(h('button', { type: 'button', value: k, onclick: () => { homeBand = k; draw(); } }, title));
  draw();
  return [tabs, holder, regs.some(r => r.offices != null) ? h('p', { class: 'hint' }, REG_HINT) : null];
}
const chainEnd = sy => { const ci = classInfo(sy.class, sy.security, sy.sec); return [String(sy.name), h('span', { class: 'sec', style: `color:${ci.color}` }, ci.label)]; };

// ---------- pages ----------
const pages = {
  async home() {
    const [stats, recent, ov, chains, scanned, thera, caps] = await Promise.all([soft(api('/stats')), soft(api('/recent')), soft(api('/overview')), soft(api('/chains')), soft(api('/scanned')), soft(api('/thera')), soft(api('/capitals'))]);
    systems().catch(() => {});
    const out = h('div');
    out.append(h('div', { class: 'hero' },
      h('div', null,
        h('h1', null, 'What is in that system, right now.'),
        h('p', { class: 'lede' }, 'A shared, open record of New Eden, system by system: open wormholes and scanned sites, structures and customs office owners, and how many pilots are in Local. Read from the game by players’ own programs.'),
        searchBox({ placeholder: 'Find a system or region', big: true, onPick: goPick, name: 'q' }),
        h('div', { class: 'try' }, 'Try', sysLink('Jita'), regLink('The Forge'), sysLink('Amamake'), sysLink('Thera'))),
      INAPP ? h('div', { class: 'get' },
        h('h2', null, 'OpenEVE is running'),
        h('p', null, 'With one EVE client open, the panels go over it by themselves within a few seconds of logging in. With several, click the ', h('b', null, 'OpenEVE icon'), ' in the system tray (Windows) or the menu bar (macOS) and choose ', h('b', null, 'Attach to'), ' the character you want.'),
        h('ul', { class: 'ticks' }, h('li', null, 'Drag a panel by its top strip; resize it by its edges'), h('li', null, 'The small HUD button inside the game switches panels on and off'), h('li', null, 'This window is the whole record; close it whenever you like')))
      : h('div', { class: 'get' },
        h('h2', null, 'Add what you see'),
        h('p', null, 'A small free program that sits over your game, shows this record for the system you are in, and shares what it reads.'),
        h('div', { class: 'getrow' }, getButtons()),
        h('ul', { class: 'ticks' }, h('li', null, 'No login, no account'), h('li', null, 'Pilot counts only, never names'), h('li', null, 'Reads the screen from outside; never touches the client')))));

    // right now: four ways in
    const card = (title, count, what, items, none, more) => h('div', { class: 'card' },
      h('h3', null, title, count != null ? h('span', null, fmt(count)) : null), h('div', { class: 'what' }, what),
      items && items.length ? items.map(([l, r, cls]) => h('div', { class: cls ? 'it ' + cls : 'it' }, l, r)) : h('div', { class: 'none' }, none), more);
    const more = (url, text) => h('a', { class: 'more', href: url, 'data-nav': true }, text, ' →');
    const sysSec = (name, security, sec) => h('span', null, sysLink(name), secEl(security, sec));
    const cards = h('div', { class: 'cards' });
    const busy = Array.isArray(ov.busiest) ? ov.busiest : [];
    cards.append(card('Busiest systems', null, ['Jumps in the last hour', ov.eve_at ? [' · ', timeEl(ov.eve_at)] : null],
      busy.slice(0, 3).map(b => [sysSec(b.name, b.security, b.sec), h('span', null, fmt(b.jumps))]),
      'Activity figures could not be loaded.', busy.length ? more(href.region(busy[0].region), `Map of ${busy[0].region}`) : more(href.regions(), 'Pick a region')));
    const ch = Array.isArray(chains.chains) ? chains.chains : [];
    cards.append(card('Open wormholes', chains._error ? null : chains.links || 0, ch.length ? `Connections in ${ch.length} ${ch.length === 1 ? 'chain' : 'chains'}` : 'Seen by players’ programs',
      ch.slice(0, 3).map(c => { const ss = c.systems || [], n = ss.length - 2; return [
        h('a', { href: href.chain(ss[0].name), 'data-nav': true }, chainEnd(ss[0]), ss[1] ? [h('span', { class: 'dim' }, ' → '), chainEnd(ss[1])] : null, n > 0 ? h('span', { class: 'dim' }, ` +${n}`) : null),
        h('span', null, chainWarnEl(c), ' ', timeEl(c.latest)), 'roomy']; }),
      chains._error ? 'The wormhole list could not be loaded.' : 'None on record right now. One appears when a program sees its pilot jump through.', more(href.wormholes(), 'All chains')));
    const sites = Array.isArray(scanned.sites) ? scanned.sites : [];
    const good = [...sites.filter(st => st.kind !== 'ore' && st.kind !== 'ice'), ...sites.filter(st => st.kind === 'ore' || st.kind === 'ice')];
    cards.append(card('Sites worth the trip', scanned._error ? null : sites.length, 'Scanned down, still there',
      good.slice(0, 3).map(st => [h('a', { href: href.system(String(st.system)), 'data-nav': true, title: `${st.name} in ${st.system}` }, String(st.name)), siteBadge(st)]),
      scanned._error ? 'The list could not be loaded.' : 'None on record right now. One appears when a program reads a scanned-down site off the Probe Scanner.', more(href.scanned(), 'All scanned sites')));
    const holes = (thera.hubs || []).flatMap(hub => hub.holes || []).sort((p, q) => (q.sec ?? -9) - (p.sec ?? -9) || (q.hours || 0) - (p.hours || 0));
    cards.append(card('Thera & Turnur', thera._error || thera.ok === false ? null : holes.length, 'Open holes, from EVE-Scout',
      holes.slice(0, 3).map(o => [h('span', null, sysLink(o.system), holeClass(o)), h('span', null, [SIZE[o.size] || o.size, o.hours != null ? `${o.hours} h` : null].filter(Boolean).join(' · '))]),
      thera._error || thera.ok === false ? 'EVE-Scout could not be reached right now.' : 'No open connections listed.', more(href.thera(), 'Route from your system')));
    out.append(h('div', { class: 'lab' }, h('span', { class: 'dot' }), 'Right now'), cards);
    const cl = Array.isArray(caps.capitals) ? caps.capitals : [];
    if (cl.length) out.append(section(`Capitals on grid \u00b7 ${cl.reduce((n, c) => n + c.count, 0)}`, h('p', { class: 'note' }, CAPS_NOTE + '.'), capitalsTable(cl.slice(0, 40), true)));

    // pick a region, and the latest changes
    const regs = await regionList(ov);
    const pick = h('div', { class: 'panel' }, h('div', { class: 'lab' }, 'Pick a region'), regs ? regionPicker(regs) : empty('The region list could not be loaded.'));
    const rc = recent._error ? null : recent.recent || [];
    const chg = h('div', { class: 'panel' }, h('div', { class: 'lab' }, 'Latest changes'));
    if (!rc) chg.append(empty('Latest changes could not be loaded.'));
    else if (!rc.length) chg.append(empty('No changes on record yet.'));
    else {
      const groups = new Map();
      for (const r of rc) {
        const k = r.system + '|' + r.kind + (r.skyhook ? '|skyhook' : '');
        if (!groups.has(k)) groups.set(k, { ...r, n: 0, values: [] });
        const g = groups.get(k);
        g.n++;
        if (r.value && !g.values.includes(r.value)) g.values.push(r.value);
      }
      for (const g of [...groups.values()].slice(0, 6)) {
        const what = g.kind === 'office' ? (g.skyhook ? (g.n === 1 ? 'skyhook' : 'skyhooks') : g.n === 1 ? 'customs office' : 'customs offices') : g.kind === 'structure' ? (g.n === 1 ? 'structure' : 'structures') : String(g.kind);
        const vals = g.values.slice(0, 2).map((v, i) => [i ? ', ' : '', g.kind === 'office' ? ownLink(v) : v]);
        chg.append(h('div', { class: 'chg' }, h('div', null, sysLink(g.system), g.region ? [h('span', { class: 'dim' }, ' · '), g.region] : null,
          h('small', null, `${g.n} ${what}`, vals.length ? [g.kind === 'office' ? ' → ' : ': ', vals, g.values.length > 2 ? ` and ${g.values.length - 2} more` : ''] : null)), timeEl(g.since)));
      }
      chg.append(more(href.changes(), 'All changes'));
    }
    out.append(h('div', { class: 'two' }, pick, chg));

    if (!stats._error) {
      const f = Object.fromEntries((stats.facts || []).map(x => [x.kind, x]));
      const latest = (stats.facts || []).map(x => x.latest).filter(Boolean).sort().pop();
      const m = (n, text) => h('span', null, h('b', null, n), text);
      out.append(h('div', { class: 'strip' },
        m(fmt((f.office ? f.office.n : 0) + (f.structure ? f.structure.n : 0)), 'structures and customs offices on record'),
        f.sig ? m(fmt(f.sig.n), f.sig.n === 1 ? 'signature' : 'signatures') : null,
        m(fmt(stats.reporters), stats.reporters === 1 ? 'program reporting' : 'programs reporting'),
        latest ? h('span', null, 'last report ', timeEl(latest)) : null));
    }
    return { node: out, title: 'OpenEVE' };
  },

  async regions() {
    const regs = await regionList(await soft(api('/overview')));
    const out = h('div', null, h('div', { class: 'head' }, h('h1', null, 'Map'), h('div', { class: 'sub' }, h('span', null, 'Pick a region to open its gate map.'))));
    if (!regs) out.append(empty('The region list could not be loaded.'));
    else for (const [k, title] of BANDS) {
      const list = regs.filter(r => r.band === k);
      if (list.length) out.append(section(`${title} · ${list.length}`, regionGrid(list)));
    }
    if (regs && regs.some(r => r.offices != null)) out.append(h('p', { class: 'hint' }, REG_HINT));
    return { node: out, title: 'Map · OpenEVE' };
  },

  async changes() {
    const d = await api('/recent');
    const rc = d.recent || [];
    const out = h('div', null, h('div', { class: 'head' }, h('h1', null, 'Latest changes'), h('div', { class: 'sub' }, h('span', null, 'Structures, customs offices and skyhooks, newest first.'))));
    out.append(!rc.length ? empty('No changes on record yet.') : section(null, table('recent', [
      { label: 'System', val: r => r.system, cell: r => sysLink(r.system) },
      { label: 'When', val: r => r.since, cell: r => timeEl(r.since) },
      { label: 'Region', val: r => r.region, cell: r => (r.region ? regLink(r.region) : null) },
      { label: 'What', val: r => (r.skyhook ? 'skyhook' : r.kind), cell: r => (r.kind === 'office' ? (r.skyhook ? 'Skyhook' : 'Customs office') : r.kind === 'structure' ? 'Structure' : String(r.kind)) },
      { label: 'Subject', val: r => r.subject, wrap: true, cell: r => String(r.subject ?? '') },
      { label: 'Owner / type', val: r => r.value || null, wrap: true, cell: r => (r.kind === 'office' && r.value ? ownLink(r.value) : r.value || null) },
      { label: 'Reports', num: true, val: r => r.agree, cell: r => agreeEl(r.agree) },
    ], rc)));
    return { node: out, title: 'Latest changes · OpenEVE' };
  },

  async get() {
    const sec = (title, ...kids) => h('section', null, h('h2', null, title), kids.map(p => (typeof p === 'string' ? h('p', null, p) : p)));
    const out = h('div', { class: 'prose' }, h('div', { class: 'head' }, h('h1', null, 'Get the program'),
      h('div', { class: 'sub' }, h('span', null, 'Small panels over your game window, for Windows and macOS. Free, with no account.'))),
      h('div', { class: 'getrow' }, getButtons(true)),
      h('p', { class: 'small' }, 'Open source, MIT licence. ', h('a', { href: 'https://github.com/saidthefox/openeve' }, 'The code and every release are on GitHub.')),
      sec('What it does', 'It shows this record for the system you are in as panels over the game: the system at a glance, its structures and customs office owners, wormhole connections and the chain around you, the region map, the nearest Thera and Turnur holes. Each panel can be switched on or off by itself.',
        'It can also watch your Overview and Directional Scanner for ships and call out a capital or supercapital the moment one is on grid or on scan, with a red line and your system\u2019s alert sound. A capital on grid is added to the record as a hull and a number, and shows here for 15 minutes; everything else about the ships around you stays on your computer.',
        'While you play it reads what is on your screen and shares the facts that are the same for every pilot in that system, so the record grows for everyone.'),
      sec('Starting it', h('ol', { class: 'steps' }, h('li', null, 'Download the zip for your machine and unpack it.'), h('li', null, 'Start OpenEVE. It needs no settings and no account.'), h('li', null, 'Log in to EVE, then choose “Attach” for your character from the OpenEVE item in the tray or menu bar.'))),
      sec('Windows', 'Asks for nothing. The game must run in Fixed Window or Windowed mode.', 'If text reading fails with “no text-reading language installed”, add English under Settings > Time & language > Language & region.'),
      sec('macOS', 'Asks for Screen Recording and Local Network. The download is not signed with an Apple developer account, so the first start needs right-click > Open.'),
      sec('What it never does', h('p', null, 'It reads from outside the client only: the log files EVE writes and a picture of the game window. It never reads the client’s memory, never sends it a key press or a click, and never shares pilot names, chat or your route. ', a(href.privacy(), 'What is and is not collected'), '.')));
    return { node: out, title: 'Get the program · OpenEVE' };
  },

  async system(r) {
    if (!r.system) return { node: needSystem() };
    const [d, t, sc] = await Promise.all([getSystem(r.system), soft(api(theraPath(r.system))), soft(api('/scanned'))]);
    if (!d) return { node: noSystem(r.system), title: 'No such system' };
    const name = d.system.name;
    const out = h('div', null, sysHead(d));
    const chips = gateChips(d.gates);
    out.append(section('Neighbouring systems', chips || empty(d.system.sec === 'wh' ? 'No stargates; wormhole space is reached through wormholes only.' : 'No stargates on record.')));
    if (d.eve) out.append(eveStrip(d.eve));
    if (d.wormhole) out.append(section('Wormhole system', wormholeBlock(d.wormhole)));
    const conns = d.connections || [], sigs = d.signatures || [];
    if (conns.length || isJ(d)) out.append(section(`Wormhole connections${conns.length ? ' \u00b7 ' + conns.length : ''}`, conns.length
      ? [connTable('conns', conns, name), h('p', { class: 'small' }, a(href.chain(name), 'Chain map from here'))]
      : empty('No open wormhole connections on record for this system.')));
    if ((d.capitals || []).length) out.append(section(`Capitals on grid \u00b7 ${d.capitals.reduce((n, c) => n + c.count, 0)}`, h('p', { class: 'note' }, CAPS_NOTE + '.'), capitalsTable(d.capitals)));
    const missing = [];
    const hasOff = (d.offices || []).length || (d.checked && d.checked.offices_seen === 0), hasStr = structRows(d).length;
    const offSec = hasOff ? section(`${officesTitle(d.offices)}${d.offices && d.offices.length ? ' · ' + d.offices.length : ''}`, officesTable(d)) : null;
    const strSec = hasStr ? section(`Structures · ${structRows(d).length}`, structuresTable(d)) : null;
    if (!hasOff) missing.push('customs offices or skyhooks');
    if (!hasStr) missing.push('structures');
    if (offSec && strSec) out.append(h('div', { class: 'grid2' }, offSec, strSec));
    else if (offSec || strSec) out.append(offSec || strSec);
    const leads = g => { // the system behind a signature, when it is this system's end of a known connection
      const l = conns.find(c => { const id = sigOf(c, name); return id && id.toLowerCase() === String(g.id).toLowerCase(); });
      return l ? String(String(l.a).toLowerCase() === name.toLowerCase() ? l.b : l.a) : null;
    };
    const here = Array.isArray(sc.sites) ? sc.sites.filter(st => String(st.system).toLowerCase() === name.toLowerCase()) : [];
    const listed = g => here.find(st => String(st.id).toLowerCase() === String(g.id).toLowerCase()) || (g.name ? here.find(st => String(st.name) === String(g.name)) : null) || null;
    if (sigs.length || isJ(d)) out.append(section(`Signatures${sigs.length ? ' \u00b7 ' + sigs.length : ''}`, sigs.length ? table('sigs', [
      { label: 'ID', val: g => g.id, cell: g => [String(g.id), g.source === 'EVE-Scout' ? [' ', h('span', { class: 'small', title: 'From EVE-Scout\u2019s public list of Thera and Turnur connections' }, 'EVE-Scout')] : null] },
      { label: 'Group', val: g => g.group || null, cell: g => (g.group ? String(g.group) : null) },
      { label: 'Site', val: g => g.name || null, cell: g => (g.name ? [String(g.name), listed(g) ? [' ', a(href.scanned(), siteBadge(listed(g)))] : null] : null), title: 'Its name, known once someone has scanned it down; a badge marks sites on the Scanned sites list' },
      { label: 'Leads to', val: g => leads(g), cell: g => (leads(g) ? a(href.chain(name), '\u2192 ' + leads(g)) : null), title: 'Known wormhole connection behind this signature; opens the chain map' },
      { label: 'First seen', val: g => g.first_seen, cell: g => timeEl(g.first_seen) },
      { label: 'Last seen', val: g => g.seen_at, cell: g => timeEl(g.seen_at) },
    ], sigs) : empty('No signatures on record for this system.')));
    if (!d.pilots || !d.pilots.fresh) missing.push(d.pilots ? ['a current pilot count (last: ', fmt(d.pilots.count), ', ', timeEl(d.pilots.seen_at), ')'] : 'a pilot count');
    if (missing.length) out.append(h('p', { class: 'missing' }, 'Not on record for this system yet: ', missing.map((m, i) => [i ? (i === missing.length - 1 ? ' and ' : ', ') : '', m]), '. ',
      a(href.get(), 'Run the program'), ' here to add them.'));
    const th = h('div', null, theraBlocks(t, { limit: 4 }));
    th.append(h('p', { class: 'small' }, a(href.thera(name), 'All Thera and Turnur holes from here')));
    out.append(section('Thera and Turnur', th));
    return { node: out, title: `${name} · OpenEVE` };
  },

  async region(r) {
    let d;
    try { d = await api('/region/' + enc(r.region)); }
    catch (e) {
      if (e.status !== 404) throw e;
      return { node: h('div', null, h('div', { class: 'head' }, h('h1', null, 'No such region')), empty(`"${r.region}" is not a region name the server knows.`)), title: 'No such region' };
    }
    const sys = d.systems || [];
    const out = h('div');
    const tot = k => sys.reduce((n, sy) => n + (sy[k] || 0), 0);
    out.append(h('div', { class: 'head' }, h('h1', null, d.region), h('div', { class: 'sub' },
      h('span', null, `${sys.length} systems`), h('span', null, `on record: ${fmt(tot('structures'))} structures, ${fmt(tot('offices'))} customs offices`),
      sys.some(sy => some(sy.capitals)) ? h('span', { class: 'danger', title: CAPS_NOTE }, `capitals on grid: ${sys.filter(sy => some(sy.capitals)).map(sy => `${sy.name} (${capsText(sy.capitals)})`).join('; ')}`) : null)));
    // kinds of structure on record in this region, and in how many systems each
    const free = d.freeports ? mapFree : '';                 // no list of freeports on this server: no such choice
    const kindsNow = fr => {
      const k = new Map();
      for (const sy of sys) for (const t of new Set([...Object.keys(sy.types || {}), ...Object.keys(sy.free || {})])) if (hasKind(sy, t, fr)) k.set(t, (k.get(t) || 0) + 1);
      return k;
    };
    const kinds = kindsNow('');
    const picked = mapPick === 'any' || CLASSES[mapPick] || kinds.has(mapPick) ? mapPick : '';       // a kind this region does not have: nothing picked here
    const map = regionMap(d, { layout: mapLayout, metric: mapMetric, pick: picker(picked, free), pxW: view.clientWidth - 34, sysHref: href.system, regionHref: href.region });
    if (map) {
      const drawn = map.layout === 'schematic' ? 'schematic' : 'space'; // what the map code really drew; labels follow it
      const legend = h('ul', { class: 'key' });
      const leg = () => {
        const m = METRICS[mapMetric], k = (cls, text) => h('li', null, h('i', { class: cls }), text);
        legend.replaceChildren(...(drawn !== 'space' ? [
          k('k-box', 'Border and left number: security'),
          m ? k('k-bar', `Right number and bar: ${m.text}`) : null,
          k('k-pill', 'Pilots in Local, last hour'),
          k('k-on', 'Customs offices on record'), k('k-off', 'Looked at, none seen'),
          k('k-out', 'System in another region'),
        ] : [
          k('k-node', 'Colour and number: security'),
          m ? k('k-ring', `Ring: ${m.text}`) : null,
          k('k-pill', 'Pilots in Local, last hour'),
          k('k-dot', 'Customs offices on record'), k('k-hol', 'Looked at, none seen'),
          k('k-stub', 'Gate to another region'),
        ]).filter(Boolean), sys.some(sy => some(sy.capitals)) ? k('k-cap', 'Red glow: capital on grid, last 15 min') : null, h('li', null, 'Scroll or pinch to zoom, drag to move.'));
      };
      leg();
      const sel = h('select', { 'aria-label': 'What number or ring each system shows', onchange: () => {
        mapMetric = sel.value;
        try { localStorage.setItem('openeve.metric', mapMetric); } catch {}
        map.setMetric(mapMetric); leg(); sel.blur();
      } }, [['none', 'nothing'], ['jumps', 'jumps'], ['ship_kills', 'ship kills'], ['npc_kills', 'NPC kills'], ['pilots', 'pilots in Local']].map(([v, t]) => h('option', { value: v, selected: v === mapMetric }, t)));
      const withAny = sys.some(sy => hasKind(sy, 'any', ''));
      let fr = free;
      const pk = h('select', { 'aria-label': 'Pick out systems by the structures on record there', onchange: () => {
        mapPick = pk.value;
        try { localStorage.setItem('openeve.pick', mapPick); } catch {}
        map.setPick(picker(mapPick, fr)); pk.blur();
      } });
      // the choices, each with how many systems fit it under the freeport boxes as they stand
      const fill = () => {
        const k = kindsNow(fr), now = pk.value || picked;
        const fit = v => sys.filter(sy => hasKind(sy, v, fr)).length;
        pk.replaceChildren(...[['', 'all systems'], ['any', `any structure (${fit('any')})`],
          ...Object.entries(CLASSES).filter(([v]) => fit(v) || sys.some(sy => hasKind(sy, v, ''))).map(([v, c]) => [v, `${c[0]} (${fit(v)})`]),
          ...[...kinds].sort((a, b) => a[0].localeCompare(b[0])).map(([t]) => [t, `${t} (${k.get(t) || 0})`])]
          .map(([v, t]) => h('option', { value: v, selected: v === now }, t)));
      };
      fill();
      const box = (which, text, title) => {
        const i = h('input', { type: 'checkbox', checked: fr === which || undefined, onchange: () => {
          const a = boxes[0].checked, b = boxes[1].checked;
          fr = a === b ? '' : a ? 'free' : 'shut';          // both ticked is the same as neither: every structure
          mapFree = fr;
          try { localStorage.setItem('openeve.free', mapFree); } catch {}
          fill(); map.setPick(picker(pk.value, fr));
        } });
        boxes.push(i);
        return h('label', { class: 'tick', title }, i, ' ' + text);
      };
      const boxes = [];
      const ticks = d.freeports ? [box('free', 'Freeport', 'Structures EVE lists as open for anyone to dock at'),
        box('shut', 'Not freeport', 'Structures on record that are not on that list')] : [];
      const lay = h('select', { 'aria-label': 'Map layout', onchange: () => {
        mapLayout = lay.value === 'space' ? 'space' : 'schematic';
        try { localStorage.setItem('openeve.layout', mapLayout); } catch {}
        lay.blur();
        map.replaceWith(h('p', { class: 'empty' }, 'Laying out the map\u2026')); // never show one layout under the other's name
        legend.replaceChildren();
        render(false);
      } }, [['schematic', 'schematic'], ['space', 'space']].map(([v, t]) => h('option', { value: v, selected: v === drawn }, t)));
      const btn = (t, label, fn) => h('button', { type: 'button', title: label, 'aria-label': label, onclick: fn }, t);
      const ms = section('Map', h('div', { class: 'mapctl' },
        h('label', null, 'Layout ', lay),
        h('label', null, drawn === 'space' ? 'Ring shows ' : 'Number shows ', sel),
        withAny ? h('label', { title: 'Systems with such a structure on record stand out; the rest fade' }, 'Structures ', pk) : null,
        withAny ? ticks : null,
        d.eve_at ? h('span', { class: 'small' }, 'EVE figures from ', timeEl(d.eve_at)) : null,
        h('span', { class: 'zoom' }, btn('+', 'Zoom in', () => map.zoomBy(0.7)), btn('\u2212', 'Zoom out', () => map.zoomBy(1 / 0.7)), btn('Fit', 'Show the whole region', () => map.fitAll()))), map, legend);
      ms.className = 'mapsec';
      out.append(ms);
    } else out.append(section('Map', empty(sys.length ? 'No stargates in this region, so there is no gate map.' : 'No systems listed for this region.')));
    const neigh = [...new Set((d.out || []).map(o => o.region))].sort();
    if (neigh.length) out.append(section('Neighbouring regions', h('div', { class: 'chips' }, neigh.map(n => h('span', { class: 'chip' }, regLink(n))))));
    out.append(section('Systems', sys.length ? table('region-systems', [
      { label: 'System', val: s => s.name, cell: s => sysLink(s.name) },
      { label: 'Sec', num: true, val: s => (typeof s.security === 'number' ? s.security : null), cell: s => secEl(s.security, s.sec) },
      { label: 'Constellation', val: s => s.constellation, cell: s => s.constellation || null },
      { label: 'Planets', num: true, val: s => s.planets, cell: s => (s.planets != null ? String(s.planets) : null) },
      { label: 'Offices', num: true, val: s => s.offices || 0, cell: s => (s.offices ? h('span', s.skyhooks ? { title: `${s.skyhooks} of them skyhooks` } : null, String(s.offices)) : s.checked ? h('span', { class: 'dim', title: 'Looked at; no customs offices or skyhooks showed on the overview' }, 'none seen') : '\u2013') },
      { label: 'Structures', num: true, val: s => s.structures || 0, cell: s => (s.structures ? h('span', { title: typesText(s) }, String(s.structures)) : null) },
      ...(sys.some(sy => some(sy.capitals)) ? [{ label: 'Capitals', val: s => capsText(s.capitals) || null, cell: s => (some(s.capitals) ? h('span', { class: 'danger' }, capsText(s.capitals)) : null), title: CAPS_NOTE }] : []),
      { label: 'Pilots', num: true, val: s => s.pilots, cell: s => (s.pilots != null ? String(s.pilots) : null), title: 'Pilots in Local, if counted within the last hour' },
      ...(sys.some(s => s.jumps != null) ? [
        ...[['Jumps', 'jumps'], ['Ship kills', 'ship_kills'], ['Pod kills', 'pod_kills'], ['NPC kills', 'npc_kills']].map(([label, k]) =>
          ({ label, num: true, title: 'Last hour, from EVE\u2019s public API', val: s => s[k] ?? null, cell: s => (s[k] == null ? null : s[k] ? fmt(s[k]) : h('span', { class: 'dim' }, '0')) })),
        { label: 'Sovereignty', val: s => s.sov || null, cell: s => (s.sov ? String(s.sov) : null) },
      ] : []),
      { label: 'Latest report', val: s => s.latest, cell: s => (s.latest ? timeEl(s.latest) : null) },
    ], sys) : empty('No systems listed for this region.')));
    return { node: out, title: `${d.region} · OpenEVE` };
  },

  async owner(r) {
    const d = await api('/offices?owner=' + enc(r.owner));
    const rows = d.offices || [];
    const out = h('div');
    const nsys = new Set(rows.map(o => o.system)).size, hooks = rows.filter(o => o.skyhook).length;
    out.append(h('div', { class: 'head' }, h('h1', null, d.owner || r.owner), h('div', { class: 'sub' },
      h('span', null, 'Corporation'), h('span', null, `${rows.length - hooks} customs offices${hooks ? ` and ${hooks} ${hooks === 1 ? 'skyhook' : 'skyhooks'}` : ''} on record`), rows.length ? h('span', null, `${nsys} ${nsys === 1 ? 'system' : 'systems'}`) : null)));
    if (!rows.length) out.append(empty('No customs offices or skyhooks on record for this corporation.'));
    const regs = new Map();
    for (const o of rows) {
      const reg = o.region || 'Unknown region';
      if (!regs.has(reg)) regs.set(reg, new Map());
      const m = regs.get(reg);
      if (!m.has(o.system)) m.set(o.system, []);
      m.get(o.system).push(o);
    }
    for (const reg of [...regs.keys()].sort()) {
      const m = regs.get(reg), flat = [];
      for (const sy of [...m.keys()].sort()) m.get(sy).forEach((o, i) => flat.push({ ...o, first: i === 0 }));
      out.append(section(null, h('h2', null, regLink(reg), ` · ${flat.length}`), table('owner-' + reg, [
        { label: 'System', cell: o => (o.first ? sysLink(o.system) : '') },
        { label: 'Planet', cell: o => String(o.planet) },
        ...(hooks ? [{ label: 'What', cell: o => (o.skyhook ? 'Skyhook' : 'Customs office') }] : []),
        { label: 'Since', cell: o => timeEl(o.since) },
        { label: 'Last seen', cell: o => timeEl(o.seen_at) },
        { label: 'Reports', num: true, cell: o => agreeEl(o.agree) },
      ], flat)));
    }
    return { node: out, title: `${d.owner || r.owner} · OpenEVE` };
  },

  async wormholes() {
    const d = await api('/chains');
    const out = h('div', null, h('div', { class: 'head' }, h('h1', null, 'Wormholes'), h('div', { class: 'sub' },
      h('span', null, 'Open wormhole connections seen by players\u2019 clients, grouped into chains.'),
      typeof d.links === 'number' && d.links ? h('span', null, `${fmt(d.links)} open ${d.links === 1 ? 'connection' : 'connections'}`) : null)));
    if (!Array.isArray(d.chains)) out.append(empty('The wormhole list could not be loaded.'));
    else if (!d.chains.length) out.append(empty('No open wormhole connections on record. Connections appear when a player\u2019s program sees them jump through one.'));
    else out.append(table('chains', [
      { label: 'Chain', cell: c => ((c.systems || []).length ? h('a', { class: 'chips', href: href.chain(c.systems[0].name), 'data-nav': true, title: `Chain map from ${c.systems[0].name}` }, c.systems.map(sysChip)) : null) },
      { label: 'Warnings', cell: c => chainWarnEl(c), title: 'Connections at end of life or with critical mass' },
      { label: 'Systems', num: true, val: c => (c.systems || []).length, cell: c => String((c.systems || []).length) },
      { label: 'Connections', num: true, val: c => c.links, cell: c => fmt(c.links) },
      { label: 'Latest', val: c => c.latest, cell: c => timeEl(c.latest) },
    ], d.chains));
    return { node: out, title: 'Wormholes \u00b7 OpenEVE' };
  },

  chain: r => chainView(r.chain, false),

  async about() {
    const sec = (title, ...paras) => h('section', null, h('h2', null, title), paras.map(p => (typeof p === 'string' ? h('p', null, p) : p)));
    const out = h('div', { class: 'prose' }, h('div', { class: 'head' }, h('h1', null, 'About OpenEVE')),
      sec('What this is', 'A public record of things players\u2019 programs read off their own EVE Online screens while they play: which structures and signatures are in a system, which wormholes join which systems, who owns the customs offices and skyhooks, how many pilots are in Local. Anyone can read it. Nobody types anything in.'),
      sec('What is collected', 'Only facts that are the same for every pilot in that system. Never pilot names (pilots in Local is a number), never chat, never what a player copies, never a route or a destination, never a character\u2019s name.',
        'A reporting program is known only by a random id it made for itself, stored here as a one-way hash.'),
      sec('How the program reads the game', 'From outside the client only: the log files EVE writes, and a picture of the game window read as text. It never reads the client\u2019s memory and never sends the client a key press or a click.'),
      sec('How the record stays right', 'The newest sighting is the picture; an older one never overwrites a newer one. \u201cN agree\u201d is how many different programs reported the current value.',
        'Once two programs agree on something, one program alone cannot overturn or remove it: its report is shown as a claim until a second program says the same.',
        'A customs office owner must be a corporation EVE itself knows by that name. A signature drops off when a program sees it gone from the scanner. Wormhole connections end by their type\u2019s lifetime, or sooner when a pilot\u2019s info window said so.'),
      sec('Where other data comes from', 'Thera and Turnur connections come from EVE-Scout. Jumps, kills, sovereignty, faction warfare and incursions come from EVE\u2019s public API (ESI), refreshed hourly. DED complex names and ratings come from the EVE University wiki.'),
      sec('Using the data', h('p', null, 'The record is free to use. One file holds every customs office owner and every structure on record, and is made again once a day: ',
          h('a', { href: '/data/latest.json' }, '/data/latest.json'), '.'),
        'If you are building something with the record, that file is the place to get it: it is complete, it has a fixed address, and it is the part meant for other programs and websites.',
        'Pilot counts, signatures and wormhole connections are not in the file: they are out of date within the hour.'),
      sec('Legal', 'EVE Online and all related names and data are property of Fenris Creations (FC, formerly CCP). This project is not affiliated with or endorsed by FC.'));
    return { node: out, title: 'About \u00b7 OpenEVE' };
  },

  // The HUD, shown and explained. A picture appears once its file is in site/hud/ and its name is in HUD_SHOTS.
  async hud() {
    const sec = (title, ...kids) => h('section', null, h('h2', null, title), kids.map(p => (typeof p === 'string' ? h('p', null, p) : p)));
    const shot = name => (HUD_SHOTS[name] ? h('figure', { class: 'shot' }, h('img', { src: `/hud/${name}.png?v=${HUD_SHOTS[name].v || 1}`, alt: HUD_SHOTS[name].alt, loading: 'lazy' }),
      h('figcaption', null, HUD_SHOTS[name].alt)) : null);
    const out = h('div', { class: 'prose' }, h('div', { class: 'head' }, h('h1', null, 'The HUD'),
      h('div', { class: 'sub' }, h('span', null, 'OpenEVE on your own screen: this record for the system you are in, kept in view while you fly.'))),
      shot('overview'),
      sec('Two ways to have it', 'OpenEVE is a small program of its own. It sits in the tray on Windows or the menu bar on macOS, under the OpenEVE mark, and follows your pilot from system to system. What it knows it can show you in two ways, and you can change between them whenever you like from that tray or menu-bar item.'),
      sec('By itself: one window', 'Choose “Detached panel” and the HUD is one ordinary window with everything in it: the system, its structures and customs offices, wormholes, the map. It floats above the game, and you can put it anywhere, a second monitor included. Nothing is laid over the client.',
        shot('detached')),
      sec('Attached to a client: panels over the game', 'Choose “Attach to” and your character’s name, and the HUD comes apart into small panels laid over that client’s window. Each panel is one thing: the system at a glance, structures, offices and skyhooks, wormholes, the chain around you, the map, Thera and Turnur, ships.',
        'The panels belong to that window. They keep their place when you move it, go away when you minimise it, and come back with it. With one client open they attach by themselves; with several, you pick the pilot.',
        shot('attached')),
      sec('Arranging the panels', h('ul', { class: 'plain' },
        h('li', null, 'Drag a panel by its top strip. It snaps to the window’s edges and to other panels.'),
        h('li', null, 'Resize it by its edges or corner. Double-click the top strip to roll it up.'),
        h('li', null, 'Places and sizes are remembered for each character.'),
        h('li', null, '“Reset layout” in the tray menu puts everything back.')),
        shot('arranging')),
      sec('The HUD button', 'A small HUD button sits inside the attached client. It opens the menu for that client: which panels to show, what the reader looks for, which pilot to attach to. The menu closes a second after the pointer leaves it.',
        shot('menu')),
      sec('Your other clients', 'With several clients open, “Other clients” shows a small live picture of each one. Click a picture to bring that client forward. Right-click it to hide a pilot, line the pictures up in a column, or change their size.',
        shot('previews')),
      sec('It never touches the client', h('p', null, 'In both forms OpenEVE stays outside the game. It reads the log files EVE writes and a picture of the game window; it never reads the client’s memory and never sends it a key press or a click. The panels do not take the keyboard, so the game keeps your input while you drag one. ',
        a(href.privacy(), 'What is and is not collected'), '.'),
        'On Windows the game must run in Fixed Window or Windowed mode for panels to show over it.'),
      INAPP ? null : h('div', { class: 'getrow' }, h('a', { class: 'btn pri big', href: href.get(), 'data-nav': true }, 'Get the program')));
    return { node: out, title: 'The HUD · OpenEVE' };
  },

  async privacy() {
    const sec = (title, ...paras) => h('section', null, h('h2', null, title), paras.map(p => (typeof p === 'string' ? h('p', null, p) : p)));
    const list = items => h('ul', { class: 'plain' }, items.map(t => h('li', null, t)));
    const out = h('div', { class: 'prose' }, h('div', { class: 'head' }, h('h1', null, 'Privacy'),
      h('div', { class: 'sub' }, h('span', null, 'What the program reads, what leaves your computer, and what never does.'))),
      sec('In one sentence', 'The record holds facts about systems that every pilot there would see the same, and nothing about pilots.'),
      sec('What the program reads on your computer', list([
        'The chat and game log files EVE writes.',
        'The clipboard, when you copy something while EVE is in front.',
        'A picture of the EVE window, taken by your operating system and read as text.']),
        'It reads from outside the game only. It never reads the client\u2019s memory, never changes it, and never sends it a key press or a click.'),
      sec('What is sent to the public record', list([
        'Structures seen in a system, and who owns the customs office on each planet.',
        'How many pilots are in Local, as a number.',
        'Capital ships on grid with you, when ship reading is on: the hull and how many. Not who flies them, not what they are called, and that includes your own side\u2019s. A sighting shows on the site for 15 minutes; the daily data file keeps every one.',
        'Signatures on the Probe Scanner: their id, their group, and a site\u2019s name once it is scanned down.',
        'Wormhole connections: which systems they join, their type, and what the info window says of their life and mass.']),
        'You can switch sharing off in the program\u2019s menu and still see the record.'),
      sec('What is never sent', list([
        'Pilot names: yours, or anyone\u2019s in Local, in chat or in a fight.',
        'Chat, and anything you copy.',
        'Your route, your destination, and where you have been.',
        'Pictures of your screen. They are read on your computer and thrown away.',
        'The ships around you, other than capitals on grid: which hulls are on grid, and anything at all on scan.',
        'Who flies a ship, and what a ship is called. Only the Type column is read.',
        'Anything from the previews of your other clients, and anything a plugin of yours returns.'])),
      sec('What the record knows about you', 'A random id your copy of the program made for itself, kept here as a one-way hash, so that one program repeating itself counts once. It is not tied to a character, an account or an email address. There are no logins.',
        'Like any website, the servers see the network address a request comes from while they answer it. It is not stored with what you report.'),
      sec('What stays on your computer', 'How often you have visited a system, the ships you have seen and where, the log of what the program noticed for your pilot, where you put your panels and previews, and your settings. The visit count is kept in the program\u2019s own storage and is never sent.'),
      sec('Add-ons', 'An add-on makes your computer ask a service other than OpenEVE, so it does nothing until you install it, and its entry says who is asked and what they are told. The zKillboard add-on asks EVE\u2019s own API and zKillboard about the pilots in the Local list you copied, straight from your computer. The public record is not told, and the names are shown on your computer only.'),
      sec('Plugins and private servers', 'If you list a plugin, or set a private server, the program tells that service your character\u2019s name and where you are, because you asked it to. Those are services you run or chose; the public record is not told, and what they answer is shown on your computer only.'),
      sec('Removing something', h('p', null, 'The record holds no personal data to remove. If something in it is wrong, the next pilot\u2019s program that looks will correct it. ', a(href.about(), 'How the record stays right'), '.')));
    return { node: out, title: 'Privacy \u00b7 OpenEVE' };
  },

  async scanned(r) {
    const d = await api('/scanned' + (r.from ? '?from=' + enc(r.from) : ''));
    const all = Array.isArray(d.sites) ? d.sites : null;
    const from = d.from ? String(d.from) : null, hours = d.shown_for_hours || 72;
    const out = h('div', null, h('div', { class: 'head' }, h('h1', null, 'Scanned sites'),
      h('p', { class: 'note' }, `Scanned-down sites worth the trip: DED-rated combat complexes, relic and data sites of level 3 and up, gas sites, and ore and ice anomalies. A site drops off when a player\u2019s program sees it gone, or ${hours} hours after it was last seen. Levels for relic and data sites are OpenEVE\u2019s own ladder: 3 null-sec pirate sites (Central / Ruined), 4 sleeper sites (Unsecured / Forgotten, Limited and Standard Sleeper Caches, Covert Research Facilities), 5 Superior Sleeper Cache.`)));
    if (!all) { out.append(empty('The list of scanned sites could not be loaded.')); return { node: out, title: 'Scanned sites \u00b7 OpenEVE' }; }
    const holder = h('div'), count = h('span', { class: 'small' });
    const save = () => { try { localStorage.setItem('openeve.scanned', JSON.stringify(scanF)); } catch {} };
    const pass = st => (st.kind === 'ded' ? scanF.ded && (!scanF.min || (st.rating || 0) >= scanF.min) : st.kind === 'relic' ? scanF.relic : st.kind === 'data' ? scanF.data : st.kind === 'gas' ? scanF.gas : st.kind === 'ore' || st.kind === 'ice' ? scanF.ore : true);
    const draw = () => {
      let rows = all.filter(pass);
      if (from) rows = rows.map((st, i) => [st, i]).sort((p, q) => (p[0].jumps ?? 1e9) - (q[0].jumps ?? 1e9) || p[1] - q[1]).map(p => p[0]); // nearest first
      count.textContent = all.length ? `${rows.length} of ${all.length} shown` : '';
      holder.replaceChildren(!all.length ? empty('No scanned sites on record right now. They appear when a player\u2019s program reads a scanned-down site off the Probe Scanner.')
        : !rows.length ? empty('No sites match the filters above.') : table(from ? 'scanned-from' : 'scanned', [
          { label: 'Site', val: st => st.name, wrap: true, cell: st => String(st.name || '') },
          { label: 'What', val: st => `${st.kind} ${String(st.rating ?? st.level ?? 0).padStart(2, '0')}`, cell: st => siteBadge(st) },
          { label: 'System', val: st => st.system, cell: st => h('span', { style: 'white-space:nowrap' }, sysLink(String(st.system)), ' ', secEl(st.security, st.sec)) },
          { label: 'Region', val: st => st.region, cell: st => (st.region ? regLink(String(st.region)) : null) },
          { label: 'Sig', val: st => st.id, cell: st => sigEl(st.id ? String(st.id) : null) },
          from && { label: 'Jumps', num: true, val: st => st.jumps ?? null, cell: st => (st.jumps != null ? String(st.jumps) : '\u2013'), title: `Gate jumps from ${from}; \u2013 = no gate route` },
          { label: 'First scanned', val: st => st.first_seen, cell: st => timeEl(st.first_seen) },
          { label: 'Last seen', val: st => st.seen_at, cell: st => timeEl(st.seen_at) },
        ].filter(Boolean), rows));
    };
    const tick = (key, label) => { const box = h('input', { type: 'checkbox', checked: scanF[key], onchange: () => { scanF[key] = box.checked; save(); draw(); } }); return h('label', { class: 'tick' }, box, ' ', label); };
    const min = h('select', { 'aria-label': 'Minimum DED rating', onchange: () => { scanF.min = +min.value || 0; save(); draw(); min.blur(); } },
      [[0, 'any'], [3, '3+'], [5, '5+'], [7, '7+']].map(([v, t]) => h('option', { value: v, selected: v === scanF.min }, t)));
    out.append(h('div', { class: 'mapctl ctl' },
      h('label', { class: 'fromsys' }, 'Distances from ', searchBox({ placeholder: 'System', value: from || r.from, systemsOnly: true, name: 'from', onPick: it => go(href.scanned(it.name)) })),
      from || r.from ? a(href.scanned(), 'clear') : null,
      tick('ded', 'DED'), tick('relic', 'Relic'), tick('data', 'Data'), tick('gas', 'Gas'), tick('ore', 'Ore & ice'), h('label', null, 'DED rating ', min), count));
    if (r.from && !from) out.append(empty(`"${r.from}" is not a system name the server knows; distances are not shown.`));
    draw();
    out.append(holder);
    return { node: out, title: 'Scanned sites \u00b7 OpenEVE' };
  },

  async thera(r) {
    const t = await api(theraPath(r.from, r.to));
    const out = h('div');
    out.append(h('div', { class: 'head' }, h('h1', null, 'Thera and Turnur routes'),
      h('div', { class: 'sub' }, h('span', null, 'Open connections as scouted by EVE-Scout, with gate jumps from your system.'))));
    const fill = (it, input) => { input.value = it.name; };
    const from = searchBox({ placeholder: 'System', value: r.from, onPick: fill, systemsOnly: true, name: 'from' });
    const to = searchBox({ placeholder: 'System (optional)', value: r.to, onPick: fill, systemsOnly: true, name: 'to' });
    const form = h('form', { class: 'tform', onsubmit: e => {
      e.preventDefault();
      go(href.thera(from.firstChild.value.trim(), to.firstChild.value.trim()));
    } }, h('label', null, 'From', from), h('label', null, 'To', to), h('button', { type: 'submit' }, 'Show'));
    out.append(form);
    if (r.from && !t.here) out.append(empty(`"${r.from}" is not a system name the server knows.`));
    if (r.to && !t.dest) out.append(empty(`"${r.to}" is not a system name the server knows.`));
    out.append(...theraBlocks(t, {}));
    return { node: out, title: 'Thera routes · OpenEVE' };
  },
};

// ---------- lines from the user's own plugins ----------
// The program may hand a panel a few lines that came from a service the user runs themselves (see docs/plugins.md).
// They never come from or go to the public record: the program fetched them over the user's own connection and
// gives them to the page, which shows them in a marked slot. Plain text only, a few lines, a few tones.
let extra = { system: null, lines: {}, ships: null, log: null, pilots: null };
const TONES = ['plain', 'good', 'warn', 'danger'];
function drawExtra() {
  if (!PART) return;
  const old = view.querySelector('.mine');
  if (old) old.remove();
  const here = route.system && extra.system && String(extra.system).toLowerCase() === String(route.system).toLowerCase();
  const mine = here && Array.isArray(extra.lines[route.part]) ? extra.lines[route.part].filter(l => l && typeof l.text === 'string' && l.text.trim()).slice(0, 6) : [];
  const into = view.firstElementChild;
  if (!mine.length || !into || into.classList.contains('empty')) return;
  const box = h('div', { class: 'mine', title: 'Read by the program or given by your own plugins, on this computer only. Not part of the public record.' },
    mine.map(l => h('div', { class: 'tone-' + (TONES.includes(l.tone) ? l.tone : 'plain') }, '\u25B8 ', l.text.trim().slice(0, 80))));
  const chips = into.querySelector(':scope > .chips');
  if (chips) chips.before(box); else into.append(box);
}

// ---------- overlay parts ----------
// How often this pilot has come to a system: kept in the program's own browser storage on this computer and never
// sent anywhere. A visit is counted when the system changes, not each time the panel refreshes.
function visits(system) {
  try {
    const who = local.character, st = JSON.parse(localStorage.getItem('openeve.visits') || '{}');
    st.here = st.here || {}; st.seen = st.seen || {};
    if (who && st.here[who] !== system) {      // (until the program has said which pilot this is, nothing is counted)
      const e = st.seen[system] || { n: 0, first: new Date().toISOString().slice(0, 10) };
      e.n++;
      st.seen[system] = e; st.here[who] = system;
      localStorage.setItem('openeve.visits', JSON.stringify(st));
    }
    return st.seen[system] || null;
  } catch { return null; }      // storage switched off: no count, no harm
}
// Ships: what the program read off the pilot's own Overview and Directional Scanner. It comes from the program
// on this computer (setExtra) and goes nowhere: the record is not asked and is told nothing.
const CAPITALS = ['Titan', 'Supercarrier', 'Carrier', 'Dreadnought', 'Lancer Dreadnought', 'Force Auxiliary', 'Capital Industrial Ship'];
let shipsShown = null;
function shipsNode() {
  const s = extra.ships;
  if (!s) return h('div', { class: 'shippart' }, h('p', { class: 'dim' }, 'Waiting for the program. Ships are read from the Type column of the Overview and the Directional Scanner.'));
  const now = s.now || {}, seen = Array.isArray(s.seen) ? s.seen : [], group = {};
  for (const r of seen) group[r.hull] = r.group;
  const list = (found, label) => {
    const rows = Object.entries(found || {}).sort((a, b) => (CAPITALS.includes(group[b[0]]) - CAPITALS.includes(group[a[0]])) || b[1] - a[1] || a[0].localeCompare(b[0]));
    const total = rows.reduce((n, r) => n + r[1], 0);
    return h('p', null, h('b', null, label, ' '), rows.length ? [h('span', { class: 'dim' }, `${total} · `),
      rows.slice(0, 12).map(([hull, n], i) => [i ? ', ' : '', h('span', { class: CAPITALS.includes(group[hull]) ? 'danger' : null }, n > 1 ? `${n} ${hull}` : hull)]),
      rows.length > 12 ? h('span', { class: 'dim' }, ` +${rows.length - 12} more`) : null] : h('span', { class: 'dim' }, 'no ships'));
  };
  const out = h('div', { class: 'shippart' }, list(now.overview, 'On grid'), list(now.dscan, 'On scan'));
  if (now.notes && now.notes.overview) out.append(h('p', { class: 'dim' }, 'The overview has no Type column, so its ships cannot be read.'));
  const ago = t => { const m = Math.max(0, Math.round((Date.now() / 1000 - t) / 60)); return m < 1 ? 'now' : m < 60 ? `${m} m` : m < 1440 ? `${Math.round(m / 60)} h` : `${Math.round(m / 1440)} d`; };
  const rows = seen.slice().sort((a, b) => b.last - a.last).slice(0, 40);
  if (rows.length) out.append(h('table', { class: 'seen' }, rows.map(r => h('tr', null,
    h('td', { class: 'dim' }, ago(r.last)), h('td', null, String(r.system)),
    h('td', { class: CAPITALS.includes(r.group) ? 'danger' : null }, r.most > 1 ? `${r.most} ${r.hull}` : String(r.hull)),
    h('td', { class: 'dim' }, r.source === 'dscan' ? 'scan' : 'grid')))));
  return out;
}

// Log: what the program noticed for this pilot (systems entered, Local chat, who shot at them, timers read).
// Like Ships it comes from the program on this computer and goes nowhere.
let logShown = null;
function logNode() {
  const rows = extra.log;
  if (!Array.isArray(rows)) return h('div', { class: 'logpart' }, h('p', { class: 'dim' }, 'Waiting for the program.'));
  if (!rows.length) return h('div', { class: 'logpart' }, h('p', { class: 'dim' }, 'Nothing yet. Systems you enter, Local chat, attacks and timers show here, on this computer only.'));
  const hhmm = t => new Date(t * 1000).toISOString().slice(11, 16);
  const tone = { combat: 'lg-danger', capital: 'lg-danger', wormhole: 'lg-good', timer: 'lg-warn', local_chat: 'lg-chat' };
  return h('div', { class: 'logpart' }, rows.slice(0, 60).map(r => h('div', { class: tone[r.kind] || null, title: String(r.text) },
    h('span', { class: 'dim t' }, hhmm(Number(r.at) || 0)), ' ', String(r.text))));
}

// Pilots: the zKillboard add-on. The program looks the pilots in Local up from the pilot's own computer and
// hands the rows over (setExtra). This page asks nobody about them and the record is told nothing.
let pilotsShown = null;
function pilotsNode() {
  const p = extra.pilots;
  if (!p) return h('div', { class: 'pilotpart' }, h('p', { class: 'dim' }, 'Waiting for the program. This panel belongs to the zKillboard add-on (tray menu, Add-ons).'));
  const rows = Array.isArray(p.rows) ? p.rows : [];
  if (!rows.length) return h('div', { class: 'pilotpart' }, h('p', { class: 'dim' }, 'Nobody yet. Click in the Local member list in the game, select all and copy: the pilots show here, on this computer only.'));
  const total = Number(p.total) || rows.length, waiting = Number(p.waiting) || 0;
  const out = h('div', { class: 'pilotpart' }, h('p', { class: 'dim' }, `${fmt(total)} in ${String(p.system || 'Local')}`,
    waiting ? ` \u00b7 looking up ${fmt(waiting)}` : '', p.busy ? ' \u00b7 zKillboard is busy, trying again later' : ''));
  out.append(h('table', { class: 'pilots' }, rows.map(r => {
    const known = r.state === 'known', danger = Number(r.danger), week = Number(r.week) || 0;
    const tone = known && week > 0 && danger >= 75 ? 'pl-danger' : known && (week > 0 || danger >= 75) ? 'pl-warn' : null;
    const who = [r.corp, r.alliance].filter(Boolean).map(String).join(' \u00b7 ');
    const flew = (Array.isArray(r.ships) ? r.ships : []).map(String).join(', ');
    const tip = known ? [`${fmt(r.kills || 0)} kills, ${fmt(r.losses || 0)} losses, ${fmt(r.solo || 0)} solo`, Number.isFinite(danger) ? `${danger}% dangerous` : null,
      week ? `${fmt(week)} kills this week` : 'no kills this week', flew ? `flew ${flew}` : null,
      (Array.isArray(r.systems) && r.systems.length) ? `in ${r.systems.map(String).join(', ')}` : null].filter(Boolean).join('\n') : r.state === 'unknown' ? 'EVE knows no pilot of this name' : 'Being looked up';
    return h('tr', { class: tone, title: tip },
      h('td', null, h('div', null, r.id ? h('a', { href: `https://zkillboard.com/character/${Number(r.id)}/`, target: '_blank', rel: 'noopener' }, String(r.name)) : String(r.name)),
        who ? h('div', { class: 'dim who' }, who) : null),
      h('td', { class: 'num' }, known ? [h('div', null, `${fmt(r.kills || 0)} / ${fmt(r.losses || 0)}`),
        h('div', { class: 'dim who' }, week ? `${fmt(week)} this week${flew ? ': ' + flew : ''}` : 'quiet this week')] : h('span', { class: 'dim' }, r.state === 'unknown' ? 'unknown' : '\u2026')));
  })));
  if (total > rows.length) out.append(h('p', { class: 'dim' }, `and ${fmt(total - rows.length)} more`));
  return out;
}

const parts = {
  async pilots() { pilotsShown = JSON.stringify(extra.pilots); return { node: pilotsNode() }; },
  async log() { logShown = JSON.stringify(extra.log); return { node: logNode() }; },
  async ships() { shipsShown = JSON.stringify(extra.ships); return { node: shipsNode() }; },
  async system(r) {
    const d = await getSystem(r.system);
    if (!d) return { node: empty(`No such system: ${r.system}`) };
    const nh = (d.offices || []).filter(o => o.skyhook).length, no = (d.offices || []).length - nh, ns = (d.structures || []).length, n = (k, one) => `${fmt(k)} ${one}${k === 1 ? '' : 's'}`;
    const head = sysHead(d, true);
    head.prepend(h('span', { class: 'live', title: 'Green: this panel is up to date. Amber: the record could not be reached just now.' }));
    const out = h('div', { class: 'syspart' }, head);
    if (d.eve) {                // the last hour, kills first: what a pilot looks for on arriving
      const e = d.eve, kills = e.ship_kills || 0, pods = e.pod_kills || 0;
      out.append(h('p', null, kills ? h('span', { class: 'danger' }, `${n(kills, 'kill')} last hour`, pods ? ` (${n(pods, 'pod')})` : '') : 'no kills last hour',
        ` · ${n(e.jumps ?? 0, 'jump')} · ${n(e.npc_kills ?? 0, 'NPC kill')}`));
    }
    const v = visits(d.system.name);
    out.append(h('p', null, ns || no || nh ? `${n(ns, 'structure')} · ${nh && !no ? n(nh, 'skyhook') : n(no, 'customs office') + (nh ? ' · ' + n(nh, 'skyhook') : '')} on record` : 'no structures, customs offices or skyhooks on record yet',
      d.wormhole ? ` · ${d.wormhole.title || ''}${d.wormhole.effect ? ', ' + d.wormhole.effect.name : ''}` : '',
      v ? [' · ', h('span', { title: `Counted on this computer only, never sent. First visit ${v.first}.` }, v.n > 1 ? `visit ${fmt(v.n)}` : 'first visit')] : null));
    const chips = gateChips(d.gates);
    if (chips) out.append(chips);
    return { node: out };
  },
  async offices(r) {
    const d = await getSystem(r.system);
    if (!d) return { node: empty(`No such system: ${r.system}`) };
    return { node: h('div', null, h('h2', null, `${officesTitle(d.offices)} · ${d.system.name}`), officesTable(d, true)) };
  },
  async structures(r) {
    const d = await getSystem(r.system);
    if (!d) return { node: empty(`No such system: ${r.system}`) };
    return { node: h('div', null, h('h2', null, `Structures · ${d.system.name}`), structuresTable(d, true)) };
  },
  async thera(r) {
    const t = await panel(r.system).then(b => b.thera, e => { if (e.status === 404) return api(theraPath(r.system, r.dest)); throw e; });
    return { node: h('div', null, theraBlocks(t, { compact: true, limit: 4 })) };
  },
  async wormhole(r) {
    const d = await soft(getSystem(r.system));      // shared with the other panels; says whether this is wormhole space at all
    const w = d && d.system && d.system.sec !== 'wh' ? null : await api('/wormhole/' + enc(r.system)).catch(e => { if (e.status === 404) return null; throw e; });
    if (!w) return { node: empty(`${r.system} is not in wormhole space.`) };
    const out = h('div', null, h('h2', null, `Wormhole \u00b7 ${w.system || r.system}`), wormholeBlock(w, true));
    if (d && Array.isArray(d.connections))
      out.append(h('h2', { class: 'gap' }, 'Connections'), d.connections.length ? connTable('part-conns', d.connections, w.system || r.system, true) : empty('No open connections on record.'));
    return { node: out };
  },
  chain: r => chainView(r.system, true),
  async map(r) {
    const d = await getSystem(r.system);
    if (!d) return { node: empty(`No such system: ${r.system}`) };
    if (!d.system.region) return { node: empty('Region unknown for this system.') };
    const reg = await api('/region/' + enc(d.system.region));
    const svg = regionMap(reg, { focus: d.system.name, box: { w: innerWidth - 14, h: innerHeight - 12 }, layout: mapLayout, metric: mapMetric, sysHref: href.system, regionHref: href.region, newTab: true });
    return { node: svg ? h('div', { class: 'mapwrap' }, svg) : empty('No stargates in this region, so there is no gate map.') };
  },
};

// ---------- routing and refresh ----------
function parse() {
  const q = new URLSearchParams(location.search);
  const g = k => (q.get(k) || '').trim() || null;
  if (q.has('part')) return { part: (g('part') || '').toLowerCase(), system: g('system'), dest: g('dest') || g('to') };
  if (q.has('thera')) return { page: 'thera', from: g('from'), to: g('to') || g('dest') };
  if (q.has('wormholes')) return { page: 'wormholes' };
  if (q.has('scanned')) return { page: 'scanned', from: g('from') };
  if (q.has('about')) return { page: 'about' };
  if (q.has('regions')) return { page: 'regions' };
  if (q.has('changes')) return { page: 'changes' };
  if (q.has('get')) return { page: 'get' };
  if (q.has('hud')) return { page: 'hud' };
  if (q.has('privacy')) return { page: 'privacy' };
  if (g('chain')) return { page: 'chain', chain: g('chain') };
  if (g('system')) return { page: 'system', system: g('system') };
  if (g('region')) return { page: 'region', region: g('region') };
  if (g('owner')) return { page: 'owner', owner: g('owner') };
  return { page: 'home' };
}
let route = parse();
let seq = 0, timer = 0, shown = null;
// How often a page asks again by the clock. The program tells its panels at once when the pilot jumps or sets a
// destination, so a panel's clock only has to catch what changes while the pilot sits in one system.
const PART_EVERY = { thera: 300000, map: 120000 };
const every = r => (r.part ? PART_EVERY[r.part] || 60000 : r.page !== 'system' && r.page !== 'chain' ? 60000 : 30000);
const typing = () => { const el = document.activeElement; return !!el && view.contains(el) && (el.tagName === 'SELECT' || (el.tagName === 'INPUT' && el.type !== 'checkbox' && el.value !== (el.getAttribute('value') || ''))); };

async function render(refresh) {
  clearTimeout(timer);
  const my = ++seq, r = route, key = JSON.stringify(r);
  const again = () => { timer = setTimeout(() => render(true), every(r)); };
  if (refresh && (typing() || document.hidden)) return again();
  keepMs = every(r) - 5000;
  sawOld = false;
  try {
    let res;
    if (r.part) {
      if (!parts[r.part]) res = { node: empty(`Unknown part: ${r.part}`) };
      else if (!r.system) res = { node: needSystem() };
      else res = await parts[r.part](r);
    } else res = await pages[r.page](r);
    if (my !== seq) return;
    // swap in one step: the old content stays until the new is ready
    const keep = document.getElementById('regionmap'), sl = keep ? keep.scrollLeft : 0;
    const focusName = shown === key && view.contains(document.activeElement) ? document.activeElement.getAttribute('name') : null;
    if (!PART) {
      view.dataset.page = r.page;
      for (const el of document.querySelectorAll('[data-p]')) el.classList.toggle('on', el.dataset.p.split(' ').includes(r.page));
    }
    view.replaceChildren(res.node);
    drawExtra();
    const now = document.getElementById('regionmap');
    if (now && shown === key) now.scrollLeft = sl;
    if (focusName) { const el = view.querySelector(`input[name="${focusName}"]`); if (el) el.focus(); }
    if (shown !== key && !PART) scrollTo(0, 0);
    if (res.title && !PART) document.title = res.title;
    shown = key;
    document.documentElement.toggleAttribute('data-stale', sawOld);
  } catch (e) {
    if (my !== seq) return;
    if (shown === key) document.documentElement.setAttribute('data-stale', ''); // keep what is on screen
    else { view.replaceChildren(empty(`Could not load this ${r.part ? 'panel' : 'page'}. ${e && e.message ? e.message : ''}`)); shown = null; }
    console.warn('OpenEVE:', e);
  }
  again();
}

function go(url, replace) {
  if (PART) return;
  history[replace ? 'replaceState' : 'pushState'](null, '', url);
  route = parse();
  render(false);
}
addEventListener('popstate', () => { route = parse(); render(false); });
let rs = 0;
addEventListener('resize', () => { clearTimeout(rs); rs = setTimeout(() => { if (shown && (route.page === 'chain' || route.part === 'chain' || route.part === 'map')) render(true); }, 200); });
document.addEventListener('visibilitychange', () => { if (!document.hidden && shown) render(true); });
document.addEventListener('click', e => {
  if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const el = e.target.closest && e.target.closest('a[data-nav]');
  if (!el || PART) return;
  e.preventDefault();
  go(el.getAttribute('href'));
});

// The desktop client calls this when the pilot jumps or sets a destination.
const local = { system: null, dest: null, character: null };
window.OpenEVE = {
  setLocal(v) {
    if (!v || typeof v !== 'object') return;
    const knew = local.character;
    for (const k of ['system', 'dest', 'character']) if (k in v) local[k] = v[k] == null || v[k] === '' ? null : String(v[k]);
    const named = route.part === 'system' && local.character && local.character !== knew;     // now the visit can be counted
    const before = JSON.stringify(route);
    if (route.part) route = { ...route, system: local.system || route.system, dest: 'dest' in v ? local.dest : route.dest };
    else if (route.page === 'system' && local.system) route = { page: 'system', system: local.system };
    else if (route.page === 'chain' && local.system) route = { page: 'chain', chain: local.system };
    else if (route.page === 'thera') route = { page: 'thera', from: local.system || route.from, to: 'dest' in v ? local.dest : route.to };
    else return;
    if (JSON.stringify(route) === before) { if (named && shown) render(true); return; }
    if (!route.part) history.replaceState(null, '', route.page === 'system' ? href.system(route.system) : route.page === 'chain' ? href.chain(route.chain) : href.thera(route.from, route.to));
    render(false);
  },
  // The program hands over lines from the user's own plugins: {system, lines: {<part>: [{text, tone}]}}.
  setExtra(v) {
    extra = v && typeof v === 'object' ? { system: v.system == null ? null : String(v.system), lines: v.lines && typeof v.lines === 'object' ? v.lines : {},
      ships: v.ships && typeof v.ships === 'object' ? v.ships : null, log: Array.isArray(v.log) ? v.log : null,
      pilots: v.pilots && typeof v.pilots === 'object' ? v.pilots : null } : { system: null, lines: {}, ships: null, log: null, pilots: null };
    if (PART && route.part === 'pilots') { const s = JSON.stringify(extra.pilots); if (s !== pilotsShown) { pilotsShown = s; view.replaceChildren(pilotsNode()); } }
    if (PART && route.part === 'log') { const s = JSON.stringify(extra.log); if (s !== logShown) { logShown = s; view.replaceChildren(logNode()); } }
    if (PART && route.part === 'ships') { const s = JSON.stringify(extra.ships); if (s !== shipsShown) { shipsShown = s; view.replaceChildren(shipsNode()); } }
    drawExtra();
  },
  refresh() { notBefore = Date.now() - 3000; render(true); },     // a little slack: the panels are all told at about the same moment
  get local() { return { ...local }; },
};

if (!PART) document.getElementById('topsearch').append(searchBox({ placeholder: 'Find a system or region', onPick: goPick }));
render(false);
