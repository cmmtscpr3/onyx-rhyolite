"""The AI summary: what the model is shown, the check on its figures, and the command, with a stand-in for the API."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pandas as pd
import pytest

from ews import ai_summary, summary

FLAGS = [
    dict(period="week", section="down", rank=1, series_id="pihps.wholesale.02_daging_ayam", series="Chicken, wholesale",
         group="Food prices", as_of="30 Nov 2026", tag="against long-run trend", change="-11.3", change_text="−11.3%",
         size_text="11.3%", detail="35,550 → 31,550 IDR per kg"),
    dict(period="week", section="up", rank=1, series_id="pihps.modern.07_cabai_merah", series="Red chilli, modern markets",
         group="Food prices", as_of="30 Nov 2026", tag="", change="19.7", change_text="+19.7%", size_text="19.7%",
         detail="84,200 → 100,750 IDR per kg"),
    dict(period="month", section="outlier", rank=1, series_id="inflation.core", series="Core inflation, m-to-m",
         group="Inflation", as_of="Nov 2026", tag="2-year low", change="0.02", change_text="0.02%", size_text="0.02%",
         detail="Lowest level since Mar 2021."),
    dict(period="month", section="up", rank=1, series_id="bi_emoney.value", series="E-money transaction value",
         group="Payments", as_of="Sep 2026", tag="", change="12.5", change_text="+12.5%", size_text="12.5%",
         detail="6 months earlier: 1,000 IDR billion a day"),
]
GOOD = {"assessment": "Spending looks steady, with e-money transaction value up 12.5% over 6 months, while price "
                      "pressure is narrow: core inflation is at 0.02%, but red chilli is up 19.7%.",
        "consumption": [{"topic": "E-money", "text": "Transaction value is up 12.5% over 6 months."}],
        "inflation": [{"topic": "Chicken", "text": "Wholesale prices are down 11.3% over 12 weeks, against the long-run trend."},
                      {"topic": "Chillies", "text": "Red chilli in modern markets is up 19.7%."},
                      {"topic": "Core inflation", "text": "At 0.02%, the lowest since Mar 2021."}]}
BAD = {"assessment": GOOD["assessment"], "consumption": GOOD["consumption"], "inflation": [{"topic": "Chicken", "text": "Wholesale prices are down about 11%."}]}


def _flags():
    frame = pd.DataFrame(FLAGS)
    for column in summary.FLAG_COLUMNS:
        if column not in frame.columns:
            frame[column] = ""
    return frame[list(summary.FLAG_COLUMNS)].astype(str)


def _response(payload, stop_reason="end_turn", model="claude-opus-5-5"):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(stop_reason=stop_reason, model=model, content=[SimpleNamespace(type="text", text=text)])


class FakeClient:
    """Stands in for ``anthropic.Anthropic``: hands back scripted responses and records each request."""

    def __init__(self, *responses, beta_error=None):
        self.responses = list(responses)
        self.calls: list[tuple[str, dict]] = []
        outer = self

        class _Messages:
            def __init__(self, name, error=None):
                self.name, self.error = name, error

            def create(self, **kwargs):
                outer.calls.append((self.name, kwargs))
                if self.error is not None:
                    raise self.error
                return outer.responses.pop(0)

        self.messages = _Messages("plain")
        self.beta = SimpleNamespace(messages=_Messages("beta", beta_error))


def test_the_model_is_shown_what_the_page_prints_and_nothing_else():
    shown = ai_summary.facts(_flags())
    # Grouped by theme, not by frequency, inflation first: inflation rates and food prices are
    # inflation, monthly rows first; payments and the survey are consumption.
    assert list(shown) == ["inflation", "consumption"]
    assert [fact["series"] for fact in shown["consumption"]] == ["E-money transaction value"]
    assert [fact["series"] for fact in shown["inflation"]] == [
        "Core inflation, m-to-m", "Chicken, wholesale", "Red chilli, modern markets"]
    chicken = shown["inflation"][1]
    assert chicken == {"list": "Trending down", "series": "Chicken, wholesale", "group": "Food prices",
                       "frequency": "weekly", "change": "−11.3%", "detail": "35,550 → 31,550 IDR per kg",
                       "latest_date": "30 Nov 2026", "tag": "against long-run trend"}
    assert "tag" not in shown["inflation"][2]                    # no empty fields
    assert shown["inflation"][0]["list"] == "Outlier to watch" and shown["inflation"][0]["frequency"] == "monthly"
    # Ids, ranks, chart data and the regime probability stay out of the prompt.
    text = json.dumps(shown)
    assert "pihps." not in text and "spark" not in text and "probability" not in text


def test_the_model_sees_the_latest_reading_and_its_change_from_the_one_before():
    flags = _flags()
    flags.loc[0, ["latest_value", "previous_as_of", "previous_value", "previous_change"]] = ["31,550 IDR per kg", "23 Nov 2026", "31,300 IDR per kg", "+0.8%"]
    # A monthly rate carries the two readings and no percentage between them.
    flags.loc[2, ["latest_value", "previous_as_of", "previous_value", "previous_change"]] = ["0.02%", "Oct 2026", "0.12%", ""]
    shown = ai_summary.facts(flags)
    chicken, core = shown["inflation"][1], shown["inflation"][0]
    assert chicken["latest_date"] == "30 Nov 2026" and chicken["latest_value"] == "31,550 IDR per kg"
    assert chicken["change_from_previous_reading"] == "+0.8% on 23 Nov 2026" and "previous_reading" not in chicken
    assert core["latest_value"] == "0.02%" and core["previous_reading"] == "0.12% in Oct 2026"
    assert "change_from_previous_reading" not in core
    # So a point may quote them, and the check lets it.
    assert ai_summary.unsupported_figures("At 31,550 on 30 Nov 2026, up 0.8% on 23 Nov 2026.", shown["inflation"]) == []
    assert "say which month they are for" in ai_summary.SYSTEM


def test_a_figure_must_appear_in_the_rows_as_written():
    rows = ai_summary.facts(_flags())["inflation"]
    assert ai_summary.unsupported_figures(ai_summary._as_text(GOOD["inflation"]), rows) == []
    assert ai_summary.unsupported_figures("Down 11% to 31,550.", rows) == ["11"]           # rounded: not in the rows
    assert ai_summary.unsupported_figures("Down 11.3%, from 35,550 to 31,550.", rows) == []
    assert ai_summary.unsupported_figures("A fall of 4,000 IDR.", rows) == ["4000"]        # computed: not in the rows
    assert ai_summary.unsupported_figures("Over the last 12 weeks and 26 weeks.", rows) == []   # the windows may be named
    assert ai_summary.unsupported_figures("Nothing stands out.", []) == []


def test_a_clean_draft_is_kept_and_asked_for_once():
    client = FakeClient(_response(GOOD))
    paragraphs, model = ai_summary.generate(client, _flags())
    assert paragraphs == GOOD and model == "claude-opus-5-5"
    (name, request), = client.calls
    assert name == "beta" and request["model"] == "claude-opus-5-5"
    assert request["betas"] == ["server-side-fallback-2026-07-01"] and request["fallbacks"] == "default"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["output_config"]["format"]["schema"]["required"] == ["assessment", "inflation", "consumption"]
    assert "thinking" not in request and "temperature" not in request      # thinking is always on; no sampling settings
    assert "Chicken, wholesale" in request["messages"][0]["content"]


def test_a_draft_with_a_wrong_figure_is_sent_back_once_then_dropped():
    client = FakeClient(_response(BAD), _response(GOOD))
    paragraphs, _ = ai_summary.generate(client, _flags())
    assert paragraphs == GOOD and len(client.calls) == 2
    assert "not in the rows: inflation points: 11" in client.calls[1][1]["messages"][0]["content"]

    client = FakeClient(_response(BAD), _response(BAD))
    paragraphs, reason = ai_summary.generate(client, _flags())
    assert paragraphs is None and "figures not found in the rows" in reason and len(client.calls) == 2


def test_a_refusal_or_unreadable_reply_writes_nothing():
    client = FakeClient(_response("", stop_reason="refusal"))
    paragraphs, reason = ai_summary.generate(client, _flags())
    assert paragraphs is None and "refusal" in reason and len(client.calls) == 1        # a refusal is not retried
    unusable = (
        "not json",
        {"consumption": GOOD["consumption"], "inflation": GOOD["inflation"]},    # no assessment
        {**GOOD, "assessment": "  "},
        {"assessment": GOOD["assessment"], "inflation": GOOD["inflation"]},      # one half missing
        {"inflation": "A paragraph, not points.", "consumption": GOOD["consumption"]},
        {"inflation": [], "consumption": GOOD["consumption"]},                   # a half with no point
        {"inflation": [{"topic": "Chicken", "text": ""}], "consumption": GOOD["consumption"]},
        {"inflation": [{"text": "No topic."}], "consumption": GOOD["consumption"]},
        {"inflation": GOOD["inflation"] * 2, "consumption": GOOD["consumption"]},  # six points: more than a glance
        {"weekly": GOOD["inflation"], "monthly": GOOD["consumption"]},           # the old halves, by frequency
    )
    for payload in unusable:
        reply = _response(payload)
        paragraphs, _ = ai_summary.generate(FakeClient(reply, reply), _flags())
        assert paragraphs is None, payload
    cut_off = _response(GOOD, stop_reason="max_tokens")
    assert ai_summary.generate(FakeClient(cut_off, cut_off), _flags())[0] is None


def test_every_group_of_series_belongs_to_a_theme():
    """A group missing from the map would be filed under consumption without anyone deciding so."""
    groups = {"Payments", "Food prices", "Consumer survey", "Inflation"}
    assert groups == set(ai_summary.THEME_OF)
    assert ai_summary.theme_of("Food prices") == ai_summary.theme_of("Inflation") == "inflation"
    assert ai_summary.theme_of("Payments") == ai_summary.theme_of("Consumer survey") == "consumption"


def test_points_are_tidied_and_the_schema_asks_for_a_topic_and_a_sentence():
    untidy = {"assessment": "  Prices are\n mixed.  ", "inflation": [{"topic": " Chicken ", "text": " Down 11.3%. "}],
              "consumption": GOOD["consumption"]}
    points, _ = ai_summary.generate(FakeClient(_response(untidy)), _flags())
    assert points["inflation"] == [{"topic": "Chicken", "text": "Down 11.3%."}]
    assert points["assessment"] == "Prices are mixed."
    item = ai_summary.SCHEMA["properties"]["inflation"]["items"]
    assert item["required"] == ["topic", "text"] and item["additionalProperties"] is False
    # The prompt asks for the direction once: in words or by the sign, not both.
    assert 'not "fell −11.3%"' in ai_summary.SYSTEM and "two to four points" in ai_summary.SYSTEM


def test_the_plain_request_is_used_where_the_fallback_option_is_refused():
    import anthropic
    import httpx2

    refused = anthropic.BadRequestError(
        "fallbacks not supported", response=httpx2.Response(400, request=httpx2.Request("POST", "https://api.anthropic.com")), body=None
    )
    client = FakeClient(_response(GOOD), beta_error=refused)
    paragraphs, _ = ai_summary.generate(client, _flags())
    assert paragraphs == GOOD and [name for name, _ in client.calls] == ["beta", "plain"]
    assert "fallbacks" not in client.calls[1][1] and "betas" not in client.calls[1][1]


@pytest.fixture
def folder(tmp_path):
    _flags().to_csv(tmp_path / "flags.csv", index=False, lineterminator="\n")
    return tmp_path


SIGN_IN = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID",
           "ANTHROPIC_SERVICE_ACCOUNT_ID", "ANTHROPIC_WORKSPACE_ID", "ANTHROPIC_IDENTITY_TOKEN",
           "ANTHROPIC_IDENTITY_TOKEN_FILE", "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN")


@pytest.fixture
def signed_out(monkeypatch):
    for name in SIGN_IN:
        monkeypatch.delenv(name, raising=False)


def test_the_command_needs_the_rows_and_a_way_to_sign_in(folder, tmp_path, signed_out, capsys):
    assert ai_summary.main(["--summary", str(tmp_path / "nowhere")]) == 1
    # No credentials is not a failure: the page shows its tables without the text.
    assert ai_summary.credentials() is None
    assert ai_summary.main(["--summary", str(folder)]) == 0
    assert "No Anthropic credentials" in capsys.readouterr().out
    assert not (folder / ai_summary.OUTPUT_NAME).exists()


def test_federation_settings_count_as_credentials(folder, tmp_path, signed_out, monkeypatch):
    import os

    import anthropic

    token = tmp_path / "identity-token"
    token.write_text("a.b.c", encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_FEDERATION_RULE_ID", "fdrl_test")
    # Half configured is not configured.
    assert ai_summary.credentials() is None
    monkeypatch.setenv("ANTHROPIC_ORGANIZATION_ID", "00000000-0000-0000-0000-000000000000")
    assert ai_summary.credentials() is None
    monkeypatch.setenv("ANTHROPIC_IDENTITY_TOKEN_FILE", str(token))
    # A workflow passes an unset secret as an empty key, which the client would take for a key: it is removed.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert ai_summary.credentials() == "workload identity federation"
    assert "ANTHROPIC_API_KEY" not in os.environ
    # A real key still wins, as it does in the client.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert ai_summary.credentials() == "an API key"
    monkeypatch.delenv("ANTHROPIC_API_KEY")

    client = FakeClient(_response(GOOD))
    monkeypatch.setattr(anthropic, "Anthropic", lambda: client)
    assert ai_summary.main(["--summary", str(folder)]) == 0 and len(client.calls) == 1
    assert (folder / ai_summary.OUTPUT_NAME).exists()


def test_a_failed_sign_in_is_reported_not_raised(folder, signed_out, monkeypatch, capsys):
    import anthropic

    def refuse():
        raise anthropic.AnthropicError("identity token file not found")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(anthropic, "Anthropic", refuse)
    assert ai_summary.main(["--summary", str(folder)]) == 1
    assert "Could not sign in to the Anthropic API with an API key" in capsys.readouterr().out
    assert not (folder / ai_summary.OUTPUT_NAME).exists()


def test_the_command_writes_a_summary_tied_to_its_rows(folder, monkeypatch):
    import anthropic

    client = FakeClient(_response(GOOD))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(anthropic, "Anthropic", lambda: client)
    assert ai_summary.main(["--summary", str(folder)]) == 0
    written = json.loads((folder / ai_summary.OUTPUT_NAME).read_text(encoding="utf-8"))
    assert written["consumption"] == GOOD["consumption"] and written["inflation"] == GOOD["inflation"]
    assert written["assessment"] == GOOD["assessment"]
    assert written["flags_digest"] == ai_summary.flags_digest(folder / "flags.csv") and written["model"] == "claude-opus-5-5"
    assert written["format"] == ai_summary.FORMAT == 5

    # The same rows again: nothing is asked for.  New rows, or --force: a new summary.
    assert ai_summary.main(["--summary", str(folder)]) == 0 and len(client.calls) == 1
    client.responses.append(_response(GOOD))
    assert ai_summary.main(["--summary", str(folder), "--force"]) == 0 and len(client.calls) == 2
    extra = _flags()
    extra.loc[0, "rank"] = "2"
    extra.to_csv(folder / "flags.csv", index=False, lineterminator="\n")
    client.responses.append(_response(GOOD))
    assert ai_summary.main(["--summary", str(folder)]) == 0 and len(client.calls) == 3
    # A summary saved in an older shape (points or paragraphs per frequency) is written again, rows unchanged or not.
    saved = json.loads((folder / ai_summary.OUTPUT_NAME).read_text(encoding="utf-8"))
    saved.pop("consumption"), saved.pop("inflation"), saved.pop("assessment")
    saved.update(format=2, weekly=GOOD["inflation"], monthly=GOOD["consumption"])
    (folder / ai_summary.OUTPUT_NAME).write_text(json.dumps(saved), encoding="utf-8")
    client.responses.append(_response(GOOD))
    assert ai_summary.main(["--summary", str(folder)]) == 0 and len(client.calls) == 4
    assert json.loads((folder / ai_summary.OUTPUT_NAME).read_text(encoding="utf-8"))["inflation"] == GOOD["inflation"]


def test_a_draft_that_fails_the_check_leaves_no_file(folder, monkeypatch, capsys):
    import anthropic

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(anthropic, "Anthropic", lambda: FakeClient(_response(BAD), _response(BAD)))
    assert ai_summary.main(["--summary", str(folder)]) == 1
    assert "No AI summary written" in capsys.readouterr().out
    assert not (folder / ai_summary.OUTPUT_NAME).exists()


# ---------------------------------------------------------------------------
# Signing in from a GitHub workflow


def _jwt(**claims):
    """A token shaped like GitHub's: only the middle part, the claims, matters here."""
    import base64

    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{payload}.signature"


RUN_CLAIMS = dict(iss="https://token.actions.githubusercontent.com", aud="https://api.anthropic.com",
                  sub="repo:acme/indicators:ref:refs/heads/main", repository="acme/indicators", repository_owner="acme",
                  ref="refs/heads/main", workflow="summary", event_name="workflow_dispatch", jti="one-use-id", actor="someone")


@pytest.fixture
def in_a_workflow(signed_out, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_FEDERATION_RULE_ID", "fdrl_test")
    monkeypatch.setenv("ANTHROPIC_ORGANIZATION_ID", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setenv("ANTHROPIC_SERVICE_ACCOUNT_ID", "svac_test")
    monkeypatch.setenv("ANTHROPIC_WORKSPACE_ID", "wrkspc_test")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://github.example/token?api-version=2")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "request-bearer")
    asked = []
    monkeypatch.setattr(ai_summary, "_github_token", lambda url, bearer: (asked.append((url, bearer)), _jwt(**RUN_CLAIMS, n=len(asked)))[1])
    return asked


def test_the_claims_of_a_token_are_read_without_keeping_anything_secret():
    claims = ai_summary.token_claims(_jwt(**RUN_CLAIMS))
    assert claims["sub"] == "repo:acme/indicators:ref:refs/heads/main" and claims["workflow"] == "summary"
    assert claims["aud"] == "https://api.anthropic.com" and claims["event_name"] == "workflow_dispatch"
    # Only what a federation rule can match on; not the one-use id, not who pressed the button.
    assert "jti" not in claims and "actor" not in claims
    assert ai_summary.token_claims("not a token") == {} and ai_summary.token_claims("a.%%%.c") == {}


def test_in_a_workflow_every_sign_in_gets_a_fresh_token_from_github(in_a_workflow):
    assert ai_summary.credentials() == "workload identity federation"
    identity = ai_summary.GitHubIdentity("https://github.example/token?api-version=2", "request-bearer")
    first, second = identity(), identity()
    # A GitHub token can be exchanged once, so the same one is never handed out twice.
    assert first != second and identity.issued == 2
    assert in_a_workflow == [("https://github.example/token?api-version=2", "request-bearer")] * 2
    assert identity.claims["workflow"] == "summary" and "signature" not in json.dumps(identity.claims)


def test_the_client_is_given_the_rule_and_the_github_token_source(in_a_workflow, monkeypatch):
    import anthropic
    from anthropic.lib.credentials import WorkloadIdentityCredentials

    built = {}
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: built.update(kwargs) or "client")
    client, identity = ai_summary.sign_in()
    assert client == "client" and isinstance(identity, ai_summary.GitHubIdentity)
    provider = built["credentials"]
    assert isinstance(provider, WorkloadIdentityCredentials)
    assert provider._federation_rule_id == "fdrl_test" and provider._organization_id == "00000000-0000-0000-0000-000000000000"
    assert provider._service_account_id == "svac_test" and provider._workspace_id == "wrkspc_test"
    assert provider._identity_token_provider is identity
    # With a key in the environment the plain client is used and GitHub is not asked.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    built.clear()
    assert ai_summary.sign_in() == ("client", None) and built == {} and in_a_workflow == []


def test_a_rejected_sign_in_says_what_the_token_claimed(folder, in_a_workflow, monkeypatch, capsys):
    import anthropic
    from anthropic.lib.credentials import WorkloadIdentityError

    class Refusing:
        """A client whose first request triggers the exchange, which the API refuses."""

        def __init__(self, credentials):
            self.credentials = credentials
            outer = self

            class _Messages:
                def create(self, **kwargs):
                    outer.credentials._identity_token_provider()         # the client asks for a token to exchange
                    raise WorkloadIdentityError("Token exchange failed (HTTP 401)", status_code=401)

            self.messages = _Messages()
            self.beta = SimpleNamespace(messages=_Messages())

    monkeypatch.setattr(anthropic, "Anthropic", lambda **kwargs: Refusing(kwargs["credentials"]))
    assert ai_summary.main(["--summary", str(folder)]) == 1
    out = capsys.readouterr().out
    assert "Could not sign in to the Anthropic API with workload identity federation (WorkloadIdentityError)" in out
    assert "sub: repo:acme/indicators:ref:refs/heads/main" in out and "workflow: summary" in out
    assert "event_name: workflow_dispatch" in out and "The federation rule in the Claude Console" in out
    assert "signature" not in out and "request-bearer" not in out          # no token, no request credential
    assert not (folder / ai_summary.OUTPUT_NAME).exists()


# ---------------------------------------------------------------------------
# The assessment: every series checked, not only the listed rows

SERIES = pd.DataFrame([
    dict(series_id="pihps.traditional.01_beras", name="Rice, traditional markets", group="Food prices", frequency="weekly",
         unit="IDR per kg", latest_reading="2026-12-07", latest_value=16400.0, latest_change=-0.9, latest_change_unit="%",
         actual_change_pct=1.2, window_start_value=16200.0, sa_change_over_window=0.4, sa_change_unit="%",
         high_low_measure="year-on-year change", high_low_latest=4.1,
         trend_result="no trend", long_run_trend="increasing"),
    dict(series_id="inflation.yoy", name="Headline inflation, year-on-year", group="Inflation", frequency="monthly",
         unit="pp", latest_reading="2026-11-01", latest_value=3.016863, latest_change=-0.216422, latest_change_unit="pp",
         actual_change_pct=-2.678448, window_start_value=3.099892, sa_change_over_window=0.009511, sa_change_unit="pp",
         high_low_measure="level", high_low_latest=3.016863,
         trend_result="no trend", long_run_trend="decreasing"),
    dict(series_id="inflation.core", name="Core inflation, m-to-m", group="Inflation", frequency="monthly", unit="pp",
         latest_reading="2026-11-01", latest_value=0.02, latest_change=-0.1, latest_change_unit="pp", actual_change_pct="",
         window_start_value="", sa_change_over_window="", sa_change_unit="", high_low_measure="level", high_low_latest=0.02,
         trend_result="not tested (already a monthly change)", long_run_trend=""),
    dict(series_id="survey.ikk", name="Consumer confidence (IKK)", group="Consumer survey", frequency="monthly", unit="pts",
         latest_reading="2026-11-01", latest_value=119.7, latest_change=-0.2, latest_change_unit="pts",
         actual_change_pct=-0.992556, window_start_value=120.9, sa_change_over_window=-1.761192, sa_change_unit="pts",
         high_low_measure="level", high_low_latest=119.7,
         trend_result="decreasing", long_run_trend="increasing"),
])


def test_the_assessment_is_written_from_every_series_with_its_latest_figures():
    shown = ai_summary.snapshot(SERIES)
    assert [item["series"] for item in shown["consumption"]] == ["Consumer confidence (IKK)"]
    # Inflation rates come before food prices.
    assert [item["series"] for item in shown["inflation"]] == [
        "Headline inflation, year-on-year", "Core inflation, m-to-m", "Rice, traditional markets"]
    headline, core, rice = shown["inflation"]
    # A rate moves in percentage points, not by a percentage of itself.
    assert headline["latest_value"] == "3.02%"
    assert headline["raw_change_over_window"] == "−0.08 percentage points over the last 6 months, from 3.10%"
    # The raw change can be a seasonal swing; the adjusted one goes beside it, to judge direction on.
    assert headline["seasonally_adjusted_change_over_window"] == "+0.01 percentage points over the last 6 months"
    assert headline["trend_over_whole_history"] == "falling" and "change_on_a_year_earlier" not in headline
    # A month-on-month rate has no window change and no trend: those fields are left out, not left empty.
    assert core == {"series": "Core inflation, m-to-m", "group": "Inflation", "frequency": "monthly",
                    "latest_date": "Nov 2026", "latest_value": "0.02%",
                    "change_on_previous_reading": "−0.10 percentage points"}
    assert rice["change_on_a_year_earlier"] == "+4.1%" and rice["raw_change_over_window"] == "+1.2% over the last 12 weeks"
    assert rice["seasonally_adjusted_change_over_window"] == "+0.4% over the last 12 weeks"
    assert rice["latest_date"] == "7 Dec 2026" and rice["change_on_previous_reading"] == "−0.9%"
    assert shown["consumption"][0]["change_on_previous_reading"] == "−0.20 points"
    assert shown["consumption"][0]["seasonally_adjusted_change_over_window"] == "−1.76 points over the last 6 months"
    # A change too small for one decimal keeps two, rather than reading as a signed zero.
    assert ai_summary._signed(-0.019494, "%") == "−0.02%"
    # No series file: an empty list per theme, and the assessment rests on the listed rows.
    assert ai_summary.snapshot(pd.DataFrame()) == {"inflation": [], "consumption": []}


def test_the_assessment_may_quote_any_series_and_the_request_carries_them_all():
    text = "Headline inflation is 3.02% and rice is up 4.1% on a year earlier."
    client = FakeClient(_response({**GOOD, "assessment": text}))
    points, _ = ai_summary.generate(client, _flags(), SERIES)
    assert points["assessment"] == text                          # 3.02 and 4.1 are in the series, not in the rows
    content = client.calls[0][1]["messages"][0]["content"]
    assert content.index("Every series checked") < content.index("The rows on the page today")
    assert "Headline inflation, year-on-year" in content
    # A figure in neither is sent back.
    wrong = {**GOOD, "assessment": "Headline inflation is about 3%."}
    client = FakeClient(_response(wrong), _response(GOOD))
    points, _ = ai_summary.generate(client, _flags(), SERIES)
    assert points == GOOD and "assessment: 3" in client.calls[1][1]["messages"][0]["content"]
    # The prompt keeps interpretation to the data: no outside causes, no forecast, no advice.
    assert "Do not name causes that are not in the data" in ai_summary.SYSTEM
    assert "do not forecast" in ai_summary.SYSTEM and "do not give advice" in ai_summary.SYSTEM
    # It is asked for an economist's argument in one paragraph, inflation first, with few figures,
    # judged on the seasonally adjusted change rather than the raw one.
    assert "voice of an economist" in ai_summary.SYSTEM and "no more than three figures" in ai_summary.SYSTEM
    assert "Start with inflation" in ai_summary.SYSTEM and "never on the raw change" in ai_summary.SYSTEM


def test_new_figures_for_any_series_call_for_a_new_text(folder, monkeypatch):
    import anthropic

    client = FakeClient(_response(GOOD), _response(GOOD))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(anthropic, "Anthropic", lambda: client)
    SERIES.to_csv(folder / ai_summary.SERIES_NAME, index=False, lineterminator="\n")
    assert ai_summary.main(["--summary", str(folder)]) == 0 and len(client.calls) == 1
    assert ai_summary.main(["--summary", str(folder)]) == 0 and len(client.calls) == 1     # nothing new
    SERIES.assign(latest_value=SERIES["latest_value"] + 1).to_csv(folder / ai_summary.SERIES_NAME, index=False, lineterminator="\n")
    assert ai_summary.main(["--summary", str(folder)]) == 0 and len(client.calls) == 2     # flags unchanged, series not


# ---------------------------------------------------------------------------
# The Briefing Summary page's toplines

BRIEFING = {
    "updated": "2026-12-17",
    "inflation": {"topline": "Headline inflation eased.", "points": [
        {"text": "Headline inflation (year-on-year) recorded at 3.02% in November 2026, a decrease from October's rate of 3.23%."},
        {"text": "Food prices in traditional markets, week to 10 Dec 2026: 3 of 10 staples rose, 7 fell.",
         "subpoints": [{"text": "Bird's eye chilli has risen by 3.8% to Rp 87,550 from Rp 84,350 last week."}]},
    ]},
    "consumption": {"topline": "Consumer confidence slipped.", "points": [
        {"text": "BI's Consumer Confidence Index recorded at 119.7 in November 2026, a decrease from October's 119.9."},
    ]},
    "graphs": {
        "inflation": {"up": [], "down": [dict(series="Chicken, traditional markets", group="Food prices",
                                                descriptor="10 Dec 2026: Rp 39,550. Trending downward over the last 12 weeks.",
                                                third_text="−6.7%", third_note="from Rp 42,400 on 17 Sep 2026",
                                                tags=["against long-run trend"])],
                      "outlier": [], "regime": []},
        "consumption": {"up": [], "down": [], "outlier": [], "regime": []},
    },
}
BRIEFING_GOOD = {
    "inflation": "Price pressures are easing: headline inflation slipped to 3.02% compared with a year earlier, and "
                 "seven of the ten staples got cheaper in the week to 10 Dec 2026, with chicken down 6.7% over 12 weeks.",
    "consumption": "Consumers remain upbeat, though confidence dipped slightly to 119.7 in November.",
}


def test_the_briefing_model_sees_the_datapoints_and_the_lists():
    shown = ai_summary.briefing_facts(BRIEFING)
    assert list(shown) == ["inflation", "consumption", "background"]
    food = shown["inflation"]["datapoints"][1]
    assert food["details"] == ["Bird's eye chilli has risen by 3.8% to Rp 87,550 from Rp 84,350 last week."]
    assert shown["inflation"]["indicator_lists"]["Trending down"] == [{
        "series": "Chicken, traditional markets", "group": "Food prices",
        "finding": "10 Dec 2026: Rp 39,550. Trending downward over the last 12 weeks.",
        "figure": "−6.7% (from Rp 42,400 on 17 Sep 2026)", "tags": "against long-run trend"}]
    # The rule-based draft is not shown to the model: it writes from the figures, not from the draft.
    assert "Headline inflation eased." not in json.dumps(shown)


def test_briefing_toplines_with_a_figure_not_in_the_briefing_are_asked_for_again_then_given_up():
    facts = ai_summary.briefing_facts(BRIEFING)
    client = FakeClient(_response(BRIEFING_GOOD, model=ai_summary.BRIEFING_MODEL))
    toplines, model = ai_summary.generate_briefing(client, facts)
    assert toplines == BRIEFING_GOOD and model == "claude-opus-5-6"
    request = client.calls[0][1]
    assert request["model"] == "claude-opus-5-6"
    assert request["system"] == ai_summary.BRIEFING_SYSTEM
    assert request["output_config"]["format"]["schema"] == ai_summary.BRIEFING_SCHEMA

    rounded = dict(BRIEFING_GOOD, inflation="Headline inflation slipped to about 3.1%.")
    client = FakeClient(_response(rounded), _response(BRIEFING_GOOD))
    assert ai_summary.generate_briefing(client, facts)[0] == BRIEFING_GOOD and len(client.calls) == 2
    assert "inflation: 3.1" in client.calls[1][1]["messages"][0]["content"]
    client = FakeClient(_response(rounded), _response(rounded), _response(rounded))
    toplines, reason = ai_summary.generate_briefing(client, facts)
    assert toplines is None and "figures not found" in reason


def test_the_briefing_command_writes_the_toplines_and_calls_once_per_briefing(tmp_path, signed_out, monkeypatch):
    import anthropic

    (tmp_path / "briefing.json").write_text(json.dumps(BRIEFING), encoding="utf-8")
    # No credentials: nothing written, and not a failure.
    assert ai_summary.main(["--summary", str(tmp_path), "--briefing"]) == 0
    assert "ai" not in json.loads((tmp_path / "briefing.json").read_text(encoding="utf-8"))

    client = FakeClient(_response(BRIEFING_GOOD, model=ai_summary.BRIEFING_MODEL))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(anthropic, "Anthropic", lambda: client)
    assert ai_summary.main(["--summary", str(tmp_path), "--briefing"]) == 0
    written = json.loads((tmp_path / "briefing.json").read_text(encoding="utf-8"))
    assert written["inflation"]["ai_topline"] == BRIEFING_GOOD["inflation"]
    assert written["consumption"]["ai_topline"] == BRIEFING_GOOD["consumption"]
    assert written["inflation"]["topline"] == "Headline inflation eased."       # the draft stays as the fallback
    assert written["ai"]["model"] == "claude-opus-5-6"

    # The briefing rebuilt with the same figures: the toplines come back from the cache, no call.
    (tmp_path / "briefing.json").write_text(json.dumps(BRIEFING), encoding="utf-8")
    assert ai_summary.main(["--summary", str(tmp_path), "--briefing"]) == 0 and len(client.calls) == 1
    assert json.loads((tmp_path / "briefing.json").read_text(encoding="utf-8"))["inflation"]["ai_topline"]
    # New figures, or --force: a new call.
    changed = json.loads(json.dumps(BRIEFING))
    changed["consumption"]["points"][0]["text"] = changed["consumption"]["points"][0]["text"].replace("119.7", "119.5")
    (tmp_path / "briefing.json").write_text(json.dumps(changed), encoding="utf-8")
    client.responses.append(_response(dict(BRIEFING_GOOD, consumption="Confidence dipped to 119.5.")))
    assert ai_summary.main(["--summary", str(tmp_path), "--briefing"]) == 0 and len(client.calls) == 2
    client.responses.append(_response(dict(BRIEFING_GOOD, consumption="Confidence dipped to 119.5.")))
    assert ai_summary.main(["--summary", str(tmp_path), "--briefing", "--force"]) == 0 and len(client.calls) == 3


# ---------------------------------------------------------------------------
# What the check reads besides the digits

SECTION = {
    "datapoints": [
        {"text": "Headline inflation (year-on-year) recorded at 3.01% in November 2026, a decrease from October's rate of 3.23%."},
        {"text": "Food prices in modern markets, week to 17 Dec 2026: 7 of 10 staples rose and 3 fell.",
         "details": ["Garlic has fallen by 3.5% to Rp 47,550 from Rp 49,250 last week."]},
        {"text": "Food prices at wholesale, week to 17 Dec 2026: 10 of 10 staples rose.",
         "details": ["Garlic has risen by 1.0% to Rp 29,350 from Rp 29,050 last week."]},
        {"text": "Sales of used cars on ibid recorded at 587 lots sold in the week of 14 Dec 2026, an increase of 94% from 302 "
                 "in the week of 7 Dec 2026."},
    ],
    "indicator_lists": {
        "Trending up": [{"series": "Red chilli, wholesale", "group": "Food prices, wholesale",
                         "finding": "Trending upward over the last 6 months. The indicator increased by 51.8%.", "figure": "+51.8%"}],
        "Trending down": [{"series": "Garlic, wholesale", "group": "Food prices, wholesale",
                           "finding": "Trending downward over the last 6 months. The indicator decreased by 15.9%.", "figure": "−15.9%"}],
    },
}


@pytest.mark.parametrize("text", [
    "Headline inflation eased to 3.01% compared with a year earlier, from 3.23% in October.",
    "Garlic fell 3.5% in modern markets this week, while wholesale garlic rose.",
    "Red chilli is up 51.8% at wholesale over the last 6 months, while garlic has fallen.",
    "Consumption grew 5.04% compared with a year earlier, and household spending is holding up.",
    "Used-car sales jumped 94% to 587 lots from 302.",
])
def test_statements_the_briefing_bears_out_pass(text):
    assert ai_summary.wrong_directions(text, SECTION) == []


@pytest.mark.parametrize("text", [
    "Headline inflation rose to 3.01% from 3.23%.",                       # the digits are right, the direction is not
    "Headline inflation accelerated in November.",
    "Garlic fell across markets this week.",                              # it rose at wholesale
    "Garlic rose at wholesale over the last six months.",
    "Red chilli fell 51.8% over the last 6 months.",
    "Consumption grew 5.04%, edging up over the last 4 quarters.",        # not in the lists
    "Used-car sales fell 94% in the week.",
])
def test_statements_against_the_briefing_are_caught(text):
    assert ai_summary.wrong_directions(text, SECTION)


def test_a_date_or_a_span_does_not_vouch_for_a_percentage():
    rows = [{"text": "Rice has risen by 2.4% in the week to 17 Dec 2026, trending upward over the last 6 months."}]
    assert ai_summary.unsupported_figures("Rice rose 2.4% in the week to 17 December 2026, up over 6 months.", rows) == []
    assert ai_summary.unsupported_figures("Rice rose 17%.", rows) == ["17"]
    assert ai_summary.unsupported_figures("Rice rose 6%.", rows) == ["6"]
    assert ai_summary.unsupported_figures("Rice rose 2.4% in the week to 18 December 2026.", rows) == ["18"]


def test_a_topline_with_a_wrong_direction_is_asked_for_again():
    facts = ai_summary.briefing_facts(BRIEFING)
    backwards = dict(BRIEFING_GOOD, inflation="Headline inflation rose to 3.02% from 3.23%.")
    client = FakeClient(_response(backwards), _response(BRIEFING_GOOD))
    assert ai_summary.generate_briefing(client, facts)[0] == BRIEFING_GOOD
    assert "Headline inflation rose to 3.02% from 3.23%" in client.calls[1][1]["messages"][0]["content"]


def test_a_briefing_reply_that_does_not_match_the_schema_is_asked_for_again():
    client = FakeClient(_response(BRIEFING_GOOD, stop_reason="schema_enforcement_failed"), _response(BRIEFING_GOOD))
    toplines, _ = ai_summary.generate_briefing(client, ai_summary.briefing_facts(BRIEFING))
    assert toplines == BRIEFING_GOOD and len(client.calls) == 2
