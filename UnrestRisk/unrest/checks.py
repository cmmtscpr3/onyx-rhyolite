"""Step 7. Is the null real? Robustness of H4, and a positive control for the machine learning pipeline.

    python -m unrest.checks           writes results/ml_robustness.csv and results/ml_positive_control.csv

Positive control: keep the real inputs, replace the outcome with one that truly depends on the pressure index with a
known strength, and run the same tuning, training and calibration. If the pipeline finds the planted signal, its
failure to find one in the real data is information and not a bug.
"""
import warnings
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from scipy.special import expit

from . import features as ft
from . import ml
from .stats import SEED

PAIR = ("Elastic net", "History only (benchmark)")


def small_backtest(D):
    """The elastic net and the benchmark only, retuned every 12 months."""
    L, out, params = ml.labelled(D), [], None
    for i in range(ml.FIRST_TRAIN, len(L)):
        if (i - ml.FIRST_TRAIN) % 12 == 0:
            params = None
        P, used = ml.forecast_one(L.iloc[:i], L.iloc[i], params, PAIR)
        params = params or used
        out.append({"y": int(L.y.iloc[i]), **P})
    return pd.DataFrame(out)


def robust(args):
    warnings.filterwarnings("ignore")
    name, kw = args
    o = small_backtest(ft.design(**kw))
    a, b = (ml.scores(o.y, o[m], o["Base rate"]) for m in PAIR)
    t = ml.paired(o, *PAIR, B=2000)
    return {"check": name, "n": len(o), "events": int(o.y.sum()), "auc_econ": a["auc"], "auc_history": b["auc"], "auprc_econ": a["auprc"],
            "auprc_history": b["auprc"], "brier_gain": t["diff"], "lo": t["lo"], "hi": t["hi"], "p": t["p"]}


def control(args):
    """One simulated outcome: log-odds of elevated unrest rise by `beta` for each standard deviation of the index."""
    warnings.filterwarnings("ignore")
    beta, seed = args
    D = ft.design()
    L = ml.labelled(D).copy()
    z = (L.epi - L.epi.mean()) / L.epi.std()
    pr = expit(np.log(.25 / .75) + beta * z)
    L["y"] = (np.random.default_rng(SEED + seed).random(len(L)) < pr).astype(float)
    if L.y.iloc[:30].sum() < 3 or L.y.iloc[ml.FIRST_TRAIN:].sum() < 5:
        return None
    o = small_backtest(L)
    a, b = (ml.scores(o.y, o[m], o["Base rate"]) for m in PAIR)
    truth = ml.roc_auc_score(o.y, pr.values[ml.FIRST_TRAIN:])
    return {"beta": beta, "auc_econ": a["auc"], "auc_history": b["auc"], "auc_truth": truth, "significant": ml.paired(o, *PAIR, B=500)["p"] < .05}


def main():
    checks = [("Main definition (75th percentile, 24 months)", {}), ("70th percentile", {"q": .70}), ("80th percentile", {"q": .80}),
              ("12-month window", {"window": 12}), ("36-month window", {"window": 36}), ("Fixed panel of 13 outlets", {"panel": True})]
    sims = [(b, s) for b in (0, 1, 2, 3) for s in range(40)]
    with ProcessPoolExecutor(4) as ex:
        a, b = ex.map(robust, checks), ex.map(control, sims, chunksize=1)
        R, C = pd.DataFrame(list(a)), pd.DataFrame([x for x in b if x])
    R.to_csv(ml.RES / "ml_robustness.csv", index=False)
    C.to_csv(ml.RES / "ml_positive_control.csv", index=False)
    print(R.round(3).to_string())
    print(C.groupby("beta").agg(["mean", "size"]).round(2).to_string())


if __name__ == "__main__":
    main()
