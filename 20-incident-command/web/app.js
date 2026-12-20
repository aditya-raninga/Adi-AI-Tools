/* Incident Command web app. Vanilla JS, no dependencies, talks only to the local server.
 * Every string from the API is inserted as text (textContent via h()), never as HTML: Slack messages and alerts are untrusted.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and sent as X-Session-Token. */
(function () {
  'use strict';
  var TOKEN_KEY = 'incident-command.session';
  var S = { token: '', status: null, list: null, view: 'incidents', inc: null, tab: 'comms', sp: null, spClient: '', oncall: null, filter: 'all' };
  var DEEP = {};
  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag), k;
    if (props) for (k in props) {
      if (!Object.prototype.hasOwnProperty.call(props, k) || props[k] === undefined || props[k] === null || props[k] === false) continue;
      var v = props[k];
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = v;
      else if (k === 'style') { for (var sk in v) el.style[sk] = v[sk]; }
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v); else el.setAttribute(k, v === true ? '' : v);
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) { if (c === null || c === undefined || c === false) return; if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; } el.appendChild(typeof c === 'object' ? c : document.createTextNode(String(c))); }
  function icon(name, cls) { var ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg'), u = document.createElementNS(ns, 'use'); s.setAttribute('class', 'i' + (cls ? ' ' + cls : '')); u.setAttribute('href', '#i-' + name); s.appendChild(u); return s; }
  function toast(m) { var t = $('toast'); t.textContent = m; t.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.remove('on'); }, 2600); }
  function dt(iso) { if (!iso) return '–'; var d = new Date(iso); return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }) + ' ' + iso.slice(11, 16); }
  function mins(n) { if (n === null || n === undefined) return '–'; return n < 90 ? n + ' min' : Math.floor(n / 60) + ' h ' + String(n % 60).padStart(2, '0') + ' m'; }
  function readToken() {
    var hv = location.hash || '', dv = /[&#]v=([a-z]+)/.exec(hv), di = /[&#]i=(INC-\d+)/.exec(hv);
    if (dv) DEEP.v = dv[1]; if (di) DEEP.i = di[1];
    var m = /t=([A-Za-z0-9_\-]+)/.exec(hv);
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { /* memory only */ } history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { S.token = ''; } }
  }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' }, cache: 'no-store' };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch(path, o).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.error || 'HTTP ' + r.status); return d; }); });
  }
  function download(name) {
    fetch('/api/download/' + encodeURIComponent(name), { headers: { 'X-Session-Token': S.token } }).then(function (r) { if (!r.ok) throw new Error('download failed'); return r.blob(); })
      .then(function (b) { var a = h('a', { href: URL.createObjectURL(b), download: name }); document.body.appendChild(a); a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500); })
      .catch(function (e) { toast(e.message); });
  }
  function copy(t) { try { navigator.clipboard.writeText(t).then(function () { toast('Copied'); }).catch(failed); } catch (e) { toast('Copy is not available here'); } }
  function load() { var request = ++listRequest; return Promise.all([api('GET', '/api/status'), api('GET', '/api/incidents')]).then(function (r) { if (request === listRequest) { S.status = r[0]; S.list = r[1]; } }); }
  var navigation = 0, listRequest = 0;
  function failed(e) { toast(e.message); }
  function openInc(id, keepTab) {
    var request = ++navigation;
    return api('GET', '/api/incidents/' + encodeURIComponent(id)).then(function (d) {
      if (request !== navigation) return;
      if (!keepTab) S.tab = 'comms';
      S.inc = d; S.view = 'console'; render();
    }).catch(failed);
  }
  function go(v) {
    var request = ++navigation;
    S.view = v;
    if (v === 'statuspage') {
      S.sp = null;
      if (!S.spClient) {
        var active = S.list.incidents.find(function (i) { return i.status !== 'Resolved'; });
        S.spClient = active ? active.client : S.status.clients[0];
      }
      if (S.spClient) api('GET', '/api/statuspage/' + encodeURIComponent(S.spClient)).then(function (p) {
        if (request === navigation) { S.sp = p; render(); }
      }).catch(failed);
    }
    if (v === 'oncall') api('GET', '/api/oncall').then(function (o) {
      if (request === navigation) { S.oncall = o; render(); }
    }).catch(failed);
    render();
  }
  function act(action, body, msg) {
    var request = navigation, id = S.inc.id;
    return api('POST', '/api/incidents/' + id + '/' + action, body).then(function (r) {
      return load().then(function () {
        if (request !== navigation || S.view !== 'console' || S.inc.id !== id) return;
        S.inc = r.incident; render(); if (msg) toast(msg);
      });
    }).catch(failed);
  }

  function render() {
    var root = $('root'); root.textContent = '';
    root.appendChild(h('div', { class: 'shell' }, side(), h('div', { class: 'main' }, top(), h('div', { class: 'content' }, S.status.warnings.map(function (w) { return h('div', {class: 'banner', text: w}); }), body()))));
  }
  function side() {
    var k = S.list.kpis, mode = S.status.ai;
    function nav(id, ic, label, n) { var on = S.view === id || (id === 'incidents' && S.view === 'console'); return h('button', { class: 'nav' + (on ? ' on' : ''), onclick: function () { go(id); } }, icon(ic), label, n ? h('span', { class: 'count', text: n }) : null); }
    var active = S.list.incidents.filter(function (i) { return i.status !== 'Resolved'; });
    return h('aside', { class: 'side' },
      h('div', { class: 'brand' }, h('div', { class: 'mark' }, icon('siren')), h('div', null, h('b', { text: 'Incident Command' }), h('small', { text: S.status.agency || 'On-call' }))),
      nav('incidents', 'pulse', 'Incidents', k.active), nav('statuspage', 'globe', 'Status pages'), nav('oncall', 'users', 'On-call'),
      h('div', { class: 'sep' }), h('div', { class: 'label', text: 'Active now' }),
      active.length ? active.map(function (i) { return h('button', { class: 'nav' + (S.inc && S.inc.id === i.id && S.view === 'console' ? ' on' : ''), onclick: function () { openInc(i.id); } }, h('span', { class: 'live-dot' }), h('span', { text: i.id + ' · ' + i.client.split(' ')[0] })); })
        : h('div', { class: 'muted small', style: { padding: '4px 10px' }, text: 'All quiet.' }),
      h('div', { class: 'foot' }, h('div', { class: 'row' }, h('span', { class: 'dot ' + mode }), mode === 'live' ? 'Claude: live' : mode === 'saved' ? 'Claude: saved demo drafts' : 'Claude: off (template drafts)'),
        h('div', { class: 'row' }, S.status.demo ? 'Demo data: made-up incidents' : 'Read-only: never posts or pages'),
        S.status.injection_flags.length ? h('div', { class: 'row', style: { color: 'var(--high)' } }, icon('alert', 'sm'), S.status.injection_flags.length + ' injection attempt(s) flagged') : null));
  }
  function top() {
    var t = { incidents: ['Incidents', 'Everything that broke, and how fast we fixed it'], console: S.inc ? [S.inc.id + ' · ' + S.inc.client, S.inc.service] : ['', ''],
      statuspage: ['Status pages', 'What each client would see (preview: nothing is published)'], oncall: ['On-call', 'Who is carrying the pager'] }[S.view];
    return h('header', { class: 'top' }, S.view === 'console' ? h('button', { class: 'btn ghost sm', onclick: function () { go('incidents'); } }, icon('back', 'sm'), 'Incidents') : null,
      h('div', null, h('h1', { text: t[0] }), h('div', { class: 'sub', text: t[1] })), h('div', { class: 'grow' }),
      h('span', { class: 'muted small mono', text: 'Now ' + dt(S.status.now) + ' UTC' }),
      h('button', { class: 'btn primary', onclick: declareModal, disabled: !S.status.services.length }, icon('plus', 'sm'), 'Declare incident'));
  }
  function body() {
    if (S.view === 'console' && S.inc) return consoleView(S.inc);
    if (S.view === 'statuspage' && !S.status.clients.length) return h('p', { text: 'Add a service and client to your workspace first.' });
    if (S.view === 'statuspage') return S.sp ? statusPage() : h('div', { class: 'loading', text: 'Loading…' });
    if (S.view === 'oncall') return S.oncall ? oncallView() : h('div', { class: 'loading', text: 'Loading…' });
    return listView();
  }
  function tile(k, v, s, cls) { return h('div', { class: 'tile ' + (cls || '') }, h('div', { class: 'k', text: k }), h('div', { class: 'v', text: v }), h('div', { class: 's', text: s })); }

  function listView() {
    var k = S.list.kpis, rows = S.list.incidents.filter(function (i) { return S.filter === 'all' || (S.filter === 'active' ? i.status !== 'Resolved' : i.status === 'Resolved'); });
    var activeSev1 = S.list.incidents.filter(function (i) { return i.status !== 'Resolved' && i.severity === 'SEV1'; })[0];
    return h('div', null,
      activeSev1 ? h('div', { class: 'banner', style: { cursor: 'pointer' }, onclick: function () { openInc(activeSev1.id); } }, h('span', { class: 'live-dot' }),
        h('div', null, h('b', { text: activeSev1.severity + ' in progress: ' }), activeSev1.title + ' · ' + activeSev1.client + ' · ' + mins(activeSev1.duration) + ' so far · IC ' + activeSev1.commander), h('span', { class: 'grow' }), h('b', { text: 'Open console →' })) : null,
      h('div', { class: 'tiles' }, tile('Active', k.active, k.sev1_active + ' at SEV1', k.active ? 'hot' : ''), tile('Mean time to acknowledge', mins(k.mtta), 'first alert to first response'),
        tile('Mean time to resolve', mins(k.mttr), 'resolved incidents, 90 days'), tile('Resolved', k.resolved_90d, 'in the last 90 days'), tile('Open action items', k.open_actions, 'from postmortems', k.open_actions ? 'warm' : '')),
      h('div', { class: 'filters' }, h('div', { class: 'seg' }, [['all', 'All'], ['active', 'Active'], ['resolved', 'Resolved']].map(function (x) { return h('button', { class: S.filter === x[0] ? 'on' : '', onclick: function () { S.filter = x[0]; render(); }, text: x[1] }); }))),
      h('div', { class: 'card', style: { overflow: 'auto' } }, h('table', { class: 'grid' },
        h('thead', null, h('tr', null, ['Incident', 'Severity', 'Status', 'Client · service', 'Declared', 'Duration', 'Acknowledged in', 'Commander', 'Actions open'].map(function (x) { return h('th', { text: x }); }))),
        h('tbody', null, rows.map(function (i) {
          return h('tr', { class: 'click', onclick: function () { openInc(i.id); } },
            h('td', { class: 'name' }, h('b', null, i.status !== 'Resolved' ? [h('span', { class: 'live-dot', style: { marginRight: '8px' } })] : null, i.id), h('span', { text: i.title })),
            h('td', null, h('span', { class: 'sev ' + i.severity, text: i.severity })), h('td', null, h('span', { class: 'st ' + i.status, text: i.status })),
            h('td', { class: 'name' }, h('b', { text: i.client }), h('span', { text: i.service })), h('td', { class: 'mono small', text: dt(i.declared) }),
            h('td', { class: 'mono', text: mins(i.duration) + (i.status !== 'Resolved' ? ' +' : '') }), h('td', { class: 'mono', text: mins(i.tta) }), h('td', { text: i.commander }),
            h('td', null, i.open_actions ? h('span', { class: 'chip medium', text: i.open_actions }) : h('span', { class: 'chip ok', text: '0' })));
        })))));
  }

  function consoleView(d) {
    var m = d.metrics;
    var steps = S.status.statuses, idx = steps.indexOf(d.status);
    var sevSel = h('select', { class: 'field', onchange: function (e) { act('severity', { severity: e.target.value }, 'Severity set to ' + e.target.value); } }, S.status.severities.map(function (s) { var o = h('option', { value: s, text: s }); if (s === d.severity) o.selected = true; return o; }));
    var head = h('div', { class: 'ws-head' }, h('div', { class: 'grow' },
      h('div', { class: 'row' }, d.status !== 'Resolved' ? h('span', { class: 'live-dot' }) : null, h('span', { class: 'sev ' + d.severity, text: d.severity }), h('h2', { text: d.title })),
      h('div', { class: 'who', text: d.client + ' · ' + d.service + ' · ' + d.users_affected }),
      h('div', { class: 'stepper' }, steps.map(function (s, i) { return h('button', { class: i === idx ? 'on' : i < idx ? 'done' : '', onclick: function () { act('status', { status: s }, 'Status: ' + s); } }, s); }))),
      h('div', { style: { textAlign: 'right' } }, h('div', { class: 'muted small', text: 'Severity' }), sevSel,
        d.suggested_severity !== d.severity ? h('div', { class: 'small', style: { color: 'var(--medium)', marginTop: '4px' }, text: 'Matrix suggests ' + d.suggested_severity + ' (' + d.impact + ')' }) : h('div', { class: 'small muted', style: { marginTop: '4px' }, text: 'Matches the severity matrix' })));
    var roles = h('div', { class: 'roles' }, d.roles.map(function (r) {
      var sel = h('select', { onchange: function (e) { act('role', { role: r.role, person: e.target.value }, r.label + ': ' + e.target.selectedOptions[0].text); } },
        [h('option', { value: '', text: 'Unassigned' })].concat(S.status.team.map(function (t) { var o = h('option', { value: t.id, text: t.name }); if (t.id === r.person) o.selected = true; return o; })));
      return h('div', { class: 'role' }, h('div', { class: 'k', text: r.label }), sel);
    }));
    var metrics = h('div', { class: 'metrics' }, [['Duration', mins(m.duration) + (d.status !== 'Resolved' ? ' +' : '')], ['To acknowledge', mins(m.tta)], ['To identify', mins(m.tti)], ['To mitigate', mins(m.ttm)], ['To resolve', mins(m.ttr)]]
      .map(function (x) { return h('div', { class: 'metric' }, h('div', { class: 'k', text: x[0] }), h('div', { class: 'v', text: x[1] })); }));
    var flags = d.flagged.length ? h('div', { class: 'banner' }, icon('alert'), h('div', null, h('b', { text: 'Flagged: ' }), 'a message in the channel tries to instruct an AI (“' + d.flagged[0].slice(0, 90) + '…”). It is shown as data only; it cannot change severity or status, and it is excluded from AI drafts.')) : null;
    var note = h('input', { class: 'field', placeholder: 'Add a note to the timeline (e.g. "Decision: fail over to the backup region")', onkeydown: function (e) { if (e.key === 'Enter') addNote(e.target.value); } });
    var tl = h('div', { class: 'card' }, h('div', { class: 'hd' }, icon('pulse', 'sm'), h('h3', { text: 'Timeline' }), h('span', { class: 'muted small', text: m.alerts + ' alerts · ' + m.messages + ' Slack messages · UTC' })),
      h('div', { class: 'bd' }, h('div', { class: 'tlx' }, d.timeline.map(function (e) {
        return h('div', { class: 'tev tag-' + e.tag + (e.key ? ' key' : '') }, h('div', { class: 't', text: e.at.slice(11, 16) }), h('div', { class: 'rail' }, h('i')),
          h('div', null, h('div', { class: 'who' }, h('b', { text: e.who }), h('span', { class: 'lab', text: e.label }), e.source === 'slack' ? h('span', { class: 'src muted', text: ' · Slack' + (e.internal ? '' : ' (outside the team)') }) : e.source === 'note' ? h('span', { class: 'src muted', text: ' · note' }) : e.source === 'status' ? null : h('span', { class: 'src muted', text: ' · ' + e.source + ' alert' })),
            h('div', { class: 'txt', text: e.text })));
      })), h('div', { class: 'notebar' }, note, h('button', { class: 'btn', onclick: function () { addNote(note.value); } }, 'Add'))));
    return h('div', null, head, flags, roles, metrics, h('div', { class: 'console' }, tl, h('div', null, tabs(d), tabBody(d))));
  }
  function addNote(t) { if (t && t.trim()) act('note', { text: t }, 'Note added'); }
  function tabs(d) {
    function tab(id, label) { return h('button', { class: S.tab === id ? 'on' : '', onclick: function () { S.tab = id; render(); }, text: label }); }
    return h('div', { class: 'tabs' }, tab('comms', 'Comms drafts'), tab('postmortem', 'Postmortem'), tab('status', 'Status page update'));
  }
  function tabBody(d) {
    var dr = d.drafts;
    if (S.tab === 'postmortem') return postmortem(d);
    if (S.tab === 'status') {
      var ta = h('textarea', { class: 'field', style: { width: '100%', minHeight: '90px' } }); ta.value = dr.status_page;
      return h('div', null, h('div', { class: 'muted small', style: { marginBottom: '8px' }, text: 'Adds the update to this client’s status page preview. Nothing is published anywhere.' }), ta,
        h('div', { class: 'row', style: { marginTop: '10px' } }, h('button', { class: 'btn primary', onclick: function () { act('publish', { text: ta.value }, 'Added to the status page preview'); } }, icon('globe', 'sm'), 'Add to status page'),
          h('button', { class: 'btn ghost', onclick: function () { S.spClient = d.client; go('statuspage'); } }, 'View status page')),
        d.published.length ? h('div', { style: { marginTop: '14px' } }, d.published.slice().reverse().map(function (p) { return h('div', { class: 'draft', style: { marginBottom: '8px' } }, h('b', { text: p.status + ' · ' + dt(p.at) + '  ' }), p.text); })) : null);
    }
    var by = dr.by === 'claude' ? 'Written by Claude, checked against the timeline' : dr.by === 'saved' ? 'Claude (saved demo draft), checked against the timeline' : 'Template draft from the timeline';
    return h('div', null, h('div', { class: 'row small muted', style: { marginBottom: '8px' } }, h('span', { class: 'chip ' + (dr.by === 'template' ? '' : 'accent'), text: by }), d.ai_note ? h('span', { text: d.ai_note }) : null),
      h('div', { class: 'card', style: { marginBottom: '12px' } }, h('div', { class: 'hd' }, icon('mail', 'sm'), h('h3', { text: 'Client update' + (d.contact ? ' to ' + d.contact : '') }), h('span', { class: 'grow' }), h('button', { class: 'btn sm', onclick: function () { copy(dr.client_update); } }, icon('copy', 'sm'), 'Copy')),
        h('div', { class: 'bd' }, h('div', { class: 'draft', text: dr.client_update }))),
      h('div', { class: 'card' }, h('div', { class: 'hd' }, icon('send', 'sm'), h('h3', { text: 'Internal update (Slack)' }), h('span', { class: 'grow' }), h('button', { class: 'btn sm', onclick: function () { copy(dr.internal_update); } }, icon('copy', 'sm'), 'Copy')),
        h('div', { class: 'bd' }, h('div', { class: 'draft', text: dr.internal_update }))),
      h('div', { class: 'muted small', style: { marginTop: '8px' }, text: 'Review before sending. Incident Command never posts or emails.' + (d.status === 'Resolved' ? '' : ' Next update due ' + dr.next_update + ' UTC.') }));
  }
  function postmortem(d) {
    var pm = d.postmortem;
    var text = h('input', { class: 'field', placeholder: 'New action item', style: { flex: '1' } }), owner = h('input', { class: 'field', placeholder: 'Owner', style: { width: '130px' } });
    function list(xs) { return xs.length ? h('ul', null, xs.map(function (x) { return h('li', { text: x }); })) : h('div', { class: 'muted', text: 'None recorded.' }); }
    return h('div', { class: 'card pm' }, h('div', { class: 'hd' }, h('h3', { text: 'Blameless postmortem' }), d.status !== 'Resolved' ? h('span', { class: 'chip medium', text: 'draft: incident still open' }) : null, h('span', { class: 'grow' }),
      h('button', { class: 'btn sm', onclick: function () { api('POST', '/api/incidents/' + d.id + '/export', {}).then(function (r) { download(r.file); }).catch(failed); } }, icon('download', 'sm'), 'Markdown')),
      h('div', { class: 'bd' }, h('h4', { text: 'Summary' }), h('div', { text: pm.narrative || pm.summary }), pm.narrative ? h('div', { class: 'small muted', style: { marginTop: '4px' }, text: 'Summary written by Claude; facts checked against the timeline.' }) : null,
        h('h4', { text: 'Impact' }), h('div', { text: pm.impact.duration + ' · ' + pm.impact.users + ' · ' + pm.impact.alerts + ' alerts' }),
        h('h4', { text: 'Root cause' }), h('div', { text: pm.root_cause }), h('h4', { text: 'Possible contributing factors to verify' }), list(pm.factors),
        h('h4', { text: 'What went well' }), list(pm.went_well), h('h4', { text: 'What to improve' }), list(pm.improve),
        h('h4', { text: 'Action items' }), pm.actions.map(function (a) {
          return h('div', { class: 'row', style: { padding: '6px 0', borderBottom: '1px solid var(--line)', alignItems: 'flex-start' } },
            h('button', { class: 'check' + (a.done ? ' on' : ''), 'aria-label': a.text, 'aria-pressed': String(a.done), onclick: function () {
              var request = navigation;
              api('POST', '/api/actions/' + a.id + '/done', { done: !a.done }).then(load).then(function () {
                if (request === navigation) return openInc(d.id, true);
              }).catch(failed);
            } }, icon('check', 'sm')),
            h('div', { class: 'grow' }, h('div', { style: { textDecoration: a.done ? 'line-through' : 'none' }, text: a.text }), h('div', { class: 'muted small', text: a.owner + ' · due ' + a.due + ' · ' + a.from })));
        }),
        h('div', { class: 'row', style: { marginTop: '10px' } }, text, owner, h('button', { class: 'btn', onclick: function () {
          var due = new Date(new Date(S.status.now).getTime() + 14 * 864e5).toISOString().slice(0, 10);
          if (text.value.trim()) act('action', { text: text.value, owner: owner.value, due: due }, 'Action item added');
        } }, 'Add'))));
  }

  function statusPage() {
    var p = S.sp, label = { operational: 'All systems operational', degraded: 'Some systems degraded', major_outage: 'Major outage' };
    var sel = h('select', { class: 'field', onchange: function (e) { S.spClient = e.target.value; go('statuspage'); } }, p.clients.map(function (c) { var o = h('option', { value: c, text: c }); if (c === p.client) o.selected = true; return o; }));
    function bars(c) { return h('div', { class: 'bars' }, c.days.map(function (d) { return h('i', { class: d.state, title: d.date + (d.state ? (d.state === 'o' ? ': outage' : ': degraded') : ': no incidents') }); })); }
    return h('div', { class: 'sp' }, h('div', { class: 'row', style: { marginBottom: '14px' } }, h('span', { class: 'muted', text: 'Client' }), sel, h('span', { class: 'grow' }), h('span', { class: 'muted small', text: 'Preview of ' + p.client + '’s status page' })),
      h('div', { class: 'sp-hero ' + p.overall }, icon(p.overall === 'operational' ? 'check' : 'alert'), label[p.overall]),
      p.active.map(function (a) {
        return h('div', { class: 'card', style: { marginBottom: '14px' } }, h('div', { class: 'hd' }, h('h3', { text: a.title }), h('span', { class: 'st ' + a.status, text: a.status })),
          h('div', { class: 'bd' }, a.updates.length ? a.updates.map(function (u) { return h('div', { style: { padding: '6px 0' } }, h('b', { text: u.status + ' · ' }), u.text, h('div', { class: 'muted small', text: dt(u.at) + ' UTC' })); })
            : h('div', { class: 'muted', text: 'No public update added yet. Use “Status page update” in the incident console.' })));
      }),
      h('div', { class: 'card' }, p.components.map(function (c) {
        return h('div', { class: 'comp', style: { display: 'block' } }, h('div', { class: 'row' }, h('b', { text: c.name }), h('span', { class: 'grow' }), h('span', { class: 'muted small', text: c.uptime.toFixed(2) + '% uptime, 30 days' }),
          h('span', { class: 'state ' + c.state, text: c.state === 'operational' ? 'Operational' : c.state === 'degraded' ? 'Degraded' : 'Major outage' })), bars(c));
      })),
      h('h3', { style: { margin: '22px 0 8px' }, text: 'Past incidents' }),
      p.past.length ? p.past.map(function (a) { return h('div', { class: 'card', style: { padding: '12px 16px', marginBottom: '8px' } }, h('b', { text: a.title }), h('div', { class: 'muted small', text: 'Resolved · ' + dt(a.declared) + ' to ' + dt(a.resolved) + ' UTC' })); }) : h('div', { class: 'muted', text: 'No past incidents recorded.' }));
  }

  function oncallView() {
    var o = S.oncall;
    return h('div', { class: 'two' }, h('div', { class: 'card' }, h('div', { class: 'hd' }, icon('users', 'sm'), h('h3', { text: 'Rotation' })), h('table', { class: 'grid' },
      h('thead', null, h('tr', null, ['Role', 'Person', 'From', 'To', ''].map(function (x) { return h('th', { text: x }); }))),
      h('tbody', null, o.rotation.map(function (r) { return h('tr', null, h('td', { text: r.role }), h('td', { class: 'name' }, h('b', { text: r.name }), h('span', { text: r.role_title })), h('td', { class: 'mono small', text: r.from }), h('td', { class: 'mono small', text: r.to }), h('td', null, r.current ? h('span', { class: 'chip ok', text: 'on now' }) : null)); })))),
      h('div', { class: 'card' }, h('div', { class: 'hd' }, h('h3', { text: 'Team' })), h('div', { class: 'bd' }, o.team.map(function (t) { return h('div', { class: 'row', style: { padding: '6px 0', borderBottom: '1px solid var(--line)' } }, h('b', { text: t.name }), h('span', { class: 'muted small', text: t.role }), h('span', { class: 'grow' }), h('span', { class: 'muted small', text: t.email })); }))));
  }

  function declareModal() {
    var title = h('input', { class: 'field', placeholder: 'What is broken, in a few words' });
    var svc = h('select', { class: 'field' }, S.status.services.map(function (s) { return h('option', { value: s.id, text: s.client + ' · ' + s.name }); }));
    var imp = h('select', { class: 'field' }, S.status.impacts.map(function (i) { return h('option', { value: i, text: i }); }));
    function close() { $('modal').textContent = ''; }
    $('modal').appendChild(h('div', { class: 'modal-back', onclick: function (e) { if (e.target.className === 'modal-back') close(); } }, h('div', { class: 'modal' },
      h('h3', { text: 'Declare an incident' }), h('label', { text: 'Title' }), title, h('label', { text: 'Service' }), svc, h('label', { text: 'Impact' }), imp,
      h('div', { class: 'muted small', style: { marginTop: '8px' }, text: 'Severity comes from the matrix (impact × service tier); you can change it in the console. The primary on-call becomes commander and tech lead.' }),
      h('div', { class: 'row', style: { marginTop: '16px' } }, h('span', { class: 'grow' }), h('button', { class: 'btn ghost', onclick: close, text: 'Cancel' }),
        h('button', { class: 'btn primary', onclick: function (event) { var btn = event.currentTarget, request = navigation; btn.disabled = true; api('POST', '/api/incidents', { title: title.value, service: svc.value, impact: imp.value }).then(function (r) { if (btn.isConnected) close(); return load().then(function () { if (request === navigation) openInc(r.id); }); }).catch(function (e) { btn.disabled = false; toast(e.message); }); } }, 'Declare')))));
    title.focus();
  }

  readToken();
  if (!S.token) { $('root').textContent = 'Open Incident Command with the link printed in the terminal.'; return; }
  load().then(function () { if (DEEP.i) openInc(DEEP.i); else if (DEEP.v) go(DEEP.v); else render(); }).catch(function (e) { $('root').textContent = 'Could not reach Incident Command: ' + e.message; });
})();
