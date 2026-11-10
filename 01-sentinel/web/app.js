/* Sentinel web UI. Vanilla JS, no dependencies, works offline against the local server.
 *
 * Safety rules followed throughout this file:
 *  - Every string that comes from the API is inserted with textContent / createTextNode (via h()).
 *    innerHTML is never used. Evidence excerpts are client emails and Slack messages: treat as hostile.
 *  - Links from the API are only rendered when they are http(s)/mailto, or same-origin /reports/ paths.
 *  - The session token is read from the URL fragment (#t=...), kept in sessionStorage for reloads of
 *    this tab only, sent as X-Sentinel-Token on every /api call, and removed from the visible URL.
 */
(function () {
  'use strict';

  var TOKEN_KEY = 'sentinel.session';
  var CATS = [
    { id: 'all', label: 'All' },
    { id: 'client', label: 'Client' },
    { id: 'delivery', label: 'Delivery' },
    { id: 'sales', label: 'Sales' },
    { id: 'admin', label: 'Admin' }
  ];
  var SOURCE_ICON = { gmail: 'mail', email: 'mail', mail: 'mail', slack: 'chat', jira: 'ticket',
    salesforce: 'cloud', hubspot: 'hub', files: 'file', file: 'file', csv: 'file', plugin: 'plug' };
  var SOURCE_LABEL = { gmail: 'Email', email: 'Email', slack: 'Slack', jira: 'Jira', salesforce: 'Salesforce',
    hubspot: 'HubSpot', files: 'File drop', plugin: 'Plugin' };
  var REPORT_KINDS = [
    { id: 'daily', label: 'Daily briefing', desc: 'Today’s ranked next steps with evidence.' },
    { id: 'weekly', label: 'Weekly client report', desc: 'Per client: health and trend, open loops, what changed.' },
    { id: 'portfolio', label: 'Portfolio report', desc: 'Every client on one page, worst first.' }
  ];
  var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  var S = {
    token: '',
    view: 'boot',
    status: null,
    briefing: null,
    briefingError: null,
    reports: [],
    category: 'all',
    client: null,
    selectedId: null,
    expanded: {},
    showHandled: false,
    showLater: false,
    refreshing: false,
    pollTimer: null,
    progressTimer: null,
    autoRefreshed: false,
    citations: {},
    lastGreeting: '',
    speaking: false
  };

  // ------------------------------------------------------------------ DOM helpers
  function $(id) { return document.getElementById(id); }

  /** h('div', {class: 'x', onclick: fn, attrs...}, child, ...) - strings become text nodes. */
  function h(tag, props) {
    var el = document.createElement(tag);
    if (props) {
      for (var k in props) {
        if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
        var v = props[k];
        if (v === null || v === undefined || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = String(v);
        else if (k.slice(0, 2) === 'on' && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (k === 'dataset') { for (var d in v) el.dataset[d] = v[d]; }
        else if (v === true) el.setAttribute(k, '');
        else el.setAttribute(k, String(v));
      }
    }
    for (var i = 2; i < arguments.length; i++) append(el, arguments[i]);
    return el;
  }
  function append(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { append(el, x); }); return; }
    if (typeof c === 'string' || typeof c === 'number') { el.appendChild(document.createTextNode(String(c))); return; }
    el.appendChild(c);
  }
  var SVGNS = 'http://www.w3.org/2000/svg';
  function s(tag, attrs) {
    var el = document.createElementNS(SVGNS, tag);
    for (var k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) el.setAttribute(k, String(attrs[k]));
    for (var i = 2; i < arguments.length; i++) if (arguments[i]) el.appendChild(arguments[i]);
    return el;
  }
  function icon(name, cls) {
    var svg = s('svg', { 'class': 'ic' + (cls ? ' ' + cls : ''), 'aria-hidden': 'true', focusable: 'false' });
    svg.appendChild(s('use', { href: '#i-' + name }));
    return svg;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function str(v) { return v === null || v === undefined ? '' : String(v); }
  function num(v, d) { var n = Number(v); return isFinite(n) ? n : (d === undefined ? 0 : d); }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }

  /** Only allow links we can trust to be links (no javascript:, data:, etc.). */
  function safeUrl(u, sameOriginOnly) {
    u = str(u).trim();
    if (!u) return null;
    if (/^\/reports\/[^\s]*$/.test(u) && u.indexOf('..') === -1) return u;
    if (sameOriginOnly) return null;
    try {
      var p = new URL(u, window.location.origin);
      if (p.protocol === 'https:' || p.protocol === 'http:' || p.protocol === 'mailto:') return p.href;
    } catch (e) { /* fall through */ }
    return null;
  }

  // ------------------------------------------------------------------ time formatting
  var DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function parseIso(v) {
    if (!v) return null;
    var d = new Date(v);
    return isNaN(d.getTime()) ? null : d;
  }
  function fmtWhen(v) {
    var d = parseIso(v);
    if (!d) return str(v);
    var t = (d.getHours() || d.getMinutes()) ? ', ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes()) : '';
    return DAYS[d.getDay()] + ' ' + d.getDate() + ' ' + MONTHS[d.getMonth()] + t;
  }
  function fmtSync(v, short) {
    var d = parseIso(v);
    if (!d) return 'never synced';
    var same = d.toDateString() === new Date().toDateString();
    var t = (same || short ? '' : d.getDate() + ' ' + MONTHS[d.getMonth()] + ' ') + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    return short ? t : 'synced ' + t;
  }
  function fmtMinutes(m) {
    m = Math.round(num(m));
    if (m < 60) return { v: String(m), u: 'm' };
    return { v: Math.floor(m / 60) + 'h' + (m % 60 ? ' ' + pad2(m % 60) : ''), u: m % 60 ? 'm' : '' };
  }

  // ------------------------------------------------------------------ session token + API
  function readToken() {
    var hash = window.location.hash.replace(/^#/, '');
    var token = '';
    if (hash) {
      hash.split('&').forEach(function (part) {
        var i = part.indexOf('=');
        if (i > 0 && part.slice(0, i) === 't') token = decodeURIComponent(part.slice(i + 1));
      });
    }
    if (token) {
      try { sessionStorage.setItem(TOKEN_KEY, token); } catch (e) { /* private mode: token lives in memory only */ }
    } else {
      try { token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { token = ''; }
    }
    if (window.location.hash && window.history && window.history.replaceState) {
      window.history.replaceState(null, '', window.location.pathname + window.location.search);
    }
    return token;
  }

  function ApiError(status, message) { this.status = status; this.message = message; }

  function api(method, path, body) {
    var opts = {
      method: method,
      headers: { 'X-Sentinel-Token': S.token, 'Accept': 'application/json' },
      cache: 'no-store',
      credentials: 'same-origin'
    };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    return fetch(path, opts).then(function (res) {
      return res.text().then(function (txt) {
        var data = null;
        if (txt) { try { data = JSON.parse(txt); } catch (e) { data = null; } }
        if (!res.ok) {
          var msg = (data && (data.error || data.detail || data.message)) || (res.status + ' ' + res.statusText);
          if (res.status === 401 || res.status === 403) sessionExpired();
          throw new ApiError(res.status, str(msg));
        }
        if (data === null) throw new ApiError(res.status, 'The server sent a response Sentinel could not read.');
        return data;
      });
    }, function () {
      throw new ApiError(0, 'Cannot reach Sentinel on this computer. Is run.py still running?');
    });
  }

  function sessionExpired() {
    try { sessionStorage.removeItem(TOKEN_KEY); } catch (e) { /* ignore */ }
    stopPolling();
    fatal('This session link is no longer valid',
      ['Sentinel creates a fresh private link each time it starts. Stop it and run ', h('code', null, 'python3 run.py'),
       ' again, then use the link it opens (or prints).']);
  }

  function fatal(title, body) {
    S.view = 'fatal';
    showScreen('boot');
    var box = clear($('screen-boot'));
    box.appendChild(h('div', { 'class': 'fatal panel', role: 'alert' },
      h('h1', null, title), h('p', null, body)));
    document.body.classList.add('no-session');
    setGreeting('Standing by.');
  }

  // ------------------------------------------------------------------ header: clock, greeting, pills
  function tickClock() {
    var d = new Date();
    $('clock-time').textContent = pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
    $('clock-date').textContent = DAYS[d.getDay()] + ' ' + pad2(d.getDate()) + ' ' + MONTHS[d.getMonth()];
  }

  var typeTimer = null;
  function setGreeting(text) {
    text = str(text);
    if (text === S.lastGreeting) return;
    S.lastGreeting = text;
    var wrap = $('greeting');
    var typed = $('greeting-typed');
    $('greeting-full').textContent = text;
    wrap.classList.remove('done');
    if (typeTimer) { clearInterval(typeTimer); typeTimer = null; }
    if (reduceMotion) { typed.textContent = text; wrap.classList.add('done'); return; }
    var i = 0;
    typed.textContent = '';
    typeTimer = setInterval(function () {
      i += 1;
      typed.textContent = text.slice(0, i);
      if (i >= text.length) { clearInterval(typeTimer); typeTimer = null; wrap.classList.add('done'); }
    }, 28);
  }

  function renderPills() {
    var box = clear($('pills'));
    var st = S.status;
    if (!st) return;
    if (st.demo) box.appendChild(h('span', { 'class': 'pill demo', title: 'Fictional demo data' }, h('span', { 'class': 'dot' }), 'Demo'));
    else box.appendChild(h('span', { 'class': 'pill live', title: 'Reading your connected systems' }, h('span', { 'class': 'dot' }), 'Live'));
    var ai = str(st.ai);
    var aiLabel = ai === 'live' ? 'AI live' : ai === 'saved' ? 'AI saved' : 'AI off';
    var aiTitle = ai === 'live' ? 'Claude is reading and ranking' : ai === 'saved' ? 'Using a saved Claude analysis' : 'Claude is off: deterministic ranking and keyword search';
    box.appendChild(h('span', { 'class': 'pill' + (ai === 'off' ? ' off' : ai === 'live' ? ' live' : ''), title: aiTitle }, h('span', { 'class': 'dot' }), aiLabel));
    if (S.refreshing) box.appendChild(h('span', { 'class': 'pill live' }, h('span', { 'class': 'dot' }), 'Syncing'));
  }

  // ------------------------------------------------------------------ screens
  function showScreen(name) {
    ['boot', 'connect', 'command'].forEach(function (n) { $('screen-' + n).hidden = n !== name; });
    var cc = name === 'command';
    Array.prototype.forEach.call(document.querySelectorAll('.cc-only'), function (el) {
      if (el.id === 'btn-speak') el.hidden = !cc || !('speechSynthesis' in window);
      else el.hidden = !cc;
    });
    $('btn-systems').querySelector('.lbl').textContent = name === 'connect' ? 'Command centre' : 'Systems';
    // On first run there is no command centre to go back to until something is connected.
    $('btn-systems').hidden = name === 'boot' || (name === 'connect' && !(S.status && (S.status.demo || connectedCount() > 0)));
    $('btn-systems').title = name === 'connect' ? 'Back to the command centre' : 'Systems';
  }

  function connectedCount() {
    if (!S.status) return 0;
    var n = 0;
    (S.status.connections || []).forEach(function (c) { if (c.status === 'connected') n++; });
    (S.status.plugins || []).forEach(function (p) { if (p.status === 'connected') n++; });
    return n;
  }
  function firstName() { return str(S.status && S.status.user_name) || 'there'; }

  function goConnect() {
    S.view = 'connect';
    stopSpeaking();
    showScreen('connect');
    renderConnect();
    setGreeting(connectedCount() ? 'Systems check, ' + firstName() + '.' : 'Welcome, ' + firstName() + '. Let’s connect your systems.');
  }

  function goCommand() {
    S.view = 'command';
    showScreen('command');
    renderCommand();
    if (!S.briefing) loadBriefing();
    loadReports();
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    tickClock();
    setInterval(tickClock, 1000);
    wireStatic();
    S.token = readToken();
    if (!S.token) {
      fatal('Open Sentinel from its private link',
        ['For your security this page only works with the link Sentinel opens when it starts. Run ',
         h('code', null, 'python3 run.py'), ' (or ', h('code', null, 'python3 run.py --demo'),
         ' to explore with demo data) and use the link it opens or prints.']);
      return;
    }
    $('boot-text').textContent = 'Establishing a secure local session…';
    api('GET', '/api/status').then(function (st) {
      S.status = st;
      S.refreshing = !!st.refreshing;
      renderPills();
      if (!st.demo && connectedCount() === 0) goConnect();
      else {
        goCommand();
        if (S.refreshing) startPolling();
        else if (!st.last_refresh && !S.autoRefreshed) { S.autoRefreshed = true; doRefresh(); }
      }
    }, function (err) {
      if (err.status === 401 || err.status === 403) return;
      fatal('Sentinel is not responding', [err.message]);
    });
  }

  function reloadStatus() {
    return api('GET', '/api/status').then(function (st) {
      S.status = st;
      S.refreshing = !!st.refreshing;
      renderPills();
      if (S.view === 'connect') renderConnect();
      if (S.view === 'command') { renderSystems(); renderKpis(); }
      return st;
    });
  }

  // ------------------------------------------------------------------ connect screen
  function renderConnect() {
    var st = S.status || { connections: [], plugins: [] };
    var cta = clear($('connect-cta'));
    var any = connectedCount() > 0 || st.demo;
    $('btn-systems').hidden = !any;
    if (any) {
      cta.appendChild(h('button', { 'class': 'btn primary', type: 'button', onclick: goCommand },
        'Continue to Sentinel', icon('arrow-right')));
    }
    var note = clear($('connect-note'));
    if (!st.demo) {
      note.appendChild(h('div', { 'class': 'note' }, icon('help'),
        h('div', null, h('strong', null, 'Just exploring? '),
          'Stop Sentinel and run ', h('code', null, 'python3 run.py --demo'),
          ' to see the command centre with a fictional agency’s data. No setup, nothing connected.')));
    } else {
      note.appendChild(h('div', { 'class': 'note' }, icon('help'),
        h('div', null, h('strong', null, 'Demo mode. '),
          'The command centre is using a fictional agency’s data. Connections you test here are real, but the demo keeps using its saved data until you run ',
          h('code', null, 'python3 run.py'), ' without --demo.')));
    }
    (st.warnings || []).forEach(function (w) {
      note.appendChild(h('div', { 'class': 'err warn-box' }, icon('alert'), h('div', { 'class': 'err-body' }, str(w))));
    });
    var grid = clear($('connect-grid'));
    (st.connections || []).forEach(function (c) { grid.appendChild(systemCard(c)); });
    grid.appendChild(ownSystemCard(st.plugins || []));
  }

  function systemCard(c) {
    var id = str(c.id);
    var status = str(c.status) || 'not_connected';
    var statusText = status === 'connected' ? 'Connected' : status === 'error' ? 'Needs attention' : 'Not connected';
    var detailEl = h('p', { 'class': 'detail' + (status === 'error' ? ' bad' : ''), role: 'status', 'aria-live': 'polite' }, str(c.detail));
    var inputs = {};
    var fields = (c.fields || []).map(function (f) {
      var name = str(f.name);
      var fid = 'f-' + id + '-' + name;
      var type = f.secret ? 'password' : (/url|site/i.test(name) ? 'url' : (/email/i.test(name) ? 'email' : 'text'));
      var placeholder = f.secret ? (status === 'connected' ? 'Saved. Type a new value to replace it.' : '') : '';
      var input = h('input', { id: fid, name: name, type: type, autocomplete: f.secret ? 'new-password' : 'off', spellcheck: 'false', placeholder: placeholder || null });
      if (!f.secret) input.value = str(f.value);
      inputs[name] = { el: input, secret: !!f.secret };
      return h('div', { 'class': 'field' },
        h('label', { 'for': fid }, h('span', null, str(f.label) || name), f.secret ? h('span', { 'class': 'sec' }, icon('lock'), 'secret') : null),
        input,
        f.help ? h('p', { 'class': 'help' }, str(f.help)) : null);
    });
    var btn = h('button', { 'class': 'btn primary', type: 'submit' }, status === 'connected' ? 'Test again & save' : 'Test & connect');
    var discBtn = status === 'connected' ? h('button', { 'class': 'btn ghost small', type: 'button' }, 'Disconnect') : null;
    var form = h('form', { 'class': 'fields', novalidate: true, 'aria-label': str(c.name) + ' settings' }, fields);

    var card = h('article', { 'class': 'panel sys-card', 'aria-labelledby': 'sys-' + id },
      h('div', { 'class': 'sys-card-head' },
        h('span', { 'class': 'ev-ic' }, icon(SOURCE_ICON[id] || 'plug')),
        h('div', null,
          h('h3', { id: 'sys-' + id }, str(c.name) || id),
          h('div', { 'class': 'status-line ' + status }, h('span', { 'class': 'light ' + status }), statusText,
            c.last_sync && status === 'connected' ? h('span', null, '· ' + fmtSync(c.last_sync)) : null))),
      c.needs ? h('div', { 'class': 'err warn-box' }, icon('alert'), h('div', { 'class': 'err-body' }, h('strong', null, 'Needs: '), str(c.needs))) : null,
      (c.scopes && c.scopes.length) ? h('div', null, h('h4', { 'class': 'sub-h' }, 'Read-only access'),
        h('div', { 'class': 'scopes' }, c.scopes.map(function (sc) { return h('span', { 'class': 'scope' }, icon('lock'), str(sc)); }))) : null,
      form,
      detailEl,
      h('div', { 'class': 'sys-card-foot' }, btn, discBtn));

    function submit(ev) {
      if (ev) ev.preventDefault();
      var body = {};
      Object.keys(inputs).forEach(function (n) {
        var v = inputs[n].el.value;
        // An empty secret on an already-connected system means "keep the saved one".
        if (inputs[n].secret && !v && status === 'connected') return;
        body[n] = v;
      });
      btn.disabled = true;
      var old = btn.textContent;
      btn.textContent = 'Testing…';
      detailEl.className = 'detail';
      detailEl.textContent = 'Testing the connection (read-only)…';
      api('POST', '/api/connect/' + encodeURIComponent(id), { fields: body }).then(function (res) {
        if (res.ok) {
          toast((str(c.name) || id) + ' connected.');
          return reloadStatus().then(function () {
            // Re-render replaced this card; surface the server detail on the fresh card.
            var fresh = document.querySelector('[aria-labelledby="sys-' + id + '"] .detail');
            if (fresh) { fresh.className = 'detail good'; fresh.textContent = str(res.detail) || 'Connected.'; }
          });
        }
        detailEl.className = 'detail bad';
        detailEl.textContent = str(res.detail) || 'That did not work. Check the values and try again.';
      }, function (err) {
        detailEl.className = 'detail bad';
        detailEl.textContent = err.message;
      }).then(function () {
        btn.disabled = false; btn.textContent = old;
        Object.keys(inputs).forEach(function (n) { if (inputs[n].secret) inputs[n].el.value = ''; });
      });
    }
    form.addEventListener('submit', submit);
    btn.addEventListener('click', submit);
    // Enter in a field submits.
    if (discBtn) {
      discBtn.addEventListener('click', function () {
        discBtn.disabled = true;
        api('POST', '/api/disconnect/' + encodeURIComponent(id), {}).then(function () {
          toast((str(c.name) || id) + ' disconnected. Its saved secret was removed.');
          return reloadStatus();
        }, function (err) { detailEl.className = 'detail bad'; detailEl.textContent = err.message; discBtn.disabled = false; });
      });
    }
    return card;
  }

  function ownSystemCard(plugins) {
    return h('article', { 'class': 'panel sys-card own', 'aria-labelledby': 'sys-own' },
      h('div', { 'class': 'sys-card-head' },
        h('span', { 'class': 'ev-ic' }, icon('plug')),
        h('div', null, h('h3', { id: 'sys-own' }, 'Add your own system'),
          h('div', { 'class': 'status-line' }, 'Any tool that can export, or a few lines of Python'))),
      h('div', null, h('h4', { 'class': 'sub-h' }, 'Option 1 · File drop (no code)'),
        h('ol', null,
          h('li', null, 'Export from your system as CSV or JSON, shaped like the templates in ', h('code', null, 'templates/'), ' (messages, tasks, deals, clients).'),
          h('li', null, 'Save the files in ', h('code', null, 'my_data/inbox/'), ' inside the Sentinel folder.'),
          h('li', null, 'Press Refresh. They are read like any other system.'))),
      h('div', null, h('h4', { 'class': 'sub-h' }, 'Option 2 · Plugin'),
        h('ol', null,
          h('li', null, 'Copy ', h('code', null, 'connectors/example_connector.py'), ' to a new file in ', h('code', null, 'connectors/'), '.'),
          h('li', null, 'Set ', h('code', null, 'NAME'), ' and make ', h('code', null, 'fetch(settings, since)'), ' return messages, tasks or deals. ', h('code', null, 'connectors/README.md'), ' explains the fields.'),
          h('li', null, 'Restart Sentinel. Your plugin appears below.'))),
      h('div', null, h('h4', { 'class': 'sub-h' }, 'Plugins found'),
        plugins.length ? h('ul', { 'class': 'plugins' }, plugins.map(function (p) {
          var st = str(p.status) || 'not_connected';
          return h('li', null, h('span', { 'class': 'light ' + st }),
            h('div', null, str(p.name) || str(p.id), h('small', null, str(p.detail))));
        })) : h('p', { 'class': 'muted' }, 'None yet. Files in connectors/ show up here after a restart.')));
  }

  // ------------------------------------------------------------------ command centre
  function loadBriefing() {
    S.briefingError = null;
    if (!S.briefing) renderSteps();
    return api('GET', '/api/briefing').then(function (b) {
      S.briefing = normaliseBriefing(b);
      if (S.selectedId && !findAction(S.selectedId)) S.selectedId = null;
      renderCommand();
    }, function (err) {
      if (err.status === 401 || err.status === 403) return;
      S.briefingError = err;
      renderCommand();
    });
  }

  function normaliseBriefing(b) {
    b = b || {};
    var actions = Array.isArray(b.actions) ? b.actions.slice() : [];
    actions.forEach(function (a, i) {
      a.id = str(a.id) || ('a' + i);
      a.state = str(a.state) || 'open';
      a.category = str(a.category).toLowerCase();
      a.evidence = Array.isArray(a.evidence) ? a.evidence : [];
      a.score_reasons = Array.isArray(a.score_reasons) ? a.score_reasons : [];
      a.also_covers = Array.isArray(a.also_covers) ? a.also_covers : [];
    });
    actions.sort(function (x, y) { return num(x.rank, 999) - num(y.rank, 999); });
    b.actions = actions;
    b.clients = Array.isArray(b.clients) ? b.clients : [];
    b.pipeline = Array.isArray(b.pipeline) ? b.pipeline : [];
    return b;
  }

  function findAction(id) {
    var list = (S.briefing && S.briefing.actions) || [];
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }
  function clientStatus(name) {
    var list = (S.briefing && S.briefing.clients) || [];
    for (var i = 0; i < list.length; i++) if (list[i].name === name) return str(list[i].status);
    return '';
  }
  function openActions() {
    return ((S.briefing && S.briefing.actions) || []).filter(function (a) { return a.state === 'open'; });
  }
  /** Today = the first daily_focus open steps in rank order; the rest wait under "Later this week".
   *  Recomputed here, so finishing a step promotes the next one without a reload (the server does the same). */
  function focusSplit() {
    var open = openActions();
    var n = Math.max(1, num(S.briefing && S.briefing.daily_focus, 7));
    return { today: open.slice(0, n), later: open.slice(n) };
  }
  function matchesFilter(a) {
    return (S.category === 'all' || a.category === S.category) && (!S.client || a.client === S.client);
  }
  function visibleActions() {
    var f = focusSplit();
    var list = f.today.filter(matchesFilter);
    return S.showLater ? list.concat(f.later.filter(matchesFilter)) : list;
  }

  function renderCommand() {
    if (S.view !== 'command') return;
    var b = S.briefing;
    if (b) setGreeting(b.greeting || ('Hello, ' + firstName() + '.'));
    else if (!S.briefingError) setGreeting('Scanning your systems, ' + firstName() + '…');
    else setGreeting('Hello, ' + firstName() + '.');
    renderKpis();
    renderTabs();
    renderSteps();
    renderPulse();
    renderSystems();
  }

  function renderKpis() {
    var box = clear($('kpis'));
    var acts = focusSplit().today;
    var mins = acts.reduce(function (t, a) { return t + num(a.est_minutes); }, 0);
    var clients = (S.briefing && S.briefing.clients) || [];
    var red = clients.filter(function (c) { return c.status === 'Red'; }).length;
    var amber = clients.filter(function (c) { return c.status === 'Amber'; }).length;
    var conns = (S.status && S.status.connections) || [];
    var on = conns.filter(function (c) { return c.status === 'connected'; }).length;
    var errs = conns.filter(function (c) { return c.status === 'error'; }).length;
    var t = fmtMinutes(mins);
    function kpi(v, unit, label, alert) {
      return h('div', { 'class': 'kpi' + (alert ? ' alert' : '') },
        h('span', { 'class': 'v' }, v, unit ? h('small', null, unit) : null), h('span', { 'class': 'l' }, label));
    }
    var have = !!S.briefing;
    var later = focusSplit().later.length;
    box.appendChild(kpi(have ? pad2(acts.length) : '--', have && later ? '+' + later + ' later' : null, 'Today\u2019s next steps'));
    box.appendChild(kpi(have ? t.v : '--', have ? t.u : null, 'Est. time for today'));
    box.appendChild(kpi(have ? String(red) : '--', have && amber ? '+' + amber + ' amber' : null, red === 1 ? 'Client at red' : 'Clients at red', have && red > 0));
    box.appendChild(kpi(on + '/' + conns.length, errs ? errs + ' err' : null, 'Systems connected', errs > 0));
  }

  function renderTabs() {
    var box = clear($('tabs'));
    var acts = openActions().filter(function (a) { return !S.client || a.client === S.client; });
    CATS.forEach(function (c) {
      var n = c.id === 'all' ? acts.length : acts.filter(function (a) { return a.category === c.id; }).length;
      var sel = S.category === c.id;
      box.appendChild(h('button', {
        'class': 'tab', role: 'tab', type: 'button', 'aria-selected': sel ? 'true' : 'false', tabindex: sel ? '0' : '-1',
        onclick: function () { S.category = c.id; S.selectedId = null; renderTabs(); renderSteps(); }
      }, c.label, h('span', { 'class': 'n num' }, String(n))));
    });
    var fr = clear($('filter-row'));
    if (S.client) {
      fr.appendChild(h('span', null, 'Showing'));
      fr.appendChild(h('button', { 'class': 'filter-chip', type: 'button', title: 'Clear client filter', onclick: function () { setClientFilter(null); } },
        h('span', { 'class': 'sd ' + (clientStatus(S.client) || 'none') }), S.client, icon('x')));
    }
    $('steps-meta').textContent = S.briefing && S.briefing.generated_at ? 'as of ' + fmtWhen(S.briefing.generated_at) : '';
  }

  function setClientFilter(name) {
    S.client = S.client === name ? null : name;
    S.selectedId = null;
    renderTabs();
    renderSteps();
    renderPulse();
  }

  var PROGRESS_STEPS = null;
  function progressMessages() {
    var names = ((S.status && S.status.connections) || []).filter(function (c) { return c.status === 'connected'; }).map(function (c) { return str(c.name); });
    var msgs = names.map(function (n) { return 'Reading ' + n + ' (read-only)…'; });
    msgs.push('Detecting overdue work, silences and slipping deals…');
    msgs.push('Scoring impact × urgency ÷ effort…');
    msgs.push(S.status && S.status.ai === 'off' ? 'Ranking without Claude (AI is off)…' : 'Briefing: checking every quote against its source…');
    return msgs;
  }
  function progressNode() {
    var text = h('div', { 'class': 'progress-text', role: 'status' }, 'Starting sync…');
    PROGRESS_STEPS = progressMessages();
    var i = 0;
    if (S.progressTimer) clearInterval(S.progressTimer);
    text.textContent = PROGRESS_STEPS[0];
    S.progressTimer = setInterval(function () {
      i = Math.min(i + 1, PROGRESS_STEPS.length - 1);
      text.textContent = PROGRESS_STEPS[i];
    }, 1400);
    return text;
  }

  function renderSteps() {
    var body = clear($('steps-body'));
    var sum = clear($('summary'));
    var b = S.briefing;
    if (S.progressTimer && !S.refreshing) { clearInterval(S.progressTimer); S.progressTimer = null; }

    if (S.briefingError && !b) {
      body.appendChild(inlineError('Couldn’t load the briefing.', S.briefingError.message, function () { loadBriefing(); }));
      return;
    }
    if (!b) {
      if (S.refreshing) {
        body.appendChild(h('div', { 'class': 'state-box' }, h('div', { 'class': 'state-radar', 'aria-hidden': 'true' }),
          h('h3', null, 'Sweeping your systems'), progressNode(), h('div', { 'class': 'progress-bar', 'aria-hidden': 'true' }, h('i'))));
      } else {
        body.appendChild(h('div', { 'class': 'actions', 'aria-busy': 'true', 'aria-label': 'Loading' },
          h('div', { 'class': 'skeleton' }), h('div', { 'class': 'skeleton' }), h('div', { 'class': 'skeleton' })));
      }
      return;
    }

    if (b.summary) sum.appendChild(h('p', null, str(b.summary)));
    if (b.ai_note) sum.appendChild(h('p', { 'class': 'ai-note' }, str(b.ai_note)));

    if (S.refreshing) {
      body.appendChild(h('div', { 'class': 'refresh-strip' }, h('span', { 'class': 'mini-spin', 'aria-hidden': 'true' }), progressNode(),
        h('div', { 'class': 'progress-bar', 'aria-hidden': 'true' }, h('i'))));
    }
    if (S.briefingError) body.appendChild(inlineError('Couldn’t update the briefing; showing the last one.', S.briefingError.message, function () { loadBriefing(); }));

    var split = focusSplit();
    var acts = split.today.filter(matchesFilter);
    var laterActs = split.later.filter(matchesFilter);
    if (!acts.length && !laterActs.length) {
      var anyOpen = openActions().length > 0;
      body.appendChild(h('div', { 'class': 'state-box' },
        h('div', { 'class': 'state-radar calm', 'aria-hidden': 'true' }, h('span', { 'class': 'mark' }, icon('check'))),
        h('h3', null, anyOpen ? 'Nothing here' : 'You’re clear'),
        h('p', null, anyOpen
          ? 'No open next steps match this filter. Try another tab' + (S.client ? ' or clear the client filter.' : '.')
          : 'No next steps need you right now. Sentinel will keep watching; press Refresh after new mail or tickets arrive.')));
    } else {
      var nav = visibleActions();
      if (nav.length && (!S.selectedId || !nav.some(function (a) { return a.id === S.selectedId; }))) S.selectedId = nav[0].id;
      body.appendChild(h('h3', { 'class': 'focus-h' }, 'Today', h('span', { 'class': 'n num' }, String(acts.length))));
      if (acts.length) body.appendChild(h('ol', { 'class': 'actions', id: 'action-list' }, acts.map(actionCard)));
      else body.appendChild(h('p', { 'class': 'muted focus-empty' }, 'Nothing for today in this view.'));
      if (laterActs.length) {
        body.appendChild(h('div', { 'class': 'later-toggle' }, h('button', {
          'class': 'later-btn', type: 'button', 'aria-expanded': S.showLater ? 'true' : 'false', 'aria-controls': 'later-list',
          onclick: function () { S.showLater = !S.showLater; renderSteps(); }
        }, icon('chevron', 'chev'), 'Later this week', h('span', { 'class': 'n num' }, String(laterActs.length)))));
        if (S.showLater) body.appendChild(h('ol', { 'class': 'actions later', id: 'later-list' }, laterActs.map(actionCard)));
      }
    }

    var handled = ((b.actions) || []).filter(function (a) {
      return a.state !== 'open' && (S.category === 'all' || a.category === S.category) && (!S.client || a.client === S.client);
    });
    if (handled.length) {
      body.appendChild(h('div', { 'class': 'handled-toggle' }, h('button', {
        'class': 'link-btn', type: 'button', 'aria-expanded': S.showHandled ? 'true' : 'false',
        onclick: function () { S.showHandled = !S.showHandled; renderSteps(); }
      }, (S.showHandled ? 'Hide' : 'Show') + ' handled (' + handled.length + ')')));
      if (S.showHandled) body.appendChild(h('ol', { 'class': 'actions' }, handled.map(actionCard)));
    }
  }

  function inlineError(title, detail, retry) {
    return h('div', { 'class': 'err', role: 'alert' }, icon('alert'),
      h('div', { 'class': 'err-body' }, h('strong', null, title), ' ', str(detail)),
      retry ? h('button', { 'class': 'btn small', type: 'button', onclick: retry }, 'Retry') : null);
  }

  function actionCard(a) {
    var open = !!S.expanded[a.id];
    var handled = a.state !== 'open';
    var selected = !handled && a.id === S.selectedId;
    var detailId = 'detail-' + a.id;
    var score = num(a.score);
    var cs = clientStatus(a.client);
    var stateLabel = { done: 'Done', snoozed: 'Snoozed', dismissed: 'Not relevant' }[a.state];

    var mainBtn = h('button', {
      'class': 'card-main', type: 'button', 'aria-expanded': open ? 'true' : 'false', 'aria-controls': detailId,
      onclick: function () { S.selectedId = a.id; toggleExpand(a.id); }
    },
      h('span', { 'class': 'rank', 'aria-label': 'Rank ' + str(a.rank) }, pad2(num(a.rank))),
      h('span', null,
        h('span', { 'class': 'card-title' }, str(a.title)),
        h('span', { 'class': 'card-meta' },
          a.client ? h('span', { 'class': 'chip', title: cs ? a.client + ' is ' + cs : null }, h('span', { 'class': 'sd ' + (cs || 'none') }), str(a.client)) : null,
          h('span', { 'class': 'chip cat cat-' + a.category }, a.category || 'other'),
          a.est_minutes ? h('span', { 'class': 'chip mins', title: 'Estimated time' }, '~' + num(a.est_minutes) + ' min') : null,
          stateLabel ? h('span', { 'class': 'chip state' }, stateLabel) : null),
        a.why ? h('span', { 'class': 'card-why' }, str(a.why)) : null),
      h('span', { 'class': 'card-side' },
        h('span', { 'class': 'score', title: 'Priority ' + Math.round(score) + ' out of 100' },
          h('span', { 'class': 'prio prio-' + str(a.priority || 'Low').toLowerCase() }, str(a.priority || '')),
          h('span', { 'class': 'score-bar', 'aria-hidden': 'true' }, barFill(score))),
        icon('chevron', 'chev')));

    var li = h('li', {
      'class': 'card' + (open ? ' open' : '') + (selected ? ' selected' : '') + (handled ? ' handled' : ''),
      id: 'card-' + a.id, tabindex: selected ? '0' : '-1', 'data-cat': a.category, 'data-id': a.id,
      'aria-label': 'Step ' + str(a.rank) + ': ' + str(a.title)
    }, mainBtn);
    li.addEventListener('focus', function () { if (!handled) markSelected(a.id); });
    if (open) li.appendChild(actionDetail(a, detailId, handled));
    return li;
  }
  function barFill(score) {
    var i = document.createElement('i');
    i.style.width = Math.max(4, Math.min(100, score)) + '%';
    return i;
  }

  function actionDetail(a, detailId, handled) {
    var ev = a.evidence.length
      ? h('div', null, h('h4', { 'class': 'sub-h' }, 'Evidence'), h('div', { 'class': 'evidence' }, a.evidence.map(evidenceNode)))
      : null;
    var reasons = a.score_reasons.length
      ? h('div', null, h('h4', { 'class': 'sub-h' }, 'Why it’s ranked here · priority ' + Math.round(num(a.score)) + '/100' + (a.priority ? ' (' + str(a.priority) + ')' : '')),
        h('ul', { 'class': 'reasons' }, a.score_reasons.map(function (r) { return h('li', null, str(r)); })))
      : null;
    var draft = null;
    if (a.draft) {
      var copyBtn = h('button', { 'class': 'btn small', type: 'button' }, icon('copy'), 'Copy');
      copyBtn.addEventListener('click', function (e) { e.stopPropagation(); copyText(str(a.draft), copyBtn); });
      draft = h('div', null, h('h4', { 'class': 'sub-h' }, 'Draft (nothing is sent for you)'),
        h('div', { 'class': 'draft' }, h('pre', null, str(a.draft)), copyBtn));
    }
    var buttons = handled
      ? h('div', { 'class': 'card-actions' }, h('button', { 'class': 'btn small', type: 'button', onclick: function () { setState(a.id, 'open'); } }, icon('refresh'), 'Reopen'))
      : h('div', { 'class': 'card-actions' },
        h('button', { 'class': 'btn small ok', type: 'button', onclick: function () { setState(a.id, 'done'); } }, icon('check'), 'Done', h('span', { 'class': 'k' }, 'd')),
        h('button', { 'class': 'btn small', type: 'button', onclick: function () { setState(a.id, 'snoozed'); } }, icon('clock'), 'Snooze', h('span', { 'class': 'k' }, 's')),
        h('button', { 'class': 'btn small warn', type: 'button', onclick: function () { setState(a.id, 'dismissed'); } }, icon('x'), 'Not relevant', h('span', { 'class': 'k' }, 'x')));
    var covers = a.also_covers.length
      ? h('div', null, h('h4', { 'class': 'sub-h' }, 'Also covers'),
        h('ul', { 'class': 'reasons covers' }, a.also_covers.map(function (t) { return h('li', null, str(t)); })))
      : null;
    return h('div', { 'class': 'card-detail', id: detailId }, covers, ev, reasons, draft, buttons);
  }

  function evidenceNode(e) {
    var src = str(e.source).toLowerCase();
    var url = safeUrl(e.url);
    return h('div', { 'class': 'ev' },
      h('span', { 'class': 'ev-ic', title: SOURCE_LABEL[src] || src }, icon(SOURCE_ICON[src] || 'file')),
      h('div', { 'class': 'ev-main' },
        h('div', { 'class': 'ev-head' },
          h('span', { 'class': 'ev-src' }, SOURCE_LABEL[src] || src || 'source'),
          e.who ? h('span', { 'class': 'ev-who' }, str(e.who)) : null,
          e.when ? h('span', { 'class': 'ev-when' }, fmtWhen(e.when)) : null,
          e.id ? h('span', { 'class': 'ev-id' }, str(e.id)) : null),
        h('blockquote', { 'class': 'ev-quote' }, str(e.excerpt)),
        url ? h('a', { 'class': 'ev-link', href: url, target: '_blank', rel: 'noopener noreferrer' }, 'Open in ' + (SOURCE_LABEL[src] || 'source'), icon('external')) : null));
  }

  function copyText(text, btn) {
    function done(ok) {
      var label = btn.lastChild;
      label.textContent = ok ? 'Copied' : 'Copy failed';
      setTimeout(function () { label.textContent = 'Copy'; }, 1600);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(fallbackCopy(text)); });
    } else done(fallbackCopy(text));
  }
  function fallbackCopy(text) {
    var ta = h('textarea', { 'aria-hidden': 'true' });
    ta.value = text;
    ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  function toggleExpand(id) {
    S.expanded[id] = !S.expanded[id];
    renderSteps();
    focusCard(id);
  }
  function markSelected(id) {
    if (S.selectedId === id) return;
    S.selectedId = id;
    Array.prototype.forEach.call(document.querySelectorAll('#action-list .card'), function (el) {
      var on = el.getAttribute('data-id') === id;
      el.classList.toggle('selected', on);
      el.tabIndex = on ? 0 : -1;
    });
  }
  function focusCard(id) {
    var el = document.getElementById('card-' + id);
    if (el) { el.focus({ preventScroll: true }); el.scrollIntoView({ block: 'nearest', behavior: reduceMotion ? 'auto' : 'smooth' }); }
  }
  function moveSelection(delta) {
    var acts = visibleActions();
    if (!acts.length) return;
    var idx = -1;
    for (var i = 0; i < acts.length; i++) if (acts[i].id === S.selectedId) idx = i;
    idx = idx < 0 ? 0 : Math.max(0, Math.min(acts.length - 1, idx + delta));
    markSelected(acts[idx].id);
    focusCard(acts[idx].id);
  }

  var STATE_TOAST = { done: 'Marked done', snoozed: 'Snoozed', dismissed: 'Marked not relevant', open: 'Reopened' };
  function setState(id, state) {
    var a = findAction(id);
    if (!a) return;
    var prev = a.state;
    if (prev === state) return;
    var acts = visibleActions();
    var pos = -1;
    for (var i = 0; i < acts.length; i++) if (acts[i].id === id) pos = i;

    function apply() {
      a.state = state;
      delete S.expanded[id];
      if (state !== 'open' && pos >= 0) {
        var rest = visibleActions();
        S.selectedId = rest.length ? rest[Math.min(pos, rest.length - 1)].id : null;
      }
      renderKpis(); renderTabs(); renderSteps(); renderPulse();
      if (S.selectedId && S.view === 'command') focusCard(S.selectedId);
    }
    var el = document.getElementById('card-' + id);
    if (el && state !== 'open' && !reduceMotion) { el.classList.add('leaving'); setTimeout(apply, 220); } else apply();

    api('POST', '/api/action/' + encodeURIComponent(id), { state: state }).then(function (res) {
      if (!res.ok) throw new ApiError(200, 'The server did not save that change.');
      var undo = state !== 'open' ? function () { setState(id, prev); } : null;
      toast(STATE_TOAST[state] + ': ' + str(a.title), undo);
    }, function (err) {
      a.state = prev;
      renderKpis(); renderTabs(); renderSteps(); renderPulse();
      toast('Couldn’t save: ' + err.message, null, true);
    });
  }

  // ------------------------------------------------------------------ client pulse
  function renderPulse() {
    var box = clear($('pulse-body'));
    var b = S.briefing;
    if (!b) {
      if (S.briefingError) box.appendChild(h('p', { 'class': 'muted' }, 'Client health appears once the briefing loads.'));
      else box.appendChild(h('div', { 'class': 'skeleton' }));
      return;
    }
    var clients = b.clients.slice().sort(function (x, y) { return num(x.health) - num(y.health); });
    if (!clients.length) { box.appendChild(h('p', { 'class': 'muted' }, 'No clients found yet. Add them in settings.ini or connect a CRM.')); return; }
    var openByClient = {};
    openActions().forEach(function (a) { openByClient[a.client] = (openByClient[a.client] || 0) + 1; });
    box.appendChild(h('ul', { 'class': 'pulse-list' }, clients.map(function (c) {
      var name = str(c.name);
      var stt = str(c.status);
      var change = Math.round(num(c.change));
      var dir = change > 0 ? 'up' : change < 0 ? 'down' : 'flat';
      var arrow = change > 0 ? '▲' : change < 0 ? '▼' : '◆';
      var steps = openByClient[name] || 0;
      return h('li', null, h('button', {
        'class': 'pulse-row', type: 'button', 'aria-pressed': S.client === name ? 'true' : 'false',
        title: 'Show next steps for ' + name,
        'aria-label': name + ', ' + stt + ', health ' + num(c.health) + ', change ' + change + ', ' + num(c.open_loops) + ' open loops. Filter next steps.',
        onclick: function () { setClientFilter(name); }
      },
        h('span', { 'class': 'sd ' + (stt || 'none') }),
        h('span', { 'class': 'p-name' }, h('b', null, name),
          h('span', null, num(c.open_loops) + ' open loop' + (num(c.open_loops) === 1 ? '' : 's') + (steps ? ' · ' + steps + ' step' + (steps === 1 ? '' : 's') : ''))),
        sparkline(c.trend, stt),
        h('span', { 'class': 'p-health ' + stt + '-t' }, String(Math.round(num(c.health)))),
        h('span', { 'class': 'p-change ' + dir }, arrow + ' ' + (change > 0 ? '+' : '') + change)));
    })));
    if (b.pipeline.length) {
      box.appendChild(h('h3', { 'class': 'pipe-h' }, 'Pipeline', h('span', { 'class': 'muted' }, 'prospects, no health score yet')));
      box.appendChild(h('ul', { 'class': 'pulse-list pipe-list' }, b.pipeline.map(function (p) {
        var name = str(p.name);
        var amount = p.amount ? '$' + Math.round(num(p.amount)).toLocaleString('en-US') : '';
        var moves = num(p.close_date_moves);
        var meta = [str(p.stage), p.close_date ? 'closes ' + fmtWhen(p.close_date) : '', moves ? 'pushed ' + moves + '\u00d7' : ''].filter(Boolean).join(' · ');
        return h('li', null, h('button', {
          'class': 'pipe-row', type: 'button', 'aria-pressed': S.client === name ? 'true' : 'false', title: 'Show next steps for ' + name,
          onclick: function () { setClientFilter(name); }
        },
          h('span', { 'class': 'sd prospect' }),
          h('span', { 'class': 'p-name' }, h('b', null, name), h('span', null, meta)),
          h('span', { 'class': 'p-amount num' }, amount)));
      })));
    }
  }

  var sparkId = 0;
  function sparkline(trend, status) {
    var pts = (Array.isArray(trend) ? trend : []).map(function (v) { return num(v, NaN); }).filter(function (v) { return isFinite(v); });
    var W = 84, H = 26, P = 3;
    var color = status === 'Red' ? '#ff5f6f' : status === 'Amber' ? '#ffbe55' : '#4fe0a4';
    var svg = s('svg', { 'class': 'spark', viewBox: '0 0 ' + W + ' ' + H, preserveAspectRatio: 'none', 'aria-hidden': 'true', focusable: 'false' });
    if (pts.length < 2) {
      svg.appendChild(s('line', { x1: 0, x2: W, y1: H / 2, y2: H / 2, stroke: color, 'stroke-opacity': '0.4', 'stroke-dasharray': '2 3' }));
      return svg;
    }
    var min = Math.min.apply(null, pts), max = Math.max.apply(null, pts);
    if (max - min < 8) { var mid = (max + min) / 2; min = mid - 4; max = mid + 4; }
    var coords = pts.map(function (v, i) {
      return [(i / (pts.length - 1)) * (W - 2 * P) + P, H - P - ((v - min) / (max - min)) * (H - 2 * P)];
    });
    var d = coords.map(function (c, i) { return (i ? 'L' : 'M') + c[0].toFixed(1) + ' ' + c[1].toFixed(1); }).join(' ');
    var gid = 'sg' + (++sparkId);
    var grad = s('linearGradient', { id: gid, x1: 0, y1: 0, x2: 0, y2: 1 },
      s('stop', { offset: '0', 'stop-color': color, 'stop-opacity': '0.35' }),
      s('stop', { offset: '1', 'stop-color': color, 'stop-opacity': '0' }));
    svg.appendChild(s('defs', {}, grad));
    var last = coords[coords.length - 1];
    svg.appendChild(s('path', { 'class': 'ar', d: d + ' L' + last[0].toFixed(1) + ' ' + H + ' L' + coords[0][0].toFixed(1) + ' ' + H + ' Z', fill: 'url(#' + gid + ')' }));
    svg.appendChild(s('path', { 'class': 'ln', d: d, stroke: color }));
    svg.appendChild(s('circle', { cx: last[0].toFixed(1), cy: last[1].toFixed(1), r: 2.4, fill: color }));
    return svg;
  }

  // ------------------------------------------------------------------ systems panel
  function renderSystems() {
    var box = clear($('systems-body'));
    var st = S.status;
    if (!st) return;
    var items = (st.connections || []).map(function (c) {
      var status = str(c.status) || 'not_connected';
      var counts = c.counts || {};
      var bits = [];
      if (num(counts.messages)) bits.push(num(counts.messages) + ' msg');
      if (num(counts.tasks)) bits.push(num(counts.tasks) + ' tasks');
      if (num(counts.deals)) bits.push(num(counts.deals) + ' deals');
      var line = status === 'connected' ? fmtSync(c.last_sync, true) + (bits.length ? ' · ' + bits.join(', ') : '')
        : status === 'error' ? (str(c.detail) || 'error') : (c.needs ? 'needs ' + str(c.needs) : 'not connected');
      return h('li', { 'class': 'sys ' + status, title: str(c.name) + ': ' + (status === 'connected' ? fmtSync(c.last_sync) + '. ' : '') + (str(c.detail) || status.replace('_', ' ')) },
        h('span', { 'class': 'light ' + status, 'aria-hidden': 'true' }),
        h('div', null, h('b', null, str(c.name)), h('span', null, line),
          h('span', { 'class': 'sr-only' }, status.replace('_', ' '))));
    });
    (st.plugins || []).forEach(function (p) {
      var status = str(p.status) || 'not_connected';
      items.push(h('li', { 'class': 'sys ' + status, title: str(p.detail) },
        h('span', { 'class': 'light ' + status, 'aria-hidden': 'true' }),
        h('div', null, h('b', null, str(p.name) || str(p.id)), h('span', null, 'plugin · ' + (str(p.detail) || status)))));
    });
    box.appendChild(h('ul', { 'class': 'sys-list' }, items));
    var foot = (S.briefing && S.briefing.systems_summary) || (st.last_refresh ? 'Last full refresh ' + fmtWhen(st.last_refresh) : '');
    if (foot) box.appendChild(h('p', { 'class': 'sys-foot' }, str(foot)));
  }

  // ------------------------------------------------------------------ refresh + polling
  function doRefresh() {
    if (S.refreshing) return;
    S.refreshing = true;
    renderPills();
    setRefreshButton();
    renderSteps();
    api('POST', '/api/refresh', {}).then(function () { startPolling(); }, function (err) {
      S.refreshing = false;
      renderPills(); setRefreshButton(); renderSteps();
      toast('Refresh failed: ' + err.message, null, true);
    });
  }
  function setRefreshButton() {
    var b = $('btn-refresh');
    b.classList.toggle('spinning', S.refreshing);
    b.disabled = S.refreshing;
    b.querySelector('.lbl').textContent = S.refreshing ? 'Syncing…' : 'Refresh';
  }
  function startPolling() {
    stopPolling();
    setRefreshButton();
    renderSteps();
    S.pollTimer = setInterval(function () {
      api('GET', '/api/status').then(function (st) {
        S.status = st;
        renderSystems();
        if (!st.refreshing) {
          stopPolling();
          S.refreshing = false;
          renderPills(); setRefreshButton();
          loadBriefing().then(function () { if (!S.briefingError) toast('Briefing updated.'); });
        }
      }, function (err) {
        if (err.status === 401 || err.status === 403) return;
        stopPolling();
        S.refreshing = false;
        renderPills(); setRefreshButton(); renderSteps();
        toast('Lost contact during refresh: ' + err.message, null, true);
      });
    }, 1500);
  }
  function stopPolling() {
    if (S.pollTimer) { clearInterval(S.pollTimer); S.pollTimer = null; }
  }

  // ------------------------------------------------------------------ ask
  function ask(question) {
    question = str(question).trim();
    if (!question) return;
    var log = $('ask-log');
    log.appendChild(h('div', { 'class': 'msg q' }, question));
    var pending = h('div', { 'class': 'msg a' }, h('span', { 'class': 'thinking' }, h('i'), h('i'), h('i'), ' scanning evidence'));
    log.appendChild(pending);
    log.scrollTop = log.scrollHeight;
    api('POST', '/api/ask', { question: question }).then(function (res) {
      var ans = renderAnswer(res);
      log.replaceChild(ans, pending);
      log.scrollTop = log.scrollHeight;
    }, function (err) {
      if (err.status === 401 || err.status === 403) return;
      log.replaceChild(h('div', { 'class': 'msg a error', role: 'alert' }, 'Couldn’t answer: ' + err.message), pending);
    });
  }

  /** Splits the answer on [evidence-id] markers and turns known ids into chips. Unknown ids stay plain text. */
  function renderAnswer(res) {
    var cites = {};
    var order = [];
    (Array.isArray(res.citations) ? res.citations : []).forEach(function (c) {
      if (c && c.id !== undefined) { cites[str(c.id)] = c; order.push(str(c.id)); }
    });
    var mode = str(res.mode);
    var msg = h('div', { 'class': 'msg a' },
      h('span', { 'class': 'mode' + (mode === 'search' ? ' search' : '') }, mode === 'search' ? 'Keyword search · Claude is off' : 'Claude · cited answer'));
    var text = str(res.answer);
    var panel = h('div', { 'class': 'cite-panel' });
    var body = h('div', null);
    var re = /\[([A-Za-z0-9_.:\-\/#]+)\]/g;
    var last = 0, m, n = 0, used = {};
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) body.appendChild(document.createTextNode(text.slice(last, m.index)));
      var id = m[1];
      if (cites[id]) { body.appendChild(citeChip(id, cites[id], panel)); used[id] = true; n++; }
      else body.appendChild(document.createTextNode(m[0]));
      last = re.lastIndex;
    }
    if (last < text.length) body.appendChild(document.createTextNode(text.slice(last)));
    msg.appendChild(body);
    // Citations returned but not referenced inline (e.g. keyword search hits) get chips at the end.
    var extra = order.filter(function (id) { return !used[id]; });
    if (extra.length) {
      msg.appendChild(h('div', { 'class': 'card-meta' }, h('span', { 'class': 'muted' }, mode === 'search' ? 'Matches:' : 'Sources:'),
        extra.map(function (id) { return citeChip(id, cites[id], panel); })));
    }
    msg.appendChild(panel);
    return msg;
  }
  function citeChip(id, ev, panel) {
    var chip = h('button', { 'class': 'cite', type: 'button', 'aria-expanded': 'false', title: 'Show evidence ' + id }, id);
    chip.addEventListener('click', function () {
      var wasOpen = chip.getAttribute('aria-expanded') === 'true';
      Array.prototype.forEach.call(panel.parentNode.querySelectorAll('.cite'), function (c) { c.setAttribute('aria-expanded', 'false'); });
      clear(panel);
      if (!wasOpen) { chip.setAttribute('aria-expanded', 'true'); panel.appendChild(evidenceNode(ev)); }
    });
    return chip;
  }

  // ------------------------------------------------------------------ reports drawer
  var lastFocus = null;
  function openDrawer() {
    lastFocus = document.activeElement;
    $('drawer').hidden = false; $('drawer-scrim').hidden = false;
    renderGenList();
    loadReports();
    $('drawer-close').focus();
  }
  function closeDrawer() {
    $('drawer').hidden = true; $('drawer-scrim').hidden = true;
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }
  var genResults = {};
  function renderGenList() {
    var box = clear($('gen-list'));
    REPORT_KINDS.forEach(function (k) {
      var out = h('div', { 'class': 'gen-out' });
      var r = genResults[k.id];
      if (r && r.error) out.appendChild(inlineError('Couldn’t make it.', r.error));
      else if (r) {
        var html = safeUrl((r.formats && r.formats.html) || r.url, true);
        var md = safeUrl(r.formats && r.formats.md, true);
        var csv = safeUrl(r.formats && r.formats.csv, true);
        if (html) out.appendChild(h('a', { 'class': 'dl', href: html, target: '_blank', rel: 'noopener' }, icon('external'), 'Open HTML'));
        if (md) out.appendChild(h('a', { 'class': 'dl', href: md, download: '' }, icon('download'), 'Markdown'));
        if (csv) out.appendChild(h('a', { 'class': 'dl', href: csv, download: '' }, icon('download'), 'CSV'));
      }
      var btn = h('button', { 'class': 'btn small primary', type: 'button' }, r && !r.error ? 'Make again' : 'Generate');
      btn.addEventListener('click', function () {
        btn.disabled = true; btn.textContent = 'Writing…';
        api('POST', '/api/reports/' + k.id, {}).then(function (res) {
          genResults[k.id] = res.ok ? res : { error: 'The server could not write this report.' };
          renderGenList(); loadReports();
          if (res.ok) toast(k.label + ' ready.');
        }, function (err) { genResults[k.id] = { error: err.message }; renderGenList(); });
      });
      box.appendChild(h('div', { 'class': 'gen' },
        h('div', { 'class': 'gen-top' }, h('b', null, k.label, h('small', null, k.desc)), btn), out));
    });
  }
  function loadReports() {
    return api('GET', '/api/reports').then(function (res) {
      S.reports = Array.isArray(res.reports) ? res.reports : [];
      renderReportList();
    }, function (err) {
      if (err.status === 401 || err.status === 403) return;
      var box = clear($('report-list'));
      box.appendChild(inlineError('Couldn’t list reports.', err.message, loadReports));
    });
  }
  function renderReportList() {
    var box = clear($('report-list'));
    var list = S.reports.slice().sort(function (a, b) { return str(b.created).localeCompare(str(a.created)); });
    if (!list.length) { box.appendChild(h('p', { 'class': 'muted' }, 'No reports yet. Generate one above; they are saved in output/reports/.')); return; }
    box.appendChild(h('ul', { 'class': 'rep-list' }, list.map(function (r) {
      var url = safeUrl(r.url, true);
      return h('li', { 'class': 'rep' },
        h('div', null, h('b', null, str(r.title) || str(r.kind)), h('small', null, str(r.kind) + ' · ' + fmtWhen(r.created))),
        url ? h('a', { 'class': 'dl', href: url, target: '_blank', rel: 'noopener' }, icon('external'), 'Open') : null);
    })));
  }

  // ------------------------------------------------------------------ read aloud
  function speakBriefing() {
    if (!('speechSynthesis' in window) || !S.briefing) return;
    if (S.speaking) { stopSpeaking(); return; }
    var b = S.briefing;
    var parts = [str(b.greeting), str(b.summary)];
    var acts = focusSplit().today;
    if (acts.length) {
      parts.push('Today, ' + acts.length + ':');
      acts.forEach(function (a, i) { parts.push((i + 1) + '. ' + str(a.title) + (a.client ? ', for ' + str(a.client) : '') + '.'); });
    }
    var u = new SpeechSynthesisUtterance(parts.filter(Boolean).join(' '));
    u.rate = 1.02;
    u.onend = u.onerror = function () { S.speaking = false; setSpeakButton(); };
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(u);
    S.speaking = true;
    setSpeakButton();
  }
  function stopSpeaking() {
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    S.speaking = false;
    setSpeakButton();
  }
  function setSpeakButton() {
    var b = $('btn-speak');
    b.querySelector('use').setAttribute('href', S.speaking ? '#i-stop' : '#i-speaker');
    b.querySelector('.lbl').textContent = S.speaking ? 'Stop' : 'Read aloud';
    b.setAttribute('aria-pressed', S.speaking ? 'true' : 'false');
  }

  // ------------------------------------------------------------------ help + toasts
  function openHelp() { lastFocus = document.activeElement; $('help').hidden = false; $('help-close').focus(); }
  function closeHelp() { $('help').hidden = true; if (lastFocus && lastFocus.focus) lastFocus.focus(); }

  function toast(text, undo, bad) {
    var box = $('toasts');
    var t = h('div', { 'class': 'toast' + (bad ? ' bad' : '') }, h('span', null, text));
    var timer;
    if (undo) {
      t.appendChild(h('button', { 'class': 'btn small', type: 'button', onclick: function () { clearTimeout(timer); remove(); undo(); } }, 'Undo'));
    }
    function remove() { if (t.parentNode) t.parentNode.removeChild(t); }
    while (box.children.length > 2) box.removeChild(box.firstChild);
    box.appendChild(t);
    timer = setTimeout(remove, undo ? 6000 : 3500);
  }

  // ------------------------------------------------------------------ keyboard
  function isTyping(el) {
    if (!el) return false;
    var tag = el.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable;
  }
  function onKey(e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    var helpOpen = !$('help').hidden;
    var drawerOpen = !$('drawer').hidden;
    if (e.key === 'Escape') {
      if (helpOpen) { closeHelp(); e.preventDefault(); return; }
      if (drawerOpen) { closeDrawer(); e.preventDefault(); return; }
      if (isTyping(document.activeElement)) { document.activeElement.blur(); return; }
      if (S.client) { setClientFilter(null); return; }
      return;
    }
    if (isTyping(e.target)) return;
    if (e.key === '?') { e.preventDefault(); if (helpOpen) closeHelp(); else openHelp(); return; }
    if (helpOpen || drawerOpen || S.view !== 'command') return;
    var tgt = e.target;
    var onButton = tgt && (tgt.tagName === 'BUTTON' || tgt.tagName === 'A');
    switch (e.key) {
      case 'j': case 'ArrowDown':
        if (e.key === 'ArrowDown' && !(tgt && tgt.closest && tgt.closest('#action-list'))) return;
        e.preventDefault(); moveSelection(1); break;
      case 'k': case 'ArrowUp':
        if (e.key === 'ArrowUp' && !(tgt && tgt.closest && tgt.closest('#action-list'))) return;
        e.preventDefault(); moveSelection(-1); break;
      case 'Enter':
        if (onButton && !(tgt.classList && tgt.classList.contains('card-main'))) return;
        if (S.selectedId) { e.preventDefault(); toggleExpand(S.selectedId); }
        break;
      case 'd': if (S.selectedId) setState(S.selectedId, 'done'); break;
      case 's': if (S.selectedId) setState(S.selectedId, 'snoozed'); break;
      case 'x': if (S.selectedId) setState(S.selectedId, 'dismissed'); break;
      case '/': e.preventDefault(); $('ask-input').focus(); break;
      case 'r': doRefresh(); break;
      default: return;
    }
  }

  // ------------------------------------------------------------------ wiring
  function wireStatic() {
    $('btn-systems').addEventListener('click', function () {
      if (S.view === 'connect') goCommand();
      else if (S.status) goConnect();
    });
    $('btn-manage').addEventListener('click', goConnect);
    $('btn-reports').addEventListener('click', openDrawer);
    $('drawer-close').addEventListener('click', closeDrawer);
    $('drawer-scrim').addEventListener('click', closeDrawer);
    $('btn-refresh').addEventListener('click', doRefresh);
    $('btn-help').addEventListener('click', openHelp);
    $('help-close').addEventListener('click', closeHelp);
    $('help').addEventListener('click', function (e) { if (e.target === $('help')) closeHelp(); });
    $('btn-speak').addEventListener('click', speakBriefing);
    $('ask-form').addEventListener('submit', function (e) {
      e.preventDefault();
      var inp = $('ask-input');
      var q = inp.value;
      inp.value = '';
      ask(q);
    });
    document.addEventListener('keydown', onKey);
    window.addEventListener('beforeunload', function () { if ('speechSynthesis' in window) window.speechSynthesis.cancel(); });
    // Keep focus inside the drawer while it is open (simple trap).
    $('drawer').addEventListener('keydown', function (e) {
      if (e.key !== 'Tab') return;
      var f = $('drawer').querySelectorAll('button, a[href], input');
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
