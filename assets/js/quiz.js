/* "Check before you share" quiz.
   Reads data/quiz.csv and shows one claim at a time inside #quiz-app.
   Uses window.GoaDash (dashboard.js) when present, with small fallbacks so the
   quiz still works if dashboard.js failed. Exposes nothing global. */
(function () {
  'use strict';

  const CSV_URL = 'data/quiz.csv';
  const SPRITE = 'assets/img/icons.svg';

  /* ---------- Pure helpers (no DOM; exported for Node tests) ---------- */

  // Fallback CSV parser, same rules as GoaDash.parseCSV: quotes, doubled
  // quotes, commas and line breaks inside quotes, a BOM, trimmed values.
  function parseCSV(text) {
    const src = String(text == null ? '' : text).replace(/^﻿/, '');
    const rows = [];
    let row = [];
    let field = '';
    let quoted = false;
    for (let i = 0; i < src.length; i++) {
      const c = src[i];
      if (quoted) {
        if (c === '"') {
          if (src[i + 1] === '"') { field += '"'; i++; } else quoted = false;
        } else field += c;
      } else if (c === '"') quoted = true;
      else if (c === ',') { row.push(field); field = ''; }
      else if (c === '\n' || c === '\r') {
        if (c === '\r' && src[i + 1] === '\n') i++;
        row.push(field); rows.push(row); row = []; field = '';
      } else field += c;
    }
    if (field !== '' || row.length) { row.push(field); rows.push(row); }
    // Blank lines (e.g. a trailing CRLF) are not rows.
    const kept = rows.filter((r) => r.some((v) => v.trim() !== ''));
    if (!kept.length) return [];
    const head = kept[0].map((h) => h.trim());
    return kept.slice(1).map((r) => {
      const o = {};
      head.forEach((h, j) => { o[h] = (r[j] || '').trim(); });
      return o;
    });
  }

  function esc(s) {
    const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => map[c]);
  }

  function isHttpUrl(u) {
    return /^https?:\/\/\S/i.test(String(u == null ? '' : u).trim());
  }

  // "True"/"false" in any case; anything else is not a usable answer.
  function normaliseAnswer(v) {
    const s = String(v == null ? '' : v).trim().toLowerCase();
    if (s === 'true') return true;
    if (s === 'false') return false;
    return null;
  }

  // CSV row objects -> questions, in file order. Rows with an empty statement
  // or an answer other than True/False are skipped; non-http(s) URLs dropped.
  function rowsToQuestions(rows) {
    const out = [];
    (Array.isArray(rows) ? rows : []).forEach((row) => {
      if (!row || typeof row !== 'object') return;
      // Tolerate header case, stray spaces and a BOM on the first header.
      const r = {};
      Object.keys(row).forEach((k) => {
        r[k.replace(/^﻿/, '').trim().toLowerCase()] = row[k];
      });
      const statement = String(r.statement == null ? '' : r.statement).trim();
      const answer = normaliseAnswer(r.answer);
      if (!statement || answer === null) return;
      const url = String(r.source_url == null ? '' : r.source_url).trim();
      out.push({
        statement,
        answer,
        explanation: String(r.explanation == null ? '' : r.explanation).trim(),
        url: isHttpUrl(url) ? url : ''
      });
    });
    return out;
  }

  function scoreSentence(n, m) {
    if (m > 0 && n === m) return 'Every answer was right. Keep checking the source before you share.';
    if (n * 2 > m) return 'Most answers were right. Checking the source catches the rest.';
    return 'Claims like these spread because they sound believable. Checking the source before you share stops them.';
  }

  const api = { parseCSV, esc, isHttpUrl, normaliseAnswer, rowsToQuestions, scoreSentence };
  if (typeof module === 'object' && module && module.exports) module.exports = api;
  if (typeof document === 'undefined') return;

  /* ---------- Page ---------- */

  function start() {
    const section = document.getElementById('quiz');
    const app = document.getElementById('quiz-app');
    if (!section || !app || typeof fetch !== 'function') return;

    const g = window.GoaDash;
    const GD = g && (typeof g === 'object' || typeof g === 'function') ? g : null;
    const has = (name) => !!GD && typeof GD[name] === 'function';
    // Call through GD so its methods keep their `this`.
    const parse = has('parseCSV') ? (t) => GD.parseCSV(t) : parseCSV;
    const escText = has('esc') ? (s) => GD.esc(s) : esc;
    const hrefFor = has('safeUrl') ? (u) => GD.safeUrl(u) : (u) => (isHttpUrl(u) ? esc(u) : '');
    const icon = has('icon') ? (id, cls) => GD.icon(id, cls) : (id, cls) =>
      '<svg class="ic ' + esc(cls || '') + '" aria-hidden="true" focusable="false">' +
      '<use href="' + SPRITE + '#' + esc(id) + '"></use></svg>';
    // "Open in the dashboard" only once the dashboard says its data loaded.
    const dashReady = has('hasItem') && has('openItem')
      ? Promise.resolve(GD.ready).then((ok) => ok === true, () => false)
      : Promise.resolve(false);

    fetch(CSV_URL, { cache: 'no-cache' })
      .then((r) => (r.ok ? r.text() : ''), () => '')
      .then((text) => {
        const qs = rowsToQuestions(parse(text || ''));
        if (qs.length) run(qs);
      });

    function run(qs) {
      let idx = 0;
      let score = 0;
      let answered = false;
      let renderId = 0; // guards late dashboard checks against stale screens

      const pct = (n) => Math.round((n / qs.length) * 100);

      function renderQuestion(focus) {
        renderId++;
        answered = false;
        const q = qs[idx];
        app.innerHTML =
          '<div class="quiz-card">' +
            '<div class="quiz-top">' +
              '<h3 class="quiz-progress" tabindex="-1">Question ' + (idx + 1) + ' of ' + qs.length + '</h3>' +
              '<div class="quiz-bar" aria-hidden="true"><span style="width:' + pct(idx) + '%"></span></div>' +
            '</div>' +
            '<p class="quiz-claim">' + escText(q.statement) + '</p>' +
            '<p class="quiz-ask" id="quiz-ask">Is this claim true or false?</p>' +
            '<div class="quiz-choices" role="group" aria-labelledby="quiz-ask">' +
              '<button type="button" class="quiz-btn quiz-choice" data-answer="true">True</button>' +
              '<button type="button" class="quiz-btn quiz-choice" data-answer="false">False</button>' +
            '</div>' +
            // Not a live region: focus moves to the verdict, which announces it once.
            '<div class="quiz-feedback"></div>' +
            '<div class="quiz-actions" hidden></div>' +
          '</div>';
        if (focus) app.querySelector('.quiz-progress').focus();
      }

      function answer(choice, btn) {
        if (answered) return;
        answered = true;
        const q = qs[idx];
        const right = choice === q.answer;
        if (right) score++;

        app.querySelectorAll('.quiz-choice').forEach((b) => { b.disabled = true; });
        btn.setAttribute('aria-pressed', 'true');
        app.querySelector('.quiz-bar > span').style.width = pct(idx + 1) + '%';

        // Icon plus a word, so the verdict never relies on colour alone.
        const feedback = app.querySelector('.quiz-feedback');
        feedback.innerHTML =
          '<h4 class="quiz-verdict ' + (right ? 'quiz-verdict-ok' : 'quiz-verdict-bad') + '" tabindex="-1">' +
            icon(right ? 'i-check' : 'i-cross', 'quiz-verdict-ic') +
            '<span>' + (right ? 'Correct' : 'Not quite') + '</span></h4>' +
          '<p class="quiz-truth">The claim is ' + (q.answer ? 'true' : 'false') + '.</p>' +
          (q.explanation ? '<p class="quiz-expl">' + escText(q.explanation) + '</p>' : '');

        const href = q.url ? hrefFor(q.url) : '';
        const last = idx === qs.length - 1;
        const actions = app.querySelector('.quiz-actions');
        actions.innerHTML =
          (href
            ? '<a class="quiz-source" href="' + href + '" target="_blank" rel="noopener">Read the source' +
              icon('i-external', 'quiz-source-ic') + '<span class="quiz-sr"> (opens in a new tab)</span></a>'
            : '') +
          '<button type="button" class="quiz-btn quiz-next">' + (last ? 'See your score' : 'Next question') + '</button>';
        actions.hidden = false;

        feedback.querySelector('.quiz-verdict').focus();

        if (!q.url) return;
        const id = renderId;
        dashReady.then((ok) => {
          if (!ok || id !== renderId || !GD.hasItem(q.url)) return;
          const b = document.createElement('button');
          b.type = 'button';
          b.className = 'quiz-btn quiz-dash';
          b.textContent = 'Open in the dashboard';
          b.addEventListener('click', () => { GD.openItem(q.url, b); });
          // Before "Next" so the tab order stays: source, dashboard, next.
          actions.insertBefore(b, actions.querySelector('.quiz-next'));
        });
      }

      function renderEnd() {
        renderId++;
        app.innerHTML =
          '<div class="quiz-card quiz-end">' +
            '<div class="quiz-bar" aria-hidden="true"><span style="width:100%"></span></div>' +
            '<h3 class="quiz-score" tabindex="-1">You got ' + score + ' of ' + qs.length + ' right.</h3>' +
            '<p class="quiz-end-note">' + escText(scoreSentence(score, qs.length)) + '</p>' +
            '<button type="button" class="quiz-btn quiz-restart">Try again</button>' +
          '</div>';
        app.querySelector('.quiz-score').focus();
      }

      app.addEventListener('click', (e) => {
        const t = e.target.closest ? e.target.closest('button') : null;
        if (!t || !app.contains(t) || t.disabled) return;
        if (t.classList.contains('quiz-choice')) {
          answer(t.getAttribute('data-answer') === 'true', t);
        } else if (t.classList.contains('quiz-next')) {
          if (idx < qs.length - 1) { idx++; renderQuestion(true); } else renderEnd();
        } else if (t.classList.contains('quiz-restart')) {
          idx = 0;
          score = 0;
          renderQuestion(true);
        }
      });

      // No focus move on first render: don't pull the reader away on page load.
      renderQuestion(false);
      section.hidden = false;
      // A shared link to #quiz: the section was hidden when the browser looked for it, so scroll now.
      if (location.hash === '#quiz') section.scrollIntoView({block: 'start'});
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
