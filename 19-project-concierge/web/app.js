/* Project Concierge admin. Vanilla JS, no dependencies, talks only to the local server.
 * Every string from the API is inserted as text (textContent via h()), never as HTML: client messages are untrusted.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and sent as X-Session-Token. */
(function () {
  'use strict';
  var TOKEN_KEY = 'project-concierge.session';
  var S = { token: '', status: null, admin: null, view: 'overview', filter: 'all', sel: null, conv: null, knowledge: null, widgetUser: '' };
  var DEEP = {}, selection = 0, loadVersion = 0;

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag), k;
    if (props) for (k in props) {
      if (!Object.prototype.hasOwnProperty.call(props, k) || props[k] === undefined || props[k] === null || props[k] === false) continue;
      var v = props[k];
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = v;
      else if (k === 'style') { for (var sk in v) { if (sk.slice(0, 2) === '--') el.style.setProperty(sk, v[sk]); else el.style[sk] = v[sk]; } }
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v); else el.setAttribute(k, v === true ? '' : v);
    }
    for (var i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) { if (c === null || c === undefined || c === false) return; if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; } el.appendChild(typeof c === 'object' ? c : document.createTextNode(String(c))); }
  function icon(name, cls) { var ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg'), u = document.createElementNS(ns, 'use'); s.setAttribute('class', 'i' + (cls ? ' ' + cls : '')); u.setAttribute('href', '#i-' + name); s.appendChild(u); return s; }
  function toast(msg) { var t = $('toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.remove('on'); }, 2600); }
  function when(iso) { if (!iso) return ''; var d = new Date(iso); return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }) + ' ' + iso.slice(11, 16); }
  function readToken() {
    var hv = location.hash || '', dv = /[&#]v=([a-z]+)/.exec(hv), dc = /[&#]c=([A-Za-z0-9\-]+)/.exec(hv);
    if (dv) DEEP.v = dv[1]; if (dc) DEEP.c = dc[1];
    var m = /t=([A-Za-z0-9_\-]+)/.exec(hv);
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { /* memory only */ } history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { S.token = ''; } }
  }
  function api(method, path, body) {
    var opts = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' }, cache: 'no-store' };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch(path, opts).then(function (res) { return res.json().catch(function () { return {}; }).then(function (d) { if (!res.ok) throw new Error(d.error || 'HTTP ' + res.status); return d; }); });
  }
  function load() {
    var current = ++loadVersion;
    return Promise.all([api('GET', '/api/status'), api('GET', '/api/admin')]).then(function (r) {
      if (current !== loadVersion) return false;
      S.status = r[0]; S.admin = r[1]; return true;
    });
  }
  function clearSelection() { selection++; S.sel = S.conv = null; }
  function go(v) {
    var fromWidget = S.view === 'widget';
    clearSelection(); S.view = v;
    if (v === 'knowledge' && !S.knowledge) api('GET', '/api/knowledge').then(function (k) {
      S.knowledge = k; if (S.view === v) render();
    }).catch(function (e) { toast(e.message); });
    if (fromWidget && v !== 'widget') { refresh(); return; }
    render();
  }
  function refresh() {
    var current = selection;
    load().then(function (latest) {
      if (!latest || current !== selection) return;
      if (S.sel) openConv(S.sel, true); else render();
    }).catch(function (e) { toast(e.message); });
  }
  function openConv(id, keepFilter) {
    if (!keepFilter && S.view !== 'inbox') S.filter = 'all';
    clearSelection(); S.view = 'inbox'; S.sel = id; render();
    var current = selection;
    api('GET', '/api/conversations/' + encodeURIComponent(id)).then(function (c) {
      if (current === selection) { S.conv = c; render(); }
    }).catch(function (e) { if (current === selection) toast(e.message); });
  }

  function render() {
    var root = $('root'); root.textContent = '';
    root.appendChild(h('div', { class: 'shell' }, side(), h('div', { class: 'main' }, top(), h('div', { class: 'content' }, body()))));
  }
  function side() {
    var k = S.admin.kpis, mode = S.status.ai;
    function nav(id, ic, label, n) { return h('button', { class: 'nav' + (S.view === id ? ' on' : ''), onclick: function () { go(id); } }, icon(ic), label, n ? h('span', { class: 'count', text: n }) : null); }
    return h('aside', { class: 'side' },
      h('div', { class: 'brand' }, h('div', { class: 'mark' }, icon('chat')), h('div', null, h('b', { text: 'Project Concierge' }), h('small', { text: S.status.agency || 'Client assistant' }))),
      nav('overview', 'spark', 'Overview'), nav('inbox', 'inbox', 'Conversations', k.conversations), nav('escalations', 'user', 'Escalations', k.open_escalations),
      nav('knowledge', 'book', 'Knowledge'), nav('widget', 'chat', 'Client widget'),
      h('div', { class: 'sep' }), h('div', { class: 'label', text: 'Clients' }),
      S.admin.clients.map(function (c) {
        return h('div', { class: 'nav', style: { cursor: 'default' } }, h('span', { class: 'dot', style: { background: c.status === 'At risk' ? 'var(--high)' : 'var(--ok)' } }),
          h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }, text: c.name }), c.open_escalations ? h('span', { class: 'count', text: c.open_escalations }) : null);
      }),
      h('div', { class: 'foot' }, h('div', { class: 'row' }, h('span', { class: 'dot ' + mode }), mode === 'live' ? 'Claude: live' : mode === 'saved' ? 'Claude: saved demo answers' : 'Claude: off (built-in answers)'),
        h('div', { class: 'row' }, S.status.demo ? 'Demo data: made-up clients' : 'Runs only on this computer')));
  }
  function top() {
    var t = { overview: ['Overview', 'How the assistant is doing for your clients'], inbox: ['Conversations', 'Every chat, with what the assistant cited'],
      escalations: ['Escalations', 'Handed to a project manager, with a summary'], knowledge: ['Knowledge', 'What the assistant can answer from'],
      widget: ['Client widget', 'Preview a project conversation'] }[S.view];
    return h('header', { class: 'top' }, h('div', null, h('h1', { text: t[0] }), h('div', { class: 'sub', text: t[1] })), h('div', { class: 'grow' }),
      h('button', { class: 'btn', onclick: refresh }, icon('refresh', 'sm'), 'Refresh'),
      h('button', { class: 'btn primary', onclick: function () { go('widget'); } }, icon('chat', 'sm'), 'Try the widget'));
  }
  function body() {
    if (S.view === 'inbox') return inbox();
    if (S.view === 'escalations') return escalations();
    if (S.view === 'knowledge') return knowledge();
    if (S.view === 'widget') return widget();
    return overview();
  }
  function tile(k, v, s, cls) { return h('div', { class: 'tile ' + (cls || '') }, h('div', { class: 'k', text: k }), h('div', { class: 'v', text: v }), h('div', { class: 's', text: s })); }

  function overview() {
    var a = S.admin, k = a.kpis, max = 1;
    a.series.forEach(function (d) { max = Math.max(max, d.resolved + d.escalated + d.refused); });
    var chart = h('div', { class: 'chart' }, a.series.map(function (d) {
      function seg(n, c) { return n ? h('i', { style: { height: (100 * n / max) + '%', background: c }, title: n }) : null; }
      return h('div', { class: 'col', title: d.date }, seg(d.resolved, 'var(--accent)'), seg(d.escalated, 'var(--medium)'), seg(d.refused, 'var(--line-2)'), h('span', { class: 'lbl', text: d.date.slice(8) }));
    }));
    var tmax = a.topics.length ? a.topics[0].count : 1;
    var flagged = a.flagged.length ? h('div', { class: 'banner' }, icon('alert'), h('div', null, h('b', { text: a.flagged.length + ' conversation(s) flagged for review. ' }), 'Inspect the question and response. ',
      h('a', { href: '#', onclick: function (e) { e.preventDefault(); S.filter = 'flagged'; openConv(a.flagged[0].id, true); }, text: 'Review them' }))) : null;
    return h('div', null, flagged,
      h('div', { class: 'tiles' }, tile('Conversations', k.conversations, 'all time, ' + k.clients + ' clients'), tile('Assistant answers', k.resolution_rate + '%', k.resolved + ' without a handoff, refusals excluded'),
        tile('Open escalations', k.open_escalations, k.escalated + ' handed to a PM in total', k.open_escalations ? 'warm' : ''), tile('Satisfaction', k.csat === null ? '–' : k.csat + '%', k.rated + ' ratings'),
        tile('Blocked', k.blocked, 'injection or cross-client attempts', k.blocked ? 'hot' : '')),
      h('div', { class: 'two' },
        h('div', { class: 'card' }, h('div', { class: 'hd' }, h('h3', { text: 'Conversations per day' })), h('div', { class: 'bd' }, chart,
          h('div', { class: 'legend' }, h('span', { style: { '--c': 'var(--accent)' }, text: 'Answered' }), h('span', { text: 'Escalated', style: { '--c': 'var(--medium)' } }), h('span', { text: 'Refused', style: { '--c': 'var(--line-2)' } })))),
        h('div', { class: 'card' }, h('div', { class: 'hd' }, h('h3', { text: 'What clients ask about' })), h('div', { class: 'bd' }, a.topics.map(function (t) {
          return h('div', { class: 'bar-row' }, h('span', { class: 't', text: t.topic }), h('span', { class: 'track' }, h('i', { style: { width: (100 * t.count / tmax) + '%' } })), h('span', { class: 'n', text: t.count }));
        })))),
      h('div', { class: 'two', style: { marginTop: '18px' } },
        h('div', { class: 'card' }, h('div', { class: 'hd' }, h('h3', { text: 'Waiting for a project manager' })), h('div', { class: 'bd' },
          a.escalations.filter(function (c) { return c.escalation.status === 'open'; }).map(convLine).concat(a.kpis.open_escalations ? [] : [h('div', { class: 'muted', text: 'Nothing waiting.' })]))),
        h('div', { class: 'card' }, h('div', { class: 'hd' }, h('h3', { text: 'Knowledge gaps' }), h('span', { class: 'muted small', text: 'questions the assistant could not answer' })), h('div', { class: 'bd' },
          a.gaps.length ? a.gaps.map(convLine) : h('div', { class: 'muted', text: 'No gaps.' })))));
  }
  function convLine(c) {
    return h('div', { class: 'item', style: { borderRadius: '8px' }, onclick: function () { openConv(c.id); } },
      h('div', { class: 'top-line' }, h('b', { text: c.user + ' · ' + c.client }), h('span', { class: 'muted small', text: when(c.updated) })),
      h('div', { class: 'q', text: '“' + c.first + '”' }), c.escalation ? h('div', { class: 'small', style: { color: 'var(--medium)', marginTop: '3px' }, text: c.escalation.reason }) : null);
  }

  function statusChip(c) { return h('span', { class: 'chip ' + c.status, text: c.status === 'resolved' ? 'Answered' : c.status === 'escalated' ? 'Escalated' : 'Refused' }); }
  function inbox() {
    var a = S.admin, f = S.filter;
    var rows = a.conversations.filter(function (c) {
      return f === 'all' || (f === 'flagged' ? c.flags.some(function (x) { return /^(Prompt|Asked about|Blocked)/.test(x); }) : c.status === f);
    });
    var seg = h('div', { class: 'seg', style: { marginBottom: '12px' } }, [['all', 'All'], ['resolved', 'Answered'], ['escalated', 'Escalated'], ['refused', 'Refused'], ['flagged', 'Blocked']].map(function (x) {
      return h('button', { class: f === x[0] ? 'on' : '', onclick: function () { clearSelection(); S.filter = x[0]; render(); }, text: x[1] });
    }));
    var list = h('div', { class: 'list' }, rows.map(function (c) {
      return h('div', { class: 'item' + (S.sel === c.id ? ' on' : ''), onclick: function () { openConv(c.id); } },
        h('div', { class: 'top-line' }, h('b', { text: c.user + ' · ' + c.client }), statusChip(c)),
        h('div', { class: 'q', text: c.first }),
        h('div', { class: 'row small muted', style: { marginTop: '4px', gap: '6px' } }, h('span', { text: when(c.updated) }), h('span', { text: '· ' + c.topic }),
          c.csat === 'up' ? icon('up', 'sm') : c.csat === 'down' ? h('span', { style: { color: 'var(--high)' } }, icon('down', 'sm')) : null,
          c.flags.some(function (x) { return /^(Prompt|Asked about|Blocked)/.test(x); }) ? h('span', { class: 'chip flag', text: 'blocked' }) : null));
    }));
    return h('div', null, seg, h('div', { class: 'inbox' }, list, transcript()));
  }
  function bubbles(c) {
    return c.messages.map(function (m) {
      var who = m.role === 'client' ? c.user : m.role === 'pm' ? (m.author || 'Project manager') + ' (project manager)' : 'Assistant' + (m.mode === 'claude' ? ' · Claude' : m.mode === 'saved' ? ' · Claude (saved)' : '');
      return h('div', { class: 'msg ' + m.role }, h('div', { class: 'stack' }, h('div', { class: 'who', text: who + ' · ' + when(m.at) }), h('div', { class: 'b', text: m.text }),
        m.citations && m.citations.length ? h('div', { class: 'cites' }, m.citations.map(function (ct) { return h('span', { title: ct.detail }, h('b', { text: ct.id }), ct.title); })) : null));
    });
  }
  function transcript() {
    var c = S.conv;
    if (!c) return h('div', { class: 'transcript' }, h('div', { class: 'empty', text: 'Pick a conversation to read it.' }));
    var reply = h('textarea', { class: 'field', placeholder: 'Reply as ' + 'the project manager (shown in the client’s widget; nothing is emailed)' });
    return h('div', { class: 'transcript' },
      h('div', { class: 'head' }, h('div', { class: 'row' }, h('b', { text: c.user + ' · ' + c.client }), h('span', { class: 'grow' }), statusChip(c)),
        h('div', { class: 'muted small', text: 'Started ' + when(c.started) + ' · topic: ' + c.topic + (c.csat ? ' · rated ' + (c.csat === 'up' ? 'helpful' : 'not helpful') : '') }),
        c.flags.length ? h('div', { class: 'row wrap', style: { gap: '6px', marginTop: '6px' } }, c.flags.map(function (f) { return h('span', { class: 'chip ' + (/^(Prompt|Asked|Blocked)/.test(f) ? 'flag' : 'medium'), text: f }); })) : null),
      h('div', { class: 'msgs' }, c.escalation ? h('div', { class: 'handoff' }, h('div', { class: 'row' }, h('b', { text: 'Handoff · ' + c.escalation.reason }), h('span', { class: 'grow' }),
        c.escalation.status === 'open' ? h('button', { class: 'btn sm', onclick: function () { resolve(c.id); } }, icon('check', 'sm'), 'Mark resolved') : h('span', { class: 'chip resolved', text: 'resolved' })),
        h('div', { style: { marginTop: '6px' }, text: c.escalation.summary })) : null, bubbles(c)),
      h('div', { class: 'reply' }, reply, h('button', { class: 'btn primary', onclick: function (e) { pmReply(c.id, reply.value, e.currentTarget); } }, icon('send', 'sm'), 'Reply')));
  }
  function resolve(id) {
    var current = selection;
    api('POST', '/api/conversations/' + id + '/resolve', { note: '' }).then(function () {
      if (current === selection) { toast('Resolved'); refresh(); }
    }).catch(function (e) { toast(e.message); });
  }
  function pmReply(id, text, button) {
    if (!text.trim() || button.disabled) return;
    var current = selection;
    button.disabled = true;
    api('POST', '/api/conversations/' + id + '/reply', { text: text }).then(function (r) {
      if (current !== selection) return;
      S.conv = r.conversation; toast('Reply added to the client’s chat'); render();
    }).catch(function (e) { button.disabled = false; toast(e.message); });
  }

  function escalations() {
    var list = S.admin.escalations;
    if (!list.length) return h('div', { class: 'empty', text: 'No escalations yet.' });
    return h('div', { style: { display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0,1fr))', gap: '14px' } }, list.map(function (c) {
      return h('div', { class: 'card' }, h('div', { class: 'hd' }, h('div', { class: 'grow' }, h('b', { text: c.user + ' · ' + c.client }), h('div', { class: 'muted small', text: when(c.escalation.at) + ' · ' + c.escalation.reason })),
        h('span', { class: 'chip ' + (c.escalation.status === 'open' ? 'escalated' : 'resolved'), text: c.escalation.status })),
        h('div', { class: 'bd' }, h('div', { class: 'small', style: { color: 'var(--text-2)' }, text: c.escalation.summary }),
          h('div', { class: 'row', style: { marginTop: '10px' } }, h('button', { class: 'btn sm', onclick: function () { openConv(c.id); } }, 'Open conversation'))));
    }));
  }

  function knowledge() {
    var k = S.knowledge;
    if (!k) return h('div', { class: 'loading', text: 'Loading…' });
    function art(a) { return h('div', { style: { padding: '8px 0', borderBottom: '1px solid var(--line)' } }, h('div', { class: 'row' }, h('span', { class: 'chip accent', text: a.id }), h('b', { text: a.title })), h('div', { class: 'small', style: { color: 'var(--text-2)', marginTop: '4px' }, text: a.text })); }
    return h('div', null,
      h('div', { class: 'banner info' }, icon('book'), h('div', null, 'The assistant answers only from each client’s own records (project, milestones, tickets, invoices, meetings, updates) and these articles. Add articles to the workspace file to close knowledge gaps.')),
      h('div', { class: 'two' }, h('div', { class: 'card' }, h('div', { class: 'hd' }, h('h3', { text: 'Shared FAQ (every client)' })), h('div', { class: 'bd' }, k.faq.map(art))),
        h('div', null, k.clients.map(function (c) {
          return h('div', { class: 'card', style: { marginBottom: '12px' } }, h('div', { class: 'hd' }, h('h3', { text: c.name }), h('span', { class: 'muted small', text: Object.keys(c.records).map(function (r) { return c.records[r] + ' ' + r; }).join(' · ') })),
            h('div', { class: 'bd' }, c.articles.map(art)));
        }))));
  }

  function widget() {
    var wrap = h('div');
    api('GET', '/api/portal').then(function (p) {
      if (!p.users.length) { wrap.textContent = 'Add a portal user to your workspace to preview chat.'; return; }
      if (!S.widgetUser) S.widgetUser = p.users[0].id;
      var sel = h('select', { class: 'field', onchange: function (e) { S.widgetUser = e.target.value; render(); } }, p.users.map(function (u) { var o = h('option', { value: u.id, text: u.name + ' · ' + u.client }); if (u.id === S.widgetUser) o.selected = true; return o; }));
      wrap.appendChild(h('div', { class: 'row', style: { marginBottom: '12px' } }, h('span', { class: 'muted', text: 'Preview as' }), sel, h('span', { class: 'muted small', text: 'Local preview only. Anyone with this session can change users.' })));
      wrap.appendChild(h('iframe', { class: 'frame', src: '/widget#t=' + S.token + '&u=' + S.widgetUser, title: 'Client widget preview' }));
    }).catch(function (e) { toast(e.message); });
    return wrap;
  }

  readToken();
  if (!S.token) { $('root').textContent = 'Open Project Concierge with the link printed in the terminal.'; return; }
  load().then(function () { if (DEEP.c) openConv(DEEP.c); else if (DEEP.v) go(DEEP.v); else render(); }).catch(function (e) { $('root').textContent = 'Could not reach Project Concierge: ' + e.message; });
})();
