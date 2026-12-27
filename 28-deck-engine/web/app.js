/* Deck Engine web UI: slides rendered in the browser, inline editing, present mode and print-to-PDF. Vanilla JS.
 * Safety: every string from the API is inserted as text (h() / textContent), never as HTML.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab and sent as X-Session-Token.
 */
(function () {
  'use strict';
  var TOKEN_KEY = 'deck.session';
  var deckRequest = 0;
  var S = { token: '', status: null, decks: [], cur: null, d: null, idx: 0, present: false, pidx: 0, notes: false, startPresent: false };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) for (var k in props) {
      if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
      var v = props[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = String(v);
      else if (k.slice(0, 2) === 'on' && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else if (v === true) el.setAttribute(k, '');
      else el.setAttribute(k, String(v));
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'object' ? c : document.createTextNode(String(c)));
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(m, err) { var t = h('div', { class: 'toast' + (err ? ' err' : ''), text: m }); $('toasts').appendChild(t); setTimeout(function () { t.remove(); }, err ? 7000 : 4200); }
  function readHash() {
    var tok = '';
    window.location.hash.replace(/^#/, '').split('&').forEach(function (p) {
      var i = p.indexOf('='); if (i < 0) return;
      var k = p.slice(0, i), v = decodeURIComponent(p.slice(i + 1));
      if (k === 't') tok = v; if (k === 'd') S.cur = v; if (k === 's') S.idx = parseInt(v, 10) || 0; if (k === 'present') S.startPresent = true;
    });
    if (tok) { try { sessionStorage.setItem(TOKEN_KEY, tok); } catch (e) { /* memory only */ } }
    else { try { tok = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { tok = ''; } }
    if (window.location.hash && history.replaceState) history.replaceState(null, '', location.pathname);
    return tok;
  }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' }, cache: 'no-store' };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch(path, o).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error([d.error || ('HTTP ' + r.status)].concat(d.errors || []).join(' ')); return d; });
    }, function () { throw new Error('Cannot reach Deck Engine. Is run.py still running?'); });
  }
  function dpath(x) { return '/api/deck/' + encodeURIComponent(S.cur) + (x ? '/' + x : ''); }
  function visible() { return S.d ? S.d.slides.filter(function (s) { return !s.hidden; }) : []; }

  // ------------------------------------------------------------------ loading
  function loadAll() {
    return Promise.all([api('GET', '/api/status'), api('GET', '/api/decks')]).then(function (r) {
      S.status = r[0]; S.decks = r[1].decks;
      if (!S.cur || !S.decks.some(function (d) { return d.id === S.cur; })) S.cur = S.decks.length ? S.decks[0].id : null;
      renderRail(); return loadDeck();
    }).catch(function (e) { toast(e.message, true); });
  }
  function loadDeck() {
    if (!S.cur) { $('d-title').textContent = 'Create your first deck'; return Promise.resolve(); }
    var did = S.cur, request = ++deckRequest;
    S.d = null; clear($('current')); clear($('thumbs')); clear($('themes')); clear($('honesty')); clear($('facts'));
    ['btn-present','btn-export','btn-up','btn-down','btn-hide'].forEach(function (id) { $(id).disabled = true; });
    return api('GET', dpath()).then(function (d) {
      if (did !== S.cur || request !== deckRequest) return;
      ['btn-present','btn-export','btn-up','btn-down','btn-hide'].forEach(function (id) { $(id).disabled = false; });
      S.d = d; S.idx = Math.max(0, Math.min(S.idx, d.slides.length - 1)); render();
      if (S.startPresent) { S.startPresent = false; present(true); }
    }).catch(function (e) { toast(e.message, true); });
  }
  function refreshRail() { return api('GET', '/api/decks').then(function (r) { S.decks = r.decks; renderRail(); }); }

  // ------------------------------------------------------------------ chrome
  function renderRail() {
    $('company').textContent = S.status.company;
    $('ai-pill').textContent = S.status.ai === 'live' ? 'Claude: live' : S.status.ai === 'saved' ? 'Claude: saved demo answers' : 'Claude: off (plain deck)';
    $('btn-reset').hidden = !S.status.demo;
    $('btn-regen').textContent = S.status.ai === 'off' ? 'Rebuild deck' : 'Rewrite with Claude';
    var box = clear($('decks'));
    S.decks.forEach(function (d) {
      box.appendChild(h('button', { class: 'dcard' + (d.id === S.cur ? ' on' : ''), type: 'button', onclick: function () { S.cur = d.id; S.idx = 0; renderRail(); loadDeck(); } },
        h('div', { class: 't', text: d.title }),
        h('div', { class: 'm' }, h('span', { class: 'dot ' + d.status }), d.type_name),
        h('div', { class: 'm', text: d.period + ' · ' + d.slides + ' slides' + (d.honesty ? ' · ' + d.honesty + ' honesty flag(s)' : '') })));
    });
  }
  function render() {
    var d = S.d;
    $('d-meta').textContent = d.type_name + (d.client ? ' · ' + d.client : '') + ' · ' + d.period;
    $('d-title').textContent = d.title;
    var rag = $('rag'); rag.className = 'rag ' + d.status; rag.textContent = d.status; rag.title = d.status_why;
    var th = clear($('thumbs'));
    d.slides.forEach(function (s, i) {
      var b = h('button', { class: 'thumb' + (i === S.idx ? ' on' : '') + (s.hidden ? ' off' : ''), type: 'button', title: s.title,
        onclick: function () { S.idx = i; render(); } }, h('span', { class: 'n', text: String(i + 1) }), slideEl(s, false));
      th.appendChild(b);
    });
    var cur = d.slides[S.idx];
    add(clear($('current')), slideEl(cur, true));
    $('slide-pos').textContent = 'Slide ' + (S.idx + 1) + ' of ' + d.slides.length + (cur.hidden ? ' (hidden)' : '');
    $('btn-hide').textContent = cur.hidden ? 'Show slide' : 'Hide slide';
    var tw = clear($('themes'));
    S.status.themes.forEach(function (t) {
      tw.appendChild(h('button', { class: 'sw ' + t + (d.theme === t ? ' on' : ''), type: 'button', title: t, 'aria-label': 'Theme ' + t,
        onclick: function () { api('POST', dpath('arrange'), { theme: t }).then(loadDeck); } }));
    });
    renderHonesty(); renderFacts();
  }
  function renderHonesty() {
    var d = S.d, box = clear($('honesty'));
    box.appendChild(h('h3', { text: 'Anti-spin guard' }));
    if (!d.honesty.length) box.appendChild(h('div', { class: 'guard-ok' }, '✓ No rule flags in the draft. Review sources, unassigned owners and hidden slides before presenting.'));
    else {
      box.appendChild(h('div', { class: 'guard-bad', text: d.honesty.length + ' problem(s) in the deck as it stands' }));
      d.honesty.forEach(function (f) { box.appendChild(h('div', { class: 'find', text: f })); });
      box.appendChild(h('div', { class: 'row-end' }, h('button', { class: 'btn primary small', type: 'button', text: 'Apply honest fixes', onclick: function () {
        api('POST', dpath('fix'), {}).then(function (r) { toast(r.checks.length + ' fix(es) applied.'); loadDeck(); refreshRail(); });
      } })));
    }
    var first = (d.spin && d.spin.first_draft) || [];
    if (first.length || d.checks.length) box.appendChild(h('div', { class: 'by', text: 'What the guard caught and fixed' }));
    d.checks.forEach(function (c) { box.appendChild(h('div', { class: 'fixed', text: c })); });
    if (d.note) box.appendChild(h('div', { class: 'find', text: d.note }));
    if (d.injection_flags.length) box.appendChild(h('div', { class: 'find', text: 'Prompt-injection guard: notes ' + d.injection_flags.map(function (f) { return f.where; }).join(', ') + ' contain text aimed at an AI; treated as data only.' }));
    box.appendChild(h('div', { class: 'by', text: 'Words by ' + d.by + ' · ' + d.generated_at + '. Numbers on the metric and timeline slides come straight from your facts.' }));
  }
  function verdictCls(m) { return m.miss ? 'bad' : m.win ? 'good' : 'flat'; }
  function renderFacts() {
    var d = S.d, box = clear($('facts'));
    if (d.metrics.length) {
      var t = h('table', { class: 'ft' }, h('tr', null, h('th', { text: 'Metric' }), h('th', { text: 'Now' }), h('th', { text: 'Before' }), h('th', { text: '' })));
      d.metrics.forEach(function (m) {
        t.appendChild(h('tr', null, h('td', { text: m.name }), h('td', { class: 'v', text: m.now_f }), h('td', { class: 'v', text: m.before_f }),
          h('td', null, h('span', { class: 'verdict ' + verdictCls(m), text: m.verdict }))));
      });
      box.appendChild(t);
    }
    d.items.forEach(function (i) {
      box.appendChild(h('div', { class: 'note-row' }, h('b', { text: i.id }), h('span', { class: 'sec-tag', text: i.section }), i.text,
        i.owner ? ' (owner: ' + i.owner + ')' : '', i.vague ? ' [vague: left out]' : ''));
    });
  }

  // ------------------------------------------------------------------ slide rendering
  function ed(editable, tag, cls, text, path) {
    var el = h(tag, { class: cls, text: text });
    if (editable && path) {
      var editPath = dpath('edit');
      el.setAttribute('contenteditable', 'true');
      el.setAttribute('spellcheck', 'true');
      el.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); el.blur(); } if (e.key === 'Escape') { el.textContent = text; el.blur(); } });
      el.addEventListener('blur', function () {
        var v = el.textContent.trim();
        if (v === text) return;
        var body = { value: v }; for (var k in path) body[k] = path[k];
        api('POST', editPath, body).then(function (r) {
          toast(r.honesty.length ? 'Saved. The anti-spin guard flagged ' + r.honesty.length + ' problem(s).' : 'Saved. No rule flags detected.', r.honesty.length > 0);
          loadDeck(); refreshRail();
        }).catch(function (er) { toast(er.message, true); });
      });
    }
    return el;
  }
  function foot(s) {
    return h('div', { class: 'sl-foot' }, h('span', { text: S.d.title + ' · ' + S.d.period }), h('span', { text: S.d.client || S.status.company }));
  }
  function slideEl(s, editable) {
    var d = S.d, kind = s.kind;
    var wrap = h('div', { class: 'slide ' + d.theme + ' k-' + kind });
    var sl = h('div', { class: 'sl' });
    wrap.appendChild(sl);
    if (kind === 'title') {
      sl.appendChild(h('div', { class: 'bar-acc' }));
      sl.appendChild(h('div', { class: 'sl-kicker', text: d.type_name }));
      sl.appendChild(h('div', { class: 'big', text: s.title }));
      sl.appendChild(h('div', { class: 'subt', text: d.period }));
      sl.appendChild(h('div', { class: 'meta', text: s.meta }));
      wrap.appendChild(h('div', { class: 'orb' }));
      return wrap;
    }
    if (kind === 'close') {
      sl.appendChild(h('div', { class: 'bar-acc' }));
      sl.appendChild(ed(editable, 'div', 'big', s.title, { field: 'closing' }));
      sl.appendChild(h('div', { class: 'subt', text: s.meta }));
      wrap.appendChild(h('div', { class: 'orb' }));
      return wrap;
    }
    sl.appendChild(h('div', { class: 'sl-kicker', text: d.type_name + ' · ' + d.period }));
    sl.appendChild(h('div', { class: 'sl-title', text: s.title }));
    if (kind === 'summary') {
      sl.appendChild(h('div', { class: 'ragpill ' + s.rag }, h('i'), 'Overall ' + s.rag, h('span', { text: ' · ' + s.rag_why })));
      sl.appendChild(ed(editable, 'div', 'headline', d.content.headline, { field: 'headline' }));
      var ul = h('ul', { class: 'points' });
      s.points.forEach(function (p, i) { ul.appendChild(ed(editable, 'li', '', p, { section: 'summary_points', index: i })); });
      sl.appendChild(ul);
    } else if (kind === 'metrics') {
      var g = h('div', { class: 'mgrid' + (s.metrics.length === 4 ? ' n4' : '') });
      s.metrics.forEach(function (m) {
        var mx = Math.max(m.now || 0, m.before || 0, m.plan || 0) || 1;
        var bar = h('div', { class: 'mbar' }, h('i'));
        bar.firstChild.style.width = Math.max(2, (m.now || 0) / mx * 100) + '%';
        if (m.plan !== null && m.plan !== undefined) { var pb = h('b', { title: 'plan' }); pb.style.left = (m.plan / mx * 100) + '%'; bar.appendChild(pb); }
        var delta = m.change === null ? '' : (m.change > 0 ? '▲ ' : m.change < 0 ? '▼ ' : '■ ') + 'from ' + m.before_f;
        g.appendChild(h('div', { class: 'mcard ' + verdictCls(m) }, h('span', { class: 'tag', text: m.verdict }), h('div', { class: 'mn', text: m.name }),
          h('div', { class: 'mv', text: m.now_f }), h('div', { class: 'md', text: delta + (m.plan_f ? ' · plan ' + m.plan_f : '') }), bar));
      });
      sl.appendChild(g);
    } else if (kind === 'list') {
      var bl = h('ul', { class: 'bl tone-' + s.tone + (s.items.length > 5 ? ' dense' : '') });
      s.items.forEach(function (it, i) {
        bl.appendChild(h('li', null, h('span', { class: 'ic', text: s.tone === 'good' ? '✓' : '!' }),
          ed(editable, 'span', '', it.text, { section: s.section, index: i, field: 'text' }), h('span', { class: 'src', text: it.source })));
      });
      if (!s.items.length) bl.appendChild(h('li', null, h('span'), h('span', { text: 'Nothing this period.' })));
      sl.appendChild(bl);
    } else if (kind === 'risks') {
      var t = h('table', { class: 'rtable' }, h('tr', null, h('th', { text: 'Risk' }), h('th', { text: 'Owner' }), h('th', { text: 'What we are doing' })));
      s.items.forEach(function (r, i) {
        t.appendChild(h('tr', null, h('td', null, ed(editable, 'span', '', r.risk, { section: 'risks', index: i, field: 'risk' })),
          h('td', { class: 'own' + (r.owner === 'to be agreed' ? ' tba' : '') }, ed(editable, 'span', '', r.owner, { section: 'risks', index: i, field: 'owner' })),
          h('td', null, ed(editable, 'span', '', r.mitigation, { section: 'risks', index: i, field: 'mitigation' }))));
      });
      sl.appendChild(t);
    } else if (kind === 'timeline') {
      var tl = h('div', { class: 'tl' }, h('div', { class: 'tl-line' }));
      tl.style.gridTemplateColumns = 'repeat(' + s.items.length + ', 1fr)';
      s.items.forEach(function (m) {
        var st = m.actual ? (m.actual <= m.planned ? 'done' : 'late') : (m.forecast && m.forecast > m.planned ? 'slip' : 'todo');
        var dates = m.actual ? [h('div', { class: 'tl-d', text: 'done ' + m.actual.slice(5) }), h('div', { class: 'tl-d', text: 'plan ' + m.planned.slice(5) })]
          : [h('div', { class: 'tl-d', text: 'forecast ' + (m.forecast || m.planned).slice(5) }), h('div', { class: 'tl-d', text: 'plan ' + m.planned.slice(5) })];
        tl.appendChild(h('div', { class: 'tl-item ' + st }, h('div', { class: 'tl-dot' }), h('div', { class: 'tl-name', text: m.name }), dates,
          h('div', { class: 'tl-d', text: m.owner })));
      });
      sl.appendChild(tl);
      var lg = h('div', { class: 'tl-legend' });
      [['done', 'Done on time'], ['late', 'Done late'], ['slip', 'Forecast late'], ['todo', 'On plan']].forEach(function (x) {
        var i = h('i'); i.className = ''; lg.appendChild(h('span', { class: 'tl-item ' + x[0] }, i, x[1]));
      });
      lg.querySelectorAll('i').forEach(function (i, n) { i.style.background = ['#3ccf8e', '#ffb938', '#ff6b81', '#8a96a8'][n]; });
      sl.appendChild(lg);
    } else if (kind === 'asks') {
      var a = h('div', { class: 'asks' });
      s.items.forEach(function (x, i) {
        a.appendChild(h('div', { class: 'ask' }, ed(editable, 'div', 'q', x.ask, { section: 'asks', index: i, field: 'ask' }),
          h('div', { class: 'w', text: [x.who, x.by_when ? 'by ' + x.by_when : ''].filter(Boolean).join(' · ') })));
      });
      sl.appendChild(a);
    }
    sl.appendChild(foot(s));
    return wrap;
  }

  // ------------------------------------------------------------------ present + print
  function present(on) {
    S.present = on;
    $('present').hidden = !on;
    if (on) {
      var vis = visible(), cur = S.d.slides[S.idx];
      S.pidx = Math.max(0, vis.indexOf(cur));
      showPresent();
      if (document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(function () { /* stays windowed */ });
    } else if (document.fullscreenElement && document.exitFullscreen) { document.exitFullscreen().catch(function () {}); }
  }
  function showPresent() {
    var vis = visible(); if (!vis.length) return;
    S.pidx = Math.max(0, Math.min(S.pidx, vis.length - 1));
    var s = vis[S.pidx];
    add(clear($('present-stage')), slideEl(s, false));
    $('present-pos').textContent = (S.pidx + 1) + ' / ' + vis.length;
    var notes = s.notes || (s.kind === 'summary' ? S.d.status_why : s.kind === 'list' ? s.items.map(function (i) { return i.text + ' (' + i.source + ')'; }).join(' · ') : '');
    $('present-notes').textContent = 'Notes: ' + (notes || 'none');
    $('present-notes').hidden = !S.notes;
  }
  function printDeck() {
    var area = clear($('print-area'));
    visible().forEach(function (s) { area.appendChild(slideEl(s, false)); });
    window.print();
  }
  function download(kind) {
    api('GET', dpath('export/' + kind)).then(function (r) {
      var url = URL.createObjectURL(new Blob([r.content], { type: r.mime }));
      var a = h('a', { href: url, download: r.filename }); document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 2000); toast('Saved ' + r.filename + '.');
    }).catch(function (e) { toast(e.message, true); });
  }

  // ------------------------------------------------------------------ new deck
  function newDeck() {
    var chosen = 'steerco', types = h('div', { class: 'types' });
    Object.keys(S.status.types).forEach(function (k) {
      types.appendChild(h('button', { class: 'typec' + (k === chosen ? ' on' : ''), type: 'button', 'data-k': k, text: S.status.types[k], onclick: function () {
        chosen = k; types.querySelectorAll('.typec').forEach(function (x) { x.classList.toggle('on', x.dataset.k === k); }); } }));
    });
    var f = {}; ['title', 'client', 'period', 'prev_period', 'presenter', 'team'].forEach(function (k) { f[k] = h('input'); });
    f.metrics = h('textarea', { rows: '5', placeholder: 'name,unit,now,before,plan,better\nRevenue,$,142000,131500,140000,up' });
    f.notes = h('textarea', { rows: '9', placeholder: 'wins\n- Dashboard live on staging\nmisses\n- Integration slipped two weeks\nrisks\n- Vendor rate limits. owner: Leo Martins. mitigation: caching\nasks\n- Approve the change order by Nov 20' });
    var mfile = h('input', { type: 'file', accept: '.csv' });
    mfile.addEventListener('change', function () { var x = mfile.files[0]; if (!x) return; var rd = new FileReader(); rd.onload = function () { f.metrics.value = rd.result; }; rd.readAsText(x); });
    add(clear($('modal-body')), [h('h2', { text: 'New deck' }), h('div', { class: 'form' }, types,
      h('label', null, 'Title', f.title), h('label', null, 'Client (blank for internal)', f.client), h('label', null, 'Period', f.period),
      h('label', null, 'Compared with', f.prev_period), h('label', null, 'Presenter', f.presenter), h('label', null, 'Team (names, comma-separated)', f.team),
      h('label', { class: 'full' }, 'Numbers (CSV) ', h('a', { href: '/templates/metrics_template.csv', text: 'template' }), f.metrics, mfile),
      h('label', { class: 'full' }, 'Rough notes with headings wins / misses / risks / asks ', h('a', { href: '/templates/notes_template.md', text: 'template' }), f.notes)),
      h('div', { class: 'row-end' }, h('button', { class: 'btn primary', type: 'button', text: 'Build the deck', onclick: function () {
        var b = { type: chosen, metrics_csv: f.metrics.value, notes: f.notes.value };
        ['title', 'client', 'period', 'prev_period', 'presenter', 'team'].forEach(function (k) { b[k] = f[k].value; });
        this.disabled = true;
        api('POST', '/api/decks', b).then(function (r) { $('modal').hidden = true; S.cur = r.id; S.idx = 0; loadAll(); toast('Deck built.'); (r.errors || []).forEach(function (x) { toast(x, true); }); })
          .catch(function (e) { toast(e.message, true); }).then(function () { /* button is gone or re-enabled below */ });
        var btn = this; setTimeout(function () { btn.disabled = false; }, 1500);
      } }))]);
    $('modal').hidden = false;
  }

  // ------------------------------------------------------------------ wiring
  function move(delta) {
    var keys = S.d.slides.map(function (s) { return s.key; }), j = S.idx + delta;
    if (j < 0 || j >= keys.length) return;
    var t = keys[S.idx]; keys[S.idx] = keys[j]; keys[j] = t;
    api('POST', dpath('arrange'), { order: keys }).then(function () { S.idx = j; return loadDeck(); });
  }
  function wire() {
    $('btn-new').addEventListener('click', newDeck);
    $('btn-reset').addEventListener('click', function () { api('POST', '/api/reset', {}).then(function () { toast('Demo reset.'); S.idx = 0; loadAll(); }); });
    $('btn-regen').addEventListener('click', function () {
      var b = this; b.disabled = true;
      api('POST', dpath('generate'), {}).then(function (r) { toast('Deck written by ' + r.by + (r.checks.length ? '; the guard fixed ' + r.checks.length + ' thing(s).' : '.')); if (r.note) toast(r.note, true); return loadDeck(); })
        .catch(function (e) { toast(e.message, true); }).then(function () { b.disabled = false; refreshRail(); });
    });
    $('btn-present').addEventListener('click', function () { present(true); });
    $('btn-up').addEventListener('click', function () { move(-1); });
    $('btn-down').addEventListener('click', function () { move(1); });
    $('btn-hide').addEventListener('click', function () {
      var hidden = S.d.slides.filter(function (s, i) { return i === S.idx ? !s.hidden : s.hidden; }).map(function (s) { return s.key; });
      api('POST', dpath('arrange'), { hidden: hidden }).then(loadDeck).then(refreshRail);
    });
    $('btn-export').addEventListener('click', function (e) { e.stopPropagation(); $('export-menu').hidden = !$('export-menu').hidden; });
    $('btn-print').addEventListener('click', function () { $('export-menu').hidden = true; printDeck(); });
    document.querySelectorAll('[data-export]').forEach(function (x) { x.addEventListener('click', function () { $('export-menu').hidden = true; download(x.dataset.export); }); });
    document.addEventListener('click', function (e) { if (!$('export-menu').contains(e.target)) $('export-menu').hidden = true; });
    $('modal').addEventListener('click', function (e) { if (e.target === $('modal') || e.target.hasAttribute('data-close')) $('modal').hidden = true; });
    $('present').addEventListener('click', function () { S.pidx += 1; if (S.pidx >= visible().length) present(false); else showPresent(); });
    document.addEventListener('fullscreenchange', function () { if (!document.fullscreenElement && S.present) present(false); });
    document.addEventListener('keydown', function (e) {
      if (S.present) {
        if (e.key === 'ArrowRight' || e.key === ' ' || e.key === 'PageDown') { S.pidx += 1; showPresent(); }
        if (e.key === 'ArrowLeft' || e.key === 'PageUp') { S.pidx -= 1; showPresent(); }
        if (e.key === 'n' || e.key === 'N') { S.notes = !S.notes; showPresent(); }
        if (e.key === 'Escape') present(false);
        return;
      }
      if (e.target.isContentEditable || e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
      if (!S.d) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') { S.idx = Math.min(S.d.slides.length - 1, S.idx + 1); render(); }
      if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') { S.idx = Math.max(0, S.idx - 1); render(); }
      if (e.key === 'p') present(true);
      if (e.key === 'Escape') $('modal').hidden = true;
    });
  }

  S.token = readHash();
  wire();
  if (!S.token) toast('Open the link printed by run.py (it carries the session key).', true);
  else loadAll();
})();
