/* Auto Time web UI. Vanilla JS, no dependencies.
 * Every string from the API is inserted as text (never innerHTML): event titles, commit messages and tickets are untrusted.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and is sent as
 * X-Session-Token on every /api call. */
(function () {
  'use strict';
  var TOKEN_KEY = 'autotime.session';
  var S = { token: '', data: null, status: null, view: 'week', person: null, week: null, sel: null, inv: null, invDrafts: true, invPeriod: 'week' };
  var VIEWS = [{ id: 'week', label: 'Timesheet', icon: 'cal' }, { id: 'team', label: 'Team approval', icon: 'people' },
               { id: 'invoices', label: 'Invoices', icon: 'invoice' }, { id: 'sources', label: 'Sources', icon: 'db' }];
  var PCOL = ['#8b7cff', '#4fd18b', '#f0b54a', '#5cc8ff', '#ff8a5c', '#e879f9', '#a3e635'];
  var AVCOL = ['#b9b0ff', '#7ee2b0', '#ffd38a', '#9ad8ff', '#ffb59a'];
  var DAYN = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) Object.keys(props).forEach(function (k) {
      var v = props[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : v);
    });
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  var SVGNS = 'http://www.w3.org/2000/svg';
  function s(tag, attrs) { var el = document.createElementNS(SVGNS, tag); Object.keys(attrs || {}).forEach(function (k) { if (k === 'text') el.textContent = attrs[k]; else el.setAttribute(k, attrs[k]); }); return el; }
  function icon(name) { var sv = s('svg', { class: 'ic' }); var u = s('use'); u.setAttribute('href', '#i-' + name); sv.appendChild(u); return sv; }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(msg) { var t = $('toast'); t.textContent = msg; t.classList.remove('hidden'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.add('hidden'); }, 2600); }
  function money(v) { return (S.data ? S.data.currency : '$') + Number(v || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function hrs(v) { return (Math.round(v * 100) / 100).toString() + 'h'; }
  function dt(iso) { return new Date(iso + 'T00:00:00'); }
  function addDays(iso, n) { var d = dt(iso); d.setDate(d.getDate() + n); return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); }
  function fmt(iso) { return dt(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }); }
  function initials(n) { return n.split(' ').map(function (x) { return x[0]; }).join('').slice(0, 2); }
  function pcolor(pid) { var ids = S.data.projects.map(function (p) { return p.id; }); var i = ids.indexOf(pid); return i < 0 ? '#6b717c' : PCOL[i % PCOL.length]; }
  function api(method, path, body) {
    return fetch('/api/' + path, { method: method, headers: { 'X-Session-Token': S.token, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status)); return j; }); });
  }

  // ------------------------------------------------------------------ shell
  function shell() {
    var n = clear($('nav'));
    VIEWS.forEach(function (v) {
      var count = null;
      if (S.data && v.id === 'week') count = S.data.drafts.filter(function (d) { return d.status === 'draft'; }).length;
      if (S.data && v.id === 'sources') count = S.data.unassigned.length || null;
      n.appendChild(h('button', { class: S.view === v.id ? 'on' : '', onclick: function () { S.view = v.id; S.sel = null; render(); } }, icon(v.icon), v.label,
        count ? h('span', { class: 'count', text: String(count) }) : null));
    });
    var d = S.data; if (!d) return;
    $('agency').textContent = d.agency;
    var pp = clear($('people'));
    d.people.forEach(function (p, i) {
      var mine = d.drafts.filter(function (x) { return x.person === p.name && x.date >= S.week && x.date <= addDays(S.week, 6) && x.status !== 'rejected'; });
      var t = mine.reduce(function (a, x) { return a + x.hours; }, 0), c = mine.filter(function (x) { return x.status === 'confirmed'; }).length;
      var av = h('span', { class: 'av', text: initials(p.name) }); av.style.background = AVCOL[i % AVCOL.length];
      pp.appendChild(h('button', { class: S.person === p.name ? 'on' : '', onclick: function () { S.person = p.name; S.view = 'week'; S.sel = null; render(); } },
        av, h('div', null, h('div', { text: p.name }), h('div', { class: 'meta', text: hrs(t) + ' this week · ' + c + '/' + mine.length + ' confirmed' }))));
    });
    var m = clear($('mode')); m.className = 'mode ' + d.ai_mode; m.appendChild(h('span', { class: 'dot' }));
    m.appendChild(document.createTextNode(d.demo ? (d.ai_mode === 'off' ? 'Demo data · plain notes' : 'Demo data · saved Claude answers') : (d.ai_mode === 'live' ? 'Live Claude' : 'Claude off: plain notes')));
    $('asof').textContent = 'Activity up to ' + fmt(d.today);
    var wn = clear($('weeknav'));
    if (S.view === 'week' || S.view === 'team' || S.view === 'invoices') {
      var i = d.weeks.indexOf(S.week);
      wn.appendChild(h('button', { class: 'iconbtn', disabled: i <= 0, onclick: function () { S.week = d.weeks[i - 1]; S.sel = null; render(); }, 'aria-label': 'Previous week' }, icon('left')));
      wn.appendChild(h('div', { class: 'wk', text: 'Week of ' + fmt(S.week) + (S.week === d.weeks[d.weeks.length - 1] ? ' (this week)' : '') }));
      wn.appendChild(h('button', { class: 'iconbtn', disabled: i >= d.weeks.length - 1, onclick: function () { S.week = d.weeks[i + 1]; S.sel = null; render(); }, 'aria-label': 'Next week' }, icon('right')));
    }
  }

  function render() {
    shell();
    var v = clear($('view'));
    var t = VIEWS.filter(function (x) { return x.id === S.view; })[0];
    $('title').textContent = S.view === 'week' ? S.person : t.label;
    if (!S.data) return;
    ({ week: weekView, team: teamView, invoices: invoiceView, sources: sourcesView })[S.view](v);
    if (S.sel) drawer(); else closeDrawer(true);
  }

  // ------------------------------------------------------------------ timesheet week
  function kpi(label, value, sub, cls) { return h('div', { class: 'kpi ' + (cls || '') }, h('div', { class: 'lbl', text: label }), h('div', { class: 'val num', text: value }), h('div', { class: 'sub', text: sub })); }

  function ribbon(person, date) {
    var sigs = Object.keys(S.data.signals).map(function (k) { return S.data.signals[k]; }).filter(function (x) { return x.person === person && x.start.slice(0, 10) === date; });
    var W = 300, H = 34, a = 8, b = 19;
    function x(iso) { var t = iso.slice(11, 16).split(':'); var hh = +t[0] + t[1] / 60; return (Math.max(a, Math.min(b, hh)) - a) / (b - a) * W; }
    var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, preserveAspectRatio: 'none' });
    svg.appendChild(s('rect', { x: 0, y: 6, width: W, height: 14, rx: 3, fill: 'var(--panel2)' }));
    var drafts = S.data.drafts.filter(function (d) { return d.person === person && d.date === date; });
    function projOf(id) { var d = drafts.filter(function (z) { return z.evidence.indexOf(id) >= 0; })[0]; return d ? d.project : ''; }
    sigs.forEach(function (g) {
      var col = pcolor(projOf(g.id));
      if (g.kind === 'meeting' && g.end) svg.appendChild(s('rect', { x: x(g.start), y: 6, width: Math.max(2, x(g.end) - x(g.start)), height: 14, rx: 2, fill: col, opacity: 0.85 }));
      else svg.appendChild(s('rect', { x: x(g.start) - 1, y: g.kind === 'commit' ? 2 : 22, width: 2, height: g.kind === 'commit' ? 22 : 6, fill: col }));
    });
    [9, 12, 15, 18].forEach(function (t) { svg.appendChild(s('text', { x: (t - a) / (b - a) * W, y: 33, 'text-anchor': 'middle', text: String(t) })); });
    return h('div', { class: 'ribbon', title: 'Blocks: calendar. Tall ticks: commits. Short ticks: ticket activity.' }, svg);
  }

  function entryCard(d) {
    var counts = { meeting: 0, commit: 0, ticket: 0 };
    d.evidence.forEach(function (id) { var g = S.data.signals[id]; if (g) counts[g.kind]++; });
    var card = h('div', { class: 'entry ' + d.status + (d.needs_project ? ' needs' : '') + (S.sel === d.id ? ' sel' : ''), onclick: function () { S.sel = d.id; render(); } },
      h('div', { class: 'top' }, h('span', { class: 'pn', text: d.project_name || 'Needs a project' }), h('span', { class: 'hrs', text: hrs(d.hours) })),
      h('div', { class: 'note', text: d.note }),
      h('div', { class: 'foot' }, h('span', { class: 'conf ' + d.confidence, title: d.confidence + ' confidence' }),
        counts.meeting ? h('span', { class: 'evc' }, icon('cal'), String(counts.meeting)) : null,
        counts.commit ? h('span', { class: 'evc' }, icon('commit'), String(counts.commit)) : null,
        counts.ticket ? h('span', { class: 'evc' }, icon('ticket'), String(counts.ticket)) : null,
        d.billable ? null : h('span', { text: 'non-billable' }),
        h('span', { class: 'st ' + d.status, text: d.status })));
    card.style.setProperty('--pc', pcolor(d.project));
    return card;
  }

  function weekView(v) {
    if (!S.person) { v.appendChild(h('div', { class: 'card card-b', text: 'Add people and projects on the Sources screen to begin.' })); return; }
    var d = S.data, w0 = S.week, w1 = addDays(w0, 6);
    var mine = d.drafts.filter(function (x) { return x.person === S.person && x.date >= w0 && x.date <= w1; });
    var live = mine.filter(function (x) { return x.status !== 'rejected'; });
    var tot = live.reduce(function (a, x) { return a + x.hours; }, 0);
    var conf = live.filter(function (x) { return x.status === 'confirmed'; }).reduce(function (a, x) { return a + x.hours; }, 0);
    var bill = live.filter(function (x) { return x.billable; }).reduce(function (a, x) { return a + x.hours; }, 0);
    var days = d.days.filter(function (x) { return x.person === S.person && x.date >= w0 && x.date <= w1; });
    var gaps = days.filter(function (x) { return x.flags.length; }).length;
    var ready = mine.filter(function (x) { return x.status === 'draft' && x.project && x.confidence === 'high'; }).length;
    v.appendChild(h('div', { class: 'kpis', style: 'grid-template-columns:repeat(4,1fr)' },
      kpi('Drafted from activity', hrs(tot), live.length + ' entries from ' + mine.reduce(function (a, x) { return a + x.evidence.length; }, 0) + ' signals', ''),
      kpi('Confirmed', hrs(conf), tot ? Math.round(conf / tot * 100) + '% of the week' : 'nothing yet', conf >= tot && tot ? 'good' : 'warn'),
      kpi('Billable', hrs(bill), tot ? Math.round(bill / tot * 100) + '% billable' : '', 'good'),
      kpi('Days with gaps', String(gaps), gaps ? 'hours are never invented to fill them' : 'activity covers each day', gaps ? 'warn' : 'good')));
    v.appendChild(h('div', { class: 'toolbar' },
      h('button', { class: 'btn primary', disabled: !ready, onclick: function () {
        api('POST', 'confirm', { person: S.person, week: S.week, min_confidence: 'high' }).then(function (r) { toast(r.confirmed + ' high-confidence entries confirmed.'); return load(); });
      } }, icon('check'), 'Confirm high-confidence (' + ready + ')'),
      h('button', { class: 'btn', onclick: function () { exportFile('timesheet', {}); } }, icon('download'), 'Timesheet CSV'),
      h('span', { class: 'sp' }),
      h('div', { class: 'legendrow' }, h('span', null, h('span', { class: 'conf high' }), ' high'), h('span', null, h('span', { class: 'conf medium' }), ' medium'),
        h('span', null, h('span', { class: 'conf low' }), ' low confidence'), h('span', null, icon('cal'), ' calendar'), h('span', null, icon('commit'), ' commits'), h('span', null, icon('ticket'), ' tickets'))));
    var dates = []; for (var i = 0; i < 7; i++) { var dd = addDays(w0, i); if (i < 5 || mine.some(function (x) { return x.date === dd; })) dates.push(dd); }
    var grid = h('div', { class: 'week' }); grid.style.setProperty('--cols', dates.length);
    var person = d.people.filter(function (p) { return p.name === S.person; })[0];
    dates.forEach(function (date, idx) {
      var es = mine.filter(function (x) { return x.date === date; }).sort(function (a, b) { return b.hours - a.hours; });
      var t = es.filter(function (x) { return x.status !== 'rejected'; }).reduce(function (a, x) { return a + x.hours; }, 0);
      var day = days.filter(function (x) { return x.date === date; })[0];
      var bar = h('div'); bar.style.width = Math.min(100, t / person.day_hours * 100) + '%';
      var future = date > d.today;
      grid.appendChild(h('div', { class: 'day' + (date === d.today ? ' today' : '') },
        h('div', { class: 'day-h' }, h('span', { class: 'dn', text: DAYN[dt(date).getDay() === 0 ? 6 : dt(date).getDay() - 1] }), h('span', { class: 'dd', text: fmt(date) }), h('span', { class: 'tot', text: hrs(t) })),
        h('div', { class: 'cap' }, bar), future ? null : ribbon(S.person, date),
        h('div', { class: 'entries-col' }, es.length ? es.map(entryCard) : h('div', { class: 'empty-day', text: future ? 'Not yet' : 'No activity found' })),
        day && day.flags.length && !future ? h('div', { class: 'gap' }, icon('alert'), h('span', { text: day.flags[0] })) : null));
    });
    v.appendChild(grid);
  }

  // ------------------------------------------------------------------ entry drawer
  function closeDrawer(silent) { $('drawer').classList.add('hidden'); $('drawerBg').classList.add('hidden'); if (!silent) { S.sel = null; render(); } }

  function drawer() {
    var d = S.data.drafts.filter(function (x) { return x.id === S.sel; })[0];
    if (!d) { S.sel = null; return; }
    var dr = clear($('drawer')); $('drawer').classList.remove('hidden'); $('drawerBg').classList.remove('hidden');
    var proj = h('select', null, h('option', { value: '', text: 'Choose a project...' }), S.data.projects.map(function (p) { var o = h('option', { value: p.id, text: p.name + ' (' + p.client + ')' }); if (p.id === d.project) o.selected = true; return o; }));
    var hours = h('input', { type: 'number', min: 0, max: 16, step: 0.25, value: d.hours });
    var note = h('textarea', { maxlength: 300 }); note.value = d.note;
    function save(status) {
      var body = { project: proj.value, hours: parseFloat(hours.value), note: note.value };
      if (status) body.status = status;
      api('POST', 'entry/' + d.id, body).then(function () { toast(status ? 'Entry ' + status + '.' : 'Saved.'); return load(); }).catch(function (e) { toast(e.message); });
    }
    var ev = h('div');
    d.evidence.map(function (id) { return S.data.signals[id]; }).filter(Boolean).sort(function (a, b) { return a.start < b.start ? -1 : 1; }).forEach(function (g) {
      ev.appendChild(h('div', { class: 'evrow' }, icon(g.kind === 'meeting' ? 'cal' : g.kind === 'commit' ? 'commit' : 'ticket'),
        h('span', { class: 't', text: g.start.slice(11, 16) + (g.end ? '-' + g.end.slice(11, 16) : '') }),
        h('div', null, h('div', { text: g.text }), h('div', { class: 'x', text: [g.source, g.repo, g.ref && g.kind === 'commit' ? g.ref : '', g.attendees && g.attendees.length ? 'with ' + g.attendees.join(', ') : ''].filter(Boolean).join(' · ') }))));
    });
    var why = 'Matched by ' + (d.rule || 'you') + '. ' + (d.kinds.indexOf('meeting') >= 0 ? 'Meetings count their calendar length. ' : '') +
      (d.kinds.some(function (k) { return k !== 'meeting'; }) ? 'Commits and ticket actions within 90 minutes form a work session, credited from 30 minutes before the first signal, minus meeting time. ' : '') +
      'Drafted ' + hrs(d.auto_hours) + ', rounded to 15 minutes.';
    dr.appendChild(h('div', { class: 'd-head' }, h('div', { class: 'd-title' }, h('span', { class: 'st ' + d.status, text: d.status, style: 'margin:0' }), h('h2', { text: d.project_name || 'Needs a project' }),
      h('button', { class: 'x', onclick: function () { closeDrawer(); }, 'aria-label': 'Close' }, icon('x'))),
      h('div', { class: 'd-meta' }, h('span', { text: d.person }), h('span', { text: dt(d.date).toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' }) }),
        h('span', { text: d.client }), h('span', { text: d.confidence + ' confidence' }))));
    var body = h('div', { class: 'd-body' });
    if (d.suggested) body.appendChild(h('div', { class: 'answer', style: 'margin:0' }, icon('spark'), h('div', null, h('div', { class: 'who', text: 'Project suggested by Claude' }),
      h('p', { text: 'Because the activity says "' + d.suggested.reason + '". Change it below if that is wrong.' }))));
    if (d.needs_project) body.appendChild(h('div', { class: 'gap', style: 'margin:0' }, icon('alert'), h('span', { text: 'No rule or suggestion could tell which project this is. Pick one to confirm it.' })));
    body.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Time entry' }), h('span', { class: 'sp' }),
      d.note_by === 'claude' ? h('span', { class: 'by' }, icon('spark'), 'Note by Claude, checked against the evidence') : h('span', { class: 'faint', text: d.note_by === 'edited' ? 'Note edited by you' : 'Plain note' })),
      h('div', { class: 'card-b' }, h('div', { class: 'form' }, h('label', { text: 'Project' }), proj, h('label', { text: 'Hours' }), hours, h('label', { text: 'Note' }), note),
        h('div', { style: 'display:flex;gap:8px;margin-top:14px' },
          h('button', { class: 'btn primary', onclick: function () { save('confirmed'); } }, icon('check'), 'Confirm'),
          h('button', { class: 'btn', onclick: function () { save(); } }, 'Save edits'),
          h('button', { class: 'btn ghost', onclick: function () { save(d.status === 'rejected' ? 'draft' : 'rejected'); } }, d.status === 'rejected' ? 'Restore' : 'Reject')))));
    body.appendChild(h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Evidence (' + d.evidence.length + ')' })), h('div', { class: 'card-b' }, ev,
      h('p', { class: 'faint', style: 'margin:12px 0 0;font-size:12px', text: why }))));
    dr.appendChild(body);
  }

  // ------------------------------------------------------------------ team
  function teamView(v) {
    var d = S.data, w0 = S.week, dates = []; for (var i = 0; i < 5; i++) dates.push(addDays(w0, i));
    var tb = h('tbody');
    var allConf = 0, allTot = 0;
    d.people.forEach(function (p) {
      var cells = dates.map(function (date) {
        var es = d.drafts.filter(function (x) { return x.person === p.name && x.date === date && x.status !== 'rejected'; });
        var t = es.reduce(function (a, x) { return a + x.hours; }, 0), c = es.every(function (x) { return x.status === 'confirmed'; });
        var cls = date > d.today ? 'no' : !es.length ? 'no' : c ? 'ok' : t < p.day_hours * 0.6 ? 'lo' : 'dr';
        return h('td', { class: 'c' }, h('span', { class: 'hcell ' + cls, text: date > d.today ? '-' : hrs(t) }));
      });
      var es = d.drafts.filter(function (x) { return x.person === p.name && x.date >= w0 && x.date <= addDays(w0, 6) && x.status !== 'rejected'; });
      var t = es.reduce(function (a, x) { return a + x.hours; }, 0), c = es.filter(function (x) { return x.status === 'confirmed'; }).reduce(function (a, x) { return a + x.hours; }, 0);
      allConf += c; allTot += t;
      tb.appendChild(h('tr', { class: 'row', onclick: function () { S.person = p.name; S.view = 'week'; render(); } },
        h('td', null, h('div', { class: 'pname', text: p.name }), h('div', { class: 'pclient', text: p.role })), cells,
        h('td', { class: 'r num', text: hrs(t) }), h('td', { class: 'r num', text: hrs(c) }),
        h('td', { class: 'r' }, h('span', { class: 'pill ' + (c >= t && t ? 'Healthy' : 'Watch'), text: c >= t && t ? 'Submitted' : 'Waiting' }))));
    });
    v.appendChild(h('div', { class: 'kpis', style: 'grid-template-columns:repeat(3,1fr)' },
      kpi('Team hours drafted', hrs(allTot), 'week of ' + fmt(w0), ''), kpi('Confirmed', hrs(allConf), allTot ? Math.round(allConf / allTot * 100) + '% of drafted' : '', allConf >= allTot && allTot ? 'good' : 'warn'),
      kpi('Needs a project', String(d.drafts.filter(function (x) { return x.needs_project && x.date >= w0 && x.date <= addDays(w0, 6); }).length), 'entries nobody could match', '')));
    v.appendChild(h('div', { class: 'card teamgrid' }, h('div', { class: 'card-h' }, h('h2', { text: 'Who has confirmed their week' }), h('span', { class: 'sp' }),
      h('div', { class: 'legendrow' }, h('span', { class: 'hcell ok', text: 'confirmed' }), h('span', { class: 'hcell dr', text: 'draft' }), h('span', { class: 'hcell lo', text: 'light day' }))),
      h('table', null, h('thead', null, h('tr', null, h('th', { text: 'Person' }), dates.map(function (x) { return h('th', { class: 'c', style: 'text-align:center', text: DAYN[dates.indexOf(x)] + ' ' + fmt(x) }); }),
        h('th', { class: 'r', text: 'Total' }), h('th', { class: 'r', text: 'Confirmed' }), h('th', { class: 'r', text: 'Status' }))), tb)));
  }

  // ------------------------------------------------------------------ invoices
  function invoiceView(v) {
    var start = S.invPeriod === 'week' ? S.week : S.data.start, end = S.invPeriod === 'week' ? addDays(S.week, 6) : S.data.end;
    var bar = h('div', { class: 'toolbar' },
      h('div', { class: 'filters' }, [['week', 'This week view'], ['all', 'Whole period (' + fmt(S.data.start) + ' to ' + fmt(S.data.end) + ')']].map(function (x) {
        return h('button', { class: 'chip' + (S.invPeriod === x[0] ? ' on' : ''), onclick: function () { S.invPeriod = x[0]; render(); } }, x[1]);
      })),
      (function () { var c = h('input', { type: 'checkbox' }); c.checked = S.invDrafts; c.addEventListener('change', function () { S.invDrafts = c.checked; render(); });
        return h('label', { class: 'switch' }, c, 'Include unconfirmed drafts (preview)'); })());
    v.appendChild(bar);
    var includeDrafts = S.invDrafts;
    var holder = h('div', { class: 'invgrid' }, h('div', { class: 'loading', text: 'Drafting invoices...' }));
    v.appendChild(holder);
    api('GET', 'invoices?start=' + start + '&end=' + end + '&include_drafts=' + (S.invDrafts ? 1 : 0)).then(function (r) {
      clear(holder);
      if (!r.invoices.length) holder.appendChild(h('div', { class: 'card card-b muted', text: S.invDrafts ? 'No billable time in this period.' : 'No confirmed billable time yet. Confirm timesheets first, or include drafts to preview.' }));
      r.invoices.forEach(function (inv) {
        var tb = h('tbody');
        inv.lines.forEach(function (ln) { tb.appendChild(h('tr', null, h('td', { text: ln.project }), h('td', { text: ln.person }), h('td', { class: 'r num', text: hrs(ln.hours) }),
          h('td', { class: 'r num', text: money(ln.rate) }), h('td', { class: 'r num', text: money(ln.amount) }))); });
        holder.appendChild(h('div', { class: 'card inv' }, h('div', { class: 'card-h' }, h('h2', { text: inv.client }), h('span', { class: 'faint', text: inv.number }), h('span', { class: 'sp' }), h('span', { class: 'total num', text: money(inv.total) })),
          h('div', { class: 'card-b' }, inv.unconfirmed ? h('div', { class: 'gap', style: 'margin:0 0 10px' }, icon('alert'), h('span', { text: inv.unconfirmed + ' entr' + (inv.unconfirmed === 1 ? 'y is' : 'ies are') + ' not confirmed yet.' })) : null,
            h('table', null, h('thead', null, h('tr', null, h('th', { text: 'Project' }), h('th', { text: 'Person' }), h('th', { class: 'r', text: 'Hours' }), h('th', { class: 'r', text: 'Rate' }), h('th', { class: 'r', text: 'Amount' }))), tb),
            h('div', { style: 'display:flex;gap:8px;margin-top:12px' },
              h('button', { class: 'btn primary', onclick: function () { exportFile('invoice', { client: inv.client, start: start, end: end, include_drafts: includeDrafts }, true); } }, icon('invoice'), 'Open printable invoice'),
              h('span', { class: 'faint', style: 'align-self:center', text: hrs(inv.hours) + ' · send it from your accounting tool' })))));
      });
    }).catch(function (e) { toast(e.message); });
  }

  // ------------------------------------------------------------------ sources
  function sourcesView(v) {
    var st = S.status || {}, d = S.data, c = st.connectors || {};
    var kind = h('select', null, [['calendar', 'Calendar (.ics export)'], ['commits', 'Commits (CSV)'], ['tickets', 'Ticket activity (CSV)'], ['people', 'People'], ['projects', 'Projects']].map(function (k) { return h('option', { value: k[0], text: k[1] }); }));
    var file = h('input', { type: 'file', accept: '.csv,.ics,text/csv,text/calendar' }), msg = h('div', { class: 'muted', style: 'margin-top:8px' });
    var go = h('button', { class: 'btn primary', onclick: function () {
      if (!file.files[0]) { msg.textContent = 'Choose a file first.'; return; }
      var r = new FileReader(); r.onload = function () { api('POST', 'import', { kind: kind.value, text: r.result, filename: file.files[0].name }).then(function (j) { msg.textContent = j.detail; if (j.ok) load(); }).catch(function (e) { msg.textContent = e.message; }); };
      r.readAsText(file.files[0]);
    } }, 'Import');
    function conn(name, x, how) { return h('div', { style: 'display:flex;gap:10px;align-items:center;margin:8px 0' }, h('b', { style: 'min-width:130px', text: name }),
      h('span', { class: 'tag', text: x && x.configured ? (x.token_set === false ? 'set up, token missing' : 'configured (read-only)') : 'not connected' }), h('span', { class: 'faint', style: 'font-size:12px', text: how })); }
    var un = h('div');
    if (!d.unassigned.length) un.appendChild(h('p', { class: 'muted', text: 'Everything was matched to a project.' }));
    d.unassigned.forEach(function (u) { un.appendChild(h('div', { class: 'evrow' }, icon(u.signal.kind === 'meeting' ? 'cal' : u.signal.kind === 'commit' ? 'commit' : 'ticket'),
      h('span', { class: 't', text: fmt(u.date) }), h('div', null, h('div', { text: u.signal.text }), h('div', { class: 'x', text: u.person + ' · ' + u.signal.source })))); });
    v.appendChild(h('div', { class: 'grid2' },
      h('div', { style: 'display:flex;flex-direction:column;gap:18px' },
        h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Connections (read-only)' })), h('div', { class: 'card-b' },
          conn('Google Calendar', c.calendar, 'secret iCal address per person, in .env'), conn('GitHub', c.github, 'GITHUB_TOKEN + repos in settings.ini'), conn('Jira', c.jira, 'JIRA_API_TOKEN + site in settings.ini'),
          h('p', { class: 'muted', text: 'Connections only read. Auto Time never writes to your calendar, repos or tickets.' }))),
        h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Import files' })), h('div', { class: 'card-b' },
          d.demo ? h('p', { class: 'flag', text: 'You are looking at the demo. Run python3 run.py (without --demo) to import your own files.' }) : null,
          h('div', { class: 'drop' }, h('div', { style: 'display:flex;gap:10px;justify-content:center;flex-wrap:wrap' }, kind, file, go), msg),
          h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap;margin-top:12px' }, (st.templates || []).map(function (t) { return h('a', { class: 'btn small', href: '/templates/' + t, download: t }, icon('download'), t); })))),
        h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Activity no project could be matched to (' + d.unassigned.length + ')' })), h('div', { class: 'card-b' }, un))),
      h('div', { class: 'card' }, h('div', { class: 'card-h' }, h('h2', { text: 'Notes from this run' })), h('div', { class: 'card-b' },
        h('p', { class: 'muted', text: d.summary.signals + ' activity signals read: calendar events, commits and ticket actions.' }),
        h('ul', { class: 'notes' }, (d.notes.length ? d.notes : ['Nothing to flag.']).map(function (n) { return h('li', { text: n }); })),
        d.injection_flags.length ? h('div', null, h('p', { class: 'flag' }, icon('alert'), ' Instruction-like text in activity (treated as data only):'),
          h('ul', { class: 'notes' }, d.injection_flags.map(function (f) { return h('li', { text: '"' + f.phrase + '" in ' + f.where }); }))) : null))));
  }

  // ------------------------------------------------------------------ actions
  function exportFile(kind, body, open) {
    api('POST', 'export/' + kind, body).then(function (j) {
      if (open) { window.open(j.url, '_blank', 'noopener'); return; }
      var a = h('a', { href: j.url, download: '' }); document.body.appendChild(a); a.click(); a.remove();
    }).catch(function (e) { toast(e.message); });
  }

  function load() {
    return Promise.all([api('GET', 'status'), api('GET', 'timesheets')]).then(function (r) {
      S.status = r[0]; S.data = r[1];
      if (!S.data.people.some(function (p) { return p.name === S.person; })) S.person = S.data.people.length ? S.data.people[0].name : null;
      if (!S.week || S.data.weeks.indexOf(S.week) < 0) S.week = S.data.weeks[Math.max(0, S.data.weeks.length - 2)];
      render();
    });
  }

  function init() {
    var m = /#t=([A-Za-z0-9_\-]+)/.exec(location.hash);
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) {} history.replaceState(null, '', location.pathname + location.search); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) {} }
    var q = /[?&]view=([a-z]+)/.exec(location.search); if (q) S.view = q[1];
    var p = /[?&]person=([A-Za-z]+)/.exec(location.search), e = /[?&]entry=([A-Za-z0-9-]+)/.exec(location.search);
    $('refreshBtn').addEventListener('click', function () { api('POST', 'refresh').then(function () { setTimeout(load, 300); toast('Re-read the activity.'); }); });
    $('drawerBg').addEventListener('click', function () { closeDrawer(); });
    document.addEventListener('keydown', function (ev) { if (ev.key === 'Escape' && S.sel) closeDrawer(); });
    load().then(function () {
      if (p) { var pp = S.data.people.filter(function (x) { return x.name.split(' ')[0].toLowerCase() === p[1].toLowerCase(); })[0]; if (pp) S.person = pp.name; }
      if (e) S.sel = e[1];
      if (p || e) render();
    }).catch(function (err) { clear($('view')).appendChild(h('div', { class: 'loading', text: 'Could not load: ' + err.message + '. Open the link printed in the terminal (it carries the session key).' })); });
  }
  init();
})();
