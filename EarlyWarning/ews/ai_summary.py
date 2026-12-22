"""The AI summary on the dashboard's "[Prototype] AI summary and update statistics" page.

    cd EarlyWarning
    python -m ews.ai_summary                  # reads data/summary/flags.csv, writes data/summary/ai_summary.json
    python -m ews.ai_summary --force          # write a new one even if the flags have not changed

Claude writes an assessment of where the economy stands, one paragraph read as
an economist would read these indicators, then a few short points on the
inflation series (inflation rates and weekly food prices) and a few on the
consumption series (payments and the consumer survey), each a topic and one
sentence. The points come from the rows ``ews.summary`` listed and from
nothing else; the assessment weighs every series checked
(``series_outputs.csv``: latest value, raw and seasonally adjusted change over
the window, change on a year earlier, trend), so that a reading of the whole
picture does not rest only on what happened to stand out. It reads the data
and connects the indicators; it names no outside causes, makes no forecast and
gives no advice. Before anything is saved, every figure in the text is checked
against what the model was given; a text with a figure that is not in it is
thrown away and asked for once more, then given up on. The page shows the
tables either way.

The summary is tied to the rows it was written from (``flags_digest``), so the
page never shows a text next to tables it does not describe, and a run with
unchanged rows calls nothing.

Credentials come from the environment.  In the workflow that is Workload
Identity Federation: GitHub issues the run a short-lived identity token, which
the Anthropic client exchanges for access, so no key is stored anywhere
(``ANTHROPIC_FEDERATION_RULE_ID`` and ``ANTHROPIC_ORGANIZATION_ID`` say which
rule; the token is asked of GitHub afresh for every exchange, because GitHub's
tokens can be used once).  When a sign-in is rejected the run prints what the
token said about itself, since the rule in the Claude Console has to match
exactly that.  On a computer, ``ANTHROPIC_API_KEY`` works as well.  With no
credentials at all, the run says so and exits cleanly, leaving any earlier
summary in place.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

from . import paths
from . import summary as summary_text

MODEL = "claude-opus-5-5"
#: Server-side fallback: if the model declines a request, the API re-runs it on a fallback model.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000
OUTPUT_NAME = "ai_summary.json"
#: Shape of the saved file, and of the prompt behind it.  5: an ``assessment`` paragraph read as an
#: economist would, judged on seasonally adjusted changes, then one list of points for inflation
#: and one for consumption, each point a topic and one sentence (4 had a shorter assessment that
#: quoted figures; 3 had the points only; 2 had them per frequency; 1 was one paragraph per
#: frequency).  A file in an older shape is written again.
FORMAT = 5
#: The series file ``ews.summary`` writes beside ``flags.csv``: every series checked.
SERIES_NAME = "series_outputs.csv"
#: A half has at least one point and no more than this many.
MAX_POINTS = 5
#: The page's two halves, and the groups of series (``flags.csv``'s ``group``) each one holds.
THEMES = {
    "inflation": ("Inflation", "Food prices"),
    "consumption": ("Payments", "Consumer survey"),
}
#: A group in no theme above is listed under consumption rather than dropped.
DEFAULT_THEME = "consumption"
THEME_OF = {group: theme for theme, groups in THEMES.items() for group in groups}
#: The frequencies the rows come in, as the model is told them; monthly first.
PERIODS = {"month": "monthly", "week": "weekly"}
SECTION_NAMES = {
    "up": "Trending up", "down": "Trending down", "regime": "Possible new regime", "outlier": "Outlier to watch",
}

SYSTEM = """You write the summary at the top of a dashboard page about Indonesian economic indicators. The readers are \
analysts and economists; your summary tells them what the indicators add up to and where to look first.

The page has two halves: inflation (inflation rates and weekly food prices) first, then consumption (payment \
statistics and Bank Indonesia's consumer survey). Below your summary each half lists series trending up, series \
trending down, series that may have entered a new regime, and outliers. You are given exactly those rows.

Every row's `change` means the same thing: the actual percentage change of the published figure over the last 12 \
weeks (weekly series) or 6 months (monthly series); each row's `frequency` says which. `detail` says why the row is \
in its list.

How the rows were chosen:
- Trending up or down: a steady move over that window, judged with the seasonal pattern taken out.
- Possible new regime: the series' behaviour probably changed at the date `detail` gives; `detail` also gives the \
readings then and now and the percentage move since that date, which is a different figure from `change`.
- Outlier: a sharp one-off move, or a reading that is the highest or lowest in at least five years; `detail` gives \
the move or the year-on-year change concerned.
- A tag of "against long-run trend" means the series' whole history trends the other way; "newly trending" means it \
was not trending one period earlier.
- Every row also gives the date and value of the series' latest reading and its change from the reading before, \
which is one period's move.
- When you quote a figure, say what it measures: over the last 12 weeks or 6 months, since the date given, on a year \
earlier, or on the previous reading.

You are also given every series that was checked, listed or not, with its latest figures: the latest value, its change \
on the previous reading, `raw_change_over_window` (the change of the published figure over the last 6 months or 12 \
weeks, seasonal swings included), `seasonally_adjusted_change_over_window` (the underlying move over the same window \
with the seasonal pattern taken out), its change on a year earlier where there is one, and the direction of its trend \
over that window and over its whole history.

First write `assessment`: one paragraph of five to eight sentences, at most 180 words, in the voice of an economist \
briefing colleagues on what these indicators, taken together, say about the Indonesian economy right now. It is an \
argument, not a list of figures:
- Start with inflation, then household demand, then how the two fit together and what that combination suggests about \
the economy as a whole.
- Lead with judgements, plain statements of where things stand (on how strong and how broad price pressure is, and \
on whether household demand is gaining or losing momentum), and support each with the pattern behind it: how many series move which way, whether a move is broad or confined to a few, \
whether it is new or long-running, whether it runs against the long-run trend.
- Reason across indicators: read one series in the light of another (for example, what the price data suggest about \
demand, or whether what households spend and what they say in the survey agree). Where signals conflict, say so, and \
say which you give more weight and why.
- Judge direction on the seasonally adjusted change or the change on a year earlier, never on the raw change over the \
window alone: the raw change includes seasonal swings and can point the wrong way.
- Use no more than three figures in the whole paragraph, and only where a figure is the evidence; the points below \
carry the detail. Name series and describe patterns rather than reciting numbers.
- Hedge interpretation ("suggests", "points to", "is consistent with").

Then write, for the inflation series and for the consumption series, two to four points about the listed rows, the \
most important first. A reader should be able to take in each point at a glance:
- `topic`: one to three words naming what the point is about, such as a commodity, a group of series or a kind of \
signal ("Chicken", "Chillies", "E-money", "Consumer survey").
- `text`: one sentence of at most 28 words that reads naturally under that topic. Do not repeat the topic as the \
sentence's first words.

Lead with what matters most: large moves, moves against the long-run trend, possible new regimes, and several related \
series moving together. Put related series in one point, not one point each. Routine growth that every period shows \
deserves at most one short point, and none if there is something more important to say.

Rules:
- Use only the data you are given: the points use only the listed rows; the assessment may also use the full list \
of series. Do not name causes that are not in the data (weather, holidays, policy decisions, world events), do not \
forecast, and do not give advice or policy recommendations.
- Copy the digits of every figure exactly as they appear in what you were given. Do not round, combine or compute new \
figures. Write counts and other small numbers as words.
- Give a direction once: either in words or with the sign, never both. Write "fell 11.3%" or "−11.3%", not \
"fell −11.3%".
- Write "y/y" as "on a year earlier".
- Name series the way the rows name them, shortened only where the meaning stays clear.
- The sources publish with different lags. When a point's figures are for a month other than the newest month \
among the monthly rows, say which month they are for; say which week for weekly figures likewise.
- Say "may have entered a new regime" or similar for the regime rows; they are possibilities, not findings.
- If there are no rows at all for a half, give it one point with the topic "Nothing new" saying nothing stands out.
- Plain text only: no bullet characters, bold or other markup; the assessment is one paragraph."""

_POINTS = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "topic": {"type": "string", "description": "One to three words naming what the point is about."},
            "text": {"type": "string", "description": "One sentence, at most 28 words."},
        },
        "required": ["topic", "text"],
        "additionalProperties": False,
    },
}
SCHEMA = {
    "type": "object",
    "properties": {
        "assessment": {
            "type": "string",
            "description": "One paragraph of five to eight sentences, at most 180 words: an economist's reading of what "
                           "the indicators, taken together, say about the economy, with no more than three figures.",
        },
        "inflation": {**_POINTS, "description": "Two to four points on the inflation series, most important first."},
        "consumption": {**_POINTS, "description": "Two to four points on the consumption series, most important first."},
    },
    "required": ["assessment", *THEMES],
    "additionalProperties": False,
}

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
#: The windows the lists are built on, which the text may name: 12 weeks, 6 months, 26 weeks, 2 years, 5 years.
WINDOWS = frozenset({"2", "5", "6", "12", "26"})


#: The audience the Claude API expects on an identity token.
AUDIENCE = "https://api.anthropic.com"
#: What an identity token says about the run it was issued to.  None of it is secret, and a
#: federation rule matches on exactly these, so they are what to compare when a sign-in fails.
CLAIMS_SHOWN = ("iss", "aud", "sub", "repository", "repository_owner", "ref", "workflow", "job_workflow_ref",
                "event_name", "environment")


def _github_token(url: str, bearer: str) -> str:
    """Ask GitHub for an identity token for this workflow run."""
    request = urllib.request.Request(
        f"{url}&audience={urllib.parse.quote(AUDIENCE, safe='')}", headers={"Authorization": f"Bearer {bearer}"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - GitHub's own https endpoint
        return json.load(response)["value"]


def token_claims(token: str) -> dict[str, str]:
    """The claims of a JWT worth showing, read without verifying it (the API does that)."""
    try:
        payload = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return {}
    return {name: str(data[name]) for name in CLAIMS_SHOWN if name in data}


class GitHubIdentity:
    """Hands the Anthropic client a fresh GitHub identity token for every exchange.

    GitHub's tokens can be exchanged once and last about five minutes, and the
    client exchanges again whenever a request is turned away, so a token kept
    in a file would be refused the second time and hide what went wrong the
    first.  The claims of the latest token are kept, never the token.
    """

    def __init__(self, url: str, bearer: str) -> None:
        self._url, self._bearer = url, bearer
        self.claims: dict[str, str] = {}
        self.issued = 0

    def __call__(self) -> str:
        token = _github_token(self._url, self._bearer)
        self.claims = token_claims(token)
        self.issued += 1
        return token


def credentials() -> str | None:
    """How this run would sign in, in words, or ``None`` when it cannot.

    The client itself prefers a key over federation, and treats a key that is
    set but empty as a key; so when federation is what is configured, an empty
    key is taken out of the way here.
    """
    env = os.environ
    if env.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_AUTH_TOKEN"):
        return "an API key"
    in_a_workflow = env.get("ACTIONS_ID_TOKEN_REQUEST_URL") and env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    federated = (
        env.get("ANTHROPIC_FEDERATION_RULE_ID") and env.get("ANTHROPIC_ORGANIZATION_ID")
        and (in_a_workflow or env.get("ANTHROPIC_IDENTITY_TOKEN") or env.get("ANTHROPIC_IDENTITY_TOKEN_FILE"))
    )
    if not federated:
        return None
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        env.pop(name, None)
    return "workload identity federation"


def sign_in():
    """The client for this run and, when GitHub is the identity provider, the object that fetches its tokens."""
    import anthropic
    from anthropic.lib.credentials import WorkloadIdentityCredentials

    env = os.environ
    url, bearer = env.get("ACTIONS_ID_TOKEN_REQUEST_URL"), env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if credentials() != "workload identity federation" or not (url and bearer):
        return anthropic.Anthropic(), None           # a key, or an identity token supplied some other way
    identity = GitHubIdentity(url, bearer)
    provider = WorkloadIdentityCredentials(
        identity_token_provider=identity,
        federation_rule_id=env["ANTHROPIC_FEDERATION_RULE_ID"],
        organization_id=env["ANTHROPIC_ORGANIZATION_ID"],
        service_account_id=env.get("ANTHROPIC_SERVICE_ACCOUNT_ID") or None,
        workspace_id=env.get("ANTHROPIC_WORKSPACE_ID") or None,
    )
    return anthropic.Anthropic(credentials=provider), identity


def _what_the_token_said(identity: GitHubIdentity | None) -> str:
    if identity is None or not identity.claims:
        return ""
    lines = "\n".join(f"    {name}: {value}" for name, value in identity.claims.items())
    return (
        f"\nGitHub issued {identity.issued} identity token(s) for this run. The latest said:\n{lines}\n"
        "The federation rule in the Claude Console (Workload identity) must match these: its subject must fit `sub`, "
        "its audience `aud`, and any claim it names must equal the value above. The reason for each rejected sign-in "
        "is in that page's history."
    )


def flags_digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_flags(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, keep_default_na=False, dtype=str)


def theme_of(group: str) -> str:
    return THEME_OF.get(group, DEFAULT_THEME)


def facts(flags: pd.DataFrame) -> dict[str, list[dict]]:
    """The rows as the model sees them, by theme: what the page prints, nothing more."""
    out: dict[str, list[dict]] = {name: [] for name in THEMES}
    order = {period: place for place, period in enumerate(PERIODS)}
    ordered = flags.assign(_period=flags["period"].map(order), _rank=pd.to_numeric(flags["rank"], errors="coerce"))
    for row in ordered.sort_values(["_period", "section", "_rank"]).to_dict("records"):
        if row["period"] not in PERIODS:
            continue
        fact = {
            "list": SECTION_NAMES.get(row["section"], row["section"]),
            "series": row["series"],
            "group": row["group"],
            "frequency": PERIODS[row["period"]],
            "change": row["change_text"],
            "detail": row["detail"],
            "latest_date": row["as_of"],
        }
        if row.get("latest_value"):
            fact["latest_value"] = row["latest_value"]
        if row.get("previous_change"):
            fact["change_from_previous_reading"] = f"{row['previous_change']} on {row['previous_as_of']}"
        elif row.get("previous_value"):
            fact["previous_reading"] = f"{row['previous_value']} in {row['previous_as_of']}"
        if row["tag"]:
            fact["tag"] = row["tag"].replace("|", ", ")
        out[theme_of(row["group"])].append(fact)
    return out


def _signed(value: float, unit: str) -> str:
    """A change in the series' own unit: a percentage, or points for indices and rates."""
    if unit == "%":
        return summary_text.pct(value, 2 if abs(value) < 0.1 else 1)
    word = "percentage points" if unit == "pp" else "points"
    return f"{summary_text.pct(value, 2).rstrip('%')} {word}"


def snapshot(series: pd.DataFrame) -> dict[str, list[dict]]:
    """Every series checked, by theme, with the figures an assessment of the whole picture needs."""
    out: dict[str, list[dict]] = {name: [] for name in THEMES}
    if series is None or series.empty:
        return out
    windows = {"monthly": "last 6 months", "weekly": "last 12 weeks"}
    trends = {"increasing": "rising", "decreasing": "falling", "no trend": "no trend"}
    for row in series.to_dict("records"):
        freq, unit = row.get("frequency", ""), row.get("unit", "")
        try:
            value = float(row["latest_value"])
        except (TypeError, ValueError):
            continue
        if value != value:
            continue
        item = {
            "series": row.get("name", row.get("series_id", "")),
            "group": row.get("group", ""),
            "frequency": freq,
            "latest_date": summary_text.as_of(row["latest_reading"], freq),
            "latest_value": summary_text.value_text(value, unit),
        }
        change = pd.to_numeric(row.get("latest_change"), errors="coerce")
        if pd.notna(change):
            item["change_on_previous_reading"] = _signed(float(change), row.get("latest_change_unit", ""))
        window = pd.to_numeric(row.get("actual_change_pct"), errors="coerce")
        start = pd.to_numeric(row.get("window_start_value"), errors="coerce")
        span = windows.get(freq, "window")
        if unit == "pp" and pd.notna(start):
            # A rate or a share: the move in percentage points says more than a percent change of a percent.
            item["raw_change_over_window"] = (f"{_signed(value - float(start), 'pp')} over the {span}, "
                                              f"from {summary_text.value_text(float(start), unit)}")
        elif pd.notna(window):
            item["raw_change_over_window"] = f"{summary_text.pct(float(window))} over the {span}"
        # The raw change can be a seasonal swing (spending peaks around Lebaran and the year end): the
        # change with the seasonal pattern taken out is the one to judge direction on.
        adjusted = pd.to_numeric(row.get("sa_change_over_window"), errors="coerce")
        if pd.notna(adjusted):
            item["seasonally_adjusted_change_over_window"] = (
                f"{_signed(float(adjusted), row.get('sa_change_unit', ''))} over the {span}")
        if row.get("high_low_measure") == "year-on-year change":
            yoy = pd.to_numeric(row.get("high_low_latest"), errors="coerce")
            if pd.notna(yoy):
                item["change_on_a_year_earlier"] = summary_text.pct(float(yoy))
        if row.get("trend_result") in trends:
            item["trend_over_window"] = trends[row["trend_result"]]
        if row.get("long_run_trend") in trends:
            item["trend_over_whole_history"] = trends[row["long_run_trend"]]
        out[theme_of(str(row.get("group", "")))].append(item)
    # Within a theme, group by group in the theme's own order: inflation rates before food prices.
    for name, items in out.items():
        order = {group: place for place, group in enumerate(THEMES[name])}
        items.sort(key=lambda item: order.get(item["group"], len(order)))
    return out


def read_series(path: Path) -> pd.DataFrame:
    """``series_outputs.csv``, or an empty frame where the checks have not written it."""
    return pd.read_csv(path, keep_default_na=False) if Path(path).exists() else pd.DataFrame()


_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b")
#: A date in any form the rows or the text use: 17 Dec 2026, 17 December, November 2026, Q3 2026, 2026-12-17, 2021.
_DATE = re.compile(rf"\b\d{{4}}-\d{{2}}-\d{{2}}\b|\b(?:\d{{1,2}} )?{_MONTH}(?:,? \d{{4}}\b| \d{{1,2}}\b(?!\.\d))?|"
                   r"\bq[1-4](?: \d{4}\b)?|(?<![\d.,])(?:19|20)\d{2}\b(?![.,]\d|\s?%)", re.IGNORECASE)
_SPAN = re.compile(r"\b(\d+)[- ](?:day|week|month|quarter|year)s?\b", re.IGNORECASE)
_RATE = re.compile(r"(\d[\d,]*(?:\.\d+)?)(?=\s?(?:%|pp\b|per ?cent|percentage points?))", re.IGNORECASE)


def _numbers(text: str) -> dict[str, set[str]]:
    """The numbers in ``text`` by what they are: dates, spans of time, rates (per cent or points) and the rest."""
    kinds: dict[str, set[str]] = {}

    def take(pattern: re.Pattern, kind: str) -> None:
        nonlocal text
        found = kinds.setdefault(kind, set())
        for match in pattern.finditer(text):
            found |= {number.replace(",", "").rstrip(".") for number in _NUMBER.findall(match.group())}
        text = pattern.sub(" ", text)

    for pattern, kind in ((_DATE, "date"), (_SPAN, "span"), (_RATE, "rate"), (_NUMBER, "other")):
        take(pattern, kind)
    return kinds


def unsupported_figures(text: str, rows: list[dict]) -> list[str]:
    """Figures in ``text`` that appear in none of ``rows``.

    A figure is compared as written, sign and thousands separators aside, so
    a rounded or recomputed number does not pass.  It must also be the same
    kind of number: the 17 of "17 December" or the 6 of "6 months" does not
    vouch for "17%" or "6%".
    """
    allowed: dict[str, set[str]] = {"date": set(), "span": set(WINDOWS), "rate": set(), "other": set()}
    for row in rows:
        for value in row.values():
            for kind, numbers in _numbers(str(value)).items():
                allowed[kind] |= numbers
    # "from 3.01 to 3.23%" leaves the first figure without its sign; a year in a date may stand alone.
    allowed["other"] |= allowed["rate"]
    found = _numbers(text)
    return sorted({number for kind, numbers in found.items() for number in numbers - allowed[kind]})


# ---- directions: whether what is said to rise did rise

_UP = (r"rose|risen|ris(?:e|es|ing)|climb(?:s|ed|ing)?|increas(?:e|es|ed|ing)|up|jump(?:s|ed|ing)?|surg(?:e|es|ed|ing)|"
       r"accelerat(?:e|es|ed|ing)|gain(?:s|ed|ing)?")
_DOWN = (r"fell|fallen|fall(?:s|ing)?|eas(?:e|es|ed|ing)|slow(?:s|ed|ing)?|slip(?:s|ped|ping)?|dip(?:s|ped|ping)?|"
         r"declin(?:e|es|ed|ing)|decreas(?:e|es|ed|ing)|drop(?:s|ped|ping)?|down|cool(?:s|ed|ing)?|soften(?:s|ed|ing)?|cheaper")
_WAYS = {"up": re.compile(rf"\b(?:{_UP})\b", re.IGNORECASE), "down": re.compile(rf"\b(?:{_DOWN})\b", re.IGNORECASE)}
#: "Holding up", "made up of": not a rise.
_NOT_A_MOVE = re.compile(r"\b(?:hold(?:s|ing)?|held|ma[dk]e(?:s)?|making|taken?|took) up\b", re.IGNORECASE)
#: Where one statement ends and the next begins.
_CLAUSE = re.compile(r"[;:]|\.\s|\.$|,? (?:while|whereas|although|though|but|even as)\b|, with\b|, and\b|, yet\b", re.IGNORECASE)
_OVER_WINDOW = re.compile(r"\b(?:6|six|4|four|12|twelve)[- ](?:month|quarter|week)s?\b", re.IGNORECASE)
_EVERY_MARKET = re.compile(r"\b(?:across|all|every|each)\b[^,;.]*\bmarkets?\b", re.IGNORECASE)
_TO_FROM = re.compile(r"\bto (?:Rp )?(\d[\d,]*(?:\.\d+)?)[^\d;.]*?\bfrom [^\d;.]*?(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)
_BY = re.compile(rf"\b({_UP}|{_DOWN})\b(?: by)?(?: about| almost| nearly)? [+\u2212-]?(\d[\d,]*(?:\.\d+)?)(?=\s?(?:%|pp\b|percent))", re.IGNORECASE)
_MARKETS = {"traditional": re.compile(r"\btraditional\b", re.IGNORECASE), "modern": re.compile(r"\bmodern\b", re.IGNORECASE),
            "wholesale": re.compile(r"\bwholesale\b", re.IGNORECASE)}
#: The indicators a text may name, each with how the text and the briefing's own rows write it.
_INDICATORS = {name: re.compile(pattern, re.IGNORECASE) for name, pattern in {
    "headline inflation": r"\bheadline inflation\b", "core inflation": r"\bcore inflation\b",
    "volatile food inflation": r"\bvolatile[- ]food(?: price)? inflation\b",
    "administered price inflation": r"\badministered[- ]prices? inflation\b",
    "rice": r"\brice\b", "chicken": r"\bchicken\b", "beef": r"\bbeef\b", "eggs": r"\beggs?\b", "shallots": r"\bshallots?\b",
    "garlic": r"\bgarlic\b", "red chilli": r"\bred chill?i(?:es)?\b", "bird's eye chilli": r"\bbird['\u2019]s[- ]eye chill?i(?:es)?\b",
    "cooking oil": r"\bcooking oil\b", "sugar": r"\bsugar\b",
    "consumer confidence": r"\bconsumer confidence\b", "used cars": r"\bused[- ]cars?\b",
    "household consumption": r"\bconsumption\b(?! share)", "GDP": r"\bGDP\b",
}.items()}
#: Quarterly growth: "consumption rose 5.04%" is about the level and "growth slowed" about the rate, so only
#: what is said of the last 4 quarters is checked, against the lists.
_WINDOW_ONLY = frozenset({"household consumption", "GDP"})


def _way(text: str) -> str | None:
    """``up`` or ``down`` when the words of ``text`` point one way only."""
    text = _NOT_A_MOVE.sub(" ", text)
    ways = [way for way, pattern in _WAYS.items() if pattern.search(text)]
    return ways[0] if len(ways) == 1 else None


def _named(text: str) -> list[str]:
    return [name for name, pattern in _INDICATORS.items() if pattern.search(text)]


def _in_markets(text: str) -> set[str]:
    return {market for market, pattern in _MARKETS.items() if pattern.search(text)}


def _moves(section: dict) -> list[dict]:
    """What the briefing itself says moved: the indicator, its market, over which span, which way."""
    out = []
    for point in section["datapoints"]:
        markets = _in_markets(point["text"].split(",")[0])
        for text in (point["text"], *point.get("details", [])):
            out += [dict(name=name, markets=markets, over="latest", way=_way(text)) for name in _named(text)]
    for heading, way in ((BRIEFING_LISTS["up"], "up"), (BRIEFING_LISTS["down"], "down")):
        for row in section["indicator_lists"].get(heading, []):
            out += [dict(name=name, markets=_in_markets(row["series"]), over="window", way=way) for name in _named(row["series"])]
    return [move for move in out if move["way"]]


def _signed_rates(section: dict) -> dict[str, set[str]]:
    """Which way each rate of change in the briefing points: from its sign, or from "risen by" and the like."""
    ways: dict[str, set[str]] = {}
    text = " ; ".join(_strings(section))
    for sign, number in re.findall(r"([+\u2212])(\d[\d,]*(?:\.\d+)?)(?=\s?(?:%|pp\b))", text):
        ways.setdefault(number.replace(",", ""), set()).add("up" if sign == "+" else "down")
    for word, number in re.findall(r"\b(risen|fallen|increased|decreased|increase|decrease) (?:by|of) (\d[\d,]*(?:\.\d+)?)", text):
        ways.setdefault(number.replace(",", ""), set()).add("up" if word in ("risen", "increased", "increase") else "down")
    return ways


def wrong_directions(text: str, section: dict) -> list[str]:
    """Statements in ``text`` that say something rose when the briefing says it fell, or the reverse.

    Read clause by clause, and only where a clause points one way: a named indicator must have moved
    that way in the briefing (in the market and over the span the clause names, if it names them; in
    all of them, if it says "across markets"), a move "to A from B" must go the way of A and B, and a
    rate of change must carry the sign it has in the briefing.
    """
    moves, rates, wrong = _moves(section), _signed_rates(section), []
    for clause in filter(None, (part.strip(" ,") for part in _CLAUSE.split(text) if part)):
        problems = []
        for word, number in _BY.findall(clause):
            known = rates.get(number.replace(",", ""))
            if known and _way(word) not in known:
                problems.append(clause)
        way = _way(clause)
        if way:
            for after, before in _TO_FROM.findall(clause):
                after, before = (float(number.replace(",", "")) for number in (after, before))
                if after != before and (after > before) != (way == "up"):
                    problems.append(clause)
            markets, window, everywhere = _in_markets(clause), _OVER_WINDOW.search(clause), _EVERY_MARKET.search(clause)
            for name in _named(clause):
                if name in _WINDOW_ONLY and not window:
                    continue
                known = [move["way"] for move in moves if move["name"] == name
                         and (not markets or not move["markets"] or move["markets"] & markets)
                         and (not window or move["over"] == "window")]
                if (known and way not in known) or (window and not known) or (everywhere and len(set(known)) > 1):
                    problems.append(clause)
        wrong += [problem for problem in dict.fromkeys(problems) if problem not in wrong]
    return wrong


def _request(facts_by_theme: dict[str, list[dict]], every_series: dict[str, list[dict]], feedback: str = "") -> list[dict]:
    content = (
        "Every series checked, with its latest figures:\n\n" + json.dumps(every_series, ensure_ascii=False, indent=1)
        + "\n\nThe rows on the page today:\n\n" + json.dumps(facts_by_theme, ensure_ascii=False, indent=1)
    )
    if feedback:
        content += "\n\n" + feedback
    return [{"role": "user", "content": content}]


def _call(client, messages: list[dict], system: str = SYSTEM, schema: dict = SCHEMA, model: str = MODEL):
    """One request.  Thinking is always on for this model; effort sets how much."""
    import anthropic

    kwargs = dict(
        model=model,
        max_tokens=MAX_TOKENS,
        system=system,
        messages=messages,
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
    )
    try:
        return client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
    except anthropic.BadRequestError:
        # Where the fallback option is not accepted, the plain request still is.
        return client.messages.create(**kwargs)


def _points(response) -> dict[str, list[dict[str, str]]] | None:
    """The points in a reply, or ``None`` when the reply is not usable as it stands."""
    if response.stop_reason != "end_turn":
        return None                                  # refused, or cut off: nothing usable
    text = next((block.text for block in response.content if block.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    out: dict = {}
    assessment = data.get("assessment") if isinstance(data, dict) else None
    if not (isinstance(assessment, str) and assessment.strip()):
        return None
    out["assessment"] = " ".join(assessment.split())
    for name in THEMES:
        points = data.get(name) if isinstance(data, dict) else None
        if not isinstance(points, list) or not 1 <= len(points) <= MAX_POINTS:
            return None
        cleaned = []
        for point in points:
            if not isinstance(point, dict):
                return None
            topic, sentence = point.get("topic"), point.get("text")
            if not (isinstance(topic, str) and topic.strip() and isinstance(sentence, str) and sentence.strip()):
                return None
            cleaned.append({"topic": topic.strip(), "text": sentence.strip()})
        out[name] = cleaned
    return out


def _as_text(points: list[dict[str, str]]) -> str:
    return " ".join(f"{point['topic']}. {point['text']}" for point in points)


def generate(client, flags: pd.DataFrame, series: pd.DataFrame | None = None) -> tuple[dict | None, str]:
    """The assessment and the points for each half, and the model that wrote them, or ``None`` with the
    reason nothing was kept."""
    facts_by_theme = facts(flags)
    every_series = snapshot(series)
    everything = [row for rows in (*facts_by_theme.values(), *every_series.values()) for row in rows]
    feedback, reason = "", "no response"
    for _ in range(2):
        response = _call(client, _request(facts_by_theme, every_series, feedback))
        points = _points(response)
        if points is None:
            reason = f"the model returned no usable text (stop reason: {response.stop_reason})"
            if response.stop_reason == "refusal":
                break
            continue
        wrong = {f"{name} points": unsupported_figures(_as_text(points[name]), facts_by_theme[name]) for name in THEMES}
        wrong["assessment"] = unsupported_figures(points["assessment"], everything)
        wrong = {name: figures for name, figures in wrong.items() if figures}
        if not wrong:
            return points, response.model
        listed = "; ".join(f"{name}: {', '.join(figures)}" for name, figures in wrong.items())
        reason = f"figures not found in the rows ({listed})"
        feedback = (
            "Your previous draft used figures that are not in the rows: " + listed + ". "
            "Write it again, copying figures exactly from what you were given and writing small counts as words."
        )
    return None, reason


def _signed_in(work):
    """``work(client)`` run signed in, as ``(result, None)``; or ``(None, exit code)`` once the reason is printed.

    With no credentials at all the exit code is 0: the page shows what it can without the text."""
    signed_in_with = credentials()
    if signed_in_with is None:
        print("No Anthropic credentials in the environment (workload identity federation settings, or "
              "ANTHROPIC_API_KEY): AI summary skipped. The page shows the tables without it.")
        return None, 0

    import anthropic

    identity = None
    try:
        client, identity = sign_in()
        return work(client), None
    except anthropic.AuthenticationError as error:
        # The sign-in itself was accepted (or a key was sent); it is the request that was turned away.
        print(f"The Anthropic API rejected the request made with {signed_in_with} (401): AI summary skipped. "
              f"{error.message}{_what_the_token_said(identity)}")
    except anthropic.RateLimitError:
        print("Rate limited by the Anthropic API after retries: AI summary skipped this run.")
    except anthropic.APIStatusError as error:
        print(f"Anthropic API error {error.status_code}: AI summary skipped. {error.message}")
    except anthropic.APIConnectionError:
        print("Could not reach the Anthropic API: AI summary skipped this run.")
    except anthropic.AnthropicError as error:      # the token exchange was refused, or there was no token to exchange
        print(f"Could not sign in to the Anthropic API with {signed_in_with} ({type(error).__name__}): AI summary skipped. "
              f"{error}{_what_the_token_said(identity)}")
    except OSError as error:                       # GitHub did not hand over an identity token
        print(f"Could not get an identity token from GitHub: AI summary skipped. {error}")
    return None, 1


# ---------------------------------------------------------------------------
# The Briefing Summary page's toplines
#
#     python -m ews.ai_summary --briefing           # reads and updates data/summary/briefing.json
#
# One short paragraph for inflation and one for consumption, in plain words for a general analyst:
# the overall situation, judged from every datapoint under that heading and the rows of its four lists.  The same rules as the summary above: the model sees only those figures, every figure
# it writes is checked against them, and a draft that fails twice is given up on.  The page then
# shows the rule-based topline ``ews.briefing`` drafted.

BRIEFING_NAME = "briefing.json"
#: The last toplines written and the facts they were written from, so an unchanged briefing calls nothing.
BRIEFING_CACHE = "briefing_ai.json"
#: The model that writes them.
BRIEFING_MODEL = "claude-opus-5-6"
#: Shape of the toplines and of the prompt behind them.  3: the overall situation only, without figures.
BRIEFING_FORMAT = 3
BRIEFING_THEMES = ("inflation", "consumption")
BRIEFING_LISTS = {"up": "Trending up", "down": "Trending down", "outlier": "Unusual reading",
                  "regime": "Level appears to have shifted"}

BRIEFING_SYSTEM = """You write the opening of each section of a briefing on the Indonesian economy. The \
readers are general analysts who want to understand the state of the economy quickly. They are not statisticians.

The briefing has two sections, inflation and consumption. For each you are given:
- `datapoints`: the facts the section lists, exactly as printed, each the latest figure against the one before it. \
Inflation: headline, core, volatile food and administered price inflation, each compared with a year earlier, and \
the week's change in the prices of ten staple foods in each of three markets (traditional markets, modern \
markets and wholesale). Consumption: Bank Indonesia's Consumer \
Confidence Index, the household budget shares (the shares of income households spend on consumption, save and \
pay in loan instalments), quarterly household consumption growth after inflation (compared with a year earlier and with the \
previous quarter) and weekly sales of used cars at auction on ibid.
- `indicator_lists`: the series the section's charts list, under four headings: trending up and trending down (a \
steady move over the last 6 months for monthly and weekly series, 4 quarters for quarterly \
series), unusual readings (the latest reading, or its change on the previous period, is the highest or lowest of the last \
two years), and series \
whose level appears to have shifted. Each row gives the series, its latest reading and what was found.
- `background`: what some of the measures mean.

Write, for each section, the overall situation: one paragraph of one or two sentences and at most 45 words.
- It is a clear judgement of where things stand once every datapoint is weighed together: for inflation, whether price \
pressures are easing or building and how widespread they are; for consumption, whether household spending is \
strengthening, holding up or weakening, and how consumers feel.
- Take account of every datapoint in the section, and of what the lists add. For inflation that is all four inflation \
measures and food prices in all three markets; for consumption it is confidence, the household budget shares, \
household consumption growth and used-car sales. Where they disagree, say so.
- It is a conclusion, not a list of readings: use no figures. The page prints every datapoint below it.
- Growth compared with the previous quarter is not adjusted for the seasons, so a single quarter's fall can be a \
seasonal pattern. When it disagrees with growth compared with a year earlier, give the year-on-year figure more \
weight, and say so plainly.
- Weekly figures (food prices, used-car sales) swing from week to week: treat one week's move as something to \
watch, not a turning point.

Language:
- Plain, everyday words. No statistical or technical terms: do not write regime, outlier, standard deviation, \
robust, seasonally adjusted, statistically significant, median, diffusion index, basis points, pp, y/y, q/q or \
y-o-y. Write instead, for example, "has settled at a lower level", "unusually low", "the lowest since Q1 2021", \
"percentage points", "compared with a year earlier", "compared with the previous quarter".
- Sound and accurate: claim only what the data show, and hedge interpretation ("suggests", "points to"). Do not \
name causes that are not in the data (weather, holidays, policy decisions, world events), do not forecast, and do \
not give advice.
- Write counts as words ("most of the ten staples"). If you name a date or a period, copy it exactly from what you \
were given.
- Give a direction once: in words or with a sign, never both.
- Say that an indicator rose or fell only where its own entry says so, over the span the entry gives. Food prices can \
move differently in the three markets: name the market, and write "across markets" only when all three agree.
- Plain text only: one paragraph per section, with no heading, bullet characters, bold or other markup."""

BRIEFING_BACKGROUND = [
    "Bank Indonesia's consumer confidence indices are above 100 when more consumers are optimistic than "
    "pessimistic, and below 100 when more are pessimistic.",
    "Inflation rates are percentages; a change in an inflation rate is in percentage points.",
    "Household consumption growth and GDP growth are for one quarter: the quarter against the same quarter a year "
    "earlier (y/y), or against the previous quarter (q/q). They are not annual figures.",    "Food prices are national averages from PIHPS in three markets: traditional markets, modern markets "
    "(supermarkets and minimarkets) and wholesale. Wholesale prices can move ahead of retail prices.",
]

BRIEFING_SCHEMA = {
    "type": "object",
    "properties": {
        theme: {"type": "string", "description": "The overall situation: one or two sentences, at most 45 words, no figures."}
        for theme in BRIEFING_THEMES
    },
    "required": list(BRIEFING_THEMES),
    "additionalProperties": False,
}


def briefing_facts(briefing: dict) -> dict:
    """What the model reads for each section: its datapoints as printed, and the rows of its four lists."""
    out: dict = {}
    for theme in BRIEFING_THEMES:
        datapoints = []
        for point in briefing[theme]["points"]:
            item = {"text": point["text"]}
            if point.get("subpoints"):
                item["details"] = [sub["text"] for sub in point["subpoints"]]
            datapoints.append(item)
        lists = {}
        for section, heading in BRIEFING_LISTS.items():
            rows = []
            for row in briefing["graphs"][theme].get(section, []):
                fact = {"series": row["series"], "group": row["group"], "finding": row["descriptor"].replace("**", ""),
                        "figure": f"{row['third_text']} ({row['third_note']})"}
                if row.get("tags"):
                    fact["tags"] = ", ".join(row["tags"])
                rows.append(fact)
            lists[heading] = rows
        out[theme] = {"datapoints": datapoints, "indicator_lists": lists}
    out["background"] = BRIEFING_BACKGROUND
    return out


def briefing_digest(facts_: dict) -> str:
    return hashlib.sha256(json.dumps(facts_, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _strings(value) -> list[str]:
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return [str(value)]


def _toplines(response) -> dict[str, str] | None:
    """The two paragraphs in a reply, or ``None`` when the reply is not usable as it stands."""
    if response.stop_reason != "end_turn":
        return None
    text = next((block.text for block in response.content if block.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    out = {}
    for theme in BRIEFING_THEMES:
        paragraph = data.get(theme)
        if not (isinstance(paragraph, str) and paragraph.strip()):
            return None
        out[theme] = " ".join(paragraph.split())
    return out


def generate_briefing(client, facts_: dict) -> tuple[dict | None, str]:
    """The two toplines and the model that wrote them, or ``None`` with the reason nothing was kept."""
    feedback, reason = "", "no response"
    allowed = {theme: [{"text": " ".join(_strings(facts_[theme]) + _strings(facts_.get("background", [])))}] for theme in BRIEFING_THEMES}
    for _ in range(3):
        content = "The briefing:\n\n" + json.dumps(facts_, ensure_ascii=False, indent=1)
        if feedback:
            content += "\n\n" + feedback
        response = _call(client, [{"role": "user", "content": content}], BRIEFING_SYSTEM, BRIEFING_SCHEMA, BRIEFING_MODEL)
        toplines = _toplines(response)
        if toplines is None:
            reason = f"the model returned no usable text (stop reason: {response.stop_reason})"
            if response.stop_reason == "refusal":
                break
            continue
        wrong = {theme: unsupported_figures(toplines[theme], allowed[theme]) for theme in BRIEFING_THEMES}
        wrong = {theme: figures for theme, figures in wrong.items() if figures}
        backwards = {theme: wrong_directions(toplines[theme], facts_[theme]) for theme in BRIEFING_THEMES}
        backwards = {theme: clauses for theme, clauses in backwards.items() if clauses}
        if not wrong and not backwards:
            return toplines, response.model
        reasons, feedbacks = [], []
        if wrong:
            listed = "; ".join(f"{theme}: {', '.join(figures)}" for theme, figures in wrong.items())
            reasons.append(f"figures not found in the briefing ({listed})")
            feedbacks.append("Your previous draft used figures that are not in the briefing: " + listed + ". Copy figures "
                             "exactly from what you were given and write small counts as words.")
        if backwards:
            listed = "; ".join(f"{theme}: \"{clause}\"" for theme, clauses in backwards.items() for clause in clauses)
            reasons.append(f"directions the briefing does not support ({listed})")
            feedbacks.append("These statements give a direction the briefing does not support: " + listed + ". Say that an "
                             "indicator rose or fell only where its own entry says so, over the same span and in the same market.")
        reason = "; ".join(reasons)
        feedback = " ".join(feedbacks) + " Write it again."
    return None, reason


def briefing_main(folder: Path, force: bool = False) -> int:
    """Write the toplines into ``briefing.json``: from the cache when the briefing's facts are unchanged."""
    path, cache_path = folder / BRIEFING_NAME, folder / BRIEFING_CACHE
    if not path.exists():
        print(f"No {path}: run `python -m ews.briefing` first.")
        return 1
    briefing = json.loads(path.read_text(encoding="utf-8"))
    facts_ = briefing_facts(briefing)
    digest = briefing_digest(facts_)
    cached = None
    if cache_path.exists() and not force:
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cached = None
        if not (isinstance(cached, dict) and cached.get("digest") == digest and cached.get("format") == BRIEFING_FORMAT):
            cached = None
    if cached is None:
        result, code = _signed_in(lambda client: generate_briefing(client, facts_))
        if result is None:
            return code
        toplines, detail = result
        if toplines is None:
            print(f"No briefing toplines written: {detail}.")
            return 1
        cached = {"format": BRIEFING_FORMAT, "digest": digest, "generated": dt.date.today().isoformat(),
                  "model": detail, **toplines}
        cache_path.write_text(json.dumps(cached, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"Briefing toplines written (model {detail}).")
    else:
        print("Briefing toplines are up to date with the briefing; nothing to call.")
    for theme in BRIEFING_THEMES:
        briefing[theme]["ai_topline"] = cached[theme]
    briefing["ai"] = {"model": cached["model"], "generated": cached["generated"], "digest": digest}
    path.write_text(json.dumps(briefing, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--summary", type=Path, default=paths.SUMMARY_OUT, help="folder holding flags.csv; default EarlyWarning/data/summary")
    parser.add_argument("--force", action="store_true", help="write a new summary even if one exists for these rows")
    parser.add_argument("--briefing", action="store_true",
                        help="write the Briefing Summary page's toplines into briefing.json instead")
    args = parser.parse_args(argv)
    if args.briefing:
        return briefing_main(args.summary, args.force)

    flags_path, out_path, series_path = args.summary / "flags.csv", args.summary / OUTPUT_NAME, args.summary / SERIES_NAME
    if not flags_path.exists():
        print(f"No {flags_path}: run `python -m ews.summary` first.")
        return 1
    digest = flags_digest(flags_path)
    # The assessment reads every series, so new figures for a series that is not listed call for a new text too.
    series_digest = flags_digest(series_path) if series_path.exists() else ""
    if out_path.exists() and not args.force:
        try:
            saved = json.loads(out_path.read_text(encoding="utf-8"))
            if (saved.get("flags_digest") == digest and saved.get("series_digest", "") == series_digest
                    and saved.get("format") == FORMAT):
                print("AI summary is up to date with flags.csv; nothing to do.")
                return 0
        except (json.JSONDecodeError, AttributeError):
            pass
    result, code = _signed_in(lambda client: generate(client, read_flags(flags_path), read_series(series_path)))
    if result is None:
        return code
    paragraphs, detail = result
    if paragraphs is None:
        print(f"No AI summary written: {detail}.")
        return 1
    out_path.write_text(
        json.dumps({"format": FORMAT, "flags_digest": digest, "series_digest": series_digest,
                    "generated": dt.date.today().isoformat(), "model": detail, **paragraphs}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    points = sum(len(paragraphs[name]) for name in THEMES)
    print(f"AI summary written: {out_path} (an assessment and {points} points, model {detail})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
