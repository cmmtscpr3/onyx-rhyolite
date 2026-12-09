"""BPS table 2263, provincial year-on-year inflation, from a saved page.

The two province fixtures are synthetic -- BPS serves the page only to
browsers -- but carry the values already in ``provinsi_yoy_wide.csv`` for
January to September 2026, so a correct reading changes nothing there, and an
invented October.  They lay the table out two opposite ways.

``bps_province_2026.csv`` is the real CSV the table's download button gave
for 2026 (January to November), uploaded on 9 December 2026.
"""

from __future__ import annotations

import datetime as dt

import pytest

from collectors import cli, paths
from collectors.errors import SourceUnavailable
from collectors.sources import bps_inflation
from collectors.sources import bps_province_inflation as province
from collectors.sources.bps_inflation import TableError

from conftest import copy_bps_inflation


@pytest.fixture
def root(tmp_path, monkeypatch):
    copy_bps_inflation(tmp_path, (province.TARGET, "Inflasi (Y-on-Y).csv"))
    monkeypatch.setattr(paths, "BPS_INFLATION", tmp_path)
    return tmp_path


def _collect(fixtures, name, **options):
    report, _workbook = province.collect(html=str(fixtures / name), **options)
    return report


@pytest.mark.parametrize("name", ["bps_province_rows.html", "bps_province_columns.html"])
def test_only_the_new_month_is_new_whichever_way_round_the_table_is(fixtures, root, name):
    before = (root / province.TARGET).read_bytes()
    report = _collect(fixtures, name, dry_run=True)
    # INDONESIA and 38 provinces for October; January to September agree to the digit.
    assert (report.added, report.revised) == (39, 0) and report.unchanged == 39 * 9
    assert (root / province.TARGET).read_bytes() == before


def test_the_new_month_is_written_as_a_row_in_the_files_format(fixtures, root):
    before = (root / province.TARGET).read_text()
    report = _collect(fixtures, "bps_province_rows.html")
    after = (root / province.TARGET).read_text()
    assert report.written and after.startswith(before)
    row = after.splitlines()[-1].split(",")
    header = before.splitlines()[0].split(",")
    assert row[0] == "2026-10-01" and len(row) == len(header)
    assert row[header.index("INDONESIA")] == "3.18"           # 3.28 less the invented 0.10
    assert row[header.index("PROV DI YOGYAKARTA")] == "3.08"  # read as "D I Yogyakarta"
    # A second run is a no-op.
    assert not _collect(fixtures, "bps_province_rows.html").written


def test_a_region_the_file_has_no_column_for_is_reported_not_added(fixtures, root):
    report = _collect(fixtures, "bps_province_rows.html", dry_run=True)
    assert any("'KALIMANTAN RAYA'" in w and "no column" in w for w in report.warnings)


@pytest.mark.parametrize(
    "text, key",
    [
        ("PROV KEPULAUAN BANGKA BELITUNG", "KEPULAUAN BANGKA BELITUNG"),
        ("Kep. Bangka Belitung", "KEPULAUAN BANGKA BELITUNG"),
        ("Prov. D.I. Yogyakarta", "DI YOGYAKARTA"),
        ("Daerah Istimewa Yogyakarta", "DI YOGYAKARTA"),
        ("Province Papua Barat Daya", "PAPUA BARAT DAYA"),
        ("INDONESIA", "INDONESIA"),
    ],
)
def test_regions_match_however_bps_spells_them(text, key):
    assert province.region_key(text) == key


def test_the_index_base_is_not_taken_for_the_year_shown():
    """``(2022=100)`` arrives as ``(2022=`` once the label is cleaned."""
    assert province._years("Inflation of 38 Province (2022=") == set()
    assert province._years("Inflation of 38 Province (2022=100)") == set()
    assert province._years("October 2026") == {2026}


def test_a_page_naming_several_years_and_none_in_the_table_is_refused(fixtures, root):
    markup = (fixtures / "bps_province_rows.html").read_text()
    markup = markup.replace("<option selected>2026</option>", "<option>2026</option>")
    markup = markup.replace("<h1>", "<p>Data for 2025 and 2026</p><h1>")
    with pytest.raises(TableError, match="no year"):
        province.parse(markup, (root / province.TARGET).read_text().splitlines()[0].split(","))


def test_a_misread_table_disagrees_with_the_national_rate_and_writes_nothing(fixtures, root):
    """Shifted one month along, INDONESIA no longer matches the compounded national y-on-y."""
    markup = (fixtures / "bps_province_columns.html").read_text()
    for old, new in (("January 2026", "XX"), ("February 2026", "January 2026"), ("March 2026", "February 2026"),
                     ("April 2026", "March 2026"), ("May 2026", "April 2026"), ("June 2026", "May 2026"),
                     ("July 2026", "June 2026"), ("August 2026", "July 2026"), ("September 2026", "August 2026"),
                     ("October 2026", "September 2026"), ("XX", "October 2026")):
        markup = markup.replace(f">{old}<", f">{new}<")
    path = root / "shifted.html"
    path.write_text(markup)
    before = (root / province.TARGET).read_bytes()
    with pytest.raises(TableError, match="disagrees"):
        province.collect(html=str(path))
    assert (root / province.TARGET).read_bytes() == before


def test_the_table_908_page_is_skipped_not_failed(fixtures, root):
    """`inflation --html` hands one page to both collectors."""
    with pytest.raises(SourceUnavailable, match="not BPS table 2263"):
        province.collect(html=str(fixtures / "bps_inflation_rows.html"), dry_run=True)


def test_the_challenge_page_is_named_for_what_it_is(fixtures, root):
    with pytest.raises(SourceUnavailable, match="Cloudflare"):
        province.collect(html=str(fixtures / "bps_challenge.html"), dry_run=True)


def test_without_a_saved_page_the_province_table_is_read_through_the_browser(fixtures, root, monkeypatch, tmp_path):
    markup = (fixtures / "bps_province_rows.html").read_text(encoding="utf-8")
    calls = []

    def fake(**options):
        calls.append(options)
        return markup, tmp_path / "kept.html"

    monkeypatch.setattr(bps_inflation, "fetch_live", fake)
    report, _workbook = province.collect(dry_run=True)
    assert calls == [{"url": province.URL, "ready": province.TABLE_READY, "name": "bps_provinsi"}]
    assert report.added == 39 and any("kept.html" in w for w in report.warnings)


def test_the_english_table_908_reads_as_the_indonesian_one_does(fixtures):
    english, warnings = bps_inflation.read_saved(fixtures / "bps_inflation_en.html")
    indonesian, _ = bps_inflation.read_saved(fixtures / "bps_inflation_rows.html")
    assert warnings == []
    assert {(o.series_id, o.ref_date, o.value) for o in english} == {
        (o.series_id, o.ref_date, o.value) for o in indonesian
    }


def test_the_inflation_target_runs_both_tables(fixtures, root, capsys):
    assert cli.main(["inflation", "--html", str(fixtures / "bps_province_rows.html"), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "== bps_inflation\n   skipped:" in out
    assert "provinsi_yoy_wide.csv: 39 new" in out


def test_the_download_buttons_csv_reads_like_the_page(fixtures, root):
    """Title lines, a month header, a row per province, "-" for months to come."""
    report = _collect(fixtures, "bps_province_2026.csv")
    # October and November for 38 provinces and Indonesia; January to September
    # already match the file to the last digit.
    assert (report.added, report.revised) == (78, 0)
    rows = {line.split(",")[0]: line.split(",") for line in (root / province.TARGET).read_text().splitlines()}
    header = rows["date"]
    november = dict(zip(header, rows["2026-11-01"]))
    assert november["INDONESIA"] == "3.01" and november["PROV ACEH"] == "5.54"
    assert november["PROV PAPUA PEGUNUNGAN"] == "7.13"


def test_the_csvs_title_lines_give_the_year_not_the_index_base():
    markup = province.csv_markup(
        "38 Provinsi (2022=100),,\n,Inflasi Tahunan (Y-on-Y) (Persen),\n,2026,\n,Januari,Februari,Maret,April,Mei,Juni\n"
    )
    assert province._page_year(markup) == 2026
