"""The "[Prototype] AI summary and update statistics" page's data and markup.

The numbers are not worked out here.  ``EarlyWarning/ews/summary.py`` runs the
checks (trend, possible new regimes, outliers) after each collection and
writes the rows to list to ``EarlyWarning/data/summary/flags.csv``;
``EarlyWarning/ews/ai_summary.py`` writes the AI points next to it.  This
module reads both and lays the rows out, as HTML with a small inline chart per
row, for the Streamlit page and for the offline export alike.

The page is in two halves, inflation then consumption, as the AI points are.
The inflation half holds monthly inflation rates and weekly food prices, so a
list there gives each frequency its own small table, headed by its own window.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from . import paths, theme

TITLE = "[Prototype] AI summary and update statistics"
FLAGS_FILE = "flags.csv"
AI_FILE = "ai_summary.json"
#: The page's two halves, as the AI file names them and as the page heads them.
THEMES = {"inflation": "Inflation", "consumption": "Consumption"}
#: The groups of series (``flags.csv``'s ``group``) in each half; ``ews.ai_summary`` groups the
#: same way.  A group missing here is listed under consumption rather than dropped.
THEME_GROUPS = {
    "inflation": ("Inflation", "Food prices"),
    "consumption": ("Payments", "Consumer survey"),
}
DEFAULT_THEME = "consumption"
#: The frequencies, as ``flags.csv`` names them; monthly rows come first in a list.
PERIODS = {"month": "Monthly series", "week": "Weekly series"}
#: An AI file written before the halves were themes holds one list of points per frequency;
#: it is shown under these headings until the next run writes it again.
LEGACY_AI = {"monthly": "Monthly series", "weekly": "Weekly series"}
#: The four lists in each half.
SECTIONS = {
    "up": "Trending up",
    "down": "Trending down",
    "regime": "Possible new regimes",
    "outlier": "Outliers to watch",
}
#: Every list has the same three columns.  The middle one is the small chart and names the window
#: it covers; the last is the percentage change of the published figure over that same window.
CHART_HEADER = {"month": "Last 6 months", "week": "Last 12 weeks"}
HEADERS = ("Series", "Change")
#: Rows shown before the rest fold under "Show all".
TOP = 5
SPARK_W, SPARK_H = 96, 28
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class Summary:
    """The rows to list and, when one was written for exactly these rows, the AI text.

    ``ai`` maps each heading the text goes under ("Consumption", "Inflation")
    to a list of points, each a ``topic`` and one sentence of ``text``.
    ``assessment`` is the paragraph above them that reads the whole picture,
    when the text has one (a file written before it was asked for has not).
    """

    flags: pd.DataFrame
    ai: dict[str, list[dict[str, str]]] | None
    assessment: str | None = None

    def rows(self, theme: str, section: str) -> pd.DataFrame:
        """One list of one half: monthly rows, then weekly, each in rank order."""
        chosen = self.flags[(self.flags["theme"] == theme) & (self.flags["section"] == section)]
        order = chosen["period"].map({period: place for place, period in enumerate(PERIODS)}).fillna(len(PERIODS))
        return chosen.assign(_order=order).sort_values(["_order", "rank"]).drop(columns="_order")


def theme_of(group: str) -> str:
    for theme, groups in THEME_GROUPS.items():
        if group in groups:
            return theme
    return DEFAULT_THEME


def stamp(root: Path = paths.SUMMARY) -> str:
    """Changes whenever either file does: the key the app caches the summary on."""
    parts = []
    for name in (FLAGS_FILE, AI_FILE):
        path = Path(root) / name
        if path.exists():
            stat = path.stat()
            parts.append(f"{name}|{stat.st_size}|{stat.st_mtime_ns}")
    return "\n".join(parts)


def load(root: Path = paths.SUMMARY) -> Summary | None:
    """The summary on file, or ``None`` when the checks have not been run yet.

    The AI text is kept only when it was written from these very rows: it
    records a digest of ``flags.csv``, and a text for older rows is dropped
    rather than shown next to tables it does not describe.
    """
    path = Path(root) / FLAGS_FILE
    if not path.exists():
        return None
    flags = pd.read_csv(path, keep_default_na=False, dtype=str)
    flags["rank"] = pd.to_numeric(flags["rank"], errors="coerce").fillna(0).astype(int)
    flags["spark_mark"] = pd.to_numeric(flags["spark_mark"], errors="coerce").fillna(0).astype(int)
    flags["theme"] = flags["group"].map(theme_of) if "group" in flags else DEFAULT_THEME
    ai, assessment = None, None
    ai_path = Path(root) / AI_FILE
    if ai_path.exists():
        try:
            data = json.loads(ai_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
        if isinstance(data, dict) and data.get("flags_digest") == hashlib.sha256(path.read_bytes()).hexdigest():
            for headings in (THEMES, LEGACY_AI):
                points = {heading: _points(data.get(key)) for key, heading in headings.items()}
                if all(points.values()):
                    ai = points
                    break
            text = data.get("assessment")
            if ai is not None and isinstance(text, str) and text.strip():
                assessment = " ".join(text.split())
    return Summary(flags=flags, ai=ai, assessment=assessment)


def _points(value) -> list[dict[str, str]]:
    """One half of the AI text as points.  A file from before the text was split into points holds
    one paragraph per half; it is shown as a single point with no topic."""
    if isinstance(value, str):
        return [{"topic": "", "text": value.strip()}] if value.strip() else []
    if not isinstance(value, list):
        return []
    points = []
    for item in value:
        if isinstance(item, dict) and str(item.get("text", "")).strip():
            points.append({"topic": str(item.get("topic", "")).strip(), "text": str(item["text"]).strip()})
    return points


# ---------------------------------------------------------------------------
# Markup


def _css(palette: str) -> str:
    chrome = theme.CHROME[palette]
    return f"""
.sum-card {{ font-family: {theme.FONT_FAMILY}; color: {chrome["primary"]}; }}
.sum-head {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin: 0 0 8px; font-size: 1rem; font-weight: 600; }}
.sum-count {{ font-size: 1.25rem; font-weight: 400; font-variant-numeric: tabular-nums; color: {chrome["secondary"]}; }}
.sum-table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
.sum-table th {{ text-align: left; font-weight: 400; font-size: 0.78rem; color: {chrome["muted"]}; padding: 0 0 4px; border: 0; border-bottom: 1px solid {chrome["grid"]}; white-space: nowrap; }}
.sum-table td {{ padding: 8px 0; border: 0; border-bottom: 1px solid {chrome["grid"]}; vertical-align: middle; }}
.sum-table tr:last-child td {{ border-bottom: 0; }}
.sum-table .sum-chart {{ width: {SPARK_W + 16}px; padding-left: 8px; padding-right: 8px; }}
.sum-table .sum-num {{ width: 6.2rem; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
.sum-table td.sum-num {{ font-weight: 600; }}
.sum-name {{ line-height: 1.35; }}
.sum-tag {{ display: inline-block; margin-left: 4px; font-size: 0.72rem; color: {chrome["secondary"]}; border: 1px solid {chrome["axis"]}; border-radius: 999px; padding: 0 7px; white-space: nowrap; }}
.sum-latest {{ margin-top: 2px; font-size: 0.78rem; line-height: 1.4; color: {chrome["secondary"]}; }}
.sum-detail {{ margin-top: 1px; font-size: 0.78rem; line-height: 1.4; color: {chrome["muted"]}; }}
.sum-more > summary {{ cursor: pointer; margin-top: 8px; font-size: 0.8rem; color: {chrome["secondary"]}; }}
.sum-none {{ margin: 0; font-size: 0.85rem; color: {chrome["muted"]}; }}
.sum-ai p {{ margin: 0.9rem 0 0.3rem; font-weight: 600; }}
.sum-ai ul {{ margin: 0 0 0.4rem; padding-left: 1.2rem; max-width: 85ch; }}
.sum-ai li {{ margin: 0.25rem 0; line-height: 1.5; }}
.sum-assess {{ margin: 0 0 0.4rem; line-height: 1.55; max-width: 85ch; }}
"""


def _when(end: pd.Timestamp, steps_back: int, period: str) -> str:
    """The date ``steps_back`` periods before ``end``: 'Nov 2026', '17 Dec 2026' or 'Q3 2026'."""
    if period == "quarter":
        date = end - pd.DateOffset(months=3 * steps_back)
        return f"Q{date.quarter} {date.year}"
    date = end - (pd.DateOffset(months=steps_back) if period == "month" else pd.Timedelta(weeks=steps_back))
    return f"{MONTHS[date.month - 1]} {date.year}" if period == "month" else f"{date.day} {MONTHS[date.month - 1]} {date.year}"


def _figure(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:,.1f}" if abs(value) >= 100 else f"{value:,.2f}"


def sparkline(row: dict, palette: str) -> str:
    """The row's small chart: the recent history, the part the flag is about in colour.

    Lines run point to point and a period with no reading is a gap.  For a
    possible new regime a dashed line marks the start, when the start falls
    inside the chart; a regime that began before the chart does is drawn in
    colour throughout.
    """
    values = [float(v) if v != "" else None for v in str(row["spark"]).split(";")]
    present = [v for v in values if v is not None]
    if len(present) < 2:
        return ""
    chrome, colour = theme.CHROME[palette], theme.CATEGORICAL[palette][0]
    n = len(values)
    started_inside = int(row["spark_mark"]) >= 0          # -1: the coloured part began before the chart does
    mark = min(n - 1, max(0, int(row["spark_mark"])))
    low, high = min(present), max(present)
    span = (high - low) or 1.0

    def x(i: int) -> float:
        return 3 + i * (SPARK_W - 7) / (n - 1)

    def y(v: float) -> float:
        return 4 + (high - v) / span * (SPARK_H - 8)

    def path(start: int, stop: int) -> str:
        out, pen = [], False
        for i in range(start, stop + 1):
            if values[i] is None:
                pen = False
                continue
            out.append(f"{'L' if pen else 'M'}{x(i):.1f},{y(values[i]):.1f}")
            pen = True
        return "".join(out)

    last = max(i for i, v in enumerate(values) if v is not None)
    first = min(i for i, v in enumerate(values) if v is not None)
    end = pd.Timestamp(row["spark_end"])
    period, unit = row["period"], row["spark_unit"]
    suffix = "%" if unit in ("%", "pp") else "" if unit == "pts" else f" {unit}"
    what = "change on a year earlier" if row["spark_what"] != "level" else "level"
    label = (
        f"{row['series']}, {what}: {_figure(values[first])}{suffix} in {_when(end, n - 1 - first, period)}, "
        f"{_figure(values[last])}{suffix} in {_when(end, n - 1 - last, period)}"
    )
    stroke = 'fill="none" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"'
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SPARK_W} {SPARK_H}" width="{SPARK_W}" height="{SPARK_H}">',
        f'<path d="{path(0, mark)}" stroke="{chrome["axis"]}" {stroke}/>',
    ]
    if row["section"] == "regime" and started_inside:
        parts.append(
            f'<line x1="{x(mark):.1f}" x2="{x(mark):.1f}" y1="1" y2="{SPARK_H - 1}" stroke="{chrome["muted"]}" '
            'stroke-width="1" stroke-dasharray="2 2"/>'
        )
    parts.append(f'<path d="{path(mark, n - 1)}" stroke="{colour}" {stroke}/>')
    parts.append(
        f'<circle cx="{x(last):.1f}" cy="{y(values[last]):.1f}" r="3" fill="{colour}" stroke="{chrome["surface"]}" stroke-width="1.5"/>'
    )
    parts.append("</svg>")
    # As an image: Streamlit's HTML element removes inline <svg>, and keeps an <img> with a data URI.
    encoded = base64.b64encode("".join(parts).encode("utf-8")).decode("ascii")
    text = html.escape(label, quote=True)
    return (
        f'<img src="data:image/svg+xml;base64,{encoded}" width="{SPARK_W}" height="{SPARK_H}" alt="{text}" title="{text}" '
        'style="display:block">'
    )


def _latest(row: dict) -> str:
    """The series' latest reading: its date, its value, and the change from the reading before.

    The sources publish with different lags, so every row says which period its latest reading is.
    """
    value = str(row.get("latest_value", ""))
    if not value:
        return f"Latest reading {row['as_of']}"          # a file written before the value was carried
    text = f"{row['as_of']}: {value}"
    if row.get("previous_change"):
        return f"{text}, {row['previous_change']} on {row['previous_as_of']}"
    if row.get("previous_value"):
        return f"{text}, from {row['previous_value']} in {row['previous_as_of']}"
    return text


def _row(row: dict, palette: str) -> str:
    tags = "".join(f'<span class="sum-tag">{html.escape(tag)}</span>' for tag in str(row["tag"]).split("|") if tag)
    return (
        "<tr>"
        f'<td><div class="sum-name">{html.escape(str(row["series"]))}{tags}</div>'
        f'<div class="sum-latest">{html.escape(_latest(row))}</div>'
        f'<div class="sum-detail">{html.escape(str(row["detail"]))}</div></td>'
        f'<td class="sum-chart">{sparkline(row, palette)}</td>'
        f'<td class="sum-num">{html.escape(str(row["change_text"]))}</td>'
        "</tr>"
    )


def _table(rows: list[dict], period: str, palette: str, *, header: bool) -> str:
    head = (
        f'<thead><tr><th>{HEADERS[0]}</th><th class="sum-chart">{CHART_HEADER.get(period, "")}</th>'
        f'<th class="sum-num">{HEADERS[1]}</th></tr></thead>'
        if header else ""
    )
    body = "".join(_row(row, palette) for row in rows)
    return f'<table class="sum-table">{head}<tbody>{body}</tbody></table>'


def _tables(rows: list[dict], palette: str, *, after: str = "") -> str:
    """One table per run of rows of one frequency, each headed by its own window.

    ``after`` is the frequency of the row just above, when the rows carry on a
    list: a run of that same frequency needs no second header.
    """
    parts, start = [], 0
    for end in range(1, len(rows) + 1):
        if end == len(rows) or rows[end]["period"] != rows[start]["period"]:
            period = rows[start]["period"]
            parts.append(_table(rows[start:end], period, palette, header=not (start == 0 and period == after)))
            start = end
    return "".join(parts)


def section_html(summary: Summary, theme: str, section: str, palette: str = "light", *, style: bool = True) -> str:
    """One list: its heading with the count, the first rows, and the rest under "Show all"."""
    rows = summary.rows(theme, section).to_dict("records")
    title = SECTIONS[section]
    parts = [f"<style>{_css(palette)}</style>"] if style else []
    parts.append('<div class="sum-card">')
    parts.append(f'<div class="sum-head"><span>{title}</span><span class="sum-count">{len(rows)}</span></div>')
    if not rows:
        parts.append('<p class="sum-none">None.</p>')
    else:
        parts.append(_tables(rows[:TOP], palette))
        if len(rows) > TOP:
            parts.append(
                f'<details class="sum-more"><summary>Show all {len(rows)}</summary>'
                f"{_tables(rows[TOP:], palette, after=rows[TOP - 1]['period'])}</details>"
            )
    parts.append("</div>")
    return "".join(parts)


_MARKDOWN = "\\`*_{}[]<>#|$~"


def _plain(text: str) -> str:
    """Keep the model's text as text in Markdown: Markdown's own characters are escaped."""
    for character in _MARKDOWN:
        text = text.replace(character, "\\" + character)
    return text


#: The heading over the assessment paragraph.
ASSESSMENT = "Overall assessment"


def assessment_markdown(summary: Summary) -> str:
    """The assessment as a paragraph under its heading, or nothing when the text has none."""
    if summary.assessment is None:
        return ""
    return f"**{ASSESSMENT}**\n\n{_plain(summary.assessment)}"


def ai_markdown(summary: Summary, heading: str) -> str:
    """The AI text under one heading as a plain bulleted list, each point led by its topic in bold.

    Empty when no text was written for the rows on screen.
    """
    if summary.ai is None or heading not in summary.ai:
        return ""
    lines = [f"**{heading}**", ""]
    for point in summary.ai[heading]:
        lead = f"**{_plain(point['topic'])}:** " if point["topic"] else ""
        lines.append(f"- {lead}{_plain(point['text'])}")
    return "\n".join(lines)


def ai_html(summary: Summary, heading: str) -> str:
    """The same bulleted list as markup, for the offline export."""
    if summary.ai is None or heading not in summary.ai:
        return ""
    items = []
    for point in summary.ai[heading]:
        lead = f"<b>{html.escape(point['topic'])}:</b> " if point["topic"] else ""
        items.append(f"<li>{lead}{html.escape(point['text'])}</li>")
    return f"<p>{html.escape(heading)}</p><ul>{''.join(items)}</ul>"


def export_html(summary: Summary | None, palette: str = "light") -> str:
    """The whole page as one block, for the offline export."""
    if summary is None:
        return ""
    parts = [f"<style>{_css(palette)}\n.sum-grid {{ display: grid; gap: 24px 32px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); align-items: start; margin: 8px 0 24px; }}</style>"]
    if summary.ai is not None:
        parts.append('<h3 class="sum-h">AI summary</h3><div class="sum-ai">')
        if summary.assessment is not None:
            parts.append(f'<p>{ASSESSMENT}</p><div class="sum-assess">{html.escape(summary.assessment)}</div>')
        parts += [ai_html(summary, heading) for heading in summary.ai]
        parts.append("</div>")
    for theme, heading in THEMES.items():
        parts.append(f'<h3 class="sum-h">{heading}</h3><div class="sum-grid">')
        parts += [section_html(summary, theme, section, palette, style=False) for section in SECTIONS]
        parts.append("</div>")
    return "".join(parts)
