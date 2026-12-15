"""[Prototype] AI summary and update statistics.

What stands out in the latest data, for consumption (payments and the consumer
survey) and for inflation (inflation rates and weekly food prices): series trending up, series trending down, possible new regimes, and
outliers, under a short AI-written assessment of the whole picture and
AI-written points on what stands out.  The checks run after each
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
    if found.ai is None:
        st.caption("Not written yet for the latest data.")
    else:
        if found.assessment is not None:
            st.markdown(summary.assessment_markdown(found))
        for heading in found.ai:
            st.markdown(summary.ai_markdown(found, heading))

    sections = list(summary.SECTIONS)
    for theme, heading in summary.THEMES.items():
        st.subheader(heading)
        for pair in (sections[:2], sections[2:]):
            for column, section in zip(st.columns(2, gap="medium"), pair):
                with column.container(border=True):
                    st.html(summary.section_html(found, theme, section, palette))

