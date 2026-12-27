import numpy as np
import pandas as pd

from scout import config as C
from scout.projection import TARGETS, LastSeason, RoleAverage, Shrunk
from scout.similarity import learn_projection, pairs


def test_learned_metric_ignores_noisy_direction():
    rng = np.random.default_rng(0)
    truth = rng.normal(size=(400, 2))
    noise = np.array([0.1, 2.0])  # second column is almost all noise
    W = learn_projection(truth + rng.normal(size=(400, 2)) * noise, truth + rng.normal(size=(400, 2)) * noise, 0.01)
    assert np.linalg.norm(W[0]) > 5 * np.linalg.norm(W[1])


def test_pairs_line_up(table):
    a, b = pairs(table)
    assert (a.index == b.index).all() and a.index.is_unique
    assert set(a.season) == {C.SEASONS[0]} and set(b.season) == {C.SEASONS[1]}


def test_shrunk_sits_between_player_and_role():
    df = pd.DataFrame({"role": ["ST"] * 60, "npxg": np.linspace(0, 1, 60), "exposure": 12.0})
    y = np.full(60, 0.5) + 0.5 * (df.npxg - 0.5)
    p = Shrunk().fit(df, y, "npxg").predict(df)
    assert LastSeason().fit(df, y, "npxg").predict(df)[-1] > p[-1] > RoleAverage().fit(df, y, "npxg").predict(df)[-1]


def test_projection_ranges(eng):
    for t in TARGETS:
        assert (eng.proj[t + "_lo"] <= eng.proj[t]).all() and (eng.proj[t] <= eng.proj[t + "_hi"]).all()
        assert (eng.proj[t + "_lo"] >= 0).all()


def test_model_beats_last_season_in_cross_validation(eng):
    for t, r in eng.projector.report.items():
        assert r["improvement_on_last_season"] > 0, t
        assert 0.75 < r["interval_coverage"] < 0.85, t


def test_club_style_leaves_the_player_out(table):
    from scout import transfers as T

    s = table[table.season == C.LATEST]
    style = T.ClubStyle(s)
    one = s[s.n_clubs == 1].iloc[0]
    changed = s.copy()
    changed.loc[changed.player_id == one.player_id, "xa"] = 99.0
    # Role averages move a little, so compare against leaving him in.
    alone = T.ClubStyle(changed).effect("xa", [one.clubs], [one.player_id])[0]
    kept = T.ClubStyle(changed).effect("xa", [one.clubs])[0]
    assert abs(alone - style.effect("xa", [one.clubs], [one.player_id])[0]) < 0.3 < kept
    assert style.effect("xa", ["Promoted FC"])[0] == 0


def test_staying_put_changes_nothing(eng):
    club = eng.move.clubs[0]
    here = eng.players[eng.players.clubs == club]
    # Only the player's own contribution to the club average separates the two.
    assert eng.move.shift(here, club).abs().max().max() < 1
    lens, psg = eng.at_club("Lens")[0], eng.at_club("PSG")[0]
    assert psg.final_third_passes.mean() > lens.final_third_passes.mean()


def test_transfer_report(eng):
    r = eng.transfer_report
    assert r["moves"] > 150
    assert r["overall"][r["used"]]["improvement_ci"][0] > 0
    for t in TARGETS:
        assert 0.7 < r["targets"][t]["range"]["coverage"] < 0.9, t
