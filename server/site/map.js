// Region map, drawn as SVG in the style of the "POCO map": glowing security-coloured nodes with the name and
// security under each, laid out from real positions relaxed by forces (see layout.js; the layout is swappable).
// OpenEVE's own marks: pilot count as a pill on the node's upper right, a centre dot for customs offices
// (filled = on record, hollow = looked at and none seen), a ring for the chosen last-hour metric.
// Siblings are loaded with this file's own ?v= value so that all files always come from one version (see index.html).
const V = new URL(import.meta.url).search;
const { secColor, secText } = await import('./util.js' + V);
const { LAYOUTS, hash, nameHalf, ABOVE, BELOW } = await import('./layout.js' + V);
const { drawSchematic } = await import('./schematic.js' + V);

const SVGNS = 'http://www.w3.org/2000/svg';
export function s(tag, attrs, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const k in attrs) if (attrs[k] != null) el.setAttribute(k, attrs[k]);
  for (const kid of kids) if (kid != null) el.append(kid);
  return el;
}

const layouts = new Map();
const views = new Map(); // a view the user moved, kept across refreshes

// What the ring around a node can show. floor: the value that already earns a full-size ring in a quiet region.
export const METRICS = {
  none: null,
  jumps: { key: 'jumps', floor: 100, text: 'jumps in the last hour' },
  ship_kills: { key: 'ship_kills', floor: 5, text: 'ship kills in the last hour' },
  npc_kills: { key: 'npc_kills', floor: 200, text: 'NPC kills in the last hour' },
  pilots: { key: 'pilots', floor: 20, text: 'pilots in Local' },
};

const STUB = 46;
// Gates leaving the region: a short stub toward the neighbour's real position when the server gives one,
// else outward from the middle of the map; turned a little when its label would sit on something.
function stubs(systems, ghosts, idx, x, y) {
  const n = systems.length;
  let cx = 0, cy = 0;
  for (let i = 0; i < n; i++) { cx += x[i]; cy += y[i]; }
  cx /= n || 1; cy /= n || 1;
  const boxes = systems.map((sy, i) => { const hw = nameHalf(sy.name); return [x[i] - hw, y[i] - ABOVE, x[i] + hw, y[i] + BELOW]; });
  const hit = r => boxes.some(b => r[0] < b[2] && r[2] > b[0] && r[1] < b[3] && r[3] > b[1]);
  return ghosts.map(g => {
    const a = idx.get(g.from), sy = systems[a];
    let dx, dy;
    if (typeof g.x === 'number' && typeof g.y === 'number' && typeof sy.x === 'number' && typeof sy.y === 'number') { dx = g.x - sy.x; dy = g.y - sy.y; }
    else { dx = x[a] - cx; dy = y[a] - cy; }
    const base = Math.atan2(dy, dx || 1e-9), w = String(g.name).length * 5.3 + 4;
    let best = null;
    for (const off of [0, 25, -25, 50, -50, 75, -75, 105, -105, 140, -140, 180]) {
      const ang = base + off * Math.PI / 180, ux = Math.cos(ang), uy = Math.sin(ang);
      const ex = x[a] + ux * STUB, ey = y[a] + uy * STUB;
      const anchor = ux > 0.35 ? 'start' : ux < -0.35 ? 'end' : 'middle';
      const lx = anchor === 'start' ? ex + 4 : anchor === 'end' ? ex - 4 - w : ex - w / 2;
      const ly = anchor === 'middle' ? (uy > 0 ? ey + 3 : ey - 14) : ey - 6;
      const r = [lx, ly, lx + w, ly + 12];
      const cand = { ex, ey, ux, uy, anchor, tx: anchor === 'start' ? ex + 4 : anchor === 'end' ? ex - 4 : ex, ty: ly + 9.5, r };
      if (!best) best = cand;
      if (!hit(r)) { best = cand; break; }
    }
    boxes.push(best.r);
    return best;
  });
}

// data: /v1/region response.
// opts: {focus: system name, box: {w,h} px (overlay: fixed size, cropped round the focus), pxW: expected width,
//        metric: key of METRICS, layout: key of LAYOUTS, sysHref(name), regionHref(name), newTab}
// Returns a div holding the SVG, with .setMetric(key), .zoomBy(factor), .resetView(); or null when there is nothing to draw.
// "2 Astrahus, 1 Athanor" for a system's structures on record
export const typesText = sy => Object.entries(sy.types || {}).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([t, n]) => `${n} ${t}`).join(', ') || String(sy.structures || 0);

export function regionMap(data, opts = {}) {
  const systems = data.systems || [];
  const gates = data.gates || [];
  if (!systems.length || (!gates.length && systems.length > 1)) return null;

  const idx = new Map();
  systems.forEach((sy, i) => idx.set(sy.id, i));
  const ghosts = (data.out || []).filter(o => idx.has(o.from));
  const n = systems.length;
  const edges = [];
  for (const [a, b] of gates) if (idx.has(a) && idx.has(b)) edges.push([idx.get(a), idx.get(b)]);

  const lname = opts.layout === 'space' ? 'poco' : 'schematic'; // 'schematic' (flat grid, default) or 'space' (POCO-map style)
  const coords = systems.reduce((t, sy) => t + (typeof sy.x === 'number' && typeof sy.y === 'number' ? 1 : 0), 0);
  const key = `${lname}|${data.region}|${n}|${edges.length}|${ghosts.length}|${coords}`;
  let L = layouts.get(key);
  if (!L) {
    L = LAYOUTS[lname](systems, edges, hash(String(data.region)), data.out || []);
    if (!L.schematic) {
    L.stubs = stubs(systems, ghosts, idx, L.x, L.y);
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    const grow = (a, b, c, d) => { x0 = Math.min(x0, a); y0 = Math.min(y0, b); x1 = Math.max(x1, c); y1 = Math.max(y1, d); };
    systems.forEach((sy, i) => { const hw = nameHalf(sy.name) + 8; grow(L.x[i] - hw, L.y[i] - ABOVE - 6, L.x[i] + hw, L.y[i] + BELOW); });
    for (const st of L.stubs) grow(st.r[0], st.r[1], st.r[2], st.r[3]);
    L.box = [x0 - 14, y0 - 14, x1 + 14, y1 + 14];
    } else L.box = [L.box[0] - 6, L.box[1] - 8, L.box[2] + 6, L.box[3] + 6];
    layouts.set(key, L);
  }
  const { x, y } = L;
  const fi = opts.focus ? systems.findIndex(sy => String(sy.name).toLowerCase() === String(opts.focus).toLowerCase()) : -1;
  const vkey = `${key}|${opts.box ? 'box' : 'page'}|${fi}`;
  let metric = opts.metric || 'none';

  const svg = s('svg', { class: 'map', role: 'img', 'aria-label': `Gate map of ${data.region}` });
  const wrap = document.createElement('div');
  wrap.className = 'mapwrap';
  wrap.layout = lname === 'poco' ? 'space' : 'schematic'; // the layout actually drawn
  wrap.append(svg);

  const bw = L.box[2] - L.box[0], bh = L.box[3] - L.box[1];
  let pxW = opts.box ? Math.max(50, opts.box.w) : Math.max(200, opts.pxW || 900);
  let pxH = 0;
  const size = () => {
    pxH = opts.box ? Math.max(50, opts.box.h) : Math.round(Math.min(Math.max(320, innerHeight - 70), Math.max(pxW < 700 ? innerHeight * 0.55 : 300, pxW * bh / bw)));   // at most one screen under the top bar
    if (!opts.box) svg.style.height = pxH + 'px';
  };
  // view = centre in map units + u (map units per screen pixel)
  let whole = false; // home() answers with the whole region, whatever the screen
  function home() {
    if (L.schematic) {
      // boxes are drawn to scale. Website: the whole region fits the frame. Overlay without a focus: its middle, names readable.
      if (opts.box && fi >= 0) return { cx: x[fi], cy: y[fi], u: 1.15 };
      const all = { cx: (L.box[0] + L.box[2]) / 2, cy: (L.box[1] + L.box[3]) / 2, u: Math.max(bw / pxW, bh / pxH) };
      if (opts.box) return { ...all, u: Math.min(1.6, all.u) };
      if (whole || pxW >= 700 || all.u <= 2) return all;
      // a phone cannot show a big region readably: open on its busiest system at a readable size; "Fit" shows all of it
      let b = 0;
      systems.forEach((sy, i) => { if ((sy.jumps || 0) > (systems[b].jumps || 0)) b = i; });
      return { cx: x[b], cy: y[b], u: 1.5 };
    }
    if (opts.box && fi >= 0) {
      const adj = Array.from({ length: n }, () => []);
      for (const [a, b] of edges) { adj[a].push(b); adj[b].push(a); }
      const near = new Set([fi]);
      let front = [fi];
      for (let hop = 0; hop < 2; hop++) {
        const next = [];
        for (const a of front) for (const b of adj[a]) if (!near.has(b)) { near.add(b); next.push(b); }
        front = next;
      }
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      for (const i of near) { x0 = Math.min(x0, x[i] - 34); x1 = Math.max(x1, x[i] + 34); y0 = Math.min(y0, y[i] - ABOVE - 4); y1 = Math.max(y1, y[i] + BELOW + 2); }
      // never smaller than the size the layout leaves room for: a crowded neighbourhood is cut off, not shrunk
      const u = Math.max(0.8, (x1 - x0) / pxW, (y1 - y0) / pxH);
      return u > 1.15 ? { cx: x[fi], cy: y[fi] + 6, u: 1.15 } : { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, u };
    }
    return { cx: (L.box[0] + L.box[2]) / 2, cy: (L.box[1] + L.box[3]) / 2, u: Math.max(bw / pxW, bh / pxH) };
  }
  size();
  let v = views.get(vkey) || home();
  let touched = views.has(vkey);
  const setVB = () => svg.setAttribute('viewBox', [v.cx - pxW * v.u / 2, v.cy - pxH * v.u / 2, pxW * v.u, pxH * v.u].map(t => t.toFixed(1)).join(' '));

  const link = (href, i, ...kids) => {
    const a = s('a', { href, 'data-i': i }, ...kids);
    if (opts.newTab) a.setAttribute('target', '_blank'); else a.setAttribute('data-nav', '');
    return a;
  };
  const f = t => t.toFixed(1);
  let k = 1, hovered = null;

  function draw() {
    // Marks are drawn at the recipe's sizes (one map unit = one pixel) while the zoom is near 1:1.
    // Zoomed far out they stop shrinking at 70%, zoomed in they stop growing at 115%, so zooming in buys room.
    hovered = null;
    if (L.schematic) { drawSchematic({ svg, s, systems, edges, L, fi, metric: METRICS[metric], link, opts }); setVB(); marks(); return; }
    k = Math.min(1.15, Math.max(0.7, 1 / v.u)) * v.u;
    const m = METRICS[metric];
    let max = 0;
    if (m) { for (const sy of systems) max = Math.max(max, sy[m.key] || 0); max = Math.max(max, m.floor); }
    const glow = (id, dev) => s('filter', { id, x: '-80%', y: '-80%', width: '260%', height: '260%' },
      s('feGaussianBlur', { stdDeviation: f(dev * k), result: 'b' }), s('feMerge', {}, s('feMergeNode', { in: 'b' }), s('feMergeNode', { in: 'SourceGraphic' })));
    const defs = s('defs', {}, glow('oe-glow', 2), glow('oe-glow2', 4));
    const gE = s('g', { class: 'edges', 'stroke-width': f(k) }), gS = s('g', { class: 'stubs', 'font-size': f(9 * k), 'stroke-width': f(k) }),
      gR = s('g', { class: 'rings' }), gN = s('g', { class: 'nodes', 'text-anchor': 'middle' });
    for (const [a, b] of edges) gE.append(s('line', { x1: f(x[a]), y1: f(y[a]), x2: f(x[b]), y2: f(y[b]) }));
    ghosts.forEach((g, j) => {
      const st = L.stubs[j], a = idx.get(g.from);
      gS.append(link(opts.regionHref(g.region), null,
        s('title', {}, `Gate to ${g.name}, ${g.region}`),
        s('line', { x1: f(x[a]), y1: f(y[a]), x2: f(st.ex), y2: f(st.ey), 'stroke-dasharray': `${f(3 * k)} ${f(3 * k)}` }),
        s('text', { x: f(st.tx), y: f(st.ty), 'text-anchor': st.anchor }, String(g.name))));
    });
    systems.forEach((sy, i) => {
      const col = secColor(sy.security, sy.sec), X = x[i], Y = y[i], on = i === fi;
      const bits = [`${sy.name} ${secText(sy.security, sy.sec)}`];
      if (sy.constellation) bits.push(sy.constellation);
      if (sy.sov) bits.push(sy.sov);
      if (sy.pilots != null) bits.push(`${sy.pilots} pilots in Local`);
      if (sy.jumps != null) bits.push(`last hour: ${sy.jumps} jumps, ${sy.ship_kills || 0} ship kills, ${sy.npc_kills || 0} NPC kills`);
      if (sy.offices) bits.push(`${sy.skyhooks ? (sy.offices > sy.skyhooks ? `${sy.offices - sy.skyhooks} customs offices and ` : '') + `${sy.skyhooks} skyhooks` : `${sy.offices} customs offices`} on record`);
      else if (sy.checked) bits.push('looked at, no customs offices or skyhooks seen');
      if (sy.structures) bits.push(`structures on record: ${typesText(sy)}`);
      if (sy.capitals && Object.keys(sy.capitals).length) bits.push(`CAPITAL ON GRID (last 15 min): ${Object.entries(sy.capitals).map(([t, n]) => (n > 1 ? `${n} ${t}` : t)).join(', ')}`);
      if (sy.free && Object.keys(sy.free).length) bits.push(`freeports: ${typesText({ types: sy.free })}`);
      const g = s('g', {}, s('title', {}, bits.join(' · ')));
      const mv = m ? sy[m.key] || 0 : 0;
      if (mv > 0) gR.append(s('circle', { cx: f(X), cy: f(Y), r: f((12.5 + 8.5 * Math.sqrt(mv / max)) * k), fill: col, stroke: col, 'stroke-width': f(1.4 * k) }));
      if (on) g.append(s('circle', { class: 'focus', cx: f(X), cy: f(Y), r: f(14.5 * k), 'stroke-width': f(2 * k) }));
      g.append(s('circle', { class: 'node', cx: f(X), cy: f(Y), r: f((on ? 10 : 8) * k), fill: col, filter: `url(#${on ? 'oe-glow2' : 'oe-glow'})` }));
      if (sy.offices) g.append(s('circle', { class: 'poco', cx: f(X), cy: f(Y), r: f(3 * k) }));
      else if (sy.checked) g.append(s('circle', { class: 'poco none', cx: f(X), cy: f(Y), r: f(2.6 * k), 'stroke-width': f(1.3 * k) }));
      g.append(s('text', { class: on ? 'name on' : 'name', x: f(X), y: f(Y + 20 * k), 'font-size': f((on ? 12 : 10) * k), 'stroke-width': f(2.4 * k) }, String(sy.name)));
      g.append(s('text', { class: 'secn', x: f(X), y: f(Y + 32 * k), 'font-size': f(9 * k), 'stroke-width': f(2.2 * k), fill: col }, secText(sy.security, sy.sec)));
      if (sy.pilots != null) {
        const t = String(sy.pilots), w = (t.length * 6.2 + 8) * k;
        g.append(s('rect', { class: 'pill', x: f(X + 4 * k), y: f(Y - 20 * k), width: f(w), height: f(12 * k), rx: f(6 * k), 'stroke-width': f(k) }));
        g.append(s('text', { class: 'pilln', x: f(X + 4 * k + w / 2), y: f(Y - 10.4 * k), 'font-size': f(10 * k) }, t));
      }
      gN.append(link(opts.sysHref(sy.name), i, g));
    });
    svg.replaceChildren(defs, gE, gS, gR, gN);
    setVB();
    marks();
  }

  // Picking systems out (say, those with a Fortizar): the ones that fit stand out, the rest fade.
  let pick = typeof opts.pick === 'function' ? opts.pick : null;
  function marks() {
    svg.classList.toggle('picking', !!pick);
    for (const a of svg.querySelectorAll('a[data-i]')) {
      const sy = systems[+a.getAttribute('data-i')], hit = !!(pick && sy && pick(sy));
      a.classList.toggle('hit', hit); a.classList.toggle('miss', !!pick && !hit);
      a.classList.toggle('cap', !!(sy && sy.capitals && Object.keys(sy.capitals).length));          // a capital on grid there: marked whatever is picked
    }
  }

  // hover: bigger node, stronger glow, larger name
  const hover = (a, on) => {
    const i = +a.getAttribute('data-i');
    const c = a.querySelector('circle.node'), t = a.querySelector('text.name');
    if (!c || !t || i === fi) return;
    c.setAttribute('r', f((on ? 10 : 8) * k)); c.setAttribute('filter', `url(#${on ? 'oe-glow2' : 'oe-glow'})`);
    t.setAttribute('font-size', f((on ? 12 : 10) * k)); t.classList.toggle('on', on);
  };
  svg.addEventListener('pointerover', e => {
    const a = e.target.closest && e.target.closest('a[data-i]');
    if (a === hovered) return;
    if (hovered) hover(hovered, false);
    hovered = a;
    if (a) hover(a, true);
  });
  svg.addEventListener('pointerleave', () => { if (hovered) hover(hovered, false); hovered = null; });

  let raf = 0;
  const later = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; draw(); }); };
  const keep = () => { touched = true; views.set(vkey, v); };
  const uMin = 0.2, uMax = () => Math.max(home().u, bw / pxW, bh / pxH) * 1.15;
  function zoomAt(px, py, factor) {
    const u2 = Math.min(Math.max(uMax(), uMin), Math.max(uMin, v.u * factor));
    if (u2 === v.u) return;
    const ox = px - pxW / 2, oy = py - pxH / 2; // the point under the cursor stays put
    v = { cx: v.cx + ox * (v.u - u2), cy: v.cy + oy * (v.u - u2), u: u2 };
    keep(); later();
  }
  const local = e => { const r = svg.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  svg.addEventListener('wheel', e => {
    e.preventDefault();
    const [px, py] = local(e);
    zoomAt(px, py, Math.exp((e.deltaMode ? e.deltaY * 30 : e.deltaY) * 0.0016));
  }, { passive: false });

  const ptr = new Map();
  let moved = false, pinch = 0;
  svg.addEventListener('pointerdown', e => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    if (!ptr.size) moved = false;
    ptr.set(e.pointerId, local(e));
    pinch = 0;
  });
  svg.addEventListener('pointermove', e => {
    const was = ptr.get(e.pointerId);
    if (!was) return;
    const now = local(e);
    if (ptr.size === 1) {
      const dx = now[0] - was[0], dy = now[1] - was[1];
      if (!moved && Math.hypot(dx, dy) < 4) return;
      if (!moved) { moved = true; try { svg.setPointerCapture(e.pointerId); } catch {} svg.classList.add('drag'); }
      v = { cx: v.cx - dx * v.u, cy: v.cy - dy * v.u, u: v.u };
      ptr.set(e.pointerId, now);
      keep(); setVB();
    } else if (ptr.size === 2) {
      ptr.set(e.pointerId, now);
      const [p, q] = [...ptr.values()];
      const d = Math.hypot(p[0] - q[0], p[1] - q[1]);
      moved = true;
      if (pinch && d > 0) zoomAt((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, pinch / d);
      pinch = d;
    }
  });
  const up = e => { ptr.delete(e.pointerId); pinch = 0; svg.classList.remove('drag'); };
  svg.addEventListener('pointerup', up);
  svg.addEventListener('pointercancel', up);
  svg.addEventListener('click', e => { if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; } }, true);

  if (!opts.box && typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(es => {
      const w = Math.round(es[0].contentRect.width);
      if (!w || w === pxW) return;
      pxW = w; size();
      if (!touched) v = home();
      draw();
    }).observe(wrap);
  }

  wrap.setMetric = name => { metric = METRICS[name] === undefined ? 'none' : name; draw(); };
  wrap.setPick = fn => { pick = typeof fn === 'function' ? fn : null; marks(); };
  wrap.zoomBy = factor => zoomAt(pxW / 2, pxH / 2, factor);
  wrap.resetView = () => { views.delete(vkey); touched = false; v = home(); draw(); };
  wrap.fitAll = () => { whole = true; v = home(); whole = false; keep(); draw(); };
  draw();
  return wrap;
}
