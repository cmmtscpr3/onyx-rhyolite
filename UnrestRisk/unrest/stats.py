"""Step 5. The statistical study: hypotheses H1-H3, power, exploratory checks, interpolation and forecasting.

    python -m unrest.stats            writes results/stats.json and results/*.csv (about a minute)
"""
import json
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats as sps
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.tsa.stattools import adfuller, kpss

from . import features as ft

RES = ft.HERE / "results"
SEED = 20261223
HAC = 4                                  # Newey-West lag: floor(4 (T/100)^(2/9)) = 4 for T of 100 to 140
CONTROLS = ["lag_dep", "trend", "s1", "c1", "s2", "c2", "may", "election", "covid"]


# ---------------------------------------------------------------- data for the regressions
def frame(panel=False, lead=1):
    """Rows are target months; pressure is what was known `lead` months before the end of the target month."""
    u = ft.unrest_monthly(panel)
    X, _ = ft.economic_as_known()
    d = u.copy()
    for c in X:
        d[c] = X[c].shift(lead).reindex(d.index)
    for k in (1, 2):
        d[f"epi_l{k}"] = X.epi.shift(lead + k).reindex(d.index)
    for k in (1, 2, 3):
        d[f"own_l{k}"] = np.log(u.rate + 1).shift(k)
        d[f"other_l{k}"] = np.log(u.rate_other + 1).shift(k)
    d["trend"] = np.linspace(-1, 1, len(d))
    m = d.index.month
    for k in (1, 2):
        d[f"s{k}"], d[f"c{k}"] = np.sin(2 * np.pi * k * m / 12), np.cos(2 * np.pi * k * m / 12)
    d["may"] = (m == 5).astype(float)
    d["election"] = d.index.isin(ft.ELECTIONS).astype(float)
    d["covid"] = d.index.isin(ft.COVID).astype(float)
    return d


def design_matrix(d, outcome, regressors, scale=True):
    d = d.assign(lag_dep=d["own_l1" if outcome == "econ" else "other_l1"])
    cols = regressors + CONTROLS
    d = d.dropna(subset=cols + [outcome])
    X = d[cols].astype(float)
    if scale:
        X[regressors] = (X[regressors] - X[regressors].mean()) / X[regressors].std()
    X = X.loc[:, X.std() > 0]
    return d, sm.add_constant(X)


def count_model(d, outcome, regressors, kind="nb"):
    """Expected count = articles x exp(b x), so exp(b) is a ratio of rates for one standard deviation."""
    d, X = design_matrix(d, outcome, regressors)
    off = np.log(d.articles)
    po = sm.GLM(d[outcome], X, family=sm.families.Poisson(), offset=off).fit()
    if kind == "poisson":
        return sm.GLM(d[outcome], X, family=sm.families.Poisson(), offset=off).fit(cov_type="HAC", cov_kwds={"maxlags": HAC}), d, X
    mu = po.fittedvalues                                               # moment estimate, then a profile over alpha
    a0 = max(float(np.mean(((d[outcome] - mu) ** 2 - mu) / mu ** 2)), 1e-3)
    grid = a0 * np.geomspace(0.3, 3, 25)
    ll = [sm.GLM(d[outcome], X, family=sm.families.NegativeBinomial(alpha=a), offset=off).fit().llf for a in grid]
    a = grid[int(np.argmax(ll))]
    r = sm.GLM(d[outcome], X, family=sm.families.NegativeBinomial(alpha=a), offset=off).fit(cov_type="HAC", cov_kwds={"maxlags": HAC})
    r.alpha_hat = a
    return r, d, X


def irr(r, name="epi"):
    b, se = r.params[name], r.bse[name]
    return {"irr": np.exp(b), "lo": np.exp(b - 1.96 * se), "hi": np.exp(b + 1.96 * se), "b": b, "se": se, "p": r.pvalues[name]}


# ---------------------------------------------------------------- bootstrap
def stationary_indices(n, block, rng):
    """Politis-Romano stationary bootstrap: blocks of random length that wrap round the end."""
    i = np.empty(n, int)
    i[0] = rng.integers(n)
    jump = rng.random(n) < 1 / block
    for t in range(1, n):
        i[t] = rng.integers(n) if jump[t] else (i[t - 1] + 1) % n
    return i


def _poisson_beta(y, X, off):
    b = np.zeros(X.shape[1])
    b[0] = np.log(y.sum() / np.exp(off).sum())
    for _ in range(30):
        mu = np.exp(np.clip(X @ b + off, -30, 30))
        W = X * mu[:, None]
        step = np.linalg.solve(X.T @ W + 1e-8 * np.eye(X.shape[1]), X.T @ (y - mu))
        b += np.clip(step, -2, 2)
        if np.abs(step).max() < 1e-7:
            break
    return b


def h2_specificity(d, block=6, B=2000):
    d = d.dropna(subset=["epi", "own_l1", "other_l1"])
    _, X1 = design_matrix(d, "econ", ["epi"])
    _, X2 = design_matrix(d, "other", ["epi"])
    j, off = list(X1).index("epi"), np.log(d.articles).values
    X1, X2, y1, y2 = X1.values, X2.values, d.econ.values, d.other.values
    est = _poisson_beta(y1, X1, off)[j] - _poisson_beta(y2, X2, off)[j]
    rng, out = np.random.default_rng(SEED), []
    for _ in range(B):
        i = stationary_indices(len(d), block, rng)
        try:
            out.append((_poisson_beta(y1[i], X1[i], off[i])[j], _poisson_beta(y2[i], X2[i], off[i])[j]))
        except np.linalg.LinAlgError:
            pass
    out = np.array(out)
    diff = out[:, 0] - out[:, 1]
    p = 2 * min((1 + (diff - est >= abs(est)).sum()) / (1 + len(diff)), (1 + (diff - est <= -abs(est)).sum()) / (1 + len(diff)))
    lo, hi = np.percentile(diff, [2.5, 97.5])
    # timing placebo, as in H3: slide the pressure series round and recompute the difference
    null = []
    for k in range(6, len(d) - 6):
        Z1, Z2 = X1.copy(), X2.copy()
        Z1[:, j], Z2[:, j] = np.roll(X1[:, j], k), np.roll(X2[:, j], k)
        null.append(_poisson_beta(y1, Z1, off)[j] - _poisson_beta(y2, Z2, off)[j])
    p_circ = (1 + (np.abs(null) >= abs(est)).sum()) / (1 + len(null))
    return {"p_circular": float(p_circ), "diff": est, "lo": lo, "hi": hi, "p": min(1.0, p), "ratio_of_irr": np.exp(est), "ratio_lo": np.exp(lo), "ratio_hi": np.exp(hi),
            "irr_econ": np.exp(_poisson_beta(y1, X1, off)[j]), "irr_other": np.exp(_poisson_beta(y2, X2, off)[j]), "n": len(d)}


def h3_granger(d):
    ctrl = [c for c in CONTROLS if c != "lag_dep"]
    own, epi = ["own_l1", "own_l2", "own_l3"], ["epi", "epi_l1", "epi_l2"]
    d = d.dropna(subset=own + epi)
    y = np.log(d.rate + 1)
    full = sm.OLS(y, sm.add_constant(d[own + ctrl + epi])).fit(cov_type="HAC", cov_kwds={"maxlags": HAC}, use_t=True)
    base = sm.OLS(y, sm.add_constant(d[own + ctrl])).fit()
    f = full.f_test(np.eye(len(full.params))[[list(full.params.index).index(c) for c in epi]])
    s = full.t_test(np.array([1.0 if c in epi else 0 for c in full.params.index]))
    lb = sm.stats.acorr_ljungbox(full.resid, lags=[6]).lb_pvalue.iloc[0]
    # placebo distribution: slide the pressure series round in time, which keeps its own persistence but breaks the timing
    ols = sm.OLS(y, sm.add_constant(d[own + ctrl + epi])).fit()
    obs = ols.compare_f_test(base)[0]
    null = []
    for k in range(6, len(d) - 6):
        e = pd.DataFrame(np.roll(d[epi].values, k, axis=0), index=d.index, columns=epi)
        null.append(sm.OLS(y, sm.add_constant(pd.concat([d[own + ctrl], e], axis=1))).fit().compare_f_test(base)[0])
    return {"F": float(f.fvalue), "p": float(f.pvalue), "sum_epi": float(s.effect[0]), "sum_lo": float(s.conf_int()[0][0]),
            "sum_hi": float(s.conf_int()[0][1]), "r2_base": base.rsquared, "r2_full": full.rsquared, "adj_base": base.rsquared_adj,
            "adj_full": full.rsquared_adj, "p_circular": (1 + sum(n >= obs for n in null)) / (1 + len(null)), "ljung_box_p": lb, "n": len(d)}


# ---------------------------------------------------------------- power
def _power_job(args):
    beta, reps, seed = args
    warnings.filterwarnings("ignore")
    r, d, X = count_model(frame(), "econ", ["epi"])
    rng, b = np.random.default_rng(seed), r.params.copy()
    b["epi"] = beta
    a, off, pv = r.alpha_hat, np.log(d.articles).values, []
    ilag, art = list(X).index("lag_dep"), d.articles.values
    for _ in range(reps):
        Xs, y = X.values.copy(), np.empty(len(d))
        for t in range(len(d)):                                       # recursive, so the persistence is simulated too
            if t:
                Xs[t, ilag] = np.log(1e4 * y[t - 1] / art[t - 1] + 1)
            mu = np.exp(min(Xs[t] @ b.values + off[t], 12))
            y[t] = rng.poisson(rng.gamma(1 / a, a * mu))
        f = sm.GLM(y, Xs, family=sm.families.NegativeBinomial(alpha=a), offset=off).fit(cov_type="HAC", cov_kwds={"maxlags": HAC})
        pv.append(f.pvalues[list(X).index("epi")])
    return beta, pv


def power(p_obs, reps=400):
    """Power of the H1 test, plus its true size. beta = 0 shows how often it rejects a true null; `size_adjusted` uses the
    p-value cut-off that would make that exactly 5%, and p_sim is H1's p-value read off the simulated null."""
    betas = [0, .05, .10, .15, .20, .25, .30, .40]
    jobs = [(b, reps // 2, SEED + 10 * i + j) for i, b in enumerate(betas) for j in range(6 if b == 0 else 2)]
    with ProcessPoolExecutor(4) as ex:
        out = list(ex.map(_power_job, jobs))
    pv = {b: np.concatenate([p for bb, p in out if bb == b]) for b in betas}
    cut = np.quantile(pv[0], .05)
    t = pd.DataFrame([{"beta": b, "irr": np.exp(b), "reps": len(p), "power": (p < .05).mean(), "size_adjusted": (p < cut).mean()} for b, p in pv.items()])
    return t, float(cut), float((1 + (pv[0] <= p_obs).sum()) / (1 + len(pv[0])))


# ---------------------------------------------------------------- exploratory
def local_projections(H=6):
    rows, u = [], ft.unrest_monthly()
    X, _ = ft.economic_as_known()
    base = frame(lead=0)                                              # rows are now origins t
    e = X.epi.reindex(u.index)
    e = (e - e.mean()) / e.std()
    for out, lagc in (("rate", "own"), ("rate_other", "other")):
        for h in range(0, H + 1):
            y = np.log(u[out] + 1).shift(-h)
            Z = pd.concat([e.rename("epi"), base[[f"{lagc}_l{k}" for k in (1, 2, 3)]], base[["trend"]]], axis=1)
            tm = u.index + pd.DateOffset(months=h)
            for k in (1, 2):
                Z[f"s{k}"], Z[f"c{k}"] = np.sin(2 * np.pi * k * tm.month / 12), np.cos(2 * np.pi * k * tm.month / 12)
            Z["may"] = (tm.month == 5).astype(float)
            Z["covid"] = tm.isin(ft.COVID).astype(float)
            ok = Z.notna().all(axis=1) & y.notna()
            r = sm.OLS(y[ok], sm.add_constant(Z[ok])).fit(cov_type="HAC", cov_kwds={"maxlags": HAC + h})
            rows.append({"outcome": "economic" if out == "rate" else "other", "h": h, "b": r.params.epi,
                         "lo": r.conf_int().loc["epi", 0], "hi": r.conf_int().loc["epi", 1], "p": r.pvalues.epi, "n": int(ok.sum())})
    return pd.DataFrame(rows)


def single_indicators(d):
    rows = []
    for c in [x for x in ft.ECON if x != "epi"]:
        r, dd, _ = count_model(d, "econ", [c])
        rows.append({"indicator": c, **irr(r, c), "n": len(dd)})
    t = pd.DataFrame(rows)
    t["q"] = multipletests(t.p, method="fdr_bh")[1]
    return t.sort_values("p")


def weekly_food(lags=8):
    """Weekly food prices (PIHPS, 2019 on) and economic unrest: a distributed-lag count model."""
    p = pd.read_csv(ft.HERE.parent / "EarlyWarning/data/observations.csv", parse_dates=["ref_date"], low_memory=False)
    p = p[p.series_id.str.startswith("pihps.traditional.")].pivot(index="ref_date", columns="series_id", values="x")
    idx = p.interpolate(limit=2).mean(axis=1)                          # equal-weight log price index of the 10 groups
    x = 100 * idx.diff(4)                                              # % change over four weeks
    u = pd.read_csv(ft.HERE / "data/unrest_daily.csv", parse_dates=["date"]).set_index("date")
    w = u.resample("W-MON", label="left", closed="left").sum()
    d = pd.DataFrame({"econ": w.econ, "articles": w.articles, "x": x}).loc["2019-02-01":]
    d["own"] = sum(np.log(1e4 * w.econ / w.articles + 1).shift(k) for k in (1, 2, 3)) / 3
    d["own1"] = np.log(1e4 * w.econ / w.articles + 1).shift(1)
    for k in range(1, lags + 1):
        d[f"x{k}"] = d.x.shift(k)
    doy = d.index.dayofyear
    for k in (1, 2):
        d[f"s{k}"], d[f"c{k}"] = np.sin(2 * np.pi * k * doy / 365.25), np.cos(2 * np.pi * k * doy / 365.25)
    d["mayday"] = [float(any((m + pd.Timedelta(days=i)).strftime("%m-%d") == "05-01" for i in range(7))) for m in d.index]
    d["trend"] = np.linspace(-1, 1, len(d))
    d = d[d.articles > 500].dropna()
    xs = [f"x{k}" for k in range(1, lags + 1)]
    X = sm.add_constant(d[xs + ["own", "own1", "s1", "c1", "s2", "c2", "mayday", "trend"]])
    r = sm.GLM(d.econ, X, family=sm.families.Poisson(), offset=np.log(d.articles)).fit(cov_type="HAC", cov_kwds={"maxlags": 6})
    c = np.array([1.0 if n in xs else 0 for n in X])
    t = r.t_test(c)
    w_ = r.wald_test(np.eye(len(X.columns))[[list(X).index(n) for n in xs]], scalar=True)
    sd = d.x.std()
    # timing placebo: slide the whole block of price lags round by 13 weeks or more
    lr = lambda Z: sm.GLM(d.econ, Z, family=sm.families.Poisson(), offset=np.log(d.articles)).fit()
    f0, null = lr(X), []
    for k in range(13, len(d) - 13, 2):
        Z = X.copy()
        Z[xs] = np.roll(X[xs].values, k, axis=0)
        g = lr(Z)
        null.append((g.deviance, abs(g.params[xs].sum())))
    null = np.array(null)
    p_joint_c = (1 + (null[:, 0] <= f0.deviance).sum()) / (1 + len(null))
    p_sum_c = (1 + (null[:, 1] >= abs(f0.params[xs].sum())).sum()) / (1 + len(null))
    return {"p_joint_circular": float(p_joint_c), "p_sum_circular": float(p_sum_c), "n": len(d), "cum_irr_1sd": float(np.exp(t.effect[0] * sd)), "lo": float(np.exp(t.conf_int()[0][0] * sd)),
            "hi": float(np.exp(t.conf_int()[0][1] * sd)), "p_sum": float(t.pvalue), "p_joint": float(w_.pvalue), "sd_pct": float(sd)}


def fuel_events():
    """Months when administered prices jumped by 1% or more: economic unrest against the three months before."""
    inf = pd.read_csv(ft.DATASET / "BPS-Inflation/bi_inflation_long.csv", parse_dates=["date"])
    a = inf[inf.series == "administered"].set_index("date").inflation
    u = np.log(ft.unrest_monthly().rate + 1)
    gap = (u.rolling(2).mean().shift(-1) - u.shift(1).rolling(3).mean()).dropna()     # months 0-1 against -3..-1
    jump = [m for m in a.index[a >= 1.0] if m in gap.index]
    obs = gap[jump].mean()
    rng = np.random.default_rng(SEED)
    null = [gap.iloc[rng.choice(len(gap), len(jump), replace=False)].mean() for _ in range(5000)]
    return {"months": [m.strftime("%Y-%m") for m in jump], "effects": [float(gap[m]) for m in jump], "mean_log": float(obs),
            "ratio": float(np.exp(obs)), "p_perm": float((1 + sum(abs(n - np.mean(null)) >= abs(obs - np.mean(null)) for n in null)) / 5001)}


def robustness(d):
    rows = []

    def add(name, dd, out="econ", kind="nb", reg="epi"):
        r, x, _ = count_model(dd, out, [reg], kind)
        rows.append({"check": name, **irr(r, reg), "n": len(x)})
    add("Main model (H1)", d)
    add("Poisson instead of negative binomial", d, kind="poisson")
    add("Fixed panel of 13 outlets", frame(panel=True))
    add("Without the COVID year (2020-03 to 2021-02)", d[(d.index < "2020-03-01") | (d.index > "2021-02-01")])
    add("Without the 5 highest-unrest months", d.drop(d.rate.nlargest(5).index))
    add("First half (to 2020-12)", d[:"2020-12-01"])
    add("Second half (from 2021-01)", d["2021-01-01":])
    add("Pressure known 3 months ahead", frame(lead=3))
    add("Other unrest (placebo outcome)", d, out="other")
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- interpolation and forecasting
def interpolation(block=4):
    """Hide known 4-month blocks of the loan-instalment share and see which method gets closest."""
    s = ft.economic_by_reference_month()["loan_share"][0]
    known = s.dropna()
    rows, fills = [], {}

    def fill(x, how):
        if how == "last value (causal)":
            return x.ffill()
        if how == "linear":
            return x.interpolate("linear")
        if how == "cubic spline":
            return x.interpolate("cubicspline")
        r = sm.tsa.UnobservedComponents(x, "llevel").fit(disp=0)
        return pd.Series(r.smoothed_state[0], x.index)
    methods = ["last value (causal)", "linear", "cubic spline", "Kalman smoother"]
    starts = [i for i in range(24, len(known) - block - 6, 6) if s.loc[known.index[i - 6]:known.index[i + block + 5]].notna().all()]
    for how in methods:
        err = []
        for i in starts:
            x = s.copy()
            hide = known.index[i:i + block]
            x[hide] = np.nan
            err += list((fill(x, how)[hide] - s[hide]).abs())
        rows.append({"method": how, "mae": np.mean(err), "blocks": len(starts)})
        fills[how] = fill(s, how)["2020-01-01":"2020-10-01"]
    return pd.DataFrame(rows), pd.DataFrame(fills).assign(observed=s)


def _forecast_job(origin):
    warnings.filterwarnings("ignore")
    u = np.log(ft.unrest_monthly().rate + 1)
    X, _ = ft.economic_as_known()
    e = X.epi.reindex(u.index).bfill()
    y = u[:origin]
    H = min(6, len(u) - len(y))
    out = []
    may = lambda ix: (ix.month == 5).astype(float)[:, None]
    fut = u.index[len(y):len(y) + H]
    e_f = np.full(H, e[origin])                                        # future pressure is unknown: hold it at today's value
    m1 = sm.tsa.SARIMAX(y, order=(1, 0, 1), exog=may(y.index), trend="ct").fit(disp=0, maxiter=60)
    m2 = sm.tsa.SARIMAX(y, order=(1, 0, 1), exog=np.c_[may(y.index), e[:origin].shift(1).bfill()], trend="ct").fit(disp=0, maxiter=60)
    f1, f2 = m1.get_forecast(H, exog=may(fut)), m2.get_forecast(H, exog=np.c_[may(fut), e_f])
    for name, f in (("ARMA", f1), ("ARMA + EPI", f2)):
        c = np.asarray(f.conf_int(alpha=0.2))
        out += [(name, origin, h + 1, float(np.asarray(f.predicted_mean)[h]), c[h, 0], c[h, 1]) for h in range(H)]
    out += [("Naive (last month)", origin, h + 1, y.iloc[-1], np.nan, np.nan) for h in range(H)]
    out += [("Seasonal naive", origin, h + 1, y.iloc[-12 + h], np.nan, np.nan) for h in range(H)]
    out += [("Mean of last 12", origin, h + 1, y.iloc[-12:].mean(), np.nan, np.nan) for h in range(H)]
    return out


def forecasting():
    u = np.log(ft.unrest_monthly().rate + 1)
    origins = list(u.index[48:-1])
    with ProcessPoolExecutor(4) as ex:
        f = pd.DataFrame([r for x in ex.map(_forecast_job, origins, chunksize=4) for r in x],
                         columns=["model", "origin", "h", "mean", "lo", "hi"])
    f["target"] = [o + pd.DateOffset(months=int(h)) for o, h in zip(f.origin, f.h)]
    f["actual"] = u.reindex(f.target).values
    f["ae"] = (f["mean"] - f.actual).abs()
    scale = {o: u[:o].diff().abs().mean() for o in origins}            # in-sample one-step naive error: the MASE scale
    f["ase"] = f.ae / f.origin.map(scale)
    f["cover"] = ((f.actual >= f.lo) & (f.actual <= f.hi)).where(f.lo.notna())
    t = f.groupby(["model", "h"]).agg(mase=("ase", "mean"), mae=("ae", "mean"), cover80=("cover", "mean"), n=("ae", "size")).reset_index()
    a, b = (f[(f.model == m) & (f.h == 1)].set_index("origin") for m in ("ARMA", "ARMA + EPI"))
    e1, e2 = a.actual - a["mean"], b.actual - b["mean"]
    cw = e1 ** 2 - (e2 ** 2 - (a["mean"] - b["mean"]) ** 2)              # Clark-West: the larger model is nested
    r = sm.OLS(cw, np.ones(len(cw))).fit(cov_type="HAC", cov_kwds={"maxlags": HAC})
    return f, t, {"cw_t": float(r.tvalues.iloc[0]), "p_one_sided": float(1 - sps.norm.cdf(r.tvalues.iloc[0])), "n": len(cw)}


def outlook():
    """Six months ahead from the latest month, on the rate scale."""
    out = pd.DataFrame(_outlook_job(), columns=["month", "mean", "lo", "hi"])
    for c in ("mean", "lo", "hi"):
        out[c] = np.exp(out[c]) - 1
    return out


def _outlook_job():
    u = np.log(ft.unrest_monthly().rate + 1)
    m = sm.tsa.SARIMAX(u, order=(1, 0, 1), exog=(u.index.month == 5).astype(float)[:, None], trend="ct").fit(disp=0)
    fut = pd.date_range(u.index[-1] + pd.DateOffset(months=1), periods=6, freq="MS")
    f = m.get_forecast(6, exog=(fut.month == 5).astype(float)[:, None])
    c = np.asarray(f.conf_int(alpha=0.2))
    return [(t, a, l, h) for t, a, (l, h) in zip(fut, np.asarray(f.predicted_mean), c)]


# ---------------------------------------------------------------- run
def main():
    warnings.filterwarnings("ignore")
    RES.mkdir(exist_ok=True)
    d, R = frame(), {}
    u = ft.unrest_monthly()
    ly, epi = np.log(u.rate + 1), d.epi.dropna()
    R["describe"] = {"months": len(u), "first": str(u.index[0].date()), "last": str(u.index[-1].date()), "articles": int(u.articles.sum()),
                     "econ": int(u.econ.sum()), "other": int(u.other.sum()), "mean_rate": u.rate.mean(), "sd_rate": u.rate.std(),
                     "mean_other": u.rate_other.mean(), "acf1": ly.autocorr(1), "acf1_epi": epi.autocorr(1), "corr_econ_other": float(np.corrcoef(ly, np.log(u.rate_other + 1))[0, 1]),
                     "adf_p_rate": adfuller(ly, regression="ct")[1], "kpss_p_rate": kpss(ly, regression="ct", nlags="auto")[1],
                     "adf_p_epi": adfuller(epi)[1], "kpss_p_epi": kpss(epi, nlags="auto")[1]}
    r, dd, X = count_model(d, "econ", ["epi"])
    R["H1"] = {**irr(r), "alpha": r.alpha_hat, "n": len(dd), "pearson_dispersion_poisson":
               float(sm.GLM(dd.econ, X, family=sm.families.Poisson(), offset=np.log(dd.articles)).fit().pearson_chi2 / (len(dd) - X.shape[1])),
               "ljung_box_p": float(sm.stats.acorr_ljungbox(r.resid_pearson, lags=[6]).lb_pvalue.iloc[0]),
               "vif_epi": float(variance_inflation_factor(X.values, list(X).index("epi"))),
               "raw_spearman": float(sps.spearmanr(dd.epi, dd.rate)[0]),
               "coefficients": {k: [float(r.params[k]), float(r.bse[k]), float(r.pvalues[k])] for k in X}}
    R["H2"] = h2_specificity(d)
    R["H2_blocks"] = {b: h2_specificity(d, b, 500)["p"] for b in (3, 12)}
    R["H3"] = h3_granger(d)
    pw, R["size_cut"], R["H1"]["p_sim"] = power(R["H1"]["p"], 120 if "--quick" in sys.argv else 400)
    pw.to_csv(RES / "power.csv", index=False)
    R["mde_irr"], R["mde_irr_adjusted"] = (float(np.exp(np.interp(.8, pw[c], pw.beta))) for c in ("power", "size_adjusted"))
    local_projections().to_csv(RES / "local_projections.csv", index=False)
    single_indicators(d).to_csv(RES / "single_indicators.csv", index=False)
    robustness(d).to_csv(RES / "robustness.csv", index=False)
    R["weekly_food"], R["fuel_events"] = weekly_food(), fuel_events()
    t, fills = interpolation()
    t.to_csv(RES / "interpolation.csv", index=False)
    fills.to_csv(RES / "interpolation_fills.csv")
    names = ["H1", "H2", "H3"]
    if (RES / "ml.json").exists():
        R["H4"] = json.load(open(RES / "ml.json"))["H4"]
        names.append("H4")
        rej, adj, *_ = multipletests([R[h]["p"] for h in names], method="holm")
        R["holm"] = {h: {"p": R[h]["p"], "p_holm": float(a), "reject": bool(x)} for h, a, x in zip(names, adj, rej)}
    f, ft_, cw = forecasting()
    f.to_csv(RES / "forecasts.csv", index=False)
    ft_.to_csv(RES / "forecast_scores.csv", index=False)
    R["forecast_cw"] = cw
    outlook().to_csv(RES / "outlook.csv", index=False)
    json.dump(R, open(RES / "stats.json", "w"), indent=1, default=float)
    print(json.dumps({k: v for k, v in R.items()}, indent=1, default=lambda x: round(float(x), 4)))


if __name__ == "__main__":
    main()
