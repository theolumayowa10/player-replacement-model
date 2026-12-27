// The same search, similarity and figure check as the Python package, for running without a server.
// tests/test_web.py compares the two.

const CARD_FIELDS = ['id', 'name', 'clubs', 'league', 'role', 'role_source', 'age', 'minutes', 'value_m', 'contract_end',
  'value_date', 'contract_date', 'contract_state', 'years_left', 'fee_m', 'club_now', 'height_cm', 'foot'];

export function makeEngine(D) {
  const M = Object.fromEntries(D.metrics.map((m, i) => [m.key, { ...m, i }]));
  const byId = new Map(D.players.map(p => [p.id, p]));
  const norm = s => s.replace(/[øØ]/g, 'o').replace(/ł/g, 'l').replace(/đ/g, 'd').replace(/ı/g, 'i').replace(/ß/g, 'ss')
    .normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z]+/g, ' ').trim();

  const fmt = (key, v) => M[key].percent ? Math.round(v * 100) + '%' : v.toFixed(M[key].digits);
  const ordinal = n => n + (n % 100 >= 10 && n % 100 <= 20 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th'));

  function card(p) {
    return Object.fromEntries(CARD_FIELDS.map(k => [k, p[k]]));
  }
  // --- moving to a club: projection + club style gap + league shift, as in scout/transfers.py ---
  const halfEven = x => { const f = Math.floor(x), d = x - f; return Math.abs(d - .5) < 1e-9 ? f + (f % 2) : Math.round(x); };
  const views = new Map();
  function atClub(club) {
    const V = D.move, dest = V.clubs[club];
    if (!dest) throw new Error(`${club} was not in the top five leagues in ${D.season}.`);
    if (views.has(club)) return views.get(club);
    const n = new Map(), p = new Map();
    for (const q of D.players) {
      const stays = q.clubs.split(' / ')[0] === club;
      n.set(q.id, D.targets.map((_, t) => {
        const m = Math.max(0, q.n[t][0] + V.carry[t] * (dest.e[t] - q.o[t]) + V.league[dest.league][t] - V.league[q.league][t]);
        const w = (stays ? V.stay_width[t] : V.width[t]) * Math.sqrt(Math.max(m, V.floor[t]));
        return [m, Math.max(0, m - w), m + w];
      }));
      p.set(q.id, q.p.slice());
    }
    for (const role of Object.keys(D.roles)) {
      const g = D.players.filter(q => q.role === role);
      D.targets.forEach((k, t) => {
        const sorted = g.map(q => n.get(q.id)[t][0]).sort((a, b) => a - b);
        for (const q of g) {
          const v = n.get(q.id)[t][0], first = sorted.indexOf(v), last = sorted.lastIndexOf(v);
          p.get(q.id)[M[k].i] = halfEven((first + last + 2) / 2 / g.length * 100);
        }
      });
    }
    const view = { n: q => n.get(q.id), p: q => p.get(q.id) };
    views.set(club, view);
    return view;
  }
  const plain = { n: q => q.n, p: q => q.p };

  function stats(p, keys, view = plain) {
    const out = {};
    for (const k of keys || Object.keys(M)) {
      const i = M[k].i;
      if (p.v[i] == null) continue;
      out[k] = { value: p.v[i], pct: view.p(p)[i] };
      const t = D.targets.indexOf(k);
      if (t >= 0) out[k].next = view.n(p)[t];
    }
    return out;
  }
  const profile = (id, club) => {
    const p = byId.get(id);
    if (!p) throw new Error(`No player with id ${id} played ${D.min_minutes}+ minutes in ${D.season}.`);
    return { ...card(p), stats: stats(p, null, club ? atClub(club) : plain) };
  };

  function find(q, limit = 6) {
    q = norm(q);
    if (!q) return [];
    const score = p => {
      const n = norm(p.name), w = n.split(' ');
      if (n === q) return 4;
      if (w.includes(q)) return 3;
      if (n.startsWith(q) || w.some(x => x.startsWith(q))) return 2;
      return n.includes(q) || q.split(' ').every(x => w.includes(x)) ? 1 : 0;
    };
    return D.players.map(p => [score(p), p]).filter(x => x[0]).sort((a, b) => b[0] - a[0] || b[1].minutes - a[1].minutes)
      .slice(0, limit).map(x => card(x[1]));
  }

  const similarity = (a, b) => {
    let s = 0;
    for (let i = 0; i < a.z.length; i++) s += a.z[i] * b.z[i];
    return Math.min(1, Math.max(0, s)) * 100;
  };

  function validate(b) {
    const bad = (b.leagues || []).filter(l => !D.leagues.includes(l));
    if (bad.length) throw new Error(`Unknown league ${bad}. Use ${D.leagues.join(', ')}.`);
    if (b.role && !D.roles[b.role]) throw new Error(`role must be one of ${Object.keys(D.roles).join(', ')}`);
    if (b.foot && !['Left', 'Right'].includes(b.foot)) throw new Error('foot must be Left or Right');
    for (const [k, w] of Object.entries(b.priorities || {})) {
      if (!M[k]) throw new Error(`Unknown metric ${k}. Use ${Object.keys(M).join(', ')}.`);
      if (![1, 2, 3].includes(w)) throw new Error('weights must be 1, 2 or 3');
    }
    if (b.like_player != null && !byId.has(b.like_player)) throw new Error(`No player with id ${b.like_player}`);
  }

  function search(b) {
    validate(b);
    const like = b.like_player != null ? byId.get(b.like_player) : null;
    const role = b.role || (like && like.role) || null;
    const steps = [];
    let keep = D.players;
    const cut = (filter, test, known) => {
      const dropped_unknown = known ? keep.filter(p => p[known] == null).length : 0;
      keep = keep.filter(p => (!known || p[known] != null) && test(p));
      steps.push({ filter, left: keep.length, dropped_unknown });
    };
    if (role) cut(D.roles[role], p => p.role === role);
    if (b.leagues?.length) cut(b.leagues.join(', '), p => b.leagues.includes(p.league));
    if (b.min_age != null) cut(`Aged ${b.min_age} or over`, p => p.age >= b.min_age);
    if (b.max_age != null) cut(`Aged ${b.max_age} or under`, p => p.age <= b.max_age);
    if (b.min_minutes > D.min_minutes) cut(`${b.min_minutes}+ minutes`, p => p.minutes >= b.min_minutes);
    if (b.max_value_m != null) cut(`Value up to €${b.max_value_m}m`, p => p.value_m <= b.max_value_m, 'value_m');
    if (b.min_height_cm != null) cut(`${b.min_height_cm} cm or taller`, p => p.height_cm >= b.min_height_cm, 'height_cm');
    if (b.foot) cut(`${b.foot}-footed`, p => p.foot === b.foot, 'foot');
    if (b.contract_until != null) cut(`Contract to ${b.contract_until} or earlier`, p => p.contract_end <= b.contract_until, 'contract_end');
    if (b.exclude_clubs?.length) {
      const bad = new Set(b.exclude_clubs.map(norm));
      cut('Excluded clubs', p => !p.clubs.split(' / ').some(c => bad.has(norm(c))));
    }
    const view = b.for_club ? atClub(b.for_club) : plain;
    if (b.available) cut('Has not changed club since', p => p.club_now == null || p.contract_state === 'free');
    if (b.for_club) cut(`Not already at ${b.for_club}`, p => !p.clubs.split(' / ').includes(b.for_club) && p.club_now !== b.for_club);
    if (like) keep = keep.filter(p => p !== like);

    const own = Object.keys(b.priorities || {}).length > 0;
    const weights = own ? b.priorities : like && !b.for_club ? {} : D.defaults[role] || {};
    const W = Object.entries(weights), total = W.reduce((s, [, w]) => s + w, 0);
    const scored = keep.map(p => {
      const parts = [];
      const out = W.length ? W.reduce((s, [k, w]) => s + (view.p(p)[M[k].i] ?? 50) * w, 0) / total : null;
      if (W.length) parts.push(out);
      const sim = like ? similarity(p, like) : null;
      if (like) parts.push(sim);
      return { p, sim, out, s: parts.length ? parts.reduce((x, y) => x + y, 0) / parts.length : p.minutes / 100 };
    }).sort((x, y) => y.s - x.s || x.p.id - y.p.id);
    const show = W.length ? Object.keys(weights) : Object.keys(D.defaults[role] || { npxg: 1, xa: 1 });
    return {
      matching: keep.length, pool: D.players.length, steps, weights, role,
      used_default_priorities: !own && W.length > 0,
      results: scored.slice(0, b.limit || 8).map(({ p, s, sim, out }) => ({
        ...card(p), score: Math.round(s * 10) / 10, stats: stats(p, show, view),
        ...(like ? { similarity: Math.round(sim) } : {}), ...(out != null ? { output: Math.round(out) } : {}),
      })),
    };
  }

  // --- figure check -----------------------------------------------------------------------------
  const REF = /\{\{\s*(\d+)\.([a-z_]+)(?:\.(pct|next))?\s*\}\}/g;
  const ALLOWED = /\bper 90\b|\b20\d\d\/\d\d\b|\btop five\b/gi;
  const NUMBER = /\d|\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred|twice|double|triple)\b|%/i;
  const CARD = ['name', 'clubs', 'league', 'age', 'minutes', 'value_m', 'contract_end', 'height_cm', 'similarity'];

  class Evidence {
    players = new Map();
    add(p) {
      const cur = this.players.get(p.id) || { stats: {} };
      this.players.set(p.id, { ...cur, ...p, stats: { ...cur.stats, ...(p.stats || {}) } });
    }
    value(id, key, part) {
      const p = this.players.get(id);
      if (!p) throw new Error(`player ${id} has not been looked up`);
      if (CARD.includes(key) && !part) {
        const v = p[key];
        if (v == null) throw new Error(`${key} is not known for ${p.name}`);
        return key === 'value_m' ? `€${v}m` : key === 'similarity' ? `${v}%` : key === 'height_cm' ? `${v} cm`
          : key === 'minutes' ? v.toLocaleString('en-GB') : String(v);
      }
      if (!M[key]) throw new Error(`unknown figure '${key}'`);
      const s = p.stats[key];
      if (!s) throw new Error(`${key} was not returned for ${p.name}`);
      if (part === 'pct') return ordinal(s.pct) + ' percentile';
      if (part === 'next') {
        if (!s.next) throw new Error(`there is no projection for ${key}`);
        const [m, lo, hi] = s.next.map(x => fmt(key, x));
        return `${m} (likely ${lo} to ${hi})`;
      }
      return fmt(key, s.value);
    }
  }
  function check(text, ev) {
    const out = [];
    for (const [, id, key, part] of String(text).matchAll(REF)) {
      try { ev.value(+id, key, part); } catch (e) { out.push(e.message); }
    }
    const rest = String(text).replace(REF, ' ').replace(ALLOWED, ' ');
    if (/[{}]/.test(rest)) out.push('a reference is malformed; use {{id.figure}}, {{id.figure.pct}} or {{id.figure.next}}');
    const m = NUMBER.exec(rest);
    if (m) out.push(`write figures as references, not numbers: '...${rest.slice(Math.max(0, m.index - 25), m.index + 16).trim()}...'`);
    return out;
  }
  function checkReport(r, ev) {
    if (!r || typeof r.summary !== 'string' || !Array.isArray(r.picks)) return ['send a summary and a list of picks'];
    const out = check(r.summary, ev).map(p => `summary: ${p}`);
    if (!r.picks.length) out.push('picks: include at least one player');
    r.picks.forEach((pick, n) => {
      if (!ev.players.has(pick.player_id)) return out.push(`pick ${n + 1}: player ${pick.player_id} has not been looked up`);
      for (const part of ['case', 'concern']) {
        out.push(...check(pick[part], ev).map(p => `pick ${n + 1} ${part}: ${p}`));
        const ids = new Set([...String(pick[part]).matchAll(REF)].map(m => +m[1]));
        ids.delete(pick.player_id);
        for (const o of ids) if (!new RegExp(`\\{\\{\\s*${o}\\.name\\s*\\}\\}`).test(pick[part]))
          out.push(`pick ${n + 1} ${part}: uses a figure of player ${o} without naming them`);
      }
    });
    return out;
  }
  const render = (t, ev) => t.replace(REF, (_, id, key, part) => ev.value(+id, key, part));

  return { atClub, D, M, byId, card, stats, profile, find, search, similarity, fmt, ordinal, Evidence, check, checkReport, render };
}
