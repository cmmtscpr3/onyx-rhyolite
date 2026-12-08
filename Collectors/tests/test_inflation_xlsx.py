"""The Excel copy of Dataset/BPS-Inflation, built from copies of the real CSVs."""

from __future__ import annotations

import datetime as dt
import os
import shutil

import pytest

from collectors.sinks import inflation_xlsx

from conftest import DATASET

openpyxl = pytest.importorskip("openpyxl")


@pytest.fixture
def root(tmp_path):
    for name in inflation_xlsx.SHEETS.values():
        shutil.copy2(DATASET / "BPS-Inflation" / name, tmp_path / name)
    return tmp_path


def test_every_csv_becomes_a_sheet_of_real_dates_and_numbers(root):
    report = inflation_xlsx.export(root=root)
    assert report.written
    book = openpyxl.load_workbook(root / inflation_xlsx.NAME)
    assert book.sheetnames == ["About", "M-to-M", "Y-on-Y", "Components", "Provinces"]

    mtm = list(book["M-to-M"].values)
    assert mtm[0] == ("date", "inflation")
    assert mtm[1][0].date() == dt.date(2009, 1, 1) and mtm[1][1] == -0.07

    # The unnamed pandas index column of the Y-on-Y file is not carried over.
    yoy = list(book["Y-on-Y"].values)
    assert yoy[0] == ("date", "inflation", "yoy") and yoy[1][2] is None and isinstance(yoy[12][2], float)

    components = list(book["Components"].values)
    assert components[0] == ("date", "headline", "core", "administered", "volatile")
    march_2022 = next(r for r in components if r[0] and r[0] != "date" and r[0].date() == dt.date(2022, 3, 1))
    assert march_2022[1:] == (0.66, 0.3, 0.73, 1.99)

    provinces = list(book["Provinces"].values)
    assert provinces[0][:2] == ("date", "INDONESIA") and len(provinces[0]) == 40  # date, INDONESIA, 38 provinces
    assert report.sheets == {"M-to-M": 213, "Y-on-Y": 213, "Components": 214, "Provinces": 33}


def test_it_is_rebuilt_only_when_a_csv_is_newer(root):
    assert inflation_xlsx.export(root=root).written
    again = inflation_xlsx.export(root=root)
    assert not again.written and "up to date" in again.describe()

    target = root / inflation_xlsx.NAME
    csv_file = root / inflation_xlsx.SHEETS["Provinces"]
    later = target.stat().st_mtime + 10
    os.utime(csv_file, (later, later))
    assert inflation_xlsx.export(root=root, dry_run=True).reason.startswith("would be rebuilt")
    assert inflation_xlsx.export(root=root).written


def test_a_dry_run_writes_no_workbook(root):
    report = inflation_xlsx.export(root=root, dry_run=True)
    assert not report.written and not (root / inflation_xlsx.NAME).exists()
    assert "missing" in report.describe()


def test_a_workbook_open_in_excel_is_reported_not_fatal(root, monkeypatch):
    def locked(self, target):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(type(root), "replace", locked)
    report = inflation_xlsx.export(root=root)
    assert not report.written and any("open in another program" in w for w in report.warnings)
    assert not any(p.name.endswith(".tmp") for p in root.iterdir())
