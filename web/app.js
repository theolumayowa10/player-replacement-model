import { makeEngine } from './engine.js';

const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);

const D = await fetch('data.json').then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
  .catch(() => { $('count').textContent = 'The player data did not load. Reload the page to try again.'; throw new Error('no data'); });
const E = makeEngine(D);

const GROUPS = {
  Attacking: ['npxg', 'npxg_per_shot', 'shots', 'box_shot_share', 'xa', 'key_passes'],
  'On the ball': ['touches', 'passes', 'pass_accuracy', 'final_third_passes', 'opp_half_share', 'long_ball_share', 'xg_buildup', 'crosses'],
  Carrying: ['dribbles', 'dribble_success', 'fouled', 'dispossessed'],
  Defending: ['tackles', 'interceptions', 'recoveries', 'high_regains', 'clearances', 'ground_duels_won', 'aerials_won', 'aerial_success', 'dribbled_past', 'fouls'],
};
const EXAMPLES = ['Replacement for Bukayo Saka under €60m', 'Ball-playing centre-back, left-footed, 24 or under', 'Striker like Haaland outside the Premier League'];

// --- state ------------------------------------------------------------------------------------
const blank = () => ({ role: null, leagues: [], min_age: null, max_age: null, max_value_m: null, min_height_cm: null, foot: null,
  contract_until: null, like_player: null, exclude_clubs: [], min_minutes: D.min_minutes, priorities: {}, limit: 8 });
let brief = { ...blank(), role: 'AM', max_age: 23, max_value_m: 40, priorities: { dribbles: 3, xa: 2 } };
let open = null, result = null;

// --- filters ----------------------------------------------------------------------------------
$('f-role').innerHTML = '<option value="">Any outfield role</option>' + Object.entries(D.roles).map(([k, v]) => `<option value="${k}">${v}</option>`).join('');
$('f-league').innerHTML = '<option value="">All five leagues</option><option value="*" hidden>Several</option>' + D.leagues.map(l => `<option>${l}</option>`).join('');
$('f-add').innerHTML = '<option value="">Add a quality</option>' + Object.entries(GROUPS).map(([g, ks]) =>
  `<optgroup label="${g}">${ks.map(k => `<option value="${k}">${esc(name(k))}</option>`).join('')}</optgroup>`).join('');
function name(k) { const m = E.M[k]; const l = m.label.replace(' per 90', ''); return m.higher ? l : `Fewer: ${l[0].toLowerCase()}${l.slice(1)}`; }

function fill() {
  $('f-role').value = brief.role || '';
  $('f-league').value = !brief.leagues.length ? '' : brief.leagues.length === 1 ? brief.leagues[0] : '*';
  for (const [id, k] of [['f-amin', 'min_age'], ['f-amax', 'max_age'], ['f-val', 'max_value_m'], ['f-con', 'contract_until'], ['f-ht', 'min_height_cm']]) $(id).value = brief[k] ?? '';
  $('f-foot').value = brief.foot || '';
  $('f-like').value = brief.like_player != null ? E.byId.get(brief.like_player).name : '';
  $('pris').innerHTML = Object.entries(brief.priorities).map(([k, w]) => `<div class="pri"><span>${esc(name(k))}</span>
    <select data-w="${k}" aria-label="Importance of ${esc(name(k))}">${[[1, 'Useful'], [2, 'Important'], [3, 'Vital']].map(([v, t]) => `<option value="${v}"${v === w ? ' selected' : ''}>${t}</option>`).join('')}</select>
    <button type="button" data-x="${k}" aria-label="Remove ${esc(name(k))}">×</button></div>`).join('');
}
const num = id => $(id).value === '' ? null : Number($(id).value);
$('filters').addEventListener('submit', e => e.preventDefault());
$('filters').addEventListener('change', e => {
  const t = e.target;
  if (t.id === 'f-add') { if (t.value) brief.priorities[t.value] = 2; t.value = ''; }
  else if (t.dataset.w) brief.priorities[t.dataset.w] = Number(t.value);
  else if (t.id === 'f-like') { if (!t.value.trim()) brief.like_player = null; else return; }
  else {
    brief.role = $('f-role').value || null;
    if ($('f-league').value !== '*') brief.leagues = $('f-league').value ? [$('f-league').value] : [];
    Object.assign(brief, { min_age: num('f-amin'), max_age: num('f-amax'), max_value_m: num('f-val'), contract_until: num('f-con'), min_height_cm: num('f-ht'), foot: $('f-foot').value || null });
  }
  run();
});
$('pris').addEventListener('click', e => { const k = e.target.dataset.x; if (k) { delete brief.priorities[k]; run(); } });
$('reset').addEventListener('click', () => { brief = blank(); $('report').hidden = true; run(); });
$('f-like').addEventListener('input', () => {
  const hits = E.find($('f-like').value);
  $('like-list').hidden = !hits.length;
  $('like-list').innerHTML = hits.map(h => `<li><button type="button" data-id="${h.id}">${esc(h.name)} <small class="note">${esc(h.clubs)}</small></button></li>`).join('');
});
$('like-list').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { $('like-list').hidden = true; setLike(Number(b.dataset.id)); } });
document.addEventListener('click', e => { if (!e.target.closest('.sug')) $('like-list').hidden = true; });
document.addEventListener('keydown', e => { if (e.key === 'Escape') $('like-list').hidden = true; });
function setLike(id) { brief = { ...blank(), like_player: id, role: E.byId.get(id).role }; $('report').hidden = true; run(); $('count').scrollIntoView({ block: 'center' }); }

// --- results ----------------------------------------------------------------------------------
function run() {
  result = E.search(brief);
  brief.role ||= result.role;
  open = null;
  fill(); draw(); list();
}
const bar = p => `<span class="bar"><i class="${p < 34 ? 'lo' : ''}" style="width:${Math.max(2, p)}%"></i></span>`;
const facts = c => [c.clubs, c.league, c.age, c.value_m != null ? `€${c.value_m}m` : 'value unknown'].join(', ');

function list() {
  const n = result.matching;
  $('count').textContent = n ? `${n.toLocaleString('en-GB')} ${n === 1 ? 'player fits' : 'players fit'}` + (n > result.results.length ? `, best ${result.results.length} shown` : '') : 'Nobody fits all of that';
  $('steps').innerHTML = result.steps.map(s => `<span>${esc(s.filter)}: <b>${s.left}</b>${s.dropped_unknown ? ` (${s.dropped_unknown} left out, not known)` : ''}</span>`).join('')
    + (result.used_default_priorities ? '<span>Ranked on typical qualities for the role</span>' : '')
    + (!n ? '<span>Loosen a filter to see players.</span>' : '');
  $('list').innerHTML = result.results.map(r => `<button class="pl" data-id="${r.id}" aria-expanded="${open === r.id}">
    <span class="sc" title="Fit score out of 100">${Math.round(r.score)}</span>
    <span><span class="nm">${esc(r.name)}</span><small>${esc(facts(r))}</small></span>
    <span class="mini">${(r.similarity != null ? `<span>Style match ${r.similarity}%${bar(r.similarity)}</span>` : '')
      + Object.entries(r.stats).sort((a, b) => (result.weights[b[0]] || 0) - (result.weights[a[0]] || 0)).slice(0, r.similarity != null ? 1 : 2)
        .map(([k, s]) => `<span>${esc(name(k))}${bar(s.pct)}</span>`).join('')}</span></button>${open === r.id ? detail(r.id) : ''}`).join('');
}
$('list').addEventListener('click', e => {
  const s = e.target.closest('[data-like]');
  if (s) return setLike(Number(s.dataset.like));
  const b = e.target.closest('.pl');
  if (b) { const id = Number(b.dataset.id); open = open === id ? null : id; list(); draw(); $('list').querySelector(`.pl[data-id="${id}"]`).focus({ preventScroll: true }); }
});

function detail(id) {
  const p = E.profile(id), raw = E.byId.get(id);
  const more = [D.roles[p.role] + (p.role_source === 'inferred' ? ' (role inferred from his statistics)' : ''), `${p.minutes.toLocaleString('en-GB')} minutes`,
    p.height_cm && `${p.height_cm} cm`, p.foot && `${p.foot.toLowerCase()}-footed`, p.contract_end && `contract to ${p.contract_end}`].filter(Boolean).join(', ');
  const groups = Object.entries(GROUPS).map(([g, ks]) => `<div><h4>${g}</h4>${ks.filter(k => p.stats[k]).map(k => {
    const s = p.stats[k]; return `<div class="st"><span>${esc(E.M[k].label)}</span><b>${E.fmt(k, s.value)}</b>${bar(s.pct)}</div>`; }).join('')}</div>`).join('');
  const proj = D.targets.map(k => {
    const [m, lo, hi] = p.stats[k].next, v = p.stats[k].value, top = Math.max(hi, v) * 1.12 || 1, x = n => (n / top * 100).toFixed(1);
    return `<div class="pj"><span>${esc(E.M[k].label)}</span><b>${E.fmt(k, m)}</b><span class="rng" title="Likely ${E.fmt(k, lo)} to ${E.fmt(k, hi)}, last season ${E.fmt(k, v)}"><i style="left:${x(lo)}%;width:${x(hi - lo)}%"></i><b style="left:${x(m)}%"></b><u style="left:${x(v)}%"></u></span></div>`;
  }).join('');
  const sims = D.players.filter(o => o !== raw).map(o => [E.similarity(raw, o), o]).sort((a, b) => b[0] - a[0]).slice(0, 6)
    .map(([s, o]) => `<span class="note">${esc(o.name)}, ${esc(o.clubs)} ${Math.round(s)}%</span>`).join('');
  return `<div class="det"><p>${esc(more)}.</p>
    <p class="note" style="margin-top:4px">Bars show the percentile among ${esc(D.roles[p.role].toLowerCase())}s, where fuller is always better. For eight statistics the percentile uses next season's projection.</p>
    <div class="groups">${groups}</div>
    <h4 style="margin:16px 0 4px;font-size:16px">Projection for the season after 2025/26</h4>
    <p class="note" style="margin-bottom:8px">Line: projection. Shaded: range that held for about 80% of players in testing. Ring: 2025/26 value.</p>${proj}
    <h4 style="margin:16px 0 0;font-size:16px">Closest in style</h4><div class="sims">${sims}<button type="button" data-like="${id}">Find more like ${esc(p.name)}</button></div></div>`;
}

// --- style map --------------------------------------------------------------------------------
const cv = $('map'), tint = { CB: '#7fb8ff', FB: '#7fe0d0', CM: '#ffffff', AM: '#ff9f80', ST: '#ff6f8f' };
function draw() {
  const w = cv.clientWidth, h = cv.clientHeight, r = devicePixelRatio || 1;
  if (!w || !h) return;
  cv.width = w * r; cv.height = h * r;
  const c = cv.getContext('2d'); c.scale(r, r);
  const X = p => 18 + p.xy[0] * (w - 36), Y = p => 18 + p.xy[1] * (h - 66);
  c.globalAlpha = .5;
  for (const p of D.players) { c.fillStyle = tint[p.role]; c.beginPath(); c.arc(X(p), Y(p), 2, 0, 7); c.fill(); }
  c.globalAlpha = 1; c.textAlign = 'center';
  for (const [role, label] of [['CB', 'Centre-backs'], ['FB', 'Full-backs'], ['CM', 'Midfielders'], ['AM', 'Wingers and creators'], ['ST', 'Strikers']]) {
    const g = D.players.filter(p => p.role === role), med = f => g.map(f).sort((a, b) => a - b)[g.length >> 1];
    c.font = '700 17px "Barlow Condensed",sans-serif'; c.lineWidth = 4; c.strokeStyle = '#07291ecc'; c.fillStyle = tint[role];
    const x = Math.min(w - 60, Math.max(60, med(X))), y = Math.max(20, g.map(Y).sort((a, b) => a - b)[Math.floor(g.length * .06)]); c.strokeText(label, x, y); c.fillText(label, x, y);
  }
  const hits = (result?.results || []).map(q => E.byId.get(q.id)), used = [];
  if (brief.like_player != null) hits.unshift(E.byId.get(brief.like_player));
  c.font = '600 13px Barlow,sans-serif';
  hits.forEach((p, i) => {
    const x = X(p), y = Y(p), like = p.id === brief.like_player;
    c.fillStyle = like ? '#fff' : '#ffd23f'; c.strokeStyle = '#07291e'; c.lineWidth = 2;
    c.beginPath(); c.arc(x, y, p.id === open || like ? 8 : 5.5, 0, 7); c.fill(); c.stroke();
    const label = p.name.split(' ').slice(-1)[0], tw = c.measureText(label).width, lx = Math.min(w - tw / 2 - 6, Math.max(tw / 2 + 6, x));
    for (const ly of [y - 11, y + 20]) {
      const box = [lx - tw / 2, ly - 12, lx + tw / 2, ly + 3];
      if (used.some(u => box[0] < u[2] && box[2] > u[0] && box[1] < u[3] && box[3] > u[1])) continue;
      used.push(box); c.lineWidth = 4; c.strokeStyle = '#07291e'; c.strokeText(label, lx, ly); c.fillText(label, lx, ly); break;
    }
  });
}
const mapSize = new ResizeObserver(draw); mapSize.observe(cv);
document.fonts?.ready.then(draw);

// --- evidence ---------------------------------------------------------------------------------
{
  const R = D.results, S = R.similarity, F = R.forward, pc = x => Math.round(x * 100) + '%', B = R.ai.briefs, G = R.ai.grounding;
  const cmp = rows => `<div class="cmp">${rows.map(([l, v, t, me]) => `<span class="${me ? 'me' : ''}">${esc(l)}</span><span class="bar"><i class="${me ? '' : 'dim'}" style="width:${Math.max(1, v)}%"></i></span><b>${t}</b>`).join('')}</div>`;
  const plain = S.all['Euclidean, standardised'], mine = S.all[S.chosen], mv = S.changed_club[S.chosen], mv0 = S.changed_club['Euclidean, standardised'];
  const up = Object.entries(F.targets).map(([k, t]) => ({ k, g: t.improvement_on_last_season, sure: t.improvement_ci[0] > 0 }));
  const maxG = Math.max(...up.map(u => Math.abs(u.g)));
  $('proof').innerHTML = `
  <div><h3>Style matches hold up a year later</h3><p>Given a player's 2024/25 numbers, how often is the same player among the ten closest of ${S.gallery.toLocaleString('en-GB')} in 2025/26?</p>
  ${cmp([['This model', mine.top10 * 100, pc(mine.top10), 1], ['Standard distance', plain.top10 * 100, pc(plain.top10)], ['Changed club, this model', mv.top10 * 100, pc(mv.top10), 1], ['Changed club, standard', mv0.top10 * 100, pc(mv0.top10)], ['Random guess', 0, '1%']])}
  <p class="note" style="margin-top:10px">${mine.players} players, ${mv.players} of whom changed club. The model was trained without the players it was tested on.</p></div>
  <div><h3>Projections beat last season's numbers, most clearly for xG</h3><p>Error reduction on ${F.players} Premier League players over the first ${F.gameweeks} rounds of 2026/27, which the model never saw.</p>
  ${cmp(up.map(u => [E.M[u.k].label.replace(' per 90', ''), Math.max(0, u.g / maxG * 100), (u.g > 0 ? '−' : '+') + pc(Math.abs(u.g)), u.sure]))}
  <p class="note" style="margin-top:10px">Green bars are clear improvements. Grey ones could be chance. In cross-validation on past seasons all ${Object.keys(R.projection).length} projections were clearly better. The other ${Object.keys(F.not_testable).length} projected statistics could not be tested, because the new season's source lacks a matching figure.</p></div>
  <div><h3>Reports cannot invent a figure</h3><p>Claude writes references, and the page fills in the numbers. A report with a typed number, or a figure Claude never looked up, is sent back.</p>
  ${cmp([['Broken reports rejected', G.broken_reports_rejected / G.broken_reports * 100, `${G.broken_reports_rejected}/${G.broken_reports}`, 1], ['Sound reports accepted', G.valid_reports_accepted / G.valid_reports * 100, `${G.valid_reports_accepted}/${G.valid_reports}`, 1]])}
  <p class="note" style="margin-top:10px">Without Claude, the Python version falls back to a rule-based reader. It understood ${B.held_out.fully_correct} of ${B.held_out.requests} new test requests in full.</p></div>`;
}

// --- Claude -----------------------------------------------------------------------------------
const system = () => `You are a football scout's analyst. Answer the request at the end by searching a database of outfield players from Europe's top five leagues in ${D.season} with the tools, then submit a short report.

How to work
- If the request names a player to resemble or replace, call find_player first to get the id.
- Turn the request into one search_players call. Use filters only for limits the person set. Use priorities for the qualities they want.
- If nothing matches, loosen one limit, search again and say in the summary what you loosened.
- Call get_profile on players you are seriously considering.
- Finish by calling submit_report with three to five picks. If it returns problems, fix them and submit again.

Writing the report
- Never type a figure, in digits or words. Write a reference and the page fills it in: {{id.metric}} for the ${D.season} value, {{id.metric.pct}} for the percentile within the role, {{id.metric.next}} for the projection with its likely range (only where the tool returned "next"), and {{id.name}}, {{id.age}}, {{id.value_m}}, {{id.minutes}}, {{id.contract_end}}, {{id.height_cm}}, {{id.similarity}}.
- Only use figures a tool returned. High percentiles are always good.
- Each pick needs a case (why he fits this request) and a concern (what the numbers leave open). Two or three plain sentences each.
- Values are EA FC 26 estimates, not transfer fees. There is no video, injury, wage or character data.

Roles: ${Object.entries(D.roles).map(([k, v]) => `${k} ${v}`).join('; ')}
Leagues: ${D.leagues.join(', ')}
Metrics: ${D.metrics.map(m => `${m.key} (${m.label})`).join('; ')}`;

function toolsFor(s) {
  const int = { type: 'integer' }, str = { type: 'string' };
  const say = t => { $('ask-note').textContent = t; };
  return [
    { name: 'find_player', description: 'Look up a player by name and get their id.', inputSchema: { type: 'object', properties: { name: str }, required: ['name'] },
      execute: ({ name: n }) => { say(`Looking up ${n}`); const players = E.find(n, 5); players.forEach(p => s.ev.add(p)); return players.length ? { players } : { players, note: `No outfield player like '${n}' with ${D.min_minutes}+ minutes in ${D.season}.` }; } },
    { name: 'search_players', description: 'Search and rank players. Filters are hard limits. Priorities map metric keys to a weight of 1, 2 or 3 and set the ranking.',
      inputSchema: { type: 'object', properties: { role: { type: 'string', enum: Object.keys(D.roles) }, leagues: { type: 'array', items: { type: 'string', enum: D.leagues } }, min_age: int, max_age: int, max_value_m: { type: 'number' }, min_height_cm: int, foot: { type: 'string', enum: ['Left', 'Right'] }, contract_until: int, min_minutes: int, exclude_clubs: { type: 'array', items: str }, like_player: { ...int, description: 'player id to resemble' }, priorities: { type: 'object', additionalProperties: { type: 'integer', minimum: 1, maximum: 3 } } } },
      execute: input => { say('Searching the database'); const b = { ...blank(), ...Object.fromEntries(Object.entries(input).filter(([k, v]) => v != null && k in blank())) }; const r = E.search(b); s.brief = b; r.results.forEach(p => s.ev.add(p)); if (b.like_player != null) s.ev.add(E.profile(b.like_player)); return r; } },
    { name: 'get_profile', description: 'Get every figure held on one player.', inputSchema: { type: 'object', properties: { player_id: int }, required: ['player_id'] },
      execute: ({ player_id }) => { const p = E.profile(player_id); say(`Reading up on ${p.name}`); s.ev.add(p); return p; } },
    { name: 'submit_report', description: 'Submit the finished report. It is checked and returned with problems if any figure is not referenced.',
      inputSchema: { type: 'object', properties: { summary: str, picks: { type: 'array', items: { type: 'object', properties: { player_id: int, case: str, concern: str }, required: ['player_id', 'case', 'concern'] } } }, required: ['summary', 'picks'] },
      execute: r => { say('Checking the figures'); const problems = E.checkReport(r, s.ev); if (problems.length) { s.rejected++; return { accepted: false, problems: problems.slice(0, 12) }; }
        s.report = { summary: E.render(r.summary, s.ev), picks: r.picks.map(p => ({ player_id: p.player_id, name: s.ev.players.get(p.player_id).name, case: E.render(p.case, s.ev), concern: E.render(p.concern, s.ev) })) }; return { accepted: true }; } },
  ];
}
function showReport(rep, by, rejected) {
  $('report').innerHTML = `<h2>Scout report</h2><p style="margin-top:8px">${esc(rep.summary)}</p><ol>${rep.picks.map(p => {
    const c = E.byId.get(p.player_id); return `<li><b>${esc(p.name)}</b> <span class="note">${esc(facts(c))}</span><br>${esc(p.case)} <span class="c">${esc(p.concern)}</span></li>`; }).join('')}</ol>
    <p class="note" style="margin-top:14px">${by}${rejected ? ` ${rejected} ${rejected === 1 ? 'draft was' : 'drafts were'} sent back by the figure check first.` : ''}</p>`;
  $('report').hidden = false;
}
let sample = null, server = false, busy = false;
async function ask(text) {
  if (busy || !text.trim()) return;
  busy = true; $('ask-go').disabled = true; $('ask-note').textContent = 'Reading the request';
  const s = { ev: new E.Evidence(), brief: null, report: null, rejected: 0 };
  let note = '';
  try {
    if (sample) {
      await sample(`${system()}\n\nRequest: ${text}`, { tools: toolsFor(s) });
      if (s.report) showReport(s.report, 'Written by Claude. Figures filled in from the data.', s.rejected);
      else note = s.brief ? 'Claude ran the search but did not finish a report that passed the check. The results are below.' : 'Claude did not produce a search. Try rewording the request.';
    } else {
      const r = await fetch('api/scout', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text }) }).then(x => { if (!x.ok) throw new Error(`The server answered ${x.status}.`); return x.json(); });
      s.brief = r.brief;
      showReport(r.report, r.mode === 'claude' ? 'Written by Claude. Figures filled in from the data.' : `Automatic summary, not written by Claude. ${esc(r.note || '')}`, r.rejected_drafts);
    }
  } catch (e) {
    note = { not_granted: 'Claude was not allowed to run here. The filters still work.', rate_limited: 'Claude is busy. Try again in a minute.' }[e.code] || 'The request failed. The filters still work.';
    if (s.report) { showReport(s.report, 'Written by Claude. Figures filled in from the data.', s.rejected); note = ''; }
  }
  if (s.brief) { brief = { ...blank(), ...s.brief, limit: 8 }; run(); }
  $('ask-note').textContent = note; $('ask-go').disabled = false; busy = false;
}
$('ask-form').addEventListener('submit', e => { e.preventDefault(); if (sample || server) ask($('ask').value); });
$('examples').innerHTML = EXAMPLES.map(x => `<button type="button">${esc(x)}</button>`).join('');
$('examples').addEventListener('click', e => { if (e.target.tagName === 'BUTTON') { $('ask').value = e.target.textContent; ask($('ask').value); } });
function enable(label) { $('ask-go').textContent = label; $('ask-go').hidden = $('examples').hidden = false; $('ask-note').textContent = ''; }

run();
if (window.claude?.use) window.claude.use('sample').then(s => { if (s) { sample = s; enable('Ask Claude'); } });
else fetch('api/health').then(r => r.ok ? r.json() : null).then(h => { if (h?.ok) { server = true; enable(h.claude ? 'Ask Claude' : 'Search'); } }).catch(() => {});
