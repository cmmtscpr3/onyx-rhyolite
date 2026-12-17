"""Outlier and change detectors, ported from the time-series analysis notebook.

The functions here are the notebook's own, moved into the package unchanged
in what they compute so that the summary (``ews.summary``) and the notebook
agree: the Hampel filter with its floor, Bayesian online changepoint
detection (Adams & MacKay 2007) with a Normal-Gamma model, regimes read off
the run-length probabilities, and PELT.

Everything works on plain numpy arrays, one series at a time.
"""

from __future__ import annotations

import numpy as np
from scipy.special import gammaln, logsumexp

#: Hampel window and threshold by frequency: 8 weeks for PIHPS, 12 months for the monthly series.
HAMPEL_SETTINGS = {
    "weekly": dict(window_size=8, n_sigma=3.0),
    "monthly": dict(window_size=12, n_sigma=3.0),
    "quarterly": dict(window_size=8, n_sigma=3.0),
}
#: Normal-Gamma prior for the scaled changes.
NG_PRIOR = dict(mu0=0.0, kappa0=0.1, alpha0=1.0, beta0=1.0)
#: Chance of a regime change in any one period: one expected every 104 weeks, or every 52 months.
HAZARD = {"weekly": 1 / 104, "monthly": 1 / 52, "quarterly": 1 / 20}
#: PELT: a higher penalty finds fewer changepoints; the shortest regime allowed is 8 weeks or 6 months.
PELT_PENALTY = 7
PELT_MIN_SIZE = {"weekly": 8, "monthly": 6, "quarterly": 4}


def hampel_filter(x, window_size=8, n_sigma=3.0, floor=0.01):
    """Replace one-off spikes by the rolling median.

    Returns ``(filtered, is_outlier, medians, thresholds)``.  The window is
    centred, so the first and last ``window_size // 2`` points are never
    judged; ``floor`` keeps a very quiet series from flagging tiny moves.
    """
    from hampel import hampel

    x = np.asarray(x, dtype=float)
    result = hampel(x, window_size=window_size, n_sigma=n_sigma)
    medians = np.asarray(result.medians, dtype=float).copy()
    thresholds = np.maximum(np.asarray(result.thresholds, dtype=float), n_sigma * floor)
    half = window_size // 2
    medians[:half] = medians[len(x) - half:] = np.nan
    thresholds[:half] = thresholds[len(x) - half:] = np.nan
    is_outlier = np.abs(x - medians) > thresholds                # NaN at the ends -> False
    filtered = np.where(is_outlier, medians, x)                  # replace the floored outliers by the median
    return filtered, is_outlier, medians, thresholds


def scaled_changes(filtered, floor=0.01):
    """Period-to-period changes, centred on their median and scaled by a robust sd: what BOCD reads."""
    diff = np.diff(np.asarray(filtered, dtype=float))
    centre = np.median(diff)
    spread = max(1.4826 * np.median(np.abs(diff - centre)), floor)
    return (diff - centre) / spread


class NormalGamma:
    """Gaussian data with unknown mean and unknown variance (Normal-Gamma conjugate prior)."""

    def __init__(self, mu0=0.0, kappa0=1.0, alpha0=2.0, beta0=1.0):
        self.prior = (mu0, kappa0, alpha0, beta0)
        self.mu = np.array([mu0], float)
        self.kappa = np.array([kappa0], float)
        self.alpha = np.array([alpha0], float)
        self.beta = np.array([beta0], float)

    def log_pred_prob(self, n, x):
        """Log predictive probability under each run-length hypothesis."""
        df = 2 * self.alpha[:n]
        scale = self.beta[:n] * (self.kappa[:n] + 1) / (self.alpha[:n] * self.kappa[:n])
        return (gammaln((df + 1) / 2) - gammaln(df / 2)
                - 0.5 * np.log(np.pi * df * scale)
                - ((df + 1) / 2) * np.log(1 + (x - self.mu[:n]) ** 2 / (df * scale)))

    def update_params(self, n, x):
        mu, kappa, alpha, beta = self.mu[:n], self.kappa[:n], self.alpha[:n], self.beta[:n]
        new_beta = beta + kappa * (x - mu) ** 2 / (2 * (kappa + 1))
        new_mu = (kappa * mu + x) / (kappa + 1)
        mu0, kappa0, alpha0, beta0 = self.prior
        self.mu = np.append(mu0, new_mu)
        self.kappa = np.append(kappa0, kappa + 1)
        self.alpha = np.append(alpha0, alpha + 0.5)
        self.beta = np.append(beta0, new_beta)

    @property
    def mean_params(self):
        return self.mu

    @property
    def var_params(self):
        df = 2 * self.alpha
        scale2 = self.beta * (self.kappa + 1) / (self.alpha * self.kappa)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(df > 2, scale2 * df / (df - 2), np.inf)


def bocd(data, model, hazard):
    """Run-length posterior, Algorithm 1 in Adams & MacKay 2007.

    ``R[t, r]`` is the probability, after ``t`` observations, that the
    current regime has run for ``r`` of them.
    """
    T = len(data)
    log_R = -np.inf * np.ones((T + 1, T + 1))
    log_R[0, 0] = 0                                    # log 1: a run of length 0 at the start
    pmean, pvar = np.full(T, np.nan), np.full(T, np.nan)
    log_message = np.array([0.0])
    log_H, log_1mH = np.log(hazard), np.log(1 - hazard)

    for t in range(1, T + 1):
        x = data[t - 1]
        with np.errstate(invalid="ignore"):
            pmean[t - 1] = np.sum(np.exp(log_R[t - 1, :t]) * model.mean_params[:t])
            pvar[t - 1] = np.sum(np.exp(log_R[t - 1, :t]) * model.var_params[:t])
        log_pis = model.log_pred_prob(t, x)
        log_growth_probs = log_pis + log_message + log_1mH
        log_cp_prob = logsumexp(log_pis + log_message + log_H)
        new_log_joint = np.append(log_cp_prob, log_growth_probs)
        log_R[t, :t + 1] = new_log_joint
        log_R[t, :t + 1] -= logsumexp(new_log_joint)
        model.update_params(t, x)
        log_message = new_log_joint

    return np.exp(log_R), pmean, pvar


def start_probabilities(R, tol=2):
    """``P[t, s]``: probability, at period ``t``, that the current regime started at row ``s`` (+/- ``tol`` rows).

    Run length ``r`` at row ``t`` means the regime covers rows ``t-r+1 .. t``,
    so it started at row ``s = t - r + 1``.  Summing over ``s +/- tol``
    absorbs the one or two periods of jitter between neighbouring start dates.
    """
    T = R.shape[0] - 1
    P = np.zeros((T + 1, T + 1))
    for t in range(1, T + 1):
        P[t, 1:t + 1] = R[t, t:0:-1]                          # run length r -> start row t - r + 1
    kernel = np.ones(2 * tol + 1)
    return np.apply_along_axis(lambda row: np.convolve(row, kernel, mode="same"), 1, P)


def regimes_from_posterior(R, tol=2, threshold=0.5, hold=8):
    """Confirmed regimes: a start that holds more than ``threshold`` probability for at least ``hold`` periods.

    The periods need not be in a row.  Blips and flickering values never hold
    the majority that long.  Nearby candidate starts (within ``2*tol+1``
    rows) are one change: the strongest is kept.  Regimes then run from one
    confirmed start to the next, with no overlaps and no gaps.
    """
    T = R.shape[0] - 1
    P = start_probabilities(R, tol)
    support = (P >= threshold).sum(axis=0)                    # periods in which each start held the majority
    cands = [s for s in range(2 * tol + 2, T + 1) if support[s] >= hold]   # skip the series' own start (+/- tol)
    starts: list[int] = []                                    # strongest first; drop candidates near one kept
    for c in sorted(cands, key=lambda q: (support[q], P[:, q].max()), reverse=True):
        if all(abs(c - k) > 2 * tol + 1 for k in starts):
            starts.append(c)
    starts.sort()
    bounds = [0] + starts + [T + 1]
    return [dict(first=a, last=b - 1, support=int(support[a]) if a else None,
                 detected=a + int(np.argmax(P[a:, a] >= threshold)) if a else None)   # first period it held the majority
            for a, b in zip(bounds[:-1], bounds[1:])]


def pelt_starts(filtered, min_size=8, penalty=PELT_PENALTY):
    """Rows where PELT (RBF cost) starts a new regime."""
    import ruptures as rpt

    breaks = rpt.Pelt(model="rbf", min_size=min_size, jump=1).fit(np.asarray(filtered, dtype=float)).predict(pen=penalty)
    return [int(b) for b in breaks[:-1]]                      # the last break is always len(series): not a changepoint
