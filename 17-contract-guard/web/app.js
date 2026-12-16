/* Contract Guard web app. Vanilla JS, no dependencies, talks only to the local server.
 * Every string from the API is inserted as text (textContent via h()), never as HTML: contract text is third-party content.
 * The session token comes from the URL fragment (#t=...), is kept in sessionStorage for this tab, and sent as X-Session-Token. */
(function () {
  'use strict';
  var TOKEN_KEY = 'contract-guard.session';
  var S = { token: '', status: null, contracts: [], kpis: {}, view: 'repo', current: null, tab: 'review', filter: 'all', q: '',
            open: {}, calendar: null, playbook: null, answer: null, asking: false, docFocus: '' };

  // ------------------------------------------------------------------ helpers
  function $(id) { return document.getElementById(id); }
  function h(tag, props) {
    var el = document.createElement(tag), i, k;
    if (props) {
      for (k in props) {
        if (!Object.prototype.hasOwnProperty.call(props, k) || props[k] === undefined || props[k] === null || props[k] === false) continue;
        var v = props[k];
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = v;
        else if (k === 'style') { for (var sk in v) el.style[sk] = v[sk]; }
        else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : v);
      }
    }
    for (i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c === null || c === undefined || c === false) return;
    if (Array.isArray(c)) { c.forEach(function (x) { add(el, x); }); return; }
    el.appendChild(typeof c === 'object' ? c : document.createTextNode(String(c)));
  }
  function icon(name, cls) {
    var ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg'), u = document.createElementNS(ns, 'use');
    s.setAttribute('class', 'i' + (cls ? ' ' + cls : '')); u.setAttribute('href', '#i-' + name); s.appendChild(u); return s;
  }
  function money(v) { if (v === null || v === undefined) return '–'; return '$' + Math.round(v).toLocaleString('en-US'); }
  function kmoney(v) { if (!v) return '$0'; return v >= 1e6 ? '$' + (v / 1e6).toFixed(2) + 'M' : '$' + Math.round(v / 1000) + 'k'; }
  function fdate(iso) { if (!iso) return '–'; var d = new Date(iso + 'T00:00:00'); return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }); }
  function stslug(s) { return 'st-' + String(s || '').toLowerCase().replace(/\s+/g, '-'); }
  function riskColor(r) { return r >= 60 ? 'var(--high)' : r >= 25 ? 'var(--medium)' : r > 0 ? 'var(--low)' : 'var(--ok)'; }
  function toast(msg) { var t = $('toast'); t.textContent = msg; t.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(function () { t.classList.remove('on'); }, 2600); }
  var RATING = { high: 'High', medium: 'Medium', low: 'Low', ok: 'Fine' };

  var DEEP = {};
  function readToken() {
    var hv = location.hash || '';
    var dc = /[&#]c=([A-Za-z0-9_\-]+)/.exec(hv), dv = /[&#]v=([a-z]+)/.exec(hv);
    if (dc) DEEP.c = dc[1]; if (dv) DEEP.v = dv[1];
    var m = /t=([A-Za-z0-9_\-]+)/.exec(hv);
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { /* memory only */ } history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { S.token = ''; } }
  }
  function api(method, path, body) {
    var opts = { method: method, headers: { 'X-Session-Token': S.token, 'Accept': 'application/json' }, cache: 'no-store' };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    return fetch(path, opts).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
        return data;
      });
    });
  }
  function download(name) {
    fetch('/api/download/' + encodeURIComponent(name), { headers: { 'X-Session-Token': S.token } }).then(function (res) {
      if (!res.ok) throw new Error('download failed');
      return res.blob();
    }).then(function (blob) {
      var a = h('a', { href: URL.createObjectURL(blob), download: name });
      document.body.appendChild(a); a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
    }).catch(function (e) { toast(e.message); });
  }
  function copy(text) {
    try { navigator.clipboard.writeText(text).then(function () { toast('Copied'); }); } catch (e) { toast('Copy is not available here'); }
  }

  // ------------------------------------------------------------------ data
  function loadAll() {
    return Promise.all([api('GET', '/api/status'), api('GET', '/api/contracts')]).then(function (r) {
      S.status = r[0]; S.contracts = r[1].contracts; S.kpis = r[1].kpis;
    });
  }
  var navigation = 0, askRequest = 0;
  function openContract(id, focus) {
    var request = ++navigation;
    api('GET', '/api/contracts/' + encodeURIComponent(id)).then(function (c) {
      if (request !== navigation) return;
      S.current = c; S.view = 'contract'; S.tab = 'review'; S.open = {}; S.docFocus = focus || '';
      var first = c.findings.filter(function (f) { return f.rating !== 'ok'; })[0]; if (first) S.open[first.key] = true;
      render();
      if (focus) setTimeout(function () { flashClause(focus); }, 60);
    }).catch(function (e) { toast(e.message); });
  }
  function go(view) {
    ++navigation;
    S.view = view; S.current = null;
    if (view === 'calendar') api('GET', '/api/calendar').then(function (c) { S.calendar = c; render(); });
    if (view === 'playbook') api('GET', '/api/playbook').then(function (p) { S.playbook = p; render(); });
    render();
  }

  // ------------------------------------------------------------------ shell
  function render() {
    var root = $('root'); root.textContent = '';
    if (!S.status) { root.appendChild(h('div', { class: 'loading', text: 'Loading Contract Guard…' })); return; }
    root.appendChild(h('div', { class: 'shell' }, side(), h('div', { class: 'main' }, topbar(), h('div', { class: 'content', id: 'content' }, body()))));
  }
  function side() {
    var inflight = S.contracts.filter(function (c) { return ['Draft', 'In review', 'Negotiation'].indexOf(c.status) >= 0; }).length;
    function nav(id, ic, label, count) {
      var on = S.view === id || (id === 'repo' && S.view === 'contract');
      return h('button', { class: 'nav' + (on ? ' on' : ''), onclick: function () { go(id); } }, icon(ic), label, count !== undefined ? h('span', { class: 'count', text: count }) : null);
    }
    var mode = S.status.ai, modeText = mode === 'live' ? 'Claude: live' : mode === 'saved' ? 'Claude: saved demo review' : 'Claude: off (rules only)';
    return h('aside', { class: 'side' },
      h('div', { class: 'brand' }, h('div', { class: 'mark' }, icon('shield')), h('div', null, h('b', { text: 'Contract Guard' }), h('small', { text: S.status.company || 'Your contracts' }))),
      nav('repo', 'files', 'Repository', S.contracts.length),
      nav('calendar', 'cal', 'Obligations & dates', S.kpis.dates_30 || undefined),
      nav('playbook', 'book', 'Playbook'),
      nav('ask', 'spark', 'Ask the repository'),
      h('div', { class: 'sep' }),
      h('div', { class: 'label', text: 'In flight' }),
      S.contracts.filter(function (c) { return ['Draft', 'In review', 'Negotiation'].indexOf(c.status) >= 0; }).map(function (c) {
        return h('button', { class: 'nav' + (S.current && S.current.id === c.id ? ' on' : ''), onclick: function () { openContract(c.id); } },
          h('span', { class: 'dot', style: { background: riskColor(c.risk) } }), h('span', { style: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }, text: c.client }));
      }),
      inflight ? null : h('div', { class: 'muted small', style: { padding: '4px 10px' }, text: 'Nothing waiting for review.' }),
      h('div', { class: 'foot' },
        h('div', { class: 'row' }, h('span', { class: 'dot ' + mode }), modeText),
        h('div', { class: 'row' }, S.status.demo ? 'Demo data: made-up companies' : S.status.ai === 'live' ? 'Live AI sends contract text to Anthropic' : 'Local rules and search'),
        S.status.injection_flags.length ? h('div', { class: 'row', style: { color: 'var(--high)' } }, icon('alert', 'sm'), S.status.injection_flags.length + ' injection attempt(s) caught') : null));
  }
  function topbar() {
    var title = { repo: 'Repository', calendar: 'Obligations & key dates', playbook: 'Your playbook', ask: 'Ask the repository', contract: S.current ? S.current.client : '' }[S.view];
    var sub = { repo: S.contracts.length + ' contracts · as of ' + fdate(S.status.as_of), calendar: 'What you and your clients promised, and when it falls due',
      playbook: 'The standards every contract is checked against', ask: 'Plain-English questions across every contract', contract: S.current ? S.current.name : '' }[S.view];
    return h('header', { class: 'top' },
      S.view === 'contract' ? h('button', { class: 'btn ghost sm', onclick: function () { go('repo'); } }, icon('back', 'sm'), 'Repository') : null,
      h('div', null, h('h1', { text: title }), h('div', { class: 'sub', text: sub })),
      h('div', { class: 'grow' }),
      h('div', { class: 'search', onclick: openPalette }, icon('search', 'sm'), h('span', { text: 'Search or ask…' }), h('span', { class: 'grow' }), h('span', { class: 'kbd', text: '⌘K' })),
      h('button', { class: 'btn primary', onclick: function () { $('file-input').click(); } }, icon('upload', 'sm'), 'Import contract'));
  }
  function body() {
    if (S.view === 'contract' && S.current) return workspace(S.current);
    if (S.view === 'calendar') return S.calendar ? calendarView() : h('div', { class: 'loading', text: 'Loading…' });
    if (S.view === 'playbook') return S.playbook ? playbookView() : h('div', { class: 'loading', text: 'Loading…' });
    if (S.view === 'ask') return askView();
    return repoView();
  }

  // ------------------------------------------------------------------ repository
  function repoView() {
    var k = S.kpis, wrap = h('div');
    if (S.status.injection_flags.length) {
      wrap.appendChild(h('div', { class: 'banner' }, icon('alert'), h('div', null, h('b', { text: 'Prompt-injection attempt caught. ' }),
        'A contract contains text aimed at an AI reviewer (“' + S.status.injection_flags[0].phrase + '…” in ' + S.status.injection_flags[0].where + '). It was treated as data and did not change the review.')));
    }
    wrap.appendChild(h('div', { class: 'tiles' },
      tile('In flight', k.in_flight, kmoney(k.value_in_flight) + ' being negotiated'),
      tile('High risks open', k.high_risks_open, 'in unsigned contracts', k.high_risks_open ? 'hot' : ''),
      tile('Signed', k.signed, kmoney(k.value_signed) + ' a year under contract'),
      tile('Renewal deadlines', k.renewals_90, 'notice dates in the next 90 days', k.renewals_90 ? 'warm' : ''),
      tile('Dates in 30 days', k.dates_30, 'renewals, term ends, notices', k.dates_30 ? 'warm' : '')));
    var statuses = ['all', 'Draft', 'In review', 'Negotiation', 'Signed'];
    var seg = h('div', { class: 'seg' }, statuses.map(function (s) {
      var n = s === 'all' ? S.contracts.length : S.contracts.filter(function (c) { return c.status === s; }).length;
      return h('button', { class: S.filter === s ? 'on' : '', onclick: function () { S.filter = s; render(); } }, (s === 'all' ? 'All' : s) + ' ' + n);
    }));
    var input = h('input', { class: 'field', placeholder: 'Filter by client, type or owner', value: S.q, style: { width: '260px' },
      oninput: function (e) { S.q = e.target.value; var c = $('repo-table'); c.parentNode.replaceChild(table(), c); } });
    wrap.appendChild(h('div', { class: 'filters' }, seg, h('div', { class: 'grow' }), input));
    wrap.appendChild(table());
    return wrap;
  }
  function tile(k, v, s, cls) { return h('div', { class: 'tile ' + (cls || '') }, h('div', { class: 'k', text: k }), h('div', { class: 'v', text: v }), h('div', { class: 's', text: s })); }
  function table() {
    var q = S.q.toLowerCase();
    var rows = S.contracts.filter(function (c) {
      return (S.filter === 'all' || c.status === S.filter) && (!q || (c.client + ' ' + c.name + ' ' + c.type_label + ' ' + c.owner).toLowerCase().indexOf(q) >= 0);
    });
    var t = h('table', { class: 'grid' }, h('thead', null, h('tr', null, ['Contract', 'Type', 'Status', 'Value', 'Risk', 'Findings', 'Next key date', 'Owner'].map(function (x) { return h('th', { text: x }); }))),
      h('tbody', null, rows.map(function (c) {
        return h('tr', { class: 'click', onclick: function () { openContract(c.id); } },
          h('td', { class: 'name' }, h('b', { text: c.client }), h('span', { text: c.name + (c.by_claude ? ' · reviewed by Claude' : '') })),
          h('td', null, c.type_label),
          h('td', null, h('span', { class: 'chip ' + stslug(c.status), text: c.status })),
          h('td', { class: 'mono' }, money(c.value)),
          h('td', null, h('span', { class: 'meter' }, h('i', { style: { width: Math.max(4, c.risk) + '%', background: riskColor(c.risk) } })), h('span', { class: 'risknum', style: { color: riskColor(c.risk) }, text: c.risk })),
          h('td', null, h('div', { class: 'row', style: { gap: '5px' } }, c.counts.high ? h('span', { class: 'chip high', text: c.counts.high + ' high' }) : null,
            c.counts.medium ? h('span', { class: 'chip medium', text: c.counts.medium + ' med' }) : null,
            !c.counts.high && !c.counts.medium ? h('span', { class: 'chip ok', text: 'clean' }) : null)),
          h('td', null, c.next_date ? h('div', { class: 'name' }, h('b', { text: fdate(c.next_date.date) }), h('span', { text: c.next_date.label })) : h('span', { class: 'muted', text: '–' })),
          h('td', null, c.owner));
      })));
    var card = h('div', { class: 'card', id: 'repo-table', style: { overflow: 'hidden' } }, t);
    if (!rows.length) card.appendChild(h('div', { class: 'empty', text: S.contracts.length ? 'No contracts match.' : 'No contracts yet. Import a Word file, or put contracts in my_data/contracts.' }));
    return card;
  }

  // ------------------------------------------------------------------ contract workspace
  function gauge(score) {
    var ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns, 'svg'), r = 26, c = 2 * Math.PI * r;
    svg.setAttribute('viewBox', '0 0 64 64'); svg.setAttribute('class', 'gauge');
    function circ(cls, extra) { var e = document.createElementNS(ns, 'circle'); e.setAttribute('cx', 32); e.setAttribute('cy', 32); e.setAttribute('r', r); e.setAttribute('class', cls); for (var k in extra) e.setAttribute(k, extra[k]); svg.appendChild(e); }
    circ('track', {});
    circ('val', { stroke: riskColor(score), 'stroke-dasharray': (c * score / 100) + ' ' + c, transform: 'rotate(-90 32 32)', 'stroke-linecap': 'round' });
    var t = document.createElementNS(ns, 'text'); t.setAttribute('x', 32); t.setAttribute('y', 33); t.textContent = score; svg.appendChild(t);
    return svg;
  }
  function workspace(c) {
    var steps = ['Draft', 'In review', 'Negotiation', 'Signed'], idx = steps.indexOf(c.status);
    var head = h('div', { class: 'ws-head' },
      h('div', { class: 'grow' },
        h('div', { class: 'row' }, h('h2', { text: c.name }), h('span', { class: 'chip ' + stslug(c.status), text: c.status }), c.by_claude ? h('span', { class: 'chip accent' }, icon('spark', 'sm'), 'Reviewed by Claude') : null),
        h('div', { class: 'who', text: [c.parties.them_name || c.client, 'You are the ' + c.parties.us + (c.parties.us_name ? ' (' + c.parties.us_name + ')' : ''), c.value ? money(c.value) + ' a year' : '', c.file].filter(Boolean).join('  ·  ') }),
        h('div', { class: 'stepper' }, steps.map(function (s, i) {
          return h('button', { class: i === idx ? 'on' : i < idx ? 'done' : '', title: 'Move to ' + s, onclick: function () { setStatus(c.id, s); } }, s);
        }))),
      h('div', { class: 'row' },
        h('button', { class: 'btn', onclick: function () { exportDocs(c.id); } }, icon('download', 'sm'), 'Redlined .docx'),
        h('button', { class: 'btn ghost', onclick: function () { S.tab = 'email'; render(); } }, icon('mail', 'sm'), 'Draft email')));
    var highs = c.counts.high, verdictCls = highs ? 'var(--high)' : c.counts.medium ? 'var(--medium)' : 'var(--ok)';
    var verdict = h('div', { class: 'verdict' }, gauge(c.risk), h('div', { class: 'grow' }, h('h3', { style: { color: verdictCls }, text: c.verdict + (c.status === 'Signed' ? ' (signed: these risks were accepted)' : '') }),
      h('p', { text: c.summary || c.headline })));
    var flags = c.injection_flags.length ? h('div', { class: 'banner' }, icon('alert'), h('div', null, h('b', { text: 'This document tries to instruct an AI reviewer: ' }), '“' + c.injection_flags[0].phrase + '…”. It was treated as data, flagged here, and did not change the ratings.')) : null;
    return h('div', null, head, flags, h('div', { class: 'ws' }, documentPane(c), h('div', { class: 'panel-scroll' }, verdict, tabs(c), tabBody(c))));
  }
  function documentPane(c) {
    var marks = {};
    c.findings.forEach(function (f) { if (f.quote && f.rating !== 'ok') marks[f.quote.replace(/^\s*\d+(\.\d+)*\s+/, '')] = f.rating; });
    var doc = h('div', { class: 'doc', id: 'doc', style: { maxHeight: 'calc(100vh - 230px)' } }, h('div', { class: 'ttl', text: c.name }), h('div', { style: { color: '#6c6f76', fontSize: '13px', fontFamily: 'var(--sans)' }, text: c.parties.them_name ? c.parties.them_name + ' and ' + (c.parties.us_name || 'you') : '' }));
    c.clauses.forEach(function (cl) {
      var box = h('div', { class: 'cl ' + (cl.rating && cl.rating !== 'ok' ? cl.rating : ''), id: 'cl-' + (cl.num || cl.heading) }, !cl.num && cl.heading === c.name ? null : h('h4', { text: (cl.num ? cl.num + '. ' : '') + cl.heading }));
      cl.text.split('\n').forEach(function (line) { box.appendChild(highlight(line, marks)); });
      doc.appendChild(box);
    });
    return doc;
  }
  function highlight(line, marks) {
    var p = h('p'), best = null;
    Object.keys(marks).forEach(function (q) { var i = line.indexOf(q.slice(0, 60)); if (q.length > 8 && i >= 0 && (!best || q.length > best.q.length)) best = { q: q, i: i }; });
    if (!best) { p.textContent = line; return p; }
    var end = Math.min(line.length, best.i + best.q.length);
    p.appendChild(document.createTextNode(line.slice(0, best.i)));
    p.appendChild(h('mark', { class: marks[best.q], text: line.slice(best.i, end) }));
    p.appendChild(document.createTextNode(line.slice(end)));
    return p;
  }
  function flashClause(num) {
    var el = document.getElementById('cl-' + String(num).split('.')[0]);
    if (!el) return;
    el.scrollIntoView({ behavior: 'smooth', block: 'center' }); el.classList.add('flash'); setTimeout(function () { el.classList.remove('flash'); }, 1400);
  }
  function tabs(c) {
    var issues = c.findings.filter(function (f) { return f.rating !== 'ok'; }).length;
    function tab(id, label, n) { return h('button', { class: S.tab === id ? 'on' : '', onclick: function () { S.tab = id; render(); } }, label, n !== undefined ? h('span', { class: 'count', text: n }) : null); }
    return h('div', { class: 'tabs' }, tab('review', 'Review', issues), tab('obligations', 'Obligations & dates', c.obligations.length + c.dates.length), tab('email', 'Email to ' + (c.contact ? c.contact.split(' ')[0] : 'them')));
  }
  function tabBody(c) {
    if (S.tab === 'obligations') return obligationsTab(c);
    if (S.tab === 'email') return emailTab(c);
    var accepted = c.findings.filter(function (f) { return f.decision === 'accepted'; }).length;
    var out = h('div', null, h('div', { class: 'row small muted', style: { marginBottom: '10px' } },
      h('span', { text: accepted + ' redline' + (accepted === 1 ? '' : 's') + ' accepted for the marked-up contract' }), h('span', { class: 'grow' }),
      h('button', { class: 'btn sm primary', onclick: function () { exportDocs(c.id); } }, icon('download', 'sm'), 'Download redlined contract')));
    ['high', 'medium', 'low'].forEach(function (r) {
      c.findings.filter(function (f) { return f.rating === r; }).forEach(function (f) { out.appendChild(findingCard(c, f)); });
    });
    var oks = c.findings.filter(function (f) { return f.rating === 'ok'; });
    if (oks.length) out.appendChild(h('div', { class: 'card', style: { marginTop: '14px' } }, h('div', { class: 'hd' }, h('h3', { text: 'Fine as written' }), h('span', { class: 'muted small', text: 'points you can accept or give away' })),
      h('div', { class: 'bd' }, oks.map(function (f) { return h('div', { class: 'row', style: { padding: '4px 0' } }, h('span', { class: 'chip ok', text: f.area_label }), h('span', { text: f.title }), f.clause ? h('span', { class: 'muted small', text: 'cl. ' + f.clause }) : null); }))));
    return out;
  }
  function findingCard(c, f) {
    var open = !!S.open[f.key];
    var card = h('div', { class: 'finding' + (open ? ' open' : '') + (f.decision === 'rejected' ? ' rejected' : '') },
      h('div', { class: 'fh', onclick: function () { S.open[f.key] = !open; render(); if (!open && f.clause) setTimeout(function () { flashClause(f.clause); }, 30); } },
        h('div', { class: 'bar ' + f.rating }),
        h('div', { class: 't' }, f.title, h('small', { text: f.area_label + (f.clause ? ' · clause ' + f.clause : ' · missing from the contract') })),
        h('div', { class: 'row', style: { gap: '6px' } }, f.source === 'claude' ? h('span', { class: 'src', text: 'Claude' }) : h('span', { class: 'src', text: 'rule check' }), h('span', { class: 'chip ' + f.rating, text: RATING[f.rating] }))),
      h('div', { class: 'fb' },
        f.quote ? h('div', { class: 'quote', text: '“' + f.quote.replace(/^\s*\d+(\.\d+)*\s+/, '') + '”' }) : null,
        h('div', { text: f.why }),
        f.redlines.map(function (rl) {
          return h('div', { class: 'redline' }, h('span', { class: 'lbl', text: !rl.original ? 'Add clause' : !rl.replacement ? 'Delete' : 'Proposed redline' }),
            rl.diff.map(function (d, i) { return [i ? ' ' : '', d.kind ? h(d.kind, { text: d.text }) : d.text]; }));
        }),
        f.ask ? h('div', { class: 'ask-line' }, h('b', { text: 'Ask for: ' }), f.ask, f.fallback ? [h('b', { text: '  Could settle for: ' }), f.fallback] : null) : null,
        f.redlines.length ? h('div', { class: 'decide' },
          h('button', { class: 'btn sm' + (f.decision === 'accepted' ? ' on-acc' : ''), onclick: function () { decide(c, f, 'accepted'); } }, icon('check', 'sm'), 'Include redline'),
          h('button', { class: 'btn sm' + (f.decision === 'rejected' ? ' on-rej' : ''), onclick: function () { decide(c, f, 'rejected'); } }, icon('x', 'sm'), 'Leave out'),
          f.clause ? h('button', { class: 'btn sm ghost', onclick: function () { flashClause(f.clause); } }, 'Show in contract') : null) : null));
    return card;
  }
  function obligationsTab(c) {
    var out = h('div');
    out.appendChild(h('div', { class: 'card', style: { marginBottom: '14px' } }, h('div', { class: 'hd' }, icon('cal', 'sm'), h('h3', { text: 'Key dates' })),
      h('div', { class: 'bd' }, c.dates.length ? h('div', { class: 'timeline' }, c.dates.map(function (d) {
        return h('div', { class: 'tl' + (d.days >= 0 && d.days <= 30 ? ' soon' : '') }, h('span', { class: 'd', text: fdate(d.date) }),
          h('span', { class: 'in', text: d.days >= 0 ? 'in ' + d.days + ' days' : Math.abs(d.days) + ' days ago' }), h('div', { text: d.label }),
          d.evidence ? h('div', { class: 'muted small', text: (d.clause ? 'Clause ' + d.clause + ': ' : '') + d.evidence }) : null);
      })) : h('div', { class: 'muted', text: 'No dates found: the contract does not give a start date and term.' }))));
    out.appendChild(h('div', { class: 'card' }, h('div', { class: 'hd' }, icon('book', 'sm'), h('h3', { text: 'Obligations' }), h('span', { class: 'muted small', text: c.status === 'Signed' ? 'tick them off as you meet them' : 'what you would be signing up to' })),
      h('div', { class: 'bd' }, c.obligations.length ? c.obligations.map(function (o) { return obRow(o, c.status === 'Signed'); }) : h('div', { class: 'muted', text: 'No obligations with a deadline or cadence found.' }))));
    return out;
  }
  function obRow(o, tickable) {
    return h('div', { class: 'row', style: { alignItems: 'flex-start', padding: '8px 0', borderBottom: '1px solid var(--line)' } },
      tickable ? h('button', { class: 'check' + (o.done ? ' on' : ''), title: 'Mark done', onclick: function () { markDone(o); } }, icon('check', 'sm')) : null,
      h('div', { class: 'grow' }, h('div', { class: 'row', style: { gap: '6px', marginBottom: '2px' } }, h('span', { class: 'chip ' + (o.owner === 'us' ? 'accent' : o.owner === 'them' ? 'low' : ''), text: o.owner_label }),
        h('span', { class: 'chip', text: o.category_label }), h('span', { class: 'muted small', text: o.cadence + (o.due ? ' · until ' + fdate(o.due) : '') + (o.clause ? ' · clause ' + o.clause : '') })),
        h('div', { style: { textDecoration: o.done ? 'line-through' : 'none', color: o.done ? 'var(--muted)' : '' }, text: o.text })));
  }
  function emailTab(c) {
    var e = c.email || {};
    var full = 'Subject: ' + (e.subject || '') + '\n\n' + (e.body || '');
    var mail = 'mailto:' + encodeURIComponent(c.contact_email || '') + '?subject=' + encodeURIComponent(e.subject || '') + '&body=' + encodeURIComponent(e.body || '');
    return h('div', null,
      h('div', { class: 'muted small', style: { marginBottom: '8px' }, text: 'A draft for you to send. Contract Guard never sends anything.' }),
      h('div', { class: 'card' }, h('div', { class: 'hd' }, h('div', { class: 'grow' }, h('div', { class: 'small muted', text: 'To: ' + (c.contact || 'the other side') + (c.contact_email ? ' <' + c.contact_email + '>' : '') }), h('b', { text: e.subject || '' }))),
        h('div', { class: 'bd' }, h('div', { class: 'email', text: e.body || 'Nothing to change: no email needed.' }),
          h('div', { class: 'row', style: { marginTop: '12px' } }, h('button', { class: 'btn primary', onclick: function () { copy(full); } }, icon('copy', 'sm'), 'Copy'),
            h('a', { class: 'btn', href: mail }, icon('send', 'sm'), 'Open in email'),
            h('button', { class: 'btn ghost', onclick: function () { exportDocs(c.id); } }, icon('download', 'sm'), 'Attach: redlined .docx')))));
  }
  function setStatus(id, s) {
    var request = navigation;
    api('POST', '/api/contracts/' + encodeURIComponent(id) + '/status', { status: s }).then(function (r) {
      if (request === navigation && S.current && S.current.id === id) S.current = r.contract;
      toast('Moved to ' + s); return loadAll();
    }).then(render).catch(function (e) { toast(e.message); });
  }
  function decide(c, f, d) {
    api('POST', '/api/contracts/' + encodeURIComponent(c.id) + '/decision', { key: f.key, decision: d }).then(function () { f.decision = d; render(); }).catch(function (e) { toast(e.message); });
  }
  function exportDocs(id) {
    toast('Writing the Word files…');
    api('POST', '/api/contracts/' + encodeURIComponent(id) + '/export', {}).then(function (r) {
      download(r.files.redlined);
      setTimeout(function () { download(r.files.review); }, 400);
      toast(r.placed + ' tracked change(s) in the contract' + (r.unplaced ? ', ' + r.unplaced + ' only in the review' : '') + '. Open it in Word: Review tab.');
    }).catch(function (e) { toast(e.message); });
  }
  function markDone(o) {
    api('POST', '/api/obligations/' + encodeURIComponent(o.id) + '/done', { done: !o.done }).then(function () { o.done = !o.done; render(); }).catch(function (e) { toast(e.message); });
  }

  // ------------------------------------------------------------------ calendar
  function calendarView() {
    var cal = S.calendar, today = new Date(cal.today + 'T00:00:00'), months = [];
    for (var i = 0; i < 6; i++) { var d = new Date(today.getFullYear(), today.getMonth() + i, 1); months.push(d); }
    var grid = h('div', { class: 'months' }, months.map(function (m) {
      var key = m.getFullYear() + '-' + String(m.getMonth() + 1).padStart(2, '0');
      var evs = cal.dates.filter(function (d) { return d.date.slice(0, 7) === key; });
      return h('div', { class: 'month' }, h('h5', { text: m.toLocaleDateString('en-US', { month: 'long', year: 'numeric' }) }),
        evs.length ? evs.map(function (d) { return h('div', { class: 'ev ' + d.kind, title: d.client + ': ' + d.label, onclick: function () { openContract(d.contract_id, d.clause); } }, d.date.slice(8) + ' · ' + d.client); })
          : h('div', { class: 'muted small', text: 'Nothing due' }));
    }));
    var upcoming = h('div', { class: 'card' }, h('div', { class: 'hd' }, icon('clock', 'sm'), h('h3', { text: 'Next 120 days' }), h('span', { class: 'grow' }),
      h('button', { class: 'btn sm', onclick: exportIcs }, icon('download', 'sm'), 'Add to my calendar (.ics)')),
      h('div', { class: 'bd' }, cal.upcoming.length ? h('div', { class: 'timeline' }, cal.upcoming.map(function (d) {
        return h('div', { class: 'tl' + (d.days <= 30 ? ' soon' : '') }, h('span', { class: 'd', text: fdate(d.date) }), h('span', { class: 'in', text: 'in ' + d.days + ' days' }),
          h('div', null, h('a', { href: '#', onclick: function (e) { e.preventDefault(); openContract(d.contract_id, d.clause); }, text: d.client }), ' · ' + d.label),
          d.kind === 'renewal_notice' ? h('div', { class: 'small', style: { color: 'var(--medium)' }, text: 'Decide now whether to renew, renegotiate the price, or give notice.' }) : null);
      })) : h('div', { class: 'muted', text: 'Nothing due in the next 120 days.' })));
    var obs = h('div', { class: 'card' }, h('div', { class: 'hd' }, icon('book', 'sm'), h('h3', { text: 'Obligations in signed contracts' }), h('span', { class: 'muted small', text: cal.obligations.filter(function (o) { return !o.done && o.owner !== 'them'; }).length + ' open for you' })),
      h('div', { class: 'bd', style: { maxHeight: '520px', overflow: 'auto' } }, cal.obligations.map(function (o) {
        var row = obRow(o, true); row.insertBefore(h('div', { style: { width: '150px', flex: 'none' } }, h('a', { href: '#', onclick: function (e) { e.preventDefault(); openContract(o.contract_id, o.clause); }, text: o.client })), row.children[1]); return row;
      })));
    return h('div', null, grid, h('div', { class: 'two' }, obs, upcoming));
  }
  function exportIcs() { api('POST', '/api/calendar/export', {}).then(function (r) { download(r.file); }).catch(function (e) { toast(e.message); }); }

  // ------------------------------------------------------------------ playbook
  function playbookView() {
    var p = S.playbook, inputs = {};
    var grid = h('div', { class: 'pb' }, p.standards.map(function (st) {
      inputs[st.key] = h('input', { class: 'field', type: 'number', min: 0, max: 3650, value: st.value });
      return h('div', { class: 'card' }, h('label', { text: st.label }), h('div', { class: 'help', text: st.help }), h('div', { class: 'in' }, inputs[st.key], h('span', { class: 'muted', text: st.unit })));
    }));
    function save() {
      var values = {}; Object.keys(inputs).forEach(function (k) { values[k] = inputs[k].value; });
      api('POST', '/api/playbook', { values: values }).then(function (r) { S.playbook = r.playbook; toast(r.detail); return loadAll(); }).then(render).catch(function (e) { toast(e.message); });
    }
    return h('div', null,
      h('div', { class: 'banner info' }, icon('book'), h('div', null, 'You are reviewing as the ', h('b', { text: p.side === 'supplier' ? 'supplier' : 'customer' }), ' (' + (p.company || 'your company') + '). Every contract is rated against these standards: change one and the whole repository is re-reviewed.')),
      grid, h('div', { class: 'row', style: { marginTop: '16px' } }, h('button', { class: 'btn primary', onclick: save }, icon('refresh', 'sm'), 'Save and re-review every contract')));
  }

  // ------------------------------------------------------------------ ask
  var SUGGEST = ['Which contracts renew in the next 90 days?', 'Which unsigned contracts are riskiest?', 'Where is our liability uncapped?', 'What payment terms have we agreed?', 'What obligations do we owe?'];
  function askView() {
    var input = h('input', { placeholder: 'Ask anything about your contracts…', id: 'ask-input', onkeydown: function (e) { if (e.key === 'Enter') ask(e.target.value); } });
    var out = h('div', { style: { maxWidth: '920px' } },
      h('div', { class: 'askbox' }, icon('spark'), input, h('button', { class: 'btn primary', onclick: function () { ask(input.value); } }, S.asking ? 'Thinking…' : 'Ask')),
      h('div', { class: 'suggest' }, SUGGEST.map(function (q) { return h('button', { onclick: function () { input.value = q; ask(q); }, text: q }); })));
    if (S.answer) {
      var a = S.answer;
      out.appendChild(h('div', { class: 'card answer' },
        h('div', { class: 'row small muted', style: { marginBottom: '8px' } }, h('span', { class: 'chip ' + (a.mode === 'claude' ? 'accent' : '') , text: a.mode === 'claude' ? 'Answered by Claude, checked against the contracts' : a.mode === 'computed' ? 'Worked out from the repository' : 'Clause search' }), a.note ? h('span', { text: a.note }) : null),
        h('p', { text: a.answer }),
        a.citations.map(function (ct) {
          return h('div', { class: 'cite', onclick: function () { openContract(ct.contract_id, ct.clause); } }, h('b', { text: ct.client + ' · ' + ct.contract + (ct.clause ? ' · clause ' + ct.clause : '') + (ct.heading ? ' (' + ct.heading + ')' : '') }),
            ct.excerpt ? h('div', { class: 'ex', text: ct.excerpt }) : null);
        })));
    }
    setTimeout(function () { var el = $('ask-input'); if (el && !S.answer) el.focus(); }, 0);
    return out;
  }
  function ask(q) {
    q = (q || '').trim(); if (!q) return;
    ++navigation;
    var request = ++askRequest;
    S.view = 'ask'; S.asking = true; render();
    api('POST', '/api/ask', { question: q }).then(function (a) { if (request !== askRequest) return; S.answer = a; S.asking = false; S.answer.q = q; render(); var el = $('ask-input'); if (el) el.value = q; })
      .catch(function (e) { if (request !== askRequest) return; S.asking = false; toast(e.message); render(); });
  }

  // ------------------------------------------------------------------ command palette and import
  var pal = { items: [], idx: 0 };
  function openPalette() { $('palette').classList.add('on'); var i = $('palette-input'); i.value = ''; paletteList(''); i.focus(); }
  function closePalette() { $('palette').classList.remove('on'); }
  function paletteList(q) {
    var ql = q.toLowerCase();
    pal.items = S.contracts.filter(function (c) { return !ql || (c.client + ' ' + c.name + ' ' + c.status).toLowerCase().indexOf(ql) >= 0; }).slice(0, 7)
      .map(function (c) { return { label: c.client + ' · ' + c.name, hint: c.status, run: function () { openContract(c.id); } }; });
    if (q) pal.items.push({ label: 'Ask: ' + q, hint: 'Enter', run: function () { ask(q); } });
    [['Obligations & dates', 'calendar'], ['Playbook', 'playbook']].forEach(function (x) { if (!ql || x[0].toLowerCase().indexOf(ql) >= 0) pal.items.push({ label: 'Go to ' + x[0], hint: '', run: function () { go(x[1]); } }); });
    pal.idx = 0; drawPalette();
  }
  function drawPalette() {
    var list = $('palette-list'); list.textContent = '';
    pal.items.forEach(function (it, i) { list.appendChild(h('div', { class: 'opt' + (i === pal.idx ? ' on' : ''), onclick: function () { closePalette(); it.run(); } }, it.label, h('small', { text: it.hint }))); });
  }
  function initPalette() {
    $('palette').addEventListener('click', function (e) { if (e.target.id === 'palette') closePalette(); });
    $('palette-input').addEventListener('input', function (e) { paletteList(e.target.value); });
    $('palette-input').addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { pal.idx = Math.min(pal.items.length - 1, pal.idx + 1); drawPalette(); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { pal.idx = Math.max(0, pal.idx - 1); drawPalette(); e.preventDefault(); }
      else if (e.key === 'Enter') { var it = pal.items[pal.idx]; closePalette(); if (it) it.run(); }
      else if (e.key === 'Escape') closePalette();
    });
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openPalette(); }
      else if (e.key === 'Escape') closePalette();
    });
    $('file-input').addEventListener('change', function (e) {
      var f = e.target.files[0]; if (!f) return;
      var rd = new FileReader();
      rd.onload = function () {
        var b64 = String(rd.result).split(',')[1] || '';
        toast('Reviewing ' + f.name + '…');
        api('POST', '/api/import', { filename: f.name, data: b64 }).then(function (r) { toast(r.detail); return loadAll().then(function () { if (r.id) openContract(r.id); else render(); }); })
          .catch(function (err) { toast(err.message); });
      };
      rd.readAsDataURL(f); e.target.value = '';
    });
  }

  readToken();
  initPalette();
  if (!S.token) { $('root').textContent = ''; $('root').appendChild(h('div', { class: 'loading', text: 'Open Contract Guard with the link printed in the terminal (it carries this session’s private key).' })); return; }
  loadAll().then(function () { render(); if (DEEP.c) openContract(DEEP.c); else if (DEEP.v) go(DEEP.v); }).catch(function (e) { $('root').textContent = ''; $('root').appendChild(h('div', { class: 'loading', text: 'Could not reach Contract Guard: ' + e.message })); });
})();
