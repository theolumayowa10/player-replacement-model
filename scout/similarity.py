"""Player similarity, and a test of whether it works.

There is no ground truth for "similar players", so the test asks a question that has one: given a
player's 2024/25 numbers, can the method pick out the same player among everyone in 2025/26?
A useful style profile should be stable enough to do that. Players who changed club are scored
separately, because staying at one club makes the task easier.

The metric comes from speaker recognition (within-class covariance normalisation). Directions in
which the same player varies from season to season are noise and get little weight. Directions that
differ between players but stay put within a player get a lot.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.model_selection import KFold

from . import config as C
from .util import boot_ci


@dataclass
class Scaler:
    """Log-compress skewed rates, fill gaps with the median, shrink small samples, standardise."""

    median: pd.Series
    mean: pd.Series
    std: pd.Series
    shrink_k: float

    @staticmethod
    def _squash(df: pd.DataFrame) -> pd.DataFrame:
        X = df[C.STYLE].astype(float).copy()
        rates = [k for k in C.STYLE if C.BY_KEY[k].kind == "p90"]
        X[rates] = np.sqrt(X[rates])
        return X

    @classmethod
    def fit(cls, df: pd.DataFrame, shrink_k: float) -> "Scaler":
        X = cls._squash(df)
        med = X.median()
        X = X.fillna(med)
        return cls(med, X.mean(), X.std(), shrink_k)

    def transform(self, df: pd.DataFrame) -> np.ndarray:
        Z = ((self._squash(df).fillna(self.median) - self.mean) / self.std).clip(-4, 4).to_numpy()
        e = df.exposure.to_numpy()[:, None]
        return Z * (e / (e + self.shrink_k))


def pairs(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    a = df[df.season == C.SEASONS[0]].set_index("player_id")
    b = df[df.season == C.SEASONS[1]].set_index("player_id")
    ids = a.index.intersection(b.index)
    return a.loc[ids], b.loc[ids]


def learn_projection(Za: np.ndarray, Zb: np.ndarray, ridge: float) -> np.ndarray:
    """Matrix W such that distance in Z @ W down-weights season-to-season noise.

    The mean change between seasons is removed first, so a league-wide shift is not learned as noise.
    """
    d = Zb - Za
    d = d - d.mean(0)
    within = d.T @ d / (2 * len(d))
    within = (1 - ridge) * within + ridge * np.trace(within) / len(within) * np.eye(len(within))
    vals, vecs = np.linalg.eigh(within)
    return vecs @ np.diag(vals ** -0.5) @ vecs.T


def cosine(A: np.ndarray, B: np.ndarray) -> np.ndarray:
    A = A / np.linalg.norm(A, axis=1, keepdims=True)
    B = B / np.linalg.norm(B, axis=1, keepdims=True)
    return A @ B.T


def neg_euclid(A: np.ndarray, B: np.ndarray) -> np.ndarray:
    return -np.sqrt(np.maximum((A**2).sum(1)[:, None] + (B**2).sum(1) - 2 * A @ B.T, 0))


def ranks(S: np.ndarray, target: np.ndarray) -> np.ndarray:
    own = S[np.arange(len(S)), target][:, None]
    return (S > own).sum(1) + 1


SETTINGS = {
    "Euclidean, standardised": dict(k=0.0, learned=False, sim=neg_euclid),
    "Cosine, standardised": dict(k=0.0, learned=False, sim=cosine),
    "Euclidean, learned metric": dict(k=0.0, learned=True, sim=neg_euclid),
    "Cosine, learned metric": dict(k=0.0, learned=True, sim=cosine),
    "Cosine, learned metric, small samples shrunk": dict(k=5.0, learned=True, sim=cosine),
}
RIDGE = 0.1
CHOSEN = "Cosine, learned metric"


def evaluate(df: pd.DataFrame, folds: int = 5) -> dict:
    """Cross-validated retrieval. The metric is learned without the players it is tested on."""
    a, b = pairs(df)
    gallery = df[df.season == C.SEASONS[1]].reset_index(drop=True)
    pos = pd.Series(gallery.index, index=gallery.player_id)
    target = pos.loc[a.index].to_numpy()
    moved = np.array([not set(x.split(" / ")) & set(y.split(" / ")) for x, y in zip(a.clubs, b.clubs)])

    all_ranks: dict[str, np.ndarray] = {}
    for name, s in SETTINGS.items():
        r = np.zeros(len(a), int)
        for tr, te in KFold(folds, shuffle=True, random_state=C.SEED).split(a):
            held = set(a.index[te])
            sa = Scaler.fit(df[(df.season == C.SEASONS[0]) & ~df.player_id.isin(held)], s["k"])
            sb = Scaler.fit(df[(df.season == C.SEASONS[1]) & ~df.player_id.isin(held)], s["k"])
            W = (learn_projection(sa.transform(a.iloc[tr]), sb.transform(b.iloc[tr]), RIDGE)
                 if s["learned"] else np.eye(len(C.STYLE)))
            r[te] = ranks(s["sim"](sa.transform(a.iloc[te]) @ W, sb.transform(gallery) @ W), target[te])
        all_ranks[name] = r

    n = len(gallery)

    def summary(r: np.ndarray) -> dict:
        return {
            "players": len(r), "top1": float((r == 1).mean()), "top10": float((r <= 10).mean()),
            "top10_ci": boot_ci(r <= 10), "median_rank": float(np.median(r)), "mrr": float((1 / r).mean()),
        }

    base = all_ranks["Euclidean, standardised"]
    best = all_ranks[CHOSEN]
    return {
        "question": "Find the same player in 2025/26 from their 2024/25 numbers",
        "gallery": n, "chosen": CHOSEN,
        "random": {"top1": 1 / n, "top10": 10 / n, "median_rank": (n + 1) / 2},
        "all": {k: summary(r) for k, r in all_ranks.items()},
        "changed_club": {k: summary(r[moved]) for k, r in all_ranks.items()},
        "chosen_minus_euclidean_top10_ci": boot_ci((best <= 10).astype(float) - (base <= 10)),
        "chosen_minus_euclidean_top10_changed_club_ci":
            boot_ci((best[moved] <= 10).astype(float) - (base[moved] <= 10)),
    }


@dataclass
class SimilarityModel:
    scaler: Scaler
    W: np.ndarray
    vectors: np.ndarray  # unit length, one row per player in the latest season

    @classmethod
    def fit(cls, df: pd.DataFrame) -> "SimilarityModel":
        k = SETTINGS[CHOSEN]["k"]
        a, b = pairs(df)
        sa = Scaler.fit(df[df.season == C.SEASONS[0]], k)
        latest = df[df.season == C.LATEST]
        sb = Scaler.fit(latest, k)
        W = learn_projection(sa.transform(a), sb.transform(b), RIDGE)
        V = sb.transform(latest) @ W
        return cls(sb, W, V / np.linalg.norm(V, axis=1, keepdims=True))
