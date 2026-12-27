"""Download, clean and validate the source data.

The published master table has one row per player, season and club. A player who changed club
mid-season appears twice, but the SofaScore and Understat totals on both rows cover the whole
season in one league. Dividing them by one club's minutes inflates every per-90 figure, so this
module rebuilds one row per player-season and divides each source by its own minutes.
"""

from __future__ import annotations

import logging
import re
import unicodedata
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C

log = logging.getLogger(__name__)


PENALTY_XG = 0.79


class DataError(RuntimeError):
    """The source data broke an assumption the models rely on."""


def fetch(url: str, path: Path, force: bool = False) -> Path:
    if path.exists() and not force:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    # Some hosts refuse urllib's default agent.
    req = urllib.request.Request(url, headers={"User-Agent": "data-download/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        tmp.write_bytes(r.read())
    tmp.replace(path)
    return path


def load_master(force: bool = False) -> pd.DataFrame:
    path = fetch(C.MASTER_URL, C.DATA / "raw" / "player_seasons.csv", force)
    return pd.read_csv(path, low_memory=False)


def norm_name(s: str) -> str:
    s = s.replace("ø", "o").replace("Ø", "O").replace("ł", "l").replace("đ", "d").replace("ı", "i").replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]+", " ", s).strip()


ROLE_OF = {
    "CB": "CB", "RB": "FB", "LB": "FB", "RWB": "FB", "LWB": "FB", "CDM": "CM", "CM": "CM",
    "CAM": "AM", "RM": "AM", "LM": "AM", "LW": "AM", "RW": "AM", "ST": "ST", "CF": "ST",
}


def fill_xg(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Use SofaScore's xG and xA where the Understat name join failed (Martin Odegaard, for one).

    The two models agree closely on players who have both, and that agreement is reported.
    """
    df = df.copy()
    ss_npxg = (df.ss_expectedGoals.fillna(0) - PENALTY_XG * df.ss_penaltiesTaken.fillna(0)).clip(lower=0)
    has = df.us_minutes.gt(0)
    check = has & df.ss_minutesPlayed.ge(C.MIN_MINUTES) & (df.us_minutes / df.ss_minutesPlayed).between(.95, 1.05)
    use = ~has & (df.ss_expectedGoals.notna() | df.ss_totalShots.eq(0)) & df.ss_expectedAssists.notna()
    report = {
        "rows_filled": int(use.sum()),
        "npxg_correlation": float(np.corrcoef(ss_npxg[check], df.us_np_xg[check])[0, 1]),
        "xa_correlation": float(np.corrcoef(df.ss_expectedAssists[check], df.us_xa[check])[0, 1]),
    }
    df["xg_source"] = np.where(has, "Understat", np.where(use, "SofaScore", ""))
    df.loc[use, "us_np_xg"] = ss_npxg[use]
    df.loc[use, "us_xa"] = df.ss_expectedAssists[use]
    df.loc[use, "us_shots"] = df.ss_totalShots[use]
    df.loc[use, "us_minutes"] = df.ss_minutesPlayed[use]
    return df[df.xg_source != ""], report


def one_row_per_season(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Collapse club stints into player-seasons and drop rows whose sources disagree."""
    df = raw[~raw.pos.fillna("").str.contains("GK")].copy()
    audit = {"rows_in": len(raw), "outfield_rows": len(df)}
    regular = df.playing_time_min.ge(C.MIN_MINUTES)
    audit["stints_900_minutes"] = int(regular.sum())
    audit["stints_900_minutes_without_sofascore"] = int((regular & df.ss_player_id.isna()).sum())
    df = df[df.ss_player_id.notna() & df.ss_minutesPlayed.gt(0)]
    df, audit["xg_fallback"] = fill_xg(df)

    df["season"] = df.season_label
    df["player_id"] = df.ss_player_id.astype(int)
    df = df.sort_values("playing_time_min", ascending=False)
    groups = df.groupby(["season", "player_id"], sort=False)
    stints = groups.agg(
        clubs=("team", lambda s: " / ".join(dict.fromkeys(s))),
        n_clubs=("team", "nunique"),
        stint_minutes=("playing_time_min", "sum"), births=("born", "nunique"),
    )
    # First row is the club with most minutes.
    out = groups.first().join(stints).reset_index()
    audit["player_seasons"] = len(out)
    audit["multi_club_player_seasons"] = int((out.n_clubs > 1).sum())

    out["minutes"] = out.ss_minutesPlayed
    ratio = out.us_minutes / out.ss_minutesPlayed
    share = out.minutes / out.stint_minutes
    # Two people can share a name, so the minutes have to match the clubs' own count too. A move
    # between leagues is the one good reason for a source to show fewer.
    agree = (ratio.between(0.85, 1.15) & out.births.eq(1) & out.n_clubs.le(2) & share.le(1.15)
             & (share.ge(0.85) | out.n_clubs.gt(1)))
    enough = out.minutes.ge(C.MIN_MINUTES)
    audit["dropped_sources_disagree"] = int((~agree & enough).sum())
    out = out[agree & enough].copy()
    audit["player_seasons_900_minutes"] = len(out)
    return out, audit


def add_metrics(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["_aerials"] = df.ss_aerialDuelsWon + df.ss_aerialLost
    # The two half totals include crosses, which total passes leaves out.
    df["_half_passes"] = df.ss_totalOwnHalfPasses + df.ss_totalOppositionHalfPasses
    for m in C.METRICS:
        if m.kind == "p90":
            mins = df.us_minutes if m.source == "us" else df.ss_minutesPlayed
            df[m.key] = df[m.num] / mins * 90
        else:
            df[m.key] = df[m.num] / df[m.den].where(df[m.den] > 0)
            df[m.key + "_n"] = df[m.den]
    df["exposure"] = df.minutes / 90
    return df


def _height_cm(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype("string").str.extract(r"^(\d{3})cm")[0], errors="coerce")


KEEP = ["season", "player_id", "player", "clubs", "n_clubs", "league", "nation", "pos", "age", "born",
        "minutes", "exposure", "role", "role_source", "height_cm", "foot", "tm_id", "value_eur", "value_date",
        "contract", "contract_asof", "club_now", "top_speed", "xg_source"]


def build(force: bool = False) -> tuple[pd.DataFrame, dict]:
    from . import ea, market
    from .roles import assign_roles

    raw = load_master(force)
    df, audit = one_row_per_season(raw)
    df, audit["ea_join"] = ea.attach(df, force)
    df, audit["market_join"] = market.attach(df, force)
    df = add_metrics(df)
    df["league"] = df.league.map(C.LEAGUES)
    df["height_cm"] = df.tm_height_cm.fillna(_height_cm(df.ea_height))
    df["foot"] = df.tm_foot.map({"left": "Left", "right": "Right"}).fillna(df.ea_foot)
    for c in ("value_eur", "value_date", "contract", "contract_asof"):
        df[c] = df["tm_" + c]
    df["top_speed"] = df.ss_topSpeed
    df["role_label"] = df.ea_best_position.map(ROLE_OF)
    df, role_report = assign_roles(df)
    audit["roles"] = role_report
    counts = [m.key + "_n" for m in C.METRICS if m.kind == "ratio"]
    df = df[KEEP + [m.key for m in C.METRICS] + counts].reset_index(drop=True)
    validate(df)
    audit["by_season"] = df.season.value_counts().to_dict()
    audit["in_both_seasons"] = int(df.groupby("player_id").season.nunique().eq(2).sum())
    return df, audit


def validate(df: pd.DataFrame) -> None:
    """Fail loudly rather than score players on broken inputs."""
    problems = []
    if df.duplicated(["season", "player_id"]).any():
        problems.append("duplicate player-seasons")
    if set(df.season) != set(C.SEASONS):
        problems.append(f"unexpected seasons {sorted(set(df.season))}")
    if set(df.league.dropna()) != set(C.LEAGUES.values()) or df.league.isna().any():
        problems.append("unexpected leagues")
    if df.groupby("season").size().min() < 1000:
        problems.append("fewer than 1,000 player-seasons in a season")
    if not df.role.isin(C.ROLES).all():
        problems.append("missing role")
    if not df.age.between(14, 45).all():
        problems.append("implausible age")
    for m in C.METRICS:
        v = df[m.key]
        if np.isinf(v).any() or (v < 0).any():
            problems.append(f"{m.key}: negative or infinite")
        if m.percent and (v > 1).any():
            problems.append(f"{m.key}: above 100%")
        if v.isna().mean() > 0.05:
            problems.append(f"{m.key}: {v.isna().mean():.0%} missing")
    if problems:
        raise DataError("; ".join(problems))


def load(force: bool = False) -> pd.DataFrame:
    """Cached clean table, built on first use."""
    path = C.DATA / "players.pkl"
    if path.exists() and not force:
        return pd.read_pickle(path)
    df, audit = build(force)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_pickle(path)
    from .util import write_json

    write_json(C.REPORTS / "data_audit.json", audit)
    return df
