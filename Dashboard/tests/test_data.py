"""The loaders, against the real dataset files."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from dashboard import catalogue, data

EXPECTED_SERIES = {
    "bi_card_transactions": 6,
    "bi_consumer_survey": 48,
    "bi_emoney": 12,
    "bi_payment_system": 8,
    "bi_seki": 19,
    "ecommerce_gmv": 4,
    "ojk_dpk": 4,
    "qris_transactions": 4,
}


def test_every_series_file_loads_with_its_series(series):
    counts = series.groupby("dataset")["series_id"].nunique().to_dict()
    assert counts == EXPECTED_SERIES
    assert series["value"].notna().all()
    assert series["ref_date"].dtype.kind == "M"


def test_frequency_is_read_or_inferred_per_series(series):
    frequency = series.groupby("series_id")["frequency"].first()
    assert frequency["bi_emoney.value"] == "monthly"
    assert frequency["bi_card_transactions.credit.value"] == "monthly"
    assert frequency["bi_payment_system.currency_in_circulation"] == "monthly"
    # Two quarterly ratios sit beside monthly stocks in the same file.
    assert frequency["bi_payment_system.currency_to_gdp"] == "quarterly"
    assert frequency["bi_payment_system.currency_to_household_consumption"] == "quarterly"
    # Files that carry the column keep it.
    assert frequency["bi_seki.gdp_expenditure_current.gdp"] == "quarterly"
    assert frequency["bi_seki.deposits_by_owner.total"] == "monthly"
    assert frequency["qris_transactions.value.total"] == "monthly"
    assert (series["frequency"] != "").all()


@pytest.mark.parametrize(
    "dates, expected",
    [
        (["2026-01-01", "2026-01-08", "2026-01-15"], "weekly"),
        (["2026-01-01", "2026-02-01", "2026-03-01"], "monthly"),
        (["2025-03-01", "2025-06-01", "2025-09-01"], "quarterly"),
        (["2024-12-01", "2025-12-01"], "annual"),
        (["2022-12-01", "2023-12-01", "2024-04-01", "2024-05-01"], "irregular"),
        (["2026-01-01"], "irregular"),
    ],
)
def test_infer_frequency(dates, expected):
    assert data.infer_frequency([pd.Timestamp(d) for d in dates]) == expected


def test_every_catalogued_series_exists(series):
    ids = set(series["series_id"])
    for dataset in catalogue.DATASETS:
        for group in dataset.groups:
            missing = [sid for sid in group.series if sid not in ids]
            assert not missing, f"{dataset.key}/{group.key}: {missing}"
            assert set(group.default) <= set(group.series)
            assert set(group.labels) <= set(group.series)


def test_catalogue_covers_every_series_file(series):
    catalogued = {source for dataset in catalogue.DATASETS for source in dataset.sources}
    assert set(series["dataset"]) <= catalogued


def test_wide_keeps_the_requested_order(series):
    ids = ["bi_emoney.value_topup", "bi_emoney.value"]
    frame = data.wide(series, ids)
    assert list(frame.columns) == ids
    assert frame.index.is_monotonic_increasing and frame.index.is_unique
    assert frame.loc["2026-06-01", "bi_emoney.value"] == pytest.approx(337188.9, abs=0.1)


def test_spot_values(series):
    def value(series_id, date):
        row = series[(series["series_id"] == series_id) & (series["ref_date"] == date)]
        return float(row["value"].iloc[0])

    assert value("bi_consumer_survey.ikk", "2026-08-01") == pytest.approx(118.5)
    assert value("qris_transactions.volume.total", "2026-03-01") == pytest.approx(2118.0)
    assert value("bi_seki.deposits_by_owner.total", "2026-07-01") == pytest.approx(9666897.4, abs=0.1)


# ---------------------------------------------------------------------------
# PIHPS


def test_pihps_has_three_markets_of_31_commodities(pihps):
    counts = pihps.groupby("market")["commodity"].nunique()
    assert counts.to_dict() == {m: 31 for m in data.MARKETS}
    rows = data.pihps_commodities(pihps)
    assert len(rows) == 31
    assert (rows["level"] == 1).sum() == 10
    assert rows.iloc[0]["commodity"] == "Beras" and rows.iloc[0]["level"] == 1
    assert rows.iloc[1]["group"] == "Beras"


def test_pihps_weeks_are_unique_and_the_2023_overlap_is_dropped(pihps):
    assert not pihps.duplicated(["market", "commodity", "week"]).any()
    traditional_2024 = pihps[(pihps["market"] == "Traditional Market") & (pihps["week"].dt.year == 2024)]
    assert traditional_2024["week"].nunique() == 53
    assert pihps["week"].min() == pd.Timestamp("2019-01-01")
    assert pihps["week"].max() >= pd.Timestamp("2026-09-10")


def test_pihps_prices_are_numbers_and_dashes_are_missing(pihps):
    beras = pihps[(pihps["market"] == "Traditional Market") & (pihps["commodity"] == "Beras")]
    assert beras.set_index("week").loc["2026-09-10", "price"] == 16350
    assert pihps["price"].dtype.kind == "f"
    # Only a handful of cells are '-' in the source workbooks.
    assert 0 < pihps["price"].isna().sum() < 400


# ---------------------------------------------------------------------------
# ibid lots


def test_lots_parse_dates_plates_and_cities(lots):
    assert set(lots["category"]) == {"cars", "motorcycles"}
    # The files grow with every scrape, so these are shares, not counts.
    assert lots.attrs["dropped_undated"] < 0.01 * len(lots)
    assert lots.attrs["dropped_stray"] <= 5
    assert lots["auction_date"].min() >= pd.Timestamp("2026-07-01")
    cars = lots[lots["category"] == "cars"]
    assert len(cars) >= 5500
    # One row per vehicle: the collector keeps each vehicle's latest lot only.
    assert cars["plate"].nunique() >= 0.99 * len(cars)
    assert (lots["city"] == "").mean() < 0.01
    assert "JAKARTA" in set(lots["city"]) and "JAKARTA B" not in set(lots["city"])
    assert lots["model_year"].isna().mean() < 0.01
    assert lots["price_idr"].notna().all()
    assert lots["sold"].dtype == bool


@pytest.mark.parametrize(
    "title, expected",
    [
        # The trim is split off, so every Avanza counts as one Avanza.
        ("TOYOTA AVANZA 1.3 E MT (2019 - MT)", ("TOYOTA", "AVANZA", "")),
        ("TOYOTA AVANZA G 1.5 (2022 - MT)", ("TOYOTA", "AVANZA", "G")),
        # A body code no longer splits one nameplate into several models.
        ("DAIHATSU GRAN MAX PU STD 1.5 (2019 - MT)", ("DAIHATSU", "GRAN MAX", "PU STD")),
        ("DAIHATSU GRAN MAX BV AC 1.3 (2021 - MT)", ("DAIHATSU", "GRAN MAX", "BV AC")),
        # Two bikes that used to collapse into one keep their own trim.
        ("HONDA SUPRA X - 125 (2019 - MT)", ("HONDA", "SUPRA", "X")),
        ("HONDA SUPRA GTR - 150 (2016 - MT)", ("HONDA", "SUPRA", "GTR")),
        ("HONDA BEAT - 110 (2019 - AT)", ("HONDA", "BEAT", "")),
        ("HONDA REVO FIT FI 110 (2020 - MT)", ("HONDA", "REVO", "FIT FI")),
        # Brands of more than one word, and models that carry a digit.
        ("LAND ROVER RANGE ROVER EVQ 2.0 (2013 -", ("LAND ROVER", "RANGE ROVER", "EVQ")),
        ("HARLEY DAVIDSON FXLRST - 1923 (2024 -", ("HARLEY DAVIDSON", "FXLRST", "")),
        ("NISSAN GRAND LIVINA XV 1.5", ("NISSAN", "GRAND LIVINA", "XV")),
        ("HYUNDAI SANTA FE CRDI 2.2 (2018 - AT)", ("HYUNDAI", "SANTA FE", "CRDI")),
        ("MERCEDES-BENZ C-CLASS C 200 2.0 (2008 -", ("MERCEDES-BENZ", "C-CLASS", "C")),
        ("HYUNDAI H-1 - 2.4 (2016 - AT)", ("HYUNDAI", "H-1", "")),
        ("MAZDA 3 HATCHBACK 2.0 (2019 - AT)", ("MAZDA", "3", "HATCHBACK")),
        ("", ("", "", "")),
    ],
)
def test_parse_vehicle_splits_brand_model_and_trim(title, expected):
    assert data.parse_vehicle(title) == expected


def test_rows_that_are_not_one_vehicle_are_left_out(lots):
    assert not data.is_vehicle("PAKET 4 UNIT MOBIL")
    assert not data.is_vehicle("2 23 43 57")
    assert data.is_vehicle("TOYOTA AVANZA G 1.5 (2022 - MT)")
    assert lots.attrs["dropped_nonvehicle"] >= 1


def test_the_split_keeps_one_nameplate_together(lots):
    cars = lots[lots["category"] == "cars"]
    gran_max = cars[(cars["brand"] == "DAIHATSU") & (cars["model"] == "GRAN MAX")]
    # Every body code sits in the variant column, not in a model of its own.
    assert gran_max["variant"].str.startswith("PU").any()
    assert gran_max["variant"].str.startswith("BOX").any()
    assert not cars["model"].str.fullmatch(r"GRAN MAX (PU|BOX).*").any()
    assert "LAND ROVER" in set(cars["brand"]) and "LAND" not in set(cars["brand"])


def test_parse_auction_date_and_city():
    assert data.parse_auction_date("18 Agt 2026") == dt.date(2026, 8, 18)
    assert data.parse_auction_date("15 Sep 2026") == dt.date(2026, 9, 15)
    assert data.parse_auction_date("Segera Dilelang") is None
    card = "Lot 1 Grade C HONDA HR-V E 1.5 (2018 - AT) 2018 | AT | DD1751XBH Rp 172.000.000 *Terdapat Biaya PMK41 (1,1%) 16 Sep 2026 MAKASSAR LIVE"
    assert data.parse_city(card) == "MAKASSAR"
    assert data.parse_city("… Rp 46.000.000 18 Jul 2026 JAKARTA B LIVE") == "JAKARTA"
    assert data.parse_city("… Rp 46.000.000 18 Jul 2026 JAKARTA FLASH") == "JAKARTA"
    assert data.parse_city("no date here") == ""


def test_fingerprint_changes_with_the_files(tmp_path, monkeypatch):
    (tmp_path / "a.csv").write_text("x")
    before = data.fingerprint([tmp_path])
    assert before.files == 1
    (tmp_path / "b.csv").write_text("y")
    after = data.fingerprint([tmp_path])
    assert after.files == 2 and after.digest != before.digest


def test_spip_is_bucketed_into_three_categories():
    spip = catalogue.BY_KEY["spip"]
    assert spip.headings == ["E-money", "Cards", "Currency and BI-RTGS"]
    emoney = [group.key for group in spip.groups if group.heading == "E-money"]
    assert emoney == ["emoney_value", "emoney_volume", "emoney_instruments", "emoney_float", "emoney_outstanding"]
    assert [group.key for group in spip.groups if group.heading == "Cards"] == ["cards_value", "cards_volume", "cards_outstanding"]


# ---------------------------------------------------------------------------
# BPS inflation: the hand-uploaded CSVs


def test_bps_inflation_loads_three_monthly_frames(inflation):
    for frame in (inflation.national, inflation.components, inflation.provinces):
        assert isinstance(frame.index, pd.DatetimeIndex) and frame.index.is_monotonic_increasing and frame.index.is_unique
        assert (frame.index.day == 1).all()
        assert data.infer_frequency(frame.index) == "monthly"
    assert list(inflation.national.columns) == ["yoy", "mtm"]
    assert list(inflation.components.columns) == ["headline", "core", "administered", "volatile"]
    assert inflation.provinces.columns[0] == "INDONESIA" and len(inflation.provinces.columns) == 39
    assert inflation.national.index.min() == pd.Timestamp("2009-01-01")
    assert inflation.provinces.index.min() == pd.Timestamp("2024-01-01")
    assert inflation.latest == inflation.national.index.max()


def test_bps_inflation_reads_the_published_values(inflation):
    # BPS's export writes month-first dates: 12/1/2009 is December, not January.
    assert inflation.national.loc["2009-12-01", "yoy"] == pytest.approx(2.78, abs=0.01)
    assert inflation.national.loc["2013-07-01", "mtm"] == pytest.approx(3.29)
    assert inflation.national["yoy"].first_valid_index() == pd.Timestamp("2009-12-01")
    # BI's headline is the month-on-month rate BPS publishes, bar one month
    # where the two files disagree at source (February 2010: -0.08 vs 0.30).
    both = inflation.national["mtm"].to_frame("bps").join(inflation.components["headline"], how="inner").dropna()
    differs = both[(both["bps"] - both["headline"]).abs() > 1e-9]
    assert list(differs.index) == [pd.Timestamp("2010-02-01")]
    # Two months that were once blank at source have since been filled.
    assert inflation.components.loc[["2022-03-01", "2026-07-01"]].notna().all(axis=None)
    assert inflation.components.loc["2022-03-01", "headline"] == pytest.approx(0.66)


def test_headline_year_on_year_is_the_published_rate_where_there_is_one(inflation):
    published = inflation.provinces["INDONESIA"].dropna()
    assert inflation.published_from == published.index[0] == pd.Timestamp("2024-01-01")
    assert (inflation.national["yoy"].loc[published.index] == published).all()
    # Before the published series starts, the compounded rates stay.
    assert inflation.national["yoy"].loc["2023-12-01"] == pytest.approx(2.61, abs=0.01)


def test_bps_inflation_tolerates_a_missing_folder(tmp_path):
    empty = data.load_bps_inflation(tmp_path)
    assert empty.national.empty and empty.components.empty and empty.provinces.empty
    assert empty.latest is None
    assert list(empty.national.columns) == ["yoy", "mtm"]


@pytest.mark.parametrize(
    "column, label",
    [
        ("INDONESIA", "Indonesia"),
        ("PROV JAWA BARAT", "Jawa Barat"),
        ("PROV DKI JAKARTA", "DKI Jakarta"),
        ("PROV DI YOGYAKARTA", "DI Yogyakarta"),
        ("PROV KEPULAUAN BANGKA BELITUNG", "Kepulauan Bangka Belitung"),
    ],
)
def test_province_label(column, label):
    assert data.province_label(column) == label
