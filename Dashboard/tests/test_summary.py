"""The summary page's reader and markup, against the summary on file and against small made-up ones."""

from __future__ import annotations

import base64
import hashlib
import json
import re

import pandas as pd

from dashboard import summary

COLUMNS = [
    "period", "section", "rank", "series_id", "series", "group", "as_of", "tag", "change", "change_text", "size_text",
    "detail", "probability", "spark", "spark_end", "spark_mark", "spark_unit", "spark_what",
]


def _row(rank, series, *, period="week", section="up", change="+1.0%", tag="", spark="1;2;;4;5", mark=2):
    return dict(
        period=period, section=section, rank=rank, series_id=f"id.{rank}", series=series, group="Food prices",
        as_of="30 Nov 2026", tag=tag, change="1.0", change_text=change, size_text=change.lstrip("+"),
        detail="10.00 → 11.00 IDR per kg", probability="", spark=spark, spark_end="2026-11-30", spark_mark=mark,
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
    for period in summary.PERIODS:
        for section in summary.SECTIONS:
            rows = found.rows(period, section)
            assert list(rows["rank"]) == list(range(1, len(rows) + 1)), (period, section)
            # Every row has a change to show, a line under its name and a chart.
            assert (rows["change_text"] != "").all() and (rows["detail"] != "").all()
            assert (rows["spark"].str.count(";") >= 5).all()
    # Trend lists are in order of the size of the move, largest first.
    for period in summary.PERIODS:
        for section in ("up", "down"):
            sizes = found.rows(period, section)["change"].astype(float).abs().tolist()
            assert sizes == sorted(sizes, reverse=True), (period, section)


def test_no_summary_on_file_is_none_not_an_error(tmp_path):
    assert summary.load(tmp_path) is None
    assert summary.stamp(tmp_path) == ""
    assert summary.export_html(None) == ""


def test_a_list_shows_five_rows_and_folds_the_rest(tmp_path):
    found = _write(tmp_path, [_row(rank, f"Series {rank}") for rank in range(1, 8)])
    markup = summary.section_html(found, "week", "up")
    shown, folded = markup.split("<details")
    assert shown.count("<tr><td>") == 5 and folded.count("<tr><td>") == 2
    assert "Show all 7" in folded
    assert '<span class="sum-count">7</span>' in shown
    assert "Last 52 weeks" in shown and ">Change<" in shown
    # A short list has nothing to fold; an empty one says so.
    assert "<details" not in summary.section_html(_write(tmp_path, [_row(1, "Only one")]), "week", "up")
    empty = summary.section_html(found, "month", "regime")
    assert "None." in empty and "<table" not in empty and '<span class="sum-count">0</span>' in empty


def test_rows_carry_their_tags_and_the_line_under_the_name(tmp_path):
    rows = [
        _row(1, "Garlic, wholesale", section="down", change="−6.3%", tag="newly trending|against long-run trend"),
        _row(1, "Core inflation, m-to-m", period="month", section="outlier", change="0.02%", tag="2-year low"),
        _row(1, "E-money float", period="month", section="up"),
    ]
    found = _write(tmp_path, rows)
    weekly = summary.section_html(found, "week", "down")
    assert weekly.count('class="sum-tag"') == 2 and "against long-run trend" in weekly
    assert "10.00 → 11.00 IDR per kg</div>" in weekly          # weekly rows share one date: no "latest reading"
    assert "−6.3%" in weekly
    # Monthly sources publish with different lags, so a monthly row says which month it is.
    assert "· latest reading 30 Nov 2026" in summary.section_html(found, "month", "up")
    outlier = summary.section_html(found, "month", "outlier")
    assert "Latest reading 30 Nov 2026." in outlier and "Last 2 years" in outlier and ">Latest<" in outlier


def test_text_from_the_file_is_escaped(tmp_path):
    found = _write(tmp_path, [_row(1, '<script>alert("x")</script> & co', tag="<b>tag</b>")])
    markup = summary.section_html(found, "week", "up")
    assert "<script>" not in markup and "<b>tag</b>" not in markup
    assert "&lt;script&gt;" in markup and "&amp; co" in markup


def test_the_small_chart_colours_the_part_the_flag_is_about(tmp_path):
    found = _write(tmp_path, [_row(1, "Rice", spark="1;2;;4;5", mark=3), _row(1, "Garlic", section="regime", mark=1)])
    (chart,) = _svg(summary.section_html(found, "week", "up"))
    grey, coloured = re.findall(r'<path d="([^"]*)"', chart)
    # A period with no reading is a gap, not a line through it: the pen lifts after the second point.
    assert grey.count("M") == 2 and grey.count("L") == 1
    assert coloured.count("M") == 1 and coloured.count("L") == 1     # the last two points
    assert "stroke-dasharray" not in chart and chart.count("<circle") == 1
    # A possible new regime marks its start with a dashed line.
    (regime,) = _svg(summary.section_html(found, "week", "regime"))
    assert "stroke-dasharray" in regime
    # The chart is described in words for anyone who cannot see it.
    assert 'alt="Rice, level: 1.00 IDR per kg in 2 Nov 2026, 5.00 IDR per kg in 30 Nov 2026"' in summary.section_html(found, "week", "up")


def test_ai_text_is_shown_only_for_the_rows_it_was_written_from(tmp_path):
    text = {"weekly": [{"topic": "Chicken", "text": "Wholesale prices fell 11.3%."}, {"topic": "Chillies", "text": "Up <sharply> & *unevenly*."}],
            "monthly": [{"topic": "Payments", "text": "Growth is slowing."}]}
    found = _write(tmp_path, [_row(1, "Rice")], text)
    assert found.ai == text
    # Each half is a plain bulleted list, every point led by its topic in bold.
    weekly = summary.ai_markdown(found, "week").split("\n")
    assert weekly[:2] == ["**Weekly series**", ""]
    assert weekly[2] == "- **Chicken:** Wholesale prices fell 11.3%."
    # The model's text stays text: Markdown's own characters are escaped.
    assert weekly[3] == "- **Chillies:** Up \\<sharply\\> & \\*unevenly\\*."
    assert summary.ai_markdown(found, "month") == "**Monthly series**\n\n- **Payments:** Growth is slowing."
    exported = summary.export_html(found)
    assert "AI summary" in exported and exported.count("<li>") == 3
    assert "<p>Weekly series</p><ul><li><b>Chicken:</b> Wholesale prices fell 11.3%.</li>" in exported
    assert "&lt;sharply&gt; &amp; *unevenly*" in exported and "<sharply>" not in exported
    # Written from other rows, half written, or unreadable: no text, and the tables still load.
    for stale in (dict(ai=text, digest="0" * 64), dict(ai={"weekly": text["weekly"]}), dict(ai={"weekly": [], "monthly": text["monthly"]})):
        found = _write(tmp_path, [_row(1, "Rice")], **stale)
        assert found.ai is None and summary.ai_markdown(found, "week") == "" and summary.ai_html(found, "week") == ""
        assert "AI summary" not in summary.export_html(found)
    (tmp_path / summary.AI_FILE).write_text("{not json", encoding="utf-8")
    assert summary.load(tmp_path).ai is None
    (tmp_path / summary.AI_FILE).write_text("[1, 2]", encoding="utf-8")
    assert summary.load(tmp_path).ai is None


def test_a_summary_saved_as_paragraphs_still_shows(tmp_path):
    """Files written before the text was split into points hold one paragraph per half."""
    found = _write(tmp_path, [_row(1, "Rice")], {"weekly": "Chicken is down.", "monthly": "Payments keep growing."})
    assert found.ai == {"weekly": [{"topic": "", "text": "Chicken is down."}], "monthly": [{"topic": "", "text": "Payments keep growing."}]}
    assert summary.ai_markdown(found, "week") == "**Weekly series**\n\n- Chicken is down."


def test_the_cache_key_changes_when_either_file_does(tmp_path):
    _write(tmp_path, [_row(1, "Rice")])
    before = summary.stamp(tmp_path)
    _write(tmp_path, [_row(1, "Rice"), _row(2, "Sugar")])
    after = summary.stamp(tmp_path)
    assert before and after and before != after
    _write(tmp_path, [_row(1, "Rice"), _row(2, "Sugar")], {"weekly": "a", "monthly": "b"})
    assert summary.stamp(tmp_path) != after
