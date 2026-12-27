"""Project next season's per-90 output, with ranges, and test it two ways.

1. Cross-validation on players with 900+ minutes in both 2024/25 and 2025/26.
2. A forward test: models trained only on those two seasons predict 2026/27, scored on Premier
   League matches played since (see forward.py). Nothing from 2026/27 is used in training.

A model is only worth having if it beats the obvious guess, which is that a player repeats last
season's rate.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import RidgeCV
from sklearn.model_selection import KFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import config as C
from .similarity import pairs
from .util import boot_ci

TARGETS = ["npxg", "xa", "key_passes", "dribbles", "final_third_passes", "tackles", "interceptions",
           "aerials_won"]
COVERAGE = 0.8


def design(df: pd.DataFrame, target: str) -> pd.DataFrame:
    X = df[C.STYLE].astype(float).copy()
    X["age"] = df.age
    X["age_sq"] = (df.age - 26) ** 2
    X["exposure"] = df.exposure
    X["target_x_exposure"] = df[target] * df.exposure
    for r in C.ROLES:
        X["role_" + r] = (df.role == r).astype(float)
    for lg in C.LEAGUES.values():
        X["league_" + lg] = (df.league == lg).astype(float)
    return X


class LastSeason:
    def fit(self, df, y, target):
        self.t = target
        return self

    def predict(self, df):
        return df[self.t].to_numpy(float)


class RoleAverage:
    def fit(self, df, y, target):
        self.m = pd.Series(np.asarray(y), index=df.role.to_numpy()).groupby(level=0).mean()
        return self

    def predict(self, df):
        return df.role.map(self.m).to_numpy(float)


class Shrunk:
    """Pull last season's rate toward the role average, less so with more minutes played."""

    def fit(self, df, y, target):
        self.t = target
        y = np.asarray(y)
        self.m = df.groupby("role")[target].mean()
        self.shift = 0.0
        best = np.inf
        for k in (0, 1, 2, 4, 7, 11, 16, 24, 36, 60):
            self.k = k
            err = np.abs(y - self.predict(df)).mean()
            if err < best:
                best, keep = err, k
        self.k = keep
        self.shift = float(np.mean(y - self.predict(df)))
        return self

    def predict(self, df):
        w = df.exposure / (df.exposure + self.k)
        base = df.role.map(self.m)
        return np.maximum((base + w * (df[self.t] - base)).to_numpy(float) + self.shift, 0)


class _Sk:
    def fit(self, df, y, target):
        self.t = target
        self.model = self.make().fit(design(df, target), y)
        return self

    def predict(self, df):
        return np.maximum(self.model.predict(design(df, self.t)), 0)


class Ridge(_Sk):
    def make(self):
        return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                             RidgeCV(alphas=np.logspace(0, 4, 17)))


class Boosted(_Sk):
    def make(self):
        return HistGradientBoostingRegressor(loss="absolute_error", max_iter=150, learning_rate=0.04,
                                             max_leaf_nodes=8, min_samples_leaf=25, random_state=C.SEED)


MODELS = {"Last season's rate": LastSeason, "Role average": RoleAverage, "Shrunk to role": Shrunk,
          "Ridge regression": Ridge, "Gradient boosting": Boosted}
BASELINE = "Last season's rate"


def oof(a: pd.DataFrame, y: np.ndarray, target: str, repeats: int = 3) -> dict[str, np.ndarray]:
    """Out-of-fold predictions, averaged over repeated 5-fold splits. One row per player."""
    out = {n: np.zeros(len(a)) for n in MODELS}
    for rep in range(repeats):
        for tr, te in KFold(5, shuffle=True, random_state=C.SEED + rep).split(a):
            for n, M in MODELS.items():
                out[n][te] += M().fit(a.iloc[tr], y[tr], target).predict(a.iloc[te]) / repeats
    return out


def half_width(resid: np.ndarray, size: np.ndarray) -> float:
    """Conformal quantile of the error, scaled by the size of the forecast."""
    n = len(resid)
    q = min(1.0, np.ceil((n + 1) * COVERAGE) / n)
    return float(np.quantile(np.abs(resid) / size, q))


def scale(pred: np.ndarray, floor: float) -> np.ndarray:
    return np.sqrt(np.maximum(pred, floor))


@dataclass
class Projector:
    chosen: dict[str, str] = field(default_factory=dict)
    models: dict = field(default_factory=dict)
    width: dict[str, float] = field(default_factory=dict)
    floor: dict[str, float] = field(default_factory=dict)
    report: dict = field(default_factory=dict)

    @classmethod
    def fit(cls, df: pd.DataFrame) -> "Projector":
        a, b = pairs(df)
        self = cls()
        ys = {t: b[t].to_numpy(float) for t in TARGETS}
        all_preds = Parallel(n_jobs=-1)(delayed(oof)(a, ys[t], t) for t in TARGETS)
        for t, preds in zip(TARGETS, all_preds):
            y = ys[t]
            mae = {n: float(np.abs(y - p).mean()) for n, p in preds.items()}
            name = min(mae, key=mae.get)
            p, base = preds[name], preds[BASELINE]
            floor = float(np.quantile(y, 0.25)) + 1e-3
            s = scale(p, floor)
            # Coverage is checked on folds that did not set the width.
            hit = np.zeros(len(y), bool)
            for tr, te in KFold(5, shuffle=True, random_state=99).split(p):
                hit[te] = np.abs(y - p)[te] <= half_width((y - p)[tr], s[tr]) * s[te]
            self.chosen[t] = name
            self.models[t] = MODELS[name]().fit(a, y, t)
            self.width[t], self.floor[t] = half_width(y - p, s), floor
            gain = np.abs(y - base) - np.abs(y - p)
            lo, hi = boot_ci(gain)
            self.report[t] = {
                "players": len(y), "chosen": name, "mae": mae,
                "improvement_on_last_season": 1 - mae[name] / mae[BASELINE],
                "improvement_ci": [lo / mae[BASELINE], hi / mae[BASELINE]],
                "season_to_season_correlation": float(np.corrcoef(a[t], y)[0, 1]),
                "correlation": float(np.corrcoef(p, y)[0, 1]),
                "interval_target": COVERAGE, "interval_coverage": float(hit.mean()),
            }
        return self

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=df.index)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for t in TARGETS:
                p = self.models[t].predict(df)
                w = self.width[t] * scale(p, self.floor[t])
                out[t], out[t + "_lo"], out[t + "_hi"] = p, np.maximum(p - w, 0), p + w
        return out
