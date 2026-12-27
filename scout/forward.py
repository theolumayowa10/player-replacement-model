"""Forward test: score the projections on 2026/27 Premier League matches.

The new season comes from another provider, so each statistic has to earn its place. It is tested
only if the provider fills it in, and only if its 2025/26 version agrees with the training data for
the same players (correlation of 0.9 or more). Any constant difference in counting is removed with a
factor measured on 2025/26, before looking at 2026/27.
"""

from __future__ import annotations

import urllib.error
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from rapidfuzz import fuzz

from . import config as C
from .data import PENALTY_XG, fetch, norm_name
from .projection import TARGETS, LastSeason, Projector
from .util import boot_ci

COLUMNS = {"npxg": "npxg", "xa": "xa", "key_passes": "chances_created", "dribbles": "successful_dribbles",
           "final_third_passes": "final_third_passes", "tackles": "tackles",
           "interceptions": "interceptions", "aerials_won": "aerial_duels_won"}
MIN_AGREEMENT = 0.9


def load_season(season: str, force: bool = False) -> tuple[pd.DataFrame, int]:
    """Per-90 rates for one Premier League season, e.g. "2026-2027"."""
    base, d = f"{C.FPL_URL}/{season}", C.DATA / "raw" / season
    players = pd.read_csv(fetch(f"{base}/players.csv", d / "players.csv", force))

    def week(gw: int):
        url = f"{base}/By%20Tournament/Premier%20League/GW{gw}/playermatchstats.csv"
        try:
            return pd.read_csv(fetch(url, d / f"gw{gw}.csv", force))
        except (urllib.error.HTTPError, pd.errors.EmptyDataError):
            return pd.DataFrame()

    with ThreadPoolExecutor(8) as pool:
        weeks = [w for w in pool.map(week, range(1, 39)) if not w.empty]
    m = pd.concat(weeks).drop_duplicates(["player_id", "match_id"])
    m = m[m.minutes_played > 0]
    pens = m.penalties_scored.fillna(0) + m.penalties_missed.fillna(0)
    m = m.assign(npxg=(m.xg.fillna(0) - PENALTY_XG * pens).clip(lower=0))
    regular = m[m.minutes_played > 45]
    # xA and xG are blank when a player had none, so those two are judged on having any values.
    blank = {t for t, c in COLUMNS.items()
             if regular[c].isna().mean() > (0.6 if t in ("npxg", "xa") else 0.2)}
    tot = m.groupby("player_id")[["minutes_played", *COLUMNS.values()]].sum()
    out = pd.DataFrame({"minutes": tot.minutes_played})
    for t, c in COLUMNS.items():
        out[t] = np.nan if t in blank else tot[c] / tot.minutes_played * 90
    out = out.join(players.set_index("player_id")[["first_name", "second_name", "web_name"]])
    return out.reset_index(), len(weeks)


def match_names(cur: pd.DataFrame, last: pd.DataFrame) -> pd.Series:
    """Map the other provider's ids to player ids. Only unambiguous matches are kept."""
    known = [(pid, set(norm_name(n).split()), norm_name(n)) for pid, n in zip(last.player_id, last.player)]
    out = {}
    for r in cur.itertuples():
        full = norm_name(f"{r.first_name} {r.second_name}")
        words, web = set(full.split()), norm_name(str(r.web_name))
        hits = {pid for pid, _, n in known if n == full}
        hits = hits or {pid for pid, w, _ in known if len(w) > 1 and (w <= words or words <= w)}
        hits = hits or {pid for pid, w, n in known
                        if len(w) == 1 and n in (web, norm_name(str(r.first_name)))}
        hits = hits or {pid for pid, _, n in known if fuzz.ratio(n, full) >= 92}
        if len(hits) == 1:
            out[r.player_id] = hits.pop()
    s = pd.Series(out)
    return s[~s.duplicated(keep=False)]


def _aligned(season: str, last: pd.DataFrame, min_minutes: int, force: bool):
    cur, weeks = load_season(season, force)
    cur = cur[cur.minutes >= min_minutes]
    ids = match_names(cur, last)
    cur = cur[cur.player_id.isin(ids.index)].assign(pid=lambda x: x.player_id.map(ids)).set_index("pid")
    return cur, last.set_index("player_id").loc[cur.index], weeks


def evaluate(df: pd.DataFrame, proj: Projector, min_minutes: int = C.MIN_MINUTES, force: bool = False) -> dict:
    last = df[df.season == C.LATEST].reset_index(drop=True)
    ref, ours, _ = _aligned("2025-2026", last[last.league == "Premier League"], min_minutes, force)
    cur, prev, weeks = _aligned("2026-2027", last, min_minutes, force)
    P = proj.predict(prev)
    out = {"gameweeks": weeks, "players": len(cur), "minimum_minutes": min_minutes,
           "provider_check_players": len(ref), "targets": {}, "not_testable": {}}
    for t in TARGETS:
        if cur[t].isna().any() or ref[t].isna().any():
            out["not_testable"][t] = "The 2026/27 source does not fill in this statistic."
            continue
        agree = float(np.corrcoef(ref[t], ours[t])[0, 1])
        if agree < MIN_AGREEMENT:
            out["not_testable"][t] = f"The two providers count it differently (2025/26 correlation {agree:.2f})."
            continue
        factor = float(ours[t].sum() / ref[t].sum())
        y, p = cur[t].to_numpy(float) * factor, P[t].to_numpy(float)
        base = LastSeason().fit(prev, y, t).predict(prev)
        gain = np.abs(y - base) - np.abs(y - p)
        b = float(np.abs(y - base).mean())
        lo, hi = boot_ci(gain)
        out["targets"][t] = {
            "model": proj.chosen[t], "provider_agreement": agree, "provider_factor": factor,
            "mae": float(np.abs(y - p).mean()), "mae_last_season": b,
            "improvement_on_last_season": float(gain.mean() / b), "improvement_ci": [lo / b, hi / b],
            "bias": float((p - y).mean()),
            "correlation": float(np.corrcoef(p, y)[0, 1]),
            "correlation_last_season": float(np.corrcoef(base, y)[0, 1]),
            "interval_coverage": float(((y >= P[t + "_lo"]) & (y <= P[t + "_hi"])).mean()),
        }
    return out
