"""BPS year-on-year inflation for Indonesia and its 38 provinces (2022=100).

BPS dynamic table 2263, read the way table 908 is -- in a visible browser
window, or from a saved page -- and merged into
``Dataset/BPS-Inflation/provinsi_yoy_wide.csv``::

    python Collectors/run.py inflation                              # both tables, in a browser
    python Collectors/run.py inflation --only bps_province_inflation
    python Collectors/run.py inflation --html saved_province_page.html
    python Collectors/run.py inflation --only bps_province_inflation --html export.csv

The CSV the table's download button gives is read the same way: its title
lines become the page's heading and its grid the table, so it goes through the
same placement and checks as a saved page.

**A dynamic table shows one year at a time**, chosen from a selector on the
page, and opens on the latest.  That is all a monthly refresh needs.  For
another year, pick it in the window before the table is read, or save that
year's page and pass it with ``--html``.

**Nothing about the layout is assumed** beyond what table 908 already taught:
every number is placed by the labels in its row and above it in its column,
and kept only when they name exactly one region and one month.  The year comes
from those labels too, or, when the table does not repeat it, from the one
year the page names around the table (the selector, the heading); a page that
names several and puts none in the table is refused rather than guessed at.

**Regions are matched by name to the file's own columns** (``PROV JAWA
BARAT``), ignoring case, punctuation and the ``Prov``/``Provinsi``/
``Province`` prefix, with BPS's abbreviations (``Kep.``, ``D.I.``) spelled
out.  A region the file has no column for is reported, never added: the file's
38 provinces are the 2022-base set, and a new column would be a decision, not
a merge.

**One check, against a different table.**  BPS's year-on-year rate for
INDONESIA must agree with the rate compounded from the national month-to-month
series in ``Inflasi (Y-on-Y).csv`` to within rounding.  When most months that
can be compared disagree, the table was misread -- a column under another
month's heading, say -- and nothing is written.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
from collections import Counter
from pathlib import Path

from .. import paths
from ..dates import MONTHS
from ..errors import SourceUnavailable
from ..sinks.bps_inflation_files import YOY_FILE, _File, _merge, _Row, _us_date, _write
from ..sinks.long_csv import UpsertReport
from . import bps_inflation
from .bps_inflation import TableError, tables, value

URL = (
    "https://www.bps.go.id/en/statistics-table/2/MjI2MyMy/"
    "year-on-year-inflation--y-on-y--of-38-province--2022-100-.html"
)
TARGET = "provinsi_yoy_wide.csv"
NATIONAL = "INDONESIA"

#: Provinces are named on every BPS regional table; Aceh comes first on all of them.
TABLE_READY = "table:has-text('Aceh'), table:has-text('Jawa Barat')"

#: The page must say it is year-on-year somewhere, or these are some other rates.
_YOY = re.compile(r"y\s*-?\s*on\s*-?\s*y|year\s*-?\s*on\s*-?\s*year|\byoy\b|tahunan", re.I)
_YEAR = re.compile(r"(?<!\d)20\d{2}(?!\d)")
_WORD = re.compile(r"[a-z]+")

#: How far BPS's INDONESIA y-on-y may sit from the rate compounded out of the
#: national m-to-m: both are rounded, and compounding rounded months drifts.
TOLERANCE = 0.15

_ABBREVIATIONS = (
    (re.compile(r"\bKEP\b"), "KEPULAUAN"),
    (re.compile(r"\bD\s*I\b"), "DI"),
    (re.compile(r"\bDAERAH ISTIMEWA\b"), "DI"),
    (re.compile(r"\bDAERAH KHUSUS IBUKOTA\b"), "DKI"),
)
_PREFIX = re.compile(r"^(?:PROVINSI|PROVINCE|PROV)\s+")


def region_key(text: str) -> str:
    """``Prov. Kep. Bangka Belitung`` and ``PROV KEPULAUAN BANGKA BELITUNG`` alike."""
    folded = re.sub(r"[^A-Z0-9]+", " ", text.upper()).strip()
    folded = _PREFIX.sub("", folded)
    for pattern, spelled in _ABBREVIATIONS:
        folded = pattern.sub(spelled, folded)
    return " ".join(folded.split())


#: ``2022=100``, the index base.  ``clean_label`` takes the trailing ``100)``
#: of ``(2022=100)`` for a footnote mark, so the ``100`` may already be gone.
_BASE = re.compile(r"20\d{2}\s*=\s*(?:100)?")


def _years(text: str) -> set[int]:
    """Years a label names; ``2022=100`` is the index base, not a year shown."""
    return {int(y) for y in _YEAR.findall(_BASE.sub(" ", text))}


def _months(text: str) -> set[int]:
    return {MONTHS[w] for w in _WORD.findall(text.lower()) if w in MONTHS}


def _page_year(markup: str) -> int | None:
    """The one year the page names outside its tables: the selector, the heading."""
    selected = re.findall(r"<option[^>]*\bselected\b[^>]*>\s*(20\d{2})\s*<", markup, re.I)
    if len(set(selected)) == 1:
        return int(selected[0])
    outside = re.sub(r"<table\b.*?</table>", " ", markup, flags=re.I | re.S)
    outside = re.sub(r"<(script|style|option)\b.*?</\1>", " ", outside, flags=re.I | re.S)
    outside = re.sub(r"<[^>]+>", " ", outside)
    # The table's base year (2022=100) and the BPS copyright line are not the year shown.
    outside = _BASE.sub(" ", outside)
    outside = re.sub(r"(?:©|copyright)\s*20\d{2}", " ", outside, flags=re.I)
    years = set(_YEAR.findall(outside))
    return int(years.pop()) if len(years) == 1 else None


def place(grid: list[list[str]], regions: dict[str, str], page_year: int | None):
    """``{(column, month): rate}`` for every number its labels name completely."""
    found: dict[tuple[str, dt.date], tuple[float, tuple[int, int]]] = {}
    unplaced: Counter = Counter()
    unknown: Counter = Counter()
    examples: dict[str, str] = {}
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            rate = value(cell)
            if rate is None:
                continue
            around = [grid[r][k] for k in range(c - 1, -1, -1) if grid[r][k] and value(grid[r][k]) is None]
            around += [grid[k][c] for k in range(r - 1, -1, -1) if grid[k][c] and value(grid[k][c]) is None]
            region = next((regions[region_key(t)] for t in around if region_key(t) in regions), None)
            month = next((next(iter(m)) for t in around if len(m := _months(t)) == 1), None)
            year = next((next(iter(y)) for t in around if len(y := _years(t)) == 1), None)
            year = year or page_year
            if region is None:
                # A row of numbers under a name the file does not know.
                name = next((t for t in around if not _months(t) and not _years(t)), None)
                if name:
                    unknown[name] += 1
                    continue
            missing = [n for n, got in (("region", region), ("month", month), ("year", year)) if got is None]
            if missing:
                reason = "no " + " or ".join(missing)
                unplaced[reason] += 1
                examples.setdefault(reason, f"{cell!r} at row {r + 1}, column {c + 1}")
                continue
            key = (region, dt.date(year, month, 1))
            earlier = found.setdefault(key, (rate, (r + 1, c + 1)))
            if earlier[0] != rate:
                raise TableError(
                    f"{region} {key[1]:%Y-%m} is {earlier[0]} at cell {earlier[1]} and {rate} at "
                    f"{(r + 1, c + 1)}: two numbers carry the same labels, so the table was misread"
                )
    return {k: v for k, (v, _) in found.items()}, unplaced, unknown, examples


def _compounded_national(root: Path) -> dict[dt.date, float]:
    path = root / YOY_FILE
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return {
            day: float(row["yoy"])
            for row in csv.DictReader(handle)
            if row.get("yoy") and (day := _us_date(row["date"]))
        }


def csv_markup(text: str) -> str:
    """A BPS CSV export as the page it came from: title lines, then the table.

    The export opens with title lines (the table's name, the base year, the year
    shown), then the grid.  The title lines go outside the table, where the page
    has its heading, so the year shown is read from them as from a saved page.
    """
    from html import escape

    rows = list(csv.reader(text.splitlines()))
    first = next((i for i, row in enumerate(rows) if sum(bool(_months(c)) for c in row) >= 6), 0)
    heading = " ".join(c for row in rows[:first] for c in row if c.strip())
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(c)}</td>" for c in row) + "</tr>" for row in rows[first:]
    )
    return f"<html><body><h1>{escape(heading)}</h1><table>{body}</table></body></html>"


def parse(markup: str, columns: list[str], *, root: Path | None = None):
    """``{(column, month): rate}`` from a saved page, and warnings."""
    root = Path(root or paths.BPS_INFLATION)
    grids = [grid for grid in tables(markup) if grid]
    if not grids:
        if "just a moment" in markup.lower():
            raise SourceUnavailable(
                "the saved page is Cloudflare's challenge, not the table: open it in a "
                "browser, wait for the table to appear, then save it"
            )
        raise SourceUnavailable("the saved page holds no table; save it once the table has rendered")
    regions = {region_key(name): name for name in columns if name != "date"}
    grids = [g for g in grids if sum(region_key(cell) in regions for row in g for cell in row) >= 5]
    if not grids:
        # Not an error: `inflation --html` hands the same page to both collectors.
        raise SourceUnavailable("the page holds no table of provinces (it is not BPS table 2263)")
    if not _YOY.search(re.sub(r"<[^>]+>", " ", markup)):
        raise SourceUnavailable("the province table does not say it is year-on-year; not read")

    page_year = _page_year(markup)
    rates: dict[tuple[str, dt.date], float] = {}
    unplaced: Counter = Counter()
    unknown: Counter = Counter()
    examples: dict[str, str] = {}
    for grid in grids:
        found, skipped, strangers, seen = place(grid, regions, page_year)
        unplaced.update(skipped)
        unknown.update(strangers)
        for reason, example in seen.items():
            examples.setdefault(reason, example)
        rates.update(found)
    if not rates:
        detail = "; ".join(f"{n} with {reason}, e.g. {examples[reason]}" for reason, n in unplaced.items())
        hint = " -- choose a single year in the window, or save one year's page" if "no year" in detail else ""
        raise TableError(f"found the province table but placed no number in it ({detail}){hint}")

    warnings = []
    national = _compounded_national(root)
    compared = [(d, v) for (col, d), v in rates.items() if col == NATIONAL and d in national]
    off = [f"{d:%Y-%m} {v} vs {national[d]:.2f}" for d, v in sorted(compared) if abs(v - national[d]) > TOLERANCE]
    if compared and len(off) * 2 > len(compared):
        raise TableError(
            f"INDONESIA's y-on-y disagrees with the rate compounded from the national m-to-m "
            f"in {len(off)} of {len(compared)} months ({', '.join(off[:3])}), so the table was "
            f"misread; nothing written"
        )
    if off:
        warnings.append(f"INDONESIA's y-on-y is off the compounded national rate for {', '.join(off)}")
    for name, n in unknown.most_common():
        warnings.append(f"skipped {n} number(s) for {name!r}: {TARGET} has no column for it")
    for reason, n in unplaced.most_common():
        warnings.append(f"skipped {n} number(s) with {reason}, e.g. {examples[reason]}")
    return rates, warnings


def update(rates, *, path: Path, dry_run: bool, backups) -> UpsertReport:
    """Merge into the wide file: a row per month, a column per region."""
    report = UpsertReport(path=path)
    data = _File.read(path)
    before = data.render()
    di = data.header.index("date")
    by_date = {}
    for row in data.rows:
        try:
            by_date[dt.date.fromisoformat(row.cells[di])] = row
        except ValueError:
            pass

    added_row = False
    for (column, day), rate in sorted(rates.items(), key=lambda item: (item[0][1], item[0][0])):
        ci = data.header.index(column)
        row = by_date.get(day)
        if row is None:
            cells = [""] * len(data.header)
            cells[di] = day.isoformat()
            row = by_date[day] = _Row(cells, None)
            data.rows.append(row)
            added_row = True
        while len(row.cells) < len(data.header):
            row.cells.append("")
        new = _merge(report, f"{column} {day:%Y-%m}", row.cells[ci], rate, None)
        if new is not None:
            row.cells[ci], row.raw = new, None
    if added_row:
        data.rows.sort(key=lambda r: r.cells[di])
    _write(path, before, data.render(), report, dry_run, backups)
    return report


def collect(*, sess=None, since: dt.date | None = None, dry_run: bool = False, backups=None, html: str | None = None):
    path = paths.BPS_INFLATION / TARGET
    if not path.exists():
        raise SourceUnavailable(f"{path} not found; this collector merges into it and never creates it")
    with open(path, newline="", encoding="utf-8-sig") as handle:
        columns = next(csv.reader(handle))

    extra = []
    if html:
        markup = Path(html).read_text(encoding="utf-8-sig", errors="replace")
        if str(html).lower().endswith(".csv"):
            markup = csv_markup(markup)
        rates, warnings = parse(markup, columns)
    else:
        markup, saved = bps_inflation.fetch_live(url=URL, ready=TABLE_READY, name="bps_provinsi")
        try:
            rates, warnings = parse(markup, columns)
        except (SourceUnavailable, TableError) as exc:
            raise type(exc)(f"{exc} (the page as rendered is kept at {saved})") from exc
        extra.append(f"the page as rendered is kept at {saved}; --html re-reads it without a browser")
    if since:
        rates = {k: v for k, v in rates.items() if k[1] >= since}
    report = update(rates, path=path, dry_run=dry_run, backups=backups)
    report.warnings.extend(warnings + extra)
    from ..sinks import inflation_xlsx

    return [report, inflation_xlsx.export(dry_run=dry_run)]
