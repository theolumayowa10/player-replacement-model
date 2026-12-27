import pytest
from pydantic import ValidationError

from scout.brief import parse
from scout.engine import Brief


def test_filters_are_hard_limits(eng):
    b = Brief(role="CB", max_age=23, max_value_m=20, foot="Left", leagues=["Serie A", "Ligue 1"], limit=25)
    res = eng.search(b)
    assert res["results"]
    for r in res["results"]:
        assert r["role"] == "CB" and r["age"] <= 23 and r["value_m"] <= 20 and r["foot"] == "Left"
        assert r["league"] in b.leagues
    scores = [r["score"] for r in res["results"]]
    assert scores == sorted(scores, reverse=True)


def test_unknown_values_are_reported_not_assumed(eng):
    step = eng.search(Brief(role="AM", max_value_m=500))["steps"][-1]
    assert step["dropped_unknown"] == int(eng.players[eng.players.role == "AM"].value_eur.isna().sum())


def test_similar_search_leaves_out_the_player(eng):
    pid = eng.find("Erling Haaland")[0]["id"]
    res = eng.search(Brief(like_player=pid, limit=25))
    assert pid not in [r["id"] for r in res["results"]]
    assert all(r["role"] == "ST" for r in res["results"])


def test_lower_is_better_metrics_are_flipped(eng):
    k = "dribbled_past"
    worst = eng.players[k].idxmax()
    assert eng.pct.at[worst, k] < 10


def test_find_handles_accents(eng):
    assert eng.find("odegaard")[0]["name"] == "Martin Ødegaard"
    assert eng.find("zzzzqqq") == []


@pytest.mark.parametrize("bad", [dict(role="GK"), dict(leagues=["MLS"]), dict(priorities={"goals": 1}),
                                 dict(priorities={"npxg": 9}), dict(colour="red")])
def test_brief_rejects_unknowns(bad):
    with pytest.raises(ValidationError):
        Brief(**bad)


def test_parser_needs_no_model(eng):
    b = parse("young left-footed centre-back, good in the air, below €30m", eng)
    assert (b.role, b.foot, b.max_value_m, b.max_age) == ("CB", "Left", 30, 23)
    assert "aerials_won" in b.priorities
