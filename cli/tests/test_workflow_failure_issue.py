"""The github-script inside `ss-workflow-failure-issue.yml`, run for real under node.

It decides whether a failure on main gets a generic tracking issue or is
already covered by the failing check's own issue. Getting that wrong is
silent: a check fails on main and nobody hears. So the script is
extracted from the workflow and run against a stubbed `github` client.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.helpers import needs, yaml_block

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ss-workflow-failure-issue.yml"

pytestmark = needs("node")

RUN_URL = "https://github.com/o/r/actions/runs/1"

HARNESS = """
const issues = %(issues)s;
const jobs = %(jobs)s;
const annotations = %(annotations)s;
const calls = [];
const github = {
  paginate: async (method, args) => method(args),
  rest: {
    issues: {
      listForRepo: async () => ({ data: issues }),
      create: async (args) => { calls.push(['create', args.title, args.body]); },
      createComment: async (args) => { calls.push(['comment', args.issue_number]); },
      addLabels: async (args) => { calls.push(['label', args.issue_number, ...args.labels]); },
    },
    actions: { listJobsForWorkflowRun: async () => jobs },
    checks: { listAnnotations: async (args) => ({ data: annotations[args.check_run_id] || [] }) },
  },
};
console.log = () => {};
const context = {
  repo: { owner: 'o', repo: 'r' },
  serverUrl: 'https://github.com',
  payload: { workflow_run: %(run)s },
};
(async () => {
%(script)s
})().then(() => process.stdout.write(JSON.stringify(calls)));
"""


def _raise_issue_script() -> str:
    return yaml_block(WORKFLOW, "script", step="Create or update issue for failed workflow run")


def _fail(tmp_path, workflow_file: str, name: str, open_issues: list[dict], conclusion: str = "failure",
          jobs: list[dict] | None = None, annotations: dict[int, list[dict]] | None = None,
          bodies: bool = False) -> list:
    run = {
        "name": name, "id": 1, "html_url": RUN_URL, "head_sha": "abcdef1234", "conclusion": conclusion,
        "head_branch": "main", "path": f".github/workflows/{workflow_file}",
    }
    js = tmp_path / "harness.js"
    js.write_text(HARNESS % {"issues": json.dumps(open_issues), "run": json.dumps(run),
                             "jobs": json.dumps(jobs or []), "annotations": json.dumps(annotations or {}),
                             "script": _raise_issue_script()})
    out = subprocess.run(["node", str(js)], capture_output=True, text=True, check=True)
    calls = json.loads(out.stdout)
    # A created issue is ['create', title, body]; most tests only ask whether one was.
    return calls if bodies else [call[:2] if call[0] == "create" else call for call in calls]


def _check_issue(number: int, check: str, workflow_file: str) -> dict:
    return {
        "number": number, "title": "📊 Core Web Vitals", "labels": [{"name": "slopstopper"}],
        "body": f"report\n\n---\n<!-- slopstopper:check={check} -->\n"
                f"<!-- slopstopper:workflow={workflow_file} -->\n",
    }


CWV_ISSUE = _check_issue(7, "reliability:cwv", "ss-reliability-core-web-vitals.yml")


def test_another_checks_open_issue_does_not_silence_a_failure(tmp_path):
    calls = _fail(tmp_path, "ss-reliability-smoke-tests.yml", "SlopStopper · Reliability Smoke Tests", [CWV_ISSUE])
    assert calls == [["create", "❌ Workflow Failure: SlopStopper · Reliability Smoke Tests"]]


def test_a_failure_its_own_check_issue_covers_is_not_duplicated(tmp_path):
    calls = _fail(tmp_path, "ss-reliability-core-web-vitals.yml", "SlopStopper · Core Web Vitals", [CWV_ISSUE])
    assert calls == []


def test_a_workflow_with_no_issue_of_its_own_is_never_silenced(tmp_path):
    calls = _fail(tmp_path, "ss-hygiene-doc-updater.lock.yml", "SlopStopper · Hygiene - Documentation Updater",
                  [CWV_ISSUE])
    assert calls == [["create", "❌ Workflow Failure: SlopStopper · Hygiene - Documentation Updater"]]


def test_an_issue_linking_this_run_still_covers_it(tmp_path):
    legacy = {"number": 3, "title": "x", "labels": [], "body": f"see {RUN_URL}"}
    assert _fail(tmp_path, "ss-reliability-smoke-tests.yml", "SlopStopper · Reliability Smoke Tests", [legacy]) == []


def test_a_repeat_failure_comments_on_its_existing_failure_issue(tmp_path):
    existing = {"number": 9, "title": "❌ Workflow Failure: SlopStopper · Reliability Smoke Tests",
                "labels": [{"name": "workflow-failure"}], "body": "earlier run"}
    calls = _fail(tmp_path, "ss-reliability-smoke-tests.yml", "SlopStopper · Reliability Smoke Tests",
                  [CWV_ISSUE, existing])
    # An issue from before the label shipped is relabelled, then commented on.
    assert calls == [["label", 9, "slopstopper"], ["comment", 9]]


# ── a run that timed out, could not start, or was cancelled ───────

SMOKE_FILE = "ss-reliability-smoke-tests.yml"
SMOKE_NAME = "SlopStopper · Reliability Smoke Tests"
SMOKE_TITLE = f"❌ Workflow Failure: {SMOKE_NAME}"
TIMEOUT_NOTE = {"message": "The job has exceeded the maximum execution time of 30m0s"}


def test_a_job_stopped_by_its_time_limit_raises_an_issue(tmp_path):
    """`timeout-minutes` ends the job cancelled, and its run with it, so a
    check that hangs on main on every run was never reported."""
    calls = _fail(tmp_path, SMOKE_FILE, SMOKE_NAME, [], conclusion="cancelled",
                  jobs=[{"id": 4, "conclusion": "success"}, {"id": 5, "conclusion": "cancelled"}],
                  annotations={5: [TIMEOUT_NOTE]}, bodies=True)
    assert [call[:2] for call in calls] == [["create", SMOKE_TITLE]]
    assert "workflow timed out on the `main` branch" in calls[0][2]


def test_a_run_that_was_only_cancelled_raises_nothing(tmp_path):
    """A newer push or a person cancelled it: no verdict on the workflow."""
    calls = _fail(tmp_path, SMOKE_FILE, SMOKE_NAME, [], conclusion="cancelled",
                  jobs=[{"id": 5, "conclusion": "cancelled"}],
                  annotations={5: [{"message": "The operation was canceled."}]})
    assert calls == []


@pytest.mark.parametrize(
    ("conclusion", "wording"),
    [("timed_out", "timed out"), ("startup_failure", "could not start"), ("failure", "failed")],
)
def test_the_issue_says_what_happened(tmp_path, conclusion, wording):
    calls = _fail(tmp_path, SMOKE_FILE, SMOKE_NAME, [], conclusion=conclusion, bodies=True)
    assert [call[:2] for call in calls] == [["create", SMOKE_TITLE]]
    assert f"workflow {wording} on the `main` branch" in calls[0][2]


def test_the_raise_job_starts_only_for_this_repos_own_main():
    """A pull request from a fork's `main` has `head_branch == 'main'`."""
    text = WORKFLOW.read_text()
    condition = text[text.index("  raise-issue:"):text.index("    runs-on:")]
    assert "github.event.workflow_run.event != 'pull_request'" in condition
    assert "github.event.workflow_run.head_repository.full_name == github.repository" in condition
    for conclusion in ("failure", "timed_out", "startup_failure", "cancelled"):
        assert f'"{conclusion}"' in condition


# ── the recovery sweep ────────────────────────────────────────────
#
# A failure's issue used to be closed by a job that started after every
# passing workflow on main, nearly always to find nothing open. The sweep
# asks once a day instead, and only looks a workflow up when an issue is open.

SWEEP_HARNESS = """
const issues = %(issues)s;
const workflows = %(workflows)s;
const runs = %(runs)s;
const calls = [];
const github = { rest: {
  issues: {
    listForRepo: async (args) => { calls.push(['issues', args.state, args.labels]); return { data: issues }; },
    createComment: async (args) => { calls.push(['comment', args.issue_number]); },
    update: async (args) => { calls.push([args.state, args.issue_number]); },
  },
  actions: {
    listRepoWorkflows: async () => { calls.push(['workflows']); return { data: { workflows } }; },
    listWorkflowRuns: async (args) => {
      calls.push(['runs', args.workflow_id, args.branch, args.status]);
      return { data: { workflow_runs: runs[args.workflow_id] || [] } };
    },
  },
}};
const context = { repo: { owner: 'o', repo: 'r' } };
console.log = () => {};
(async () => {
%(script)s
})().then(() => process.stdout.write(JSON.stringify(calls)));
"""

SMOKE = "SlopStopper · Reliability Smoke Tests"
SMOKE_ISSUE = {"number": 9, "title": f"❌ Workflow Failure: {SMOKE}", "labels": [{"name": "workflow-failure"}]}
WORKFLOW_LIST = [{"id": 11, "name": SMOKE}, {"id": 12, "name": "SlopStopper · HTTPS Redirect Check"}]
LOOKED_UP = [["issues", "open", "workflow-failure"], ["workflows"], ["runs", 11, "main", "completed"]]


def _run(conclusion: str, event: str = "schedule") -> dict:
    return {"id": 1, "html_url": RUN_URL, "conclusion": conclusion, "event": event}


def _sweep(tmp_path, open_issues: list[dict], runs: dict[int, list[dict]]) -> list:
    script = yaml_block(WORKFLOW, "script", step="Close the issue of each workflow that passes on main again")
    js = tmp_path / "sweep.js"
    js.write_text(SWEEP_HARNESS % {"issues": json.dumps(open_issues), "workflows": json.dumps(WORKFLOW_LIST),
                                   "runs": json.dumps(runs), "script": script})
    out = subprocess.run(["node", str(js)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_with_no_failure_issue_open_the_sweep_looks_nothing_up(tmp_path):
    assert _sweep(tmp_path, [], {11: [_run("success")]}) == [["issues", "open", "workflow-failure"]]


def test_a_workflow_passing_on_main_again_has_its_issue_closed(tmp_path):
    calls = _sweep(tmp_path, [SMOKE_ISSUE], {11: [_run("success"), _run("failure")]})
    assert calls == [*LOOKED_UP, ["comment", 9], ["closed", 9]]


@pytest.mark.parametrize("latest", ["failure", "timed_out", "startup_failure"])
def test_a_workflow_still_failing_keeps_its_issue(tmp_path, latest):
    assert _sweep(tmp_path, [SMOKE_ISSUE], {11: [_run(latest), _run("success")]}) == LOOKED_UP


@pytest.mark.parametrize("no_verdict", ["skipped", "cancelled"])
def test_a_skipped_or_cancelled_run_is_looked_past(tmp_path, no_verdict):
    """A push run the repo skips (SLOPSTOPPER_CHECKS_ON_DEPLOY) or a cancelled
    one is neither a recovery nor a failure: the run before it decides."""
    assert _sweep(tmp_path, [SMOKE_ISSUE], {11: [_run(no_verdict), _run("failure")]}) == LOOKED_UP
    calls = _sweep(tmp_path, [SMOKE_ISSUE], {11: [_run(no_verdict), _run("success")]})
    assert calls[-1] == ["closed", 9]


def test_a_pull_request_from_a_branch_called_main_closes_nothing(tmp_path):
    runs = {11: [_run("success", event="pull_request"), _run("failure")]}
    assert _sweep(tmp_path, [SMOKE_ISSUE], runs) == LOOKED_UP


def test_an_issue_for_a_workflow_that_is_gone_or_has_never_passed_is_left_open(tmp_path):
    gone = {"number": 4, "title": "❌ Workflow Failure: SlopStopper · Renamed Away", "labels": []}
    assert _sweep(tmp_path, [gone], {}) == LOOKED_UP[:2]
    assert _sweep(tmp_path, [SMOKE_ISSUE], {}) == LOOKED_UP


def test_only_issues_the_tracker_titled_are_swept(tmp_path):
    """The `workflow-failure` label can sit on a person's issue or a pull
    request; the sweep closes only what the raise job opened."""
    by_hand = {"number": 5, "title": "Smoke keeps failing on Mondays", "labels": []}
    pull = {**SMOKE_ISSUE, "number": 6, "pull_request": {"url": "x"}}
    assert _sweep(tmp_path, [by_hand, pull], {11: [_run("success")]}) == [["issues", "open", "workflow-failure"]]


def test_no_job_starts_for_a_workflow_that_passed():
    """`workflow_run` cannot filter on conclusion, so every finished workflow
    triggers this one. The only job that may then start is the one for a
    failure; the sweep runs on its own schedule."""
    text = WORKFLOW.read_text()
    jobs = text[text.index("\njobs:"):]
    raise_job, sweep_job = jobs.split("\n  close-recovered:")
    assert "github.event.workflow_run.conclusion)" in raise_job and '"success"' not in raise_job
    assert "if: github.event_name != 'workflow_run'" in sweep_job
    assert "conclusion == 'success'" not in text.split("\njobs:")[1].split("steps:")[0]
    assert "  schedule:\n" in text and "  workflow_dispatch:\n" in text
