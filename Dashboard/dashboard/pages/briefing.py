"""[Prototype] Briefing Summary.

The brief (a topline and one datapoint per component, for inflation and for
consumption) and eight graph lists: for each theme, the indicators trending up
and down, the outliers to watch and the possible new regimes.  Everything is
worked out by ``EarlyWarning/ews/briefing.py`` and read here from
``EarlyWarning/data/summary/briefing.json``; this page only lays it out.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import re
from pathlib import Path

import streamlit as st

from .. import paths, theme, ui
from ..summary import SPARK_W, sparkline

FILE = "briefing.json"
TITLE = "Briefing Summary"
THEMES = {"inflation": "Inflation", "consumption": "Consumption"}
SECTIONS = {
    "up": "Trending Upwards",
    "down": "Trending Downwards",
    "outlier": "Outliers to Watch",
    "regime": "Possible New Regimes",
}
#: The third column's heading, which depends on the list.
THIRD = {
    "up": "Change over the window",
    "down": "Change over the window",
    "outlier": "Flagged value",
    "regime": "New level (median)",
}
#: Rows shown per group before the rest fold under "Show all".
TOP = 5
#: The subheading over each group of like series within a list.
GROUPS = {
    "Inflation": "Inflation rates (year-on-year)",
    "Food prices, traditional markets": "Food prices (traditional markets)",
    "Food prices, modern markets": "Food prices (modern markets)",
    "Food prices, wholesale": "Food prices (wholesale)",
    "Confidence indices": "Confidence indices",
    "Household budget shares": "Household budget shares (all respondents)",
    "SEKI national accounts": "SEKI: quarterly GDP and household consumption growth (q/q: against the previous quarter; y/y: against the same quarter a year earlier)",
}


def _path(root: Path = paths.SUMMARY) -> Path:
    return Path(root) / FILE


def _stamp() -> str:
    path = _path()
    return f"{path.stat().st_size}|{path.stat().st_mtime_ns}" if path.exists() else ""


@st.cache_data(show_spinner=False)
def _load(stamp: str) -> dict | None:
    path = _path()
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _css(palette: str) -> str:
    chrome = theme.CHROME[palette]
    return f"""
.brf-card {{ font-family: {theme.FONT_FAMILY}; color: {chrome["primary"]}; }}
.brf-head {{ display: flex; justify-content: space-between; align-items: baseline; margin: 0 0 8px; font-size: 1.02rem; font-weight: 600; }}
.brf-count {{ font-size: 1.2rem; font-weight: 400; color: {chrome["secondary"]}; font-variant-numeric: tabular-nums; }}
.brf-table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
.brf-table th {{ text-align: left; font-weight: 400; font-size: 0.78rem; color: {chrome["muted"]}; padding: 0 0 4px; border: 0; border-bottom: 1px solid {chrome["grid"]}; }}
.brf-table td {{ padding: 8px 0; border: 0; border-bottom: 1px solid {chrome["grid"]}; vertical-align: middle; }}
.brf-table tr:last-child td {{ border-bottom: 0; }}
.brf-table .brf-chart {{ width: {SPARK_W + 24}px; padding: 0 12px; }}
.brf-table .brf-num {{ width: 10rem; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; padding-left: 8px; }}
.brf-table td.brf-num b {{ font-weight: 600; }}
.brf-note {{ display: block; font-size: 0.72rem; color: {chrome["muted"]}; white-space: normal; }}
.brf-name {{ font-weight: 600; line-height: 1.35; }}
.brf-tag {{ display: inline-block; margin-left: 4px; font-size: 0.7rem; font-weight: 400; color: {chrome["secondary"]}; border: 1px solid {chrome["axis"]}; border-radius: 999px; padding: 0 7px; white-space: nowrap; }}
.brf-desc {{ margin-top: 2px; font-size: 0.8rem; line-height: 1.4; color: {chrome["secondary"]}; }}
.brf-desc b {{ font-weight: 600; }}
.brf-table tr.brf-group td {{ padding: 14px 0 4px; font-size: 0.72rem; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase; color: {chrome["muted"]}; }}
.brf-more > summary {{ cursor: pointer; margin-top: 8px; font-size: 0.8rem; color: {chrome["secondary"]}; }}
.brf-none {{ margin: 0; font-size: 0.85rem; color: {chrome["muted"]}; }}
"""


def _split_unit(text: str) -> tuple[str, str]:
    """'50,635 thousand transactions' -> ('50,635', 'thousand transactions'); 'Rp 20,100' stays whole."""
    head, _, tail = text.partition(" ")
    if tail and head[:1].isdigit():
        return head, tail
    return text, ""


def _number(text: str, note: str = "", bold: bool = False) -> str:
    value, unit = _split_unit(text)
    value = html.escape(value)
    if bold:
        value = f"<b>{value}</b>"
    small = " · ".join(x for x in (unit, note) if x)
    return value + (f'<span class="brf-note">{html.escape(small)}</span>' if small else "")


def _descriptor(text: str) -> str:
    """The descriptor as HTML: its **marked** parts (the date, the level, the span compared over) in bold."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(text))


def _row(row: dict, palette: str) -> str:
    tags = "".join(f'<span class="brf-tag">{html.escape(t)}</span>' for t in row.get("tags", []))
    return (
        "<tr>"
        f'<td><div class="brf-name">{html.escape(row["series"])}{tags}</div>'
        f'<div class="brf-desc">{_descriptor(row["descriptor"])}</div></td>'
        f'<td class="brf-chart">{sparkline(row, palette)}</td>'
        f'<td class="brf-num">{_number(row["third_text"], row["third_note"], bold=True)}</td>'
        f'<td class="brf-num">{_number(row["current_value"])}</td>'
        "</tr>"
    )


def _group_row(group: str) -> str:
    return f'<tr class="brf-group"><td colspan="4">{html.escape(GROUPS.get(group, group))}</td></tr>'


def _body(rows: list[dict], palette: str, label: bool) -> str:
    """Rows in their groups, each group under its subheading; the order is the briefing's."""
    out, current = [], None
    for row in rows:
        if label and row.get("group") != current:
            current = row.get("group")
            if GROUPS.get(current, current):
                out.append(_group_row(current))
        out.append(_row(row, palette))
    return "".join(out)


def _window(rows: list[dict]) -> str:
    """'Last 6 months', 'Last 6 months / 4 quarters' or 'Last 2 years', from the windows of the series in the card."""
    windows = list(dict.fromkeys(r["window"] for r in rows if r.get("window")))
    return "Last " + " / ".join(windows) if windows else "Recent readings"


def _table(rows: list[dict], section: str, palette: str, label: bool = True, window: str = "") -> str:
    head = (
        f'<thead><tr><th>Series</th><th class="brf-chart">{html.escape(window or _window(rows))}</th>'
        f'<th class="brf-num">{THIRD[section]}</th><th class="brf-num">Current level</th></tr></thead>'
    )
    return f'<table class="brf-table">{head}<tbody>{_body(rows, palette, label)}</tbody></table>'


def graph_html(rows: list[dict], heading: str, section: str, palette: str, checked: list[dict] | None = None) -> str:
    parts = [f"<style>{_css(palette)}</style>", '<div class="brf-card">',
             f'<div class="brf-head"><span>{html.escape(heading)}</span><span class="brf-count">{len(rows)}</span></div>']
    if not rows:
        checked = checked or []
        groups = list(dict.fromkeys(GROUPS.get(c["group"]) or c["group"] for c in checked))
        text = f"None among the {len(checked)} series checked ({'; '.join(groups)})." if checked else "None."
        parts.append(f'<p class="brf-none">{html.escape(text)}</p>')
    else:
        # The first few of each group show; the rest of every group fold under "Show all".
        shown, rest, seen = [], [], {}
        for row in rows:
            seen[row.get("group")] = seen.get(row.get("group"), 0) + 1
            (shown if seen[row.get("group")] <= TOP else rest).append(row)
        window = _window(rows)
        parts.append(_table(shown, section, palette, window=window))
        if rest:
            parts.append(f'<details class="brf-more"><summary>Show all {len(rows)}</summary>'
                         f"{_table(rest, section, palette, window=window)}</details>")
    parts.append("</div>")
    return "".join(parts)


_MARKDOWN = "\\`*_{}[]<>#|$~"


def _plain(text: str) -> str:
    for character in _MARKDOWN:
        text = text.replace(character, "\\" + character)
    return text


def topline_markdown(brief: dict) -> str:
    """The AI assessment where one was written, else the rule-based topline."""
    return _plain(brief.get("ai_topline") or brief["topline"])


def points_markdown(brief: dict) -> str:
    """The datapoints as a list, sub-points indented."""
    lines = []
    for point in brief["points"]:
        lines.append(f"- {_plain(point['text'])}")
        for sub in point.get("subpoints", []):
            lines.append(f"    - {_plain(sub['text'])}")
    return "\n".join(lines)


def _updated(text: str) -> str:
    day = dt.date.fromisoformat(text)
    return f"{day.day} {day:%B %Y}"


def render() -> None:
    st.title(TITLE)
    briefing = _load(_stamp())
    if briefing is None:
        st.info("No briefing on file yet. It is written by `python -m ews.briefing` after a collection.")
        return
    st.caption(f"Last Updated: {_updated(briefing['updated'])}")
    palette = ui.palette()

    ai = briefing.get("ai")
    for key, heading in THEMES.items():
        st.header(heading)
        st.markdown(topline_markdown(briefing[key]))
        if briefing[key].get("ai_topline") and ai:
            st.caption(f"Assessment written by Claude from the datapoints and lists on this page "
                       f"({_updated(ai['generated'])}); every figure in it was checked against them.")
        st.markdown(points_markdown(briefing[key]))

    for key, heading in THEMES.items():
        st.header(heading)
        for section, title in SECTIONS.items():
            with st.container(border=True):
                graphs = briefing["graphs"][key]
                st.html(graph_html(graphs[section], title, section, palette, graphs.get("checked")))
