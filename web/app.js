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

// --- words ------------------------------------------------------------------------------------
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const month = d => `${MONTHS[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`;
const eur = m => m >= 1 ? `€${+m.toFixed(1)}m` : `€${Math.round(m * 1000)}k`;
const left = y => y < 0.95 ? `${Math.max(1, Math.round(y * 12))} months left` : `${y} years left`;
const value = p => p.value_m != null ? [eur(p.value_m), month(p.value_date)] : ['Not listed', ''];
const contract = p => ({
  current: () => [month(p.contract_date), left(p.years_left)],
  free: () => ['Out of contract', `as of ${month(D.contracts_asof)}`],
  ended: () => [month(p.contract_date), 'may have been renewed'],
  unknown: () => ['Not listed', ''],
})[p.contract_state]();
const fee = p => p.fee_m ? [`${eur(p.fee_m[1])} to ${eur(p.fee_m[2])}`, `middle ${eur(p.fee_m[0])}`] : p.contract_state === 'free' ? ['No fee', 'if still a free agent'] : ['Not estimated', ''];
const pair = ([a, b]) => `<b>${esc(a)}</b><small>${esc(b)}</small>`;
function name(k) { const m = E.M[k], l = m.label.replace(' per 90', ''); return m.higher ? l : `Fewer: ${l[0].toLowerCase()}${l.slice(1)}`; }

// --- club and player --------------------------------------------------------------------------
const YEAR = +D.today.slice(0, 4) + 1;
const squad = club => D.players.filter(p => p.clubs.split(' / ').includes(club)).sort((a, b) => (b.value_m || 0) - (a.value_m || 0));
$('w-club').innerHTML = D.leagues.map(l => `<optgroup label="${l}">${Object.keys(D.move.clubs).filter(c => D.move.clubs[c].league === l).sort()
  .map(c => `<option>${esc(c)}</option>`).join('')}</optgroup>`).join('');
let brief = null, open = null, result = null;

function pickClub(club, id) {
  $('w-club').value = club;
  $('w-player').innerHTML = squad(club).map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('');
  if (id) $('w-player').value = id;
  pickPlayer();
}
function pickPlayer() {
  const p = E.byId.get(+$('w-player').value);
  brief = { role: p.role, like_player: p.id, for_club: $('w-club').value, max_value_m: null, max_age: null, min_age: null, leagues: [], foot: null,
    min_height_cm: null, contract_until: null, exclude_clubs: [], min_minutes: D.min_minutes, available: true, priorities: { ...D.defaults[p.role] }, limit: 10 };
  $('gone').innerHTML = [[D.roles[p.role], `${p.age} years old`], value(p), contract(p), p.club_now && p.contract_state !== 'free' ? [p.club_now, 'his club now'] : null]
    .filter(Boolean).map(([a, b], i) => `<div><b>${esc(a)}</b><span>${esc(i === 1 ? `market value, ${b}` : i === 2 ? `contract, ${b}` : b)}</span></div>`).join('');
  $('report').hidden = true;
  run();
}
$('who').addEventListener('change', e => e.target.id === 'w-club' ? pickClub(e.target.value) : pickPlayer());
$('who').addEventListener('submit', e => e.preventDefault());

// --- filters ----------------------------------------------------------------------------------
$('f-league').innerHTML = '<option value="">All five leagues</option>' + D.leagues.map(l => `<option>${l}</option>`).join('');
$('f-con').innerHTML = `<option value="">Any length</option>${[0, 1, 2].map(i => `<option value="${YEAR + i}">Ends by summer ${YEAR + i}</option>`).join('')}`;
$('f-add').innerHTML = '<option value="">Add a quality</option>' + Object.entries(GROUPS).map(([g, ks]) =>
  `<optgroup label="${g}">${ks.map(k => `<option value="${k}">${esc(name(k))}</option>`).join('')}</optgroup>`).join('');
function fill() {
  for (const [id, k] of [['f-amax', 'max_age'], ['f-val', 'max_value_m'], ['f-ht', 'min_height_cm'], ['f-con', 'contract_until'], ['f-foot', 'foot']]) $(id).value = brief[k] ?? '';
  $('f-league').value = brief.leagues[0] || ''; $('f-av').checked = brief.available;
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
  else Object.assign(brief, { leagues: $('f-league').value ? [$('f-league').value] : [], max_age: num('f-amax'), max_value_m: num('f-val'),
    contract_until: num('f-con'), min_height_cm: num('f-ht'), foot: $('f-foot').value || null, available: $('f-av').checked });
  run();
});
$('pris').addEventListener('click', e => { const k = e.target.dataset.x; if (k) { delete brief.priorities[k]; run(); } });
$('reset').addEventListener('click', pickPlayer);

// --- shortlist --------------------------------------------------------------------------------
function run() { result = E.search(brief); open = null; $('report').hidden = true; fill(); draw(); list(); }
const bar = p => `<span class="bar"><i class="${p < 34 ? 'lo' : ''}" style="width:${Math.max(2, p)}%"></i></span>`;

function list() {
  const n = result.matching, who = E.byId.get(brief.like_player).name;
  $('count').textContent = n ? `Replacing ${who} at ${brief.for_club}` : 'Nobody fits all of that';
  $('steps').innerHTML = result.steps.map(s => `<span>${esc(s.filter)}: <b>${s.left}</b>${s.dropped_unknown ? ` (${s.dropped_unknown} left out, not known)` : ''}</span>`).join('')
    + (!n ? '<span>Loosen a filter to see players.</span>' : '');
  $('list').innerHTML = result.results.map(r => `<button class="pl" data-id="${r.id}" aria-expanded="${open === r.id}">
    <span class="sc">${Math.round(r.score)}</span>
    <span><span class="nm">${esc(r.name)}</span><small>${esc(`${r.clubs}, ${r.league}, ${r.age}`)}</small><small>Style ${r.similarity}, output ${r.output}</small></span>
    <span>${pair(value(r))}</span><span>${pair(contract(r))}</span><span>${pair(fee(r))}</span></button>${open === r.id ? detail(r.id) : ''}`).join('');
}
$('list').addEventListener('click', e => {
  const b = e.target.closest('.pl');
  if (b) { const id = Number(b.dataset.id); open = open === id ? null : id; list(); draw(); $('list').querySelector(`.pl[data-id="${id}"]`).focus({ preventScroll: true }); }
});
$('foot').textContent = `Fit is the average of style match and output, each out of 100. Output is his percentile in the role at the new club, on the qualities chosen. Contract time is counted from ${+D.today.slice(8)} ${month(D.today)}. The likely fee is an estimate from past sales, with an 80% range.`;

function money(p) {
  const [mid] = p.fee_m || [], k = D.results.contracts.years_exponent;
  if (p.contract_state === 'free') return `He was out of contract in ${month(D.contracts_asof)}, so there would be no fee. He may have signed for someone since.`;
  if (!mid) return 'There is no fee estimate, because his value or contract end date is not listed.';
  const at = y => mid * (y / Math.min(4.5, Math.max(.25, p.years_left))) ** k;
  return p.years_left < 3 ? `With ${left(p.years_left).replace(' left', '')} left, players of his value and age have sold for around ${eur(mid)}. With four years left it would be about ${eur(Math.round(at(4)))}. A new contract would usually raise his price.`
    : `He has a long contract, so his club has no need to sell. If he ran it down to one year, a fee of around ${eur(mid)} would drop to about ${eur(Math.round(at(1)))}.`;
}
function detail(id) {
  const p = E.profile(id, brief.for_club), old = E.profile(brief.like_player, brief.for_club);
  const more = [`${p.minutes.toLocaleString('en-GB')} minutes`, p.height_cm && `${p.height_cm} cm`, p.foot && `${p.foot.toLowerCase()}-footed`,
    p.role_source === 'inferred' && 'role inferred from his statistics', p.club_now && p.contract_state !== 'free' && `now at ${p.club_now}`].filter(Boolean).join(', ');
  const vs = D.targets.map(k => {
    const [m, lo, hi] = p.stats[k].next, v = old.stats[k].next[0], top = Math.max(hi, v) * 1.08 || 1, x = n => (n / top * 100).toFixed(1);
    return `<div><span>${esc(E.M[k].label)}</span><span class="rng" title="Likely ${E.fmt(k, lo)} to ${E.fmt(k, hi)}"><i style="left:${x(lo)}%;width:${x(hi - lo)}%"></i><b style="left:${x(m)}%"></b><u style="left:${x(v)}%"></u></span><b>${E.fmt(k, m)}</b><span class="r">${E.fmt(k, v)}</span></div>`;
  }).join('');
  const groups = Object.entries(GROUPS).map(([g, ks]) => `<div><h4>${g}</h4>${ks.filter(k => p.stats[k]).map(k => {
    const s = p.stats[k]; return `<div class="st"><span>${esc(E.M[k].label)}</span><b>${E.fmt(k, s.value)}</b>${bar(s.pct)}</div>`; }).join('')}</div>`).join('');
  return `<div class="det"><div class="money"><div><h4>Price and contract</h4><p>${esc(money(p))}</p></div><div><h4>About him</h4><p>${esc(more)}.</p></div></div>
    <h4>What he should produce at ${esc(brief.for_club)}</h4>
    <p class="note">Line: his projection, adjusted for the club and league. Shaded: likely range, which held for about 80% of players who moved. Ring: ${esc(old.name)}.</p>
    <div class="vs"><div><span></span><span class="rngh"></span><b>Him</b><span class="r">Leaving</span></div>${vs}</div>
    <h4 style="margin-top:22px">His 2025/26 season</h4><p class="note">Bars show the percentile among ${esc(D.roles[p.role].toLowerCase())}s, where fuller is always better.</p>
    <div class="groups">${groups}</div></div>`;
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
  const used = []; // boxes already holding text
  c.globalAlpha = 1; c.textAlign = 'center';
  for (const [role, label] of [['CB', 'Centre-backs'], ['FB', 'Full-backs'], ['CM', 'Midfielders'], ['AM', 'Wingers and creators'], ['ST', 'Strikers']]) {
    const g = D.players.filter(p => p.role === role), med = f => g.map(f).sort((a, b) => a - b)[g.length >> 1];
    c.font = '700 17px "Barlow Condensed",sans-serif'; c.lineWidth = 4; c.strokeStyle = '#07291ecc'; c.fillStyle = tint[role];
    const x = Math.min(w - 60, Math.max(60, med(X))), y = Math.max(20, g.map(Y).sort((a, b) => a - b)[Math.floor(g.length * .06)]); c.strokeText(label, x, y); c.fillText(label, x, y);
    const half = c.measureText(label).width / 2; used.push([x - half, y - 14, x + half, y + 4]);
  }
  const hits = (result?.results || []).map(q => E.byId.get(q.id));
  if (brief?.like_player != null) hits.unshift(E.byId.get(brief.like_player));
  c.font = '600 13px Barlow,sans-serif';
  hits.forEach((p, i) => {
    const x = X(p), y = Y(p), like = p.id === brief?.like_player;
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
  const R = D.results, S = R.similarity, T = R.transfers, K = R.contracts, F = K.fees, X = K.extensions, W = R.forward;
  const pc = x => Math.round(Math.abs(x) * 100) + '%', sign = x => (x < 0 ? '−' : '+') + pc(x);
  const cmp = rows => `<div class="cmp">${rows.map(([l, v, t, me]) => `<span class="${me ? 'me' : ''}">${esc(l)}</span><span class="bar"><i class="${me ? '' : 'dim'}" style="width:${Math.max(1, v)}%"></i></span><b>${t}</b>`).join('')}</div>`;
  const mv = S.changed_club[S.chosen], mv0 = S.changed_club['Euclidean, standardised'], O = T.overall, best = O[T.used];
  const lg = D.leagues.map(l => [l, T.league_shift.xa[l]]), lim = Math.max(...lg.flatMap(([, s]) => s.ci.map(Math.abs))) * 1.05, at = v => (v + lim) / lim / 2 * 100;
  $('proof').innerHTML = `
  <div><h3>Checked on ${T.moves} real transfers</h3><p>Players who changed club between 2024/25 and 2025/26. How much closer than assuming each one repeats last season's numbers?</p>
  ${cmp([['Projection only', O.Projection.improvement / .2 * 100, pc(O.Projection.improvement)], ['Adding club style', O['Projection + club style'].improvement / .2 * 100, pc(O['Projection + club style'].improvement)], ['Adding club and league', best.improvement / .2 * 100, pc(best.improvement), 1]])}
  <p class="note" style="margin-top:10px">Average cut in error over eight statistics, likely between ${pc(best.improvement_ci[0])} and ${pc(best.improvement_ci[1])}. Each player was left out of the model that predicted him. The league step on its own is not a certain gain.</p></div>
  <div><h3>A short contract cuts the fee</h3><p>${F.sales} sales from big five clubs, 2014 to 2022. Fee compared with a player of the same value and age who had over three years left.</p>
  ${cmp(F.bands.slice(0, 3).map(b => [b.band + ' left', -b.effect * 100, sign(b.effect), b.ci[1] < 0]))}
  <p class="note" style="margin-top:10px">Green bars are clear effects, the grey one could be chance. On ${F.test.test_sales} later sales, knowing the contract cut the error by ${pc(F.test.gain)}, and the 80% range held for ${pc(F.test.range_coverage)}.</p></div>
  <div><h3>Does a new contract raise market value?</h3><p>Value growth of ${X.extended.toLocaleString('en-GB')} players who signed an extension, against similar players who did not.</p>
  ${cmp([['Year before signing', X.before.effect * 200, sign(X.before.effect)], ['Year of signing', X.during.effect * 200, sign(X.during.effect)], ['Year after', X.after.effect * 200, sign(X.after.effect), 1]])}
  <p class="note" style="margin-top:10px">Clubs extend players who are already improving, so most of the rise is not caused by the contract. The year after is the fairest reading, and even that may include form.</p></div>
  <div><h3>Style matches survive a move</h3><p>Given a player's numbers at his old club, how often is he among the ten closest of ${S.gallery.toLocaleString('en-GB')} at his new one?</p>
  ${cmp([['This model', mv.top10 * 100, pc(mv.top10), 1], ['Standard distance', mv0.top10 * 100, pc(mv0.top10)], ['Random guess', 0, '1%']])}
  <p class="note" style="margin-top:10px">${mv.players} players who changed club, none of whom the model was trained on.</p></div>
  <div><h3>Leagues differ, but not by much for certain</h3><p>Change in expected assists when joining each league, compared with the average of the five.</p>
  <div class="ci" style="--z:50%">${lg.map(([l, s]) => { const sure = s.ci[0] > 0 || s.ci[1] < 0; return `<span>${l}</span><span class="ax ${sure ? 'sure' : ''}" title="Likely ${sign(s.ci[0])} to ${sign(s.ci[1])}"><i style="left:${at(s.ci[0])}%;width:${at(s.ci[1]) - at(s.ci[0])}%"></i><b style="left:${at(s.shift)}%"></b></span><span>${sign(s.ci[0])} to ${sign(s.ci[1])}</span>`; }).join('')}</div>
  <p class="note" style="margin-top:10px">Lines are 95% ranges from ${T.moves_between_leagues} moves between leagues. Only the green ones clearly differ from average.</p></div>
  <div><h3>This season so far</h3><p>${W.players} Premier League players over the first ${W.gameweeks} rounds of 2026/27, which the model never saw. Error cut against repeating last season.</p>
  ${(() => { const up = Object.entries(W.targets).map(([k, t]) => [name(k), t.improvement_on_last_season, t.improvement_ci[0] > 0]), max = Math.max(...up.map(u => Math.abs(u[1])));
    return cmp(up.map(([l, g, sure]) => [l, Math.max(0, g / max * 100), g >= 0 ? pc(g) : `${pc(g)} worse`, sure])); })()}
  <p class="note" style="margin-top:10px">Only the green bar is a clear improvement so far.</p></div>`;
}

// --- Claude write-up, optional ------------------------------------------------------------------
const prompt = () => `You are a football recruitment analyst. A statistical model has ranked replacements for ${E.byId.get(brief.like_player).name} at ${brief.for_club}. Write up its top three to five, in its order, then submit the report with submit_report. Call get_profile first for each player you write about. If submit_report returns problems, fix them and submit again.

- Never type a figure, in digits or words. Write a reference and the page fills it in: {{id.metric}} for the ${D.season} value, {{id.metric.pct}} for the percentile within the role, {{id.metric.next}} for the projection at ${brief.for_club} with its likely range (only where the tool returned "next"), and {{id.name}}, {{id.age}}, {{id.value_m}}, {{id.minutes}}, {{id.contract_end}}, {{id.height_cm}}, {{id.similarity}}.
- Each pick needs a case (why he fits) and a concern (what the numbers leave open). Two or three plain sentences each.
- value_m is Transfermarkt's estimate, not a fee. contract_end is the year his contract runs out. There is no video, injury, wage or character data.

Metrics: ${D.metrics.map(m => `${m.key} (${m.label})`).join('; ')}
Settings: ${JSON.stringify(brief)}
Shortlist: ${JSON.stringify(result.results)}`;

function toolsFor(s) {
  const int = { type: 'integer' }, str = { type: 'string' }, say = t => { $('write-note').textContent = t; };
  return [
    { name: 'get_profile', description: 'Get every figure held on one player, projected at the new club.', inputSchema: { type: 'object', properties: { player_id: int }, required: ['player_id'] },
      execute: ({ player_id }) => { const p = E.profile(player_id, s.brief.for_club); say(`Reading up on ${p.name}`); s.ev.add(p); return p; } },
    { name: 'submit_report', description: 'Submit the finished report. It is checked and returned with problems if any figure is not referenced.',
      inputSchema: { type: 'object', properties: { summary: str, picks: { type: 'array', items: { type: 'object', properties: { player_id: int, case: str, concern: str }, required: ['player_id', 'case', 'concern'] } } }, required: ['summary', 'picks'] },
      execute: r => { say('Checking the figures'); const problems = E.checkReport(r, s.ev); if (problems.length) { s.rejected++; return { accepted: false, problems: problems.slice(0, 12) }; }
        s.report = { summary: E.render(r.summary, s.ev), picks: r.picks.map(p => ({ player_id: p.player_id, name: s.ev.players.get(p.player_id).name, case: E.render(p.case, s.ev), concern: E.render(p.concern, s.ev) })) }; return { accepted: true }; } },
  ];
}
function showReport(rep, by, rejected) {
  $('report').innerHTML = `<h2>Write-up</h2><p style="margin-top:8px">${esc(rep.summary)}</p><ol>${rep.picks.map(p =>
    `<li><b>${esc(p.name)}</b> <span class="note">${esc(E.byId.get(p.player_id).clubs)}</span><br>${esc(p.case)} <span class="c">${esc(p.concern)}</span></li>`).join('')}</ol>
    <p class="note" style="margin-top:14px">${esc(by)}${rejected ? ` ${rejected} ${rejected === 1 ? 'draft was' : 'drafts were'} sent back by the figure check first.` : ''}</p>`;
  $('report').hidden = false;
}
const BY = 'Written by Claude about the model\'s ranking. Every figure is filled in from the data.';
let sample = null;
$('write').addEventListener('click', async () => {
  if (!result.matching) return;
  const s = { ev: new E.Evidence(), brief: structuredClone(brief), report: null, rejected: 0 }, asked = result;
  $('write').disabled = true; $('write-note').textContent = 'Reading the shortlist';
  let note = '';
  result.results.forEach(p => s.ev.add(p)); s.ev.add(E.profile(brief.like_player, brief.for_club));
  try {
    if (sample) await sample(prompt(), { tools: toolsFor(s) });
    else {
      const r = await fetch('api/report', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(brief) }).then(x => { if (!x.ok) throw new Error(x.status); return x.json(); });
      s.report = r.report; s.rejected = r.rejected_drafts; s.by = r.mode === 'claude' ? BY : `Automatic summary, not written by Claude. ${r.note || ''}`;
    }
    if (!s.report) note = 'Claude did not finish a report that passed the figure check. The shortlist is unaffected.';
  } catch (e) {
    if (!s.report) note = { not_granted: 'Claude was not allowed to run here. The shortlist does not need it.', rate_limited: 'Claude is busy. Try again in a minute.' }[e.code] || 'The write-up failed. The shortlist does not need it.';
  }
  if (s.report && asked === result) showReport(s.report, s.by || BY, s.rejected);
  $('write-note').textContent = note; $('write').disabled = false;
});

pickClub('Newcastle', D.players.find(p => p.name === 'Bruno Guimarães').id);
Object.assign(brief, { max_value_m: 50, max_age: 28 }); run();
if (window.claude?.use) window.claude.use('sample').then(s => { if (s) { sample = s; $('write').hidden = false; } });
else fetch('api/health').then(r => r.ok ? r.json() : null).then(h => { if (h?.ok) { $('write').hidden = false; if (!h.claude) $('write').textContent = 'Write a summary'; } }).catch(() => {});
