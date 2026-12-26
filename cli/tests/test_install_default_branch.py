"""The installer writes a repo's default branch into the workflows it copies.

The shipped workflows name `main`: they run on pushes to it and raise
their issues for failures on it. `on.push.branches` takes no expression,
so the name cannot be read at run time. On a `master` or `develop` repo
no push check ever started and no issue was ever raised, with nothing to
say why. So the installer rewrites the name, and these tests keep every
form a workflow uses to name the branch covered by that rewrite.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from slopstopper import installer, suite

REPO_ROOT = Path(__file__).resolve().parents[2]

# `main` in a line of workflow code that is not the branch:
NOT_THE_BRANCH = (
    re.compile(r"^- name: "),              # a step's display name
    re.compile(r"EVENT=|DISPATCH_MODE:-"),  # the page-discovery event, also called main
    re.compile(r"generic main"),            # an apt repository's component
)


def _target(tmp_path: Path) -> Path:
    workflows = tmp_path / suite.WORKFLOWS_DIR
    workflows.mkdir(parents=True)
    for name in suite.GENERIC_WORKFLOWS:
        src = REPO_ROOT / suite.WORKFLOWS_DIR / name
        if src.is_file():
            shutil.copyfile(src, workflows / name)
    return tmp_path


def _code_lines(path: Path) -> list[tuple[int, str]]:
    """Each line's code, without YAML or JavaScript comments."""
    out = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        code = line.split(" #")[0].strip()
        if code and not code.startswith(("#", "//")):
            out.append((number, code))
    return out


def test_no_workflow_still_names_main_after_the_rewrite(tmp_path):
    target = _target(tmp_path)
    assert installer.rewrite_default_branch(target, "trunk") > 20
    left = []
    # The doc updater's lock file is generated, and names no branch.
    for path in sorted((target / suite.WORKFLOWS_DIR).glob("ss-*.yml")):
        if path.name.endswith(".lock.yml"):
            continue
        for number, code in _code_lines(path):
            if re.search(r"\bmain\b", code) and not any(p.search(code) for p in NOT_THE_BRANCH):
                left.append(f"{path.name}:{number}: {code}")
    assert not left, (
        "These lines name the default branch in a form `installer._BRANCH_FORMS` does not rewrite, "
        "so on a repo whose default branch is not `main` they never match:\n" + "\n".join(left)
    )


def test_each_form_is_rewritten(tmp_path):
    target = _target(tmp_path)
    installer.rewrite_default_branch(target, "release/1.x")
    workflows = target / suite.WORKFLOWS_DIR
    sast = (workflows / "ss-security-sast-check.yml").read_text()
    assert "branches: [ release/1.x ]" in sast
    assert "github.ref == 'refs/heads/release/1.x'" in sast
    assert "    branches:\n      - release/1.x\n" in (workflows / "ss-hygiene-docs-size-check.yml").read_text()
    assert "github.base_ref || 'release/1.x'" in (workflows / "ss-reliability-seo-check.yml").read_text()
    tracker = (workflows / "ss-workflow-failure-issue.yml").read_text()
    assert "github.event.workflow_run.head_branch == 'release/1.x'" in tracker
    assert "const branch = 'release/1.x';" in tracker


def test_the_rewrite_is_the_same_on_a_second_run(tmp_path):
    target = _target(tmp_path)
    installer.rewrite_default_branch(target, "master")
    first = {p.name: p.read_text() for p in (target / suite.WORKFLOWS_DIR).glob("ss-*.yml")}
    assert installer.rewrite_default_branch(target, "master") == 0
    assert first == {p.name: p.read_text() for p in (target / suite.WORKFLOWS_DIR).glob("ss-*.yml")}


# ── reading the branch, and what the installer does with it ───────


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=cwd, check=True, capture_output=True)


def _repo(tmp_path: Path, branch: str, origin_head: str | None) -> Path:
    target = _target(tmp_path)
    _git(target, "init", "-q", "-b", branch)
    _git(target, "add", "-A")
    _git(target, "commit", "-qm", "first")
    if origin_head:
        _git(target, "update-ref", f"refs/remotes/origin/{origin_head}", "HEAD")
        _git(target, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{origin_head}")
    return target


def test_the_default_branch_is_read_from_what_the_clone_recorded(tmp_path):
    assert installer.default_branch(_repo(tmp_path, "feature", "master")) == "master"


def test_a_master_repo_gets_workflows_that_run_on_master(tmp_path, capsys):
    target = _repo(tmp_path, "master", "master")
    installer.apply_default_branch(target)
    sast = (target / suite.WORKFLOWS_DIR / "ss-security-sast-check.yml").read_text()
    assert "branches: [ master ]" in sast and "branches: [ main ]" not in sast
    assert "Default branch is `master`" in capsys.readouterr().out


def test_a_main_repo_is_left_exactly_as_shipped(tmp_path, capsys):
    target = _repo(tmp_path, "main", "main")
    before = {p.name: p.read_text() for p in (target / suite.WORKFLOWS_DIR).glob("ss-*.yml")}
    installer.apply_default_branch(target)
    assert before == {p.name: p.read_text() for p in (target / suite.WORKFLOWS_DIR).glob("ss-*.yml")}
    assert capsys.readouterr().out == ""


def test_an_unreadable_default_branch_with_no_main_is_warned_about(tmp_path, capsys):
    """No remote to ask, and the only branch is `develop`: say that the
    workflows assume `main`, where the installer used to say nothing."""
    target = _repo(tmp_path, "develop", None)
    installer.apply_default_branch(target)
    printed = capsys.readouterr()
    assert "Could not read this repo's default branch" in printed.out + printed.err
    assert "branches: [ main ]" in (target / suite.WORKFLOWS_DIR / "ss-security-sast-check.yml").read_text()


def test_a_fresh_repo_on_main_with_no_remote_says_nothing(tmp_path, capsys):
    installer.apply_default_branch(_repo(tmp_path, "main", None))
    printed = capsys.readouterr()
    assert "default branch" not in (printed.out + printed.err).lower()


@pytest.mark.parametrize("name", ["bad branch", "x'y", "${{ evil }}"])
def test_a_branch_name_that_could_break_a_workflow_is_not_written(tmp_path, capsys, monkeypatch, name):
    target = _target(tmp_path)
    monkeypatch.setattr(installer, "default_branch", lambda target: name)
    installer.apply_default_branch(target)
    printed = capsys.readouterr()
    assert "will not write into a workflow" in printed.out + printed.err
    assert "branches: [ main ]" in (target / suite.WORKFLOWS_DIR / "ss-security-sast-check.yml").read_text()
