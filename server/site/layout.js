// Region map layouts. The layout step is swappable: every entry of LAYOUTS has the same contract.
//
//   layout(systems, edges, seed) -> { x: Float64Array, y: Float64Array }
//     systems: the /v1/region systems (name, optional real-space x / y; y already points down)
//     edges:   [[i, j], ...] indexes into systems, the gates inside the region
//     seed:    integer; the same input must always give the same picture
//   Result is in map units, nominally inside a 1200 x 800 box with 100 padding (it may spill a little).
//   One map unit is one screen pixel at the default desktop size: nodes are r=8, names 10px.
//
// To try another drawing (e.g. a flat dotlan-style schematic) add a function here and pass {layout: 'name'} to regionMap.

export const BOX_W = 1200, BOX_H = 800, PAD = 100;

export function hash(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
  return h >>> 0;
}
function mulberry32(a) {
  return () => {
    a |= 0; a = a + 0x6D2B79F5 | 0;
    let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}

// Space one node needs: the circle, the pilot pill above it, name and security below it.
export const nameHalf = name => Math.max(26, String(name).length * 5.8 / 2 + 3);
export const ABOVE = 20, BELOW = 34;

// "POCO map" recipe: start from the real positions, relax with d3-force-like forces for 300 ticks
// (links to 60 at strength 0.8, many-body -150 within 300, collide radius 25, centre 0,0; velocity decay 0.6),
// then scale x and y independently into the box. Last, a pass that pushes apart any two nodes whose label boxes still touch.
function poco(systems, edges, seed) {
  const n = systems.length;
  const x = new Float64Array(n), y = new Float64Array(n), vx = new Float64Array(n), vy = new Float64Array(n);
  const has = i => typeof systems[i].x === 'number' && typeof systems[i].y === 'number';
  const adj = Array.from({ length: n }, () => []);
  for (const [a, b] of edges) { adj[a].push(b); adj[b].push(a); }
  let known = 0;
  for (let i = 0; i < n; i++) if (has(i)) known++;
  if (known < 2) {
    // no coordinates from the server: start from a jump-distance layout instead of real space
    const st = stress(n, edges, seed);
    for (let i = 0; i < n; i++) { x[i] = st.x[i] * 60; y[i] = st.y[i] * 60; }
  } else {
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (let i = 0; i < n; i++) if (has(i)) { x0 = Math.min(x0, systems[i].x); x1 = Math.max(x1, systems[i].x); y0 = Math.min(y0, systems[i].y); y1 = Math.max(y1, systems[i].y); }
    const sc = 70 * Math.sqrt(n) / (Math.max(x1 - x0, y1 - y0) || 1);
    const placed = new Uint8Array(n);
    for (let i = 0; i < n; i++) if (has(i)) { x[i] = (systems[i].x - (x0 + x1) / 2) * sc; y[i] = (systems[i].y - (y0 + y1) / 2) * sc; placed[i] = 1; }
    for (let round = 0, todo = n - known; todo && round < n; round++) {
      for (let i = 0; i < n; i++) {
        if (placed[i]) continue;
        const near = adj[i].filter(j => placed[j] === 1);
        if (!near.length) continue;
        x[i] = near.reduce((t, j) => t + x[j], 0) / near.length + ((i % 7) - 3) * 3; // the mean of its gate neighbours
        y[i] = near.reduce((t, j) => t + y[j], 0) / near.length + ((i % 5) - 2) * 3;
        placed[i] = 2; todo--;
      }
      for (let i = 0; i < n; i++) if (placed[i] === 2) placed[i] = 1;
    }
    for (let i = 0; i < n; i++) if (!placed[i]) { const r = 10 * Math.sqrt(0.5 + i), a = i * 2.39996323; x[i] = r * Math.cos(a); y[i] = r * Math.sin(a); }
  }

  const deg = new Float64Array(n);
  for (const [a, b] of edges) { deg[a]++; deg[b]++; }
  const TICKS = 300, decay = 1 - Math.pow(0.001, 1 / TICKS), VDECAY = 0.6;
  const LINK = 60, LINK_K = 0.8, CHARGE = -150, FAR2 = 300 * 300, RAD = 25;
  const nudge = (i, j) => (((i * 7 + j * 13) % 11) - 5.5) * 1e-3; // stands in for d3's random jiggle on coincident points
  let alpha = 1;
  for (let tick = 0; tick < TICKS; tick++) {
    alpha += -alpha * decay;
    for (const [s, t] of edges) {
      let dx = x[t] + vx[t] - x[s] - vx[s] || nudge(s, t), dy = y[t] + vy[t] - y[s] - vy[s] || nudge(t, s);
      let l = Math.sqrt(dx * dx + dy * dy);
      l = (l - LINK) / l * alpha * LINK_K;
      dx *= l; dy *= l;
      const b = deg[s] / (deg[s] + deg[t]);
      vx[t] -= dx * b; vy[t] -= dy * b; vx[s] += dx * (1 - b); vy[s] += dy * (1 - b);
    }
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const dx = x[j] - x[i] || nudge(i, j), dy = y[j] - y[i] || nudge(j, i);
        let l2 = dx * dx + dy * dy;
        if (l2 >= FAR2) continue;
        if (l2 < 1) l2 = Math.sqrt(l2);
        const w = CHARGE * alpha / l2;
        vx[i] += dx * w; vy[i] += dy * w; vx[j] -= dx * w; vy[j] -= dy * w;
      }
    }
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        let dx = x[i] + vx[i] - x[j] - vx[j] || nudge(i, j), dy = y[i] + vy[i] - y[j] - vy[j] || nudge(j, i);
        const l2 = dx * dx + dy * dy;
        if (l2 >= 4 * RAD * RAD) continue;
        let l = Math.sqrt(l2);
        l = (2 * RAD - l) / l * 0.5;
        dx *= l; dy *= l;
        vx[i] += dx; vy[i] += dy; vx[j] -= dx; vy[j] -= dy;
      }
    }
    let mx = 0, my = 0;
    for (let i = 0; i < n; i++) { vx[i] *= VDECAY; vy[i] *= VDECAY; x[i] += vx[i]; y[i] += vy[i]; mx += x[i]; my += y[i]; }
    mx /= n; my /= n;
    for (let i = 0; i < n; i++) { x[i] -= mx; y[i] -= my; }
  }

  // fit: x and y extents scaled independently (a small region is not blown up beyond 2.5x)
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (let i = 0; i < n; i++) { x0 = Math.min(x0, x[i]); x1 = Math.max(x1, x[i]); y0 = Math.min(y0, y[i]); y1 = Math.max(y1, y[i]); }
  const kx = Math.min(2.5, (BOX_W - 2 * PAD) / Math.max(x1 - x0, 1e-6)), ky = Math.min(2.5, (BOX_H - 2 * PAD) / Math.max(y1 - y0, 1e-6));
  for (let i = 0; i < n; i++) { x[i] = BOX_W / 2 + (x[i] - (x0 + x1) / 2) * kx; y[i] = BOX_H / 2 + (y[i] - (y0 + y1) / 2) * ky; }

  // label boxes must not touch: push overlapping pairs apart along the axis that needs the smaller move
  const hw = systems.map(sy => nameHalf(sy.name)), HH = ABOVE + BELOW;
  for (let it = 0; it < 120; it++) {
    let moved = false;
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const dx = x[j] - x[i], dy = y[j] - y[i];
        const ox = hw[i] + hw[j] - Math.abs(dx), oy = HH - Math.abs(dy);
        if (ox <= 0 || oy <= 0) continue;
        moved = true;
        if (ox < oy) { const m = (ox / 2 + 0.5) * (dx < 0 || (dx === 0 && i % 2) ? -1 : 1); x[i] -= m; x[j] += m; }
        else { const m = (oy / 2 + 0.5) * (dy < 0 || (dy === 0 && i % 2) ? -1 : 1); y[i] -= m; y[j] += m; }
      }
    }
    if (!moved) break;
  }
  return { x, y };
}

// Jump-distance (stress) layout by stochastic gradient descent; used only as a starting point when no coordinates exist.
function stress(n, edges, seed) {
  const rand = mulberry32(seed);
  const x = new Float64Array(n), y = new Float64Array(n);
  const R = Math.sqrt(n) || 1;
  for (let i = 0; i < n; i++) {
    const a = rand() * Math.PI * 2, r = Math.sqrt(rand()) * R;
    x[i] = Math.cos(a) * r; y[i] = Math.sin(a) * r;
  }
  const adj = Array.from({ length: n }, () => []);
  for (const [a, b] of edges) { adj[a].push(b); adj[b].push(a); }
  const pairs = [], dist = new Int32Array(n);
  let dmax = 1;
  for (let src = 0; src < n; src++) {
    dist.fill(-1); dist[src] = 0;
    let q = [src];
    while (q.length) {
      const next = [];
      for (const a of q) for (const b of adj[a]) if (dist[b] < 0) { dist[b] = dist[a] + 1; next.push(b); }
      q = next;
    }
    for (let j = src + 1; j < n; j++) { pairs.push([src, j, dist[j]]); if (dist[j] > dmax) dmax = dist[j]; }
  }
  for (const p of pairs) if (p[2] < 0) p[2] = dmax + 2; // separate islands sit apart
  const etaMax = (dmax + 2) ** 2, etaMin = 0.1, T = 45, lam = Math.log(etaMax / etaMin) / (T - 1);
  for (let t = 0; t < T; t++) {
    const eta = etaMax * Math.exp(-lam * t);
    for (let i = pairs.length - 1; i > 0; i--) { const j = Math.floor(rand() * (i + 1)); const tmp = pairs[i]; pairs[i] = pairs[j]; pairs[j] = tmp; }
    for (const [i, j, d] of pairs) {
      let ex = x[i] - x[j], ey = y[i] - y[j], m = Math.sqrt(ex * ex + ey * ey);
      if (m < 1e-9) { ex = 1e-3; ey = 0; m = 1e-3; }
      const r = (m - d) / 2 * Math.min(eta / (d * d), 1) / m;
      x[i] -= ex * r; y[i] -= ey * r; x[j] += ex * r; y[j] += ey * r;
    }
  }
  return { x, y };
}

// ---------------------------------------------------------------------------------------------------------
// "schematic": a flat transit-map style drawing. Every system is a box in a cell of a regular grid.
//   1. start from the real positions;
//   2. stress layout on jump distances (same-constellation pairs pulled a little closer), mildly anchored to the real
//      positions so north stays north;
//   3. snap to grid cells (best-fitting systems first, each to the nearest free cell), then a fixed number of
//      local-search passes: move a system to a free cell or swap two when that lowers
//      line length + crossings + lines running through a third box + constellation spread;
//   4. drop empty rows and columns.
// Gates leaving the region are extra boxes ("ghosts"), one per outside system, laid out with everything else.
// Returns {x, y} (box centres, map units = pixels at 1:1) plus {schematic: true, cellW, cellH, boxW, boxH, ghosts, box}.
export const CELL_H = 52, SBOX_H = 30;
const K_CROSS = 5, K_THROUGH = 40, K_SPREAD = 0.12, K_HOME = 0.04, PASSES = 9;

function schematic(systems, edges, seed, out = []) {
  const ns = systems.length;
  const byId = new Map();
  systems.forEach((sy, i) => byId.set(sy.id, i));
  const ghosts = [], gmap = new Map();
  for (const o of out) {
    const a = byId.get(o.from);
    if (a == null) continue;
    const gk = o.to != null ? 'i' + o.to : 'n' + o.name;
    let g = gmap.get(gk);
    if (!g) { g = { name: String(o.name), region: String(o.region), rx: o.x, ry: o.y, from: [] }; gmap.set(gk, g); ghosts.push(g); }
    if (!g.from.includes(a)) g.from.push(a);
  }
  const n = ns + ghosts.length;
  const ea = [], eb = [];
  for (const [a, b] of edges) { ea.push(a); eb.push(b); }
  ghosts.forEach((g, k) => { for (const a of g.from) { ea.push(a); eb.push(ns + k); } });
  const m = ea.length;
  const adj = Array.from({ length: n }, () => []), inc = Array.from({ length: n }, () => []);
  for (let e = 0; e < m; e++) { adj[ea[e]].push(eb[e]); adj[eb[e]].push(ea[e]); inc[ea[e]].push(e); inc[eb[e]].push(e); }
  const cnames = new Map(), con = new Int32Array(n).fill(-1);
  systems.forEach((sy, i) => { const c = String(sy.constellation || ''); if (!c) return; if (!cnames.has(c)) cnames.set(c, cnames.size); con[i] = cnames.get(c); });

  let longest = 0;
  for (const sy of systems) longest = Math.max(longest, String(sy.name).length);
  for (const g of ghosts) longest = Math.max(longest, g.name.length);
  const boxW = Math.round(Math.min(92, Math.max(74, longest * 5.9 + 10))), cellW = boxW + 22;

  // 1. real positions, scaled so that a typical gate is one unit long
  const X = new Float64Array(n), Y = new Float64Array(n), AX = new Float64Array(n), AY = new Float64Array(n), anchored = new Uint8Array(n);
  const raw = i => (i < ns ? [systems[i].x, systems[i].y] : [ghosts[i - ns].rx, ghosts[i - ns].ry]);
  const lens = [];
  for (let i = 0; i < n; i++) { const [rx, ry] = raw(i); if (typeof rx === 'number' && typeof ry === 'number') { AX[i] = rx; AY[i] = ry; anchored[i] = 1; } }
  for (let e = 0; e < m; e++) if (anchored[ea[e]] && anchored[eb[e]]) lens.push(Math.hypot(AX[ea[e]] - AX[eb[e]], AY[ea[e]] - AY[eb[e]]));
  lens.sort((p, q) => p - q);
  const unit = lens.length ? lens[lens.length >> 1] || 1 : 1;
  let mx = 0, my = 0, cnt = 0;
  for (let i = 0; i < n; i++) if (anchored[i]) { mx += AX[i]; my += AY[i]; cnt++; }
  mx /= cnt || 1; my /= cnt || 1;
  const rand = mulberry32(seed);
  for (let i = 0; i < n; i++) {
    if (anchored[i]) { AX[i] = (AX[i] - mx) / unit; AY[i] = (AY[i] - my) / unit; X[i] = AX[i]; Y[i] = AY[i]; }
    else { X[i] = (rand() - 0.5) * Math.sqrt(n); Y[i] = (rand() - 0.5) * Math.sqrt(n); }
  }
  const useAnchor = cnt >= 2;

  // 2. stress by stochastic gradient descent, with anchors
  const pairs = [], dist = new Int32Array(n);
  let dmax = 1;
  for (let src = 0; src < n; src++) {
    dist.fill(-1); dist[src] = 0;
    let q = [src];
    while (q.length) {
      const next = [];
      for (const a of q) for (const b of adj[a]) if (dist[b] < 0) { dist[b] = dist[a] + 1; next.push(b); }
      q = next;
    }
    for (let j = src + 1; j < n; j++) { pairs.push([src, j, dist[j]]); if (dist[j] > dmax) dmax = dist[j]; }
  }
  for (const p of pairs) {
    if (p[2] < 0) p[2] = dmax + 2;
    else if (con[p[0]] >= 0 && con[p[0]] === con[p[1]]) p[2] *= 0.8;
  }
  const etaMax = (dmax + 2) ** 2, etaMin = 0.1, T = 40, lam = Math.log(etaMax / etaMin) / (T - 1);
  for (let t = 0; t < T; t++) {
    const eta = etaMax * Math.exp(-lam * t);
    for (let i = pairs.length - 1; i > 0; i--) { const j = Math.floor(rand() * (i + 1)); const tmp = pairs[i]; pairs[i] = pairs[j]; pairs[j] = tmp; }
    for (const [i, j, d] of pairs) {
      let ex = X[i] - X[j], ey = Y[i] - Y[j], l = Math.sqrt(ex * ex + ey * ey);
      if (l < 1e-9) { ex = 1e-3; ey = 0; l = 1e-3; }
      const r = (l - d) / 2 * Math.min(eta / (d * d), 1) / l;
      X[i] -= ex * r; Y[i] -= ey * r; X[j] += ex * r; Y[j] += ey * r;
    }
    if (useAnchor) {
      const mu = Math.max(0.03, Math.min(0.5, 0.04 * eta));
      for (let i = 0; i < n; i++) if (anchored[i]) { X[i] += (AX[i] - X[i]) * mu; Y[i] += (AY[i] - Y[i]) * mu; }
    }
  }

  // 3. snap to the grid
  const SPREAD = 1.25; // cells per jump: a little air so that most systems get the cell they want
  const col = new Int32Array(n), row = new Int32Array(n), IX = new Float64Array(n), IY = new Float64Array(n);
  for (let i = 0; i < n; i++) { IX[i] = X[i] * SPREAD; IY[i] = Y[i] * SPREAD; }
  const OFF = 512, key = (c, r) => (c + OFF) * 2048 + (r + OFF);
  const grid = new Map();
  const order = Array.from({ length: n }, (_, i) => i).sort((p, q) =>
    (Math.hypot(IX[p] - Math.round(IX[p]), IY[p] - Math.round(IY[p])) - Math.hypot(IX[q] - Math.round(IX[q]), IY[q] - Math.round(IY[q]))) || p - q);
  for (const i of order) {
    const c0 = Math.round(IX[i]), r0 = Math.round(IY[i]);
    let best = null, bd = Infinity;
    for (let rad = 0; rad < 60 && (best === null || rad - 1 <= bd); rad++) {
      for (let dc = -rad; dc <= rad; dc++) for (let dr = -rad; dr <= rad; dr++) {
        if (Math.max(Math.abs(dc), Math.abs(dr)) !== rad || grid.has(key(c0 + dc, r0 + dr))) continue;
        const d = Math.hypot(c0 + dc - IX[i], r0 + dr - IY[i]);
        if (d < bd - 1e-9) { bd = d; best = [c0 + dc, r0 + dr]; }
      }
    }
    col[i] = best[0]; row[i] = best[1]; grid.set(key(best[0], best[1]), i);
  }

  // local search (typed arrays and inlined geometry: this is the hot loop)
  const hw = boxW / 2 + 3, hh = SBOX_H / 2 + 3;
  const PX = new Float64Array(n), PY = new Float64Array(n), EA = Int32Array.from(ea), EB = Int32Array.from(eb);
  const put = (i, c, r) => { col[i] = c; row[i] = r; PX[i] = c * cellW; PY[i] = r * CELL_H; grid.set(key(c, r), i); };
  for (let i = 0; i < n; i++) put(i, col[i], row[i]);
  const mark = new Int32Array(m).fill(-1);
  let stamp = 0;
  const S = [];
  // does the segment (ax,ay)-(bx,by) run through a box centred on the origin?
  const thr = (ax, ay, bx, by) => {
    if ((ax < -hw && bx < -hw) || (ax > hw && bx > hw) || (ay < -hh && by < -hh) || (ay > hh && by > hh)) return false;
    const dx = bx - ax, dy = by - ay;
    let t0 = 0, t1 = 1;
    if (dx !== 0) { const p = (-hw - ax) / dx, q = (hw - ax) / dx; t0 = Math.max(t0, Math.min(p, q)); t1 = Math.min(t1, Math.max(p, q)); }
    if (dy !== 0) { const p = (-hh - ay) / dy, q = (hh - ay) / dy; t0 = Math.max(t0, Math.min(p, q)); t1 = Math.min(t1, Math.max(p, q)); }
    return t0 < t1;
  };
  const members = Array.from({ length: cnames.size }, () => []);
  for (let i = 0; i < ns; i++) if (con[i] >= 0) members[con[i]].push(i);
  // cost of everything that involves the nodes in M (one node, or two being swapped)
  // bound: stop counting once the cost is known to be no better than this
  function local(M, bound = Infinity) {
    stamp++; S.length = 0;
    for (const v of M) for (const e of inc[v]) if (mark[e] !== stamp) { mark[e] = stamp; S.push(e); }
    let cost = 0;
    for (const e of S) {
      const a = EA[e], b = EB[e], ax = PX[a], ay = PY[a], bx = PX[b], by = PY[b];
      const ux = bx - ax, uy = by - ay, lox = Math.min(ax, bx), hix = Math.max(ax, bx), loy = Math.min(ay, by), hiy = Math.max(ay, by);
      cost += Math.sqrt(ux * ux + uy * uy) / boxW;
      for (let g = 0; g < m; g++) {
        const p = EA[g], q = EB[g], cx = PX[p], dx = PX[q];
        if ((cx < lox && dx < lox) || (cx > hix && dx > hix)) continue;
        const cy = PY[p], dy = PY[q];
        if ((cy < loy && dy < loy) || (cy > hiy && dy > hiy)) continue;
        if (p === a || p === b || q === a || q === b || (mark[g] === stamp && g <= e)) continue;
        if ((ux * (cy - ay) - uy * (cx - ax)) * (ux * (dy - ay) - uy * (dx - ax)) >= 0) continue;
        const wx = dx - cx, wy = dy - cy;
        if ((wx * (ay - cy) - wy * (ax - cx)) * (wx * (by - cy) - wy * (bx - cx)) < 0) cost += K_CROSS;
      }
      if (cost >= bound) return cost;
      for (let w = 0; w < n; w++) {
        const wx = PX[w], wy = PY[w];
        if (wx < lox - hw || wx > hix + hw || wy < loy - hh || wy > hiy + hh || w === a || w === b) continue;
        if (thr(ax - wx, ay - wy, bx - wx, by - wy)) { cost += K_THROUGH; if (cost >= bound) return cost; }
      }
    }
    for (const v of M) {
      const vx = PX[v], vy = PY[v];
      for (let g = 0; g < m; g++) {
        if (mark[g] === stamp) continue;
        const p = EA[g], q = EB[g];
        if (thr(PX[p] - vx, PY[p] - vy, PX[q] - vx, PY[q] - vy)) { cost += K_THROUGH; if (cost >= bound) return cost; }
      }
      cost += K_HOME * Math.hypot(col[v] - IX[v], row[v] - IY[v]);
      if (con[v] >= 0) for (const w of members[con[v]]) if (w !== v) cost += K_SPREAD * Math.hypot(vx - PX[w], vy - PY[w]) / boxW;
    }
    return cost;
  }
  const RING = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]];
  const dirty = new Uint8Array(n);
  // try each candidate cell (flat list c,r,c,r...) for v: move there if free, swap if taken; keep what lowers the cost
  function tryCells(v, cand) {
    let any = false, alone = -1; // alone: cost of v by itself, reused until v moves
    for (let t = 0; t < cand.length; t += 2) {
      const c = cand[t], r = cand[t + 1], c0 = col[v], r0 = row[v];
      if (c === c0 && r === r0) continue;
      const occ = grid.get(key(c, r));
      const M = occ === undefined ? [v] : [v, occ];
      let before;
      if (occ === undefined) { if (alone < 0) alone = local(M); before = alone; } else before = local(M);
      if (occ === undefined) grid.delete(key(c0, r0)); else put(occ, c0, r0);
      put(v, c, r);
      if (local(M, before - 1e-6) < before - 1e-6) {
        any = true; alone = -1;
        dirty[v] = 1; for (const w of adj[v]) dirty[w] = 1;
        if (occ !== undefined) { dirty[occ] = 1; for (const w of adj[occ]) dirty[w] = 1; }
        continue;
      }
      if (occ === undefined) grid.delete(key(c, r)); else put(occ, c, r);
      put(v, c0, r0);
    }
    return any;
  }
  function search(passes) {
    dirty.fill(1); // later passes only revisit what a change may have affected
    for (let pass = 0; pass < passes; pass++) {
      let better = false;
      for (let v = 0; v < n; v++) {
        if (!dirty[v]) continue;
        dirty[v] = 0;
        const cand = [], had = new Set();
        const add = (c, r) => { const kk = key(c, r); if (!had.has(kk)) { had.add(kk); cand.push(c, r); } };
        for (const d of RING) add(col[v] + d[0], row[v] + d[1]);
        for (const w of adj[v]) for (const d of RING) add(col[w] + d[0], row[w] + d[1]);
        if (tryCells(v, cand)) better = true;
      }
      if (!better) break;
    }
  }
  // lines through a box are the worst failure: give the systems involved a wider choice of cells
  function repair(rounds, reach) {
    for (let round = 0; round < rounds; round++) {
      const todo = new Set();
      for (let e = 0; e < m; e++) {
        const a = EA[e], b = EB[e];
        for (let w = 0; w < n; w++) if (w !== a && w !== b && thr(PX[a] - PX[w], PY[a] - PY[w], PX[b] - PX[w], PY[b] - PY[w])) { todo.add(w); todo.add(a); todo.add(b); }
      }
      if (!todo.size) return;
      let better = false;
      for (const v of [...todo].sort((p, q) => p - q)) {
        const cand = [];
        for (let dc = -reach; dc <= reach; dc++) for (let dr = -reach; dr <= reach; dr++) if (dc || dr) cand.push(col[v] + dc, row[v] + dr);
        if (tryCells(v, cand)) better = true;
      }
      if (!better) return;
    }
  }
  search(PASSES);
  repair(2, 3);

  // What is still stuck sits in a crowded core with no good free cell nearby. Make room: open an empty column or row
  // beside the blocking system and step it into the gap, when that removes lines through boxes overall.
  const blocked = () => {
    const list = [];
    for (let e = 0; e < m; e++) {
      const a = EA[e], b = EB[e], ax = PX[a], ay = PY[a], bx = PX[b], by = PY[b];
      const lox = Math.min(ax, bx) - hw, hix = Math.max(ax, bx) + hw, loy = Math.min(ay, by) - hh, hiy = Math.max(ay, by) + hh;
      for (let w = 0; w < n; w++) {
        const wx = PX[w], wy = PY[w];
        if (wx < lox || wx > hix || wy < loy || wy > hiy || w === a || w === b) continue;
        if (thr(ax - wx, ay - wy, bx - wx, by - wy)) list.push(w);
      }
    }
    return list;
  };
  const crossings = () => {
    let c = 0;
    for (let e = 0; e < m; e++) {
      const a = EA[e], b = EB[e], ax = PX[a], ay = PY[a], ux = PX[b] - ax, uy = PY[b] - ay;
      for (let g = e + 1; g < m; g++) {
        const p = EA[g], q = EB[g];
        if (p === a || p === b || q === a || q === b) continue;
        const cx = PX[p], cy = PY[p], dx = PX[q], dy = PY[q];
        if ((ux * (cy - ay) - uy * (cx - ax)) * (ux * (dy - ay) - uy * (dx - ax)) >= 0) continue;
        const wx = dx - cx, wy = dy - cy;
        if ((wx * (ay - cy) - wy * (ax - cx)) * (wx * (PY[b] - cy) - wy * (PX[b] - cx)) < 0) c++;
      }
    }
    return c;
  };
  const regrid = () => { grid.clear(); for (let i = 0; i < n; i++) put(i, col[i], row[i]); };
  const skip = new Set();
  for (let round = 0; round < 12; round++) {
    const stuck = blocked();
    const w = stuck.find(v => !skip.has(v));
    if (w === undefined) break;
    const score = () => blocked().length * K_THROUGH + crossings() * K_CROSS;
    const base = score(), c0 = Int32Array.from(col), r0 = Int32Array.from(row);
    let best = null, bestScore = base - K_THROUGH / 2;
    // [shift columns or rows, first index that shifts, where w ends up relative to its old cell]
    for (const [axis, from, stay] of [['c', col[w] + 1, 1], ['c', col[w], 0], ['r', row[w] + 1, 1], ['r', row[w], 0]]) {
      const arr = axis === 'c' ? col : row, target = (axis === 'c' ? c0[w] : r0[w]) + stay;
      for (let i = 0; i < n; i++) if (arr[i] >= from) arr[i]++;
      arr[w] = target;
      regrid();
      const sc = score();
      if (sc < bestScore) { bestScore = sc; best = [Int32Array.from(col), Int32Array.from(row)]; }
      col.set(c0); row.set(r0);
    }
    if (best) { col.set(best[0]); row.set(best[1]); } else skip.add(w);
    regrid();
  }
  repair(2, 3);

  // 4. drop empty rows and columns
  const squeeze = arr => { const used = [...new Set(arr)].sort((p, q) => p - q), to = new Map(used.map((v, i) => [v, i])); for (let i = 0; i < n; i++) arr[i] = to.get(arr[i]); return used.length; };
  const cols = squeeze(col), rows = squeeze(row);

  const x = new Float64Array(n), y = new Float64Array(n);
  for (let i = 0; i < n; i++) { x[i] = col[i] * cellW + cellW / 2; y[i] = row[i] * CELL_H + CELL_H / 2; }
  ghosts.forEach((g, k) => { g.x = x[ns + k]; g.y = y[ns + k]; delete g.rx; delete g.ry; });
  return { schematic: true, x, y, cellW, cellH: CELL_H, boxW, boxH: SBOX_H, ghosts, cols, rows, box: [0, 0, cols * cellW, rows * CELL_H] };
}

export const LAYOUTS = { schematic, poco };

