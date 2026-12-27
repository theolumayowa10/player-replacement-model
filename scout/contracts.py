"""What contract length does to a player's price.

Two questions, answered on eight seasons of real players (2014/15 to 2021/22, big five leagues):

1. Fees. Of two players with the same market value and age, how much less does the one with a short
   contract sell for? Contract end years come from the FIFA 15 to FIFA 22 squad files, published each
   autumn. Fees and market values at the time come from Transfermarkt.
2. Values. When a player signs an extension, does his market value rise? A rise in the same year is
   not proof, because clubs extend players who are already improving, so the year before and the year
   after are measured too.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.linear_model import HuberRegressor
from sklearn.model_selection import KFold, cross_val_predict

from . import config as C
from .data import fetch, norm_name
from .ea import _names_fit
from .market import _raw

EDITIONS = range(2015, 2023)
TOP = {"English Premier League", "Spain Primera Division", "Italian Serie A", "German 1. Bundesliga", "French Ligue 1"}
MIN_VALUE = 1e6
BANDS = ["Under 1 year", "1 to 2 years", "2 to 3 years", "Over 3 years"]


def squads(force: bool = False) -> pd.DataFrame:
    """One row per player and autumn, with contract end year and Transfermarkt id."""
    cols = ["sofifa_id", "short_name", "long_name", "dob", "club_name", "league_name", "club_loaned_from",
            "club_contract_valid_until"]
    parts = []
    for ed in EDITIONS:
        name = f"male_players_{ed - 2000}.csv"
        d = pd.read_csv(fetch(f"{C.FIFA_URL}/{name}", C.DATA / "raw" / name, force), usecols=cols, low_memory=False)
        parts.append(d.assign(edition=ed))
    f = pd.concat(parts, ignore_index=True)

    tm = _raw("players").dropna(subset=["date_of_birth", "name"])
    born: dict[str, list] = {}
    for pid, dob, name in zip(tm.player_id, tm.date_of_birth.str[:10], tm.name):
        born.setdefault(dob, []).append((pid, norm_name(name).split()))
    ids = {}
    for r in f.drop_duplicates("sofifa_id", keep="last").itertuples():
        full, short = norm_name(r.long_name).split(), norm_name(r.short_name).split()
        fits = [p for p, w in born.get(r.dob, []) if len(set(full) & set(w)) >= 2 or (len(w) == 1 and w[0] in full + short)
                or _names_fit(w, short)]
        if len(fits) == 1:  # same exact birth date and a matching name, and nobody else fits
            ids[r.sofifa_id] = fits[0]
    f["tm_id"] = f.sofifa_id.map(ids)
    f["big5"] = f.league_name.isin(TOP)
    f.attrs["matched"] = float(f[f.big5].tm_id.notna().mean())
    f = f[f.tm_id.notna() & f.club_contract_valid_until.notna()].astype({"tm_id": int, "club_contract_valid_until": int})
    f = f.drop_duplicates(["tm_id", "edition"], keep=False).rename(columns={"club_contract_valid_until": "until"})
    f["day"] = pd.to_datetime((f.edition - 1).astype(str) + "-10-01")
    f["dob"] = pd.to_datetime(f.dob)
    return f.reset_index(drop=True)


def sales(f: pd.DataFrame) -> pd.DataFrame:
    """The first paid permanent transfer of each player in the eleven months after each autumn."""
    t = _raw("transfers").sort_values(["player_id", "transfer_date"])
    # A player who goes straight back to the club that sold him was on loan.
    t["loan"] = t.groupby("player_id").to_club_id.shift(-1).eq(t.from_club_id)
    t["date"] = pd.to_datetime(t.transfer_date)
    t = t.merge(f[f.big5 & f.club_loaned_from.isna()][["tm_id", "edition", "day", "until", "dob"]],
                left_on="player_id", right_on="tm_id")
    t = t[(t.date > t.day) & (t.date < t.day + pd.Timedelta(days=335))].drop_duplicates(["tm_id", "edition"])
    t["years"] = (pd.to_datetime(t.until.astype(str) + "-06-30") - t.date).dt.days / 365.25
    t["age"] = (t.date - t.dob).dt.days / 365.25
    t = t[(t.transfer_fee > 0) & (t.market_value_in_eur >= MIN_VALUE) & ~t.loan & (t.years > 0)]
    return t.assign(y=np.log(t.transfer_fee / t.market_value_in_eur),
                    band=np.select([t.years <= 1.1, t.years <= 2.1, t.years <= 3.1], BANDS[:3], BANDS[3])
                    ).rename(columns={"market_value_in_eur": "value"}).reset_index(drop=True)


def _features(age, value, years, contract=True) -> np.ndarray:
    age = np.clip(np.asarray(age, float), 17, 35) - 25
    cols = [age, age**2 / 10, np.log(np.asarray(value, float) / 1e7)]
    if contract:
        cols.append(np.log(np.clip(np.asarray(years, float), 0.25, 4.5)))
    return np.column_stack(cols)


def _huber():
    return HuberRegressor(alpha=0, max_iter=1000)


@dataclass
class FeeModel:
    model: HuberRegressor
    lo: float
    hi: float

    @classmethod
    def fit(cls, s: pd.DataFrame) -> "FeeModel":
        x = _features(s.age, s.value, s.years)
        out = cross_val_predict(_huber(), x, s.y, cv=KFold(10, shuffle=True, random_state=C.SEED))
        lo, hi = np.quantile(s.y - out, [0.1, 0.9])
        return cls(_huber().fit(x, s.y), float(lo), float(hi))

    def predict(self, age, value, years) -> np.ndarray:
        """Middle, low and high fee in euros."""
        m = self.model.predict(_features(age, value, years))
        v = np.asarray(value, float)
        return np.column_stack([v * np.exp(m), v * np.exp(m + self.lo), v * np.exp(m + self.hi)])


def _boot(ids: np.ndarray, stat, n: int = 300) -> np.ndarray:
    """95% interval, resampling players."""
    where = pd.Series(np.arange(len(ids))).groupby(ids).apply(np.asarray).to_list()
    rng = np.random.default_rng(C.SEED)
    draws = [stat(np.concatenate([where[k] for k in rng.integers(0, len(where), len(where))])) for _ in range(n)]
    return np.quantile(draws, [0.025, 0.975], axis=0)


def _ols(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.linalg.lstsq(x, y, rcond=None)[0]


def fee_study(s: pd.DataFrame) -> dict:
    bands = pd.get_dummies(s.band, dtype=float)[BANDS[:3]]
    x = np.column_stack([bands, _features(s.age, s.value, s.years, False),
                         pd.get_dummies(s.edition, dtype=float), ])
    y = s.y.to_numpy()
    est = _ols(x, y)[:3]
    ci = _boot(s.tm_id.to_numpy(), lambda i: _ols(x[i], y[i])[:3])
    whole = y > np.log(0.2)  # a very small fee may be an unlabelled loan
    strict = _ols(x[whole], y[whole])[:3]

    old, new = s[s.edition <= 2020], s[s.edition > 2020]
    err = {}
    for name, contract in (("value and age", False), ("value, age and contract", True)):
        m = _huber().fit(_features(old.age, old.value, old.years, contract), old.y)
        err[name] = np.abs(new.y - m.predict(_features(new.age, new.value, new.years, contract))).to_numpy()
    a, b = err.values()
    ids = new.tm_id.to_numpy()
    f = FeeModel.fit(old)
    got = f.predict(new.age, new.value, new.years)
    return {
        "sales": len(s), "first_edition": min(EDITIONS), "last_edition": max(EDITIONS),
        "bands": [{"band": b_, "n": int((s.band == b_).sum()),
                   "median_fee_to_value": float(np.exp(s.y[s.band == b_].median())),
                   **({"effect": float(np.expm1(est[j])), "ci": np.expm1(ci[:, j]).tolist(),
                       "effect_without_tiny_fees": float(np.expm1(strict[j]))} if j < 3 else {})}
                  for j, b_ in enumerate(BANDS)],
        "test": {"train_sales": len(old), "test_sales": len(new),
                 "error_without_contract": float(a.mean()), "error_with_contract": float(b.mean()),
                 "gain": float(1 - b.mean() / a.mean()),
                 "gain_ci": _boot(ids, lambda i: 1 - b[i].mean() / a[i].mean(), 1000).tolist(),
                 "range_coverage": float(((new.transfer_fee >= got[:, 1]) & (new.transfer_fee <= got[:, 2])).mean())},
    }


def extension_study(f: pd.DataFrame) -> dict:
    """Value growth of players whose contract was extended, against players at the same age, value and
    contract length who stayed at their club without one."""
    v = _raw("player_valuations", parse_dates=["date"]).sort_values("date")
    v = v.rename(columns={"player_id": "tm_id", "market_value_in_eur": "value"})[["tm_id", "date", "value"]]

    def value(df, years):
        ask = pd.DataFrame({"tm_id": df.tm_id, "date": df.day + pd.DateOffset(years=years), "i": df.index}).sort_values("date")
        got = pd.merge_asof(ask, v, on="date", by="tm_id", tolerance=pd.Timedelta(days=300)).set_index("i").value
        return got.reindex(df.index)

    g = f[f.club_loaned_from.isna()]
    after = g[["tm_id", "edition", "club_name", "until"]].assign(edition=g.edition - 1)
    e = g[g.big5].merge(after, on=["tm_id", "edition", "club_name"], suffixes=("", "_next"))
    val = {k: value(e, k) for k in (-1, 0, 1, 2)}
    ok = (val[0] >= MIN_VALUE) & np.logical_and.reduce([val[k] > 0 for k in (-1, 1, 2)])
    e, val = e[ok], {k: np.log(s[ok].to_numpy()) for k, s in val.items()}
    ext = (e.until_next > e.until).astype(float).to_numpy()
    age = ((e.day - e.dob).dt.days / 365.25).round().clip(18, 35)
    base = np.column_stack([pd.get_dummies(k, dtype=float) for k in
                            (age, e.edition.astype(str), (e.until - e.edition).clip(0, 5))])
    lv = val[0] - np.log(1e7)
    grow = {"before": val[0] - val[-1], "during": val[1] - val[0], "after": val[2] - val[1]}
    controls = {"before": [], "during": [grow["before"]], "after": [grow["before"], grow["during"]]}
    out = {"players_seasons": len(e), "extended": int(ext.sum())}
    ids = e.tm_id.to_numpy()
    for k, y in grow.items():
        x = np.column_stack([ext, lv, lv**2, *controls[k], base])
        b = _ols(x, y)[0]
        ci = _boot(ids, lambda i, x=x, y=y: _ols(x[i], y[i])[0], 200)
        out[k] = {"effect": float(np.expm1(b)), "ci": np.expm1(ci).tolist()}
    return out


def build(force: bool = False) -> tuple[FeeModel, dict]:
    f = squads(force)
    matched, s = f.attrs["matched"], sales(f)
    fees = FeeModel.fit(s)
    return fees, {"squad_match_rate": matched, "years_exponent": float(fees.model.coef_[-1]), "fees": fee_study(s), "extensions": extension_study(f)}
