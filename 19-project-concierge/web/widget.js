/* The client-facing portal page and chat widget. Text from the server is always inserted as text, never as HTML.
 * Demo sign-in: the portal user comes from the URL fragment (&u=...) or the "Viewing as" menu; the server derives the client from
 * that user, for local preview only. This is not a client login. */
(function () {
  'use strict';
  var TOKEN_KEY = 'project-concierge.session';
  var version = 0;
  var S = { token: '', user: '', users: [], portal: null, conv: null, busy: false };
  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag), k;
    if (props) for (k in props) { var v = props[k]; if (v === undefined || v === null || v === false) continue;
      if (k === 'class') el.className = v; else if (k === 'text') el.textContent = v; else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v); else el.setAttribute(k, v); }
    for (var i = 2; i < arguments.length; i++) { var c = arguments[i]; if (c === null || c === undefined || c === false) continue;
      (Array.isArray(c) ? c : [c]).forEach(function (x) { if (x !== null && x !== undefined) el.appendChild(typeof x === 'object' ? x : document.createTextNode(String(x))); }); }
    return el;
  }
  function day(iso) { var d = new Date(iso.slice(0, 10) + 'T00:00:00'); return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }); }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' }, cache: 'no-store' };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch(path, o).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.error || 'HTTP ' + r.status); return d; }); });
  }
  function boot() {
    var hv = location.hash || '', m = /t=([A-Za-z0-9_\-]+)/.exec(hv), u = /[&#]u=([A-Za-z0-9_\-]+)/.exec(hv);
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { /* memory only */ } }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { S.token = ''; } }
    if (u) S.user = u[1];
    if (/[&#]open=1/.test(hv)) setTimeout(function () { $('chat').classList.add('on'); }, 50);
    history.replaceState(null, '', location.pathname);
    if (!S.token) { $('page').textContent = 'Open this page from the Project Concierge admin.'; return; }
    api('GET', '/api/portal').then(function (p) { S.users = p.users; if (!p.users.length) throw new Error('Add a portal user to the workspace first.'); if (!S.user) S.user = p.users[0].id; return loadUser(); }).catch(function (e) { $('page').textContent = e.message; });
  }
  function loadUser() {
    var current = ++version;
    S.portal = S.conv = null;
    S.busy = false;
    $('input').value = '';
    $('msgs').textContent = $('chips').textContent = $('rate').textContent = '';
    $('page').textContent = 'Loading project…';
    $('launcher').disabled = true;
    return api('GET', '/api/portal/' + encodeURIComponent(S.user)).then(function (p) {
      if (current !== version) return;
      S.portal = p; S.conv = p.conversation; $('launcher').disabled = false; page(); drawChat();
    }).catch(function (e) { if (current === version) $('page').textContent = e.message; });
  }
  function page() {
    var p = S.portal, pr = p.project, root = $('page'); root.textContent = '';
    var sel = h('select', { onchange: function (e) { S.user = e.target.value; loadUser(); } }, S.users.map(function (u) { var o = h('option', { value: u.id, text: u.name + ' · ' + u.client }); if (u.id === S.user) o.selected = true; return o; }));
    root.appendChild(h('div', { class: 'bar' }, h('div', { class: 'logo', text: (p.agency || 'A').slice(0, 1) }), h('b', { text: p.agency + ' · Client portal' }), h('span', { class: 'grow' }),
      window.top === window ? h('span', { class: 'me', text: 'Preview as' }) : null, window.top === window ? sel : null));
    var ms = h('div', null, p.milestones.map(function (m) {
      return h('div', { class: 'ms' }, h('span', { class: 'd' + (m.status === 'Done' ? ' done' : '') }), h('div', null, h('div', { text: m.title }), h('div', { class: 'muted small', text: m.status })), h('span', { class: 'when', text: day(m.due) }));
    }));
    root.appendChild(h('main', null, h('h1', { text: pr.name }), h('div', { class: 'sub', text: 'Hello ' + p.user.name.split(' ')[0] + '. Here is where your project with ' + p.agency + ' stands.' }),
      h('div', { class: 'cards' },
        h('div', { class: 'card' }, h('h3', { text: 'Status' }), h('span', { class: 'pill' + (pr.status === 'At risk' ? ' risk' : ''), text: pr.status }), ' ', h('span', { class: 'muted', text: pr.phase }),
          h('p', { text: pr.summary }), h('div', { class: 'pm' }, h('div', { class: 'face', text: (p.pm.name || '?').split(' ').map(function (x) { return x[0]; }).join('') }),
            h('div', null, h('b', { text: p.pm.name }), h('div', { class: 'muted small', text: (p.pm.role || '') + ' · ' + (p.pm.email || '') })))),
        h('div', { class: 'card' }, h('h3', { text: 'Milestones' }), ms))));
  }
  function drawChat() {
    var p = S.portal;
    $('human').disabled = $('send').disabled = S.busy;
    $('ch-title').textContent = p.agency + ' assistant';
    var box = $('msgs'); box.textContent = '';
    box.appendChild(h('div', { class: 'm assistant' }, h('div', { class: 'b', text: 'Hi ' + p.user.name.split(' ')[0] + ', I can tell you where your project stands, what’s next, and the status of tickets, invoices and meetings. What would you like to know?' })));
    (S.conv ? S.conv.messages : []).forEach(function (m) {
      var who = m.role === 'pm' ? (m.author || 'Your project manager') : m.role === 'assistant' ? 'Assistant' : null;
      box.appendChild(h('div', { class: 'm ' + m.role }, who ? h('div', { class: 'who', text: who }) : null, h('div', { class: 'b', text: m.text }),
        m.citations && m.citations.length ? h('div', { class: 'srcs' }, m.citations.map(function (c) { return h('span', { title: c.detail, text: c.id + ' · ' + c.title }); })) : null));
    });
    if (S.busy) box.appendChild(h('div', { class: 'typing', text: 'Looking that up…' }));
    box.scrollTop = box.scrollHeight;
    var chips = $('chips'); chips.textContent = '';
    if (!S.conv || S.conv.messages.length < 2) p.suggestions.forEach(function (q) { chips.appendChild(h('button', { text: q, onclick: function () { send(q); } })); });
    var rate = $('rate'); rate.textContent = '';
    if (S.conv && !S.busy) {
      rate.className = 'rate';
      rate.appendChild(document.createTextNode('Helpful?'));
      ['up', 'down'].forEach(function (v) { rate.appendChild(h('button', { class: S.conv.csat === v ? 'on' : '', text: v === 'up' ? '👍' : '👎', onclick: function () { csat(v); } })); });
    }
  }
  function submit(path, data, apply) {
    var current = version;
    S.busy = true; drawChat();
    api('POST', path, data).then(function (r) {
      if (current !== version) return;
      apply(r); S.busy = false; drawChat();
    }).catch(function (e) {
      if (current !== version) return;
      S.busy = false;
      if (data.message) $('input').value = data.message;
      drawChat();
      $('msgs').appendChild(h('div', { role: 'alert', text: 'Could not save. ' + e.message }));
      $('msgs').scrollTop = $('msgs').scrollHeight;
    });
  }
  function received(r) { S.conv = r.conversation; }
  function send(text) {
    text = (text || '').trim(); if (!text || S.busy || !S.portal) return;
    $('input').value = '';
    submit('/api/chat', { user_id: S.user, conversation_id: S.conv ? S.conv.id : '', message: text }, received);
  }
  function csat(v) {
    if (!S.conv || S.busy) return;
    submit('/api/chat/' + S.conv.id + '/csat', { user_id: S.user, value: v }, function () { S.conv.csat = v; });
  }
  function human() {
    if (S.busy || !S.portal) return;
    if (!S.conv) { send('I would like to talk to a person, please.'); return; }
    submit('/api/chat/' + S.conv.id + '/escalate', { user_id: S.user }, received);
  }
  $('launcher').addEventListener('click', function () { $('chat').classList.toggle('on'); $('input').focus(); });
  $('close').addEventListener('click', function () { $('chat').classList.remove('on'); });
  $('send').addEventListener('click', function () { send($('input').value); });
  $('input').addEventListener('keydown', function (e) { if (e.key === 'Enter') send(e.target.value); });
  $('human').addEventListener('click', human);
  boot();
})();
