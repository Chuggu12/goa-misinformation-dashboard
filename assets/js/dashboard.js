/* Goa misinformation watch.
   Reads the dataset (data/goa_misinformation.csv) plus the optional map and photo data, then draws
   the counts, charts, map, list and detail view. Every filter lives in the URL hash, so any view
   can be shared as a link. window.GoaDash lets quiz.js reuse the parser and open the detail view. */
(() => {
  'use strict';

  const CSV_URL = 'data/goa_misinformation.csv';
  const PLACES_URL = 'data/places.json';
  const PHOTOS_URL = 'data/photos.json';
  const SPRITE = 'assets/img/icons.svg';
  // Lookups keyed by data values have no prototype, so a value such as "constructor" finds nothing.
  const dict = o => Object.assign(Object.create(null), o);
  const KIND = dict({'fact-check':'Fact-check','enforcement':'Police and courts','official-response':'Official response','incident':'Incident','policy-legal':'Policy and law','data':'Data'});
  const THEME = dict({'fake-govt-notice':'Fake government notices','deepfake-ai':'AI and deepfakes','scams-fraud':'Scams and fraud','politics-elections':'Politics and elections','communal-social':'Communal and social','tourism':'Tourism','health':'Health','disaster-weather':'Disaster and weather','environment':'Environment','crime-safety':'Crime and safety','governance-law':'Governance and law','other':'Other'});
  const MON = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const MONTH_FULL = ['January','February','March','April','May','June','July','August','September','October','November','December'];
  const RULE_KINDS = ['policy-legal','data'];
  const PLAT = [['whatsapp','WhatsApp'],['facebook','Facebook'],['instagram','Instagram'],['youtube','YouTube'],['telegram','Telegram'],['twitter','X'],['news','News media'],['phone','Phone calls'],['multiple','Several platforms']];
  const NONE = 'none'; // place filter value for statewide items, which name no single place
  const BLANK = {q:'', kind:'', ai:false, theme:'', period:'', month:'', place:'', platform:'', sort:'new'};
  const st = Object.assign({}, BLANK);
  const reduceMotion = !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);

  let all = [], feed = [], rules = [], view = [], months = [], since = '', ready = false;
  let geo = null, photos = null, placeKeys = [], vbW = 432, labelBoxes = [];
  const gaz = new Map();        // slug of a place's key, name or alias -> its key in places.json
  const rawPlace = dict({});    // key -> name as typed in the CSV, for places the map doesn't know
  let openId = '', opener = null, counted = false;
  let resolveReady;
  const readyP = new Promise(r => { resolveReady = r; });

  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const safeUrl = u => { u = String(u == null ? '' : u).trim(); return /^https?:\/\/\S/i.test(u) ? esc(u) : ''; };
  const icon = (id, cls) => '<svg class="ic' + (cls ? ' ' + esc(cls) : '') + '" aria-hidden="true" focusable="false"><use href="' + SPRITE + '#' + esc(id) + '"></use></svg>';
  const pad = n => String(n).padStart(2, '0');
  const fmt = d => { const p = String(d).split('-'); return (p[2] ? (+p[2]) + ' ' : '') + MON[(+p[1] || 1) - 1] + ' ' + p[0]; };
  const fmtLong = d => { const p = String(d).split('-'); return (p[2] ? (+p[2]) + ' ' : '') + MONTH_FULL[(+p[1] || 1) - 1] + ' ' + p[0]; };
  const plural = (n, w) => n + ' ' + w + (n === 1 ? '' : 's');
  const f1 = n => (Math.round(n * 10) / 10).toString();
  const slug = s => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
  const isNA = v => !String(v || '').trim() || /^(n\/?a|unknown|none)$/i.test(String(v).trim());
  const themeIcon = t => 'i-' + (THEME[t] ? t : 'other');
  const countBy = (arr, key) => arr.reduce((o, x) => { const k = key(x); if (k) o[k] = (o[k] || 0) + 1; return o; }, dict({}));
  const isAI = x => x.theme === 'deepfake-ai' || /ai-generated|deepfake/i.test(x.verdict + ' ' + x.title);
  const extLink = (u, text, cls) => '<a' + (cls ? ' class="' + cls + '"' : '') + ' href="' + u + '" target="_blank" rel="noopener">' + text + icon('i-external') + '<span class="sr"> (opens in a new tab)</span></a>';
  const hostOf = u => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return ''; } };
  // A row with a link but no outlet name still gets a readable link: the site's address.
  const srcName = x => x.source_name || hostOf(x.source_url) || 'source not named';
  const themeTag = x => x.theme ? '<span>' + esc(THEME[x.theme] || x.theme) + '</span>' : '';
  const isObj = v => !!v && typeof v === 'object' && !Array.isArray(v);
  const num = v => typeof v === 'number' && isFinite(v);

  // Minimal CSV reader: quoted fields, doubled quotes, commas and line breaks inside quotes.
  function parseCSV(t) {
    t = String(t == null ? '' : t).replace(/^﻿/, '');
    const rows = []; let row = [], f = '', q = false;
    for (let i = 0; i < t.length; i++) {
      const c = t[i];
      if (q) {
        if (c === '"') { if (t[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += c;
      } else if (c === '"') q = true;
      else if (c === ',') { row.push(f); f = ''; }
      else if (c === '\n' || c === '\r') {
        if (c === '\r' && t[i + 1] === '\n') i++;
        row.push(f); f = ''; rows.push(row); row = [];
      } else f += c;
    }
    if (f !== '' || row.length) { row.push(f); rows.push(row); }
    // Blank lines are skipped before the header too, so a file that starts with one still reads.
    const kept = rows.filter(r => r.some(v => v.trim() !== ''));
    const head = (kept.shift() || []).map(h => h.trim());
    return kept.map(r => Object.fromEntries(head.map((h, i) => [h, (r[i] || '').trim()])));
  }

  // Accept YYYY-MM-DD, YYYY-MM (also with / or . and one-digit parts), or DD-MM-YYYY / DD/MM/YYYY
  // (what Excel often saves in India).
  function normDate(d) {
    d = String(d || '').trim();
    let m = d.match(/^(\d{4})[-/.](\d{1,2})(?:[-/.](\d{1,2}))?$/), y, mo, da;
    if (m) [, y, mo, da] = m;
    else if ((m = d.match(/^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/))) [, da, mo, y] = m;
    else return '';
    // Out-of-range parts (a US-style 12/15/2026, or 31 February) are rejected, not misread.
    if (+mo < 1 || +mo > 12 || (da !== undefined && (+da < 1 || +da > new Date(+y, +mo, 0).getDate()))) return '';
    return y + '-' + pad(mo) + (da !== undefined ? '-' + pad(da) : '');
  }

  // Short stable id (FNV-1a of the source link), so a link to one development keeps working.
  const hashId = s => { let h = 0x811c9dc5; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); } return (h >>> 0).toString(36); };

  const platformsOf = p => {
    const s = String(p || '').toLowerCase();
    const out = PLAT.filter(([k]) => s.includes(k)).map(([, v]) => v);
    if (/(^|[^a-z])x([^a-z]|$)/.test(s) && !out.includes('X')) out.push('X');
    return out;
  };

  const placeKeyOf = name => { const s = slug(name); return s ? (gaz.get(s) || s) : ''; };
  const placeName = k => k === NONE ? 'Statewide or no single place' : (geo && geo.places[k] && geo.places[k].name) || rawPlace[k] || k;
  const photoOf = k => (photos && photos.places[k]) || null;

  // Search hits are wrapped in <mark>; the text around them is escaped piece by piece.
  function hl(text, q) {
    text = String(text || '');
    const lower = text.toLowerCase();
    if (!q || lower.length !== text.length) return esc(text);
    let out = '', i = 0, j;
    while ((j = lower.indexOf(q, i)) !== -1) { out += esc(text.slice(i, j)) + '<mark>' + esc(text.slice(j, j + q.length)) + '</mark>'; i = j + q.length; }
    return out + esc(text.slice(i));
  }

  // A month-only date (YYYY-MM) counts as recent when its month is the cut-off month or later.
  const isRecent = d => d >= since.slice(0, d.length);
  const inPeriod = d => !st.period || (st.period === '6m' ? isRecent(d) : d.startsWith(st.period));
  // `skip` leaves one filter out, so a chart can show the counts it would switch between.
  const match = (x, skip) => {
    const q = st.q.trim().toLowerCase();
    return (skip === 'kind' || ((!st.kind || x.kind === st.kind) && (!st.ai || isAI(x))))
      && (skip === 'theme' || !st.theme || x.theme === st.theme)
      && (skip === 'month' || !st.month || x.date.startsWith(st.month))
      && (skip === 'place' || !st.place || (st.place === NONE ? !x.place : x.place === st.place))
      && (skip === 'platform' || !st.platform || x.plats.includes(st.platform))
      && inPeriod(x.date)
      && (!q || x.hay.includes(q));
  };

  const verdictTag = x => x.verdict && !isNA(x.verdict) ? '<span class="verdict">' + esc(x.verdict) + '</span>' : '';

  /* ---------- Headline counts ---------- */

  const KPIS = [
    ['all', 'Developments tracked', () => true],
    ['fact-check', 'False or misleading claims debunked', x => x.kind === 'fact-check'],
    ['official-response', 'Official clarifications and advisories', x => x.kind === 'official-response'],
    ['enforcement', 'Police and court actions', x => x.kind === 'enforcement'],
    ['ai', 'Involving AI or deepfakes', isAI]
  ];

  function renderKpis() {
    const base = feed.filter(x => match(x, 'kind'));
    const recent = base.filter(x => isRecent(x.date));
    // Numbers count up from 0 on the first render, unless the reader prefers less motion.
    const anim = !counted && !reduceMotion && !!window.requestAnimationFrame;
    $('kpis').innerHTML = KPIS.map(([id, label, f]) => {
      const n = base.filter(f).length, r = recent.filter(f).length;
      // "Developments tracked" shows everything again; the others switch a filter on and off.
      const pressed = id === 'all' ? '' : ' aria-pressed="' + (id === 'ai' ? st.ai : st.kind === id) + '"';
      return '<li><button type="button" class="kpi" data-k="' + id + '"' + pressed + ' aria-describedby="kpi-hint"><b data-v="' + n + '">' + (anim ? 0 : n) + '</b><span>' + esc(label) + '</span><small>' + r + ' since ' + fmtLong(since) + '</small></button></li>';
    }).join('');
    if (!counted) { counted = true; if (anim) countUp(); }
  }

  function countUp() {
    const els = [...$('kpis').querySelectorAll('b[data-v]')];
    const t0 = performance.now(), dur = 700;
    const step = t => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      els.forEach(el => { if (el.isConnected) el.textContent = Math.round(+el.dataset.v * e); });
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  /* ---------- Charts ---------- */

  function renderMonths() {
    const c = countBy(feed.filter(x => match(x, 'month')), x => x.date.slice(0, 7));
    const max = Math.max(1, ...Object.values(c));
    $('months').innerHTML = months.map(k => {
      const v = c[k] || 0;
      return '<button type="button" class="col" data-m="' + k + '" aria-pressed="' + (st.month === k) + '" aria-label="' + fmtLong(k) + ': ' + plural(v, 'development') + '"><i style="height:' + (v / max * 100).toFixed(1) + '%"></i><span class="tip" aria-hidden="true">' + fmt(k) + ' · ' + v + '</span></button>';
    }).join('');
    const step = [3, 6, 12, 24, 60].find(s => months.length / s <= 5) || 120;
    // Only label a month that has a full step of columns after it, so no label runs past the right edge.
    $('axis').innerHTML = months.map((k, i) => '<span>' + (i % step === 0 && months.length - i >= step ? fmt(k) : '') + '</span>').join('');
  }

  function barRows(counts, label, attr, sel, ico) {
    if (sel && !(sel in counts)) counts[sel] = 0; // keep a selected bar visible so it can be switched off
    const entries = Object.entries(counts).sort((a, b) => b[1] - a[1] || label(a[0]).localeCompare(label(b[0])));
    if (!entries.length) return '<p class="sub">Nothing matches these filters.</p>';
    const max = Math.max(1, ...entries.map(e => e[1]));
    return entries.map(([k, v]) => {
      const lab = esc(label(k));
      return '<button type="button" class="row" data-' + attr + '="' + esc(k) + '" aria-pressed="' + (sel === k) + '" aria-label="' + lab + ': ' + plural(v, 'development') + '">'
        + '<span class="lab">' + (ico ? icon(ico(k)) : '') + '<span>' + lab + '</span></span>'
        + '<span class="tr"><span class="f" style="width:' + (v / max * 100).toFixed(1) + '%"></span></span><span class="v">' + v + '</span></button>';
    }).join('');
  }

  function renderThemes() {
    const c = countBy(feed.filter(x => match(x, 'theme')), x => x.theme);
    $('themes').innerHTML = barRows(c, k => THEME[k] || k, 't', st.theme, themeIcon);
  }

  function renderPlatforms() {
    const c = {};
    feed.filter(x => match(x, 'platform')).forEach(x => x.plats.forEach(p => { c[p] = (c[p] || 0) + 1; }));
    $('platforms').innerHTML = barRows(c, k => k, 'p', st.platform);
  }

  /* ---------- Map and place tiles ---------- */

  const proj = p => { const P = geo.projection; return [P.pad + (p.lon - P.lonMin) * P.kx, P.pad + (P.latMax - p.lat) * P.ky]; };

  function drawMapBase() {
    const vb = geo.viewBox;
    vbW = +vb[2] || 432;
    $('goamap').setAttribute('viewBox', vb.join(' '));
    $('land').innerHTML = (geo.districts || []).map(d => '<path d="' + esc(d.path) + '"/>').join('');
    // District lines and names are left out: Goa has had three districts since December 2025.
    const labels = (geo.labels || []).filter(l => l.kind === 'sea' || l.kind === 'river');
    $('maplabels').innerHTML = labels.map(l => '<text class="' + l.kind + '" x="' + f1(l.x) + '" y="' + f1(l.y) + '" text-anchor="middle" dominant-baseline="central">' + esc(l.text) + '</text>').join('');
    // Rough boxes for these labels, so pin names and town names keep clear of them.
    labelBoxes = labels.map(l => { const w = String(l.text).length * (l.kind === 'sea' ? 8.5 : 7) + 4; return {x: l.x - w / 2, y: l.y - 9, w, h: 18}; });
  }

  function drawPins(c) {
    if (!geo) return;
    const keys = Object.keys(c).filter(k => k !== NONE && geo.places[k] && c[k] > 0);
    if (st.place && st.place !== NONE && geo.places[st.place] && !keys.includes(st.place)) keys.push(st.place);
    const pins = keys.map(k => { const [x, y] = proj(geo.places[k]); const n = c[k] || 0; return {k, x, y, n, r: 9 + 5 * Math.sqrt(Math.max(n, 1)), name: placeName(k)}; })
      .sort((a, b) => b.n - a.n);
    const boxes = pins.map(p => ({x: p.x - p.r, y: p.y - p.r, w: 2 * p.r, h: 2 * p.r})).concat(labelBoxes);
    const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
    // Names go over the sea for coastal pins and to the east for inland ones. A name that would
    // collide tries above, below and the other side; if all collide it is left to the tooltip and tiles.
    pins.forEach(p => {
      const w = p.name.length * 8 + 4, h = 18;
      const at = {l: [p.x - p.r - 5 - w, p.y - h / 2], r: [p.x + p.r + 5, p.y - h / 2], t: [p.x - w / 2, p.y - p.r - 3 - h], b: [p.x - w / 2, p.y + p.r + 3]};
      p.side = '';
      for (const s of (p.x < 130 ? ['l', 'r', 't', 'b'] : ['r', 'l', 't', 'b'])) {
        const b = {x: at[s][0], y: at[s][1], w, h};
        if (b.x < 0 || b.y < 0 || b.x + b.w > vbW || boxes.some(o => hit(b, o))) continue;
        p.side = s; boxes.push(b); break;
      }
    });
    const LX = p => ({l: -(p.r + 5), r: p.r + 5, t: 0, b: 0})[p.side];
    const LY = p => ({l: 0, r: 0, t: -(p.r + 12), b: p.r + 12})[p.side];
    const ANCHOR = {l: 'end', r: 'start', t: 'middle', b: 'middle'};
    // Big towns help people find their way, unless they would crowd a pin or a name.
    const refs = Object.entries(geo.places).filter(([k, p]) => p.ref && !keys.includes(k)).map(([, p]) => { const [x, y] = proj(p); return {x, y, name: p.name}; })
      .filter(t => { const b = {x: t.x - 5, y: t.y - 9, w: t.name.length * 7 + 16, h: 18}; if (b.x + b.w > vbW || boxes.some(o => hit(b, o))) return false; boxes.push(b); return true; });
    // Smaller pins are drawn last so they stay clickable where pins overlap.
    $('pins').innerHTML = refs.map(t => '<g class="ref"><circle cx="' + f1(t.x) + '" cy="' + f1(t.y) + '" r="3"/><text x="' + f1(t.x + 7) + '" y="' + f1(t.y) + '" dominant-baseline="central">' + esc(t.name) + '</text></g>').join('')
      + pins.map(p => '<g class="pin' + (st.place === p.k ? ' is-sel' : '') + (p.n ? '' : ' is-zero') + '" data-pl="' + esc(p.k) + '" data-n="' + p.n + '" transform="translate(' + f1(p.x) + ' ' + f1(p.y) + ')">'
        + '<circle class="hit" r="' + f1(Math.max(p.r + 5, 18)) + '"/><circle class="dot" r="' + f1(p.r) + '"/>'
        + '<text class="cnt" text-anchor="middle" dominant-baseline="central">' + p.n + '</text>'
        + (p.side ? '<text class="pl" x="' + f1(LX(p)) + '" y="' + f1(LY(p)) + '" dominant-baseline="central" text-anchor="' + ANCHOR[p.side] + '">' + esc(p.name) + '</text>' : '')
        + '</g>').join('');
  }

  function tile(k, n) {
    const ph = k === NONE ? null : photoOf(k);
    const name = placeName(k);
    const cap = ph ? ph.caption : (k === NONE ? 'Advisories, data and claims that name no one place' : '');
    // Photos are files in this repo (a relative path ending in an image type); anything else gets the plain icon.
    const img = ph && /^[\w-]+(\/[\w.-]+)*\.(webp|avif|jpe?g|png)$/i.test(String(ph.file || ''))
      ? '<img src="' + esc(ph.file) + '" width="' + (+ph.width || 640) + '" height="' + (+ph.height || 427) + '" alt="" loading="lazy" decoding="async">'
      : '<span class="pt-ph">' + icon(k === NONE ? 'i-map' : 'i-pin') + '</span>';
    return '<li><button type="button" class="ptile' + (n ? '' : ' is-zero') + '" data-pl="' + esc(k) + '" aria-pressed="' + (st.place === k) + '" aria-label="' + esc(name) + ': ' + plural(n, 'development') + '">'
      + img + '<span class="pt-b"><b>' + esc(name) + '</b>' + (cap ? '<small>' + esc(cap) + '</small>' : '') + '</span><span class="pt-n" aria-hidden="true">' + n + '</span></button></li>';
  }

  function renderPlaces() {
    const c = countBy(feed.filter(x => match(x, 'place')), x => x.place || NONE);
    $('ptiles').innerHTML = placeKeys.map(k => tile(k, c[k] || 0)).join('') + tile(NONE, c[NONE] || 0);
    drawPins(c);
    $('jump').textContent = st.place
      ? 'See the ' + plural(view.length, 'development') + ' for ' + (st.place === NONE ? 'no single place' : placeName(st.place)) + ' in the list'
      : 'See all ' + plural(view.length, 'development') + ' in the list';
  }

  /* ---------- List, chips and the URL ---------- */

  function card(x, q) {
    const u = safeUrl(x.source_url), u2 = safeUrl(x.second_source_url);
    const plat = isNA(x.platform) ? '' : ' · Spread on ' + esc(x.platform);
    return '<li class="item"><span class="item-ic" aria-hidden="true">' + icon(themeIcon(x.theme)) + '</span><div>'
      + '<div class="meta"><time datetime="' + esc(x.date) + '">' + fmt(x.date) + '</time><span class="tag">' + esc(KIND[x.kind] || x.kind) + '</span>' + themeTag(x) + verdictTag(x)
      + (x.place ? '<span class="pinlab">' + icon('i-pin') + esc(x.placeLabel) + '</span>' : '') + '</div>'
      + '<h3><button type="button" class="open" data-open="' + x.id + '">' + hl(x.title, q) + '</button></h3>'
      + '<p>' + hl(x.summary, q) + '</p>'
      + '<p class="src">Source: ' + (u ? extLink(u, esc(srcName(x))) : esc(srcName(x))) + plat + (u2 ? ' · ' + extLink(u2, 'second source') : '') + '</p>'
      + '</div></li>';
  }

  function renderList() {
    const q = st.q.trim().toLowerCase();
    $('list').innerHTML = view.length ? view.map(x => card(x, q)).join('')
      : '<li class="empty">Nothing matches these filters. <button type="button" class="ctl" data-reset>Reset the filters</button></li>';
  }

  const periodLabel = p => p === '6m' ? 'last six months' : p.length === 4 ? p : fmtLong(p);

  function renderChips() {
    const chips = [];
    if (st.q.trim()) chips.push(['q', 'Search: ' + st.q.trim()]);
    if (st.kind) chips.push(['kind', 'Type: ' + (KIND[st.kind] || st.kind)]);
    if (st.ai) chips.push(['ai', 'Involving AI or deepfakes']);
    if (st.theme) chips.push(['theme', 'Theme: ' + (THEME[st.theme] || st.theme)]);
    if (st.period) chips.push(['period', 'Period: ' + periodLabel(st.period)]);
    if (st.month) chips.push(['month', 'Month: ' + fmtLong(st.month)]);
    if (st.place) chips.push(['place', 'Place: ' + placeName(st.place)]);
    if (st.platform) chips.push(['platform', 'Spread on: ' + st.platform]);
    $('active').innerHTML = chips.map(([k, t]) => '<button type="button" class="chip" data-clear="' + k + '" aria-label="Remove filter: ' + esc(t) + '">' + esc(t) + icon('i-close') + '</button>').join('')
      + (chips.length > 1 ? '<button type="button" class="chip chip-all" data-clear="all">Clear all filters</button>' : '');
  }

  function render() {
    if (!ready) return; // keeps the loading or error message until the data is in
    const list = feed.filter(x => match(x));
    view = st.sort === 'old' ? list.slice().reverse() : list;
    renderKpis();
    renderMonths();
    renderThemes();
    renderPlatforms();
    renderPlaces();
    renderList();
    renderChips();
    $('count').textContent = view.length + ' of ' + plural(feed.length, 'development');
    syncHash();
  }

  function syncControls() {
    $('q').value = st.q;
    $('fKind').value = st.kind;
    $('fTheme').value = st.theme;
    $('fPeriod').value = st.period;
    $('fPlace').value = st.place;
    $('fSort').value = st.sort;
  }

  // The hash holds the filters (and an open development), so the address bar is always a shareable link.
  function syncHash() {
    const p = new URLSearchParams();
    if (st.q.trim()) p.set('q', st.q.trim());
    ['kind', 'theme', 'period', 'month', 'place', 'platform'].forEach(k => { if (st[k]) p.set(k, st[k]); });
    if (st.ai) p.set('ai', '1');
    if (st.sort !== 'new') p.set('sort', st.sort);
    if (openId) p.set('item', openId);
    const want = p.toString() ? '#' + p.toString() : '';
    if (!want && location.hash.length > 1 && !isStateHash(location.hash)) return; // keep a plain anchor such as #quiz
    if (want !== location.hash) history.replaceState(null, '', want || location.pathname + location.search);
  }

  // Hashes that carry filters, as opposed to plain anchors such as #feed or #quiz.
  function isStateHash(h) {
    const p = new URLSearchParams(String(h).replace(/^#/, ''));
    return ['q', 'kind', 'ai', 'theme', 'period', 'month', 'place', 'platform', 'sort', 'item'].some(k => p.has(k));
  }

  // Scrolls to a section and, when asked, moves keyboard focus to its heading. The hash is left alone,
  // so the filters in it survive.
  function goTo(id, focus) {
    const el = id && document.getElementById(id);
    if (!el || el.hidden) return false;
    if (focus) {
      const t = el.matches('h1, h2, h3') ? el : el.querySelector('h2') || el;
      if (!t.hasAttribute('tabindex')) t.setAttribute('tabindex', '-1');
      t.focus({preventScroll: true});
    }
    el.scrollIntoView({block: 'start'});
    return true;
  }

  const hasOption = (id, v) => [...$(id).options].some(o => o.value === v);

  // Reads filters from the hash, keeping only values this dataset knows. Returns the item id, if any.
  function readHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    const g = k => (p.get(k) || '').trim();
    Object.assign(st, BLANK);
    st.q = g('q').slice(0, 120);
    if (hasOption('fKind', g('kind'))) st.kind = g('kind');
    st.ai = g('ai') === '1';
    if (hasOption('fTheme', g('theme'))) st.theme = g('theme');
    if (hasOption('fPeriod', g('period'))) st.period = g('period');
    if (months.includes(g('month'))) st.month = g('month');
    if (hasOption('fPlace', g('place'))) st.place = g('place');
    if (PLAT.some(([, v]) => v === g('platform'))) st.platform = g('platform');
    st.sort = g('sort') === 'old' ? 'old' : 'new';
    return g('item');
  }

  // Re-rendering replaces buttons, so put focus back on the one that was pressed.
  const refocus = (box, attr, val) => { const b = [...$(box).querySelectorAll('[' + attr + ']')].find(el => el.getAttribute(attr) === val); if (b) b.focus(); };

  /* ---------- Detail dialog ---------- */

  const dlg = $('detail');
  const findItem = id => all.find(x => x.id === id);
  // Previous and Next walk the list the reader came from: the filtered list, the laws band, or everything.
  // It is chosen when the dialog opens and then kept, so stepping in or out of the filtered view can't switch lists.
  let nav = null;
  const listFor = x => {
    if (!nav || !nav.some(v => v.id === x.id)) nav = view.some(v => v.id === x.id) ? view : rules.some(v => v.id === x.id) ? rules : feed;
    return nav;
  };

  function fillDetail(x) {
    const list = listFor(x), i = list.findIndex(v => v.id === x.id);
    $('d-ic').innerHTML = icon(themeIcon(x.theme));
    $('d-meta').innerHTML = '<time datetime="' + esc(x.date) + '">' + fmtLong(x.date) + '</time><span class="tag">' + esc(KIND[x.kind] || x.kind) + '</span>' + themeTag(x) + verdictTag(x);
    $('d-title').textContent = x.title;
    $('d-sum').textContent = x.summary;
    const facts = [];
    if (!isNA(x.goa_link)) facts.push(['How it concerns Goa', esc(x.goa_link)]);
    if (!isNA(x.platform)) facts.push(['Spread on', esc(x.platform)]);
    if (x.place) facts.push(['Place named in the report', esc(x.placeLabel)]);
    const ver = normDate(x.verified_on);
    if (ver) facts.push(['Checked against the source', fmtLong(ver)]);
    $('d-facts').innerHTML = facts.map(([k, v]) => '<dt>' + k + '</dt><dd>' + v + '</dd>').join('');
    const u = safeUrl(x.source_url), u2 = safeUrl(x.second_source_url);
    $('d-src').innerHTML = (u ? extLink(u, 'Read the report: ' + esc(srcName(x)), 'btn') : '<span>Source: ' + esc(srcName(x)) + '</span>')
      + (u2 ? extLink(u2, 'Second source', 'ctl') : '');
    $('d-pos').textContent = (i + 1) + ' of ' + list.length + (list === rules ? ' laws, rules and data' : list === view && view.length < feed.length ? ' in this view' : '');
    $('d-prev').disabled = i <= 0;
    $('d-next').disabled = i < 0 || i >= list.length - 1;
    $('d-status').textContent = '';
  }

  function openDetail(id, from) {
    const x = findItem(id);
    if (!x) return false;
    if (typeof dlg.showModal !== 'function') {
      // Browsers without <dialog> (Safari before 15.4): a click opens the report itself.
      if (!from || !/^https?:\/\//i.test(x.source_url)) return false;
      window.open(x.source_url, '_blank', 'noopener');
      return true;
    }
    if (!dlg.open) { opener = from || (document.activeElement !== document.body ? document.activeElement : null); $('d-live').textContent = ''; nav = null; }
    openId = x.id;
    fillDetail(x);
    if (!dlg.open) dlg.showModal();
    $('d-in').scrollTop = 0;
    syncHash();
    return true;
  }

  function step(d) {
    const x = findItem(openId);
    if (!x) return;
    const list = listFor(x), y = list[list.findIndex(v => v.id === x.id) + d];
    if (!y) return;
    openId = y.id;
    fillDetail(y);
    // Focus stays on Previous or Next, so say what changed.
    $('d-live').textContent = $('d-pos').textContent + ': ' + y.title;
    $('d-in').scrollTop = 0;
    syncHash();
  }

  function copyText(text, out) {
    const say = msg => { out.textContent = msg; clearTimeout(out._t); out._t = setTimeout(() => { out.textContent = ''; }, 6000); };
    const fail = () => say('Copy this link: ' + text);
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(() => say('Link copied.'), fail);
    else fail();
  }

  /* ---------- Colour theme ---------- */

  const THEMES = [['auto', 'Auto', 'i-auto'], ['light', 'Light', 'i-sun'], ['dark', 'Dark', 'i-moon']];
  const curTheme = () => document.documentElement.dataset.theme || 'auto';
  function showTheme() {
    const t = THEMES.find(v => v[0] === curTheme()) || THEMES[0];
    $('themeBtn').innerHTML = icon(t[2]) + '<span>Theme: ' + t[1] + '</span>';
  }

  /* ---------- Start ---------- */

  function renderCredits() {
    if (!photos) return;
    const add = p => {
      const u = p && safeUrl(p.source_url);
      if (!u) return '';
      const lic = safeUrl(p.license_url) ? '<a href="' + safeUrl(p.license_url) + '" rel="license">' + esc(p.license) + '</a>' : esc(p.license);
      return '<li><a href="' + u + '">' + esc(p.caption || p.title) + '</a>: photo by ' + esc(p.author) + ', ' + lic + ', via Wikimedia Commons; cropped and resized.</li>';
    };
    $('credits').innerHTML = add(photos.hero) + Object.values(photos.places || {}).map(add).join('');
  }

  // places.json and photos.json are optional. Anything malformed in them drops the map or a photo, never the page.
  function cleanGeo(g) {
    if (!isObj(g) || !isObj(g.projection) || !isObj(g.places) || !Array.isArray(g.viewBox) || g.viewBox.length !== 4 || !g.viewBox.every(num)) return null;
    if (!['pad', 'lonMin', 'latMax', 'kx', 'ky'].every(k => num(g.projection[k]))) return null;
    return {
      viewBox: g.viewBox,
      projection: g.projection,
      places: dict(Object.fromEntries(Object.entries(g.places).filter(([, p]) => isObj(p) && typeof p.name === 'string' && num(p.lat) && num(p.lon)))),
      districts: (Array.isArray(g.districts) ? g.districts : []).filter(d => isObj(d) && typeof d.path === 'string'),
      labels: (Array.isArray(g.labels) ? g.labels : []).filter(l => isObj(l) && num(l.x) && num(l.y) && typeof l.text === 'string')
    };
  }
  function cleanPhotos(p) {
    if (!isObj(p)) return null;
    return {hero: isObj(p.hero) ? p.hero : null, places: dict(Object.fromEntries(Object.entries(isObj(p.places) ? p.places : {}).filter(([, v]) => isObj(v))))};
  }

  function start(rows, places, pics) {
    geo = cleanGeo(places);
    photos = cleanPhotos(pics);
    if (geo) Object.entries(geo.places).forEach(([key, p]) => {
      [key, p.name].concat(Array.isArray(p.aliases) ? p.aliases : []).forEach(n => { const s = slug(n); if (s && !gaz.has(s)) gaz.set(s, key); });
    });

    // Rows without a readable date or a title can't be placed on the page. Say so, for whoever edits the CSV.
    const bad = rows.filter(r => !normDate(r.date) || !r.title);
    if (bad.length) {
      console.warn('Left out of the dashboard (date not readable, or no title):\n' + bad.map(r => '"' + (r.title || '(no title)') + '", date "' + (r.date || '') + '"').join('\n'));
      $('skipped').textContent = plural(bad.length, 'row') + ' of the dataset ' + (bad.length === 1 ? 'was' : 'were') + ' left out because the date could not be read or the title was missing. Write dates as 2026-12-16.';
      $('skipped').hidden = false;
    }
    const seen = new Set();
    all = rows.map(r => Object.assign({}, r, {date: normDate(r.date)})).filter(x => x.date && x.title)
      .sort((a, b) => b.date.localeCompare(a.date));
    all.forEach(x => {
      let id = hashId(x.source_url || x.date + x.title);
      while (seen.has(id)) id += 'b';
      seen.add(id);
      x.id = id;
      x.plats = platformsOf(x.platform);
      const raw = isNA(x.place) ? '' : String(x.place).trim();
      x.place = raw ? placeKeyOf(raw) : '';
      if (x.place && !rawPlace[x.place]) rawPlace[x.place] = raw;
      x.placeLabel = x.place ? placeName(x.place) : '';
      x.hay = [x.title, x.summary, x.source_name, x.platform, x.goa_link, x.verdict, x.placeLabel].join(' ').toLowerCase();
    });
    feed = all.filter(x => !RULE_KINDS.includes(x.kind));
    rules = all.filter(x => RULE_KINDS.includes(x.kind));

    // Month axis runs from the first development (or Jan 2025) to this month.
    const now = new Date();
    const cur = now.getFullYear() + '-' + pad(now.getMonth() + 1);
    const first = feed.length ? feed[feed.length - 1].date.slice(0, 7) : cur;
    let [y, m] = (first < '2025-01' ? first : '2025-01').split('-').map(Number);
    const last = feed.length && feed[0].date.slice(0, 7) > cur ? feed[0].date.slice(0, 7) : cur;
    months = [];
    while ((y + '-' + pad(m)) <= last) { months.push(y + '-' + pad(m)); m++; if (m > 12) { m = 1; y++; } }
    // Six months back, clamped to the target month's last day (31 Aug -> 28 Feb, not 3 Mar).
    const s = new Date(now.getFullYear(), now.getMonth() - 6, 1);
    s.setDate(Math.min(now.getDate(), new Date(s.getFullYear(), s.getMonth() + 1, 0).getDate()));
    since = s.getFullYear() + '-' + pad(s.getMonth() + 1) + '-' + pad(s.getDate());

    const upd = all.map(x => normDate(x.verified_on)).filter(Boolean).sort().pop();
    if (upd) $('updated').textContent = fmtLong(upd);

    // Place tiles: every place named in the data, most named first.
    const pc = countBy(feed, x => x.place);
    placeKeys = Object.keys(pc).sort((a, b) => pc[b] - pc[a] || placeName(a).localeCompare(placeName(b)));

    const years = [...new Set(feed.map(x => x.date.slice(0, 4)))].sort().reverse();
    $('fPeriod').insertAdjacentHTML('beforeend', years.map(yr => '<option value="' + esc(yr) + '">' + esc(yr) + '</option>').join(''));
    // Month bars are small on phones, so every month with data is also in the Period menu.
    $('fPeriod').insertAdjacentHTML('beforeend', '<optgroup label="Month">' + months.filter(k => feed.some(x => x.date.startsWith(k))).reverse().map(k => '<option value="' + k + '">' + fmtLong(k) + '</option>').join('') + '</optgroup>');
    // The menus list every type and theme in the data: known ones in their usual order, then any new ones.
    // The types behind the headline counts are always listed, so a count with no rows can still be chosen and shared.
    const present = (key, known, always) => { const ks = [...new Set(feed.map(x => x[key]).filter(Boolean).concat(always || []))]; return Object.keys(known).filter(k => ks.includes(k)).concat(ks.filter(k => !(k in known)).sort()); };
    $('fKind').insertAdjacentHTML('beforeend', present('kind', KIND, KPIS.map(k => k[0]).filter(k => k in KIND)).map(k => '<option value="' + esc(k) + '">' + esc(KIND[k] || k) + '</option>').join(''));
    $('fTheme').insertAdjacentHTML('beforeend', present('theme', THEME).map(k => '<option value="' + esc(k) + '">' + esc(THEME[k] || k) + '</option>').join(''));
    $('fPlace').insertAdjacentHTML('beforeend', placeKeys.map(k => '<option value="' + esc(k) + '">' + esc(placeName(k)) + '</option>').join('') + '<option value="' + NONE + '">Statewide or no single place</option>');

    $('rules').innerHTML = rules.length ? rules.map(x => {
      const u = safeUrl(x.source_url);
      return '<li><time datetime="' + esc(x.date) + '">' + fmt(x.date) + '</time> · ' + esc(KIND[x.kind] || x.kind) + '<h3><button type="button" class="open" data-open="' + x.id + '">' + esc(x.title) + '</button></h3><p>' + esc(x.summary) + '</p><p class="src">Source: ' + (u ? extLink(u, esc(srcName(x))) : esc(srcName(x))) + '</p></li>';
    }).join('') : '<li>No rules or data rows in the dataset yet.</li>';

    if (geo) { try { drawMapBase(); } catch (err) { geo = null; } }
    if (!geo) $('mapbox').hidden = true;
    renderCredits();

    // A plain anchor such as #quiz is a place on the page, not a set of filters.
    const anchor = location.hash.length > 1 && !isStateHash(location.hash) ? location.hash.slice(1) : '';
    const item = readHash();
    // Keep anything typed or chosen while the data was loading, unless the link set it.
    if (!st.q && $('q').value.trim()) st.q = $('q').value.slice(0, 120);
    if (!st.period && $('fPeriod').value === '6m') st.period = '6m';
    if (st.sort === 'new' && $('fSort').value === 'old') st.sort = 'old';
    syncControls();
    ready = true;
    render();
    resolveReady(true);
    if (item) openDetail(item);
    else if (anchor) goTo(anchor, false);
  }

  /* ---------- Events ---------- */

  $('q').addEventListener('input', e => { st.q = e.target.value; render(); });
  $('fKind').addEventListener('change', e => { st.kind = e.target.value; render(); });
  $('fTheme').addEventListener('change', e => { st.theme = e.target.value; render(); });
  $('fPlace').addEventListener('change', e => { st.place = e.target.value; render(); });
  $('fPeriod').addEventListener('change', e => { st.period = e.target.value; render(); });
  $('fSort').addEventListener('change', e => { st.sort = e.target.value === 'old' ? 'old' : 'new'; render(); });
  $('filters').addEventListener('submit', e => e.preventDefault());
  const resetAll = () => { Object.assign(st, BLANK); syncControls(); render(); };
  $('reset').addEventListener('click', resetAll);
  $('share').addEventListener('click', () => { syncHash(); copyText(location.href, $('share-status')); });

  $('kpis').addEventListener('click', e => {
    const b = e.target.closest('[data-k]'); if (!b) return;
    const k = b.dataset.k;
    // Switching a count on switches the other counts off; switching it off leaves the others alone.
    if (k === 'all') { st.kind = ''; st.ai = false; }
    else if (k === 'ai') { st.ai = !st.ai; if (st.ai) st.kind = ''; }
    else { const on = st.kind !== k; st.kind = on ? k : ''; if (on) st.ai = false; }
    syncControls(); render(); refocus('kpis', 'data-k', k);
  });
  $('months').addEventListener('click', e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    const m = b.dataset.m;
    st.month = st.month === m ? '' : m; render(); refocus('months', 'data-m', m);
  });
  $('themes').addEventListener('click', e => {
    const b = e.target.closest('[data-t]'); if (!b) return;
    const t = b.dataset.t;
    st.theme = st.theme === t ? '' : t; syncControls(); render(); refocus('themes', 'data-t', t);
  });
  $('platforms').addEventListener('click', e => {
    const b = e.target.closest('[data-p]'); if (!b) return;
    const p = b.dataset.p;
    st.platform = st.platform === p ? '' : p; render(); refocus('platforms', 'data-p', p);
  });
  const togglePlace = k => { st.place = st.place === k ? '' : k; syncControls(); render(); };
  $('ptiles').addEventListener('click', e => {
    const b = e.target.closest('[data-pl]'); if (!b) return;
    const k = b.dataset.pl;
    togglePlace(k); refocus('ptiles', 'data-pl', k);
  });

  // Map pins: click to filter; hover shows a label. Keyboard users get the same choice in the place tiles.
  const map = $('goamap'), tip = $('maptip');
  map.addEventListener('click', e => { const g = e.target.closest('.pin'); if (g) togglePlace(g.getAttribute('data-pl')); });
  // The tooltip hides a moment after the pointer leaves, so the pointer can cross onto it and rest there (WCAG 1.4.13).
  let tipTimer = 0;
  const hideTipSoon = () => { clearTimeout(tipTimer); tipTimer = setTimeout(() => { tip.hidden = true; }, 250); };
  map.addEventListener('pointermove', e => {
    const g = e.target.closest('.pin');
    if (!g) { hideTipSoon(); return; }
    clearTimeout(tipTimer);
    const box = $('mapbox').getBoundingClientRect(), d = g.querySelector('.dot').getBoundingClientRect();
    tip.textContent = placeName(g.getAttribute('data-pl')) + ': ' + plural(+g.getAttribute('data-n'), 'development');
    tip.hidden = false;
    const half = tip.offsetWidth / 2;
    tip.style.left = Math.min(Math.max(d.left + d.width / 2 - box.left, half), box.width - half) + 'px';
    tip.style.top = (d.top - box.top - 4) + 'px';
  });
  map.addEventListener('pointerleave', hideTipSoon);
  tip.addEventListener('pointerenter', () => clearTimeout(tipTimer));
  tip.addEventListener('pointerleave', hideTipSoon);

  // Escape hides the map and month tooltips without moving focus or the pointer. A month tooltip
  // comes back when the pointer or focus moves to another month.
  const monthsBox = $('months');
  let tipsOffCol = null;
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    clearTimeout(tipTimer);
    tip.hidden = true;
    const a = document.activeElement;
    tipsOffCol = monthsBox.querySelector('.col:hover') || (a && a.closest && a.closest('#months .col')) || null;
    monthsBox.classList.add('tips-off');
  });
  ['pointerover', 'focusin'].forEach(t => monthsBox.addEventListener(t, e => {
    const c = e.target instanceof Element ? e.target.closest('.col') : null;
    if (c && c !== tipsOffCol) { monthsBox.classList.remove('tips-off'); tipsOffCol = null; }
  }));

  $('active').addEventListener('click', e => {
    const b = e.target.closest('[data-clear]'); if (!b) return;
    const k = b.dataset.clear;
    const i = [...$('active').querySelectorAll('[data-clear]')].indexOf(b);
    if (k === 'all') Object.assign(st, BLANK, {sort: st.sort});
    else st[k] = BLANK[k];
    syncControls(); render();
    // Focus the chip that took this one's place, or the search box when none are left.
    const left = $('active').querySelectorAll('[data-clear]');
    (left[Math.min(i, left.length - 1)] || $('q')).focus();
  });

  document.addEventListener('click', e => {
    const o = e.target.closest('[data-open]');
    if (o) { openDetail(o.dataset.open, o); return; }
    if (e.target.closest('[data-reset]')) { resetAll(); $('q').focus(); return; }
    // In-page links (the skip link, "See the list") would replace the filters in the hash; scroll instead.
    const a = e.target.closest('a[href^="#"]');
    if (a && !e.ctrlKey && !e.metaKey && !e.shiftKey && !isStateHash(a.getAttribute('href')) && goTo(a.getAttribute('href').slice(1), true)) e.preventDefault();
  });

  $('d-close').innerHTML = icon('i-close');
  $('d-prev').innerHTML = icon('i-prev') + 'Previous';
  $('d-next').innerHTML = 'Next' + icon('i-next');
  $('d-copy').innerHTML = icon('i-link') + 'Copy link';
  $('share').innerHTML = icon('i-share') + 'Share this view';
  $('d-close').addEventListener('click', () => dlg.close());
  $('d-prev').addEventListener('click', () => { step(-1); if ($('d-prev').disabled) $('d-next').focus(); });
  $('d-next').addEventListener('click', () => { step(1); if ($('d-next').disabled) $('d-prev').focus(); });
  $('d-copy').addEventListener('click', () => copyText(location.origin + location.pathname + '#item=' + openId, $('d-status')));
  // A click on the dimmed backdrop (the dialog element itself, outside .d-in) closes it. The press must
  // start there too, so selecting text by dragging out of the panel doesn't close it.
  let downOnBackdrop = false;
  dlg.addEventListener('pointerdown', e => { downOnBackdrop = e.target === dlg; });
  dlg.addEventListener('click', e => { if (e.target === dlg && downOnBackdrop) dlg.close(); downOnBackdrop = false; });
  dlg.addEventListener('keydown', e => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return; // leave browser shortcuts such as Alt+Left alone
    if (e.key === 'ArrowLeft' && !$('d-prev').disabled) { e.preventDefault(); $('d-prev').click(); }
    else if (e.key === 'ArrowRight' && !$('d-next').disabled) { e.preventDefault(); $('d-next').click(); }
  });
  dlg.addEventListener('close', () => {
    const last = openId;
    openId = '';
    nav = null;
    syncHash();
    const o = opener; opener = null;
    // Opened from the list: return to the development last shown, if it's on the page. Otherwise to the opener.
    const card = o && o.matches && o.matches('[data-open]') && last ? document.querySelector('[data-open="' + last + '"]') : null;
    const t = card || (o && o.isConnected ? o : null);
    if (t && typeof t.focus === 'function') t.focus();
  });

  window.addEventListener('hashchange', () => {
    if (!ready) return;
    if (location.hash.length > 1 && !isStateHash(location.hash)) return; // a plain anchor: the browser scrolls, filters stay
    const item = readHash();
    syncControls();
    render();
    nav = null; // the view may have changed under an open dialog
    if (item) openDetail(item);
    else if (dlg.open) dlg.close();
  });

  showTheme();
  if (!(window.CSS && CSS.supports && CSS.supports('color', 'light-dark(#000,#fff)'))) $('themeBtn').hidden = true;
  $('themeBtn').addEventListener('click', () => {
    const next = THEMES[(THEMES.findIndex(v => v[0] === curTheme()) + 1) % THEMES.length][0];
    if (next === 'auto') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = next;
    try { localStorage.setItem('goa-theme', next); } catch (err) { /* private mode: the choice lasts this visit only */ }
    showTheme();
    // Screen readers don't always announce a focused button's new name, so say it.
    $('theme-status').textContent = 'Theme: ' + THEMES.find(v => v[0] === next)[1];
  });

  window.GoaDash = {
    parseCSV, esc, safeUrl, icon,
    ready: readyP,
    hasItem: url => all.some(x => x.source_url === url),
    openItem: (url, from) => { const x = all.find(v => v.source_url === url); return x ? openDetail(x.id, from) : false; }
  };

  const getJSON = u => fetch(u, {cache: 'no-cache'}).then(r => r.ok ? r.json() : null).catch(() => null);
  Promise.all([
    fetch(CSV_URL, {cache: 'no-cache'}).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); }),
    getJSON(PLACES_URL),
    getJSON(PHOTOS_URL)
  ]).then(([t, pl, ph]) => start(parseCSV(t), pl, ph))
    .catch(err => {
      resolveReady(false);
      $('kpis').innerHTML = '';
      // Without data the charts, map and hint would sit empty; leave just the message.
      $('kpi-hint').hidden = true;
      document.querySelectorAll('.em, .where-band').forEach(s => { s.hidden = true; });
      $('list').innerHTML = '<li class="err">The dataset could not be loaded (' + esc(err.message) + '). If you opened this file straight from disk, serve the folder instead, for example with <code>python -m http.server</code>.</li>';
    });
})();
