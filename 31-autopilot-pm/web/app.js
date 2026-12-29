/* Autopilot PM web UI. Vanilla JS, no dependencies.
 * Every string from the API is inserted as text (textContent via h()); innerHTML is never used.
 * Session token: from the URL fragment (#t=...), kept in sessionStorage for this tab, sent as X-Session-Token. */
(function () {
  'use strict';
  var TOKEN_KEY = 'autopilot.session';
  var S = { token: '', status: null, siblings: [], runs: [], run: null, next: 0, events: [], poll: null, open: {}, busy: {}, view: 0 };
  var ICONS = {
    start: '<path d="M6 4l14 8-14 8z"/>', discover: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    connect: '<path d="M9 7l-4 4a3 3 0 0 0 4 4l1-1M15 17l4-4a3 3 0 0 0-4-4l-1 1M9 15l6-6"/>', plan: '<path d="M4 6h16M4 12h10M4 18h7"/>',
    call: '<path d="M5 12h14M13 6l6 6-6 6"/>', skip: '<path d="M6 6l12 12M18 6L6 18"/>', synth: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 11h8M8 15h6"/>',
    end: '<path d="M5 12.5l4.5 4.5L19 7.5"/>'
  };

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
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function icon(name) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 24 24');
    var doc = new DOMParser().parseFromString('<svg xmlns="http://www.w3.org/2000/svg">' + (ICONS[name] || ICONS.plan) + '</svg>', 'image/svg+xml');
    Array.prototype.forEach.call(doc.documentElement.childNodes, function (n) { s.appendChild(document.importNode(n, true)); });
    return s;
  }
  function toast(m) { var t = $('toast'); t.textContent = m; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(function () { t.hidden = true; }, 2600); }
  function api(path, body) {
    var o = { method: body ? 'POST' : 'GET', headers: { 'X-Session-Token': S.token } };
    if (body) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.status); return j; }); });
  }
  function secs(t) { var m = Math.floor(t / 60), s = (t % 60).toFixed(1); return (m ? m + ':' + (s < 10 ? '0' : '') : '') + s + 's'; }

  // ------------------------------------------------------------------ left column
  function renderCadences() {
    var box = clear($('cadences')), running = S.run && S.run.status === 'running';
    S.status.cadences.forEach(function (c) {
      box.appendChild(h('div', { class: 'cad' + (S.run && S.run.cadence === c.id ? ' active' : '') },
        h('div', { class: 't' }, c.title, h('span', { class: 'w', text: c.when })), h('div', { class: 'g', text: c.goal }),
        h('div', { class: 'b' },
          h('button', { class: 'btn primary', type: 'button', disabled: running, onclick: function () { start(c.id, 'live'); }, title: 'Call the sibling tools now' }, 'Run live'),
          c.recorded ? h('button', { class: 'btn', type: 'button', disabled: running, onclick: function () { start(c.id, 'replay'); }, title: 'Replay a recorded run' }, 'Replay recorded') : null)));
    });
  }
  function renderSiblings() {
    var box = clear($('siblings'));
    $('sib-count').textContent = S.siblings.filter(function (s) { return s.present; }).length + ' found';
    S.siblings.forEach(function (s) {
      var st = S.busy[s.folder] || s.status.replace(/ /g, '-');
      var row = h('div', { class: 'sib' + (S.open[s.folder] ? ' open' : ''), onclick: function () { S.open[s.folder] = !S.open[s.folder]; renderSiblings(); } },
        h('div', { class: 'row' }, h('span', { class: 'dot ' + st }), h('span', { class: 'num', text: s.folder.slice(0, 2) }), h('span', { class: 'n', text: s.name }),
          h('span', { class: 'tc', text: s.present ? (s.tools.length ? s.tools.length + ' tools' : '') : 'missing' })));
      if (S.open[s.folder]) row.appendChild(h('div', { class: 'tools' }, s.tools.length ? s.tools.map(function (t) {
        return h('span', { class: 'tool' + (t.allowed ? '' : ' blocked'), title: t.allowed ? 'allowed' : 'blocked by the safety policy', text: t.name });
      }) : h('span', { class: 'tool', text: s.detail || 'not contacted yet' })));
      box.appendChild(row);
    });
  }
  function renderHistory() {
    var box = clear($('history'));
    if (!S.runs.length) { box.appendChild(h('div', { class: 'hist', text: 'No runs yet.' })); return; }
    S.runs.forEach(function (r) {
      box.appendChild(h('button', { class: 'hist' + (S.run && S.run.id === r.id ? ' active' : ''), type: 'button', onclick: function () { open(r.id); } },
        h('span', null, r.title + (r.mode === 'replay' ? ' (replay)' : '')), h('span', { class: 'm', text: r.calls + ' calls · ' + r.status })));
    });
  }
  function refreshLeft() {
    return Promise.all([api('siblings'), api('runs')]).then(function (r) {
      S.siblings = r[0].siblings; S.runs = r[1].runs;
      $('sib-pill').textContent = S.siblings.filter(function (s) { return s.present; }).length + ' sibling tools';
      renderSiblings(); renderHistory(); renderCadences();
    });
  }

  // ------------------------------------------------------------------ run log
  function start(cadence, mode) {
    api('run', { cadence: cadence, mode: mode }).then(function (r) { open(r.id, true); }).catch(function (e) { toast(e.message); });
  }
  function open(id, fresh) {
    clearTimeout(S.poll);
    S.view += 1;
    S.run = { id: id, status: 'running' }; S.next = 0; S.events = []; S.busy = {};
    clear($('log')); renderBrief(null);
    poll(fresh);
  }
  function poll() {
    var view = S.view, id = S.run.id;
    api('run/' + encodeURIComponent(id) + '?since=' + S.next).then(function (r) {
      if (view !== S.view || id !== S.run.id) return;
      S.run = r; S.next = r.next;
      r.events.forEach(addEvent);
      renderHead();
      if (r.status === 'running') S.poll = setTimeout(poll, 350);
      else { S.busy = {}; renderBrief(r.brief); refreshLeft(); }
    }).catch(function (e) { if (view === S.view) toast(e.message); });
  }
  function renderHead() {
    var r = S.run, ev = S.events;
    var calls = ev.filter(function (e) { return e.type === 'call'; }).length, ok = ev.filter(function (e) { return e.type === 'result' && e.ok; }).length;
    var bad = ev.filter(function (e) { return (e.type === 'result' || e.type === 'connect') && e.ok === false; }).length, skip = ev.filter(function (e) { return e.type === 'skip'; }).length;
    var plan = ev.filter(function (e) { return e.type === 'plan'; })[0], total = plan && plan.steps ? plan.steps : 0;
    var last = ev.length ? ev[ev.length - 1].t : 0;
    var bar = h('span'); bar.style.width = (r.status !== 'running' ? 100 : total ? Math.min(95, 15 + 80 * (ok + bad + skip) / total) : 8) + '%';
    clear($('log-head')).appendChild(h('div', null,
      h('div', { class: 'run-title' }, h('h1', { text: r.title || 'Run' }), h('span', { class: 'badge ' + r.status, text: r.status }), r.mode === 'replay' ? h('span', { class: 'badge', text: 'recorded replay' }) : h('span', { class: 'badge', text: 'live' })),
      h('div', { class: 'counters' }, h('span', null, 'elapsed ', h('b', { text: secs(last) })), h('span', null, 'calls ', h('b', { text: calls })), h('span', null, 'answered ', h('b', { text: ok })),
        h('span', null, 'failed ', h('b', { text: bad })), h('span', null, 'skipped ', h('b', { text: skip })), r.injection_flags ? h('span', null, 'injection flags ', h('b', { text: r.injection_flags })) : null),
      h('div', { class: 'progress' }, bar)));
    var th = document.querySelector('.thinking');
    if (th) th.remove();
    if (r.status === 'running') $('log').appendChild(h('div', { class: 'thinking' }, h('i'), h('i'), h('i'), 'working'));
  }
  function addEvent(e) {
    S.events.push(e);
    var log = $('log');
    if (e.type === 'result') {
      var card = document.getElementById('ev-' + e.step);
      if (card) {
        S.busy[e.server] = e.ok ? 'connected' : 'failed'; renderSiblings();
        card.querySelector('.body').appendChild(resultBlock(e));
        if (!e.ok) card.classList.add('bad');
        return scroll();
      }
    }
    if (e.type === 'call') { S.busy[e.server] = 'busy'; renderSiblings(); }
    if (e.type === 'connect') {
      S.busy[e.server] = e.ok ? 'connected' : 'failed'; renderSiblings();
      var pool = document.getElementById('connect-pool');
      if (e.ok && pool) {
        pool.appendChild(h('span', { class: 'chip', title: e.summary + ' (' + e.ms + ' ms)', text: e.server }));
        var c = document.getElementById('connect-count'); c.textContent = pool.childNodes.length + ' connected over MCP stdio (initialize, tools/list)';
        return scroll();
      }
    }
    var compact = e.type === 'connect' || e.type === 'discover';
    var cls = 'ev ' + e.type + (compact ? ' compact' : '') + (e.ok === false || (e.type === 'end' && !e.ok) ? ' bad' : '');
    var head;
    if (e.type === 'call' || e.type === 'skip' || e.type === 'result') {
      head = h('div', { class: 'h' }, h('span', { class: 'step', text: e.step }), h('span', { class: 'srv', text: e.server }), h('span', { class: 'tl', text: e.tool }));
    } else if (e.type === 'connect') {
      head = h('div', { class: 'h' }, h('span', { class: 'srv', text: e.server }), h('span', { class: 'chip' + (e.ok ? '' : ' warn'), text: e.ok ? 'connected' : 'unreachable' }), h('span', { class: 'ms', text: e.ms + ' ms' }));
    } else {
      head = h('div', { class: 'h', text: { start: 'Run started', discover: 'Discovery', plan: e.by === 'claude' ? 'Plan (by Claude)' : 'Plan', synth: 'Brief', end: 'Finished' }[e.type] || e.type });
    }
    var body = h('div', { class: 'body' }, head,
      e.summary ? h('div', { class: 'sum', text: e.summary }) : null,
      e.input ? h('pre', { class: 'args', text: JSON.stringify(e.input, null, 1) }) : null,
      e.reasoning ? h('div', { class: 'why' }, h('b', { text: 'Why: ' }), e.reasoning) : null);
    if (e.type === 'result') body.appendChild(resultBlock(e));
    if (e.type === 'discover') body.appendChild(h('div', null, h('div', { class: 'sum', id: 'connect-count' }), h('div', { class: 'chips', id: 'connect-pool' })));
    log.appendChild(h('div', { class: cls, id: e.step && e.type !== 'skip' ? 'ev-' + e.step : null }, h('div', { class: 'ts', text: '+' + secs(e.t) }), h('div', { class: 'ic' }, icon(e.type)), body));
    scroll();
  }
  function resultBlock(e) {
    return h('div', { class: 'res' },
      h('div', null, h('span', { class: 'st ' + (e.ok ? 'ok' : 'fail'), text: e.ok ? 'RESULT' : 'FAILED' }), ' ', h('span', { class: 'ms', text: (e.ms || 0) + ' ms' })),
      h('div', { class: 'sum', text: e.summary }),
      e.highlights && e.highlights.length ? h('ul', null, e.highlights.map(function (x) { return h('li', { text: x }); })) : null,
      h('div', { class: 'chips' }, (e.flags || []).map(function (f) { return h('span', { class: 'chip warn', text: 'injection flagged: ' + f }); }),
        e.entities ? Object.keys(e.entities).map(function (k) { return h('span', { class: 'chip', text: k + ': ' + e.entities[k].join(', ') }); }) : null),
      e.data_preview ? h('details', null, h('summary', null, 'Raw result'), h('pre', { class: 'args', text: e.data_preview })) : null);
  }
  function scroll() { var c = document.querySelector('.center'); c.scrollTop = c.scrollHeight; }

  // ------------------------------------------------------------------ brief
  function stepRef(sid) {
    return h('button', { class: 'sref', type: 'button', onclick: function () {
      var el = document.getElementById('ev-' + sid); if (!el) return;
      el.scrollIntoView({ behavior: 'smooth', block: 'center' }); el.classList.add('flash'); setTimeout(function () { el.classList.remove('flash'); }, 1600);
    } }, sid);
  }
  function rich(text) {
    var out = [], re = /\[(S\d+)\]/g, last = 0, m;
    while ((m = re.exec(text))) { out.push(text.slice(last, m.index)); out.push(stepRef(m[1])); last = re.lastIndex; }
    out.push(text.slice(last)); return out;
  }
  function renderBrief(b) {
    var box = clear($('brief'));
    if (!b) { box.appendChild(h('div', { class: 'brief-empty', text: S.run && S.run.status === 'running' ? 'Writing the brief when the run finishes…' : 'The brief appears here when a run finishes.' })); return; }
    var by = b.by === 'claude' ? 'Written by Claude · every number checked against the cited steps' : b.by === 'saved' ? 'Saved demo brief · same checks as a live Claude brief' : 'Written from the step results (Claude off)';
    box.appendChild(h('div', { class: 'kicker', text: S.run.title + ' · brief' }));
    box.appendChild(h('h1', { text: b.headline }));
    box.appendChild(h('div', { class: 'by', text: by }));
    box.appendChild(h('ul', null, b.bullets.map(function (x) {
      var parts = x.text.split(': '); var lead = parts.length > 1 ? parts.shift() : '';
      return h('li', null, lead ? h('b', { text: lead + ': ' }) : null, rich(parts.join(': ')));
    })));
    if (b.gaps && b.gaps.length) box.appendChild(h('div', { class: 'gaps' }, h('h3', { text: 'Gaps (handled gracefully)' }), b.gaps.map(function (g) { return h('div', { class: 'gap', text: '• ' + g }); })));
    box.appendChild(h('div', { class: 'actions' },
      h('button', { class: 'btn primary', type: 'button', onclick: function () { api('export/' + encodeURIComponent(S.run.id), {}).then(function (r) { window.open(r.url, '_blank', 'noopener'); }); } }, 'Export brief (.md)'),
      h('button', { class: 'btn', type: 'button', onclick: function () {
        var txt = b.headline + '\n\n' + b.bullets.map(function (x) { return '- ' + x.text; }).join('\n');
        if (navigator.clipboard) navigator.clipboard.writeText(txt).then(function () { toast('Copied'); });
      } }, 'Copy')));
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    var m = /#t=([A-Za-z0-9_\-]+)/.exec(location.hash);
    var auto = /[#&]run=([a-z]+)(?:-([a-z]+))?/.exec(location.hash);
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { } history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { } }
    if (!S.token) { $('log-head').textContent = 'Open Autopilot PM with the link printed in the terminal (it contains the session key).'; return; }
    api('status').then(function (st) {
      S.status = st;
      $('mode-pill').textContent = st.demo ? 'demo mode' : 'your data'; $('mode-pill').className = 'pill' + (st.demo ? '' : ' on');
      $('ai-pill').textContent = st.ai === 'live' ? 'Claude: live planner' : st.ai === 'saved' ? 'Claude: saved demo briefs' : 'Claude: off (rule planner)';
      $('ai-pill').className = 'pill' + (st.ai === 'live' ? ' on' : '');
      renderCadences();
      return refreshLeft();
    }).then(function () { if (auto) start(auto[1], auto[2] || 'replay'); }).catch(function (e) { $('log-head').textContent = 'Could not load: ' + e.message; });
  }
  boot();
})();
