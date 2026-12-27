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
