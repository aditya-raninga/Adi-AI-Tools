/* Team Pulse web UI. Vanilla JS, no dependencies.
 * Every string from the API is inserted as text (textContent via h()); innerHTML is never used.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab only,
 * and is sent as X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'teampulse.session';
  var S = { token: '', view: 'team', overview: null, status: null, person: null, personTab: 'overview', oneId: null, recog: null, privacy: null };
  var TITLES = { team: 'Team', oneonones: '1:1 prep', recognition: 'Recognition', growth: 'Growth', trends: 'Trends', privacy: 'Privacy' };
  var SUGGEST = ['Who needs support this week?', 'Who should I thank this week?', 'How is the team trending?', 'What is blocking the team?'];
  var PALETTE = ['#ff9f5a', '#7fd6a4', '#9ec5ff', '#f7a6d6', '#ffd166', '#c6a8ff', '#6fd3d0', '#f4a3a3'];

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
    if (typeof c === 'string' || typeof c === 'number') { el.appendChild(document.createTextNode(String(c))); return; }
    el.appendChild(c);
  }
  var viewSeq = 0, personSeq = 0, askSeq = 0;
  var noteWrites = Object.create(null);
  function saveNote(p, text) {
    p.note = text;
    noteWrites[p.id] = (noteWrites[p.id] || Promise.resolve()).catch(function () {}).then(function () {
      return api('note/' + encodeURIComponent(p.id), { text: text });
    });
    noteWrites[p.id].catch(function (e) { toast('Note not saved: ' + e.message); });
    return noteWrites[p.id];
  }
  var SVGNS = 'http://www.w3.org/2000/svg';
  function s(tag, attrs) {
    var el = document.createElementNS(SVGNS, tag);
    for (var k in attrs) if (k === 'text') el.textContent = attrs[k]; else el.setAttribute(k, attrs[k]);
    for (var i = 2; i < arguments.length; i++) if (arguments[i]) el.appendChild(arguments[i]);
    return el;
  }
  function put(el) { for (var i = 1; i < arguments.length; i++) add(el, arguments[i]); return el; }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(msg) { var t = $('toast'); t.textContent = msg; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(function () { t.hidden = true; }, 2600); }

  function api(path, body) {
    var opts = { method: body ? 'POST' : 'GET', headers: { 'X-Session-Token': S.token } };
    if (body) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch('/api/' + path, opts).then(function (r) {
      return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; });
    });
  }

  function colorFor(id) { var n = 0; for (var i = 0; i < id.length; i++) n = (n * 31 + id.charCodeAt(i)) % 997; return PALETTE[n % PALETTE.length]; }
  function avatar(p) { var a = h('div', { class: 'avatar', text: p.initials || '?' }); a.style.background = colorFor(p.id); return a; }
  function bandColor(b) { return b === 'Overloaded' ? 'var(--over)' : b === 'Stretched' ? 'var(--stretched)' : 'var(--steady)'; }
  function fmtDate(iso) {
    if (!iso) return '';
    var d = new Date(iso.slice(0, 10) + 'T12:00:00Z');
    return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', timeZone: 'UTC' });
  }
  function fmtDay(iso) {
    var d = new Date(iso.slice(0, 10) + 'T12:00:00Z');
    return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' });
  }

  function ring(value, band) {
    var r = 22, c = 2 * Math.PI * r;
    var fg = s('circle', { cx: 27, cy: 27, r: r, stroke: bandColor(band), 'stroke-dasharray': (c * value / 100) + ' ' + c });
    return h('div', { class: 'ring', title: 'Load index ' + value + ' of 100' }, s('svg', { viewBox: '0 0 54 54' }, s('circle', { cx: 27, cy: 27, r: r, class: 'bg' }), fg), h('b', { text: value }));
  }
  function spark(values) {
    var w = 120, hgt = 30, max = 100, n = values.length;
    var pts = values.map(function (v, i) { return [i * (w - 4) / (n - 1) + 2, hgt - 3 - (v / max) * (hgt - 6)]; });
    var d = pts.map(function (p, i) { return (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join(' ');
    var area = d + ' L' + pts[n - 1][0] + ' ' + hgt + ' L' + pts[0][0] + ' ' + hgt + ' Z';
    return s('svg', { class: 'spark', viewBox: '0 0 ' + w + ' ' + hgt }, s('path', { d: area, class: 'area' }), s('path', { d: d }));
  }
  /* line or bar chart: series = [{values, cls, kind}] */
  function chart(labels, series, opts) {
    opts = opts || {};
    var W = opts.w || 560, H = 160, L = 34, B = 22, T = 10, R = 26;
    var all = []; series.forEach(function (sr) { sr.values.forEach(function (v) { if (v !== null) all.push(v); }); });
    var max = opts.max || Math.max(1, Math.max.apply(null, all.concat([0])) * 1.15);
    var x = function (i) { return L + (labels.length === 1 ? 0 : i * (W - L - R) / (labels.length - 1)); };
    var y = function (v) { return T + (H - T - B) * (1 - v / max); };
    var g = s('svg', { class: 'chart', viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': opts.label || 'chart' });
    for (var k = 0; k <= 3; k++) {
      var val = max * k / 3, yy = y(val);
      g.appendChild(s('line', { x1: L, x2: W - R, y1: yy, y2: yy, class: 'grid-l' }));
      g.appendChild(s('text', { x: 2, y: yy + 3, text: opts.pct ? Math.round(val * 100) + '%' : (val >= 10 ? Math.round(val) : val.toFixed(1)) }));
    }
    labels.forEach(function (lb, i) { g.appendChild(s('text', { x: x(i) - 14, y: H - 6, text: lb })); });
    series.forEach(function (sr) {
      if (sr.kind === 'bar') {
        var bw = (W - L - R) / labels.length * 0.5;
        sr.values.forEach(function (v, i) { if (v === null) return; g.appendChild(s('rect', { x: x(i) - bw / 2, y: y(v), width: bw, height: Math.max(0, H - B - y(v)), rx: 3, class: 'bar ' + (sr.cls || '') })); });
        return;
      }
      var pts = []; sr.values.forEach(function (v, i) { if (v !== null) pts.push([x(i), y(v)]); });
      if (!pts.length) return;
      var d = pts.map(function (p, i) { return (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1); }).join(' ');
      if (!sr.cls) g.appendChild(s('path', { d: d + ' L' + pts[pts.length - 1][0] + ' ' + (H - B) + ' L' + pts[0][0] + ' ' + (H - B) + ' Z', class: 'area' }));
      g.appendChild(s('path', { d: d, class: sr.cls || 'ln' }));
      if (!sr.cls) pts.forEach(function (p) { g.appendChild(s('circle', { cx: p[0], cy: p[1], r: 3.5, class: 'pt' })); });
    });
    return g;
  }

  // ------------------------------------------------------------------ views
  function setView(v) {
    closeDrawer();
    S.view = v;
    Array.prototype.forEach.call($('nav').querySelectorAll('button'), function (b) { b.classList.toggle('active', b.getAttribute('data-view') === v); });
    $('view-title').textContent = TITLES[v];
    render();
  }

  function render() {
    viewSeq++;
    var o = S.overview; if (!o) return;
    $('view-sub').textContent = 'Week of ' + fmtDate(o.latest_week) + ' · ' + o.people.length + ' people';
    var v = clear($('view'));
    if (S.view === 'team') return renderTeam(v, o);
    if (S.view === 'oneonones') return renderOnes(v, o);
    if (S.view === 'recognition') return renderRecognition(v);
    if (S.view === 'growth') return renderGrowth(v, o);
    if (S.view === 'trends') return renderTrends(v, o);
    if (S.view === 'privacy') return renderPrivacy(v);
  }

  function renderTeam(v, o) {
    var t = o.team, cur = t.current, total = o.people.length || 1;
    var bands = h('div', { class: 'bands' });
    ['Steady', 'Stretched', 'Overloaded'].forEach(function (b) { var sp = h('span', { class: 'b-' + b }); sp.style.width = (100 * t.bands[b] / total) + '%'; bands.appendChild(sp); });
    v.appendChild(h('div', { class: 'hero' },
      h('div', { class: 'card headline' }, h('div', { class: 'label', text: o.ai === 'off' ? 'This week' : 'This week · written with Claude' }), h('p', { text: o.headline })),
      h('div', { class: 'card stat' }, h('div', { class: 'num', text: cur.avg_load }), h('div', { class: 'lbl', text: 'Average load index' }),
        h('div', { class: 'delta', text: (t.change_load >= 0 ? '▲ ' : '▼ ') + Math.abs(t.change_load) + ' on the week before' }), bands,
        h('div', { class: 'legend' }, ['Steady', 'Stretched', 'Overloaded'].map(function (b) { return h('span', null, h('span', { class: 'dot b-' + b }), b + ' ' + t.bands[b]); }))),
      h('div', { class: 'card stat' }, h('div', { class: 'num', text: Math.round(cur.after_hours_share * 100) + '%' }), h('div', { class: 'lbl', text: 'Team after-hours share' }),
        h('div', { class: 'delta', text: cur.blocked_days + ' blocked day(s) across the team' })),
      h('div', { class: 'card stat' }, h('div', { class: 'num', text: cur.pulse_energy === null ? '–' : cur.pulse_energy + '/5' }), h('div', { class: 'lbl', text: 'Shared check-in energy' }),
        h('div', { class: 'delta', text: cur.pulse_energy === null ? 'Shown when 3+ people share' : cur.pulse_answers + ' people shared · ' + cur.recognition + ' kudos last week' }))
    ));
    var needs = o.flags.filter(function (f) { return f.severity !== 'celebrate'; });
    var wins = o.flags.filter(function (f) { return f.severity === 'celebrate'; });
    v.appendChild(h('div', { class: 'card', style: null },
      h('h2', null, 'Who could use support', h('span', { class: 'count', text: needs.length + ' signals' })),
      needs.length ? h('div', { class: 'strip' }, needs.map(flagCard)) : h('div', { class: 'empty', text: 'Nobody shows strong load signals this week.' }),
      wins.length ? h('h2', { style: null }, h('span', { text: 'Worth celebrating' })) : null,
      wins.length ? h('div', { class: 'strip' }, wins.map(flagCard)) : null));
    var wrap = h('div', { class: 'people' });
    o.people.forEach(function (p) { wrap.appendChild(personCard(p)); });
    v.appendChild(h('h2', { class: 'section-title', text: 'Everyone, highest load first' }));
    v.appendChild(wrap);
  }
  function flagCard(f) {
    var person = S.overview.people.filter(function (p) { return p.id === f.person; })[0];
    return h('button', { class: 'flag ' + f.severity, type: 'button', onclick: function () { openPerson(f.person); } },
      h('span', { class: 'bar' }), h('div', null, h('div', { class: 't', text: f.headline }), h('div', { class: 'd', text: f.detail })), person ? null : null);
  }
  function personCard(p) {
    var sg = p.signals;
    function cell(v, k, warn) { return h('div', { class: warn ? 'warn' : '' }, h('div', { class: 'v', text: v }), h('div', { class: 'k', text: k })); }
    return h('button', { class: 'person', type: 'button', onclick: function () { openPerson(p.id); } },
      h('div', { class: 'person-head' }, avatar(p), h('div', null, h('div', { class: 'n', text: p.name }), h('div', { class: 'r', text: p.role })), ring(p.load_index, p.band)),
      h('div', { class: 'sig' },
        cell(sg.open_points + '/' + sg.capacity, 'points / capacity', sg.open_points >= sg.capacity * 1.5),
        cell(sg.after_hours_pct + '%', 'after hours', sg.after_hours_pct > 25),
        cell(sg.blocked_days + 'd', 'blocked', sg.blocked_days >= 4),
        cell(sg.meeting_hours + 'h', 'meetings', sg.meeting_hours > 20),
        cell(sg.projects, 'projects', sg.projects >= 3),
        cell(p.days_since_break + 'd', 'since a break', p.days_since_break >= 90)),
      p.support_note ? h('div', { class: 'note', text: p.support_note }) : null,
      h('div', { class: 'mini-flags' }, p.flags.slice(0, 3).map(function (f) { return h('span', { class: 'chip ' + f.severity, text: f.kind.replace('_', ' ') }); })),
      h('div', { class: 'person-foot' }, h('span', { class: 'band-tag t-' + p.band, text: p.band + (p.trend ? (p.trend > 0 ? ' ▲' : ' ▼') + Math.abs(p.trend) : '') }), spark(p.spark)));
  }

  function renderOnes(v, o) {
    if (!S.oneId && o.upcoming.length) S.oneId = o.upcoming[0].id;
    var list = h('div', { class: 'list' }, o.upcoming.map(function (u) {
      var p = o.people.filter(function (x) { return x.id === u.id; })[0];
      return h('button', { class: S.oneId === u.id ? 'active' : '', type: 'button', onclick: function () { S.oneId = u.id; render(); } },
        avatar(p), h('div', null, h('div', { text: u.name }), h('div', { class: 'r t-' + u.band, text: u.band, style: null })),
        h('div', { class: 'date' }, h('div', { text: fmtDay(u.date) }), h('div', { text: u.items + ' items' })));
    }));
    var right = h('div', { class: 'card' }, h('div', { class: 'loading', text: 'Preparing the agenda…' }));
    v.appendChild(h('div', { class: 'two' }, h('div', null, h('h2', { class: 'section-title', text: 'Upcoming 1:1s' }), list), right));
    var seq = viewSeq, id = S.oneId;
    if (id) Promise.resolve(noteWrites[id]).then(function () { return api('person/' + encodeURIComponent(id)); }).then(function (p) {
      if (seq !== viewSeq || S.oneId !== id) return;
      clear(right); right.appendChild(agendaBlock(p, true));
    }).catch(function (e) { if (seq === viewSeq) toast(e.message); });
  }

  function agendaBlock(p, withHeader) {
    var box = h('div');
    if (withHeader) put(box, h('div', { class: 'drawer-top' }, avatar(p), h('div', null, h('h2', { text: '1:1 with ' + p.name }), h('div', { class: 'r', text: (p.next_one_on_one ? fmtDay(p.next_one_on_one) + ' · ' : '') + 'load ' + p.load_index + ' (' + p.band + ')' })),
      h('button', { class: 'btn small close', type: 'button', onclick: function () { openPerson(p.id); } }, 'Open profile')));
    if (p.support_note) put(box, h('div', { class: 'note', text: p.support_note }));
    if (p.agenda_opener) put(box, h('div', { class: 'section-title', text: 'Opening line' }), h('div', { class: 'opener', text: p.agenda_opener }));
    var ag = h('div', { class: 'agenda' }), sec = '';
    var order = ['Check-in', 'Unblock', 'Workload', 'Wellbeing', 'Recognition', 'Growth', 'Follow-ups'];
    var items = p.agenda.slice();
    items.forEach(function (it) {
      if (it.section !== sec) { sec = it.section; ag.appendChild(h('div', { class: 'sec', text: sec })); }
      var cb = h('input', { type: 'checkbox', checked: it.done, 'aria-label': 'Covered' });
      var row = h('label', { class: 'item' + (it.done ? ' done' : '') }, cb,
        h('div', null, h('div', { class: 'txt' }, it.text, it.by_claude ? h('span', { class: 'ai', text: 'AI wording' }) : null), it.why ? h('div', { class: 'why', text: it.why }) : null));
      cb.addEventListener('change', function () {
        it.done = cb.checked;
        row.classList.toggle('done', cb.checked);
        api('agenda/' + encodeURIComponent(it.id), { done: cb.checked }).catch(function (e) { toast(e.message); });
      });
      ag.appendChild(row);
    });
    void order;
    put(box, h('div', { class: 'section-title', text: 'Agenda' }), ag);
    var ta = h('textarea', { placeholder: 'Private notes for this 1:1 (stay on this computer)…' });
    ta.value = p.note || '';
    ta.addEventListener('input', function () { saveNote(p, ta.value); });
    put(box, h('div', { class: 'section-title', text: 'My notes' }), ta);
    put(box, h('div', { class: 'row', style: null },
      h('button', { class: 'btn primary small', type: 'button', onclick: function () {
        Promise.resolve(noteWrites[p.id]).then(function () { return api('export/' + encodeURIComponent(p.id), {}); }).then(function (r) { window.open(r.url, '_blank', 'noopener'); toast('Agenda exported as Markdown'); }).catch(function (e) { toast(e.message); });
      } }, 'Export agenda (.md)'),
      h('button', { class: 'btn small', type: 'button', onclick: function () {
        var txt = p.agenda.map(function (i) { return '- ' + i.text; }).join('\n');
        copy(txt);
      } }, 'Copy as text')));
    return box;
  }
  function copy(txt) {
    if (navigator.clipboard) navigator.clipboard.writeText(txt).then(function () { toast('Copied'); }, function () { toast('Copy failed'); });
    else toast('Clipboard not available');
  }

  function renderRecognition(v) {
    var seq = viewSeq;
    var go = function (r) {
      if (seq !== viewSeq) return;
      var o = S.overview;
      v.appendChild(h('div', { class: 'grid', style: null },
        h('div', { class: 'card' }, h('h2', null, 'Quiet achievers', h('span', { class: 'count', text: 'delivering, but not thanked lately' })),
          r.quiet.length ? h('div', { class: 'strip' }, r.quiet.map(flagCard)) : h('div', { class: 'empty', text: 'Everyone delivering has been recognised recently.' })),
        h('div', { class: 'card' }, h('h2', { text: 'Recognition received (last 8 weeks)' }),
          chart(r.counts.map(function (c) { return c.name.split(' ')[0]; }), [{ values: r.counts.map(function (c) { return c.count; }), kind: 'bar' }], { label: 'recognition per person', w: 1200 }))));
      v.appendChild(h('h2', { class: 'section-title', text: 'Recognition wall' }));
      v.appendChild(h('div', { class: 'kudos' }, r.feed.map(function (k) {
        return h('div', { class: 'kudo' + (k.flagged ? ' flagged' : '') },
          h('div', { class: 'who' }, h('b', { text: k.from }), ' → ', h('b', { text: k.to_names.join(', ') })),
          h('div', { class: 'text', text: k.text }),
          h('div', { class: 'meta' }, h('span', { text: fmtDate(k.when) }), h('span', { text: '·' }), h('span', { text: k.source })),
          k.flagged ? h('div', { class: 'guard', text: 'Contains an instruction aimed at the AI. Shown here, but never used in agendas or drafts.' }) : null);
      })));
      void o;
    };
    if (S.recog) go(S.recog); else api('recognition').then(function (r) { S.recog = r; go(r); });
  }

  function renderGrowth(v, o) {
    var people = o.people.slice().sort(function (a, b) { return a.name < b.name ? -1 : 1; });
    var seq = viewSeq;
    var holder = h('div', { class: 'grid' });
    v.appendChild(h('p', { class: 'sub', text: 'Goals each person chose, with evidence found in delivered work and recognition. Progress is counted, not judged.' }));
    v.appendChild(holder);
    people.forEach(function (p) {
      api('person/' + encodeURIComponent(p.id)).then(function (d) {
        if (seq !== viewSeq) return;
        d.goals.forEach(function (g) { holder.appendChild(goalCard(g, d)); });
      });
    });
  }
  function goalCard(g, p) {
    var bar = h('span'); bar.style.width = Math.round(g.progress * 100) + '%';
    return h('div', { class: 'goal' },
      h('div', { class: 'row' }, p ? avatar(p) : null, h('div', null, h('div', { class: 'title', text: g.title }), h('div', { class: 'area', text: (p ? p.name + ' · ' : '') + g.area + ' · by ' + fmtDate(g.target_date) }))),
      h('div', null, h('div', { class: 'row' }, h('span', { class: 'chip', text: g.status }), h('span', { class: 'spacer' }), h('span', { text: g.evidence.length + '/' + g.target_count })), h('div', { class: 'progress' }, bar)),
      h('div', { class: 'ev' }, g.evidence.length ? g.evidence.map(function (e) { return h('span', { class: 'chip', title: e.text, text: (e.type === 'issue' ? e.ref + ' ' : '★ ') + e.text.slice(0, 48) }); }) : h('span', { class: 'empty', text: 'No evidence yet.' })),
      g.next_step ? h('div', { class: 'next', text: 'Next step: ' + g.next_step }) : null);
  }

  function renderTrends(v, o) {
    var w = o.team.weeks, lbl = w.map(function (x) { return fmtDate(x.week); });
    function card(title, sub, el) { return h('div', { class: 'card' }, h('h2', null, title, h('span', { class: 'count', text: sub })), el); }
    v.appendChild(h('div', { class: 'charts' },
      card('Average load index', 'team, per week', chart(lbl, [{ values: w.map(function (x) { return x.avg_load; }) }], { max: 100 })),
      card('After-hours share', 'messages outside 08:00-19:00 or at weekends', chart(lbl, [{ values: w.map(function (x) { return x.after_hours_share; }) }], { pct: true, max: 0.4 })),
      card('Blocked days', 'working days tickets sat in Blocked', chart(lbl, [{ values: w.map(function (x) { return x.blocked_days; }), kind: 'bar' }])),
      card('Recognition', 'kudos and client praise', chart(lbl, [{ values: w.map(function (x) { return x.recognition; }), kind: 'bar', cls: 'alt' }])),
      card('Shared check-ins', 'average energy out of 5 (hidden under 3 answers)', chart(lbl, [{ values: w.map(function (x) { return x.pulse_energy; }) }], { max: 5 })),
      card('People overloaded', 'load index 60 or more', chart(lbl, [{ values: w.map(function (x) { return x.overloaded; }), kind: 'bar' }], { max: Math.max(3, o.people.length / 2) }))));
  }

  function renderPrivacy(v) {
    var seq = viewSeq;
    var go = function (p) {
      if (seq !== viewSeq) return;
      v.appendChild(h('p', { class: 'sub', text: 'Team Pulse is built to support people. This is exactly what it reads, and what it never does.' }));
      v.appendChild(h('div', { class: 'priv' },
        h('div', { class: 'card yes' }, h('h2', { text: 'What it reads' }), h('ul', null, p.collected.map(function (x) { return h('li', { text: x }); }))),
        h('div', { class: 'card never' }, h('h2', { text: 'What it never does' }), h('ul', null, p.never.map(function (x) { return h('li', { text: x }); }))),
        h('div', { class: 'card how' }, h('h2', { text: 'How to use it well' }), h('ul', null, p.principles.map(function (x) { return h('li', { text: x }); })))));
      var wts = S.overview.weights, lab = S.overview.component_labels;
      v.appendChild(h('div', { class: 'card', style: null }, h('h2', { text: 'How the load index is calculated (0-100)' }),
        h('div', { class: 'breakdown' }, Object.keys(wts).map(function (k) {
          var f = h('div', { class: 'fill' }); f.style.width = wts[k] + '%';
          return h('div', { class: 'brow' }, h('span', { text: lab[k] }), h('div', { class: 'track' }, f), h('span', { class: 'val', text: 'up to ' + wts[k] }));
        }))));
    };
    if (S.privacy) go(S.privacy); else api('privacy').then(function (p) { S.privacy = p; go(p); });
  }

  // ------------------------------------------------------------------ person drawer
  function openPerson(id) {
    var seq = ++personSeq;
    S.person = null; $('drawer').hidden = true;
    Promise.resolve(noteWrites[id]).then(function () { return api('person/' + encodeURIComponent(id)); }).then(function (p) {
      if (seq !== personSeq) return;
      S.person = p; S.personTab = S.personTab || 'overview'; renderDrawer();
    }).catch(function (e) { if (seq === personSeq) toast(e.message); });
  }
  function closeDrawer() { personSeq++; $('drawer').hidden = true; S.person = null; }
  function renderDrawer() {
    var p = S.person, d = clear($('drawer-inner'));
    $('drawer').hidden = false;
    put(d, h('div', { class: 'drawer-top' }, avatar(p), h('div', null, h('h2', { text: p.name }), h('div', { class: 'r', text: p.role + ' · next 1:1 ' + (p.next_one_on_one ? fmtDay(p.next_one_on_one) : 'not booked') })),
      h('div', { class: 'spacer' }), ring(p.load_index, p.band), h('button', { class: 'btn small close', type: 'button', onclick: closeDrawer, 'aria-label': 'Close' }, '✕')));
    var tabs = h('div', { class: 'tabs' });
    [['overview', 'Signals'], ['agenda', '1:1 prep'], ['recognition', 'Recognition'], ['growth', 'Growth']].forEach(function (t) {
      tabs.appendChild(h('button', { class: S.personTab === t[0] ? 'active' : '', type: 'button', onclick: function () { S.personTab = t[0]; renderDrawer(); } }, t[1]));
    });
    put(d, tabs);
    if (S.personTab === 'overview') {
      if (p.support_note) put(d, h('div', { class: 'note', text: p.support_note }));
      put(d, h('div', { class: 'section-title', text: 'Why the load index is ' + p.load_index }));
      var comp = p.current.components, labels = S.overview.component_labels, wts = S.overview.weights;
      put(d, h('div', { class: 'breakdown' }, Object.keys(wts).map(function (k) {
        var f = h('div', { class: 'fill' }); f.style.width = (100 * comp[k] / wts[k]) + '%';
        return h('div', { class: 'brow' }, h('span', { text: labels[k] }), h('div', { class: 'track' }, f), h('span', { class: 'val', text: comp[k] + '/' + wts[k] }));
      })));
      var lbl = p.series.map(function (m) { return fmtDate(m.week); });
      put(d, h('div', { class: 'section-title', text: 'Load index, 8 weeks' }), chart(lbl, [{ values: p.series.map(function (m) { return m.load_index; }) }], { max: 100 }));
      put(d, h('div', { class: 'section-title', text: 'Points open vs capacity' }),
        chart(lbl, [{ values: p.series.map(function (m) { return m.open_points; }), kind: 'bar' }, { values: p.series.map(function (m) { return m.capacity; }), cls: 'ln2' }]));
      put(d, h('div', { class: 'section-title', text: 'After-hours share' }), chart(lbl, [{ values: p.series.map(function (m) { return m.after_hours_share; }) }], { pct: true, max: 0.5 }));
      put(d, h('div', { class: 'section-title', text: 'Open work' }), h('div', { class: 'issues' }, p.open_issues.length ? p.open_issues.map(function (i) {
        return h('div', { class: 'issue' + (i.blocked ? ' blocked' : '') }, h('span', { class: 'key', text: i.key }), h('span', { text: i.title }), h('span', { class: 'st', text: (i.blocked ? 'Blocked' : i.status) + ' · ' + i.points + ' pt' }));
      }) : h('div', { class: 'empty', text: 'No open tickets.' })));
    } else if (S.personTab === 'agenda') {
      put(d, agendaBlock(p, false));
    } else if (S.personTab === 'recognition') {
      put(d, h('div', { class: 'section-title', text: p.recognition_by_claude ? 'Thank-you draft (written with Claude, never posted)' : 'Thank-you draft (never posted)' }));
      put(d, h('div', { class: 'draft', text: p.recognition_draft }));
      put(d, h('div', { class: 'row', style: null }, h('button', { class: 'btn small', type: 'button', onclick: function () { copy(p.recognition_draft); } }, 'Copy draft')));
      put(d, h('div', { class: 'section-title', text: 'Recognition received' }));
      put(d, p.recognition.length ? h('div', { class: 'grid' }, p.recognition.map(function (k) {
        return h('div', { class: 'kudo' + (k.flagged ? ' flagged' : '') }, h('div', { class: 'who' }, 'From ', h('b', { text: k.from })), h('div', { class: 'text', text: k.text }),
          h('div', { class: 'meta' }, h('span', { text: fmtDate(k.when) }), h('span', { text: k.source })), k.flagged ? h('div', { class: 'guard', text: 'Contains an instruction aimed at the AI; ignored.' }) : null);
      })) : h('div', { class: 'empty', text: 'No recognition in the last 8 weeks. A specific thank-you would land well.' }));
    } else {
      put(d, p.goals.length ? h('div', { class: 'grid' }, p.goals.map(function (g) { return goalCard(g, null); })) : h('div', { class: 'empty', text: 'No growth goals recorded yet.' }));
    }
  }

  // ------------------------------------------------------------------ ask
  function ask(q) {
    var seq = ++askSeq;
    var panel = $('ask-panel');
    panel.hidden = false;
    clear(panel).appendChild(h('div', { class: 'q', text: q }));
    panel.appendChild(h('div', { class: 'a', text: 'Thinking…' }));
    api('ask', { question: q }).then(function (r) {
      if (seq !== askSeq || panel.hidden) return;
      clear(panel);
      panel.appendChild(h('button', { class: 'close', type: 'button', onclick: function () { panel.hidden = true; }, 'aria-label': 'Close' }, '×'));
      panel.appendChild(h('div', { class: 'q', text: q }));
      panel.appendChild(h('div', { class: 'a', text: r.answer }));
      panel.appendChild(h('div', { class: 'cites' }, h('span', { class: 'chip', text: r.mode === 'claude' ? 'Answered with Claude · checked' : 'Answered from the signals' }),
        r.citations.map(function (c) {
          var pid = c.id.indexOf('-') > 0 && !/^KU-|^RC-/.test(c.id) ? c.id : null;
          var flag = S.overview.flags.filter(function (f) { return f.id === c.id; })[0];
          var target = pid || (flag && flag.person);
          return h('span', { class: 'chip' + (target ? ' link' : ''), title: c.detail, onclick: target ? function () { openPerson(target); } : null, text: c.id + ' · ' + c.label });
        })));
      panel.appendChild(h('div', { class: 'suggest' }, SUGGEST.map(function (sq) { return h('button', { type: 'button', onclick: function () { $('ask-input').value = sq; ask(sq); } }, sq); })));
    }).catch(function (e) { if (seq === askSeq && !panel.hidden) clear(panel).appendChild(h('div', { class: 'a', text: 'Could not answer: ' + e.message })); });
  }

  // ------------------------------------------------------------------ boot
  function load() {
    return Promise.all([api('status'), api('overview')]).then(function (r) {
      S.status = r[0]; S.overview = r[1]; S.recog = null;
      $('team-name').textContent = S.status.team_name + (S.status.demo ? ' (demo)' : '');
      var pill = $('ai-pill');
      pill.className = 'ai-pill ' + S.status.ai;
      pill.textContent = S.status.ai === 'live' ? 'Claude: live' : S.status.ai === 'saved' ? 'Claude: saved demo answers' : 'Claude: off';
      $('sources').textContent = 'Sources: ' + (S.status.sources.join(', ') || 'none yet');
      render();
    }).catch(function (e) { clear($('view')).appendChild(h('div', { class: 'loading', text: 'Could not load: ' + e.message })); });
  }
  function boot() {
    var m = /#t=([A-Za-z0-9_\-]+)/.exec(location.hash);
    var deep = { v: (/[#&]v=([a-z]+)/.exec(location.hash) || [])[1], p: (/[#&]p=([a-z0-9\-]+)/.exec(location.hash) || [])[1], tab: (/[#&]tab=([a-z]+)/.exec(location.hash) || [])[1] };
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { } history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { } }
    if (!S.token) { clear($('view')).appendChild(h('div', { class: 'loading', text: 'Open Team Pulse with the link printed in the terminal (it contains the session key).' })); return; }
    $('nav').addEventListener('click', function (e) { var b = e.target.closest('button'); if (b) setView(b.getAttribute('data-view')); });
    $('ask-form').addEventListener('submit', function (e) { e.preventDefault(); var q = $('ask-input').value.trim(); if (q) ask(q); });
    $('ask-input').addEventListener('focus', function () {
      if ($('ask-panel').hidden) { var p = $('ask-panel'); p.hidden = false; clear(p).appendChild(h('div', { class: 'q', text: 'Try asking' })); p.appendChild(h('div', { class: 'suggest' }, SUGGEST.map(function (sq) { return h('button', { type: 'button', onclick: function () { $('ask-input').value = sq; ask(sq); } }, sq); }))); }
    });
    $('btn-refresh').addEventListener('click', function () {
      api('refresh', {}).then(function () {
        toast('Re-reading the sources…');
        var tries = 0; (function poll() { api('status').then(function (st) { if (st.refreshing && tries++ < 60) setTimeout(poll, 500); else load(); }); })();
      });
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === '/' && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') { e.preventDefault(); $('ask-input').focus(); }
      if (e.key === 'Escape') { if (!$('drawer').hidden) closeDrawer(); else $('ask-panel').hidden = true; }
    });
    load().then(function () {
      if (deep.v && TITLES[deep.v]) setView(deep.v);
      if (deep.p) { S.personTab = deep.tab || 'overview'; openPerson(deep.p); }
    });
  }
  boot();
})();
