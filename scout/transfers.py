"""What happens to a player's numbers when he changes club, tested on real moves.

The projection in projection.py does not know where a player is going. This module asks whether
knowing helps. It learns, from players who left one club for another between 2024/25 and 2025/26,
how much of the gap in club style and in league carries over to the player:

    output at the new club = projection + a x (new club style - old club style) + league shift

Club style is measured the season before the move, without the player himself, so nothing from after
the move is used. There are few moves, so both terms are held close to zero unless the data insist.
Every version is scored on moves it was not trained on.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from scipy.stats import spearmanr
from sklearn.model_selection import KFold

from . import config as C
from .projection import COVERAGE, MODELS, TARGETS, half_width, scale
from .similarity import pairs
from .util import boot_ci

LEAGUES = list(C.LEAGUES.values())
VARIANTS = {"Projection": (False, False), "Projection + club style": (True, False),
            "Projection + league": (False, True), "Projection + club style + league": (True, True)}
# Set by design, not picked as the winner: it is the full version of the question being asked.
USED = "Projection + club style + league"
ALPHAS = (3, 10, 30, 100, 300, 1000)


def main_club(clubs: pd.Series) -> pd.Series:
    return clubs.str.split(" / ").str[0]


class ClubStyle:
    """How far each club's players sit from the average for their roles, weighted by minutes."""

    def __init__(self, season: pd.DataFrame):
        s = season.assign(club=main_club(season.clubs))
        self.dev = {}
        for t in TARGETS:
            d = s[t] - s.groupby("role")[t].transform("mean")
            self.dev[t] = pd.DataFrame({"club": s.club, "pid": s.player_id, "w": s.exposure, "wd": d * s.exposure})
        self.league = s.groupby("club").league.first()

    def effect(self, target: str, clubs, leave_out=None) -> np.ndarray:
        """0 for a club that was not in the data that season, such as one just promoted."""
        g = self.dev[target]
        tot = g.groupby("club")[["w", "wd"]].sum()
        w = tot.w.reindex(clubs).to_numpy(float)
        wd = tot.wd.reindex(clubs).to_numpy(float)
        if leave_out is not None:
            own = g.set_index(["club", "pid"])[["w", "wd"]]
            o = own.reindex(pd.MultiIndex.from_arrays([list(clubs), list(leave_out)])).fillna(0)
            w, wd = w - o.w.to_numpy(), wd - o.wd.to_numpy()
        # 60 full matches of "average" stops a club with few listed players from standing out.
        return np.nan_to_num(wd / (w + 60))


def moves(df: pd.DataFrame) -> pd.Series:
    """True for players whose 2024/25 and 2025/26 clubs do not overlap."""
    a, b = pairs(df)
    return pd.Series([not set(x.split(" / ")) & set(y.split(" / ")) for x, y in zip(a.clubs, b.clubs)], index=a.index)


def shift_features(style: ClubStyle, t: str, a: pd.DataFrame, new_club, new_league) -> np.ndarray:
    ids = a.index if a.index.name == "player_id" else a.player_id
    d = style.effect(t, list(new_club)) - style.effect(t, list(main_club(a.clubs)), list(ids))
    lg = np.array([[(n == g) * 1.0 - (o == g) for g in LEAGUES] for n, o in zip(new_league, a.league)])
    return np.column_stack([d, lg])


@dataclass
class Shift:
    """Ridge through the origin. The prior scale differs: club style can carry over in full, so its
    coefficient is penalised on the scale of the style gap, and league shifts on the scale of the output."""

    club: bool
    league: bool
    coef: np.ndarray = field(default_factory=lambda: np.zeros(6))

    def fit(self, X: np.ndarray, r: np.ndarray) -> "Shift":
        use = np.array([self.club] + [self.league] * 5)
        if not use.any():
            return self
        sd = np.where(X.std(0) > 0, X.std(0), 1)
        Z = (X / sd)[:, use]
        best = np.inf
        folds = list(KFold(5, shuffle=True, random_state=1).split(Z))
        for al in ALPHAS:
            err = sum(np.abs(r[te] - Z[te] @ self._solve(Z[tr], r[tr], al)).sum() for tr, te in folds)
            if err < best:
                best, keep = err, al
        self.coef = np.zeros(6)
        self.coef[use] = self._solve(Z, r, keep) / sd[use]
        return self

    @staticmethod
    def _solve(Z, r, al):
        return np.linalg.solve(Z.T @ Z + al * np.eye(Z.shape[1]), Z.T @ r)

    def predict(self, X: np.ndarray) -> np.ndarray:
        return X @ self.coef


def _oof_blind(a, y, t, name, seed):
    p = np.zeros(len(a))
    for tr, te in KFold(5, shuffle=True, random_state=seed).split(a):
        p[te] = MODELS[name]().fit(a.iloc[tr], y[tr], t).predict(a.iloc[te])
    return p


def _backtest(a, b, moved, style, t, name, repeats):
    """Predictions for every mover from models that never saw him."""
    y = b[t].to_numpy(float)
    X = shift_features(style, t, a, main_club(b.clubs), b.league)
    out = {v: np.zeros(len(a)) for v in VARIANTS}
    for rep in range(repeats):
        for tr, te in KFold(5, shuffle=True, random_state=C.SEED + rep).split(a):
            blind = MODELS[name]().fit(a.iloc[tr], y[tr], t).predict(a.iloc[te])
            resid = y[tr] - _oof_blind(a.iloc[tr], y[tr], t, name, rep)
            m = moved[tr]
            for v, (club, league) in VARIANTS.items():
                s = Shift(club, league).fit(X[tr][m], resid[m])
                out[v][te] += np.maximum(blind + s.predict(X[te]), 0) / repeats
    return t, y, out


def _ranges(y, p, floor) -> dict:
    """Movers are harder to project, so their ranges are set on movers. Coverage is checked out of fold."""
    s, hit = scale(p, floor), np.zeros(len(y), bool)
    for tr, te in KFold(5, shuffle=True, random_state=99).split(p):
        hit[te] = np.abs(y - p)[te] <= half_width((y - p)[tr], s[tr]) * s[te]
    return {"width": half_width(y - p, s), "target": COVERAGE, "coverage": float(hit.mean())}


def evaluate(df: pd.DataFrame, chosen: dict[str, str], floors: dict[str, float], repeats: int = 3) -> dict:
    a, b = pairs(df)
    moved = moves(df).to_numpy()
    style = ClubStyle(df[df.season == C.SEASONS[0]])
    runs = Parallel(n_jobs=-1)(delayed(_backtest)(a, b, moved, style, t, chosen[t], repeats) for t in TARGETS)
    other = moved & (a.league.to_numpy() != b.league.to_numpy())
    rep = {"moves": int(moved.sum()), "moves_between_leagues": int(other.sum()), "targets": {}}
    pooled = {v: [] for v in VARIANTS}
    for t, y, out in runs:
        base = np.abs(y - a[t].to_numpy(float))[moved]
        row = {"last_season": {"mae": float(base.mean()), "rank_correlation": float(spearmanr(a[t][moved], y[moved])[0])}}
        for v, p in out.items():
            e = np.abs(y - p)[moved]
            pooled[v].append((base - e) / base.mean())
            lo, hi = boot_ci(base - e)
            row[v] = {"mae": float(e.mean()), "improvement": float(1 - e.mean() / base.mean()),
                      "improvement_ci": [lo / base.mean(), hi / base.mean()],
                      "rank_correlation": float(spearmanr(p[moved], y[moved])[0])}
        row["range"] = _ranges(y[moved], out[USED][moved], floors[t])
        rep["targets"][t] = row
    # Average over the eight statistics, resampling players so their correlation is respected.
    per = {v: np.mean(x, axis=0) for v, x in pooled.items()}
    ref = per["Projection"]
    rep["used"] = USED
    rep["overall"] = {v: {"improvement": float(x.mean()), "improvement_ci": boot_ci(x),
                          "gain_over_projection": float((x - ref).mean()), "gain_over_projection_ci": boot_ci(x - ref)}
                      for v, x in per.items()}
    rep["league_shift"] = league_shifts(df, chosen, style)
    return rep


def league_shifts(df, chosen, style, n: int = 400) -> dict:
    """Bootstrap ranges for the league effect, as a share of the average output."""
    a, b = pairs(df)
    m = moves(df).to_numpy()
    out = {}
    rng = np.random.default_rng(C.SEED)
    for t in TARGETS:
        y = b[t].to_numpy(float)
        X = shift_features(style, t, a, main_club(b.clubs), b.league)[m]
        r = (y - _oof_blind(a, y, t, chosen[t], C.SEED))[m]
        fit = Shift(True, True).fit(X, r).coef[1:]
        boots = np.array([Shift(True, True).fit(X[i], r[i]).coef[1:] for i in rng.integers(0, len(r), (n, len(r)))])
        lo, hi = np.percentile(boots, [2.5, 97.5], axis=0)
        out[t] = {g: {"shift": float(f / y.mean()), "ci": [float(x / y.mean()), float(z / y.mean())]}
                  for g, f, x, z in zip(LEAGUES, fit, lo, hi)}
    return out


@dataclass
class MoveModel:
    """The fitted shift for each statistic, ready to apply to a new club."""

    coef: dict[str, np.ndarray]
    width: dict[str, float]
    style: ClubStyle

    @classmethod
    def fit(cls, df: pd.DataFrame, chosen: dict[str, str], report: dict) -> "MoveModel":
        a, b = pairs(df)
        m = moves(df).to_numpy()
        old = ClubStyle(df[df.season == C.SEASONS[0]])
        coef = {}
        for t in TARGETS:
            y = b[t].to_numpy(float)
            X = shift_features(old, t, a, main_club(b.clubs), b.league)
            coef[t] = Shift(*VARIANTS[USED]).fit(X[m], (y - _oof_blind(a, y, t, chosen[t], C.SEED))[m]).coef
        width = {t: report["targets"][t]["range"]["width"] for t in TARGETS}
        return cls(coef, width, ClubStyle(df[df.season == C.LATEST]))

    @property
    def clubs(self) -> list[str]:
        return sorted(self.style.league.index)

    def shift(self, players: pd.DataFrame, club: str) -> pd.DataFrame:
        """What a move to `club` adds to each player's projection."""
        n = len(players)
        league = self.style.league[club]
        return pd.DataFrame({t: shift_features(self.style, t, players, [club] * n, [league] * n) @ self.coef[t]
                             for t in TARGETS}, index=players.index)
