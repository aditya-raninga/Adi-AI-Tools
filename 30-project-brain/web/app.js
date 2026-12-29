/* Project Brain web UI. Vanilla JS, no dependencies.
 * Every string from the API is inserted as text (textContent via h()); innerHTML is never used.
 * Session token: from the URL fragment (#t=...), kept in sessionStorage for this tab, sent as X-Session-Token. */
(function () {
  'use strict';
  var TOKEN_KEY = 'projectbrain.session';
  var S = { token: '', projects: [], pid: null, page: 'overview', wiki: null, status: null, srcFilter: '', sources: null, history: {}, checked: {} };
  var PAGES = [
    ['overview', 'Overview', '<path d="M4 5h16M4 10h16M4 15h10"/>'],
    ['briefing', 'New PM briefing', '<path d="M12 3l8 4-8 4-8-4z"/><path d="M4 12l8 4 8-4M4 17l8 4 8-4"/>'],
    ['ask', 'Ask', '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>'],
    ['decisions', 'Decisions', '<path d="M5 12l4 4 10-10"/>'],
    ['risks', 'Risks', '<path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17h.01"/>'],
    ['actions', 'Actions & questions', '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4 6h.01M4 12h.01M4 18h.01"/>'],
    ['people', 'People', '<circle cx="9" cy="8" r="3.2"/><path d="M3 19c.6-3.3 3-5 6-5s5.4 1.7 6 5"/><circle cx="17" cy="9" r="2.4"/>'],
    ['glossary', 'Glossary', '<path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z"/><path d="M5 17a3 3 0 0 1 3-3h11"/>'],
    ['timeline', 'Timeline', '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>'],
    ['sources', 'Sources', '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>']
  ];
  var KIND = { slack: 'Slack', email: 'Email', jira: 'Jira', notes: 'Meeting notes' };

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
  function put(el) { for (var i = 1; i < arguments.length; i++) add(el, arguments[i]); return el; }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function icon(paths) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 24 24');
    var tmp = new DOMParser().parseFromString('<svg xmlns="http://www.w3.org/2000/svg">' + paths + '</svg>', 'image/svg+xml');
    Array.prototype.forEach.call(tmp.documentElement.childNodes, function (n) { s.appendChild(document.importNode(n, true)); });
    return s;
  }
  function toast(m) { var t = $('toast'); t.textContent = m; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(function () { t.hidden = true; }, 2500); }
  function api(path, body) {
    var o = { method: body ? 'POST' : 'GET', headers: { 'X-Session-Token': S.token } };
    if (body) { o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(body); }
    return fetch('/api/' + path, o).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.status); return j; }); });
  }
  function fmt(d) { if (!d) return ''; var x = new Date(d.slice(0, 10) + 'T12:00:00Z'); return x.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }); }
  function initials(n) { return n.split(' ').slice(0, 2).map(function (x) { return x[0]; }).join('').toUpperCase(); }

  function cite(id) {
    var kind = id.slice(0, 2) === 'SL' ? 'slack' : id.slice(0, 2) === 'EM' ? 'email' : id.slice(0, 2) === 'JI' ? 'jira' : 'notes';
    return h('button', { class: 'cite kind-' + kind, type: 'button', title: 'Open source ' + id, onclick: function () { openSource(id); } }, id);
  }
  /* text with [XX-abcdef] tokens -> text + citation chips */
  function rich(text) {
    var out = [], re = /\[((?:SL|EM|JI|MN)-[0-9a-f]{6})\]/g, last = 0, m;
    while ((m = re.exec(text))) { out.push(text.slice(last, m.index)); out.push(cite(m[1])); last = re.lastIndex; }
    out.push(text.slice(last));
    return out;
  }

  // ------------------------------------------------------------------ sidebar
  function renderSide() {
    var ps = clear($('projects'));
    S.projects.forEach(function (p) {
      ps.appendChild(h('button', { class: p.id === S.pid ? 'active' : '', type: 'button', onclick: function () { selectProject(p.id); } },
        h('span', { class: 'rag ' + p.rag, title: p.rag }), h('div', null, h('div', { class: 'pname', text: p.name }), h('div', { class: 'pclient', text: p.client }))));
    });
    var pg = clear($('pages')), w = S.wiki;
    PAGES.forEach(function (x) {
      var n = null;
      if (w) {
        var cnt = { decisions: w.decisions.length, risks: w.risks.length, actions: w.actions.length + w.questions.length, people: w.people.length, glossary: w.glossary.length, sources: w.source_count }[x[0]];
        var nw = x[0] === 'overview' ? w.new_this_week.length : 0;
        n = nw ? h('span', { class: 'new', text: nw + ' new' }) : (cnt !== undefined ? h('span', { class: 'count', text: cnt }) : null);
      }
      pg.appendChild(h('button', { class: x[0] === S.page ? 'active' : '', type: 'button', onclick: function () { go(x[0]); } }, icon(x[2]), x[1], n));
    });
  }
  var projectRequest = 0, sourceRequest = 0;
  function go(page) { closePanel(); S.page = page; renderSide(); renderDoc(); window.scrollTo(0, 0); }
  function selectProject(pid) {
    var request = ++projectRequest;
    S.pid = pid; S.wiki = null; S.sources = null; closePanel(); renderSide(); renderDoc();
    return api('wiki/' + encodeURIComponent(pid)).then(function (w) { if (request !== projectRequest) return; S.wiki = w; renderSide(); renderDoc(); });
  }

  // ------------------------------------------------------------------ pages
  function header(title, sub) {
    var w = S.wiki;
    return [h('div', { class: 'crumbs' }, h('span', { text: w.client }), '›', h('span', { text: w.name })),
      h('h1', { text: title }),
      h('div', { class: 'by' }, h('span', { text: 'Built from ' + w.source_count + ' sources · updated ' + fmt(w.generated_at) }),
        w.by_claude ? h('span', { class: 'tag ai', text: 'Prose by Claude · citations checked' }) : h('span', { class: 'tag', text: 'Built in code' }), sub || null)];
  }
  function renderDoc() {
    var d = clear($('doc')), w = S.wiki; if (!w) return;
    var fn = { overview: pOverview, briefing: pBriefing, ask: pAsk, decisions: pDecisions, risks: pRisks, actions: pActions, people: pPeople, glossary: pGlossary, timeline: pTimeline, sources: pSources }[S.page];
    fn(d, w);
  }
  function stats(w) {
    var st = w.status, bar = h('span'); bar.style.width = st.percent + '%';
    return h('div', { class: 'stats' },
      h('div', { class: 'stat' }, h('div', { class: 'n ' + st.rag, text: st.rag }), h('div', { class: 'l', text: st.reasons.length ? st.reasons.join(' · ') : 'No blockers' })),
      h('div', { class: 'stat' }, h('div', { class: 'n', text: st.percent + '%' }), h('div', { class: 'l', text: st.points_done + ' of ' + st.points_total + ' points done' }), h('div', { class: 'bar' }, bar)),
      h('div', { class: 'stat' }, h('div', { class: 'n', text: st.days_to_go_live === null ? '–' : st.days_to_go_live + 'd' }), h('div', { class: 'l', text: 'to go-live ' + fmt(st.go_live) })),
      h('div', { class: 'stat' }, h('div', { class: 'n', text: st.blocked + ' / ' + st.overdue }), h('div', { class: 'l', text: 'blocked / overdue tickets · ' + st.overdue_actions + ' overdue actions' })));
  }
  function pOverview(d, w) {
    put(d, header(w.client + ': ' + w.name));
    put(d, h('p', { class: 'lede', text: w.overview_summary || w.summary }));
    put(d, stats(w));
    if (w.new_this_week.length) {
      put(d, h('h2', { text: 'New this week' }), h('ul', { class: 'list' }, w.new_this_week.map(function (x) {
        return h('li', null, h('span', { class: 'date', text: fmt(x.when) }), h('div', { class: 'body' }, x.owner ? x.owner + ': ' : '', x.text, ' ', cite(x.source_id)));
      })));
    }
    put(d, h('div', { class: 'grid2' },
      h('div', { class: 'box' }, h('h3', { text: 'Top risks' }), h('ul', { class: 'list' }, w.risks.slice(0, 4).map(function (r) { return h('li', null, h('span', { class: 'tag ' + r.severity, text: r.severity }), h('div', { class: 'body' }, r.text, ' ', cite(r.source_id))); }))),
      h('div', { class: 'box' }, h('h3', { text: 'Latest decisions' }), h('ul', { class: 'list' }, w.decisions.slice(0, 4).map(function (x) { return h('li', null, h('span', { class: 'date', text: fmt(x.when) }), h('div', { class: 'body' }, x.text, ' ', cite(x.source_id))); })))));
    put(d, h('h2', { text: 'Milestones' }), h('ul', { class: 'list' }, w.milestones.slice().sort(function (a, b) { return a.date < b.date ? -1 : 1; }).map(function (m) {
      return h('li', null, h('span', { class: 'date', text: fmt(m.date) }), h('div', { class: 'body' }, m.text, ' ', cite(m.source_id)));
    })));
    put(d, h('h2', { text: 'Team and client' }), h('div', { class: 'people' }, w.people.slice(0, 6).map(personCard)));
    put(d, h('div', { style: null, class: 'by' }, h('button', { class: 'btn', type: 'button', onclick: exportWiki }, 'Export wiki as Markdown')));
  }
  function pBriefing(d, w) {
    var b = w.briefing;
    put(d, header('New PM briefing', h('span', { class: 'tag', text: 'Read this first' })));
    put(d, h('div', { class: 'callout' }, h('span', { class: 'icon', text: '◆' }), h('div', null, h('strong', { text: 'In one line. ' }), b.tldr_ai || b.tldr)));
    put(d, stats(w));
    put(d, h('h2', { text: 'Your first week' }), h('ul', { class: 'list check' }, b.advice.map(function (a, i) {
      var key = w.id + ':' + i, cb = h('input', { type: 'checkbox', checked: !!S.checked[key] });
      cb.addEventListener('change', function () { S.checked[key] = cb.checked; });
      return h('li', null, cb, h('div', { class: 'body' }, a.text, ' ', a.source_ids.map(cite)));
    })));
    put(d, h('h2', { text: 'Who to meet first' }), h('div', { class: 'people' }, b.who_to_meet.map(function (m) {
      var p = w.people.filter(function (x) { return x.name === m.name; })[0] || { name: m.name, side: 'team', org: '' };
      return h('div', { class: 'person ' + p.side }, h('div', { class: 'av', text: initials(p.name) }), h('div', null, h('div', { class: 'n', text: p.name }), h('div', { class: 'r', text: (p.role ? p.role + ', ' : '') + p.org }), h('div', { class: 'r', style: null, text: m.why })));
    })));
    if (b.landmines.length) put(d, h('h2', { text: 'Landmines: what the client has said' }), b.landmines.map(function (l) {
      return h('div', null, h('blockquote', null, l.quote), h('div', { class: 'by' }, l.who + ', ' + fmt(l.when), cite(l.source_id)));
    }));
    put(d, h('div', { class: 'grid2' },
      h('div', { class: 'box' }, h('h3', { text: 'Open questions' }), b.open_questions.length ? h('ul', { class: 'list' }, b.open_questions.map(function (q) { return h('li', null, h('div', { class: 'body' }, q.text, ' ', cite(q.source_id))); })) : h('p', { class: 'muted', text: 'None recorded.' })),
      h('div', { class: 'box' }, h('h3', { text: 'Coming up (30 days)' }), b.upcoming.length ? h('ul', { class: 'list' }, b.upcoming.map(function (u) { return h('li', null, h('span', { class: 'date', text: fmt(u.date) }), h('div', { class: 'body' }, u.text, ' ', cite(u.source_id))); })) : h('p', { class: 'muted', text: 'Nothing dated.' }))));
    put(d, h('h2', { text: 'Recent decisions' }), h('ul', { class: 'list' }, b.recent_decisions.map(function (x) { return h('li', null, h('span', { class: 'date', text: fmt(x.when) }), h('div', { class: 'body' }, x.text, ' ', cite(x.source_id))); })));
  }
  function pAsk(d, w) {
    put(d, header('Ask the brain'));
    var input = h('input', { type: 'text', placeholder: 'Ask anything about ' + w.name + '…', 'aria-label': 'Question' });
    var form = h('form', { class: 'askbox', autocomplete: 'off' }, input, h('button', { type: 'submit' }, 'Ask'));
    var out = h('div');
    form.addEventListener('submit', function (e) { e.preventDefault(); if (input.value.trim()) ask(input.value.trim(), out, input); });
    put(d, form, h('div', { class: 'sugg' }, w.suggested.map(function (q) { return h('button', { type: 'button', onclick: function () { input.value = q; ask(q, out, input); } }, q); })), out);
    (S.history[w.id] || []).forEach(function (r) { out.appendChild(qaBlock(r)); });
    setTimeout(function () { input.focus(); }, 0);
  }
  function ask(q, out, input) {
    var pid = S.pid;
    var pending = h('div', { class: 'qa' }, h('div', { class: 'q', text: q }), h('div', { class: 'a muted', text: 'Searching the sources…' }));
    out.insertBefore(pending, out.firstChild);
    api('ask/' + encodeURIComponent(pid), { question: q }).then(function (r) {
      (S.history[pid] = S.history[pid] || []).unshift(r);
      out.replaceChild(qaBlock(r), pending); if (input) input.value = '';
    }).catch(function (e) { clear(pending).appendChild(h('div', { class: 'a', text: 'Could not answer: ' + e.message })); });
  }
  function qaBlock(r) {
    return h('div', { class: 'qa' }, h('div', { class: 'q', text: r.question }),
      h('div', { class: 'a' }, rich(r.answer)),
      h('div', { class: 'by', style: null }, h('span', { class: 'tag ' + (r.mode === 'claude' ? 'ai' : ''), text: r.mode === 'claude' ? 'Answered by Claude · every quote checked against its source' : 'Keyword search over the sources' })),
      h('div', { class: 'srcs' }, r.citations.map(function (c) {
        var s = c.source || {};
        return h('button', { class: 'src', type: 'button', onclick: function () { openSource(c.source_id, c.quote); } }, cite(c.source_id),
          h('div', null, h('div', { class: 'q2', text: '“' + c.quote + '”' }), h('div', { class: 'm', text: (KIND[s.kind] || '') + ' · ' + (s.title || '') + ' · ' + (s.who || '') + ' · ' + fmt(s.when) })));
      })));
  }
  function pDecisions(d, w) {
    put(d, header('Decisions log'), h('p', { class: 'muted', text: 'Every decision found in meeting notes, Slack and email, newest first. Click a source to see it in context.' }));
    put(d, h('table', null, h('thead', null, h('tr', null, h('th', { text: 'When' }), h('th', { text: 'Decision' }), h('th', { text: 'Where' }), h('th', { text: 'Source' }))),
      h('tbody', null, w.decisions.map(function (x) { return h('tr', null, h('td', { text: fmt(x.when) }), h('td', { text: x.text }), h('td', { class: 'muted', text: x.where }), h('td', null, cite(x.source_id))); }))));
  }
  function pRisks(d, w) {
    put(d, header('Risks'));
    var f = S.riskFilter || 'all';
    put(d, h('div', { class: 'filters' }, ['all', 'high', 'blocked', 'client concern', 'noted', 'overdue'].map(function (k) {
      return h('button', { class: f === k ? 'active' : '', type: 'button', onclick: function () { S.riskFilter = k; renderDoc(); } }, k);
    })));
    var rows = w.risks.filter(function (r) { return f === 'all' || r.severity === f || r.kind === f; });
    put(d, h('table', null, h('thead', null, h('tr', null, h('th', { text: 'Severity' }), h('th', { text: 'Risk' }), h('th', { text: 'Type' }), h('th', { text: 'Raised' }), h('th', { text: 'Source' }))),
      h('tbody', null, rows.map(function (r) { return h('tr', null, h('td', null, h('span', { class: 'tag ' + r.severity, text: r.severity })), h('td', { text: r.text }), h('td', { class: 'muted', text: r.kind }), h('td', { text: fmt(r.when) }), h('td', null, cite(r.source_id))); }))));
    if (w.flagged.length) put(d, h('div', { class: 'callout warn' }, h('span', { class: 'icon', text: '!' }), h('div', null, 'Prompt-injection guard: ' + w.flagged.length + ' source(s) contained instructions aimed at an AI. They are shown in Sources but left out of the wiki and answers. ', w.flagged.map(function (f) { return cite(f.source_id); }))));
  }
  function pActions(d, w) {
    put(d, header('Actions & open questions'));
    put(d, h('h2', { text: 'Actions from meetings' }), h('table', null, h('thead', null, h('tr', null, h('th', { text: 'Owner' }), h('th', { text: 'Action' }), h('th', { text: 'Due' }), h('th', { text: 'Source' }))),
      h('tbody', null, w.actions.map(function (a) { return h('tr', null, h('td', { text: a.owner || '-' }), h('td', { text: a.text }), h('td', null, a.due ? h('span', { class: 'tag ' + (a.overdue ? 'high' : ''), text: fmt(a.due) + (a.overdue ? ' · overdue' : '') }) : '-'), h('td', null, cite(a.source_id))); }))));
    put(d, h('h2', { text: 'Open questions' }), h('ul', { class: 'list' }, w.questions.map(function (q) { return h('li', null, h('span', { class: 'date', text: fmt(q.when) }), h('div', { class: 'body' }, q.text, ' ', cite(q.source_id))); })));
  }
  function personCard(p) {
    return h('div', { class: 'person ' + p.side }, h('div', { class: 'av', text: initials(p.name) }),
      h('div', null, h('div', { class: 'n', text: p.name }), h('div', { class: 'r', text: (p.role ? p.role + ', ' : '') + p.org }),
        h('div', { class: 'r', text: p.mentions + ' mention(s) · last seen ' + fmt(p.last_seen) }), h('div', null, p.sources.slice(-3).map(cite))));
  }
  function pPeople(d, w) {
    put(d, header('People'));
    put(d, h('h2', { text: 'Client' }), h('div', { class: 'people' }, w.people.filter(function (p) { return p.side === 'client'; }).map(personCard)));
    put(d, h('h2', { text: 'Our team' }), h('div', { class: 'people' }, w.people.filter(function (p) { return p.side !== 'client'; }).map(personCard)));
  }
  function pGlossary(d, w) {
    put(d, header('Glossary'), h('p', { class: 'muted', text: 'Terms defined in meeting notes, and acronyms spelled out anywhere in the sources.' }));
    put(d, h('dl', { class: 'gloss' }, w.glossary.map(function (g) { return [h('dt', { text: g.term }), h('dd', null, g.definition, ' ', cite(g.source_id))]; })));
  }
  function pTimeline(d, w) {
    put(d, header('Timeline'));
    put(d, h('div', { class: 'tl' }, w.timeline.map(function (e) {
      return h('div', { class: 'ev ' + e.kind + (e.future ? ' future' : '') }, h('div', null, h('span', { class: 'when', text: fmt(e.date) }), h('span', { class: 'k', text: e.future ? e.kind + ' · upcoming' : e.kind })),
        h('div', { class: 'what' }, e.text, ' ', e.source_id ? cite(e.source_id) : null));
    })));
  }
  function pSources(d, w) {
    put(d, header('Sources'));
    var f = S.srcFilter;
    put(d, h('div', { class: 'filters' }, [['', 'All'], ['notes', 'Meeting notes'], ['slack', 'Slack'], ['email', 'Email'], ['jira', 'Jira']].map(function (k) {
      return h('button', { class: f === k[0] ? 'active' : '', type: 'button', onclick: function () { S.srcFilter = k[0]; renderDoc(); } }, k[1]);
    })));
    var tb = h('tbody');
    put(d, h('table', null, h('thead', null, h('tr', null, h('th', { text: 'Id' }), h('th', { text: 'Type' }), h('th', { text: 'Title' }), h('th', { text: 'Who' }), h('th', { text: 'When' }))), tb));
    api('sources/' + encodeURIComponent(S.pid) + (f ? '?kind=' + f : '')).then(function (r) {
      r.sources.forEach(function (s) {
        tb.appendChild(h('tr', { class: 'clickable', onclick: function () { openSource(s.id); } }, h('td', null, cite(s.id)), h('td', { text: KIND[s.kind] }),
          h('td', null, s.title, s.flagged ? h('span', { class: 'tag high', text: 'injection flagged' }) : null, h('div', { class: 'muted', text: s.text.slice(0, 120) })), h('td', { text: s.who }), h('td', { text: fmt(s.when) })));
      });
    });
  }

  // ------------------------------------------------------------------ source panel
  function closePanel() { sourceRequest++; $('panel').hidden = true; }
  function openSource(id, quote) {
    var request = ++sourceRequest, pid = S.pid;
    api('source/' + encodeURIComponent(S.pid) + '/' + encodeURIComponent(id)).then(function (s) {
      if (request !== sourceRequest || pid !== S.pid) return;
      var p = clear($('panel-inner'));
      $('panel').hidden = false;
      var pre = h('pre');
      var text = s.text, q = quote || '';
      var i = q ? text.toLowerCase().indexOf(q.toLowerCase().replace(/[.”“]+$/, '')) : -1;
      if (i >= 0) { var L = q.replace(/[.”“]+$/, '').length; put(pre, text.slice(0, i), h('mark', { text: text.slice(i, i + L) }), text.slice(i + L)); }
      else pre.textContent = text;
      put(p, h('button', { class: 'close', type: 'button', onclick: closePanel, 'aria-label': 'Close' }, '×'),
        h('div', { class: 'kind', text: s.kind_label + ' · ' + s.id }), h('h2', { text: s.title }),
        h('div', { class: 'meta', text: (s.who ? s.who + ' · ' : '') + fmt(s.when) + (s.meta && s.meta.status ? ' · ' + s.meta.status : '') }),
        s.flagged && s.flagged.length ? h('div', { class: 'warn', text: 'This source contains text aimed at an AI (' + s.flagged.join('; ') + '). It is treated as data and kept out of the wiki.' }) : null,
        pre, /^https?:\/\//.test(s.url || '') ? h('p', null, h('a', { href: s.url, target: '_blank', rel: 'noopener noreferrer', class: 'btn' }, 'Open in ' + s.kind_label)) : null);
      setTimeout(function () { var mk = pre.querySelector('mark'); if (mk) mk.scrollIntoView({ block: 'center' }); }, 0);
    }).catch(function (e) { toast(e.message); });
  }
  function exportWiki() { api('export/' + encodeURIComponent(S.pid), {}).then(function (r) { window.open(r.url, '_blank', 'noopener'); toast('Wiki exported as Markdown'); }); }

  // ------------------------------------------------------------------ boot
  function boot() {
    var m = /#t=([A-Za-z0-9_\-]+)/.exec(location.hash);
    var deep = { pr: (/[#&]p=([a-z0-9\-]+)/.exec(location.hash) || [])[1], page: (/[#&]page=([a-z]+)/.exec(location.hash) || [])[1], q: (/[#&]q=([^&]+)/.exec(location.hash) || [])[1] };
    if (m) { S.token = m[1]; try { sessionStorage.setItem(TOKEN_KEY, S.token); } catch (e) { } history.replaceState(null, '', location.pathname); }
    else { try { S.token = sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { } }
    if (!S.token) { $('doc').textContent = 'Open Project Brain with the link printed in the terminal (it contains the session key).'; return; }
    document.addEventListener('keydown', function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); go('ask'); }
      if (e.key === 'Escape') closePanel();
    });
    $('ask-open').addEventListener('click', function () { go('ask'); });
    Promise.all([api('status'), api('projects')]).then(function (r) {
      S.status = r[0]; S.projects = r[1].projects;
      $('brand-sub').textContent = S.status.demo ? 'Brightwork Studio (demo)' : 'living project wiki';
      $('mode').textContent = S.status.ai === 'live' ? 'Claude: live' : S.status.ai === 'saved' ? 'Claude: saved demo answers' : 'Claude: off (built in code)';
      if (deep.page) S.page = deep.page;
      return selectProject(deep.pr && S.projects.some(function (p) { return p.id === deep.pr; }) ? deep.pr : (S.projects[0] || {}).id);
    }).then(function () {
      if (deep.q && S.page === 'ask') { var q = decodeURIComponent(deep.q); var out = document.querySelector('.doc > div:last-child'); ask(q, out, document.querySelector('.askbox input')); }
    }).catch(function (e) { $('doc').textContent = 'Could not load: ' + e.message; });
  }
  boot();
})();
