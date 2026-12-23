"""Step 6. The machine learning study: early warning of elevated economic unrest next month (H4) and the risk score.

    python -m unrest.ml               writes results/ml.json and results/ml_*.csv (one to two minutes)

Every forecast is made as it would have been at the time: for origin t the model is tuned, trained and calibrated on
months whose outcome was already known at the end of t, then scores month t+1 once.
"""
import json
import warnings
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from scipy.special import expit, logit
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC
from xgboost import XGBClassifier

from . import features as ft
from .stats import SEED, stationary_indices

RES = ft.HERE / "results"
FIRST_TRAIN, LOCKED, INNER, GAP, RETUNE = 48, 24, 4, 1, 6
BLOCKS = {"all": ft.ECON + ft.HISTORY + ft.CALENDAR, "history": ft.HISTORY + ft.CALENDAR, "econ": ft.ECON + ft.CALENDAR}


def enet(C, l1_ratio):
    return LogisticRegression(solver="saga", C=C, l1_ratio=l1_ratio, max_iter=4000, tol=1e-3, random_state=0)


def rf(max_depth, min_samples_leaf):
    return RandomForestClassifier(250, max_depth=max_depth, min_samples_leaf=min_samples_leaf, max_features="sqrt", random_state=0)


def xgb(max_depth, n_estimators, reg_lambda):
    return XGBClassifier(max_depth=max_depth, n_estimators=n_estimators, reg_lambda=reg_lambda, learning_rate=0.05, subsample=0.8,
                         colsample_bytree=0.7, min_child_weight=3, random_state=0, n_jobs=1, verbosity=0)


def svm(C, gamma):
    return SVC(C=C, gamma=gamma)


def _grid(**k):
    out = [{}]
    for name, vals in k.items():
        out = [{**o, name: v} for o in out for v in vals]
    return out


# name: (builder, grid, feature block)
MODELS = {
    "History only (benchmark)": (enet, _grid(C=[.01, .03, .1, .3, 1], l1_ratio=[0, .5, 1]), "history"),
    "Economics only": (enet, _grid(C=[.01, .03, .1, .3, 1], l1_ratio=[0, .5, 1]), "econ"),
    "Elastic net": (enet, _grid(C=[.01, .03, .1, .3, 1], l1_ratio=[0, .5, 1]), "all"),
    "Random forest": (rf, _grid(max_depth=[2, 4], min_samples_leaf=[3, 8]), "all"),
    "XGBoost": (xgb, _grid(max_depth=[1, 2, 3], n_estimators=[40, 100], reg_lambda=[1, 10]), "all"),
    "SVM (RBF)": (svm, _grid(C=[.3, 1, 3], gamma=[.01, .03]), "all"),
}
BASE = ["Elastic net", "Random forest", "XGBoost", "SVM (RBF)"]
ENSEMBLES = ["Soft vote", "Stacked"]
CANDIDATES = BASE + ENSEMBLES


def inner_splits(n, k=INNER, gap=GAP):
    """Expanding windows inside the training data, with a gap between the fitting and the checking months."""
    size = max(n // (k + 2), 6)
    for i in range(k):
        stop = n - (k - 1 - i) * size
        yield np.arange(0, stop - size - gap), np.arange(stop - size, stop)


def _fit(build, params, X, y):
    return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(), build(**params)).fit(X, y)


def _raw(m, X):
    """Score on the log-odds scale."""
    if hasattr(m[-1], "decision_function"):
        return m.decision_function(X)
    return logit(np.clip(m.predict_proba(X)[:, 1], 1e-3, 1 - 1e-3))


def _platt(raw, y):
    """Calibration map learnt on inner out-of-fold scores only."""
    if len(np.unique(y)) < 2:                                           # nothing to calibrate on: a smoothed frequency
        return lambda r: np.full(np.size(r), (y.sum() + 1) / (len(y) + 2))
    s = raw.std() or 1.0
    c = LogisticRegression(C=1.0).fit((raw / s)[:, None], y)
    return lambda r: c.predict_proba((np.atleast_1d(r) / s)[:, None])[:, 1]


def oof(build, params, X, y):
    r = np.full(len(y), np.nan)
    for a, b in inner_splits(len(y)):
        if len(np.unique(y[a])) == 2:
            r[b] = _raw(_fit(build, params, X[a], y[a]), X[b])
    return r


def tune(build, grid, X, y):
    best = (np.inf, grid[0])
    for p in grid:
        r = oof(build, p, X, y)
        k = ~np.isnan(r)
        loss = log_loss(y[k], np.clip(_platt(r[k], y[k])(r[k]), 1e-3, 1 - 1e-3), labels=[0, 1])
        best = min(best, (loss, p), key=lambda z: z[0])
    return best[1]


def forecast_one(train, row, params=None, names=tuple(MODELS)):
    """Fit everything on `train`, return calibrated probabilities for one unseen row."""
    y = train.y.values.astype(int)
    P, OOF, used = {"Base rate": y.mean()}, {}, {}
    for name in names:
        build, grid, block = MODELS[name]
        X = train[BLOCKS[block]].values.astype(float)
        p = (params or {}).get(name) or tune(build, grid, X, y)
        r = oof(build, p, X, y)
        k = ~np.isnan(r)
        cal = _platt(r[k], y[k])
        raw = _raw(_fit(build, p, X, y), row[BLOCKS[block]].values.astype(float)[None])
        P[name], used[name] = float(cal(raw)[0]), p
        OOF[name] = pd.Series(cal(r[k]), np.where(k)[0])
    if all(b in P for b in BASE):
        P["Soft vote"] = float(np.mean([P[b] for b in BASE]))
        Z = logit(np.clip(pd.DataFrame({b: OOF[b] for b in BASE}).dropna(), .01, .99))
        s = LogisticRegression(C=.1).fit(Z, y[Z.index])                 # strong shrinkage: four correlated inputs
        P["Stacked"] = float(s.predict_proba(logit(np.clip([[P[b] for b in BASE]], .01, .99)))[0, 1])
        P["disagreement"] = float(np.std([P[b] for b in BASE]))
    return P, used


def novelty(train, row, cols=ft.ECON):
    """Mahalanobis distance of today's economic inputs from the training months, as a percentile of theirs."""
    from sklearn.covariance import LedoitWolf
    m = make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler()).fit(train[cols])
    Z, z = m.transform(train[cols]), m.transform(row[cols].to_frame().T.astype(float))
    lw = LedoitWolf().fit(Z)
    return float((lw.mahalanobis(Z) < lw.mahalanobis(z)[0]).mean())


def labelled(D):
    return D[D.y.notna()]


def _chunk(args):
    """A run of consecutive origins that share one tuning, done at the first of them."""
    warnings.filterwarnings("ignore")
    L, ids = args
    out, params = [], None
    for i in ids:
        P, used = forecast_one(L.iloc[:i], L.iloc[i], params)
        params = params or used
        out.append({"origin": L.index[i], "target_month": L.target_month.iloc[i], "y": int(L.y.iloc[i]), **P,
                    "novelty": novelty(L.iloc[:i], L.iloc[i]), "params": json.dumps(used)})
    return out


def backtest(D):
    L = labelled(D)
    ids = list(range(FIRST_TRAIN, len(L)))
    chunks = [(L, ids[k:k + RETUNE]) for k in range(0, len(ids), RETUNE)]
    with ProcessPoolExecutor(4) as ex:
        return pd.DataFrame([r for c in ex.map(_chunk, chunks) for r in c])


# ---------------------------------------------------------------- evaluation
def risk_score(p, base):
    """0-100, with 50 at the base rate: the probability with the prior odds taken out."""
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return 100 * expit(logit(p) - logit(base))


def scores(y, p, base):
    y, p = np.asarray(y), np.clip(np.asarray(p, float), 1e-3, 1 - 1e-3)
    two = len(np.unique(y)) == 2
    b, ref = brier_score_loss(y, p), brier_score_loss(y, base)
    m = {"auprc": average_precision_score(y, p) if two else np.nan, "auc": roc_auc_score(y, p) if two else np.nan,
         "brier": b, "brier_skill": 1 - b / ref, "logloss": log_loss(y, p, labels=[0, 1])}
    if two and np.std(p) > 1e-6:
        m["cal_slope"] = float(LogisticRegression(C=1e6).fit(logit(p)[:, None], y).coef_[0, 0])
    return m


def with_ci(o, name, B=1000, block=6):
    y, p, base = o.y.values, o[name].values, o["Base rate"].values
    rng, est, boot = np.random.default_rng(SEED), scores(y, p, base), []
    for _ in range(B):
        i = stationary_indices(len(y), block, rng)
        s = scores(y[i], p[i], base[i]) if 0 < y[i].sum() < len(i) else None
        if s:
            boot.append([s[k] for k in ("auprc", "auc", "brier", "brier_skill", "logloss")])
    lo, hi = np.nanpercentile(boot, [2.5, 97.5], axis=0)
    for k, a, b in zip(("auprc", "auc", "brier", "brier_skill", "logloss"), lo, hi):
        est[k + "_lo"], est[k + "_hi"] = a, b
    return est


def paired(o, a, b, metric="brier", B=4000, block=6):
    """Improvement of model a over model b (positive is better), one-sided block-bootstrap p-value and 95% interval."""
    y = o.y.values
    rng = np.random.default_rng(SEED)
    if metric == "brier":
        dlt = (o[b] - y) ** 2 - (o[a] - y) ** 2
        f = lambda i: dlt.values[i].mean()
    else:
        fn = {"auc": roc_auc_score, "auprc": average_precision_score}[metric]
        f = lambda i: fn(y[i], o[a].values[i]) - fn(y[i], o[b].values[i])
    est, boot = f(np.arange(len(y))), []
    while len(boot) < B:
        i = stationary_indices(len(y), block, rng)
        if 0 < y[i].sum() < len(i):
            boot.append(f(i))
    boot = np.array(boot)
    return {"diff": float(est), "lo": float(np.percentile(boot, 2.5)), "hi": float(np.percentile(boot, 97.5)),
            "p": float((1 + (boot - est >= est).sum()) / (1 + B))}


def confusion(y, flag):
    y, flag = np.asarray(y, bool), np.asarray(flag, bool)
    tp, fp, fn, tn = (y & flag).sum(), (~y & flag).sum(), (y & ~flag).sum(), (~y & ~flag).sum()
    pr, rc = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
    return {"tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn), "precision": pr, "recall": rc,
            "f1": 2 * pr * rc / max(pr + rc, 1e-9), "specificity": tn / max(tn + fp, 1), "alert_rate": flag.mean(),
            "mcc": float((tp * tn - fp * fn) / max(np.sqrt(float((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))), 1e-9))}


def risk_coverage(o, name, cut):
    """Error on the months the model keeps when it hands its least certain months to an analyst."""
    s = risk_score(o[name], o["Base rate"])
    doubt = -(np.abs(s - cut) - 100 * o.disagreement)                   # near the cut-off, or models disagree
    wrong = ((s >= cut).astype(int) != o.y).values[np.argsort(doubt.values)]
    n = len(o)
    return pd.DataFrame([{"coverage": k / n, "error": wrong[:k].mean()} for k in range(int(.3 * n), n + 1)])


def pick_alert_cut(dev, name):
    """The score cut-off with the best F1 on development months (score 50 or more, so an alert always means raised risk)."""
    s = risk_score(dev[name], dev["Base rate"])
    grid = np.arange(50, 90, 1.0)
    return float(max(grid, key=lambda c: (confusion(dev.y, s >= c)["f1"], -c)))


def importance(D, name, every=3, draws=25):
    """How much worse the log loss gets out of sample when one group of inputs is replaced by random past months."""
    L = labelled(D)
    build, grid, block = MODELS[name]
    groups = {**{c: [c] for c in BLOCKS["all"]}, "ALL ECONOMIC": ft.ECON, "ALL HISTORY": ft.HISTORY, "ALL CALENDAR": ft.CALENDAR}
    rng, loss = np.random.default_rng(SEED), {g: [] for g in groups}
    cols = BLOCKS["all"]
    p = tune(build, grid, L.iloc[:FIRST_TRAIN][cols].values.astype(float), L.iloc[:FIRST_TRAIN].y.values.astype(int))
    for i in range(FIRST_TRAIN, len(L), every):
        X, y = L.iloc[:i][cols].values.astype(float), L.iloc[:i].y.values.astype(int)
        m, x, t = _fit(build, p, X, y), L.iloc[i][cols].values.astype(float), L.y.iloc[i]
        ll = lambda Z: -np.log(np.clip(np.where(t, expit(_raw(m, Z)), 1 - expit(_raw(m, Z))), 1e-3, 1)).mean()
        for g, cs in groups.items():
            Z = np.repeat(x[None], draws, 0)
            j = [cols.index(c) for c in cs]
            Z[:, j] = X[rng.integers(0, i, draws)][:, j]
            loss[g].append(ll(Z) - ll(x[None]))
    return pd.DataFrame({"input": list(loss), "loss_increase": [np.mean(v) for v in loss.values()], "se": [np.std(v) / np.sqrt(len(v)) for v in loss.values()]})


def main():
    warnings.filterwarnings("ignore")
    RES.mkdir(exist_ok=True)
    D = ft.design()
    o = backtest(D)
    names = ["Base rate"] + list(MODELS) + ENSEMBLES
    dev, lock = o.iloc[:-LOCKED], o.iloc[-LOCKED:]
    T = pd.DataFrame([{"model": n, "sample": s, "n": len(x), "events": int(x.y.sum()), **with_ci(x, n)}
                      for s, x in (("development", dev), ("locked", lock), ("all", o)) for n in names])
    T.to_csv(RES / "ml_scores.csv", index=False)
    d = T[T["sample"] == "development"].set_index("model")
    final = d.loc[CANDIDATES].auprc.idxmax()
    cut = pick_alert_cut(dev, final)
    o["score"] = risk_score(o[final], o["Base rate"])
    o["sample"] = ["development"] * len(dev) + ["locked"] * LOCKED
    o.to_csv(RES / "ml_forecasts.csv", index=False)
    B1 = "History only (benchmark)"
    R = {"labelled_months": len(labelled(D)), "events": int(labelled(D).y.sum()), "oos": len(o), "final_model": final, "alert_cut": cut,
         "H4": paired(o, "Elastic net", B1),
         "H4_auprc": paired(o, "Elastic net", B1, "auprc", 2000), "H4_auc": paired(o, "Elastic net", B1, "auc", 2000),
         "final_vs_benchmark": {s: {m: paired(x, final, B1, m, 2000) for m in ("brier", "auprc", "auc")} for s, x in (("development", dev), ("locked", lock), ("all", o))},
         "econ_only_vs_base_brier": paired(o, "Economics only", "Base rate", "brier", 2000),
         "confusion": {s: confusion(x.y, risk_score(x[final], x["Base rate"]) >= cut) for s, x in (("development", dev), ("locked", lock), ("all", o))},
         "confusion_benchmark": {s: confusion(x.y, risk_score(x[B1], x["Base rate"]) >= pick_alert_cut(dev, B1)) for s, x in (("development", dev), ("locked", lock))},
         "confusion_persistence": {s: confusion(x.y, D.loc[x.origin, "elevated_now"].values == 1) for s, x in (("development", dev), ("locked", lock), ("all", o))}}
    risk_coverage(o, final, cut).to_csv(RES / "ml_risk_coverage.csv", index=False)
    importance(D, final if final in MODELS else "Elastic net").to_csv(RES / "ml_importance.csv", index=False)
    # the forecast for the month after the data end
    L, last = labelled(D), D.iloc[-1]
    P, used = forecast_one(L, last)
    base = L.y.mean()
    R["now"] = {"origin": str(D.index[-1].date()), "target_month": str(last.target_month.date()), "probability": P[final], "base_rate": base,
                "score": float(risk_score(P[final], base)), "threshold_rate": float(last.threshold), "novelty": novelty(L, last), "disagreement": P["disagreement"],
                "all_models": P, "inputs": {c: float(last[c]) for c in ft.ECON + ft.HISTORY}}
    json.dump(R, open(RES / "ml.json", "w"), indent=1, default=float)
    print(T[T["sample"] != "all"][["model", "sample", "n", "events", "auprc", "auprc_lo", "auprc_hi", "auc", "auc_lo", "auc_hi", "brier", "brier_skill", "logloss", "cal_slope"]].round(3).to_string())
    print(json.dumps({k: v for k, v in R.items()}, indent=1, default=lambda x: round(float(x), 3)))


if __name__ == "__main__":
    main()
