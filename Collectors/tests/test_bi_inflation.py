"""Headline m-to-m extended from BI's year-on-year series.

``bi_data_inflasi.xlsx`` is the real workbook BI's Export button returned on
9 December 2026 (January 2003 to November 2026).  The dataset files are copies
of the real ones, which end in September 2026 for the national headline.
"""

from __future__ import annotations

import datetime as dt
import shutil

import pytest

from collectors import cli, paths
from collectors.errors import SourceUnavailable
from collectors.model import Obs
from collectors.sinks import bps_inflation_files as files
from collectors.sources import bi_inflation as bi

from conftest import DATASET

pytest.importorskip("openpyxl")

NOV, OCT = dt.date(2026, 11, 1), dt.date(2026, 10, 1)


@pytest.fixture
def export(fixtures):
    return fixtures / "bi_data_inflasi.xlsx"


@pytest.fixture
def root(tmp_path, monkeypatch):
    for name in (files.MTM_FILE, files.YOY_FILE, files.LONG_FILE, "provinsi_yoy_wide.csv"):
        shutil.copy2(DATASET / "BPS-Inflation" / name, tmp_path / name)
    monkeypatch.setattr(paths, "BPS_INFLATION", tmp_path)
    return tmp_path


def _mtm(root):
    national, _ = bi._on_file(root)
    return national


def test_the_export_reads_every_month_and_drops_the_zero_placeholder(export):
    yoy = bi.parse_export(export.read_bytes())
    assert yoy[NOV] == 3.01 and yoy[OCT] == 3.23 and yoy[dt.date(2003, 1, 1)] == 8.68
    assert dt.date(2002, 12, 1) not in yoy          # "0.00 %" beside 8.68: a placeholder
    assert min(yoy) == dt.date(2003, 1, 1) and len(yoy) == 287


def test_november_is_derived_as_bi_announced_it(export, root):
    """BI's own release: November 2026 deflated 0.04% (mtm), 3.01% (yoy)."""
    yoy = bi.parse_export(export.read_bytes())
    assert round(bi.derive(yoy, _mtm(root), NOV), 2) == -0.04


def test_the_method_reproduces_the_official_months_outside_rebase_years(export, root):
    yoy = bi.parse_export(export.read_bytes())
    national, components = bi._on_file(root)
    official = {**components, **national}
    misses = []
    for day, real in official.items():
        estimate = bi.derive(yoy, official, day)
        # 2014, 2020, 2024: BPS rebased the CPI, and m-to-m a year back is another basket.
        if estimate is not None and day.year not in (2014, 2020, 2024):
            misses.append(abs(round(estimate, 2) - real))
    assert len(misses) > 150
    assert sum(m <= 0.02 for m in misses) / len(misses) > 0.95


def test_an_official_month_wins_and_only_the_missing_one_is_estimated(export, root):
    reports = bi.collect(html=str(export))
    mtm, yoy_file, long, _workbook = reports
    national = _mtm(root)
    # October is in the component file officially (0.22); the derivation would say 0.23.
    assert national[OCT] == 0.22 and national[NOV] == -0.04
    assert mtm.added == 2 and long.added == 1         # November's headline joins the component file
    assert any("2026-11 -0.04 ESTIMATED" in w for w in mtm.warnings)
    assert any("2026-10 0.22 official" in w for w in mtm.warnings)
    # The compounded y-on-y follows; it sits within rounding of BI's 3.01.
    last = (root / files.YOY_FILE).read_text().splitlines()[-1].split(",")
    assert last[1] == "11/1/2026" and abs(float(last[3]) - 3.01) < 0.05
    # A re-run adds nothing.
    again = bi.collect(html=str(export))
    assert not any(getattr(r, "written", False) for r in again)


def test_an_estimate_never_revises_a_value_on_file(root):
    """fill_only: an official rate on file is kept even where an estimate differs."""
    september = Obs(series_id="bps_inflation.headline.mtm", ref_date=dt.date(2026, 9, 1), value=0.35, unit="percent")
    reports = files.update([september], root=root, fill_only=True)
    assert not any(r.revised or r.written for r in reports)
    assert _mtm(root)[dt.date(2026, 9, 1)] == 0.3


def test_a_series_that_misses_the_official_months_writes_nothing(export, root, monkeypatch):
    """Shifted a month -- a misread page -- the backtest fails and nothing is written."""
    real = bi.parse_export(export.read_bytes())
    shifted = {bi._months_back(day, -1): value for day, value in real.items()}
    monkeypatch.setattr(bi, "parse_export", lambda _content: shifted)
    before = (root / files.MTM_FILE).read_bytes()
    with pytest.raises(bi.DerivationError, match="nothing written"):
        bi.collect(html=str(export))
    assert (root / files.MTM_FILE).read_bytes() == before


def test_the_export_button_is_pressed_with_the_pages_own_form(export, monkeypatch):
    page = (
        '<form><input type="hidden" name="__VIEWSTATE" value="abc" />'
        '<input type="text" name="ctl00$Search" value="" />'
        '<input type="submit" name="ctl00$Go" value="Go" />'
        '<a href="javascript:__doPostBack(&#39;ctl00$ctl51$g_x$ctl00$ButtonExport&#39;,&#39;&#39;)">Export</a></form>'
    )
    sent = {}

    class Response:
        def __init__(self, content, kind):
            self.content, self.ok, self.status_code = content, True, 200
            self.headers = {"Content-Type": kind}
            self.url = bi.URL

    class Session:
        def get(self, url, **_):
            return Response(page.encode(), "text/html")

        def post(self, url, data, **_):
            sent.update(data)
            return Response(export.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    content = bi.fetch_export(Session())
    assert content.startswith(b"PK")
    assert sent["__EVENTTARGET"] == "ctl00$ctl51$g_x$ctl00$ButtonExport"
    assert sent["__VIEWSTATE"] == "abc" and "ctl00$Go" not in sent


def test_a_page_without_the_export_button_is_a_skip(monkeypatch):
    class Response:
        content, ok, status_code, url = b"<html>redesigned</html>", True, 200, bi.URL
        headers = {"Content-Type": "text/html"}

    class Session:
        def get(self, url, **_):
            return Response()

    with pytest.raises(SourceUnavailable, match="Export button"):
        bi.fetch_export(Session())


def test_a_saved_bps_page_handed_to_the_inflation_target_is_skipped(fixtures, root):
    with pytest.raises(SourceUnavailable, match="not the workbook"):
        bi.collect(html=str(fixtures / "bps_inflation_rows.html"), dry_run=True)


def test_it_runs_on_githubs_monthly_runner_and_last_by_hand():
    assert "bi_inflation" in cli.GROUPS["monthly"]
    assert cli.INDICATORS["inflation"][-1] == "bi_inflation"
