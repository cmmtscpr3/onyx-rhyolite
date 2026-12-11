"""The detectors ported from the notebook, on small series where the answer is known."""

from __future__ import annotations

import numpy as np

from ews import detectors


def _steps(seed=0):
    """120 quiet periods around 0, then 120 around 3: one change of level in the changes."""
    rng = np.random.default_rng(seed)
    return np.concatenate([rng.normal(0, 0.5, 120), rng.normal(3, 0.5, 120)])


def test_hampel_replaces_a_spike_and_leaves_the_ends_alone():
    x = np.log(np.linspace(100, 110, 60))
    spiked = x.copy()
    spiked[30] += 0.5            # a one-off jump of about 65%
    spiked[58] += 0.5            # the same jump inside the last half-window
    filtered, is_outlier, medians, thresholds = detectors.hampel_filter(spiked, window_size=8, n_sigma=3.0, floor=0.01)
    assert is_outlier[30] and abs(filtered[30] - x[30]) < 0.02
    # The window is centred, so the first and last four points are never judged.
    assert not is_outlier[58] and filtered[58] == spiked[58]
    assert np.isnan(medians[:4]).all() and np.isnan(medians[-4:]).all()
    assert is_outlier.sum() == 1
    # The floor keeps a very quiet series from flagging tiny moves.
    assert np.nanmin(thresholds) >= 3.0 * 0.01


def test_scaled_changes_are_centred_and_scaled_robustly():
    z = detectors.scaled_changes(np.cumsum(_steps()), floor=0.01)
    assert len(z) == 239 and abs(np.median(z)) < 1e-9
    # A flat series has no spread: the floor stops a division by zero.
    assert np.isfinite(detectors.scaled_changes(np.ones(20), floor=0.01)).all()


def test_bocd_finds_the_change_and_keeps_probabilities():
    data = _steps()
    R, pmean, pvar = detectors.bocd(data, detectors.NormalGamma(**detectors.NG_PRIOR), hazard=1 / 104)
    assert R.shape == (241, 241)
    assert np.allclose(R[1:].sum(axis=1), 1.0)          # each row is a distribution over run lengths
    # Before the change the regime is the series' own; after it, a regime that began at the change.
    assert R[100].argmax() == 100
    assert abs(R[240].argmax() - 120) <= 2
    regimes = detectors.regimes_from_posterior(R, tol=2, threshold=0.5, hold=8)
    assert [r["first"] for r in regimes][0] == 0 and len(regimes) == 2
    assert abs(regimes[1]["first"] - 121) <= 2
    assert regimes[0]["last"] + 1 == regimes[1]["first"]   # no gap, no overlap
    assert regimes[1]["detected"] >= regimes[1]["first"]
    # The predicted mean follows the level of each regime.
    assert abs(pmean[110]) < 0.5 and abs(pmean[230] - 3) < 0.5 and len(pvar) == 240


def test_start_probabilities_put_the_mass_on_the_change():
    R, _, _ = detectors.bocd(_steps(), detectors.NormalGamma(**detectors.NG_PRIOR), hazard=1 / 104)
    P = detectors.start_probabilities(R, tol=2)
    assert P.shape == R.shape
    assert abs(int(P[240].argmax()) - 121) <= 2 and P[240].max() > 0.8
    # Soon after the change nothing has held long enough to be a confirmed regime.
    early = detectors.regimes_from_posterior(R[:126, :126], tol=2, threshold=0.5, hold=8)
    assert len(early) == 1


def test_a_quiet_series_has_one_regime_and_no_pelt_start():
    rng = np.random.default_rng(1)
    quiet = rng.normal(0, 0.5, 200)
    R, _, _ = detectors.bocd(quiet, detectors.NormalGamma(**detectors.NG_PRIOR), hazard=1 / 104)
    assert len(detectors.regimes_from_posterior(R)) == 1
    assert detectors.pelt_starts(quiet, min_size=8) == []


def test_pelt_finds_a_shift_in_level():
    rng = np.random.default_rng(2)
    level = np.concatenate([rng.normal(10, 0.2, 80), rng.normal(12, 0.2, 80)])
    starts = detectors.pelt_starts(level, min_size=8)
    assert len(starts) == 1 and abs(starts[0] - 80) <= 2
