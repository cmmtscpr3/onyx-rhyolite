"""Headline month-to-month inflation, extended from Bank Indonesia's year-on-year series.

Bank Indonesia republishes BPS's headline year-on-year inflation on
https://www.bi.go.id/en/statistik/indikator/data-inflasi.aspx, from January
2003 to the latest release, with an "Export" button that returns the whole
series as one workbook.  Unlike www.bps.go.id, bi.go.id serves datacentre
addresses, so this runs on GitHub's monthly runner.

The page has no month-to-month rate, but one follows from two consecutive
year-on-year rates and the month-to-month rate a year earlier, all as
percentages:

    (1 + mtm[t]) = (1 + yoy[t]) / (1 + yoy[t-1]) * (1 + mtm[t-12])

**It is an estimate.**  The year-on-year rates are rounded to two decimals,
so a derived month is good to about 0.01-0.02 points: measured on 2009-2026,
it reproduces the published rate to two decimals in about half the months and
within 0.02 in nearly all the rest.  It breaks for the twelve months after
BPS rebases the CPI to a new basket (2014, 2020, 2024 were off by up to 0.38),
because ``mtm[t-12]`` then belongs to the old basket.  So:

* An official rate always wins.  A month is taken, in order, from the
  national files, then from the headline series of ``bi_inflation_long.csv``,
  and is derived only when neither has it.  A derived month fills a blank and
  never revises a value on file; when BPS's own table is read later, its
  official rate replaces the estimate as an ordinary, reported revision.
* Before anything is written, the last twelve months that are on file
  officially are derived the same way.  If they miss by more than
  :data:`MAX_BACKTEST_ERROR` on average -- a rebase, or a page misread -- the
  run writes nothing.

Only the headline rate can be derived: the page carries no components.
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import io
import re

import requests

from .. import paths
from ..dates import MONTHS
from ..errors import SourceUnavailable
from ..http import BlockedError, FetchError, fetch, looks_blocked, session
from ..model import Obs
from ..sinks import bps_inflation_files as files

URL = "https://www.bi.go.id/en/statistik/indikator/data-inflasi.aspx"
#: The ASP.NET control whose postback returns the series as a workbook.
_EXPORT = re.compile(r"__doPostBack\(&#39;([^&]*ButtonExport)&#39;")
_INPUT = re.compile(r"<input\b[^>]*>", re.I)

#: Mean absolute error allowed when re-deriving the last twelve official months.
#: Rounding alone gives about 0.01; a rebase gives 0.1 and more.
MAX_BACKTEST_ERROR = 0.04
BACKTEST_MONTHS = 12


class DerivationError(ValueError):
    """The year-on-year series does not reproduce the months already on file."""


def _months_back(day: dt.date, n: int) -> dt.date:
    index = day.year * 12 + day.month - 1 - n
    return dt.date(index // 12, index % 12 + 1, 1)


# ------------------------------------------------------------------ the page
def _form(markup: str) -> dict[str, str]:
    """The page's hidden and text inputs, as its own postback would send them."""
    form: dict[str, str] = {}
    for tag in _INPUT.findall(markup):
        name = re.search(r'\bname="([^"]+)"', tag)
        kind = re.search(r'\btype="([^"]+)"', tag)
        if not name or (kind and kind.group(1).lower() not in ("hidden", "text")):
            continue
        given = re.search(r'\bvalue="([^"]*)"', tag)
        form[html.unescape(name.group(1))] = html.unescape(given.group(1)) if given else ""
    return form


def fetch_export(sess: requests.Session | None = None) -> bytes:
    """The whole series as the page's "Export" button gives it: an .xlsx."""
    sess = sess or session()
    try:
        page = fetch(URL, sess=sess).text()
    except (BlockedError, FetchError) as exc:
        raise SourceUnavailable(str(exc)) from exc
    target = _EXPORT.search(page)
    if not target:
        raise SourceUnavailable("the BI inflation page has no Export button any more; its layout changed")
    form = _form(page)
    form["__EVENTTARGET"] = target.group(1)
    form["__EVENTARGUMENT"] = ""
    try:
        response = sess.post(URL, data=form, timeout=(20, 90))
    except requests.RequestException as exc:
        raise SourceUnavailable(f"{type(exc).__name__} exporting {URL}: {exc}") from exc
    if looks_blocked(response) or not response.ok or not response.content.startswith(b"PK"):
        raise SourceUnavailable(
            f"the Export button answered HTTP {response.status_code} "
            f"({response.headers.get('Content-Type', '?')}), not a workbook"
        )
    return response.content


def parse_export(content: bytes) -> dict[dt.date, float]:
    """``{month: year-on-year %}`` from the exported workbook.

    Rows read ``No | Period | Inflation Data``: ``November 2026 | 3.01 %``.
    The month names are Indonesian in the export even from the English page.
    The oldest row, December 2002, reads ``0.00 %`` and is a placeholder: a
    zero is only believed when the months around it are near zero too.
    """
    from openpyxl import load_workbook

    sheet = load_workbook(io.BytesIO(content), read_only=True, data_only=True).active
    rates: dict[dt.date, float] = {}
    for row in sheet.iter_rows(values_only=True):
        cells = [c for c in row if c is not None]
        period = next((c for c in cells if isinstance(c, str) and re.search(r"(19|20)\d{2}", c)), None)
        rate = next((c for c in cells if isinstance(c, str) and c.strip().endswith("%")), None)
        if not period or rate is None:
            continue
        words = period.lower().split()
        month = next((MONTHS[w] for w in words if w in MONTHS), None)
        year = next((int(w) for w in words if re.fullmatch(r"(19|20)\d{2}", w)), None)
        try:
            value = float(rate.replace("%", "").replace(",", ".").strip())
        except ValueError:
            continue
        if month and year:
            rates[dt.date(year, month, 1)] = value
    if not rates:
        raise SourceUnavailable("the exported workbook held no month and rate")
    for day in sorted(rates):
        if rates[day] == 0.0:
            near = [rates.get(_months_back(day, n)) for n in (-1, 1)]
            if all(v is None or abs(v) > 1 for v in near):
                del rates[day]
    return rates


# ------------------------------------------------------------------ the arithmetic
def derive(yoy: dict[dt.date, float], mtm: dict[dt.date, float], day: dt.date) -> float | None:
    """``day``'s month-to-month rate from the year-on-year series, or ``None``."""
    before, year_ago = _months_back(day, 1), _months_back(day, 12)
    if day not in yoy or before not in yoy or year_ago not in mtm:
        return None
    return ((1 + yoy[day] / 100) / (1 + yoy[before] / 100) * (1 + mtm[year_ago] / 100) - 1) * 100


def backtest(yoy: dict[dt.date, float], official: dict[dt.date, float]) -> tuple[float, list[str]]:
    """Mean absolute error of the method over the last twelve official months it can reach."""
    checked = []
    for day in sorted(official, reverse=True):
        estimate = derive(yoy, official, day)
        if estimate is not None:
            checked.append((day, official[day], round(estimate, 2)))
        if len(checked) == BACKTEST_MONTHS:
            break
    if not checked:
        return 0.0, []
    error = sum(abs(est - real) for _, real, est in checked) / len(checked)
    worst = sorted(checked, key=lambda c: -abs(c[2] - c[1]))[:3]
    return error, [f"{d:%Y-%m} {real} derived {est}" for d, real, est in worst]


# ------------------------------------------------------------------ the files
def _on_file(root) -> tuple[dict[dt.date, float], dict[dt.date, float]]:
    """Official headline m-to-m: the national file's, and the component file's."""
    national: dict[dt.date, float] = {}
    with open(root / files.MTM_FILE, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            day = files._us_date(row.get("date", ""))
            value = files._float(row.get("inflation", ""))
            if day and value is not None:
                national[day] = value
    components: dict[dt.date, float] = {}
    path = root / files.LONG_FILE
    if path.exists():
        with open(path, newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                if row.get("series", "").strip().lower() != "headline":
                    continue
                day = files._iso_date(row.get("date", ""))
                value = files._float(row.get("inflation", ""))
                if day and value is not None:
                    components[day] = value
    return national, components


def plan(yoy: dict[dt.date, float], national, components) -> tuple[dict[dt.date, float], list[str]]:
    """The headline months to add after the national file's last, and how each was got."""
    if not national:
        raise SourceUnavailable(f"{files.MTM_FILE} is empty; there is no history to extend")
    known = {**components, **national}          # the national file wins where both have a month
    error, worst = backtest(yoy, known)
    if error > MAX_BACKTEST_ERROR:
        raise DerivationError(
            f"re-deriving the last {BACKTEST_MONTHS} official months from BI's year-on-year "
            f"series misses by {error:.3f} points on average ({'; '.join(worst)}): a CPI rebase "
            f"or a misread page; nothing written"
        )
    added: dict[dt.date, float] = {}
    notes: list[str] = []
    day = _months_back(max(national), -1)
    while day <= max(yoy):
        if day in components:
            added[day] = known[day] = components[day]
            notes.append(f"{day:%Y-%m} {components[day]} official, from {files.LONG_FILE}")
        else:
            estimate = derive(yoy, known, day)
            if estimate is None:
                notes.append(f"{day:%Y-%m} not derivable (a month it needs is missing); stopped")
                break
            added[day] = known[day] = round(estimate, 2) + 0.0
            notes.append(
                f"{day:%Y-%m} {added[day]} ESTIMATED from BI year-on-year {yoy[day]} "
                f"(the official BPS rate replaces it when read)"
            )
        day = _months_back(day, -1)
    notes.append(f"the method re-derives the last {BACKTEST_MONTHS} official months to {error:.3f} points on average")
    return added, notes


def collect(*, sess=None, since: dt.date | None = None, dry_run: bool = False, backups=None, html: str | None = None):
    """Extend the headline month-to-month files with the months BI has and they lack.

    ``html``: a workbook saved from the page's Export button, read instead of fetching.
    """
    if html and not str(html).lower().endswith((".xlsx", ".xls")):
        # `inflation --html` hands every collector in the group the same file.
        raise SourceUnavailable(f"{html} is not the workbook BI's Export button saves")
    content = open(html, "rb").read() if html else fetch_export(sess)
    yoy = parse_export(content)
    root = paths.BPS_INFLATION
    national, components = _on_file(root)
    added, notes = plan(yoy, national, components)
    if since:
        added = {d: v for d, v in added.items() if d >= since}
    observations = [
        Obs(series_id=f"{files.PREFIX}.headline.mtm", ref_date=day, value=value, unit="percent")
        for day, value in sorted(added.items())
    ]
    reports = files.update(observations, root=root, dry_run=dry_run, backups=backups, fill_only=True)
    if not reports:
        # Nothing new: report on the file that would have changed, so the run says so.
        from ..sinks.long_csv import UpsertReport

        report = UpsertReport(path=root / files.MTM_FILE, total=len(national), unchanged=len(national))
        report.warnings.append(f"BI's latest month is {max(yoy):%Y-%m}; nothing to add")
        return [report]
    reports[0].warnings.extend(notes)
    from ..sinks import inflation_xlsx

    return [*reports, inflation_xlsx.export(dry_run=dry_run)]
