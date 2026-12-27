import pandas as pd
import pytest

from scout import config as C
from scout import data, ea


def stint(**kw):
    base = dict(season_label="2025/26", ss_player_id=1.0, player="A B", team="X", pos="FW", born=2000.0,
                playing_time_min=1500, ss_minutesPlayed=3000.0, us_minutes=3000.0, ss_expectedGoals=10.0,
                ss_penaltiesTaken=0.0, ss_totalShots=60.0, ss_expectedAssists=3.0, us_np_xg=10.0, us_xa=3.0,
                us_shots=60.0)
    return {**base, **kw}


def test_mid_season_move_is_counted_once():
    raw = pd.DataFrame([stint(team="X", playing_time_min=1600), stint(team="Y", playing_time_min=1400)])
    out, audit = data.one_row_per_season(raw)
    assert len(out) == 1
    assert out.clubs[0] == "X / Y"
    assert out.minutes[0] == 3000  # not 1,600, which would nearly double every rate
    assert audit["multi_club_player_seasons"] == 1


def test_wrong_person_is_dropped():
    # SofaScore record says 3,000 minutes, the club says 1,000: somebody else with the same name.
    out, audit = data.one_row_per_season(pd.DataFrame([stint(playing_time_min=1000)]))
    assert out.empty and audit["dropped_sources_disagree"] == 1


def test_xg_fallback_removes_penalties():
    raw = pd.DataFrame([stint(us_minutes=float("nan"), us_np_xg=float("nan"), ss_penaltiesTaken=2.0),
                        *[stint(ss_player_id=float(i), ss_expectedGoals=i, us_np_xg=i, ss_expectedAssists=i, us_xa=i)
                          for i in range(2, 6)]])
    out, _ = data.fill_xg(raw)
    assert out.us_np_xg[0] == pytest.approx(10 - 2 * data.PENALTY_XG)
    assert out.xg_source[0] == "SofaScore"


def test_ea_join_rejects_similar_names():
    db = pd.DataFrame({"player": ["Fer López", "M. Ødegaard"], "birth_year": [2004, 1999], "club": ["RC Celta", "Arsenal"]})
    db["words"] = db.player.map(lambda s: data.norm_name(s).split())
    who = pd.DataFrame({"player_id": [1, 2, 3], "player": ["Fermin López", "Martin Ødegaard", "Fer López"],
                        "born": [2003, 1998, 2004], "clubs": [{"Barcelona"}, {"Arsenal"}, {"Celta Vigo"}]})
    found, _ = ea.match(who, db)
    assert found == {2: 1, 3: 0}


def test_validate_rejects_bad_tables(table):
    data.validate(table)
    bad = table.copy()
    bad.loc[bad.index[0], "pass_accuracy"] = 1.4
    with pytest.raises(data.DataError, match="pass_accuracy"):
        data.validate(bad)
    with pytest.raises(data.DataError, match="duplicate"):
        data.validate(pd.concat([table, table.head(1)]))


def test_table_shape(table):
    assert not table.duplicated(["season", "player_id"]).any()
    assert table.minutes.min() >= C.MIN_MINUTES
