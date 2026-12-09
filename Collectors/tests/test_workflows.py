"""The scheduler's GitHub Actions workflows.

A typo in a cron expression or a missing permission fails silently at 02:00 on
a Saturday, so the shape of these files is asserted rather than eyeballed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

from collectors import cli
from collectors.paths import REPO_ROOT

WORKFLOWS = sorted((REPO_ROOT / ".github" / "workflows").glob("collect-*.yml"))
#: The branch the datasets live on, and the one the workflows must land on.
BRANCH = "main"


def _load(path: Path) -> dict:
    document = yaml.safe_load(path.read_text())
    # PyYAML reads a bare `on:` key as the boolean True.
    document["on"] = document.get("on") or document[True]
    return document


def test_there_is_one_workflow_per_cadence():
    assert {path.stem.removeprefix("collect-") for path in WORKFLOWS} == set(cli.GROUPS)


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_each_workflow_is_scheduled_and_manually_runnable(path):
    triggers = _load(path)["on"]
    cron = triggers["schedule"][0]["cron"]
    assert len(cron.split()) == 5, cron
    assert "workflow_dispatch" in triggers
    assert set(triggers["workflow_dispatch"]["inputs"]) == {"dry_run", "full"}


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_each_workflow_may_write_and_never_runs_twice_at_once(path):
    document = _load(path)
    # Without write permission the commit step fails after doing all the work.
    assert document["permissions"]["contents"] == "write"
    # Two overlapping runs would write the same dataset files.
    assert document["concurrency"]["group"] == path.stem
    assert document["concurrency"]["cancel-in-progress"] is False


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_each_workflow_targets_the_dataset_branch(path):
    """A run must land on the dataset branch, not on whatever branch it was
    dispatched from, and must name that branch rather than leave it to the
    trigger -- naming it is what a migration between repositories breaks."""
    document = _load(path)
    assert document["env"]["TARGET_BRANCH"] == BRANCH
    checkout = document["jobs"]["collect"]["steps"][0]
    assert checkout["with"]["ref"] == "${{ env.TARGET_BRANCH }}"
    # A shallow clone cannot rebase before pushing.
    assert checkout["with"]["fetch-depth"] == 0


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_each_workflow_runs_its_own_cadence(path):
    cadence = path.stem.removeprefix("collect-")
    steps = _load(path)["jobs"]["collect"]["steps"]
    collect = next(s for s in steps if s.get("name") == "Collect")
    assert f"run.py {cadence}" in collect["run"]


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_the_commit_step_touches_only_the_datasets(path):
    steps = _load(path)["jobs"]["collect"]["steps"]
    commit = next(s for s in steps if s.get("name") == "Commit refreshed datasets")
    assert "git add Dataset" in commit["run"]
    assert "git add -A" not in commit["run"]
    assert "no dataset changes" in commit["run"]     # a quiet run adds no commit
    assert "--rebase" in commit["run"]               # a manual commit must not break it
    assert "!inputs.dry_run" in commit["if"]


#: The first majors of these actions that run on Node 24.  Runners dropped Node 20
#: on 23 September 2026; anything older is force-run on 24 with a warning.
NODE_24 = {"actions/checkout": 6, "actions/setup-python": 6}


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_each_workflow_uses_actions_that_run_on_node_24(path):
    steps = _load(path)["jobs"]["collect"]["steps"]
    used = dict(step["uses"].split("@v") for step in steps if "uses" in step)
    assert set(used) == set(NODE_24)
    for action, first in NODE_24.items():
        assert int(used[action].split(".")[0]) >= first, f"{action}@v{used[action]}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_one_failed_collector_does_not_cost_the_others_their_data(path):
    """run.py writes what every other collector found and then exits 1.

    Left to the default, that exit skips the commit and the runner takes the
    good data with it -- which is how one blocked source used to empty a
    whole monthly run.
    """
    steps = _load(path)["jobs"]["collect"]["steps"]
    collect = next(s for s in steps if s.get("name") == "Collect")
    commit = next(s for s in steps if s.get("name") == "Commit refreshed datasets")
    assert collect["id"] == "collect"
    assert "!cancelled()" in commit["if"]
    assert "steps.collect.outcome == 'failure'" in commit["if"]
    # Never on a run whose collectors did not get as far as running.
    assert "steps.collect.outcome == 'success'" in commit["if"]


def test_only_the_weekly_and_inflation_runs_install_a_browser():
    """ibid needs one weekly, the BPS tables for inflation; the others none."""
    for path in WORKFLOWS:
        steps = _load(path)["jobs"]["collect"]["steps"]
        installs = any("playwright install" in str(s.get("run", "")) for s in steps)
        collect = next(s for s in steps if s.get("name") == "Collect")
        wants_browser = path.stem in ("collect-weekly", "collect-inflation")
        assert installs is wants_browser, path.stem
        assert (collect.get("env", {}).get("CHROMIUM_PATH") == "auto") is wants_browser


def test_the_weekly_timeout_allows_for_the_long_scrape():
    """The ibid scrape measured 45 minutes; the others are minutes."""
    timeouts = {
        path.stem: _load(path)["jobs"]["collect"]["timeout-minutes"] for path in WORKFLOWS
    }
    assert timeouts["collect-weekly"] >= 90
    assert timeouts["collect-monthly"] <= 60


def _inflation() -> dict:
    return _load(REPO_ROOT / ".github" / "workflows" / "collect-inflation.yml")


def test_bps_runs_only_on_a_self_hosted_runner_labelled_for_it():
    """GitHub's runners are refused by BPS, and an unlabelled self-hosted job
    could land on any machine registered to the repository."""
    assert _inflation()["jobs"]["collect"]["runs-on"] == ["self-hosted", "bps"]
    for path in WORKFLOWS:
        if path.stem != "collect-inflation":
            assert _load(path)["jobs"]["collect"]["runs-on"] == "ubuntu-latest", path.stem


def test_bps_is_read_in_a_visible_window_never_headless():
    steps = _inflation()["jobs"]["collect"]["steps"]
    collect = next(s for s in steps if s.get("name") == "Collect")
    assert "run.py inflation" in collect["run"]
    assert "xvfb-run" in collect["run"]            # a window, on a virtual display if need be
    assert "headless" not in collect["run"].lower()
    assert collect["env"]["CHROMIUM_PATH"] == "auto"
    # No root on someone's own computer: system libraries are a one-off by hand.
    assert not any("--with-deps" in str(s.get("run", "")) for s in steps)


def test_a_blocked_bps_table_turns_the_inflation_run_red_after_committing():
    """On the shared runs a skip stays green so the others' data lands; here BPS
    is the only source, so a skip means the scrape did not happen."""
    steps = _inflation()["jobs"]["collect"]["steps"]
    names = [s.get("name") for s in steps]
    flag = steps[names.index("Fail if BPS blocked a table")]
    assert names.index("Fail if BPS blocked a table") > names.index("Commit refreshed datasets")
    assert "skipped:" in flag["run"] and "exit 1" in flag["run"]


def test_the_inflation_run_catches_a_late_release():
    crons = [entry["cron"] for entry in _inflation()["on"]["schedule"]]
    assert [c.split()[2] for c in crons] == ["2", "6"]
