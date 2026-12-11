"""The AI summary on the dashboard's "[Prototype] AI summary and update statistics" page.

    cd EarlyWarning
    python -m ews.ai_summary                  # reads data/summary/flags.csv, writes data/summary/ai_summary.json
    python -m ews.ai_summary --force          # write a new one even if the flags have not changed

Claude writes two short paragraphs, one on the weekly series and one on the
monthly series, from the rows ``ews.summary`` listed and from nothing else.
Before anything is saved, every figure in the text is checked against those
rows; a text with a figure that is not in them is thrown away and asked for
once more, then given up on.  The page shows the tables either way.

The summary is tied to the rows it was written from (``flags_digest``), so the
page never shows a text next to tables it does not describe, and a run with
unchanged rows calls nothing.

Credentials come from the environment, and the Anthropic client finds them
itself.  In the workflow that is Workload Identity Federation: GitHub issues
the run a short-lived identity token, which the client exchanges for access,
so no key is stored anywhere (``ANTHROPIC_FEDERATION_RULE_ID``,
``ANTHROPIC_ORGANIZATION_ID`` and ``ANTHROPIC_IDENTITY_TOKEN_FILE``).  On a
computer, ``ANTHROPIC_API_KEY`` works as well.  With neither, the run says so
and exits cleanly, leaving any earlier summary in place.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd

from . import paths

MODEL = "claude-opus-5-5"
#: Server-side fallback: if the model declines a request, the API re-runs it on a fallback model.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000
OUTPUT_NAME = "ai_summary.json"
PERIODS = {"week": "weekly", "month": "monthly"}
SECTION_NAMES = {
    "up": "Trending up", "down": "Trending down", "regime": "Possible new regime", "outlier": "Outlier to watch",
}

SYSTEM = """You write the short summary at the top of a dashboard page about Indonesian economic indicators. \
The readers are analysts who will scan the tables underneath; your summary tells them where to look first.

Below the summary the page lists, for the weekly series and for the monthly series: series trending up, series \
trending down, series that may have entered a new regime, and outliers. You are given exactly those rows.

How the rows were chosen:
- Trending up or down: a steady move over the last 12 weeks (weekly series) or 6 months (monthly series). The change \
is the actual percentage change of the published figure over that window.
- Possible new regime: the series' behaviour probably changed at the date given; the change is the move since then.
- Outlier: a sharp one-off move, or a reading that is the highest or lowest in at least two years.
- A tag of "against long-run trend" means the series' whole history trends the other way; "newly trending" means it \
was not trending one period earlier.

Write two paragraphs of plain prose, one for the weekly series and one for the monthly series, each two to four \
sentences. Lead with what matters most: large moves, moves against the long-run trend, possible new regimes, and \
several related series moving together. Routine growth that every period shows deserves at most one clause.

Rules:
- Use only the rows you are given. Do not explain why something moved, do not forecast, and do not give advice.
- Copy every figure exactly as it appears in the rows, including its sign and decimals. Do not round, combine or \
compute new figures. Write counts and other small numbers as words.
- Name series the way the rows name them, shortened only where the meaning stays clear.
- Say "may have entered a new regime" or similar for the regime rows; they are possibilities, not findings.
- If a list is empty, do not mention it. If there are no rows at all for a paragraph, write one sentence saying \
nothing stands out.
- No headings, bullet points or bold text."""

SCHEMA = {
    "type": "object",
    "properties": {
        "weekly": {"type": "string", "description": "The paragraph on the weekly series."},
        "monthly": {"type": "string", "description": "The paragraph on the monthly series."},
    },
    "required": ["weekly", "monthly"],
    "additionalProperties": False,
}

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
#: The windows the lists are built on, which the text may name: 12 weeks, 6 months, 26 weeks, 2 years.
WINDOWS = frozenset({"2", "6", "12", "26"})


def credentials() -> str | None:
    """How this run would sign in, in words, or ``None`` when it cannot.

    The client itself prefers a key over federation, and treats a key that is
    set but empty as a key; so when federation is what is configured, an empty
    key is taken out of the way here.
    """
    env = os.environ
    if env.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_AUTH_TOKEN"):
        return "an API key"
    federated = (
        env.get("ANTHROPIC_FEDERATION_RULE_ID") and env.get("ANTHROPIC_ORGANIZATION_ID")
        and (env.get("ANTHROPIC_IDENTITY_TOKEN") or env.get("ANTHROPIC_IDENTITY_TOKEN_FILE"))
    )
    if not federated:
        return None
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        env.pop(name, None)
    return "workload identity federation"


def flags_digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_flags(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, keep_default_na=False, dtype=str)


def facts(flags: pd.DataFrame) -> dict[str, list[dict]]:
    """The rows as the model sees them: what the page prints, nothing more."""
    out: dict[str, list[dict]] = {name: [] for name in PERIODS.values()}
    for row in flags.sort_values(["period", "section", "rank"], key=lambda c: c.astype(int) if c.name == "rank" else c).to_dict("records"):
        if row["period"] not in PERIODS:
            continue
        fact = {
            "list": SECTION_NAMES.get(row["section"], row["section"]),
            "series": row["series"],
            "group": row["group"],
            "change": row["change_text"],
            "detail": row["detail"],
            "latest_reading": row["as_of"],
        }
        if row["tag"]:
            fact["tag"] = row["tag"].replace("|", ", ")
        out[PERIODS[row["period"]]].append(fact)
    return out


def _numbers(text: str) -> set[str]:
    return {match.replace(",", "") for match in _NUMBER.findall(text)}


def unsupported_figures(text: str, rows: list[dict]) -> list[str]:
    """Figures in ``text`` that appear in none of ``rows``.

    A figure is compared as written, sign and thousands separators aside, so
    a rounded or recomputed number does not pass.
    """
    allowed: set[str] = set(WINDOWS)
    for row in rows:
        for value in row.values():
            allowed |= _numbers(str(value))
    return sorted(_numbers(text) - allowed)


def _request(facts_by_period: dict[str, list[dict]], feedback: str = "") -> list[dict]:
    content = "The rows on the page today:\n\n" + json.dumps(facts_by_period, ensure_ascii=False, indent=1)
    if feedback:
        content += "\n\n" + feedback
    return [{"role": "user", "content": content}]


def _call(client, messages: list[dict]):
    """One request.  Thinking is always on for this model; effort sets how much."""
    import anthropic

    kwargs = dict(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=SYSTEM,
        messages=messages,
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    try:
        return client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
    except anthropic.BadRequestError:
        # Where the fallback option is not accepted, the plain request still is.
        return client.messages.create(**kwargs)


def _paragraphs(response) -> dict[str, str] | None:
    if response.stop_reason != "end_turn":
        return None                                  # refused, or cut off: nothing usable
    text = next((block.text for block in response.content if block.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not all(isinstance(data.get(name), str) and data[name].strip() for name in PERIODS.values()):
        return None
    return {name: data[name].strip() for name in PERIODS.values()}


def generate(client, flags: pd.DataFrame) -> tuple[dict[str, str] | None, str]:
    """The two paragraphs and the model that wrote them, or ``None`` with the reason nothing was kept."""
    facts_by_period = facts(flags)
    feedback, reason = "", "no response"
    for _ in range(2):
        response = _call(client, _request(facts_by_period, feedback))
        paragraphs = _paragraphs(response)
        if paragraphs is None:
            reason = f"the model returned no usable text (stop reason: {response.stop_reason})"
            if response.stop_reason == "refusal":
                break
            continue
        wrong = {name: unsupported_figures(paragraphs[name], facts_by_period[name]) for name in PERIODS.values()}
        wrong = {name: figures for name, figures in wrong.items() if figures}
        if not wrong:
            return paragraphs, response.model
        listed = "; ".join(f"{name} paragraph: {', '.join(figures)}" for name, figures in wrong.items())
        reason = f"figures not found in the rows ({listed})"
        feedback = (
            "Your previous draft used figures that are not in the rows: " + listed + ". "
            "Write it again, copying figures exactly from the rows and writing small counts as words."
        )
    return None, reason


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--summary", type=Path, default=paths.SUMMARY_OUT, help="folder holding flags.csv; default EarlyWarning/data/summary")
    parser.add_argument("--force", action="store_true", help="write a new summary even if one exists for these rows")
    args = parser.parse_args(argv)

    flags_path, out_path = args.summary / "flags.csv", args.summary / OUTPUT_NAME
    if not flags_path.exists():
        print(f"No {flags_path}: run `python -m ews.summary` first.")
        return 1
    digest = flags_digest(flags_path)
    if out_path.exists() and not args.force:
        try:
            if json.loads(out_path.read_text(encoding="utf-8")).get("flags_digest") == digest:
                print("AI summary is up to date with flags.csv; nothing to do.")
                return 0
        except json.JSONDecodeError:
            pass
    signed_in_with = credentials()
    if signed_in_with is None:
        print("No Anthropic credentials in the environment (workload identity federation settings, or "
              "ANTHROPIC_API_KEY): AI summary skipped. The page shows the tables without it.")
        return 0

    import anthropic

    try:
        client = anthropic.Anthropic()
        paragraphs, detail = generate(client, read_flags(flags_path))
    except anthropic.AuthenticationError:
        print(f"Signing in to the Anthropic API with {signed_in_with} was rejected: AI summary skipped. For federation, "
              "the reason is in the Claude Console under Workload identity, history.")
        return 1
    except anthropic.RateLimitError:
        print("Rate limited by the Anthropic API after retries: AI summary skipped this run.")
        return 1
    except anthropic.APIStatusError as error:
        print(f"Anthropic API error {error.status_code}: AI summary skipped. {error.message}")
        return 1
    except anthropic.APIConnectionError:
        print("Could not reach the Anthropic API: AI summary skipped this run.")
        return 1
    except anthropic.AnthropicError as error:      # e.g. the identity token file is missing or unreadable
        print(f"Could not sign in to the Anthropic API with {signed_in_with} ({type(error).__name__}): AI summary skipped. {error}")
        return 1
    if paragraphs is None:
        print(f"No AI summary written: {detail}.")
        return 1
    out_path.write_text(
        json.dumps({"flags_digest": digest, "generated": dt.date.today().isoformat(), "model": detail, **paragraphs},
                   ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    print(f"AI summary written: {out_path} ({sum(len(p.split()) for p in paragraphs.values())} words, model {detail})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
