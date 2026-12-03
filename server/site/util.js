// Small helpers: DOM building (text only, never innerHTML), time, security colours, links, tables.

export function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  if (attrs) for (const k in attrs) {
    const v = attrs[k];
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style') el.style.cssText = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid);
  return el;
}

export const PART = new URLSearchParams(location.search).has('part');

const SEC = ['#F00000', '#D73000', '#F04800', '#F06000', '#D77700', '#EFEF00', '#8FEF2F', '#00F000', '#00EF47', '#48F0C0', '#2FEFEF'];
function secStep(v, cls) {
  if (v <= 0) return cls === 'low' || cls === 'high' ? 1 : 0; // a server-rounded 0.0 that is really low-sec
  return Math.min(10, Math.max(1, Math.round(v * 10))); // the game shows 0.01-0.04 as 0.1
}
export function secColor(security, cls) {
  if (cls === 'wh') return '#9a8fc0';
  if (typeof security !== 'number') return cls === 'high' ? SEC[7] : cls === 'low' ? SEC[3] : cls === 'null' ? SEC[0] : '#8a94a1';
  return SEC[secStep(security, cls)];
}
export function secText(security, cls) {
  if (cls === 'wh') return 'W-space';
  if (typeof security !== 'number') return cls ? ({ high: 'high', low: 'low', null: 'null' }[cls] || String(cls)) : '?';
  return security <= 0 && secStep(security, cls) === 0 ? security.toFixed(1).replace('-0.0', '0.0') : (secStep(security, cls) / 10).toFixed(1);
}
export function secEl(security, cls, extra) {
  return h('span', { class: 'sec' + (extra ? ' ' + extra : ''), style: `color:${secColor(security, cls)}` }, secText(security, cls));
}

// Wormhole class / kind of space -> short label and colour. c1..c6 run cool to hot; known space uses the security scale.
const WHC = { c1: '#4fb0e0', c2: '#4fd0c0', c3: '#b9d86a', c4: '#e0c050', c5: '#e08a40', c6: '#e05050' };
export function classInfo(cls, security, sec) {
  const c = String(cls || sec || '').toLowerCase();
  const m = /^c(\d+)$/.exec(c);
  if (m) return { label: 'C' + m[1], color: WHC[c] || '#9a8fc0', title: 'Class ' + m[1] };
  const k = { hs: 'high', high: 'high', ls: 'low', low: 'low', ns: 'null', null: 'null' }[c];
  if (k) return { label: typeof security === 'number' ? secText(security, k) : { high: 'HS', low: 'LS', null: 'NS' }[k], color: secColor(security, k), title: { high: 'High-sec', low: 'Low-sec', null: 'Null-sec' }[k] };
  if (!c || c === 'wh') return { label: c ? 'WH' : '?', color: '#9a8fc0', title: '' };
  return { label: c[0].toUpperCase() + c.slice(1), color: '#8a94a1', title: '' };
}

// Scanner signature id of a wormhole connection as seen from inside `system` (link.sigs is keyed by system name).
export function sigOf(link, system) {
  const m = link && link.sigs;
  if (!m || system == null) return null;
  const k = String(system).toLowerCase();
  for (const n in m) if (n.toLowerCase() === k && m[n]) return String(m[n]);
  return null;
}

const pad = n => String(n).padStart(2, '0');
export function eveTime(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return String(iso);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())} EVE time (UTC)`;
}
export function rel(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return '-';
  let sec = (Date.now() - d.getTime()) / 1000;
  const fut = sec < -30;
  sec = Math.abs(sec);
  let t;
  if (sec < 60) return 'just now';
  if (sec < 3600) t = `${Math.floor(sec / 60)} min`;
  else if (sec < 48 * 3600) t = `${Math.floor(sec / 3600)} h`;
  else t = `${Math.floor(sec / 86400)} d`;
  return fut ? `in ${t}` : `${t} ago`;
}
export function timeEl(iso) {
  if (!iso) return h('span', { class: 'dim' }, '-');
  return h('time', { datetime: iso, title: eveTime(iso) }, rel(iso));
}
export const fmt = n => (typeof n === 'number' ? n.toLocaleString('en-US') : '-');
// Where a row came from: EVE-Scout's own feed, or how many players' programs agree on it.
export function reportsEl(row) {
  if (row && row.source === 'EVE-Scout') return h('span', { class: 'small', title: 'From EVE-Scout\u2019s public list of Thera and Turnur connections' }, 'EVE-Scout');
  return agreeEl(row ? row.agree : 1);
}
export function agreeEl(n) {
  return h('span', { class: 'small', title: 'How many different players’ clients reported this value' }, `${n ?? 1} agree`);
}

export const href = {
  system: n => '/?system=' + encodeURIComponent(n),
  region: n => '/?region=' + encodeURIComponent(n),
  owner: n => '/?owner=' + encodeURIComponent(n),
  chain: n => '/?chain=' + encodeURIComponent(n),
  wormholes: () => '/?wormholes',
  about: () => '/?about',
  regions: () => '/?regions',
  changes: () => '/?changes',
  get: () => '/?get',
  hud: () => '/?hud',
  privacy: () => '/?privacy',
  scanned: from => '/?scanned' + (from ? '&from=' + encodeURIComponent(from) : ''),
  thera: (from, to) => '/?thera' + (from ? '&from=' + encodeURIComponent(from) : '') + (to ? '&to=' + encodeURIComponent(to) : ''),
};
// In the browser links are handled in-page; in an overlay part they open the full site in a new window.
export function a(url, ...kids) {
  return h('a', PART ? { href: url, target: '_blank', rel: 'noopener' } : { href: url, 'data-nav': true }, ...kids);
}
export const sysLink = n => a(href.system(n), n);
export const regLink = n => a(href.region(n), n);
export const ownLink = n => a(href.owner(n), n);

// Sortable table. cols: [{label, num, val(row) -> sort value, cell(row) -> node|string}]
const sortState = new Map();
export function table(id, cols, rows) {
  const tbody = h('tbody');
  const ths = cols.map((c, i) => h('th', { class: c.num ? 'num' : null, 'data-sort': c.val ? i : null, title: c.title }, c.label));
  const draw = () => {
    const st = sortState.get(id);
    let list = rows;
    ths.forEach(th => th.removeAttribute('aria-sort'));
    if (st && cols[st.i] && cols[st.i].val) {
      const val = cols[st.i].val;
      list = rows.map((r, i) => [val(r), i, r]).sort((p, q) => {
        const x = p[0], y = q[0];
        if (x == null && y == null) return p[1] - q[1];
        if (x == null) return 1; // unknowns always last
        if (y == null) return -1;
        const c = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'en', { numeric: true });
        return (c || p[1] - q[1]) * (c ? st.dir : 1);
      }).map(t => t[2]);
      ths[st.i].setAttribute('aria-sort', st.dir > 0 ? 'ascending' : 'descending');
    }
    tbody.replaceChildren(...list.map(r => h('tr', null, cols.map(c => {
      const v = c.cell(r);
      return h('td', { class: [c.num ? 'num' : '', c.wrap ? 'wrap' : '', v == null ? 'nil' : ''].join(' ').trim() || null, 'data-label': c.label || null, title: PART && typeof v === 'string' ? v : null }, v == null ? h('span', { class: 'dim' }, '-') : v);
    }))));
  };
  ths.forEach((th, i) => {
    if (!cols[i].val) return;
    th.addEventListener('click', () => {
      const st = sortState.get(id);
      sortState.set(id, st && st.i === i ? { i, dir: -st.dir } : { i, dir: cols[i].num ? -1 : 1 });
      draw();
    });
  });
  draw();
  return h('div', { class: 'tw' }, h('table', null, h('thead', null, h('tr', null, ths)), tbody));
}

export function section(title, ...kids) {
  return h('section', null, title ? h('h2', null, title) : null, ...kids);
}
export const empty = text => h('p', { class: 'empty' }, text);
