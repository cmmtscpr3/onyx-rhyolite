"""Step 1. Download GDELT 2.0 translated event files and keep the Indonesian part.

Source: https://data.gdeltproject.org/gdeltv2/ (one file every 15 minutes since 18 Feb 2015, open licence).
The *translation* feed is used because it covers the Indonesian-language press; the English feed misses most
domestic protests. For each month we keep one row per distinct article (URL) that has at least one event located
in Indonesia, and whether any of those events is a CAMEO root 14 event (protest).

    python -m unrest.fetch_gdelt --out <raw dir> [--start 2015-03 --end 2026-11]

A finished month is skipped, so the run can be stopped and resumed. The full history is about 25 GB of downloads.
"""
import argparse
import calendar
import gzip
import io
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

BASE = "https://data.gdeltproject.org/gdeltv2/{}.translation.export.CSV.zip"
# column positions in the GDELT 2.0 event table
ROOT, NARTICLES, TONE, GEO_COUNTRY, GEO_ADM1, URL = 28, 33, 34, 53, 54, 60


def _stamps(month):
    y, m = map(int, month.split("-"))
    t, end = datetime(y, m, 1), datetime(y, m, calendar.monthrange(y, m)[1]) + timedelta(days=1)
    while t < end:
        yield t.strftime("%Y%m%d%H%M%S")
        t += timedelta(minutes=15)


def _get(session, stamp):
    """(stamp, status, rows); status is ok, absent (404: GDELT never published it) or failed."""
    for attempt in range(5):
        try:
            r = session.get(BASE.format(stamp), timeout=40)
            if r.status_code == 404:
                return stamp, "absent", []
            r.raise_for_status()
            z = zipfile.ZipFile(io.BytesIO(r.content))
            text = z.read(z.namelist()[0]).decode("utf8", "replace")
            rows = []
            for line in text.split("\n"):
                if "\tID\t" not in line:
                    continue
                c = line.split("\t")
                if len(c) == 61 and c[GEO_COUNTRY] == "ID":
                    rows.append((c[ROOT], c[GEO_ADM1], c[TONE], c[URL]))
            return stamp, "ok", rows
        except Exception:
            time.sleep(1 + 2 * attempt)
    return stamp, "failed", []


def month_job(args):
    import requests
    month, out, threads = args
    path = Path(out) / f"{month}.tsv.gz"
    if path.exists():
        return month, "skip", 0, 0, 0
    s = requests.Session()
    s.mount("https://", requests.adapters.HTTPAdapter(pool_connections=threads, pool_maxsize=threads))
    articles, status = {}, {}
    with ThreadPoolExecutor(threads) as ex:
        for stamp, st, rows in ex.map(lambda t: _get(s, t), _stamps(month)):
            status.setdefault(stamp[:8], []).append(st)
            for root, adm1, tone, url in rows:
                a = articles.setdefault(url, [stamp[:8], 0, 0, set(), tone])   # first day seen
                a[1] += 1
                if root == "14":
                    a[2] += 1
                    a[3].add(adm1)
    failed = sum(v.count("failed") for v in status.values())
    if failed:                                  # never save a month with silent holes
        return month, "INCOMPLETE", len(articles), 0, failed
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf8") as f:
        for url, (day, n, n14, adm, tone) in articles.items():
            f.write("\t".join([day, str(n), str(n14), "|".join(sorted(adm)), tone, url]) + "\n")
    with open(Path(out) / f"{month}.files.csv", "w") as f:
        f.write("day,files_ok,files_absent\n")
        for d, v in sorted(status.items()):
            f.write(f"{d},{v.count('ok')},{v.count('absent')}\n")
    tmp.rename(path)
    absent = sum(v.count("absent") for v in status.values())
    return month, "ok", len(articles), sum(a[2] > 0 for a in articles.values()), absent


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--start", default="2015-03")
    p.add_argument("--end", default="2026-11")
    p.add_argument("--procs", type=int, default=4)
    p.add_argument("--threads", type=int, default=16)
    a = p.parse_args()
    Path(a.out).mkdir(parents=True, exist_ok=True)
    y, m = map(int, a.start.split("-"))
    months = []
    while f"{y}-{m:02d}" <= a.end:
        months.append(f"{y}-{m:02d}")
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    with ProcessPoolExecutor(a.procs) as ex:
        for r in ex.map(month_job, [(x, a.out, a.threads) for x in reversed(months)]):
            print(*r, flush=True)


if __name__ == "__main__":
    main()
