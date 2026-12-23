"""Step 3. Turn the filtered articles into the unrest series.

    python -m unrest.build --raw <raw dir>

Writes data/unrest_daily.csv (counts only: no headlines or links are stored in the repository) and the blind
validation sample. Counts are by the day GDELT first saw the article, so a count is known on the day itself.
"""
import argparse
import csv
import gzip
import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .classify import label, outlet, slug

HERE = Path(__file__).resolve().parent.parent
# outlets present in every year of the feed; used for the fixed-panel robustness check
PANEL = {"antaranews", "kompas", "tribunnews", "liputan6", "republika", "bisnis", "jpnn", "cnnindonesia", "viva",
         "okezone", "tempo", "merdeka", "sindonews"}


def month(path):
    days, outlets, pool = {}, Counter(), {"econ": [], "other": [], "none": []}
    seen = set()
    with gzip.open(path, "rt", encoding="utf8") as f:
        for line in f:
            r = line.rstrip("\n").split("\t")
            if len(r) != 6:
                continue
            dom, unrest, econ = label(r[5])
            if not dom:
                continue
            o, s = outlet(r[5]), slug(r[5])
            if (o, s) in seen and s.count("-") >= 2:            # the same story under two links
                continue
            seen.add((o, s))
            d = days.setdefault(r[0], Counter())
            p = o in PANEL
            outlets[o] += 1
            d["articles"] += 1
            d["articles_panel"] += p
            if unrest:
                k = "econ" if econ else "other"
                d[k] += 1
                d[k + "_panel"] += p
                pool[k].append(s)
            else:
                d["cameo14"] += r[2] != "0"
                if s.count("-") >= 2:
                    pool["none"].append(s)
            d["cameo14_all"] += r[2] != "0"
    m = path.name[:7]
    rng = random.Random(m)
    take = {k: rng.sample(v, min(len(v), 40)) for k, v in pool.items()}
    return m, days, outlets, take


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--raw", required=True)
    raw = Path(a.parse_args().raw)
    cols = ["articles", "articles_panel", "econ", "other", "econ_panel", "other_panel", "cameo14_all"]
    with ProcessPoolExecutor(4) as ex:
        res = list(ex.map(month, sorted(raw.glob("*.tsv.gz"))))
    (HERE / "data").mkdir(exist_ok=True)
    (HERE / "validation").mkdir(exist_ok=True)
    files = {}
    for p in raw.glob("*.files.csv"):
        for r in csv.DictReader(open(p)):
            files[r["day"]] = r["files_ok"]
    with open(HERE / "data/unrest_daily.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "files"] + cols)
        got = {d: c for _, days, _, _ in res for d, c in days.items()}
        for d in sorted(files):
            c = got.get(d, Counter())
            w.writerow([f"{d[:4]}-{d[4:6]}-{d[6:]}", files[d]] + [c[k] for k in cols])
    with open(HERE / "data/outlets_by_year.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["year", "outlet", "articles"])
        y = {}
        for m, _, o, _ in res:
            y.setdefault(m[:4], Counter()).update(o)
        for k, c in sorted(y.items()):
            for o, n in c.most_common(25):
                w.writerow([k, o, n])
    # blind sample: odd months only (the word lists were tuned on even months)
    rng, rows = random.Random(20261223), []
    for k, n in (("econ", 150), ("other", 150), ("none", 200)):
        pool = [(m, s) for m, _, _, t in res if int(m[5:]) % 2 for s in t[k]]
        rows += [(m, s, k) for m, s in rng.sample(pool, n)]
    rng.shuffle(rows)
    with open(HERE / "validation/sample_blind.csv", "w", newline="") as f, \
            open(HERE / "validation/sample_key.csv", "w", newline="") as g:
        w, v = csv.writer(f), csv.writer(g)
        w.writerow(["id", "headline", "label"])
        v.writerow(["id", "month", "classifier"])
        for i, (m, s, k) in enumerate(rows, 1):
            w.writerow([i, s, ""])
            v.writerow([i, m, k])


if __name__ == "__main__":
    main()
