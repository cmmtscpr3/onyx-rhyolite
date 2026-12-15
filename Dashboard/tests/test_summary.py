"""The summary page's reader and markup, against the summary on file and against small made-up ones."""

from __future__ import annotations

import base64
import hashlib
import json
import re

import pandas as pd

from dashboard import summary

COLUMNS = [
    "period", "section", "rank", "series_id", "series", "group", "as_of", "latest_value", "previous_as_of", "previous_value",
    "previous_change", "tag", "change", "change_text", "size_text",
    "detail", "probability", "spark", "spark_end", "spark_mark", "spark_unit", "spark_what",
]


def _row(rank, series, *, period="week", section="up", change="+1.0%", tag="", spark="1;2;;4;5", mark=2, group="Food prices"):
    return dict(
        period=period, section=section, rank=rank, series_id=f"id.{rank}", series=series, group=group,
        as_of="30 Nov 2026", latest_value="11.00 IDR per kg", previous_as_of="23 Nov 2026", previous_value="10.00 IDR per kg",
        previous_change="+10.0%", tag=tag, change="1.0", change_text=change, size_text=change.lstrip("+"),
        detail="12 weeks earlier: 9.00 IDR per kg", probability="", spark=spark, spark_end="2026-11-30", spark_mark=mark,
        spark_unit="IDR per kg", spark_what="level",
    )


def _write(folder, rows, ai=None, *, digest=None):
    pd.DataFrame(rows, columns=COLUMNS).to_csv(folder / summary.FLAGS_FILE, index=False, lineterminator="\n")
    if ai is not None:
        actual = hashlib.sha256((folder / summary.FLAGS_FILE).read_bytes()).hexdigest()
        (folder / summary.AI_FILE).write_text(json.dumps({"flags_digest": digest or actual, **ai}), encoding="utf-8")
    return summary.load(folder)


def _svg(markup):
    """The small charts in a block of markup, decoded from their data URIs."""
    return [base64.b64decode(data).decode("utf-8") for data in re.findall(r'src="data:image/svg\+xml;base64,([^"]+)"', markup)]


def test_the_summary_on_file_loads_with_every_list_ranked():
    found = summary.load()
    assert found is not None, "EarlyWarning/data/summary/flags.csv is written by `python -m ews.summary`"
    assert set(found.flags["period"]) <= set(summary.PERIODS)
    assert set(found.flags["section"]) <= set(summary.SECTIONS)
    # Every group of series on file belongs to one of the two halves by name, none by default.
    assert set(found.flags["group"]) <= {group for groups in summary.THEME_GROUPS.values() for group in groups}
    flags = found.flags
    for (period, section), rows in flags.groupby(["period", "section"]):
        rows = rows.sort_values("rank")
        assert list(rows["rank"]) == list(range(1, len(rows) + 1)), (period, section)
        # Every row has a change to show, a line under its name and a chart.
        assert (rows["change_text"] != "").all() and (rows["detail"] != "").all()
        # The chart is the window the header names: 6 months or 12 weeks of change.
        assert (rows["spark"].str.count(";") == (6 if period == "month" else 12)).all(), (period, section)
        # Trend lists are in order of the size of the move, largest first.
        if section in ("up", "down"):
            sizes = rows["change"].astype(float).abs().tolist()
            assert sizes == sorted(sizes, reverse=True), (period, section)
    # Each half's list puts its monthly rows first, then its weekly ones, each in rank order.
    for theme in summary.THEMES:
        for section in summary.SECTIONS:
            rows = found.rows(theme, section)
            keys = list(zip(rows["period"].map({"month": 0, "week": 1}), rows["rank"]))
            assert keys == sorted(keys), (theme, section)


def test_payments_and_the_survey_are_consumption_and_prices_are_inflation():
    assert summary.theme_of("Payments") == summary.theme_of("Consumer survey") == "consumption"
    assert summary.theme_of("Inflation") == summary.theme_of("Food prices") == "inflation"


def test_no_summary_on_file_is_none_not_an_error(tmp_path):
    assert summary.load(tmp_path) is None
    assert summary.stamp(tmp_path) == ""
    assert summary.export_html(None) == ""


def test_a_list_shows_five_rows_and_folds_the_rest(tmp_path):
    found = _write(tmp_path, [_row(rank, f"Series {rank}") for rank in range(1, 8)])
    markup = summary.section_html(found, "inflation", "up")
    shown, folded = markup.split("<details")
    assert shown.count("<tr><td>") == 5 and folded.count("<tr><td>") == 2
    assert "Show all 7" in folded
    assert '<span class="sum-count">7</span>' in shown
    assert "Last 12 weeks" in shown and ">Change<" in shown
    # A short list has nothing to fold; an empty one says so.
    assert "<details" not in summary.section_html(_write(tmp_path, [_row(1, "Only one")]), "inflation", "up")
    empty = summary.section_html(found, "consumption", "regime")
    assert "None." in empty and "<table" not in empty and '<span class="sum-count">0</span>' in empty


def test_rows_carry_their_tags_their_latest_reading_and_the_line_under_it(tmp_path):
    rate = _row(1, "Core inflation, m-to-m", period="month", section="outlier", change="0.02%", tag="2-year low", group="Inflation")
    rate.update(as_of="Nov 2026", latest_value="0.02%", previous_as_of="Oct 2026", previous_value="0.12%", previous_change="",
                detail="Lowest level since Mar 2021.")
    rows = [_row(1, "Garlic, wholesale", section="down", change="−6.3%", tag="newly trending|against long-run trend"), rate]
    found = _write(tmp_path, rows)
    weekly = summary.section_html(found, "inflation", "down")
    assert weekly.count('class="sum-tag"') == 2 and "against long-run trend" in weekly
    # Under the name: the latest reading's date and value with its change from the reading before...
    assert '<div class="sum-latest">30 Nov 2026: 11.00 IDR per kg, +10.0% on 23 Nov 2026</div>' in weekly
    # ...then the line that explains why the series is listed, and the figure it is listed for.
    assert '<div class="sum-detail">12 weeks earlier: 9.00 IDR per kg</div>' in weekly
    assert "−6.3%" in weekly
    # A monthly rate gives the two readings, with no percentage between them.
    outlier = summary.section_html(found, "inflation", "outlier")
    assert '<div class="sum-latest">Nov 2026: 0.02%, from 0.12% in Oct 2026</div>' in outlier
    assert "Lowest level since Mar 2021." in outlier


def test_every_list_has_the_same_three_headers_for_each_frequency(tmp_path):
    rows = [_row(1, f"{period} {section}", period=period, section=section) for period in summary.PERIODS for section in summary.SECTIONS]
    rows += [_row(1, f"Payments {section}", period="month", section=section, group="Payments") for section in summary.SECTIONS]
    found = _write(tmp_path, rows)
    for section in summary.SECTIONS:
        # Inflation holds monthly rates and weekly prices: a table for each, headed by its own window.
        headers = re.findall(r"<th[^>]*>([^<]*)</th>", summary.section_html(found, "inflation", section))
        assert headers == ["Series", "Last 6 months", "Change", "Series", "Last 12 weeks", "Change"], section
        headers = re.findall(r"<th[^>]*>([^<]*)</th>", summary.section_html(found, "consumption", section))
        assert headers == ["Series", "Last 6 months", "Change"], section


def test_rows_folded_under_show_all_carry_on_without_a_second_header(tmp_path):
    rows = [_row(rank, f"Week {rank}") for rank in range(1, 8)]
    rows += [_row(rank, f"Month {rank}", period="month", group="Inflation") for rank in (1, 2)]
    markup = summary.section_html(_write(tmp_path, rows), "inflation", "up")
    shown, folded = markup.split("<details")
    # Monthly first: two monthly rows and three weekly ones, each under its header...
    assert re.findall(r'<th class="sum-chart">([^<]*)</th>', shown) == ["Last 6 months", "Last 12 weeks"]
    assert shown.index("Month 2") < shown.index("Week 1")
    # ...and the four weekly rows folded below carry on the weekly table.
    assert "<th" not in folded and folded.count("<tr><td>") == 4


def test_a_file_from_before_the_latest_value_was_carried_still_shows_the_date(tmp_path):
    old = [column for column in COLUMNS if column not in ("latest_value", "previous_as_of", "previous_value", "previous_change")]
    pd.DataFrame([_row(1, "Rice")])[old].to_csv(tmp_path / summary.FLAGS_FILE, index=False, lineterminator="\n")
    markup = summary.section_html(summary.load(tmp_path), "inflation", "up")
    assert '<div class="sum-latest">Latest reading 30 Nov 2026</div>' in markup


def test_text_from_the_file_is_escaped(tmp_path):
    found = _write(tmp_path, [_row(1, '<script>alert("x")</script> & co', tag="<b>tag</b>")])
    markup = summary.section_html(found, "inflation", "up")
    assert "<script>" not in markup and "<b>tag</b>" not in markup
    assert "&lt;script&gt;" in markup and "&amp; co" in markup


def test_the_small_chart_colours_the_part_the_flag_is_about(tmp_path):
    found = _write(tmp_path, [_row(1, "Rice", spark="1;2;;4;5", mark=3), _row(1, "Garlic", section="regime", mark=1)])
    (chart,) = _svg(summary.section_html(found, "inflation", "up"))
    grey, coloured = re.findall(r'<path d="([^"]*)"', chart)
    # A period with no reading is a gap, not a line through it: the pen lifts after the second point.
    assert grey.count("M") == 2 and grey.count("L") == 1
    assert coloured.count("M") == 1 and coloured.count("L") == 1     # the last two points
    assert "stroke-dasharray" not in chart and chart.count("<circle") == 1
    # A possible new regime marks its start with a dashed line...
    (regime,) = _svg(summary.section_html(found, "inflation", "regime"))
    assert "stroke-dasharray" in regime
    # ...unless it began before the chart does: then the whole chart is in colour and no line is drawn.
    earlier = _write(tmp_path, [_row(1, "Garlic", section="regime", spark="1;2;3;4;5", mark=-1)])
    (whole,) = _svg(summary.section_html(earlier, "inflation", "regime"))
    grey, coloured = re.findall(r'<path d="([^"]*)"', whole)
    assert "stroke-dasharray" not in whole and coloured.count("L") == 4 and "L" not in grey
    # The chart is described in words for anyone who cannot see it.
    assert 'alt="Rice, level: 1.00 IDR per kg in 2 Nov 2026, 5.00 IDR per kg in 30 Nov 2026"' in summary.section_html(found, "inflation", "up")


def test_ai_text_is_shown_only_for_the_rows_it_was_written_from(tmp_path):
    text = {"inflation": [{"topic": "Chicken", "text": "Wholesale prices fell 11.3%."}, {"topic": "Chillies", "text": "Up <sharply> & *unevenly*."}],
            "consumption": [{"topic": "Payments", "text": "Growth is slowing."}]}
    found = _write(tmp_path, [_row(1, "Rice")], text)
    # Under the page's own headings, inflation first.
    assert found.ai == {"Inflation": text["inflation"], "Consumption": text["consumption"]}
    assert list(found.ai) == ["Inflation", "Consumption"]
    # Each half is a plain bulleted list, every point led by its topic in bold.
    inflation = summary.ai_markdown(found, "Inflation").split("\n")
    assert inflation[:2] == ["**Inflation**", ""]
    assert inflation[2] == "- **Chicken:** Wholesale prices fell 11.3%."
    # The model's text stays text: Markdown's own characters are escaped.
    assert inflation[3] == "- **Chillies:** Up \\<sharply\\> & \\*unevenly\\*."
    assert summary.ai_markdown(found, "Consumption") == "**Consumption**\n\n- **Payments:** Growth is slowing."
    exported = summary.export_html(found)
    assert "AI summary" in exported and exported.count("<li>") == 3
    assert "<p>Inflation</p><ul><li><b>Chicken:</b> Wholesale prices fell 11.3%.</li>" in exported
    assert "&lt;sharply&gt; &amp; *unevenly*" in exported and "<sharply>" not in exported
    # Written from other rows, half written, or unreadable: no text, and the tables still load.
    for stale in (dict(ai=text, digest="0" * 64), dict(ai={"inflation": text["inflation"]}),
                  dict(ai={"inflation": [], "consumption": text["consumption"]})):
        found = _write(tmp_path, [_row(1, "Rice")], **stale)
        assert found.ai is None and summary.ai_markdown(found, "Inflation") == "" and summary.ai_html(found, "Inflation") == ""
        assert "AI summary" not in summary.export_html(found)
    (tmp_path / summary.AI_FILE).write_text("{not json", encoding="utf-8")
    assert summary.load(tmp_path).ai is None
    (tmp_path / summary.AI_FILE).write_text("[1, 2]", encoding="utf-8")
    assert summary.load(tmp_path).ai is None


def test_the_assessment_reads_above_the_points(tmp_path):
    text = {"assessment": "Spending looks  steady;\n price pressure is <narrow>.",
            "consumption": [{"topic": "Payments", "text": "Up."}], "inflation": [{"topic": "Chillies", "text": "Up."}]}
    found = _write(tmp_path, [_row(1, "Rice")], text)
    assert found.assessment == "Spending looks steady; price pressure is <narrow>."
    assert summary.assessment_markdown(found) == "**Overall assessment**\n\nSpending looks steady; price pressure is \\<narrow\\>."
    exported = summary.export_html(found)
    assert exported.index("Overall assessment") < exported.index("<p>Inflation</p>") < exported.index("<p>Consumption</p>")
    assert "&lt;narrow&gt;" in exported and "<narrow>" not in exported
    # A text written before the assessment was asked for shows its points alone.
    found = _write(tmp_path, [_row(1, "Rice")], {key: value for key, value in text.items() if key != "assessment"})
    assert found.ai is not None and found.assessment is None and summary.assessment_markdown(found) == ""
    assert "Overall assessment" not in summary.export_html(found)
    # Points that do not load take the assessment with them: it is never shown on its own.
    found = _write(tmp_path, [_row(1, "Rice")], {"assessment": "Steady.", "consumption": [], "inflation": []})
    assert found.ai is None and found.assessment is None


def test_a_summary_written_per_frequency_still_shows_until_it_is_written_again(tmp_path):
    """Files from before the halves were themes hold one list of points per frequency, or, older
    still, one paragraph per frequency; they show under the frequency's heading."""
    points = {"weekly": [{"topic": "Chicken", "text": "Down."}], "monthly": [{"topic": "Payments", "text": "Up."}]}
    found = _write(tmp_path, [_row(1, "Rice")], points)
    assert found.ai == {"Monthly series": points["monthly"], "Weekly series": points["weekly"]}
    assert summary.ai_markdown(found, "Weekly series") == "**Weekly series**\n\n- **Chicken:** Down."
    found = _write(tmp_path, [_row(1, "Rice")], {"weekly": "Chicken is down.", "monthly": "Payments keep growing."})
    assert found.ai == {"Monthly series": [{"topic": "", "text": "Payments keep growing."}],
                        "Weekly series": [{"topic": "", "text": "Chicken is down."}]}
    assert summary.ai_markdown(found, "Weekly series") == "**Weekly series**\n\n- Chicken is down."


def test_the_cache_key_changes_when_either_file_does(tmp_path):
    _write(tmp_path, [_row(1, "Rice")])
    before = summary.stamp(tmp_path)
    _write(tmp_path, [_row(1, "Rice"), _row(2, "Sugar")])
    after = summary.stamp(tmp_path)
    assert before and after and before != after
    _write(tmp_path, [_row(1, "Rice"), _row(2, "Sugar")], {"weekly": "a", "monthly": "b"})
    assert summary.stamp(tmp_path) != after
