"""Write web/data.json, everything the page needs to search without a server."""

from __future__ import annotations

import json

import numpy as np
from sklearn.manifold import TSNE

from . import config as C
from .engine import DEFAULT_PRIORITIES, Engine
from .projection import TARGETS
from .transfers import LEAGUES, main_club
from .util import _plain


def export(eng: Engine, reports: dict) -> int:
    xy = TSNE(2, metric="cosine", perplexity=35, init="pca", random_state=C.SEED).fit_transform(eng.sim.vectors)
    xy = (xy - xy.min(0)) / (xy.max(0) - xy.min(0))

    def nums(row, d):
        return [None if np.isnan(v) else round(float(v), d) for v in row]

    style, move = eng.move.style, eng.move
    main = list(main_club(eng.players.clubs))
    own = np.column_stack([style.effect(t, main, list(eng.players.player_id)) for t in TARGETS])
    club_effect = np.column_stack([style.effect(t, move.clubs) for t in TARGETS])
    players = []
    for i in eng.players.index:
        c = eng.card(i)
        players.append({
            **c,
            "v": nums(eng.players.loc[i, C.STYLE].astype(float), 4),
            "p": [None if np.isnan(v) else int(v) for v in eng.pct.loc[i, C.STYLE]],
            "n": [nums(eng.proj.loc[i, [t, t + "_lo", t + "_hi"]], 5) for t in TARGETS],
            "o": nums(own[i], 5), "z": nums(eng.sim.vectors[i], 4), "xy": nums(xy[i], 3),
        })
    out = {
        "season": C.LATEST, "today": C.TODAY, "contracts_asof": C.TM_CONTRACTS_ASOF, "min_minutes": C.MIN_MINUTES, "roles": C.ROLES, "leagues": list(C.LEAGUES.values()),
        "metrics": [{"key": m.key, "label": m.label, "digits": m.digits, "percent": m.percent,
                     "higher": m.higher_is_better} for m in C.METRICS],
        "targets": TARGETS, "defaults": DEFAULT_PRIORITIES,
        "move": {
            "clubs": {c: {"league": style.league[c], "e": nums(club_effect[j], 5)} for j, c in enumerate(move.clubs)},
            "carry": [round(float(move.coef[t][0]), 5) for t in TARGETS],
            "league": {g: [round(float(move.coef[t][1 + j]), 5) for t in TARGETS] for j, g in enumerate(LEAGUES)},
            "width": [round(move.width[t], 5) for t in TARGETS],
            "stay_width": [round(eng.projector.width[t], 5) for t in TARGETS],
            "floor": [round(eng.projector.floor[t], 5) for t in TARGETS],
        }, "results": reports, "players": players,
    }
    head = {k: v for k, v in out.items() if k != "players"}
    lines = ",\n".join(json.dumps(p, ensure_ascii=False, separators=(",", ":")) for p in players)
    text = json.dumps(head, ensure_ascii=False, default=_plain)[:-1] + ',"players":[\n' + lines + "\n]}\n"
    (C.WEB / "data.json").write_text(text)
    return len(text)
