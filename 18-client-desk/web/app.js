/* Client Desk web UI. Vanilla JS, no dependencies.
 * Safety: ticket text is inserted as text only (h() uses createTextNode); innerHTML is never used with data.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and sent as X-Session-Token.
 */
(function () {
  'use strict';
  var TOKEN_KEY = 'clientdesk.session';
  var S = { token: '', status: null, q: null, view: 'triage', sel: null, ticket: null, filter: '', mode: 'reply', draft: null };

  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) Object.keys(props).forEach(function (k) {
      var v = props[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') el.className = v;
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
      else if (k === 'text') el.textContent = v;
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
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function toast(m) { var t = $('toast'); t.textContent = m; t.classList.remove('hidden'); clearTimeout(toast._t); toast._t = setTimeout(function () { t.classList.add('hidden'); }, 2400); }
  function api(method, path, body) {
    var o = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' } };
    if (body !== undefined) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.detail || j.error || 'HTTP ' + r.status); return j; }); });
  }
  function dur(min) {
    var a = Math.abs(min), s = a >= 60 * 8 ? Math.floor(a / 480) + 'd ' + Math.round((a % 480) / 60) + 'h' : a >= 60 ? Math.floor(a / 60) + 'h ' + (a % 60) + 'm' : a + 'm';
    return min < 0 ? s + ' over' : s;
  }
  function stamp(iso) { return new Date(iso).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' }) + ' UTC'; }

  var queueRequest = 0, detailRequest = 0, draftRequest = 0;
  var edits = new Map();
  function load(keepId) {
    var request = ++queueRequest;
    return Promise.all([api('GET', 'status'), api('GET', 'queue')]).then(function (r) {
      if (request !== queueRequest) return;
      S.status = r[0]; S.q = r[1];
      var current = S.q.tickets.find(function (t) { return t.id === S.sel; });
      if (current && keepId === S.sel && !S.filter && !current.views.includes(S.view)) {
        S.view = current.status === 'solved' ? 'solved' : 'open';
      }
      var visible = rows();
      if (!visible.some(function (t) { return t.id === S.sel; })) S.sel = visible.length ? visible[0].id : null;
      renderNav(); renderQueue();
      if (S.status.refreshing) setTimeout(function () { if (request === queueRequest) load(); }, 900);
      else if (!keepId || keepId === S.sel || !S.ticket || S.ticket.id !== S.sel) openTicket();
    }).catch(function (e) { toast(e.message); });
  }

  function renderNav() {
    var st = S.status;
    $('brandSub').textContent = st.demo ? 'demo · Brightwork Studio' : 'request desk';
    var p = $('aiPill'); p.className = 'pill ' + st.ai;
    p.textContent = st.ai === 'live' ? 'Claude: live triage' : st.ai === 'saved' ? 'Claude: saved demo answers' : 'Claude off: rule-based triage';
    $('guard').textContent = (st.injection_flags || []).length ? '🛡 ' + st.injection_flags.length + ' possible injected instruction(s) flagged' : '';
    $('warnings').textContent = (st.warnings || []).join(' ');
    var nav = clear($('views'));
    S.q.views.forEach(function (v, i) {
      nav.appendChild(h('button', { class: 'view' + (S.view === v.id ? ' on' : ''), type: 'button', title: 'Press ' + (i + 1), onclick: function () { setView(v.id); } },
        h('span', { class: 'lbl', text: v.label }), h('span', { class: 'n' + ((v.id === 'sla' || v.id === 'urgent') && v.count ? ' hot' : ''), text: String(v.count) })));
    });
  }

  function rows() {
    return S.q.tickets.filter(function (t) {
      if (S.filter) return (t.id + ' ' + t.subject + ' ' + t.requester + ' ' + t.account + ' ' + t.summary).toLowerCase().indexOf(S.filter.toLowerCase()) >= 0;
      return t.views.indexOf(S.view) >= 0;
    });
  }
  function setView(v) { S.view = v; S.filter = ''; $('search').value = ''; var r = rows(); S.sel = r.length ? r[0].id : null; renderNav(); renderQueue(); openTicket(); }

  function slaCell(t) {
    var n = t.sla_next;
    if (t.status === 'solved') return h('span', { class: 'sla met', text: 'solved' });
    if (!n) return h('span', { class: 'sla paused', text: t.status === 'pending' ? 'paused' : '-' });
    return h('span', { class: 'sla ' + n.state.replace(' ', ''), title: 'due ' + stamp(n.due) }, n.state === 'breached' ? '⚠ ' + dur(n.left_min) : dur(n.left_min));
  }

  function renderQueue() {
    var v = S.q.views.filter(function (x) { return x.id === S.view; })[0];
    $('viewTitle').textContent = S.filter ? 'Search: ' + S.filter : v ? v.label : '';
    var r = rows();
    $('viewSub').textContent = r.length + ' ticket(s) · ranked by priority, then SLA time left · business hours ' + (S.status.demo ? 'Mon–Fri 9:00–17:00 UTC' : 'from team.json');
    var hl = S.q.headline, k = clear($('kpis'));
    [['open', 'open tickets', 'acc', 'open'], ['new', 'need triage', 'acc', 'triage'], ['breached', 'SLA breached', 'bad', 'sla'], ['at_risk', 'SLA at risk', 'warn', 'sla'],
     ['scope_flags', 'scope reviews', 'warn', 'scope'], ['p1', 'P1 incidents', 'bad', 'urgent']].forEach(function (x) {
      k.appendChild(h('div', { class: 'kpi ' + (hl[x[0]] ? x[2] : ''), onclick: function () { setView(x[3]); } }, h('b', { text: String(hl[x[0]]) }), h('span', { text: x[1] })));
    });
    var tb = clear($('rows'));
    r.forEach(function (t) {
      tb.appendChild(h('tr', { class: S.sel === t.id ? 'sel' : '', onclick: function () { S.sel = t.id; renderQueue(); openTicket(); } },
        h('td', null, h('span', { class: 'pri ' + t.priority, text: t.priority })),
        h('td', null, h('div', null, h('span', { class: 'tid', text: t.id + ' · ' + t.channel + '  ' }), h('span', { class: 'subj', text: t.subject })),
          h('div', { class: 'sum', text: t.summary }),
          h('div', { class: 'flags' }, t.suspicious ? h('span', { class: 'tag sus', text: 'Suspicious' }) : null,
            t.scope_flags ? h('span', { class: 'tag scope', text: 'Scope review' }) : null,
            t.triage_by === 'claude' ? h('span', { class: 'tag ai', text: 'AI triaged' }) : null)),
        h('td', null, h('div', { class: 'who', text: t.requester }), h('div', { class: 'acct', text: t.account || 'unknown sender' })),
        h('td', null, h('div', { text: t.type }), h('div', { class: 'acct', text: t.team })),
        h('td', null, t.assignee ? h('span', { text: t.assignee }) : h('span', { class: 'unassigned', text: '→ ' + (t.suggested_assignee || 'unassigned') })),
        h('td', null, slaCell(t)),
        h('td', null, h('span', { class: 'st ' + t.status, text: t.status }))));
    });
    if (!r.length) tb.appendChild(h('tr', null, h('td', { colspan: '7', class: 'muted', style: 'padding:40px;text-align:center', text: 'Nothing in this view. Nice.' })));
  }

  function openTicket() {
    var request = ++detailRequest;
    ++draftRequest;
    if (!S.ticket || S.ticket.id !== S.sel) {
      S.mode = 'reply';
      $('panel').scrollTop = 0;
    }
    S.ticket = null; S.draft = null;
    clear($('panel'));
    if (!S.sel) { clear($('panel')).appendChild(h('div', { class: 'empty', text: 'Pick a ticket.' })); return; }
    var id = S.sel;
    api('GET', 'ticket/' + encodeURIComponent(id)).then(function (t) { if (request !== detailRequest || S.sel !== id) return; S.ticket = t; S.draft = t.draft; renderPanel(); }).catch(function (e) { toast(e.message); });
  }

  function update(body, msg) {
    if (!S.ticket || S.ticket.id !== S.sel) return;
    var id = S.sel, key = JSON.stringify([id, S.mode]), text = edits.get(key);
    return api('POST', 'ticket/' + encodeURIComponent(id), body).then(function () {
      if ((body.reply || body.note) && edits.get(key) === text) edits.delete(key);
      toast(msg || 'Saved (on this computer only)');
      return load(id);
    }).catch(function (e) { toast(e.message); });
  }

  function sel(label, value, opts, onchange) {
    var s = h('select', { onchange: function () { onchange(s.value); } }, opts.map(function (o) { var op = h('option', { value: o[0], text: o[1] }); if (o[0] === value) op.selected = true; return op; }));
    return h('label', null, label, s);
  }

  function clock(name, c, total) {
    var cls = c.state === 'breached' ? 'breached' : c.state === 'at risk' ? 'atrisk' : c.state === 'met' ? 'met' : '';
    var val = c.done ? (c.state === 'met' ? 'Met' : 'Missed') : c.state === 'paused' ? 'Paused' : dur(c.left_min);
    var pct = c.done ? 100 : Math.max(3, Math.min(100, 100 - (c.left_min / total) * 100));
    return h('div', { class: 'clock ' + cls }, h('div', { class: 'k', text: name }), h('div', { class: 'v', text: val }),
      h('div', { class: 'd', text: (c.done ? 'was due ' : c.state === 'paused' ? 'waiting on the client; due ' : 'due ') + stamp(c.due) }), h('div', { class: 'bar' }, h('i', { style: 'width:' + pct + '%' })));
  }

  function verdictCls(v) { return v === 'out of scope' ? 'out' : v === 'over limit' ? 'over' : v === 'not in SOW' ? 'new' : 'in'; }

  function renderPanel() {
    var t = S.ticket, p = clear($('panel'));
    var agents = [['', 'Unassigned']].concat(S.q.agents.map(function (a) { return [a, a]; }));
    p.appendChild(h('div', { class: 'ph' },
      h('div', { class: 'top' }, h('span', { class: 'pri ' + t.priority, text: t.priority }), h('span', { text: t.id + ' · via ' + t.channel + ' · opened ' + stamp(t.created) })),
      h('h2', { text: t.subject }),
      h('div', { class: 'ctrls' },
        sel('Status', t.status, [['new', 'New'], ['open', 'Open'], ['pending', 'Pending (waiting on client)'], ['solved', 'Solved']], function (v) { update({ status: v }); }),
        sel('Priority', t.priority, [['P1', 'P1 urgent'], ['P2', 'P2 high'], ['P3', 'P3 normal'], ['P4', 'P4 low']], function (v) { update({ priority: v }, 'Priority set; SLA clocks recalculated'); }),
        sel('Assignee', t.assignee, agents, function (v) { update({ assignee: v }); }))));
    var b = h('div', { class: 'pb' });
    p.appendChild(b);
    if (t.suspicious) b.appendChild(h('div', { class: 'sus' }, h('b', { text: 'Suspicious ticket. ' }),
      (t.injection || []).length ? 'Possible AI instruction (“' + t.injection.join('”, “') + '”). Review the sender and suggested route.' : 'Review the sender and the message before replying.'));
    var tri = t.triage || {}, rules = tri.rules || {};
    var differs = tri.by === 'claude' && (rules.priority !== tri.priority || rules.type !== tri.type);
    b.appendChild(h('div', { class: 'card' },
      h('h3', null, 'Triage', h('span', { class: 'by', text: tri.by === 'claude' ? (S.status.ai === 'saved' ? '· Claude (saved demo answer, checked)' : '· Claude, checked') : '· rule-based' }), h('span', { class: 'sp' }),
        h('button', { class: 'primary', type: 'button', onclick: function () { update({ apply_triage: true, priority: tri.priority }, 'Triage applied: assigned to ' + (tri.assignee || 'nobody')); } }, 'Apply triage ', h('kbd', { text: 'a' }))),
      h('div', { class: 'tri' },
        h('div', { text: 'Summary' }), h('div', { text: tri.summary || '' }),
        tri.ask_quote ? [h('div', { text: 'They asked' }), h('div', { class: 'quote', text: '“' + tri.ask_quote + '”' })] : null,
        h('div', { text: 'Type' }), h('div', { text: tri.type }),
        h('div', { text: 'Route to' }), h('div', { text: tri.team + (tri.assignee ? ' → ' + tri.assignee : '') }),
        differs ? [h('div', { text: 'Rules said' }), h('div', { class: 'diff', text: rules.type + ', ' + rules.priority + ' (Claude read the context differently)' })] : null)));
    var policy = t.sla.targets;
    b.appendChild(h('div', { class: 'card' }, h('h3', { text: 'SLA (' + t.priority + ', business hours)' }),
      h('div', { class: 'clocks' }, clock('First response', t.sla.first_response, policy[0]), clock('Resolution', t.sla.resolution, policy[1]))));
    var risky = (t.scope || []).filter(function (f) { return f.verdict !== 'in scope'; });
    if ((t.scope || []).length) {
      b.appendChild(h('div', { class: 'card' + (risky.length ? ' scopecard' : '') }, h('h3', { text: risky.length ? 'Scope check: needs a decision' : 'Scope check: possible match' }),
        t.scope.map(function (f) {
          return h('div', { class: 'flag' }, h('span', { class: 'verdict ' + verdictCls(f.verdict), text: f.verdict.charAt(0).toUpperCase() + f.verdict.slice(1) }),
            h('div', { class: 'quote', text: '“' + f.quote + '”' }),
            h('div', { class: 'muted', text: f.clause ? (f.clause_kind === 'exclusion' ? 'SOW excludes: ' : f.clause_kind === 'limit' ? 'SOW limit: ' : 'SOW covers: ') + f.clause : 'No clear match. Check the agreement before quoting.' }));
        })));
    }
    b.appendChild(composer(t));
    t.messages.slice().reverse().forEach(function (m) {
      b.appendChild(h('div', { class: 'msg ' + m.side }, h('div', { class: 'mh' }, h('b', { text: m.sender }),
        h('span', { class: 'side', text: m.side === 'note' ? 'internal note' : m.side === 'team' ? 'agent' : 'client' }), h('span', { class: 't', text: stamp(m.when) })),
        h('div', { class: 'mb', text: m.body })));
    });
    var a = t.account_info;
    if (a) {
      b.appendChild(h('div', { class: 'card' }, h('h3', { text: a.name + (a.tier ? ' · ' + a.tier : '') }),
        h('div', { class: 'kv' }, h('div', { text: 'Project' }), h('div', { text: (a.project || {}).name || '' }), h('div', { text: 'Status' }), h('div', { text: (a.project || {}).status || '' }),
          (a.project || {}).next_milestone ? [h('div', { text: a.project.next_milestone.name }), h('div', { text: a.project.next_milestone.date })] : null,
          h('div', { text: 'Lead' }), h('div', { text: a.lead || '' }), h('div', { text: 'Open tickets' }), h('div', { text: String((a.open_tickets || []).length) })),
        h('div', { class: 'muted small', style: 'margin-top:8px', text: 'SOW covers' }), h('ul', { class: 'lst' }, (a.sow.in_scope || []).map(function (x) { return h('li', { text: x }); })),
        h('div', { class: 'muted small', text: 'SOW excludes' }), h('ul', { class: 'lst x' }, (a.sow.exclusions || []).map(function (x) { return h('li', { text: x }); }))));
    }
  }

  function composer(t) {
    var d = S.draft;
    var ta = h('textarea', { placeholder: S.mode === 'note' ? 'Add a local note.' : 'Write a reply, pick a macro, or press r for an AI draft.' });
    var key = JSON.stringify([t.id, S.mode]);
    if (edits.has(key)) ta.value = edits.get(key);
    else if (S.mode === 'reply' && d) ta.value = d.body;
    ta.addEventListener('input', function () { edits.set(key, ta.value); ++draftRequest; });
    var macros = h('select', { onchange: function () { if (macros.value) getDraft(macros.value); } }, h('option', { value: '', text: 'Apply macro…' }),
      (S.status.macros || []).map(function (m) { return h('option', { value: m.id, text: m.name }); }));
    var modeText = d ? ({ claude: 'Claude draft, checked against the ticket and SOW', saved: 'Claude draft (saved demo answer), checked', macro: 'Macro: ' + (d.macro || '') }[d.mode] || d.mode) : '';
    var box = h('div', { class: 'composer' + (S.mode === 'note' ? ' note-mode' : '') },
      h('div', { class: 'tabs' }, h('button', { class: S.mode === 'reply' ? 'on' : '', type: 'button', onclick: function () { S.mode = 'reply'; renderPanel(); } }, 'Reply'),
        h('button', { class: S.mode === 'note' ? 'on' : '', type: 'button', onclick: function () { S.mode = 'note'; renderPanel(); } }, 'Internal note'), h('span', { class: 'spacer' }),
        S.mode === 'reply' ? macros : null),
      S.mode === 'reply' && d ? (d.notes || []).map(function (n) { return h('div', { class: 'note', text: n }); }) : null,
      ta,
      h('div', { class: 'cfoot' },
        S.mode === 'reply' ? [
          h('button', { class: 'ghost', type: 'button', onclick: function () { getDraft(''); } }, '✦ AI draft ', h('kbd', { text: 'r' })),
          h('button', { class: 'ghost', type: 'button', onclick: function () { if (navigator.clipboard) navigator.clipboard.writeText(ta.value).then(function () { toast('Copied. Send it from your mail or helpdesk.'); }); } }, 'Copy'),
          h('button', { class: 'primary', type: 'button', title: 'Records that you sent this reply yourself; stops the first-response clock', onclick: function () { if (ta.value.trim()) update({ reply: ta.value, agent: S.status.user_name }, 'Logged as replied. (Nothing was sent from here.)'); } }, 'Log as replied')
        ] : h('button', { class: 'primary', type: 'button', onclick: function () { if (ta.value.trim()) update({ note: ta.value, agent: S.status.user_name }, 'Note added'); } }, 'Add note'),
        h('span', { class: 'info', text: S.mode === 'reply' ? (modeText || 'Never sent from here') : 'Saved locally' })));
    return box;
  }

  function getDraft(macro) {
    if (!S.ticket || S.ticket.id !== S.sel) return;
    var id = S.sel, request = ++draftRequest;
    S.mode = 'reply';
    if (!macro) toast(S.status.ai === 'live' ? 'Claude is drafting…' : 'Drafting…');
    api('POST', 'draft/' + encodeURIComponent(id), { macro: macro }).then(function (d) {
      if (request !== draftRequest || id !== S.sel || S.mode !== 'reply') return;
      edits.delete(JSON.stringify([id, 'reply']));
      S.draft = d; renderPanel(); toast('Draft ready for review.');
    }).catch(function (e) { if (request === draftRequest) toast(e.message); });
  }

  function move(dlt) {
    var r = rows(); if (!r.length) return;
    var i = r.map(function (x) { return x.id; }).indexOf(S.sel);
    i = i < 0 ? 0 : Math.max(0, Math.min(r.length - 1, i + dlt));
    S.sel = r[i].id; renderQueue(); openTicket();
  }

  function boot() {
    var m = /[#&]t=([^&]+)/.exec(location.hash || '');
    if (m) { S.token = decodeURIComponent(m[1]); try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { /* ignore */ } history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { S.token = ''; } }
    if (!S.token) { $('panel').appendChild(h('div', { class: 'empty', text: 'Open the link printed in the terminal (it carries this session’s private key).' })); return; }
    $('refreshBtn').addEventListener('click', function () { api('POST', 'refresh', {}).then(function () { setTimeout(load, 600); }); });
    $('search').addEventListener('input', function () { if (!S.q) return;
      S.filter = $('search').value.trim();
      var matches = rows();
      S.sel = matches.length ? matches[0].id : null;
      renderQueue(); openTicket(); });
    Array.prototype.forEach.call(document.querySelectorAll('[data-close]'), function (b) { b.addEventListener('click', function () { $('help').classList.add('hidden'); }); });
    document.addEventListener('keydown', function (e) {
      var tag = (e.target && e.target.tagName) || '';
      if (e.key === 'Escape') { $('help').classList.add('hidden'); if (tag === 'INPUT' || tag === 'TEXTAREA') e.target.blur(); return; }
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.metaKey || e.ctrlKey || e.altKey) return;
      if (!S.q || !$('help').classList.contains('hidden')) return;
      if (e.key === 'j' || e.key === 'ArrowDown') { e.preventDefault(); move(1); }
      else if (e.key === 'k' || e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
      else if (e.key === 'a' && S.ticket) { var tri = S.ticket.triage || {}; update({ apply_triage: true, priority: tri.priority }, 'Triage applied'); }
      else if (e.key === 'r') { e.preventDefault(); getDraft(''); }
      else if (e.key === 'n' && S.ticket) { e.preventDefault(); S.mode = 'note'; renderPanel(); var ta = document.querySelector('.composer textarea'); if (ta) ta.focus(); }
      else if (e.key === '/') { e.preventDefault(); $('search').focus(); }
      else if (e.key === '?') $('help').classList.remove('hidden');
      else if (/^[1-8]$/.test(e.key) && S.q) { var v = S.q.views[Number(e.key) - 1]; if (v) setView(v.id); }
    });
    load();
  }
  boot();
})();
