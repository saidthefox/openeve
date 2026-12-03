// Flat schematic drawing of a region ("transit map"): one box per system on the grid from layout.js `schematic`.
// Plain shapes only. Called by map.js, which owns the viewBox, zoom and pan.
const V = new URL(import.meta.url).search;
const { secColor, secText, fmt } = await import('./util.js' + V);

export function drawSchematic({ svg, s, systems, edges, L, fi, metric, link, opts }) {
  const { x, y, boxW: BW, boxH: BH, cellW, cellH, ghosts } = L;
  const ns = systems.length, f = t => t.toFixed(1);
  let max = 0;
  if (metric) { for (const sy of systems) max = Math.max(max, sy[metric.key] || 0); max = Math.max(max, metric.floor); }

  // constellations: a tinted backdrop behind their cells, the name at the top-left one
  const cons = new Map();
  systems.forEach((sy, i) => { const c = String(sy.constellation || ''); if (!c) return; if (!cons.has(c)) cons.set(c, []); cons.get(c).push(i); });
  const gC = s('g', { class: 'cons' }), gCT = s('g', { class: 'conlab', 'font-size': 7.5 });
  let ci = 0;
  for (const [name, list] of cons) {
    const hue = Math.round((ci++ * 137.5) % 360);
    const g = s('g', { fill: `hsl(${hue} 45% 55%)`, opacity: 0.15 });
    for (const i of list) g.append(s('rect', { x: f(x[i] - cellW / 2 - 1), y: f(y[i] - cellH / 2 - 1), width: cellW + 2, height: cellH + 2, rx: 9 }));
    gC.append(g);
    const top = list.reduce((p, q) => (y[q] < y[p] - 0.5 || (Math.abs(y[q] - y[p]) < 0.5 && x[q] < x[p]) ? q : p));
    gCT.append(s('text', { x: f(x[top] - cellW / 2 + 6), y: f(y[top] - cellH / 2 + 8), fill: `hsl(${hue} 40% 72%)` }, name.toUpperCase()));
  }

  const gE = s('g', { class: 'gates' });
  for (const [a, b] of edges) {
    const inter = String(systems[a].constellation) !== String(systems[b].constellation);
    gE.append(s('line', { class: inter ? 'inter' : null, x1: f(x[a]), y1: f(y[a]), x2: f(x[b]), y2: f(y[b]) }));
  }
  ghosts.forEach(g => { for (const a of g.from) gE.append(s('line', { class: 'out', x1: f(x[a]), y1: f(y[a]), x2: f(g.x), y2: f(g.y) })); });

  const gN = s('g', { class: 'boxes', 'text-anchor': 'middle' });
  const fit = (text, size, room) => Math.min(size, room / (Math.max(1, text.length) * 0.585));
  ghosts.forEach(g => {
    gN.append(link(opts.regionHref(g.region), null, s('g', { class: 'ghostbox' },
      s('title', {}, `Gate to ${g.name}, ${g.region}`),
      s('rect', { x: f(g.x - BW / 2), y: f(g.y - BH / 2), width: BW, height: BH, rx: 4 }),
      s('text', { class: 'gn', x: f(g.x), y: f(g.y - 2.5), 'font-size': f(fit(g.name, 10, BW - 8)) }, g.name),
      s('text', { class: 'gr', x: f(g.x), y: f(g.y + 9.5), 'font-size': f(fit(g.region, 8, BW - 8)) }, g.region))));
  });
  systems.forEach((sy, i) => {
    const col = secColor(sy.security, sy.sec), X = x[i], Y = y[i], left = X - BW / 2, top = Y - BH / 2, name = String(sy.name);
    const bits = [`${name} ${secText(sy.security, sy.sec)}`];
    if (sy.constellation) bits.push(sy.constellation);
    if (sy.sov) bits.push(sy.sov);
    if (sy.pilots != null) bits.push(`${sy.pilots} pilots in Local`);
    if (sy.jumps != null) bits.push(`last hour: ${sy.jumps} jumps, ${sy.ship_kills || 0} ship kills, ${sy.npc_kills || 0} NPC kills`);
    if (sy.offices) bits.push(`${sy.skyhooks ? (sy.offices > sy.skyhooks ? `${sy.offices - sy.skyhooks} customs offices and ` : '') + `${sy.skyhooks} skyhooks` : `${sy.offices} customs offices`} on record`);
    else if (sy.checked) bits.push('looked at, no customs offices or skyhooks seen');
    if (sy.structures) bits.push(`structures on record: ${Object.entries(sy.types || {}).map(([t, n]) => `${n} ${t}`).join(', ') || sy.structures}`);
    if (sy.capitals && Object.keys(sy.capitals).length) bits.push(`CAPITAL ON GRID (last 15 min): ${Object.entries(sy.capitals).map(([t, n]) => (n > 1 ? `${n} ${t}` : t)).join(', ')}`);
    if (sy.free && Object.keys(sy.free).length) bits.push(`freeports: ${Object.entries(sy.free).map(([t, n]) => `${n} ${t}`).join(', ')}`);
    const g = s('g', { class: i === fi ? 'sysbox on' : 'sysbox' }, s('title', {}, bits.join(' · ')));
    if (i === fi) g.append(s('rect', { class: 'focus', x: f(left - 4), y: f(top - 4), width: BW + 8, height: BH + 8, rx: 7, 'stroke-width': 2 }));
    g.append(s('rect', { class: 'box', x: f(left), y: f(top), width: BW, height: BH, rx: 4, stroke: col }));
    const mv = metric ? sy[metric.key] : null;
    if (mv > 0) g.append(s('rect', { class: 'bar', x: f(left + 1.5), y: f(top + BH - 5), width: f((BW - 3) * Math.sqrt(mv / max)), height: 3.5, rx: 1.5, fill: col }));
    g.append(s('text', { class: 'name', x: f(X), y: f(Y - 2.5), 'font-size': f(fit(name, 10.5, BW - 8)) }, name));
    if (sy.offices) g.append(s('rect', { class: 'poco', x: f(left + 4.5), y: f(Y + 4), width: 5.5, height: 5.5 }));
    else if (sy.checked) g.append(s('rect', { class: 'poco none', x: f(left + 5), y: f(Y + 4.5), width: 4.5, height: 4.5 }));
    g.append(s('text', { class: 'secn', x: f(left + 13.5), y: f(Y + 10), 'text-anchor': 'start', 'font-size': 9, fill: col }, secText(sy.security, sy.sec)));
    if (mv != null) g.append(s('text', { class: mv ? 'val' : 'val zero', x: f(left + BW - 5), y: f(Y + 10), 'text-anchor': 'end', 'font-size': 9 }, fmt(mv)));
    if (sy.pilots != null) {
      const t = String(sy.pilots), w = t.length * 6.2 + 8;
      g.append(s('rect', { class: 'pill', x: f(left + BW - w + 5), y: f(top - 7), width: f(w), height: 12, rx: 6 }));
      g.append(s('text', { class: 'pilln', x: f(left + BW - w / 2 + 5), y: f(top + 2.6), 'font-size': 10 }, t));
    }
    gN.append(link(opts.sysHref(name), i, g));
  });
  svg.classList.add('sch');
  svg.replaceChildren(gC, gCT, gE, gN);
}
