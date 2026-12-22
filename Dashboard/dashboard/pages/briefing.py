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
#: Rows shown per group; the rest fold under it, unless that would hide a single row.
TOP, FOLD_FROM = 3, 2
#: The lists' short names and badge colours, for the counts at the top of the page.
SHORT = {"up": "Trending up", "down": "Trending down", "outlier": "Outliers", "regime": "New regimes"}
COLOURS = {"up": "blue", "down": "blue", "outlier": "orange", "regime": "violet"}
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


def read() -> dict | None:
    """The briefing on file, or ``None`` before the first one is written."""
    path = _path()
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


@st.cache_data(show_spinner=False)
def _load(stamp: str) -> dict | None:
    return read()


def _css(palette: str) -> str:
    chrome = theme.CHROME[palette]
    return f"""
.brf-card {{ font-family: {theme.FONT_FAMILY}; color: {chrome["primary"]}; }}
.brf-table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
.brf-table th {{ text-align: left; font-weight: 400; font-size: 0.78rem; color: {chrome["muted"]}; padding: 0 0 4px; border: 0; vertical-align: bottom; }}
.brf-table td {{ padding: 8px 0; border: 0; border-bottom: 1px solid {chrome["grid"]}; vertical-align: middle; }}
.brf-table tr:last-child td {{ border-bottom: 0; }}
.brf-table .brf-chart {{ width: {SPARK_W + 24}px; padding-left: 12px; padding-right: 12px; }}
.brf-table .brf-num {{ width: 7.5rem; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; padding-left: 8px; }}
.brf-table .brf-third {{ width: 13rem; }}
.brf-table td.brf-num b {{ font-weight: 600; }}
.brf-note {{ display: block; font-size: 0.72rem; color: {chrome["muted"]}; white-space: normal; }}
.brf-name {{ font-weight: 600; line-height: 1.35; }}
.brf-tag {{ display: inline-block; margin-right: 4px; font-size: 0.7rem; font-weight: 400; color: {chrome["secondary"]}; border: 1px solid {chrome["axis"]}; border-radius: 999px; padding: 0 7px; white-space: nowrap; }}
.brf-desc {{ margin-top: 2px; font-size: 0.8rem; line-height: 1.4; color: {chrome["secondary"]}; }}
.brf-desc b {{ font-weight: 600; }}
.brf-group {{ margin: 14px 0 0; padding: 0 0 5px; border-bottom: 1px solid {chrome["axis"]}; font-size: 0.86rem; font-weight: 600; color: {chrome["secondary"]}; }}
.brf-group span {{ font-weight: 400; font-size: 0.78rem; color: {chrome["muted"]}; }}
.brf-more > summary, .brf-points summary {{ cursor: pointer; font-size: 0.8rem; color: {chrome["secondary"]}; }}
.brf-more > summary {{ padding: 8px 0 2px; border-top: 1px solid {chrome["grid"]}; }}
.brf-card .brf-points {{ list-style: none; margin: 0; padding: 0; font-size: 0.95rem; line-height: 1.5; }}
.brf-card .brf-points > li {{ margin: 0; padding: 9px 0; border-bottom: 1px solid {chrome["grid"]}; }}
.brf-card .brf-points > li:last-child {{ border-bottom: 0; }}
.brf-points b {{ font-weight: 600; }}
.brf-points summary {{ margin-top: 3px; }}
.brf-card .brf-points ul {{ margin: 6px 0 2px; padding-left: 20px; font-size: 0.88rem; color: {chrome["secondary"]}; }}
.brf-card .brf-points ul li {{ margin: 3px 0; }}
.brf-none {{ margin: 0; font-size: 0.85rem; color: {chrome["muted"]}; }}
/* Narrow screens: each row stacks (text, then chart and figures), the figures carrying their own headings. */
@media (max-width: 760px) {{
  .brf-table thead {{ display: none; }}
  .brf-table, .brf-table tbody {{ display: block; }}
  .brf-table tr {{ display: grid; grid-template-columns: auto 1fr 1fr; align-items: center; padding: 10px 0; border-bottom: 1px solid {chrome["grid"]}; }}
  .brf-table tr:last-child {{ border-bottom: 0; }}
  .brf-table td {{ border: 0; padding: 0; }}
  .brf-table td:first-child {{ grid-column: 1 / -1; margin-bottom: 8px; }}
  .brf-table .brf-chart {{ width: auto; padding: 0; }}
  .brf-table .brf-num {{ width: auto; align-self: start; }}
  .brf-table td.brf-num::before {{ content: attr(data-label); display: block; font-size: 0.7rem; font-weight: 400; color: {chrome["muted"]}; white-space: normal; }}
}}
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


def _row(row: dict, section: str, palette: str) -> str:
    tags = "".join(f' <span class="brf-tag">{html.escape(t)}</span>' for t in row.get("tags", []))
    return (
        "<tr>"
        f'<td><div class="brf-name">{html.escape(row["series"])}{tags}</div>'
        f'<div class="brf-desc">{_descriptor(row["descriptor"])}</div></td>'
        f'<td class="brf-chart">{sparkline(row, palette)}</td>'
        f'<td class="brf-num brf-third" data-label="{THIRD[section]}">{_number(row["third_text"], row["third_note"], bold=True)}</td>'
        f'<td class="brf-num" data-label="Current level">{_number(row["current_value"])}</td>'
        "</tr>"
    )


def _group_heading(group: str) -> str:
    """The group's name, with anything in brackets in lighter type."""
    name, bracket, rest = GROUPS.get(group, group).partition(" (")
    lighter = f" <span>({html.escape(rest)}</span>" if bracket else ""
    return f'<div class="brf-group">{html.escape(name)}{lighter}</div>'


def _window(rows: list[dict]) -> str:
    """'Last 6 months', 'Last 6 months / 4 quarters' or 'Last 2 years', from the windows of the series in the card."""
    windows = list(dict.fromkeys(r["window"] for r in rows if r.get("window")))
    return "Last " + " / ".join(windows) if windows else "Recent readings"


def _table(rows: list[dict], section: str, palette: str, head: str = "") -> str:
    body = "".join(_row(row, section, palette) for row in rows)
    return f'<table class="brf-table">{head}<tbody>{body}</tbody></table>'


def graph_html(rows: list[dict], section: str, palette: str, checked: list[dict] | None = None) -> str:
    """One list: the column headings, then each group of like series with its rows, the later ones folded."""
    parts = [f"<style>{_css(palette)}</style>", '<div class="brf-card">']
    if not rows:
        checked = checked or []
        groups = list(dict.fromkeys(GROUPS.get(c["group"]) or c["group"] for c in checked))
        text = f"None among the {len(checked)} series checked ({'; '.join(groups)})." if checked else "None."
        parts.append(f'<p class="brf-none">{html.escape(text)}</p>')
    else:
        head = (
            f'<thead><tr><th>Series</th><th class="brf-chart">{html.escape(_window(rows))}</th>'
            f'<th class="brf-num brf-third">{THIRD[section]}</th><th class="brf-num">Current level</th></tr></thead>'
        )
        parts.append(_table([], section, palette, head))
        groups: dict[str, list[dict]] = {}
        for row in rows:
            groups.setdefault(row.get("group") or "", []).append(row)
        for group, members in groups.items():
            shown = TOP if len(members) >= TOP + FOLD_FROM else len(members)
            if GROUPS.get(group, group):
                parts.append(_group_heading(group))
            parts.append(_table(members[:shown], section, palette))
            if members[shown:]:
                parts.append(f'<details class="brf-more"><summary>Show {len(members) - shown} more</summary>'
                             f"{_table(members[shown:], section, palette)}</details>")
    parts.append("</div>")
    return "".join(parts)


_MARKDOWN = "\\`*_{}[]<>#|$~"


def _plain(text: str) -> str:
    for character in _MARKDOWN:
        text = text.replace(character, "\\" + character)
    return text


#: The heading over the AI topline.
SITUATION = "Overall situation"


def topline_markdown(brief: dict) -> str:
    """The AI's overall situation where one was written; else the rule-based topline."""
    if not brief.get("ai_topline"):
        return _plain(brief["topline"])
    return f"**{SITUATION}**\n\n{_plain(brief['ai_topline'])}"


def _point(point: dict) -> str:
    """A datapoint's sentence as HTML, the figure it reports and any record it sets in bold."""
    text = html.escape(point["text"], quote=False)
    text = re.sub(r"(recorded at )(\S+)", r"\1<b>\2</b>", text, count=1)
    flag = html.escape(point.get("flag") or "", quote=False)
    return text.replace(flag, f"<b>{flag}</b>") if flag else text


def points_html(brief: dict, palette: str) -> str:
    """The datapoints in order, each with its sub-points folded under it."""
    items = []
    for point in brief["points"]:
        subs = point.get("subpoints", [])
        fold = "".join(f"<li>{_point(sub)}</li>" for sub in subs)
        fold = f"<details><summary>Show the {len(subs)} figures</summary><ul>{fold}</ul></details>" if subs else ""
        items.append(f"<li>{_point(point)}{fold}</li>")
    return f'<style>{_css(palette)}</style><div class="brf-card"><ul class="brf-points">{"".join(items)}</ul></div>'


def _updated(text: str) -> str:
    day = dt.date.fromisoformat(text)
    return f"{day.day} {day:%B %Y}"


def ai_note(ai: dict) -> str:
    return (f"Assessment written by Claude from the datapoints and lists on this page ({_updated(ai['generated'])}). Any "
            "figures, and whether each named indicator rose or fell, were checked against them automatically; its "
            "judgements were not.")


def export_html(briefing: dict, palette: str = "light") -> str:
    """The whole page as plain HTML, for the offline file: each theme's topline, datapoints and four lists."""
    parts = [f'<p class="source">Last updated: {_updated(briefing["updated"])}</p>']
    ai = briefing.get("ai")
    for key, heading in THEMES.items():
        brief, graphs = briefing[key], briefing["graphs"][key]
        parts.append(f'<h3 class="subhead">{html.escape(heading)}</h3>')
        lead = f"<b>{SITUATION}.</b> " if brief.get("ai_topline") else ""
        parts.append(f'<p>{lead}{html.escape(brief.get("ai_topline") or brief["topline"])}</p>')
        if brief.get("ai_topline") and ai:
            parts.append(f'<p class="source">{html.escape(ai_note(ai))}</p>')
        items = []
        for point in brief["points"]:
            subs = "".join(f"<li>{html.escape(sub['text'])}</li>" for sub in point.get("subpoints", []))
            items.append(f"<li>{html.escape(point['text'])}{f'<ul>{subs}</ul>' if subs else ''}</li>")
        parts.append(f'<ul>{"".join(items)}</ul>')
        for section, title in SECTIONS.items():
            table = graph_html(graphs[section], section, palette, graphs.get("checked"))
            parts.append(f'<div class="chart tablewrap"><h3>{html.escape(title)} ({len(graphs[section])})</h3>{table}</div>')
    return "".join(parts)


def _counts(graphs: dict) -> str:
    """'Trending up 16 · Trending down 4 · Outliers 12 · New regimes 7' as badges."""
    return " ".join(f":{COLOURS[section]}-badge[{SHORT[section]} {len(graphs[section])}]" for section in SECTIONS)


def render() -> None:
    st.title(TITLE)
    briefing = _load(_stamp())
    if briefing is None:
        st.info("No briefing on file yet. It is written by `python -m ews.briefing` after a collection.")
        return
    st.caption(f"Last Updated: {_updated(briefing['updated'])}")
    palette = ui.palette()
    ai = briefing.get("ai")
    written = [key for key in THEMES if ai and briefing[key].get("ai_topline")]
    note = ai_note(ai) if written else ""

    # At a glance: each theme's topline and how many series each list holds.
    for column, (key, heading) in zip(st.columns(len(THEMES)), THEMES.items()):
        with column, st.container(border=True, height="stretch"):
            st.subheader(heading)
            st.markdown(topline_markdown(briefing[key]))
            if written == [key]:
                st.caption(note)
            st.markdown(_counts(briefing["graphs"][key]))
    if len(written) > 1:
        st.caption(note)

    # The detail, a tab per theme: the datapoints, then one list of indicators at a time.
    for tab, (key, heading) in zip(st.tabs(list(THEMES.values())), THEMES.items()):
        with tab:
            graphs = briefing["graphs"][key]
            st.subheader("Datapoints")
            st.html(points_html(briefing[key], palette))
            st.subheader("Indicators")
            section = st.segmented_control(
                "List", list(SECTIONS), default="up", key=f"briefing_{key}", label_visibility="collapsed",
                format_func=lambda s, g=graphs: f"{SECTIONS[s]} ({len(g[s])})",
            ) or "up"
            with st.container(border=True):
                st.html(graph_html(graphs[section], section, palette, graphs.get("checked")))
