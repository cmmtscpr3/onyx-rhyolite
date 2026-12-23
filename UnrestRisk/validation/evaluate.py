"""Precision and recall of the headline classifier on the blind sample.

    python validation/evaluate.py              uses sample_labelled.csv (first coder)
    python validation/evaluate.py second.csv   also prints Cohen's kappa against a second coder's file (id,label)

Labels: E economic unrest, O other unrest, N not about unrest in Indonesia at the time.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

H = Path(__file__).resolve().parent


def wilson(k, n, z=1.96):
    p, d = k / n, 1 + z * z / n
    m, h = (p + z * z / (2 * n)) / d, z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return m - h, m + h


s = pd.read_csv(H / "sample_labelled.csv").merge(pd.read_csv(H / "sample_key.csv"), on="id")
t = pd.crosstab(s.classifier, s.label).reindex(index=["econ", "other", "none"], columns=["E", "O", "N"], fill_value=0)
print(t)
out = {"table": t.to_dict("index")}
econ, unrest = s[s.classifier == "econ"], s[s.classifier != "none"]
for name, k, n in (("economic precision", (econ.label == "E").sum(), len(econ)),
                   ("economic headlines that are any unrest", (econ.label != "N").sum(), len(econ)),
                   ("other-unrest precision", (s[s.classifier == "other"].label == "O").sum(), (s.classifier == "other").sum()),
                   ("any-unrest precision", (unrest.label != "N").sum(), len(unrest)),
                   ("missed: unrest among rejected headlines", (s[s.classifier == "none"].label != "N").sum(), (s.classifier == "none").sum())):
    lo, hi = wilson(k, n)
    out[name] = [int(k), int(n), k / n, lo, hi]
    print(f"{name}: {k}/{n} = {k / n:.1%} (95% CI {lo:.1%} to {hi:.1%})")
json.dump(out, open(H.parent / "results/classifier.json", "w"), indent=1)
if len(sys.argv) > 1:
    b = pd.read_csv(sys.argv[1]).set_index("id").label.reindex(s.id).values
    a, ok = s.label.values, pd.notna(b)
    po = (a[ok] == b[ok]).mean()
    pe = sum((a[ok] == c).mean() * (b[ok] == c).mean() for c in "EON")
    print(f"Cohen's kappa: {(po - pe) / (1 - pe):.2f} on {ok.sum()} headlines")
