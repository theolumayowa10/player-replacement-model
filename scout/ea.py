"""Join EA FC values, contracts, height, foot and position to players, strictly.

The published table joins these on surname and age, which gives some players another man's record:
Fermin Lopez of Barcelona carried Fer Lopez's value of 7m euros. This join asks for a compatible
full name, a birth year within one, and the same club unless the full name is unique. Players
without a clear match are left blank.
"""

from __future__ import annotations

import pandas as pd

from . import config as C
from .data import fetch, norm_name

CLUBS = {  # FBref name -> SoFIFA name, where one does not contain the other
    "PSG": "Paris Saint-Germain", "Paris": "Paris FC", "Lyon": "Olympique Lyonnais", "Gladbach": "Borussia Mönchengladbach",
    "Bayern Munich": "FC Bayern München", "Manchester Utd": "Manchester United", "Wolves": "Wolverhampton Wanderers",
    "Celta Vigo": "RC Celta", "Rennes": "Stade Rennais FC", "Brest": "Stade Brestois 29", "Inter": "Inter", "Milan": "AC Milan",
}


def _same_club(ours: str, theirs: str) -> bool:
    if ours in CLUBS:
        return norm_name(CLUBS[ours]) == norm_name(theirs)
    a, b = set(norm_name(ours).split()), set(norm_name(theirs).split())
    return a <= b


def _names_fit(ours: list[str], theirs: list[str]) -> str | None:
    """"full", "initial" or None."""
    if not ours or not theirs:
        return None
    if len(theirs[0]) == 1 and len(theirs) > 1:
        ok = ours[0][0] == theirs[0] and len(ours) > 1 and set(theirs[1:]) <= set(ours[1:])
        return "initial" if ok else None
    a, b = set(ours), set(theirs)
    if a == b or (len(a & b) >= 2 and (a <= b or b <= a)):
        return "full"
    return "initial" if len(a) == 1 and a <= b or len(b) == 1 and b <= a else None


def load(force: bool = False) -> pd.DataFrame:
    ea = pd.read_csv(fetch(C.EA_URL, C.DATA / "raw" / "sofifa_players.csv", force), low_memory=False)
    ea["club"] = ea.team.str.split("\n").str[0].str.strip()
    ea["words"] = ea.player.map(lambda s: norm_name(s).split())
    return ea.drop_duplicates(["player", "birth_year", "club"]).reset_index(drop=True)


def match(players: pd.DataFrame, ea: pd.DataFrame) -> tuple[dict[int, int], dict]:
    """player_id -> row in `ea`. `players` has player_id, player, born and clubs (a set)."""
    index: dict[str, set[int]] = {}
    for i, words in enumerate(ea.words):
        for w in words:
            index.setdefault(w, set()).add(i)
    found = {}
    for r in players.itertuples():
        words = norm_name(r.player).split()
        cands = set().union(*(index.get(w, set()) for w in words)) if words else set()
        fits = []
        for i in cands:
            kind = _names_fit(words, ea.words[i])
            if kind and abs(ea.birth_year[i] - r.born) <= 1:
                fits.append((i, kind, any(_same_club(c, ea.club[i]) for c in r.clubs)))
        same = [i for i, _, club in fits if club]
        full = [i for i, kind, _ in fits if kind == "full"]
        pick = same if same else full
        if len(pick) == 1:
            found[r.player_id] = pick[0]
    uses = pd.Series(list(found.values())).value_counts()
    clash = set(uses[uses > 1].index)
    found = {p: i for p, i in found.items() if i not in clash}
    return found, {"players": len(players), "matched": len(found), "shared_records_dropped": len(clash)}


def attach(df: pd.DataFrame, force: bool = False) -> tuple[pd.DataFrame, dict]:
    ea = load(force)
    who = df.sort_values("season").groupby("player_id").agg(
        player=("player", "last"), born=("born", "last"),
        clubs=("clubs", lambda s: {c for x in s for c in x.split(" / ")})).reset_index()
    found, report = match(who, ea)
    pos = df.player_id.map(found)
    cols = {"value_eur": "value_eur", "contract_end": "contract_end", "height": "height", "foot": "foot",
            "best_position": "best_position"}
    df = df.copy()
    for src, dst in cols.items():
        df["ea_" + dst] = pos.map(ea[src])
    both = df.ea_value_eur.notna() & df.fifa_value_eur.notna()
    report["published_join_disagreed"] = int(
        (df.ea_value_eur[both] != df.fifa_value_eur[both]).groupby(df.player_id[both]).any().sum())
    report["published_join_not_confirmed"] = int(
        (df.ea_value_eur.isna() & df.fifa_value_eur.notna()).groupby(df.player_id).any().sum())
    return df, report
