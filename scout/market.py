"""Transfermarkt market values and contract end dates, joined to players strictly.

Two snapshots. The open transfermarkt-datasets export covers all five leagues to June 2026 and has
stopped updating. pl-catalogue has October 2026 values for everyone in the Premier League this season,
and wins where it has the player. The date of every value is kept, because it matters.

A Transfermarkt value is a published estimate of what a player is worth. It is not a fee.
"""

from __future__ import annotations

import pandas as pd

from . import config as C
from .data import fetch, norm_name
from .ea import _names_fit

# Players listed under a different first name. Birth year and club still have to agree.
ALIASES = {
    "Nicolás Paz": "Nico Paz", "Yehor Yarmoliuk": "Yegor Yarmolyuk", "Daniel Vivian": "Dani Vivian",
    "Heorhii Tsitaishvili": "Giorgi Tsitaishvili", "Albert Guðmundsson": "Albert Gudmundsson",
    "Daniel Ballard": "Dan Ballard", "Javier Guerra": "Javi Guerra", "Dimitris Giannoulis": "Dimitrios Giannoulis",
    "Elif Elmas": "Eljif Elmas", "Emi Buendía": "Emiliano Buendía", "Vinicius Souza": "Vini Souza",
    "Francesco Esposito": "Pio Esposito", "Max Kilman": "Maximilian Kilman", "Mbwana Samatta": "Ally Samatta",
    "Daniel Parejo": "Dani Parejo", "Hannes Behrens": "Hennes Behrens", "Roberto Navarro": "Robert Navarro",
    "Joshua King": "Josh King", "Francisco Perez": "Fran Pérez", "Joakim Mæhle": "Joakim Maehle",
    "Andy Robertson": "Andrew Robertson", "Ifechukwu Ogbus": "Bruno Ogbus", "Rafel Obrador": "Rafa Obrador",
    "Ezequiél Fernández": "Equi Fernández", "Dani Carvajal": "Daniel Carvajal",
}


def _raw(name: str, force: bool = False, **kw) -> pd.DataFrame:
    return pd.read_csv(fetch(f"{C.TM_URL}/{name}.csv.gz", C.DATA / "raw" / f"tm_{name}.csv.gz", force),
                       low_memory=False, **kw)


def load(force: bool = False) -> pd.DataFrame:
    """One row per Transfermarkt player active in 2025/26 or later."""
    tm = _raw("players", force)
    tm = tm[(tm.last_season >= 2025) & tm.name.notna() & tm.date_of_birth.notna()]
    tm = tm.set_index("player_id")
    out = pd.DataFrame({
        "name": tm.name, "words": tm.name.map(lambda s: norm_name(s).split()),
        "birth_year": tm.date_of_birth.str[:4].astype(int), "dob": tm.date_of_birth.str[:10],
        "club_id": tm.current_club_id, "club_now": tm.current_club_name,
        "contract": tm.contract_expiration_date.str[:10],
        "height_cm": tm.height_in_cm, "foot": tm.foot,
    })
    vals = _raw("player_valuations", force).sort_values("date").groupby("player_id").tail(1).set_index("player_id")
    out["value_eur"], out["value_date"] = vals.market_value_in_eur, vals.date
    out["contract_asof"] = C.TM_CONTRACTS_ASOF

    # Every club a player has been at since summer 2024, to check the name match against.
    moves = _raw("transfers", force)
    moves = moves[moves.transfer_date.ge("2024-06-01") & moves.player_id.isin(out.index)]
    clubs = {p: {c} for p, c in out.club_id.items()}
    for p, a, b in zip(moves.player_id, moves.from_club_id, moves.to_club_id):
        clubs[p] |= {a, b}
    out["club_ids"] = pd.Series(clubs)
    recent = moves[moves.transfer_date.between("2026-05-15", C.TM_CONTRACTS_ASOF)].sort_values("transfer_date")
    out["moved_to"] = pd.Series({p: (a, b) for p, a, b in zip(recent.player_id, recent.to_club_id, recent.to_club_name)},
                                dtype=object)

    pl = pd.read_csv(fetch(f"{C.PL_URL}/market.csv", C.DATA / "raw" / "pl_market.csv", force))
    names = pd.read_csv(fetch(f"{C.PL_URL}/clubs.csv", C.DATA / "raw" / "pl_clubs.csv", force)).set_index("club_id").name
    pl = pl.sort_values("fetch_date").drop_duplicates("tm_id", keep="last").set_index("tm_id")
    pl = pl[pl.index.isin(out.index)]
    out.loc[pl.index, "value_eur"] = pl.market_value_eur
    out.loc[pl.index, "value_date"] = pl.fetch_date
    known = pl.index[pl.contract_until.notna()]
    out.loc[known, "contract"] = pl.contract_until[known]
    out.loc[known, "contract_asof"] = pl.fetch_date[known]
    out.loc[pl.index, "club_now"] = pl.source_club.map(names)
    out["in_pl"] = out.index.isin(pl.index)
    out["value_eur"] = out.value_eur.where(out.value_date.ge(C.OLDEST_VALUE))
    out["value_date"] = out.value_date.where(out.value_eur.notna())
    return out


def match(players: pd.DataFrame, tm: pd.DataFrame) -> tuple[dict[int, int], dict[str, int], dict]:
    """player_id -> Transfermarkt id. Club names differ between sources, so the club map is learned
    from players whose full name and birth year are unique, then every match must agree with it."""
    index: dict[str, set[int]] = {}
    for i, words in tm.words.items():
        for w in words:
            index.setdefault(w, set()).add(i)
    cands = {}
    for r in players.itertuples():
        words = norm_name(r.player).split()
        hits = set().union(*(index.get(w, set()) for w in words)) if words else set()
        cands[r.player_id] = [(i, k) for i in hits
                              if abs(tm.birth_year[i] - r.born) <= 1 and (k := _names_fit(words, tm.words[i]))]
    votes: dict[str, dict[int, int]] = {}
    for r in players.itertuples():
        full = [i for i, k in cands[r.player_id] if k == "full"]
        if len(full) == 1:
            for club in r.clubs:
                for cid in tm.club_ids[full[0]]:
                    votes.setdefault(club, {})[cid] = votes.setdefault(club, {}).get(cid, 0) + 1
    club_of = {club: max(v, key=v.get) for club, v in votes.items()}

    found, no_club = {}, 0
    for r in players.itertuples():
        ids = {club_of.get(c) for c in r.clubs}
        same = [i for i, _ in cands[r.player_id] if ids & tm.club_ids[i]]
        exact = [i for i in same if norm_name(r.player).split() == tm.words[i]]
        if len(same) != 1 and len(exact) == 1:
            same = exact
        if len(same) == 1:
            found[r.player_id] = same[0]
        elif cands[r.player_id] and not same:
            no_club += 1
    uses = pd.Series(list(found.values()), dtype="int64").value_counts()
    clash = set(uses[uses > 1].index)
    found = {p: i for p, i in found.items() if i not in clash}
    return found, club_of, {"players": len(players), "matched": len(found), "right_name_wrong_club": no_club,
                            "shared_records_dropped": len(clash)}


def attach(df: pd.DataFrame, force: bool = False) -> tuple[pd.DataFrame, dict]:
    tm = load(force)
    who = df.sort_values("season").groupby("player_id").agg(
        player=("player", lambda s: ALIASES.get(s.iloc[-1], s.iloc[-1])), born=("born", "last"),
        clubs=("clubs", lambda s: {c for x in s for c in x.split(" / ")})).reset_index()
    found, club_of, report = match(who, tm)
    df = df.copy()
    df["tm_id"] = df.player_id.map(found)
    for c in ("value_eur", "value_date", "contract", "contract_asof", "height_cm", "foot"):
        df["tm_" + c] = df.tm_id.map(tm[c])
    # Where he has gone since. Premier League squads are from October. Elsewhere a move counts only if
    # the export records it, because the club it lists can be a season out of date.
    ours = {cid: club for club, cid in club_of.items()}
    pl_ours = {v: k for k, v in C.PL_CLUBS.items()}
    now_at, unsure = [], []
    for i, clubs, season in zip(df.tm_id, df.clubs.str.split(" / "), df.season):
        if i not in tm.index or season != C.LATEST:
            now_at.append(None), unsure.append(False)
            continue
        r, ids = tm.loc[i], {club_of.get(c) for c in clubs}
        if r.in_pl:
            club = pl_ours.get(r.club_now, r.club_now)
            now_at.append(None if club in clubs else club), unsure.append(False)
        elif isinstance(r.moved_to, tuple):
            cid, name = r.moved_to
            now_at.append(None if cid in ids else ours.get(cid, name)), unsure.append(False)
        else:
            now_at.append(None), unsure.append(r.club_id not in ids)
    df["club_now"] = pd.array(now_at, dtype="string")
    # A contract listed under a club he had already left says nothing about the one he is on.
    df.loc[pd.Series(unsure, index=df.index), ["tm_contract", "tm_contract_asof"]] = None
    report["contracts_blanked_club_out_of_date"] = int(sum(unsure))
    now = df[df.season == C.LATEST]
    report |= {
        "latest_players": len(now), "latest_with_value": int(now.tm_value_eur.notna().sum()),
        "latest_with_contract": int(now.tm_contract.notna().sum()),
        "latest_value_from_october": int(now.tm_value_date.ge("2026-10").sum()),
        "latest_since_moved": int(now.club_now.notna().sum()),
    }
    return df, report
