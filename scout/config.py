"""Paths, data sources and the metric catalogue."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("SCOUT_DATA_DIR", ROOT / "data"))
REPORTS = ROOT / "reports"
WEB = ROOT / "web"

# Pinned, so a rebuild gives the same numbers.
MASTER_COMMIT = os.environ.get("SCOUT_MASTER_COMMIT", "8940299c2c56c2c0932d3caf292336f5e1689893")
_MASTER = f"https://raw.githubusercontent.com/m-mahadi/top5-football-dataset/{MASTER_COMMIT}/data"
MASTER_URL = f"{_MASTER}/master/player_seasons.csv"
EA_URL = f"{_MASTER}/clean/sofifa_players.csv"
# Premier League match data for 2025/26 and the live 2026/27 season. Used only for the forward test.
FPL_URL = "https://raw.githubusercontent.com/olbauday/FPL-Core-Insights/HEAD/data"

# Transfermarkt values and contracts. The five-league export stopped updating in July 2026.
TM_URL = "https://pub-e682421888d945d684bcae8890b0ec20.r2.dev/data"
TM_CONTRACTS_ASOF = "2026-07-06"
PL_COMMIT = "c7d4475bfa815cacd189ce154aff30e30c6879be"
PL_URL = f"https://raw.githubusercontent.com/oladeeayo/pl-catalogue/{PL_COMMIT}/data/2026-27"
OLDEST_VALUE = "2025-12-01"  # older valuations are treated as unknown
PL_CLUBS = {  # our name -> pl-catalogue name, where they differ
    "Leeds United": "Leeds", "Manchester City": "Man City", "Manchester Utd": "Man Utd", "Nottingham": "Nott'm Forest",
    "Tottenham": "Spurs"}
# FIFA 15 to 22 squad files, for the contract end years of that time.
FIFA_URL = ("https://raw.githubusercontent.com/eddwebster/football_analytics/"
            "47cac1ba5c9748b057b7cfa366dd3d7a21d73575/data/fifa/raw")
TODAY = os.environ.get("SCOUT_TODAY", "2026-12-27")  # contract lengths are counted from here

MODEL = os.environ.get("SCOUT_MODEL", "claude-opus-5-6")

SEASONS = ("2024/25", "2025/26")
LATEST = SEASONS[-1]
MIN_MINUTES = 900
SEED = 7
AGE_YEAR = 2026  # ages shown are the age a player reaches in this calendar year

LEAGUES = {
    "ENG-Premier League": "Premier League",
    "ESP-La Liga": "La Liga",
    "ITA-Serie A": "Serie A",
    "GER-Bundesliga": "Bundesliga",
    "FRA-Ligue 1": "Ligue 1",
}

ROLES = {
    "CB": "Centre-back",
    "FB": "Full-back",
    "CM": "Central midfielder",
    "AM": "Winger or attacking midfielder",
    "ST": "Striker",
}


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    kind: str  # "p90": numerator per 90 minutes; "ratio": numerator / denominator
    num: str
    den: str | None = None
    source: str = "ss"  # whose minutes to divide by
    higher_is_better: bool = True
    digits: int = 2
    style: bool = True  # part of the similarity vector
    percent: bool = False


METRICS: tuple[Metric, ...] = (
    Metric("npxg", "Non-penalty xG per 90", "p90", "us_np_xg", source="us"),
    Metric("xa", "Expected assists per 90", "p90", "us_xa", source="us"),
    Metric("shots", "Shots per 90", "p90", "ss_totalShots"),
    Metric("npxg_per_shot", "Non-penalty xG per shot", "ratio", "us_np_xg", "us_shots"),
    Metric("box_shot_share", "Share of shots from inside the box", "ratio",
           "ss_shotsFromInsideTheBox", "ss_totalShots", percent=True),
    Metric("key_passes", "Key passes per 90", "p90", "ss_keyPasses"),
    Metric("xg_buildup", "xG build-up per 90", "p90", "us_xg_buildup", source="us"),
    Metric("dribbles", "Successful dribbles per 90", "p90", "ss_successfulDribbles"),
    Metric("dribble_success", "Dribble success", "ratio", "ss_successfulDribbles", "ss_totalContest",
           percent=True),
    Metric("fouled", "Fouls won per 90", "p90", "ss_wasFouled"),
    Metric("touches", "Touches per 90", "p90", "ss_touches", digits=1),
    Metric("passes", "Passes per 90", "p90", "ss_totalPasses", digits=1),
    Metric("pass_accuracy", "Pass accuracy", "ratio", "ss_accuratePasses", "ss_totalPasses", percent=True),
    Metric("final_third_passes", "Accurate final-third passes per 90", "p90", "ss_accurateFinalThirdPasses"),
    Metric("opp_half_share", "Share of passes in the opposition half", "ratio",
           "ss_totalOppositionHalfPasses", "_half_passes", percent=True),
    Metric("long_ball_share", "Share of passes that are long", "ratio", "ss_totalLongBalls",
           "ss_totalPasses", percent=True),
    Metric("crosses", "Crosses attempted per 90", "p90", "ss_totalCross"),
    Metric("tackles", "Tackles per 90", "p90", "ss_tackles"),
    Metric("interceptions", "Interceptions per 90", "p90", "ss_interceptions"),
    Metric("clearances", "Clearances per 90", "p90", "ss_clearances"),
    Metric("recoveries", "Ball recoveries per 90", "p90", "ss_ballRecovery"),
    Metric("high_regains", "Possession won in the attacking third per 90", "p90", "ss_possessionWonAttThird"),
    Metric("ground_duels_won", "Ground duels won per 90", "p90", "ss_groundDuelsWon"),
    Metric("aerials_won", "Aerial duels won per 90", "p90", "ss_aerialDuelsWon"),
    Metric("aerial_success", "Aerial duel success", "ratio", "ss_aerialDuelsWon", "_aerials", percent=True),
    Metric("dribbled_past", "Times dribbled past per 90", "p90", "ss_dribbledPast", higher_is_better=False),
    Metric("dispossessed", "Dispossessed per 90", "p90", "ss_dispossessed", higher_is_better=False),
    Metric("fouls", "Fouls committed per 90", "p90", "ss_fouls", higher_is_better=False),
)
BY_KEY = {m.key: m for m in METRICS}
STYLE = [m.key for m in METRICS if m.style]
