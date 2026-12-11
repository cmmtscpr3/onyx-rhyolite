"""[Prototype] AI summary and update statistics.

What stands out in the latest data, for the monthly series and for the weekly
series: series trending up, series trending down, possible new regimes, and
outliers, under a short AI-written summary.  The checks run after each
collection (``EarlyWarning/ews/summary.py``) and the text is written from
their rows (``EarlyWarning/ews/ai_summary.py``); this page only shows them.
"""

from __future__ import annotations

import streamlit as st

from .. import summary, ui


@st.cache_data(show_spinner=False)
def _load(stamp: str) -> summary.Summary | None:
    return summary.load()


def render() -> None:
    st.title(summary.TITLE)
    found = _load(summary.stamp())
    if found is None:
        st.info("No summary on file yet. It is written by `python -m ews.summary` after a collection.")
        return
    palette = ui.palette()

    st.subheader("AI summary")
    paragraphs = summary.ai_paragraphs(found)
    if paragraphs:
        for lead, text in paragraphs:
            st.markdown(f"**{lead}** {_plain(text)}")
    else:
        st.caption("Not written yet for the latest data.")

    sections = list(summary.SECTIONS)
    for period, heading in summary.PERIODS.items():
        st.subheader(heading)
        for pair in (sections[:2], sections[2:]):
            for column, section in zip(st.columns(2, gap="medium"), pair):
                with column.container(border=True):
                    st.html(summary.section_html(found, period, section, palette))


def _plain(text: str) -> str:
    """Keep the model's text as text: Markdown's own characters are escaped."""
    for character in "\\`*_{}[]<>#|$~":
        text = text.replace(character, "\\" + character)
    return text
