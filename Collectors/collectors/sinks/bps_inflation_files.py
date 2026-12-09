"""Merge BPS table 908 into the hand-uploaded files under ``Dataset/BPS-Inflation``.

Those files predate the collector, are what the dashboard reads, and each has
its own shape, so each is merged in its own format rather than "normalised":

``Inflasi Bulanan (M-to-M).csv``
    ``date,inflation`` -- headline month-to-month, dated ``9/1/2026``.
``Inflasi (Y-on-Y).csv``
    ``,date,inflation,yoy`` -- a pandas index column, the same headline m-to-m,
    and the year-on-year rate *compounded from the last twelve m-to-m rates*
    at full precision (``3.29508864608834``), blank for the first eleven months.
    Table 908 publishes no y-on-y, so this is recomputed the way the file was
    made -- every existing value is reproduced exactly by that formula -- and
    only for the months whose twelve-month window a run changed.
``bi_inflation_long.csv``
    ``date,series,inflation`` -- m-to-m for ``headline``, ``core``,
    ``administered``, ``volatile``, ISO dates, ordered by series then date.

``provinsi_yoy_wide.csv`` comes from a different BPS table and is not touched.

The rules are the other sinks':

* A row a run does not change is re-emitted as the exact line that was read,
  line ending included, and a new row takes the header's ending: ``Inflasi
  Bulanan`` is CRLF while the other two are LF.
* A blank is filled; a real value that differs is revised and reported.
* :data:`PINNED` readings are never overwritten: they were corrected by hand
  because the source repeated another month, and a re-scrape must not undo that.
  A disagreement there is reported as a warning instead.
* Nothing changes, nothing is written and no backup is taken.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .. import paths
from ..model import Obs
from .long_csv import UpsertReport

PREFIX = "bps_inflation"
COMPONENTS = ("headline", "core", "administered", "volatile")

MTM_FILE = "Inflasi Bulanan (M-to-M).csv"
YOY_FILE = "Inflasi (Y-on-Y).csv"
LONG_FILE = "bi_inflation_long.csv"

#: ``(series, month)`` -> why the value on file wins over the source.
PINNED: dict[tuple[str, dt.date], str] = {
    (component, dt.date(2022, 3, 1)): (
        "corrected by hand from the official BPS release: the source table's March "
        "2022 row repeated March 2021"
    )
    for component in ("core", "administered", "volatile")
}

#: Values agree when they differ by less than this; BPS publishes two decimals.
_SAME = 1e-9


# ------------------------------------------------------------------ helpers
def _number(value: float) -> str:
    """A rate as the files write one: ``0.3``, ``-0.14``, ``0.0`` (never ``-0.0``)."""
    return repr(round(value, 2) + 0.0)


def _float(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _us_date(text: str) -> dt.date | None:
    try:
        return dt.datetime.strptime(text.strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def _us_text(day: dt.date) -> str:
    return f"{day.month}/{day.day}/{day.year}"


def _iso_date(text: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(text.strip())
    except ValueError:
        return None


def _months_back(day: dt.date, n: int) -> dt.date:
    index = day.year * 12 + day.month - 1 - n
    return dt.date(index // 12, index % 12 + 1, 1)


@dataclass
class _Row:
    cells: list[str]
    #: The line as read, ending included; ``None`` once the row is changed.
    raw: str | None


@dataclass
class _File:
    header_line: str
    header: list[str]
    rows: list[_Row]
    ending: str

    @classmethod
    def read(cls, path: Path) -> "_File":
        text = path.read_bytes().decode("utf-8-sig")  # not read_text: that folds CRLF to LF
        lines = text.splitlines(keepends=True)
        if not lines:
            raise ValueError(f"{path.name} is empty")
        header = next(csv.reader([lines[0]]))
        ending = "\r\n" if lines[0].endswith("\r\n") else "\n"
        rows = [_Row(next(csv.reader([line])), line) for line in lines[1:] if line.strip()]
        return cls(lines[0], header, rows, ending)

    def render(self) -> str:
        out = [self.header_line]
        for row in self.rows:
            if row.raw is not None:
                line = row.raw if row.raw.endswith(("\n", "\r")) else row.raw + self.ending
            else:
                buffer = io.StringIO()
                csv.writer(buffer, lineterminator=self.ending).writerow(row.cells)
                line = buffer.getvalue()
            out.append(line)
        return "".join(out)


def _merge(
    report: UpsertReport,
    label: str,
    old: str,
    new: float,
    pinned: str | None,
    fill_only: bool = False,
) -> str | None:
    """The text to store, or ``None`` to leave the cell as it is.

    ``fill_only`` is for estimates: they fill a blank and never revise a value
    already on file, which is official.
    """
    current = _float(old)
    if current is None:
        report.added += 1
        return _number(new)
    if abs(current - round(new, 2)) < _SAME or fill_only:
        report.unchanged += 1
        return None
    if pinned:
        report.unchanged += 1
        report.warnings.append(f"{label}: source says {_number(new)}, kept {old} ({pinned})")
        return None
    report.revised += 1
    report.revisions.append((label.split(" ")[0], label.split(" ")[-1], old, _number(new)))
    return _number(new)


def _write(path: Path, before: str, after: str, report: UpsertReport, dry_run: bool, backups) -> None:
    report.total = after.count("\n") - 1
    if after == before or dry_run:
        return
    if backups is not None:
        backups.snapshot(path)
    try:
        path.write_bytes(after.encode("utf-8"))
    except PermissionError as exc:
        raise PermissionError(
            f"cannot write {path.name}: it is open in another program (Excel locks the files "
            f"it has open). Close it and run again"
        ) from exc
    report.written = True


# ------------------------------------------------------------------ the files
def _update_national(
    path: Path,
    headline: dict[dt.date, float],
    *,
    date_column: str,
    value_column: str,
    dry_run: bool,
    backups,
    fill_only: bool = False,
    after_merge: Callable[[_File, set[dt.date]], None] | None = None,
) -> UpsertReport:
    report = UpsertReport(path=path)
    if not path.exists():
        report.warnings.append(f"{path.name} not found; not created")
        return report
    data = _File.read(path)
    before = data.render()
    di, vi = data.header.index(date_column), data.header.index(value_column)
    width = len(data.header)

    by_date: dict[dt.date, _Row] = {}
    for row in data.rows:
        day = _us_date(row.cells[di]) if len(row.cells) > di else None
        if day:
            by_date[day] = row

    changed: set[dt.date] = set()
    for day, rate in sorted(headline.items()):
        row = by_date.get(day)
        if row is None:
            cells = [""] * width
            cells[di], cells[vi] = _us_text(day), _number(rate)
            row = _Row(cells, None)
            data.rows.append(row)
            by_date[day] = row
            report.added += 1
            changed.add(day)
            continue
        new = _merge(report, f"headline {day:%Y-%m}", row.cells[vi], rate, None, fill_only)
        if new is not None:
            row.cells[vi], row.raw = new, None
            changed.add(day)

    if changed:
        # Newest last, as the files run; rows already in order keep their place.
        data.rows.sort(key=lambda r: _us_date(r.cells[di]) or dt.date.max)
        if after_merge:
            after_merge(data, changed)
    _write(path, before, data.render(), report, dry_run, backups)
    return report


def _recompute_yoy(data: _File, changed: set[dt.date]) -> None:
    """Index renumbered, and y-on-y recompounded wherever its window moved."""
    di, mi, yi = data.header.index("date"), data.header.index("inflation"), data.header.index("yoy")
    rates = {_us_date(r.cells[di]): _float(r.cells[mi]) for r in data.rows}
    for position, row in enumerate(data.rows):
        if row.cells[0] != str(position):
            row.cells[0], row.raw = str(position), None
        day = _us_date(row.cells[di])
        window = [_months_back(day, n) for n in range(11, -1, -1)]
        if row.raw is not None and not changed.intersection(window):
            continue
        product = 1.0
        for month in window:
            rate = rates.get(month)
            if rate is None:
                product = None
                break
            product *= 1 + rate / 100
        text = "" if product is None else repr((product - 1) * 100)
        if row.cells[yi] != text:
            row.cells[yi], row.raw = text, None


def _update_long(
    path: Path, mtm: dict[tuple[str, dt.date], float], *, dry_run: bool, backups, fill_only: bool = False
) -> UpsertReport:
    report = UpsertReport(path=path)
    if not path.exists():
        report.warnings.append(f"{path.name} not found; not created")
        return report
    data = _File.read(path)
    before = data.render()
    di, si, vi = (data.header.index(c) for c in ("date", "series", "inflation"))

    index = {(row.cells[si], _iso_date(row.cells[di])): row for row in data.rows}
    added = False
    for (series, day), rate in sorted(mtm.items()):
        row = index.get((series, day))
        if row is None:
            cells = [""] * len(data.header)
            cells[di], cells[si], cells[vi] = day.isoformat(), series, _number(rate)
            data.rows.append(_Row(cells, None))
            report.added += 1
            added = True
            continue
        new = _merge(report, f"{series} {day:%Y-%m}", row.cells[vi], rate, PINNED.get((series, day)), fill_only)
        if new is not None:
            row.cells[vi], row.raw = new, None
    if added:
        data.rows.sort(key=lambda r: (r.cells[si], r.cells[di]))
    _write(path, before, data.render(), report, dry_run, backups)
    return report


# ------------------------------------------------------------------ the entry
def update(
    observations: Iterable[Obs],
    *,
    root: Path | None = None,
    dry_run: bool = False,
    backups=None,
    fill_only: bool = False,
) -> list[UpsertReport]:
    """Merge table 908's month-to-month rates into the three national files.

    ``fill_only``: fill blanks and add months, never revise a value on file.
    """
    root = Path(root or paths.BPS_INFLATION)
    mtm: dict[tuple[str, dt.date], float] = {}
    for obs in observations:
        prefix, component, measure = (obs.series_id.split(".") + ["", "", ""])[:3]
        if prefix == PREFIX and component in COMPONENTS and measure == "mtm":
            mtm[component, obs.ref_date] = obs.value
    if not mtm:
        return []
    headline = {day: rate for (component, day), rate in mtm.items() if component == "headline"}
    return [
        _update_national(
            root / MTM_FILE, headline, date_column="date", value_column="inflation",
            dry_run=dry_run, backups=backups, fill_only=fill_only,
        ),
        _update_national(
            root / YOY_FILE, headline, date_column="date", value_column="inflation",
            dry_run=dry_run, backups=backups, fill_only=fill_only, after_merge=_recompute_yoy,
        ),
        _update_long(root / LONG_FILE, mtm, dry_run=dry_run, backups=backups, fill_only=fill_only),
    ]
