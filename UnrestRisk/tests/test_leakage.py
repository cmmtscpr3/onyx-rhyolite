"""The model must never see the future. Each test here breaks if someone lets it."""
import numpy as np
import pandas as pd
import pytest

from unrest import features as ft
from unrest import ml


@pytest.fixture(scope="module")
def D():
    return ft.design()


FEATURES = ft.ECON + ft.HISTORY + ft.CALENDAR


@pytest.mark.parametrize("t", ["2019-06-01", "2021-12-01", "2025-03-01"])
def test_features_do_not_change_when_the_future_is_deleted(D, t):
    """Rebuild row t from data cut off at t (each series at its last published month): it must be identical."""
    t = pd.Timestamp(t)
    raw = ft.economic_by_reference_month()
    cut = {k: (s[:t - pd.DateOffset(months=ft.LAG[g])], g) for k, (s, g) in raw.items()}
    then = ft.design(unrest=ft.unrest_monthly()[:t], series=cut)
    pd.testing.assert_series_equal(D.loc[t, FEATURES + ["threshold"]].astype(float), then.loc[t, FEATURES + ["threshold"]].astype(float))
    assert np.isnan(then.loc[t, "y"])                       # the outcome is not known yet


@pytest.mark.parametrize("t", ["2019-06-01", "2025-03-01"])
def test_features_ignore_a_shock_planted_in_unpublished_data(D, t):
    t = pd.Timestamp(t)
    raw = ft.economic_by_reference_month()
    bad = {}
    for k, (s, g) in raw.items():
        s = s.copy()
        s[s.index > t - pd.DateOffset(months=ft.LAG[g])] += 1e6
        bad[k] = (s, g)
    u = ft.unrest_monthly()
    u.loc[u.index > t, ["rate", "rate_other"]] = 1e6
    pd.testing.assert_series_equal(D.loc[t, FEATURES].astype(float), ft.design(unrest=u, series=bad).loc[t, FEATURES].astype(float))


def test_publication_lags(D):
    raw = ft.economic_by_reference_month()
    t = pd.Timestamp("2024-06-01")
    for name, lag in (("headline_yoy", 1), ("ikk", 1), ("fx_yoy", 0), ("cash_yoy", 2)):
        assert D.loc[t, name] == pytest.approx(raw[name][0][t - pd.DateOffset(months=lag)])


def test_target_is_the_next_month(D):
    u = ft.unrest_monthly()
    t = pd.Timestamp("2022-08-01")
    assert D.loc[t, "target_month"] == pd.Timestamp("2022-09-01")
    assert D.loc[t, "y"] == float(u.rate["2022-09-01"] > u.rate["2020-09-01":"2022-08-01"].quantile(.75))


def test_backtest_trains_only_on_known_outcomes(D):
    """At origin t the newest training outcome is month t itself."""
    L = ml.labelled(D)
    for i in range(ml.FIRST_TRAIN, len(L)):
        assert L.target_month.iloc[:i].max() <= L.index[i] < L.target_month.iloc[i]


@pytest.mark.parametrize("n", [48, 77, 128])
def test_inner_splits_are_ordered_and_have_a_gap(n):
    for a, b in ml.inner_splits(n):
        assert a.max() + ml.GAP < b.min() and len(a) >= 10


def test_scaler_is_fitted_on_training_rows_only(D):
    L = ml.labelled(D)
    X, y = L[ml.BLOCKS["all"]].values.astype(float), L.y.values.astype(int)
    m = ml._fit(ml.enet, {"C": .1, "l1_ratio": .5}, X[:60], y[:60])
    past = np.where(np.isnan(X[:60]), np.nanmedian(X[:60], axis=0), X[:60])      # gaps get the training median first
    np.testing.assert_allclose(m.named_steps["standardscaler"].mean_, past.mean(axis=0))
    assert not np.allclose(m.named_steps["standardscaler"].mean_, np.nanmean(X, axis=0))


def test_shuffled_labels_carry_no_signal(D):
    """If the pipeline leaked, it would still score well when the labels are random."""
    L, auc = ml.labelled(D), []
    for s in range(6):
        Z = L.copy()
        Z["y"] = np.random.default_rng(s).permutation(L.y.values)
        p = []
        for i in range(60, len(Z), 2):
            tr = Z.iloc[:i]
            m = ml._fit(ml.enet, {"C": .1, "l1_ratio": .5}, tr[ml.BLOCKS["all"]].values.astype(float), tr.y.values.astype(int))
            p.append(m.predict_proba(Z.iloc[[i]][ml.BLOCKS["all"]].values.astype(float))[0, 1])
        auc.append(ml.roc_auc_score(Z.y.values[60::2], p))
    assert abs(np.mean(auc) - .5) < .12
