"""Write web/data.json, everything the page needs to search without a server."""

from __future__ import annotations

import json

import numpy as np
from sklearn.manifold import TSNE

from . import config as C
from .engine import DEFAULT_PRIORITIES, Engine
from .projection import TARGETS
from .util import _plain


def export(eng: Engine, reports: dict) -> int:
    xy = TSNE(2, metric="cosine", perplexity=35, init="pca", random_state=C.SEED).fit_transform(eng.sim.vectors)
    xy = (xy - xy.min(0)) / (xy.max(0) - xy.min(0))

    def nums(row, d):
        return [None if np.isnan(v) else round(float(v), d) for v in row]

    players = []
    for i in eng.players.index:
        c = eng.card(i)
        players.append({
            **c,
            "v": nums(eng.players.loc[i, C.STYLE].astype(float), 4),
            "p": [None if np.isnan(v) else int(v) for v in eng.pct.loc[i, C.STYLE]],
            "n": [nums(eng.proj.loc[i, [t, t + "_lo", t + "_hi"]], 3) for t in TARGETS],
            "z": nums(eng.sim.vectors[i], 4), "xy": nums(xy[i], 3),
        })
    out = {
        "season": C.LATEST, "min_minutes": C.MIN_MINUTES, "roles": C.ROLES, "leagues": list(C.LEAGUES.values()),
        "metrics": [{"key": m.key, "label": m.label, "digits": m.digits, "percent": m.percent,
                     "higher": m.higher_is_better} for m in C.METRICS],
        "targets": TARGETS, "defaults": DEFAULT_PRIORITIES, "results": reports, "players": players,
    }
    head = {k: v for k, v in out.items() if k != "players"}
    lines = ",\n".join(json.dumps(p, ensure_ascii=False, separators=(",", ":")) for p in players)
    text = json.dumps(head, ensure_ascii=False, default=_plain)[:-1] + ',"players":[\n' + lines + "\n]}\n"
    (C.WEB / "data.json").write_text(text)
    return len(text)
