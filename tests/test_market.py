import numpy as np
import pandas as pd
import pytest

from scout import config as C
from scout import contracts, data, market
from scout.engine import Brief


def tm_table(rows):
    df = pd.DataFrame(rows, columns=["id", "name", "birth_year", "club_ids"]).set_index("id")
    df["words"] = df.name.map(lambda s: data.norm_name(s).split())
    return df


def test_market_join_needs_name_birth_year_and_club():
    tm = tm_table([(10, "Fermín López", 2003, {1}), (11, "Fer López", 2004, {2}), (12, "Vitinha", 2000, {3}),
                   (13, "Vitinha", 2000, {4}), (14, "Anna Smith", 1999, {3}), (15, "Bo Jones", 1998, {3}),
                   (16, "Cy Reed", 1997, {4}), (17, "Al Gray", 1996, {9})])
    who = pd.DataFrame({
        "player_id": [1, 2, 3, 4, 5, 6, 7],
        "player": ["Fermín López", "Fer López", "Vitinha", "Anna Smith", "Bo Jones", "Cy Reed", "Al Gray"],
        "born": [2003, 2004, 2000, 1999, 1998, 1997, 1980],
        "clubs": [{"Barcelona"}, {"Celta"}, {"PSG"}, {"PSG"}, {"PSG"}, {"Genoa"}, {"Lens"}]})
    found, club_of, _ = market.match(who, tm)
    assert found[1] == 10 and found[2] == 11
    assert found[3] == 12  # two Vitinhas born the same year, told apart by club
    assert club_of["PSG"] == 3
    assert 7 not in found  # right name, wrong age


def test_known_values(eng):
    """Players the earlier source got wrong or confused with someone else."""
    c = {n: eng.card(eng.row(eng.find(n)[0]["id"])) for n in ("Fermín López", "Lamine Yamal")}
    assert c["Fermín López"]["value_m"] == 100 and c["Lamine Yamal"]["value_m"] == 200
    p = eng.players
    assert p.value_eur.notna().mean() > 0.97
    assert p.value_date.dropna().ge(C.OLDEST_VALUE).all()


def test_contract_states(eng):
    p = eng.players
    now = p[p.contract_state == "current"]
    assert (now.contract > C.TODAY).all() and (now.years_left >= 0).all()
    assert p.fee[p.contract_state != "current"].isna().all()
    assert (p.fee_lo.dropna() < p.fee.dropna()).all() and (p.fee.dropna() < p.fee_hi.dropna()).all()


def test_available_leaves_out_players_who_moved(eng):
    moved = set(eng.players.player_id[eng.players.club_now.notna() & eng.players.contract_state.ne("free")])
    res = eng.search(Brief(role="CM", available=True, limit=25))["results"]
    assert res and not moved & {r["id"] for r in res}
    # Someone who has already joined the club is not a replacement for it.
    joined = eng.players[eng.players.club_now.eq("Arsenal").fillna(False)].iloc[0]
    res = eng.search(Brief(role=joined.role, for_club="Arsenal", limit=25))["results"]
    assert int(joined.player_id) not in {r["id"] for r in res}


def test_fee_model_recovers_a_known_contract_effect():
    rng = np.random.default_rng(0)
    n = 1500
    s = pd.DataFrame({"age": rng.uniform(18, 34, n), "value": np.exp(rng.normal(16, 1, n)), "years": rng.uniform(0.3, 4.4, n)})
    s["y"] = 0.4 * np.log(s.years) + rng.normal(0, 0.3, n)
    m = contracts.FeeModel.fit(s)
    one, four = m.predict([25, 25], [2e7, 2e7], [1, 4])
    assert four[0] / one[0] == pytest.approx(4**0.4, rel=0.05)
    assert m.hi == pytest.approx(0.3 * 1.2816, rel=0.15)


def test_contract_report(eng):
    r = eng.contract_report
    assert r["fees"]["sales"] > 800
    assert r["fees"]["bands"][0]["ci"][1] < 0
    assert 0.7 < r["fees"]["test"]["range_coverage"] < 0.9
