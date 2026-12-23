"""Step 8. Figures for the paper, drawn from results/ only.   python -m unrest.figures   writes figures/*.png"""
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from . import features as ft

RES, OUT = ft.HERE / "results", ft.HERE / "figures"
BLUE, ORANGE, GREY, INK, SOFT, GRID = "#257de0", "#f47230", "#a9adb5", "#1c1f24", "#5d636e", "#e6e8ec"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": INK, "axes.labelcolor": SOFT, "xtick.color": SOFT,
                     "ytick.color": SOFT, "axes.edgecolor": GRID, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.titlelocation": "left", "axes.titlesize": 10.5, "axes.titlecolor": INK, "savefig.dpi": 200, "figure.facecolor": "white"})


def save(fig, name, title):
    fig.suptitle(title, x=0.01, ha="left", fontsize=12.5, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT / f"{name}.png")
    plt.close(fig)


def series():
    u = ft.unrest_monthly()
    X, _ = ft.economic_as_known()
    e = X.epi.reindex(u.index)
    fig, ax = plt.subplots(2, 1, figsize=(9, 5.4), sharex=True, height_ratios=[1.6, 1])
    ax[0].plot(u.index, u.rate, color=BLUE, lw=2)
    for m, t, dx in (("2015-11", "Nov 2015\nwage rules", 25), ("2020-10", "Oct 2020\nomnibus law", -25), ("2022-09", "Sep 2022\nfuel price rise", 25), ("2025-08", "Aug 2025", -25)):
        d = pd.Timestamp(m + "-01")
        ax[0].annotate(t, (d, u.rate[d]), xytext=(dx / 3, -4), textcoords="offset points", ha="left" if dx > 0 else "right", va="top", fontsize=9, color=SOFT)
    ax[0].set_title("Economic unrest: articles per 10,000 Indonesian articles")
    ax[0].set_ylim(0, 215)
    ax[1].axhline(0, color=GREY, lw=1)
    ax[1].plot(e.index, e, color=ORANGE, lw=2)
    ax[1].set_title("Economic Pressure Index, as known at each month end (0 = its own past average)")
    for a in ax:
        a.grid(axis="y", color=GRID)
        a.set_axisbelow(True)
    ax[1].xaxis.set_major_locator(mdates.YearLocator())
    ax[1].xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    save(fig, "fig1_series", "Unrest comes in spikes; economic pressure moves slowly")


def forest():
    r = pd.read_csv(RES / "robustness.csv")
    r["check"] = r.check.str.replace(" (placebo outcome)", "", regex=False)
    fig, ax = plt.subplots(figsize=(9, 4.4))
    y = np.arange(len(r))[::-1]
    for i, (_, t) in zip(y, r.iterrows()):
        c = ORANGE if t.check.startswith("Other") else BLUE
        ax.plot([t.lo, t.hi], [i, i], color=c, lw=2, solid_capstyle="round")
        ax.plot(t.irr, i, "o", color=c, ms=8, mec="white", mew=1.5)
        ax.text(1.42, i, f"{t.irr:.2f}  ({t.lo:.2f}–{t.hi:.2f})", va="center", fontsize=9)
    ax.axvline(1, color=SOFT, lw=1)
    ax.set_yticks(y, r.check)
    ax.set_xlim(.68, 1.6)
    ax.set_xticks([.7, .8, .9, 1, 1.1, 1.2, 1.3])
    ax.tick_params(axis="y", length=0, labelcolor=INK)
    ax.grid(axis="x", color=GRID)
    ax.set_axisbelow(True)
    ax.set_xlabel("Rate ratio for a one standard deviation rise in economic pressure (95% interval)", loc="left")
    save(fig, "fig2_effects", "No clear link with economic unrest; other unrest is lower when pressure is high")


def power():
    p, R = pd.read_csv(RES / "power.csv"), json.load(open(RES / "stats.json"))
    fig, ax = plt.subplots(figsize=(9, 3.9))
    ax.axhline(80, color=GREY, lw=1, ls=(0, (4, 3)))
    ax.text(1.495, 81.5, "80% power", ha="right", fontsize=9, color=SOFT)
    for c, col in (("power", GREY), ("size_adjusted", BLUE)):
        ax.plot(p.irr, 100 * p[c], "-o", color=col, lw=2, ms=6, mec="white")
    ax.annotate(f"Nominal 5% test\n(true false-alarm rate {100 * p.power[0]:.0f}%)", (p.irr[2], 100 * p.power[2]), xytext=(-8, 6), textcoords="offset points", ha="right", fontsize=9)
    ax.annotate("Corrected to a true 5%", (p.irr[3], 100 * p.size_adjusted[3]), xytext=(10, -10), textcoords="offset points", fontsize=9)
    ax.set_ylim(0, 104)
    ax.set_yticks([0, 20, 40, 60, 80, 100], ["0%", "20%", "40%", "60%", "80%", "100%"])
    ax.grid(axis="y", color=GRID)
    ax.set_axisbelow(True)
    ax.set_xlabel("True rate ratio for a one standard deviation rise in pressure")
    save(fig, "fig3_power", f"The design could reliably detect a rise of about {100 * (R['mde_irr_adjusted'] - 1):.0f}% or more")


def models():
    t = pd.read_csv(RES / "ml_scores.csv")
    order = ["History only (benchmark)", "Economics only", "Elastic net", "Random forest", "XGBoost", "SVM (RBF)", "Soft vote", "Stacked"]
    fig, ax = plt.subplots(1, 2, figsize=(9, 4.6), sharey=True)
    y = np.arange(len(order))[::-1]
    for a, m, ref, ttl in ((ax[0], "auc", .5, "ROC AUC (0.5 = coin toss)"), (ax[1], "brier_skill", 0, "Brier skill (0 = no better than the base rate)")):
        a.axvline(ref, color=SOFT, lw=1)
        for s, c, dy, n in (("development", GREY, .16, "57 development months"), ("locked", BLUE, -.16, "24 locked test months")):
            d = t[t["sample"] == s].set_index("model").loc[order]
            a.hlines(y + dy, d[m + "_lo"], d[m + "_hi"], color=c, lw=2)
            a.plot(d[m], y + dy, "o", color=c, ms=8, mec="white", mew=1.5, label=n)
        a.set_title(ttl)
        a.grid(axis="x", color=GRID)
        a.set_axisbelow(True)
        a.tick_params(axis="y", length=0, labelcolor=INK)
    ax[0].set_yticks(y, order)
    ax[0].set_xlim(0, 1)
    h, l = ax[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=2, frameon=False, bbox_to_anchor=(.55, -.005), fontsize=9)
    fig.suptitle("No model reliably beats the base rate", x=0.01, ha="left", fontsize=12.5, fontweight="bold")
    fig.tight_layout(rect=(0, .05, 1, 1))
    fig.savefig(OUT / "fig4_models.png")
    plt.close(fig)


def score():
    o, R = pd.read_csv(RES / "ml_forecasts.csv", parse_dates=["target_month"]), json.load(open(RES / "ml.json"))
    fig, ax = plt.subplots(figsize=(9, 4.2))
    lock = o[o["sample"] == "locked"].target_month.iloc[0]
    ax.axvspan(lock - pd.Timedelta(days=15), o.target_month.iloc[-1] + pd.Timedelta(days=20), color="#f3f4f6", lw=0)
    ax.text(lock, 103, "Locked test", fontsize=9, color=SOFT)
    ax.plot(o.target_month, o.score, color=GREY, lw=1.5, zorder=1)
    for v, c, n in ((0, GREY, "Not elevated"), (1, ORANGE, "Elevated unrest that month")):
        x = o[o.y == v]
        ax.plot(x.target_month, x.score, "o", color=c, ms=8 if v else 5, mec="white", mew=1.2, label=n, ls="none")
    ax.plot([pd.Timestamp("2020-01-01"), o.target_month.iloc[-1] + pd.Timedelta(days=25)], [R["alert_cut"]] * 2, color=INK, lw=1, ls=(0, (4, 3)))
    ax.text(o.target_month.iloc[-1] + pd.Timedelta(days=45), R["alert_cut"], f"Alert\ncut-off {R['alert_cut']:.0f}", fontsize=9, va="center")
    ax.annotate("Two false alarms after\nthe electricity discount", (pd.Timestamp("2025-04-01"), 93), xytext=(12, 0), textcoords="offset points", ha="left", va="center", fontsize=9, color=SOFT)
    ax.set_ylim(0, 108)
    ax.set_xlim(pd.Timestamp("2020-01-01"), pd.Timestamp("2027-06-15"))
    ax.set_ylabel("Risk score")
    ax.grid(axis="y", color=GRID)
    ax.set_axisbelow(True)
    ax.legend(loc="lower left", bbox_to_anchor=(.25, 0), frameon=False, ncol=2, fontsize=9)
    save(fig, "fig5_score", "The score does not separate elevated months from ordinary ones")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for f in (series, forest, power, models, score):
        f()
