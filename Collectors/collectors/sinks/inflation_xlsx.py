"""One Excel workbook of everything under ``Dataset/BPS-Inflation``.

The CSVs stay the source of truth: the dashboard reads them and the collectors
merge into them.  This workbook is *derived* from them, rebuilt whole after an
inflation run, so it is always a copy of what the CSVs hold and never a second
place where data can be edited and then lost.  Edits made in it are
overwritten by the next run; it says so on its first sheet.

Sheets, each with real Excel dates and numbers rather than text:

* ``M-to-M``      -- ``Inflasi Bulanan (M-to-M).csv``: date, headline m-to-m
* ``Y-on-Y``      -- ``Inflasi (Y-on-Y).csv``: date, headline m-to-m, y-on-y
* ``Components``  -- ``bi_inflation_long.csv`` turned wide: a column per component
* ``Provinces``   -- ``provinsi_yoy_wide.csv``: a column per region

It is rebuilt only when a CSV is newer than it, or it is missing, so a run
that changed nothing leaves it alone.
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from .. import paths

NAME = "BPS-Inflation.xlsx"

#: Sheet -> source file.  Order is the workbook's order.
SHEETS: dict[str, str] = {
    "M-to-M": "Inflasi Bulanan (M-to-M).csv",
    "Y-on-Y": "Inflasi (Y-on-Y).csv",
    "Components": "bi_inflation_long.csv",
    "Provinces": "provinsi_yoy_wide.csv",
}
COMPONENTS = ("headline", "core", "administered", "volatile")


@dataclass
class ExportReport:
    path: Path
    written: bool = False
    sheets: dict[str, int] = field(default_factory=dict)
    reason: str = ""
    warnings: list[str] = field(default_factory=list)

    def describe(self) -> str:
        if not self.written:
            return f"{self.path.name}: {self.reason or 'up to date'}"
        rows = ", ".join(f"{sheet} {n}" for sheet, n in self.sheets.items())
        return f"{self.path.name}: rebuilt from the CSVs ({rows} rows)"


def _date(text: str) -> dt.date | None:
    text = text.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def _number(text: str):
    try:
        return float(text)
    except ValueError:
        return None


def _rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header = [h for h in (reader.fieldnames or [])]
        return header, list(reader)


def tables(root: Path) -> dict[str, tuple[list[str], list[list]]]:
    """Each sheet as a header and rows of dates and floats."""
    out: dict[str, tuple[list[str], list[list]]] = {}
    for sheet, name in SHEETS.items():
        path = root / name
        if not path.exists():
            continue
        header, rows = _rows(path)
        if sheet == "Components":
            wide: dict[dt.date, dict[str, float | None]] = {}
            for row in rows:
                day = _date(row.get("date", ""))
                if day:
                    wide.setdefault(day, {})[row.get("series", "").strip().lower()] = _number(row.get("inflation", ""))
            out[sheet] = (
                ["date", *COMPONENTS],
                [[day, *(wide[day].get(c) for c in COMPONENTS)] for day in sorted(wide)],
            )
            continue
        # The Y-on-Y file's first column is an unnamed pandas index: not data.
        columns = [h for h in header if h.strip()]
        body = []
        for row in rows:
            day = _date(row.get("date", ""))
            if day is None:
                continue
            body.append([day, *(_number(row.get(c, "")) for c in columns if c != "date")])
        out[sheet] = (["date", *(c for c in columns if c != "date")], sorted(body, key=lambda r: r[0]))
    return out


def _stale(target: Path, root: Path) -> str:
    """Why the workbook needs rebuilding, or ``""`` when it does not."""
    if not target.exists():
        return "missing"
    built = target.stat().st_mtime
    newer = [name for name in SHEETS.values() if (root / name).exists() and (root / name).stat().st_mtime > built]
    return f"{newer[0]} is newer" if newer else ""


def export(*, root: Path | None = None, target: Path | None = None, dry_run: bool = False, force: bool = False) -> ExportReport:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    root = Path(root or paths.BPS_INFLATION)
    target = Path(target or root / NAME)
    report = ExportReport(path=target)
    reason = "forced" if force else _stale(target, root)
    if not reason:
        report.reason = "up to date with the CSVs"
        return report
    if dry_run:
        report.reason = f"would be rebuilt ({reason})"
        return report

    workbook = Workbook()
    about = workbook.active
    about.title = "About"
    for line in (
        ["BPS inflation, copied from the CSV files in Dataset/BPS-Inflation"],
        ["Rebuilt by `python Collectors/run.py inflation` after every run that changes a CSV."],
        ["Edits made here are overwritten by the next run: change the CSVs instead."],
        [],
        ["Sheet", "Source file"],
        *([sheet, name] for sheet, name in SHEETS.items()),
    ):
        about.append(line)
    about["A1"].font = Font(bold=True)
    about.column_dimensions["A"].width = 14
    about.column_dimensions["B"].width = 36

    for sheet, (header, rows) in tables(root).items():
        ws = workbook.create_sheet(sheet)
        ws.append(header)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append(row)
        for r in range(2, len(rows) + 2):
            ws.cell(r, 1).number_format = "yyyy-mm"
        ws.freeze_panes = "B2"
        ws.column_dimensions["A"].width = 10
        for c in range(2, len(header) + 1):
            ws.column_dimensions[get_column_letter(c)].width = max(10, min(32, len(header[c - 1]) + 2))
        report.sheets[sheet] = len(rows)

    temporary = target.with_name(f".{target.name}.tmp")
    workbook.save(temporary)
    try:
        temporary.replace(target)
    except PermissionError:
        temporary.unlink(missing_ok=True)
        report.reason = "not rebuilt"
        report.warnings.append(
            f"could not replace {target.name}: it is open in another program (Excel locks the "
            f"files it has open). Close it and run again; the CSVs were updated regardless"
        )
        return report
    report.written = True
    return report
