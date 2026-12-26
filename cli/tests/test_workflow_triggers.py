"""Guard: every check workflow appears in both `workflow_run` trigger lists.

Two workflows react to the others finishing, and GitHub does not support
globs in `workflow_run.workflows`, so each name must be spelled out:

- `ss-pr-summary.yml` re-renders the single rolling PR comment. A
  workflow left out still runs and still posts its own comment, but the
  summary silently stops re-rendering after it, so the headline count
  goes stale without anything going red.
- `ss-workflow-failure-issue.yml` raises a tracking issue when a check
  fails on main. A workflow left out can fail on main and nobody hears,
  which breaks the product's "nothing fails silently" promise in its own repo.
  When this test was added the list was eleven checks stale and named a
  workflow that no longer existed.

The requirement is documented in AGENTS.md and both skills; nothing
enforced it until this test, and adding checks is exactly when it bites.

Parsed with a small line reader rather than a YAML library: the CLI
has no YAML parser (lizard is its only runtime dependency) and the test
suite holds the same line.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / ".github/workflows"

# Workflows that are not checks:
#   ss-pr-summary               the PR summary itself
#   ss-release                  publishes the CLI; not a check verdict
#   ss-workflow-failure-issue   reacts to failures; not a check
#   ss-hygiene-doc-updater.lock the agentic doc updater; opens a PR
#   ss-cloudflare-deployed      dispatches the checks after a Workers Builds deploy
NON_CHECK_WORKFLOWS = {
    "ss-cloudflare-deployed.yml",
    "ss-pr-summary.yml",
    "ss-release.yml",
    "ss-workflow-failure-issue.yml",
    "ss-hygiene-doc-updater.lock.yml",
}

# Each trigger list and the workflows it is allowed to leave out. The
# failure tracker also watches the doc updater (a failed weekly sync is
# worth an issue) and the Cloudflare deploy trigger (a failed dispatch on
# main means the live site went unchecked), so its exclusion set is smaller.
TRIGGER_LISTS = {
    "ss-pr-summary.yml": NON_CHECK_WORKFLOWS,
    "ss-workflow-failure-issue.yml": NON_CHECK_WORKFLOWS - {
        "ss-hygiene-doc-updater.lock.yml",
        "ss-cloudflare-deployed.yml",
    },
}


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _workflow_name(path: Path) -> str | None:
    """The workflow's top-level `name:`, unquoted."""
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^name:\s*(.+)$", line)
        if match:
            return _unquote(match.group(1))
    return None


def _trigger_list(workflow: Path) -> list[str]:
    """The `workflow_run.workflows` entries from a reacting workflow."""
    lines = workflow.read_text(encoding="utf-8").splitlines()
    names: list[str] = []
    inside = False
    for line in lines:
        if re.match(r"^\s+workflows:\s*$", line):
            inside = True
            continue
        if not inside:
            continue
        if re.match(r"^\s+#", line):
            continue
        match = re.match(r"^\s+-\s+(.+)$", line)
        if match:
            names.append(_unquote(match.group(1)))
        elif line.strip():
            break
    return names


def _expected_workflows(excluded: set[str]) -> dict[str, str]:
    """{filename: workflow name} for every ss-*.yml a trigger list must carry."""
    out = {}
    for path in sorted(WORKFLOWS_DIR.glob("ss-*.yml")):
        if path.name in excluded:
            continue
        name = _workflow_name(path)
        assert name, f"{path.name} has no top-level `name:`"
        out[path.name] = name
    return out


LISTS = sorted(TRIGGER_LISTS)


def test_the_fixture_finds_workflows():
    """Sanity: a broken glob would make every assertion below vacuous."""
    assert len(_expected_workflows(NON_CHECK_WORKFLOWS)) >= 15
    for name in LISTS:
        assert len(_trigger_list(WORKFLOWS_DIR / name)) >= 15


@pytest.mark.parametrize("reacting", LISTS)
def test_every_expected_workflow_is_in_the_trigger_list(reacting):
    triggers = set(_trigger_list(WORKFLOWS_DIR / reacting))
    expected = _expected_workflows(TRIGGER_LISTS[reacting])
    missing = {f: n for f, n in expected.items() if n not in triggers}
    assert not missing, (
        f"These workflows are missing from {reacting}'s `workflow_run.workflows` "
        f"list, so it will never react to them: {missing}"
    )


@pytest.mark.parametrize("reacting", LISTS)
def test_the_trigger_list_names_no_workflow_that_does_not_exist(reacting):
    """A renamed workflow leaves a dead entry behind, which is just as silent."""
    known = {_workflow_name(p) for p in WORKFLOWS_DIR.glob("*.yml")}
    unknown = [n for n in _trigger_list(WORKFLOWS_DIR / reacting) if n not in known]
    assert not unknown, (
        f"{reacting} triggers on workflows that no longer exist under these names: {unknown}"
    )


@pytest.mark.parametrize("reacting", LISTS)
def test_the_trigger_list_has_no_duplicates(reacting):
    triggers = _trigger_list(WORKFLOWS_DIR / reacting)
    assert len(triggers) == len(set(triggers))


@pytest.mark.parametrize(
    "filename",
    ["ss-reliability-api-latency-check.yml", "ss-hygiene-openapi-check.yml"],
)
def test_the_newest_checks_are_covered(filename):
    """Named explicitly so a deletion can't quietly shrink the guard."""
    name = _workflow_name(WORKFLOWS_DIR / filename)
    for reacting in LISTS:
        assert name in set(_trigger_list(WORKFLOWS_DIR / reacting)), reacting


# A push to a PR starts every check again; without a concurrency group the
# runs on the commit it replaced carry on and finish for nobody.
PR_CONCURRENCY_GROUP = (
    "group: ${{ github.workflow }}-"
    "${{ github.event_name == 'pull_request' && github.ref || github.run_id }}"
)


def _pull_request_workflows() -> list[str]:
    return sorted(
        path.name
        for path in [*WORKFLOWS_DIR.glob("ss-*.yml"), WORKFLOWS_DIR / "ci-cli.yml"]
        if re.search(r"^  pull_request:", path.read_text(encoding="utf-8"), re.M)
    )


def test_the_fixture_finds_pull_request_workflows():
    assert len(_pull_request_workflows()) > 20


@pytest.mark.parametrize("filename", _pull_request_workflows())
def test_a_pull_request_workflow_cancels_the_run_it_replaces(filename):
    text = (WORKFLOWS_DIR / filename).read_text(encoding="utf-8")
    assert PR_CONCURRENCY_GROUP in text, (
        f"{filename} runs on pull_request but has no concurrency group; "
        "copy the block above `jobs:` from ss-reliability-smoke-tests.yml"
    )
    assert re.search(r"^  cancel-in-progress: true$", text, re.M)


def test_no_schedule_fires_on_the_hour():
    """GitHub delays and drops schedules queued for minute 0 most."""
    on_the_hour = [
        path.name
        for path in WORKFLOWS_DIR.glob("*.yml")
        if not path.name.endswith(".lock.yml")
        and re.search(r"- cron: *['\"]0 ", path.read_text(encoding="utf-8"))
    ]
    assert on_the_hour == []


# This repo's own workflows have no check of theirs to raise an issue, so
# a red nightly or a failed PyPI publish is heard of only through the tracker.
OWN_WORKFLOWS = ["ci-cli.yml", "ss-release.yml", "release-please.yml"]


@pytest.mark.parametrize("workflow", OWN_WORKFLOWS)
def test_the_failure_tracker_watches_this_repos_own_workflows(workflow):
    name = _workflow_name(WORKFLOWS_DIR / workflow)
    assert name in _trigger_list(WORKFLOWS_DIR / "ss-workflow-failure-issue.yml"), (
        f"{workflow} ({name}) can fail on main with no issue raised"
    )


def test_the_cli_tests_run_whatever_a_change_touches():
    """A `paths:` filter went stale: the tests read install.sh, the skills,
    the labeler and the site's pages, none of which were listed, so a PR
    touching only those ran no tests."""
    text = (WORKFLOWS_DIR / "ci-cli.yml").read_text(encoding="utf-8")
    triggers = text[text.index("\non:\n"):text.index("\npermissions:")]
    assert not re.search(r"^\s+paths(-ignore)?:", triggers, re.M)


# ── the course's gate, run for real ──────────────────────────────


def _gate(tmp_path: Path, event: str, changed: str | None) -> str:
    """Run ci-cli.yml's gate step in a repo whose last commit changed
    `changed`; returns the `run` output."""
    import os
    import subprocess

    from tests.helpers import yaml_block

    def git(*args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q", "-b", "main")
    (tmp_path / "README.md").write_text("one\n")
    git("add", "-A"); git("commit", "-qm", "first")
    before = git("rev-parse", "HEAD")
    if changed:
        target = tmp_path / changed
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x\n")
        git("add", "-A"); git("commit", "-qm", "second")
    else:
        before = "0" * 40
    out = tmp_path / "out"
    out.write_text("")
    script = tmp_path / "gate.sh"
    script.write_text(yaml_block(WORKFLOWS_DIR / "ci-cli.yml", "run", step="Decide whether the course runs"))
    subprocess.run(["bash", "-e", "-o", "pipefail", str(script)], cwd=tmp_path, check=True, capture_output=True,
                   env={**os.environ, "EVENT_NAME": event, "BASE_REF": "main", "BEFORE": before,
                        "SHA": git("rev-parse", "HEAD"), "GITHUB_OUTPUT": str(out)})
    return out.read_text().strip()


@pytest.mark.parametrize(
    ("event", "changed", "expected"),
    [
        ("push", "cli/slopstopper/cli.py", "run=true"),
        ("push", "docs/learn/01-start.md", "run=true"),
        ("push", "Taskfile.ss.yml", "run=true"),
        # The tests still run for these; the quarter-hour course does not.
        ("push", "app/index.html", "run=false"),
        ("push", ".github/dependabot.yml", "run=false"),
        # A range git cannot read, and every event that is not a PR or a push.
        ("push", None, "run=true"),
        ("schedule", "app/index.html", "run=true"),
        ("workflow_dispatch", "app/index.html", "run=true"),
    ],
)
def test_the_course_runs_on_main_only_when_a_push_changed_what_a_lesson_runs(tmp_path, event, changed, expected):
    assert _gate(tmp_path, event, changed) == expected


def test_the_summary_renders_after_a_check_dispatched_on_a_pr_branch():
    """Preview checks finish with the event `workflow_dispatch`. A summary
    that renders only for `pull_request` runs stayed on ⏳ for ever."""
    text = (WORKFLOWS_DIR / "ss-pr-summary.yml").read_text(encoding="utf-8")
    condition = text[text.index("\n    if: >"):text.index("\n    runs-on:")]
    assert "github.event.workflow_run.event == 'pull_request'" in condition
    assert "github.event.workflow_run.event == 'workflow_dispatch'" in condition
    assert "github.event.workflow_run.head_branch != github.event.repository.default_branch" in condition
