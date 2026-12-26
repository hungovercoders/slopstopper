"""`slopstopper ruleset`: a GitHub ruleset that requires the installed checks.

The list of required checks is read from the workflows on disk. A check
that never reports leaves every pull request waiting for it, so most of
these tests are about what is left out and why, and about never sending
GitHub more than the list.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from slopstopper import config, ruleset, workflow_state

REPO_ROOT = Path(__file__).resolve().parents[2]

CHECK = """\
name: SlopStopper · Thing

on:
  pull_request:
    branches: [main]
  push:
    branches: [main]

jobs:
  thing:
    name: Check the Thing
    runs-on: ubuntu-latest
    steps:
      - name: Not a job name
        run: |
          name: nor is this
          echo hi
"""


def _workflow(root: Path, name: str, text: str) -> Path:
    path = root / ".github/workflows" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def repo(isolated_cwd):
    _workflow(isolated_cwd, "ss-a-check.yml", CHECK)
    return isolated_cwd


# ── reading one workflow ─────────────────────────────────────────


def test_a_job_reports_under_its_name(tmp_path):
    assert ruleset.read_workflow(_workflow(tmp_path, "ss-x.yml", CHECK)) == (["Check the Thing"], "")


def test_a_job_without_a_name_reports_under_its_id(tmp_path):
    text = CHECK.replace("    name: Check the Thing\n", "")
    assert ruleset.read_workflow(_workflow(tmp_path, "ss-x.yml", text)) == (["thing"], "")


def test_every_job_of_a_workflow_is_a_check(tmp_path):
    text = CHECK + "  other:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo\n"
    assert ruleset.read_workflow(_workflow(tmp_path, "ss-x.yml", text))[0] == ["Check the Thing", "other"]


@pytest.mark.parametrize("name_line, expected", [
    ("    name: 'Quoted: with a colon'\n", "Quoted: with a colon"),
    ('    name: "Hash # inside quotes"\n', "Hash # inside quotes"),
    ("    name: Trailing comment   # not part of it\n", "Trailing comment"),
])
def test_a_job_name_is_read_as_yaml_would(tmp_path, name_line, expected):
    text = CHECK.replace("    name: Check the Thing\n", name_line)
    assert ruleset.read_workflow(_workflow(tmp_path, "ss-x.yml", text))[0] == [expected]


@pytest.mark.parametrize("on_block", [
    "on: pull_request\n",
    "on: [push, pull_request]\n",
    "on:\n  - push\n  - pull_request\n",
    '"on":\n  pull_request:\n',
    "on:\n  pull_request_target:\n    types: [opened]\n",
    "on:\n  # a comment first\n  pull_request:\n",
])
def test_every_spelling_of_a_pull_request_trigger_counts(tmp_path, on_block):
    text = CHECK.replace("on:\n  pull_request:\n    branches: [main]\n  push:\n    branches: [main]\n", on_block)
    assert ruleset.read_workflow(_workflow(tmp_path, "ss-x.yml", text)) == (["Check the Thing"], "")


@pytest.mark.parametrize("on_block", [
    "on:\n  push:\n    branches: [main]\n  schedule:\n    - cron: '3 4 * * *'\n",
    "on: workflow_dispatch\n",
    "on:\n  workflow_run:\n    workflows: ['pull_request']\n",
])
def test_a_workflow_no_pull_request_starts_is_passed_over_in_silence(tmp_path, on_block):
    text = CHECK.replace("on:\n  pull_request:\n    branches: [main]\n  push:\n    branches: [main]\n", on_block)
    assert ruleset.read_workflow(_workflow(tmp_path, "ss-x.yml", text)) == ([], "")


@pytest.mark.parametrize("filter_key", ["paths", "paths-ignore"])
def test_a_path_filter_on_the_pull_request_trigger_rules_the_workflow_out(tmp_path, filter_key):
    """GitHub leaves a required check pending for ever on a pull request
    the filter did not match."""
    text = CHECK.replace("    branches: [main]\n  push:", f"    {filter_key}:\n      - 'docs/**'\n  push:")
    contexts, reason = ruleset.read_workflow(_workflow(tmp_path, "ss-x.yml", text))
    assert contexts == [] and "`paths:` filter" in reason


def test_a_path_filter_on_push_alone_does_not(tmp_path):
    text = CHECK.replace("  push:\n    branches: [main]\n", "  push:\n    branches: [main]\n    paths:\n      - 'docs/**'\n")
    assert ruleset.read_workflow(_workflow(tmp_path, "ss-x.yml", text)) == (["Check the Thing"], "")


@pytest.mark.parametrize("change, said", [
    (("    name: Check the Thing\n", "    name: Check ${{ matrix.os }}\n"), "computed name"),
    (("    runs-on: ubuntu-latest\n", "    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        os: [a, b]\n"), "matrix"),
    (("    runs-on: ubuntu-latest\n", "    uses: ./.github/workflows/reusable.yml\n"), "reusable workflow"),
])
def test_a_job_whose_shown_name_is_not_the_one_in_the_file_rules_the_workflow_out(tmp_path, change, said):
    contexts, reason = ruleset.read_workflow(_workflow(tmp_path, "ss-x.yml", CHECK.replace(*change)))
    assert contexts == [] and said in reason and "`thing`" in reason


# ── the plan ─────────────────────────────────────────────────────


def test_the_plan_lists_each_check_once_in_workflow_order(repo):
    _workflow(repo, "ss-b-check.yml", CHECK.replace("Check the Thing", "Second"))
    _workflow(repo, "ss-c-again.yml", CHECK)
    _workflow(repo, "my-own.yml", CHECK.replace("Check the Thing", "Not slopstopper's"))
    found = ruleset.plan(repo)
    assert found["required"] == [
        {"context": "Check the Thing", "workflow": "ss-a-check.yml"},
        {"context": "Second", "workflow": "ss-b-check.yml"},
    ]
    assert found["left_out"] == []


def test_a_workflow_the_config_switches_off_is_left_out_and_named(repo, write_config):
    """This repository keeps every workflow file and switches the API ones
    off by profile: GitHub never runs them, so they must not be required."""
    _workflow(repo, "ss-b-check.yml", CHECK.replace("Check the Thing", "Second"))
    write_config("workflows:\n  disabled: [ss-b-check.yml]\n")
    found = ruleset.plan(repo)
    assert [row["context"] for row in found["required"]] == ["Check the Thing"]
    assert found["left_out"] == [
        {"workflow": "ss-b-check.yml", "reason": "the repo's profile or `workflows.disabled` switches it off"},
    ]


# ── the document ─────────────────────────────────────────────────


def test_a_new_ruleset_is_the_body_github_takes(repo):
    built = ruleset.build(repo)
    assert built["exists"] is False and built["changed"] is True
    assert built["ruleset"] == {
        "name": "slopstopper",
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": [{
            "type": "required_status_checks",
            "parameters": {
                "strict_required_status_checks_policy": False,
                "required_status_checks": [{"context": "Check the Thing", "integration_id": 15368}],
            },
        }],
    }
    assert set(built["ruleset"]) == set(ruleset.WRITABLE_FIELDS)


def test_a_regenerate_replaces_the_list_and_keeps_everything_else(repo):
    """The adopter owns the bypass, the enforcement, the strict switch and
    any other rule; slopstopper owns the list."""
    theirs = {
        "name": "main protection",
        "target": "branch",
        "enforcement": "disabled",
        "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
        "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        "rules": [
            {"type": "deletion"},
            {"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": True,
                "do_not_enforce_on_create": True,
                "required_status_checks": [{"context": "Gone", "integration_id": 15368}],
            }},
        ],
    }
    path = repo / ruleset.RULESET_PATH
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(theirs))
    built = ruleset.build(repo)
    expected = json.loads(json.dumps(theirs))
    expected["rules"][1]["parameters"]["required_status_checks"] = [{"context": "Check the Thing", "integration_id": 15368}]
    assert built["ruleset"] == expected
    assert (built["added"], built["removed"]) == (["Check the Thing"], ["Gone"])


def test_a_file_that_accepts_any_source_keeps_doing_so(repo):
    assert ruleset.command(source="any") == 0
    assert ruleset.contexts_of(ruleset.read_file(repo / ruleset.RULESET_PATH)) == ["Check the Thing"]
    assert ruleset.pins_source(ruleset.read_file(repo / ruleset.RULESET_PATH)) is False
    _workflow(repo, "ss-b-check.yml", CHECK.replace("Check the Thing", "Second"))
    assert ruleset.command() == 0
    rule = ruleset.read_file(repo / ruleset.RULESET_PATH)["rules"][0]
    assert rule["parameters"]["required_status_checks"] == [{"context": "Check the Thing"}, {"context": "Second"}]
    assert ruleset.command(source="actions") == 0
    assert ruleset.pins_source(ruleset.read_file(repo / ruleset.RULESET_PATH)) is True


def test_a_file_that_is_not_a_ruleset_is_an_error_not_an_overwrite(repo, capsys):
    path = repo / ruleset.RULESET_PATH
    path.parent.mkdir(parents=True)
    path.write_text("{ not json")
    assert ruleset.command() == 2
    assert "is not readable JSON" in capsys.readouterr().out
    assert path.read_text() == "{ not json"


# ── the command's verdicts ───────────────────────────────────────


def test_write_then_check_then_drift(repo, capsys):
    assert ruleset.command(check=True) == 2
    assert "does not exist" in capsys.readouterr().out
    assert ruleset.command() == 0
    out = capsys.readouterr().out
    assert "Wrote .github/rulesets/slopstopper.json" in out and "Nothing on GitHub has changed" in out
    assert ruleset.command(check=True) == 0
    assert ruleset.command() == 0
    assert "already matches" in capsys.readouterr().out

    (repo / ".github/workflows/ss-a-check.yml").unlink()
    _workflow(repo, "ss-b-check.yml", CHECK.replace("Check the Thing", "Second"))
    before = (repo / ruleset.RULESET_PATH).read_text()
    assert ruleset.command(check=True) == 1
    out = capsys.readouterr().out
    assert "out of date" in out and "+ Second" in out and "- Check the Thing" in out
    assert (repo / ruleset.RULESET_PATH).read_text() == before, "--check must not write"


def test_nothing_to_require_is_exit_2_and_writes_no_file(isolated_cwd, capsys):
    _workflow(isolated_cwd, "ss-nightly.yml", CHECK.replace("  pull_request:\n    branches: [main]\n", ""))
    assert ruleset.command() == 2
    assert "nothing to require" in capsys.readouterr().out
    assert not (isolated_cwd / ruleset.RULESET_PATH).exists()


@pytest.mark.parametrize("flags, code", [(["--check"], 2), ([], 0), (["--check"], 0)])
def test_json_is_the_only_thing_on_stdout(repo, flags, code):
    if code == 0 and flags:
        subprocess.run([sys.executable, "-m", "slopstopper", "ruleset"], cwd=repo, check=True, capture_output=True)
    result = subprocess.run(
        [sys.executable, "-m", "slopstopper", "ruleset", "--json", *flags], cwd=repo, capture_output=True, text=True,
    )
    data = json.loads(result.stdout)
    assert result.returncode == code
    assert data["required"] == [{"context": "Check the Thing", "workflow": "ss-a-check.yml"}]
    assert data["exists"] is (code == 0 and bool(flags))
    assert data["written"] is (not flags)


def test_check_and_apply_cannot_be_combined(repo):
    result = subprocess.run(
        [sys.executable, "-m", "slopstopper", "ruleset", "--check", "--apply"], cwd=repo, capture_output=True, text=True,
    )
    assert result.returncode == 2 and "not allowed with" in result.stderr


# ── applying it ──────────────────────────────────────────────────


class FakeGitHub:
    """Stands in for `gh api`: holds the repo's rulesets and records calls."""

    def __init__(self, rulesets: list[dict] | None = None, refuse: str | None = None):
        self.rulesets = rulesets or []
        self.refuse = refuse
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, *args: str, payload: dict | None = None):
        method = args[1] if args[0] == "-X" else "GET"
        path = args[-1]
        self.calls.append((method, path, payload))
        if self.refuse and method != "GET":
            return subprocess.CompletedProcess(args, 1, "", f"gh: {self.refuse}")
        if method == "GET" and path.endswith("includes_parents=false"):
            listing = [{"id": r["id"], "name": r["name"], "source_type": "Repository"} for r in self.rulesets]
            return subprocess.CompletedProcess(args, 0, json.dumps(listing), "")
        if method == "GET":
            wanted = int(path.rsplit("/", 1)[1])
            return subprocess.CompletedProcess(args, 0, json.dumps(next(r for r in self.rulesets if r["id"] == wanted)), "")
        return subprocess.CompletedProcess(args, 0, "{}", "")


@pytest.fixture
def github(monkeypatch):
    def install(fake: FakeGitHub) -> FakeGitHub:
        monkeypatch.setattr(ruleset, "_gh_api", fake)
        monkeypatch.setattr(ruleset.shutil, "which", lambda _name: "/usr/bin/gh")
        monkeypatch.setattr(workflow_state, "disabled_ss_workflows", lambda: [])
        return fake
    return install


def test_apply_creates_the_ruleset_when_the_repo_has_none(repo, github, capsys):
    fake = github(FakeGitHub([{"id": 7, "name": "someone else's", "rules": []}]))
    assert ruleset.command(apply_it=True) == 0
    assert "created on GitHub" in capsys.readouterr().out
    method, path, payload = fake.calls[-1]
    assert (method, path) == ("POST", "repos/{owner}/{repo}/rulesets")
    assert payload == ruleset.read_file(repo / ruleset.RULESET_PATH)


def test_apply_sends_an_exported_file_without_its_read_only_fields(repo, github):
    """A file exported from GitHub carries id, source and links, which the
    create endpoint does not take."""
    path = repo / ruleset.RULESET_PATH
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({**ruleset.new_ruleset(), "id": 99, "source_type": "Repository", "source": "o/r"}))
    fake = github(FakeGitHub())
    assert ruleset.command(apply_it=True) == 0
    assert set(fake.calls[-1][2]) == set(ruleset.WRITABLE_FIELDS)


def test_apply_on_an_existing_ruleset_sends_only_the_rules_with_the_list_replaced(repo, github, capsys):
    """A bypass, a changed enforcement or another rule set in GitHub's
    settings is not in the file. Sending the file would wipe them."""
    live = {
        "id": 42, "name": "slopstopper", "enforcement": "disabled",
        "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
        "rules": [
            {"type": "non_fast_forward"},
            {"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": True,
                "required_status_checks": [{"context": "Gone", "integration_id": 15368}],
            }},
        ],
    }
    fake = github(FakeGitHub([live]))
    assert ruleset.command(apply_it=True) == 0
    assert "updated on GitHub" in capsys.readouterr().out
    method, path, payload = fake.calls[-1]
    assert (method, path) == ("PUT", "repos/{owner}/{repo}/rulesets/42")
    assert payload == {"rules": [
        {"type": "non_fast_forward"},
        {"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": True,
            "required_status_checks": [{"context": "Check the Thing", "integration_id": 15368}],
        }},
    ]}


def test_a_refusal_from_github_is_exit_2_with_the_way_round_it(repo, github, capsys):
    github(FakeGitHub(refuse="Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)"))
    assert ruleset.command(apply_it=True) == 2
    out = capsys.readouterr().out
    assert "GitHub would not create the ruleset: gh: Upgrade to GitHub Pro" in out
    assert "admin rights" in out and "import .github/rulesets/slopstopper.json" in out
    assert (repo / ruleset.RULESET_PATH).is_file(), "the file is still written: importing it is the way round"


def test_apply_refuses_while_a_required_workflow_is_switched_off_on_github(repo, github, monkeypatch, capsys):
    """GitHub disables scheduled workflows after 60 quiet days. Such a
    workflow runs on no trigger, so its check would never report."""
    fake = github(FakeGitHub())
    monkeypatch.setattr(workflow_state, "disabled_ss_workflows", lambda: [
        {"id": 11, "name": "Thing", "path": ".github/workflows/ss-a-check.yml", "state": "disabled_inactivity"},
        {"id": 12, "name": "Other", "path": ".github/workflows/ss-not-required.yml", "state": "disabled_manually"},
    ])
    assert ruleset.command(apply_it=True) == 2
    out = capsys.readouterr().out
    assert "ss-a-check.yml (gh workflow enable 11)" in out and "ss-not-required.yml" not in out
    assert fake.calls == []


def test_apply_without_gh_points_at_the_import(repo, monkeypatch, capsys):
    monkeypatch.setattr(ruleset.shutil, "which", lambda _name: None)
    assert ruleset.command(apply_it=True) == 2
    assert "`gh` is not installed" in capsys.readouterr().out


def test_apply_drives_the_real_gh_command_line(repo, tmp_path_factory):
    """End to end through a `gh` stub on PATH, never the real one: the list
    call, then one POST whose body arrives on stdin."""
    box = tmp_path_factory.mktemp("gh")
    stub = box / "gh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        f"echo \"$*\" >> '{box}/calls.log'\n"
        "case \"$1 $2\" in\n"
        "  'workflow list') echo '[]'; exit 0 ;;\n"
        f"  'api -X') cat > '{box}/body.json'; echo '{{}}'; exit 0 ;;\n"
        "  api\\ repos*) echo '[]'; exit 0 ;;\n"
        "esac\n"
        "exit 1\n"
    )
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{box}{os.pathsep}{os.environ['PATH']}"}
    result = subprocess.run(
        [sys.executable, "-m", "slopstopper", "ruleset", "--apply", "--json"],
        cwd=repo, capture_output=True, text=True, env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["applied"] == "created"
    calls = (box / "calls.log").read_text().splitlines()
    assert calls[-2:] == [
        "api repos/{owner}/{repo}/rulesets?per_page=100&includes_parents=false",
        "api -X POST repos/{owner}/{repo}/rulesets --input -",
    ]
    assert json.loads((box / "body.json").read_text()) == ruleset.read_file(repo / ruleset.RULESET_PATH)


# ── a refresh keeps an existing file in step ─────────────────────


def test_refresh_existing_never_creates_the_file(repo):
    assert ruleset.refresh_existing(repo) == "absent"
    assert not (repo / ruleset.RULESET_PATH).exists()


def test_refresh_existing_rewrites_a_stale_file_and_leaves_a_current_one(repo):
    assert ruleset.command() == 0
    assert ruleset.refresh_existing(repo) == "current"
    _workflow(repo, "ss-b-check.yml", CHECK.replace("Check the Thing", "Second"))
    assert ruleset.refresh_existing(repo) == "updated"
    assert ruleset.contexts_of(ruleset.read_file(repo / ruleset.RULESET_PATH)) == ["Check the Thing", "Second"]


def test_refresh_existing_reports_a_file_it_cannot_read(repo):
    path = repo / ruleset.RULESET_PATH
    path.parent.mkdir(parents=True)
    path.write_text("[]")
    assert ruleset.refresh_existing(repo).startswith("failed: ")


# ── the suite this repository ships ──────────────────────────────


def test_every_shipped_check_can_be_required():
    """A `paths:` filter, a matrix or a computed job name on a shipped
    workflow would silently drop its check from every adopter's ruleset."""
    found = ruleset.plan(REPO_ROOT, disabled=set())
    assert found["left_out"] == []
    assert len(found["required"]) >= 20


def test_this_repositorys_own_ruleset_file_is_current(monkeypatch):
    """A renamed job or a new workflow changes what adopters must require.
    The committed file makes that a visible diff: run `slopstopper ruleset`."""
    monkeypatch.chdir(REPO_ROOT)
    config.reload()
    try:
        built = ruleset.build(REPO_ROOT)
    finally:
        config.reload()
    assert built["exists"], "run `slopstopper ruleset` at the repo root"
    assert not built["changed"], f"stale: +{built['added']} -{built['removed']}. Run `slopstopper ruleset`."
