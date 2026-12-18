/* News watch: headlines collected automatically.
   A scheduled GitHub Actions workflow (.github/workflows/news.yml) runs scripts/collect_news.py every
   30 minutes. It reads the public feeds of Goa outlets and fact-checkers and writes
   data/news_auto.csv (the sheet) and data/news_status.json (when it last checked). This panel lists
   those headlines. No person checks them, so they stay apart from the verified dataset above.
   Uses window.GoaDash (dashboard.js) for the CSV parser and icons, with small fallbacks. */
(() => {
  'use strict';

  const CSV_URL = 'data/news_auto.csv';
  const STATUS_URL = 'data/news_status.json';
  const PAGE = 12;         // headlines shown at first, and added by each "Show more"
  const STALE_HOURS = 3;   // past this, say the automatic check may be delayed
  const THEME = Object.assign(Object.create(null), {'fake-govt-notice':'Fake government notices','deepfake-ai':'AI and deepfakes','scams-fraud':'Scams and fraud','politics-elections':'Politics and elections','communal-social':'Communal and social','tourism':'Tourism','health':'Health','disaster-weather':'Disaster and weather','environment':'Environment','crime-safety':'Crime and safety','governance-law':'Governance and law','other':'Other'});
  const TYPE = Object.assign(Object.create(null), {goa: 'Goa news', factcheck: 'Fact-checkers', national: 'National news'});

  const sec = document.getElementById('news');
  if (!sec) return;
  const $ = id => document.getElementById(id);
  const D = window.GoaDash || {};
  const esc = D.esc || (s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])));
  const safeUrl = D.safeUrl || (u => { u = String(u == null ? '' : u).trim(); return /^https?:\/\/\S/i.test(u) ? esc(u) : ''; });
  const icon = D.icon || (() => '');
  const parseCSV = D.parseCSV || (t => {
    // Fallback for when dashboard.js failed: same rules (quotes, doubled quotes, line breaks in quotes).
    t = String(t || '').replace(/^\ufeff/, '');
    const out = []; let row = [], f = '', q = false;
    for (let i = 0; i < t.length; i++) {
      const c = t[i];
      if (q) { if (c === '"') { if (t[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += c; }
      else if (c === '"') q = true;
      else if (c === ',') { row.push(f); f = ''; }
      else if (c === '\n' || c === '\r') { if (c === '\r' && t[i + 1] === '\n') i++; row.push(f); f = ''; out.push(row); row = []; }
      else f += c;
    }
    if (f !== '' || row.length) { row.push(f); out.push(row); }
    const kept = out.filter(r => r.some(v => v.trim() !== ''));
    const head = (kept.shift() || []).map(h => h.trim());
    return kept.map(r => Object.fromEntries(head.map((h, i) => [h, (r[i] || '').trim()])));
  });

  // Times are stored in UTC; show them in India time.
  const IST = new Intl.DateTimeFormat('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  const stamp = d => IST.formatToParts(d).reduce((o, p) => { o[p.type] = p.value; return o; }, {});
  const when = iso => {
    const d = new Date(iso);
    if (isNaN(d)) return '';
    const p = stamp(d);
    // The year only when it isn't this year, so December items stay clear in January.
    const year = p.year !== stamp(new Date()).year ? ' ' + p.year : '';
    return p.day + ' ' + p.month + year + ', ' + p.hour + ':' + p.minute + ' IST';
  };
  const ago = iso => {
    const m = Math.round((Date.now() - new Date(iso)) / 60000);
    if (!isFinite(m)) return '';
    if (m < 1) return 'just now';
    if (m < 60) return m + ' min ago';
    const h = Math.round(m / 60);
    return h < 48 ? h + (h === 1 ? ' hour ago' : ' hours ago') : Math.round(h / 24) + ' days ago';
  };
  const timeOf = x => x.published || x.found_at;
  // The status column is typed by hand in Excel, so "Hide " or "HIDE" count too.
  const statusOf = x => String(x.status || '').trim().toLowerCase();

  let rows = [], shown = PAGE;

  function item(x) {
    const u = safeUrl(x.url);
    const t = timeOf(x);
    const theme = THEME[x.theme] ? x.theme : 'other';
    return '<li class="item"><span class="item-ic" aria-hidden="true">' + icon('i-' + theme) + '</span><div>'
      + '<div class="meta">' + (t ? '<time datetime="' + esc(t) + '">' + esc(when(t)) + '</time>' : '')
      + '<span class="tag">' + esc(THEME[theme]) + '</span>'
      + (x.source_type === 'factcheck' ? '<span class="verdict">Fact-check</span>' : '')
      + (x.place ? '<span class="pinlab">' + icon('i-pin') + esc(x.place) + '</span>' : '')
      + (statusOf(x) === 'added' ? '<span class="news-added">' + icon('i-check') + 'In the verified list</span>' : '')
      + '</div>'
      + '<h3>' + (u ? '<a class="news-link" href="' + u + '" target="_blank" rel="noopener">' + esc(x.title) + icon('i-external') + '<span class="sr"> (opens in a new tab)</span></a>' : esc(x.title)) + '</h3>'
      + '<p class="src">' + esc(x.source || 'Source not named') + (x.source_type === 'factcheck' ? ' · Fact-checker' : TYPE[x.source_type] ? ' · ' + esc(TYPE[x.source_type]) : '') + '</p>'
      + '</div></li>';
  }

  function picked() {
    const type = $('nType').value, theme = $('nTheme').value;
    return rows.filter(x => (!type || x.source_type === type) && (!theme || (THEME[x.theme] ? x.theme : 'other') === theme));
  }

  function render() {
    const list = picked();
    $('news-list').innerHTML = list.length ? list.slice(0, shown).map(item).join('')
      : '<li class="empty">' + (rows.length ? 'No headlines match these choices.' : 'No headlines yet. The next check will add any it finds.') + '</li>';
    const more = list.length - Math.min(shown, list.length);
    $('news-more').hidden = more <= 0;
    $('news-more').textContent = 'Show ' + Math.min(PAGE, more) + ' more';
    $('news-count').textContent = list.length === rows.length ? rows.length + (rows.length === 1 ? ' headline' : ' headlines')
      : list.length + ' of ' + rows.length + ' headlines';
  }

  // Offer only the sources and themes that have headlines, with their counts.
  function fillMenus() {
    const fill = (id, labels, keyOf) => {
      const n = Object.create(null);
      rows.forEach(x => { const k = keyOf(x); n[k] = (n[k] || 0) + 1; });
      $(id).insertAdjacentHTML('beforeend', Object.keys(labels).filter(k => n[k])
        .map(k => '<option value="' + k + '">' + esc(labels[k]) + ' (' + n[k] + ')</option>').join(''));
    };
    fill('nType', TYPE, x => x.source_type);
    fill('nTheme', THEME, x => (THEME[x.theme] ? x.theme : 'other'));
  }

  function showStatus(s) {
    const warn = text => { $('news-warn').textContent = text; $('news-warn').hidden = false; };
    // The workflow writes these two when collecting was switched off or could not finish.
    if (s && s.state === 'paused') return warn('Automatic checking is paused at the moment, so no new headlines are being added.');
    if (s && s.state === 'failed') return warn('The latest automatic check could not finish, so this list may be out of date.');
    // No status file or no time in it (say the site is served straight from the branch again):
    // the list could be any age, so say that rather than nothing.
    if (!s || !s.checked_at || isNaN(new Date(s.checked_at))) return warn('It is not known when this list was last checked, so it may be out of date.');
    $('news-checked').textContent = 'Last checked ' + when(s.checked_at) + ' (' + ago(s.checked_at) + ')'
      + (s.sources_total ? ' · ' + s.sources_ok + ' of ' + s.sources_total + ' sources answered' : '');
    if (s.sources_total) $('news-n').textContent = s.sources_total;
    // A late or paused schedule leaves an old time here; say so rather than guess why.
    const hours = (Date.now() - new Date(s.checked_at)) / 3600000;
    if (hours > STALE_HOURS) warn('The last automatic check was ' + ago(s.checked_at) + ', so newer headlines may be missing.');
  }

  ['nType', 'nTheme'].forEach(id => $(id).addEventListener('change', () => { shown = PAGE; render(); }));
  $('news-more').addEventListener('click', () => {
    const first = shown;
    shown += PAGE;
    render();
    // Keep keyboard users in place: move focus to the first new headline (its link, or the item
    // itself when it has no usable link).
    const li = $('news-list').children[first];
    if (!li) return;
    const link = li.querySelector('a');
    if (!link) li.tabIndex = -1;
    (link || li).focus();
  });

  // The sheet is UTF-8, but Excel's plain "CSV" save writes Windows-1252 and Windows PowerShell
  // writes UTF-16, and the site may go live before the next check saves it as UTF-8 again (or
  // while checks are paused or failing). Read all three, so accents and quotes never break.
  const decode = buf => {
    const head = new Uint8Array(buf, 0, Math.min(3, buf.byteLength));
    if (head[0] === 0xff && head[1] === 0xfe) return new TextDecoder('utf-16le').decode(buf);
    if (head[0] === 0xfe && head[1] === 0xff) return new TextDecoder('utf-16be').decode(buf);
    try { return new TextDecoder('utf-8', {fatal: true}).decode(buf); } catch (e) { /* a byte that isn't UTF-8 */ }
    const text = new TextDecoder('utf-8', {ignoreBOM: true}).decode(buf);
    // With a UTF-8 BOM it's a UTF-8 sheet with a damaged byte: keep it, so only that byte looks
    // odd. Without one, count as the collector does: Windows-1252 read as UTF-8 is mostly bad
    // bytes, a damaged UTF-8 sheet mostly good characters. (The CSV parser drops the BOM.)
    if (head[0] === 0xef && head[1] === 0xbb && head[2] === 0xbf) return text;
    const bad = (text.match(/\ufffd/g) || []).length;
    const good = (text.match(/[^\x00-\x7f\ufffd\ufeff]/gu) || []).length; // characters, as Python counts
    return bad > good ? new TextDecoder('windows-1252').decode(buf) : text;
  };

  Promise.all([
    fetch(CSV_URL, {cache: 'no-cache'}).then(r => r.ok ? r.arrayBuffer().then(decode) : null),
    fetch(STATUS_URL, {cache: 'no-cache'}).then(r => r.ok ? r.json() : null).catch(() => null)
  ]).then(([text, status]) => {
    // No sheet yet (the job hasn't run): keep the section hidden rather than show an empty box.
    if (text == null) return;
    rows = parseCSV(text)
      .filter(x => x.title && statusOf(x) !== 'hide')
      .sort((a, b) => String(timeOf(b)).localeCompare(String(timeOf(a))));
    fillMenus();
    showStatus(status);
    render();
    sec.hidden = false;
  }).catch(() => { /* the verified dashboard works without this panel */ });
})();
