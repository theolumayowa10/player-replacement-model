"""The scouting engine: every number the app or the language model shows comes from here."""

from __future__ import annotations

from dataclasses import dataclass

import joblib
import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator
from rapidfuzz import fuzz

from . import config as C
from . import data
from .contracts import FeeModel
from .contracts import build as study_contracts
from .data import norm_name
from .projection import TARGETS, Projector, scale
from .similarity import SimilarityModel
from .transfers import MoveModel
from .transfers import evaluate as test_transfers


class Brief(BaseModel):
    """A structured scouting request. Filters are hard limits, priorities set the ranking."""

    model_config = ConfigDict(extra="forbid")

    role: str | None = Field(None, description="One of CB, FB, CM, AM, ST. AM covers wingers.")
    leagues: list[str] = Field(default_factory=list, description="Leagues to search. Empty means all five.")
    min_age: int | None = None
    max_age: int | None = None
    max_value_m: float | None = Field(None, description="Upper limit on market value, in millions of euros.")
    min_height_cm: int | None = None
    foot: str | None = Field(None, description="Left or Right")
    contract_until: int | None = Field(None, description="Contract ends in this year or earlier.")
    available: bool = Field(False, description="Leave out players known to have joined a new club since last season.")
    min_minutes: int = C.MIN_MINUTES
    exclude_clubs: list[str] = Field(default_factory=list)
    like_player: int | None = Field(None, description="player_id of a player to resemble")
    for_club: str | None = Field(None, description="Club he would join. Projections are adjusted for it.")
    priorities: dict[str, int] = Field(default_factory=dict, description="Metric key to weight, 1 to 3")
    limit: int = Field(8, ge=1, le=25)

    @field_validator("role")
    @classmethod
    def _role(cls, v):
        if v is not None and v not in C.ROLES:
            raise ValueError(f"role must be one of {', '.join(C.ROLES)}")
        return v

    @field_validator("foot")
    @classmethod
    def _foot(cls, v):
        if v is not None and v not in ("Left", "Right"):
            raise ValueError("foot must be Left or Right")
        return v

    @field_validator("leagues")
    @classmethod
    def _leagues(cls, v):
        bad = [x for x in v if x not in C.LEAGUES.values()]
        if bad:
            raise ValueError(f"unknown league {bad}; use {list(C.LEAGUES.values())}")
        return v

    @field_validator("priorities")
    @classmethod
    def _priorities(cls, v):
        bad = [k for k in v if k not in C.BY_KEY]
        if bad:
            raise ValueError(f"unknown metric {bad}; use {list(C.BY_KEY)}")
        if any(not 1 <= w <= 3 for w in v.values()):
            raise ValueError("weights must be 1, 2 or 3")
        return v


DEFAULT_PRIORITIES = {
    "CB": {"aerial_success": 2, "interceptions": 2, "ground_duels_won": 1, "pass_accuracy": 1},
    "FB": {"xa": 2, "final_third_passes": 1, "tackles": 2, "interceptions": 1},
    "CM": {"final_third_passes": 2, "recoveries": 2, "xg_buildup": 1, "tackles": 1},
    "AM": {"xa": 2, "npxg": 2, "dribbles": 1, "key_passes": 1},
    "ST": {"npxg": 3, "npxg_per_shot": 1, "xa": 1},
}


NO_CLUB = "Without Club"


def percentiles(level: pd.DataFrame, role: pd.Series) -> pd.DataFrame:
    """Percentile within role, turned so that high is always good."""
    out = pd.DataFrame(index=level.index)
    for k in level.columns:
        signed = level[k] if C.BY_KEY[k].higher_is_better else -level[k]
        out[k] = (signed.groupby(role).rank(pct=True) * 100).round()
    return out


def _money(eur: float) -> float:
    m = eur / 1e6
    return round(m) if m >= 10 else round(m, 1)


@dataclass
class Engine:
    players: pd.DataFrame  # latest season, one row per player
    level: pd.DataFrame  # value each metric is ranked on: projected where there is a projection
    pct: pd.DataFrame  # percentile of that level within role, 100 is always best
    proj: pd.DataFrame
    sim: SimilarityModel
    projector: Projector
    move: MoveModel
    transfer_report: dict
    contract_report: dict

    # --- building -----------------------------------------------------------------------------
    @classmethod
    def build(cls, df: pd.DataFrame, projector: Projector | None = None) -> "Engine":
        projector = projector or Projector.fit(df)
        sim = SimilarityModel.fit(df)
        players = df[df.season == C.LATEST].reset_index(drop=True)
        proj = projector.predict(players)
        level = players[C.STYLE].astype(float).copy()
        level[TARGETS] = proj[TARGETS]
        report = test_transfers(df, projector.chosen, projector.floor)
        move = MoveModel.fit(df, projector.chosen, report)
        fees, contracts = study_contracts()
        players = cls.add_contracts(players, fees)
        return cls(players, level, percentiles(level, players.role), proj, sim, projector, move, report, contracts)

    @staticmethod
    def add_contracts(p: pd.DataFrame, fees: FeeModel) -> pd.DataFrame:
        """Contract state today, and the fee that value, age and contract length point to."""
        today = pd.Timestamp(C.TODAY)
        ends = pd.to_datetime(p.contract)
        free = p.club_now.eq(NO_CLUB).fillna(False).astype(bool)
        p = p.assign(years_left=((ends - today).dt.days / 365.25).round(1),
                     contract_state=np.select([free, ends.isna(), ends < today], ["free", "unknown", "ended"], "current"),
                     contract_end=ends.dt.year.where(~free, int(C.TM_CONTRACTS_ASOF[:4])))
        p.loc[p.contract_state != "current", "years_left"] = np.nan
        p[["fee", "fee_lo", "fee_hi"]] = np.nan
        ok = p.years_left.notna() & p.value_eur.gt(0)
        p.loc[ok, ["fee", "fee_lo", "fee_hi"]] = fees.predict(C.AGE_YEAR - p.born[ok], p.value_eur[ok], p.years_left[ok])
        return p

    def at_club(self, club: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Projections and percentiles if every player joined `club`."""
        if club not in self.move.style.league.index:
            raise KeyError(f"{club} was not in the top five leagues in {C.LATEST}.")
        shift = self.move.shift(self.players, club)
        proj = pd.DataFrame(index=self.players.index)
        stays = self.players.clubs.str.split(" / ").str[0] == club
        for t in TARGETS:
            p = np.maximum(self.proj[t] + shift[t], 0)
            w = np.where(stays, self.projector.width[t], self.move.width[t]) * scale(p, self.projector.floor[t])
            proj[t], proj[t + "_lo"], proj[t + "_hi"] = p, np.maximum(p - w, 0), p + w
        pct = self.pct.copy()
        pct[TARGETS] = percentiles(proj[TARGETS], self.players.role)
        return proj, pct

    @classmethod
    def load(cls, rebuild: bool = False) -> "Engine":
        path = C.DATA / "engine.joblib"
        if path.exists() and not rebuild:
            return joblib.load(path)
        eng = cls.build(data.load())
        joblib.dump(eng, path)
        return eng

    # --- lookups ------------------------------------------------------------------------------
    def row(self, player_id: int) -> int:
        hit = self.players.index[self.players.player_id == player_id]
        if len(hit) == 0:
            raise KeyError(f"No player with id {player_id} played {C.MIN_MINUTES}+ minutes in {C.LATEST}.")
        return int(hit[0])

    def find(self, name: str, limit: int = 5) -> list[dict]:
        q = norm_name(name)
        if not q:
            return []
        def score(n: str) -> float:
            n = norm_name(n)
            if q == n:
                return 101
            if q in n.split() or (" " in q and q in n):
                return 95
            return fuzz.WRatio(q, n) * 0.93
        s = self.players.player.map(score)
        top = s[s >= 78].sort_values(ascending=False, kind="stable").head(limit)
        return [{**self.card(i), "match": round(float(v))} for i, v in top.items()]

    def card(self, i: int) -> dict:
        r = self.players.loc[i]
        opt = lambda v, f=int: None if pd.isna(v) else f(v)  # noqa: E731
        return {
            "id": int(r.player_id), "name": r.player, "clubs": r.clubs, "league": r.league,
            "role": r.role, "role_source": r.role_source, "age": int(C.AGE_YEAR - r.born), "minutes": int(r.minutes),
            "value_m": opt(r.value_eur, lambda v: round(float(v) / 1e6, 1)), "contract_end": opt(r.contract_end),
            "value_date": opt(r.value_date, str), "contract_date": opt(r.contract, str),
            "contract_state": r.contract_state, "years_left": opt(r.years_left, float),
            "fee_m": None if pd.isna(r.fee) else [_money(x) for x in (r.fee, r.fee_lo, r.fee_hi)],
            "club_now": opt(r.club_now, str),
            "height_cm": opt(r.height_cm), "foot": opt(r.foot, str),
        }

    def stats(self, i: int, keys: list[str] | None = None, view=None) -> dict:
        proj, pct = view or (self.proj, self.pct)
        out = {}
        for k in keys or C.STYLE:
            v = self.players.at[i, k]
            if pd.isna(v):
                continue
            out[k] = {"value": round(float(v), 4), "pct": int(pct.at[i, k])}
            if k in TARGETS:
                out[k]["next"] = [round(float(proj.at[i, c]), 3) for c in (k, k + "_lo", k + "_hi")]
        return out

    def profile(self, player_id: int, for_club: str | None = None) -> dict:
        i = self.row(player_id)
        return {**self.card(i), "stats": self.stats(i, view=self.at_club(for_club) if for_club else None)}

    # --- search -------------------------------------------------------------------------------
    def search(self, brief: Brief) -> dict:
        p = self.players
        like = self.row(brief.like_player) if brief.like_player is not None else None
        role = brief.role or (p.role[like] if like is not None else None)
        age = C.AGE_YEAR - p.born
        view = self.at_club(brief.for_club) if brief.for_club else (self.proj, self.pct)
        steps = []  # how many players each filter leaves

        keep = pd.Series(True, index=p.index)

        def cut(label: str, mask: pd.Series, known: pd.Series | None = None):
            nonlocal keep
            unknown = int((keep & ~known).sum()) if known is not None else 0
            keep = keep & mask
            steps.append({"filter": label, "left": int(keep.sum()), "dropped_unknown": unknown})

        if role:
            cut(C.ROLES[role], p.role == role)
        if brief.leagues:
            cut(", ".join(brief.leagues), p.league.isin(brief.leagues))
        if brief.min_age is not None:
            cut(f"Aged {brief.min_age} or over", age >= brief.min_age)
        if brief.max_age is not None:
            cut(f"Aged {brief.max_age} or under", age <= brief.max_age)
        if brief.min_minutes > C.MIN_MINUTES:
            cut(f"{brief.min_minutes}+ minutes", p.minutes >= brief.min_minutes)
        if brief.max_value_m is not None:
            cut(f"Value up to €{brief.max_value_m:g}m", p.value_eur <= brief.max_value_m * 1e6, p.value_eur.notna())
        if brief.min_height_cm is not None:
            cut(f"{brief.min_height_cm} cm or taller", p.height_cm >= brief.min_height_cm, p.height_cm.notna())
        if brief.foot:
            cut(f"{brief.foot}-footed", p.foot == brief.foot, p.foot.notna())
        if brief.contract_until is not None:
            cut(f"Contract to {brief.contract_until} or earlier", p.contract_end <= brief.contract_until,
                p.contract_end.notna())
        if brief.exclude_clubs:
            bad = {norm_name(c) for c in brief.exclude_clubs}
            cut("Excluded clubs", ~p.clubs.map(lambda s: any(norm_name(x) in bad for x in s.split(" / "))))
        if brief.available:
            cut("Has not changed club since", p.club_now.isna() | p.contract_state.eq("free"))
        if brief.for_club:
            there = p.clubs.map(lambda s: brief.for_club in s.split(" / ")) | p.club_now.eq(brief.for_club).fillna(False)
            cut(f"Not already at {brief.for_club}", ~there.astype(bool))
        if like is not None:
            keep[like] = False

        # A plain "plays like" search is about style alone. A replacement also has to produce.
        defaults = DEFAULT_PRIORITIES.get(role or "", {}) if like is None or brief.for_club else {}
        weights = brief.priorities or defaults
        parts = []
        fit = sim = None
        if weights:
            w = pd.Series(weights, dtype=float)
            sub = view[1][list(w.index)]
            fit = sub.fillna(50).mul(w).sum(axis=1) / w.sum()
            parts.append(fit)
        if like is not None:
            sim = pd.Series(np.clip(self.sim.vectors @ self.sim.vectors[like], 0, 1) * 100, index=p.index)
            parts.append(sim)
        score = sum(parts) / len(parts) if parts else p.minutes.rank(pct=True) * 100
        order = (pd.DataFrame({"s": score[keep], "id": p.player_id[keep]})
                 .sort_values(["s", "id"], ascending=[False, True]).index[: brief.limit])
        show = list(weights) or DEFAULT_PRIORITIES.get(role or "", {"npxg": 1, "xa": 1})
        results = []
        for i in order:
            r = {**self.card(i), "score": round(float(score[i]), 1), "stats": self.stats(i, list(show), view)}
            if sim is not None:
                r["similarity"] = int(round(float(sim[i])))
            if fit is not None:
                r["output"] = int(round(float(fit[i])))
            results.append(r)
        return {"matching": int(keep.sum()), "pool": len(p), "steps": steps, "weights": dict(weights),
                "used_default_priorities": not brief.priorities and bool(weights), "results": results}
