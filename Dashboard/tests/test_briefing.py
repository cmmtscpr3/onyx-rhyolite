"""The Briefing Summary page's layout: everything in the briefing is on the page, folded or not."""

from __future__ import annotations

import html
import re

import pytest

from dashboard.pages import briefing


def _row(name: str, group: str) -> dict:
    return {
        "series": name, "group": group, "descriptor": f"**Nov 2026** {name} moved.", "tags": [], "window": "6 months",
        "third_text": "+1.0%", "third_note": "from 2", "current_value": "3%", "spark": "", "spark_mark": 0,
    }


def _text(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<style>.*?</style>", "", markup, flags=re.S)))


@pytest.mark.parametrize("count, folded", [(4, 0), (5, 2), (9, 6)])
def test_each_group_folds_its_own_later_rows_and_loses_none(count, folded):
    rows = [_row(f"{group} {i}", group) for group in ("Confidence indices", "Food") for i in range(count)]
    markup = briefing.graph_html(rows, "up", "light")
    assert markup.count("<details") == (2 if folded else 0)
    assert markup.count(f"Show {folded} more") == (2 if folded else 0)
    text = _text(markup)
    assert all(text.count(f"{row['series']} moved.") == 1 for row in rows)


def test_an_empty_list_says_what_was_checked():
    text = _text(briefing.graph_html([], "regime", "light", [{"group": "Confidence indices"}]))
    assert text.strip() == "None among the 1 series checked (Confidence indices)."


def test_datapoints_keep_their_words_and_order():
    points = [
        {"text": "Core inflation recorded at 2.42% in November."},
        {"text": "Food & prices: 1 of 2 rose.", "subpoints": [
            {"text": "Beef rose. This is the highest on record.", "flag": "the highest on record"}, {"text": "Rice fell."}]},
    ]
    markup = briefing.points_html({"points": points}, "light")
    assert "<b>2.42%</b>" in markup and "<b>the highest on record</b>" in markup
    text = _text(markup).replace("Show the 2 figures", "")
    assert text == "".join(p["text"] + "".join(s["text"] for s in p.get("subpoints", [])) for p in points)


def test_only_the_ai_topline_is_headed_overall_situation():
    assert briefing.topline_markdown({"topline": "x", "ai_topline": "Prices are easing. Food is not."}) == (
        "**Overall situation**\n\nPrices are easing. Food is not.")
    assert briefing.topline_markdown({"topline": "Prices eased. Food rose."}) == "Prices eased. Food rose."
