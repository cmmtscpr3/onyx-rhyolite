"""Merging table 908 into the hand-uploaded files under ``Dataset/BPS-Inflation``.

Every test works on copies of the real files, so the formats pinned here are
the ones the dashboard actually reads.
"""

from __future__ import annotations

import csv
import datetime as dt
import shutil

import pytest

from collectors.model import Obs
from collectors.sinks import bps_inflation_files as sink
from collectors.sinks.backup import Backups

from conftest import DATASET

SOURCE = DATASET / "BPS-Inflation"
FILES = (sink.MTM_FILE, sink.YOY_FILE, sink.LONG_FILE)


@pytest.fixture
def root(tmp_path):
    for name in FILES:
        shutil.copy2(SOURCE / name, tmp_path / name)
    return tmp_path


def _obs(component, day, value, measure="mtm"):
    return Obs(
        series_id=f"bps_inflation.{component}.{measure}",
        ref_date=day,
        value=value,
        unit="percent",
    )


def _on_file():
    """Every m-to-m rate in ``bi_inflation_long.csv``, as the collector would emit it."""
    with open(SOURCE / sink.LONG_FILE, newline="") as handle:
        return [
            _obs(row["series"], dt.date.fromisoformat(row["date"]), float(row["inflation"]))
            for row in csv.DictReader(handle)
            if row["inflation"]
        ]


def _bytes(root):
    return {name: (root / name).read_bytes() for name in FILES}


def _rows(path):
    with open(path, newline="") as handle:
        return list(csv.reader(handle))


def test_the_files_own_rates_leave_the_component_file_byte_identical(root):
    before = _bytes(root)
    reports = sink.update(_on_file(), root=root, dry_run=True)
    mtm, yoy, long = reports
    assert not long.changed and long.unchanged > 800
    # The two headline files disagree with the component file in one month only,
    # and the component file has the BPS figure: February 2010 was +0.30%.
    for report in (mtm, yoy):
        assert report.revisions == [("headline", "2010-02", "-0.08", "0.3")]
        # October 2026 is in the component file and not yet in the headline ones.
        assert report.added == 1
    assert _bytes(root) == before


def test_a_new_month_is_appended_to_every_file_in_its_own_format(root):
    nov = dt.date(2026, 11, 1)
    new = [_obs(c, nov, v) for c, v in zip(sink.COMPONENTS, (0.17, 0.12, -0.05, 0.6))]
    new.append(_obs("headline", dt.date(2026, 10, 1), 0.22))
    new.append(_obs("headline", nov, 2.9, measure="ytd"))  # no home in these files
    reports = sink.update(new, root=root)
    assert [r.added for r in reports] == [2, 2, 4] and all(r.written for r in reports)

    assert _rows(root / sink.MTM_FILE)[-2:] == [["10/1/2026", "0.22"], ["11/1/2026", "0.17"]]

    yoy = _rows(root / sink.YOY_FILE)
    assert [row[:3] for row in yoy[-2:]] == [["213", "10/1/2026", "0.22"], ["214", "11/1/2026", "0.17"]]
    rates = [float(row[2]) for row in yoy[1:]]
    product = 1.0
    for rate in rates[-12:]:
        product *= 1 + rate / 100
    assert yoy[-1][3] == repr((product - 1) * 100)

    long = _rows(root / sink.LONG_FILE)
    assert ["2026-11-01", "headline", "0.17"] in long
    # Still grouped by series then date, so each new month sits after its own series.
    assert long[1:] == sorted(long[1:], key=lambda row: (row[1], row[0]))


def test_untouched_lines_keep_their_exact_bytes_and_endings(root):
    before = (root / sink.MTM_FILE).read_bytes()
    sink.update([_obs("headline", dt.date(2026, 11, 1), 0.17)], root=root)
    after = (root / sink.MTM_FILE).read_bytes()
    # This file is CRLF where the other two are LF; the new row follows suit.
    assert after == before + b"11/1/2026,0.17\r\n"



def test_a_revision_recompounds_only_the_twelve_months_it_reaches(root):
    before = _rows(root / sink.YOY_FILE)
    sink.update([_obs("headline", dt.date(2020, 6, 1), 0.50)], root=root)
    after = _rows(root / sink.YOY_FILE)
    moved = [b[1] for b, a in zip(before, after) if b != a]
    assert moved[0] == "6/1/2020" and moved[-1] == "5/1/2021" and len(moved) == 12


def test_a_hand_corrected_month_is_not_undone(root):
    before = _bytes(root)
    (_, _, long) = sink.update([_obs("core", dt.date(2022, 3, 1), 0.31)], root=root)
    assert not long.changed and not long.written
    assert any("March 2022" in warning for warning in long.warnings)
    assert _bytes(root) == before


def test_a_blank_is_filled(root):
    path = root / sink.LONG_FILE
    path.write_text(path.read_text().replace("2026-09-01,volatile,1.46", "2026-09-01,volatile,"))
    (_, _, long) = sink.update([_obs("volatile", dt.date(2026, 9, 1), 1.46)], root=root)
    assert long.added == 1 and "2026-09-01,volatile,1.46\n" in path.read_text()


def test_a_dry_run_writes_nothing_and_a_rerun_changes_nothing(root, tmp_path):
    new = [_obs("headline", dt.date(2026, 11, 1), 0.17)]
    before = _bytes(root)
    sink.update(new, root=root, dry_run=True)
    assert _bytes(root) == before

    backups = Backups(stamp="2026-12-08T000000Z", root=tmp_path / "Backup")
    assert any(r.written for r in sink.update(new, root=root, backups=backups))
    assert len(backups.taken) == 3
    once = _bytes(root)

    again = Backups(stamp="2026-12-08T000001Z", root=tmp_path / "Backup")
    assert not any(r.written for r in sink.update(new, root=root, backups=again))
    assert _bytes(root) == once and not again.taken
