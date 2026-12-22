"""The offline HTML: one file, every dataset, Plotly inlined once."""

from __future__ import annotations

import datetime as dt
import json
from html import unescape

import pytest

from dashboard import catalogue, charts, data, export, paths


@pytest.fixture(scope="session")
def html(series, pihps, lots, inflation):
    bundle = charts.Bundle(series=series, pihps=pihps, lots=lots, fingerprint=data.fingerprint(), inflation=inflation)
    return export.build_offline_html(bundle, now=dt.datetime(2026, 9, 16, 3, 0, tzinfo=dt.timezone.utc)).decode("utf-8")


def test_export_has_every_dataset_section_and_one_plotly(html):
    for dataset in catalogue.DATASETS:
        assert (f'id="{dataset.key}"' in html) == (dataset in catalogue.on_site()), dataset.key
    assert "Magpie" not in html and "Deposits by owner" not in html.replace("Deposits by owner group (table I.18)", "")
    assert html.count("<title>Indonesia Indicators</title>") == 1
    assert html.count("Plotly.newPlot") >= 20
    assert html.count("plotly.js v") == 1  # the library banner, inlined once
    assert "<!doctype html>" in html[:30]
    assert html.index("</head>") < html.index("<body>") < html.index('<div class="wrap">')
    assert 'src="http' not in html  # nothing fetched from a network


def test_export_size_is_reasonable(html):
    size = len(html.encode("utf-8"))
    assert 3_000_000 < size < 12_000_000, size


def test_export_fragment_has_no_skeleton(series, pihps, lots, inflation):
    bundle = charts.Bundle(series=series, pihps=pihps, lots=lots, fingerprint=data.fingerprint(), inflation=inflation)
    fragment = export.build_offline_html(bundle, standalone=False).decode("utf-8")
    assert fragment.startswith("<title>")
    assert "<html" not in fragment and "<body" not in fragment


def test_export_marks_the_sub_headings(html):
    expected = [heading for dataset in catalogue.on_site() for heading in dict.fromkeys(g.heading for g in catalogue.on_site_groups(dataset))
                if heading and heading != "Discontinued series"]
    assert html.count('<h3 class="subhead">') == len(expected) + 2  # and the briefing's two themes
    for heading in ("E-money", "Cards", "Currency and BI-RTGS", "Confidence indices"):
        assert f'<h3 class="subhead">{heading}</h3>' in html, heading


def test_export_carries_the_briefing_after_the_freshness_table(html):
    assert '<a href="#summary">Briefing Summary</a>' in html
    assert html.index('id="overview"') < html.index('id="summary"') < html.index('id="bps_inflation"')
    section = html[html.index('id="summary"'):html.index('id="bps_inflation"')]
    for heading in ("Consumption", "Inflation", "Trending Upwards", "Trending Downwards", "Possible New Regimes", "Outliers to Watch"):
        assert heading in section, heading
    briefing = json.loads((paths.SUMMARY / "briefing.json").read_text(encoding="utf-8"))
    assert briefing["inflation"]["points"][0]["text"] in unescape(section)
