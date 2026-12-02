// Wormhole chain map: a tree rooted at one system, drawn as SVG.
// Wide screens: left-to-right tree. Narrow (phone, overlay panel): indented list of boxes.
const V = new URL(import.meta.url).search;
const { s } = await import('./map.js' + V);
const { classInfo, sigOf } = await import('./util.js' + V);

const clip = (t, n) => { t = String(t); return t.length > n ? t.slice(0, Math.max(1, n - 1)) + '…' : t; };

export function leftText(hours) {
  if (typeof hours !== 'number') return null;
  if (hours <= 0) return 'should be closed';
  if (hours < 1) return `≤ ${Math.max(1, Math.ceil(hours * 60))} min left`;
  return `≤ ${Math.ceil(hours)} h left`;
}
export const closing = hours => typeof hours === 'number' && hours < 4;

function nodeLines(nd) {
  const lines = [];
  const wh = nd.sec === 'wh' || /^c\d+$/i.test(String(nd.class || ''));
  const first = wh ? [nd.title, nd.effect].filter(Boolean).join(' · ') : [nd.region, nd.effect].filter(Boolean).join(' · ');
  if (first) lines.push(first);
  if (nd.statics && nd.statics.length) lines.push(nd.statics.join(' · '));
  if (nd.jumps_to) {
    const j = Object.entries(nd.jumps_to).filter(e => e[1] != null).map(e => `${e[0]} ${e[1]}j`);
    if (j.length) lines.push(j.join(' · '));
  }
  if (nd.pilots != null) lines.push(`${nd.pilots} in Local`);
  return lines;
}

// data: /v1/chain response. opts: {narrow, width (px available), sysHref(name), newTab}
export function chainMap(data, opts) {
  const byName = new Map();
  for (const nd of data.nodes || []) byName.set(String(nd.name), { ...nd, name: String(nd.name), kids: [], via: null });
  let root = [...byName.values()].find(nd => nd.name.toLowerCase() === String(data.system).toLowerCase()) || [...byName.values()].find(nd => nd.depth === 0);
  if (!root) { root = { name: String(data.system), kids: [], via: null }; byName.set(root.name, root); }
  const adj = new Map();
  const links = (data.links || []).filter(l => byName.has(String(l.a)) && byName.has(String(l.b)));
  for (const l of links) for (const [p, q] of [[l.a, l.b], [l.b, l.a]]) { if (!adj.has(String(p))) adj.set(String(p), []); adj.get(String(p)).push([String(q), l]); }
  const seen = new Set([root.name]), extra = [], used = new Set();
  let queue = [root];
  root.d = 0;
  while (queue.length) {
    const next = [];
    for (const nd of queue) for (const [other, l] of adj.get(nd.name) || []) {
      if (seen.has(other)) continue;
      seen.add(other); used.add(l);
      const kid = byName.get(other);
      kid.d = nd.d + 1; kid.via = l; nd.kids.push(kid); next.push(kid);
    }
    queue = next;
  }
  for (const l of links) if (!used.has(l)) extra.push(l);

  const narrow = !!opts.narrow, F = narrow ? 11 : 12, LH = F + 3;
  const width = Math.max(200, opts.width || 320);
  const all = [...seen].map(nm => byName.get(nm));
  const deep = all.reduce((t, nd) => Math.max(t, nd.d), 0);
  // boxes shrink a little before the tree has to scroll sideways
  const GAP = 172, IND = 12, BW = narrow ? 0 : Math.round(Math.min(184, Math.max(104, (width - 2 - deep * GAP) / (deep + 1))));
  for (const nd of all) {
    nd.lines = nodeLines(nd);
    // a second connection into a system already on the tree: a dashed line when wide, a text line when narrow
    if (narrow) for (const l of extra) if (l.a === nd.name || l.b === nd.name) nd.lines.push(`also \u2194 ${l.a === nd.name ? l.b : l.a}${l.code ? ' (' + l.code + ')' : ''}`);
    nd.w = narrow ? width - 1 - nd.d * IND : BW;
    nd.h = LH + 7 + nd.lines.length * LH;
  }
  let Wd, Ht;
  if (narrow) {
    let yy = 0.5;
    (function walk(nd) {
      if (nd.via) yy += LH; // a row for the link label
      nd.x = 0.5 + nd.d * IND; nd.y = yy; yy += nd.h + 4;
      nd.kids.forEach(walk);
    })(root);
    Wd = width; Ht = yy;
  } else {
    const span = nd => (nd.span = Math.max(nd.h, nd.kids.reduce((t, k) => t + span(k), 0) + 10 * Math.max(0, nd.kids.length - 1)));
    span(root);
    let maxD = 0;
    (function put(nd, top) {
      maxD = Math.max(maxD, nd.d);
      nd.x = 0.5 + nd.d * (BW + GAP); nd.y = top + (nd.span - nd.h) / 2;
      let t = top + (nd.span - (nd.kids.reduce((a, k) => a + k.span, 0) + 10 * Math.max(0, nd.kids.length - 1))) / 2;
      for (const k of nd.kids) { put(k, t); t += k.span + 10; }
    })(root, 0.5);
    Wd = (maxD + 1) * BW + maxD * GAP + 1; Ht = root.span + 1;
  }

  const f = t => t.toFixed(1);
  const svg = s('svg', { class: 'chain', viewBox: `0 0 ${f(Wd)} ${f(Ht)}`, width: f(Wd), height: f(Ht), role: 'img', 'aria-label': `Wormhole chain from ${root.name}`, 'font-size': F });
  const gL = s('g', { class: 'links' }), gB = s('g', {});
  const label = l => [l.code || 'type unknown', l.size].filter(Boolean).join(' · ');
  if (!narrow) for (const l of extra) {
    const p = byName.get(String(l.a)), q = byName.get(String(l.b));
    gL.append(s('line', { class: 'extra', x1: f(p.x + p.w / 2), y1: f(p.y + p.h / 2), x2: f(q.x + q.w / 2), y2: f(q.y + q.h / 2) },
      s('title', {}, `${l.a} ↔ ${l.b}: ${label(l)}`)));
  }
  for (const nd of all) {
    if (nd.via) {
      const par = all.find(p => p.kids.includes(nd)), l = nd.via, left = leftText(l.hours_left_at_most);
      const cy = nd.y + nd.h / 2;
      // signature id of this hole on each side: what a pilot sees on the scanner in the parent / in this system
      const pSig = sigOf(l, par.name), cSig = sigOf(l, nd.name);
      const short = id => (id ? String(id).slice(0, 3) : '\u00b7\u00b7\u00b7');
      // what the hole's info window said: end of life and critical mass are the two warnings
      const crit = l.mass === 'critical', half = l.mass === 'reduced';
      const marks = t => { if (l.eol) t.append(s('tspan', { class: 'warn' }, 'EOL'), ' '); if (crit) t.append(s('tspan', { class: 'warn crit' }, 'CRIT'), ' '); else if (half) t.append(s('tspan', {}, '\u00bd mass'), ' \u00b7 '); };
      const lineClass = [l.eol ? 'eol' : '', crit ? 'crit' : ''].join(' ').trim() || null;
      const infoTitle = [l.eol ? 'end of life' : '', crit ? 'mass critical' : half ? 'mass reduced (under half)' : l.mass === 'stable' ? 'mass stable' : '', l.leads_to && l.leads_to.text ? `seen from ${l.leads_to.from}: leads to ${l.leads_to.text}` : ''].filter(Boolean).join(', ');
      const sigTitle = [infoTitle, pSig && `${pSig} in ${par.name}`, cSig && `${cSig} in ${nd.name}`].filter(Boolean).join(', ');
      if (narrow) {
        const px = par.x + 5;
        gL.append(s('path', { class: lineClass, d: `M${f(px)} ${f(par.y + par.h)} V${f(nd.y - LH / 2 + 1)}` }));
        const t = s('text', { class: 'lk', x: f(px + 6), y: f(nd.y - 4) });
        if (sigTitle) t.append(s('title', {}, sigTitle));
        if (pSig || cSig) t.append(s('tspan', { class: 'sig' }, `${short(pSig)}\u2192${short(cSig)}`), ' ');
        marks(t);
        t.append(label(l));
        if (left) t.append(' · ', s('tspan', { class: closing(l.hours_left_at_most) ? 'amber' : null }, left));
        gL.append(t);
      } else {
        const x1 = par.x + par.w, y1 = par.y + par.h / 2, x2 = nd.x, xm = x2 - 146;
        gL.append(s('path', { class: lineClass, d: `M${f(x1)} ${f(y1)} C${f(x1 + 20)} ${f(y1)} ${f(xm - 20)} ${f(cy)} ${f(xm)} ${f(cy)} H${f(x2)}` }));
        const mid = s('text', { class: 'lk', x: f(x2 - 6), y: f(cy - 4), 'text-anchor': 'end' });
        if (sigTitle) mid.append(s('title', {}, sigTitle));
        mid.append(clip(label(l), 15));
        gL.append(mid);
        // time left under the line at the near end; signature ids at the two ends (the parent's above, the child's below)
        // under the line: time left, then the warnings
        const low = s('text', { class: 'lk', x: f(xm + 3), y: f(cy + F) });
        if (sigTitle) low.append(s('title', {}, sigTitle));
        if (left) low.append(s('tspan', { class: closing(l.hours_left_at_most) ? 'amber' : null }, left), ' ');
        if (l.eol) low.append(s('tspan', { class: 'warn' }, 'EOL'), ' ');
        if (crit) low.append(s('tspan', { class: 'warn crit' }, 'CRIT')); else if (half) low.append('\u00bd mass');
        if (low.childNodes.length > (sigTitle ? 1 : 0)) gL.append(low);
        if (pSig) gL.append(s('text', { class: 'lk sig', x: f(xm + 3), y: f(cy - 4) }, s('title', {}, sigTitle), short(pSig)));
        if (cSig) gL.append(s('text', { class: 'lk sig', x: f(x2 - 5), y: f(cy + F), 'text-anchor': 'end' }, s('title', {}, sigTitle), short(cSig)));
      }
    }
    const ci = classInfo(nd.class, nd.security, nd.sec);
    const chars = Math.floor((nd.w - 14) / (F * 0.56));
    const hub = /^(thera|turnur)$/i.test(String(nd.class || '')) || /^(thera|turnur)$/i.test(nd.name); // EVE-Scout's hubs get their own tint
    const g = s('g', { class: (nd === root ? 'box root' : 'box') + (hub ? ' hub' : '') },
      s('title', {}, [nd.name, ci.title, ...nd.lines].filter(Boolean).join(' · ')),
      s('rect', { x: f(nd.x), y: f(nd.y), width: f(nd.w), height: f(nd.h), rx: 2 }),
      s('rect', { x: f(nd.x), y: f(nd.y), width: 3, height: f(nd.h), fill: ci.color, stroke: 'none' }),
      s('text', { class: 'nm', x: f(nd.x + 9), y: f(nd.y + LH + 1) }, clip(nd.name, chars - ci.label.length - 1)),
      s('text', { x: f(nd.x + nd.w - 6), y: f(nd.y + LH + 1), 'text-anchor': 'end', fill: ci.color, 'font-weight': 600 }, ci.label));
    nd.lines.forEach((line, i) => g.append(s('text', { class: 'ln', x: f(nd.x + 9), y: f(nd.y + LH + 1 + (i + 1) * LH) }, clip(line, chars))));
    const a = s('a', { href: opts.sysHref(nd.name) }, g);
    if (opts.newTab) a.setAttribute('target', '_blank'); else a.setAttribute('data-nav', '');
    gB.append(a);
  }
  svg.append(gL, gB);
  return svg;
}
