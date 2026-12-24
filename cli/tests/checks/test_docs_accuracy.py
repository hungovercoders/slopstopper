"""Tests for the hygiene:docs-accuracy check."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from slopstopper.checks import docs_accuracy


def _write(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)


def test_get_taskfile_tasks_reads_both_files(isolated_cwd):
    _write(Path("Taskfile.yml"), "version: '3'\ntasks:\n  build:\n    cmds: []\n")
    _write(
        Path("Taskfile.ss.yml"),
        "version: '3'\ntasks:\n  hygiene:lint:\n    cmds: []\n  security:sast:\n    cmds: []\n",
    )
    tasks = docs_accuracy._get_taskfile_tasks()
    assert "build" in tasks
    assert "ss:hygiene:lint" in tasks
    assert "ss:security:sast" in tasks


def test_get_workflow_files_lists_files_only(isolated_cwd):
    wf = isolated_cwd / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ss-x.yml").write_text("name: x")
    (wf / "ss-y.lock.yml").write_text("name: y")
    (wf / "subdir").mkdir()
    assert docs_accuracy._get_workflow_files() == {"ss-x.yml", "ss-y.lock.yml"}


def test_check_broken_links_flags_missing_target(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "See [here](missing.md)\n")
    issues = docs_accuracy._check_broken_links(md)
    assert len(issues) == 1
    assert issues[0]["type"] == "broken_link"
    assert "missing.md" in issues[0]["message"]


def test_check_broken_links_skips_external_and_anchors(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    _write(
        md,
        "[ext](https://example.com)\n[m](mailto:a@b)\n[a](#anchor)\n[q](file.md?x=1)\n",
    )
    # file.md doesn't exist; but http/mailto/anchor are all skipped, and the
    # query-string strip means file.md gets checked → it should fail.
    issues = docs_accuracy._check_broken_links(md)
    assert all(i["type"] == "broken_link" for i in issues)
    assert any("file.md" in i["message"] for i in issues)
    assert not any("https://" in i["message"] for i in issues)


def test_check_broken_links_skips_github_web_paths(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "[file an issue](../../issues/new)\n[PR](../../pulls/1)\n")
    assert docs_accuracy._check_broken_links(md) == []


def test_check_broken_links_resolves_relative(isolated_cwd):
    docs = isolated_cwd / "docs"
    _write(docs / "x.md", "[t](other.md)\n")
    (docs / "other.md").write_text("hi\n")
    assert docs_accuracy._check_broken_links(docs / "x.md") == []


def test_check_task_references_flags_unknown(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    # Regex requires whitespace (or BOL) before "task". Backtick adjacency
    # is deliberately not matched to avoid false-positives on inline code.
    _write(md, "Run task ss:nonexistent:check to verify.\n")
    issues = docs_accuracy._check_task_references(md, {"ss:hygiene:lint"})
    assert len(issues) == 1
    assert issues[0]["type"] == "stale_task_ref"
    assert "ss:nonexistent:check" in issues[0]["message"]


def test_check_task_references_ignores_unnamespaced(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "this is task runner adjacent prose\n")
    assert docs_accuracy._check_task_references(md, set()) == []


def test_check_workflow_references_flags_missing(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "See .github/workflows/nope.yml for details.\n")
    issues = docs_accuracy._check_workflow_references(md, {"present.yml"})
    assert len(issues) == 1
    assert issues[0]["type"] == "stale_workflow_ref"


def test_check_workflow_references_passes_existing(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "See .github/workflows/ok.yml for details.\n")
    assert docs_accuracy._check_workflow_references(md, {"ok.yml"}) == []


def test_ref_is_placeholder_or_external_flags_examples():
    assert docs_accuracy._ref_is_placeholder_or_external("https://x.com", ".com") is True
    assert docs_accuracy._ref_is_placeholder_or_external("example.py", ".py") is True
    assert docs_accuracy._ref_is_placeholder_or_external("your-repo.yml", ".yml") is True
    assert docs_accuracy._ref_is_placeholder_or_external("setup.bin", ".bin") is True
    # Bare yml is treated as tutorial prose, not a real reference.
    assert docs_accuracy._ref_is_placeholder_or_external("config.yml", ".yml") is True


def test_ref_is_placeholder_or_external_lets_real_paths_through():
    assert docs_accuracy._ref_is_placeholder_or_external("docs/x.md", ".md") is False
    assert docs_accuracy._ref_is_placeholder_or_external("path/to/.yml", ".yml") is False


def test_check_source_file_references_flags_missing(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "The script `.ss/scripts/missing.py` does X.\n")
    issues = docs_accuracy._check_source_file_references(md)
    assert len(issues) == 1
    assert issues[0]["type"] == "stale_file_ref"


def _tracked(*paths: str) -> None:
    for rel in paths:
        _write(Path(rel), "x\n")


def test_a_bare_name_resolves_to_a_file_anywhere_in_the_repo(git_repo):
    _tracked("internal/monsters/packs/ghoul/pack.json")
    md = git_repo / "docs" / "x.md"
    _write(md, "Each pack has a `pack.json` next to its art.\n")
    assert docs_accuracy._check_source_file_references(md) == []


def test_a_partial_path_resolves_by_suffix(git_repo):
    _tracked("docs/demos/render.sh")
    md = git_repo / "docs" / "guide" / "x.md"
    _write(md, "Run `demos/render.sh` to rebuild the GIFs.\n")
    assert docs_accuracy._check_source_file_references(md) == []


def test_a_name_no_file_has_is_still_flagged(git_repo):
    _tracked("internal/monsters/packs/ghoul/pack.json")
    md = git_repo / "docs" / "x.md"
    _write(md, "Each pack has a `manifest.json` and `packs/ghoul/art.json`.\n")
    issues = docs_accuracy._check_source_file_references(md)
    assert sorted(i["message"].split("`")[1] for i in issues) == ["manifest.json", "packs/ghoul/art.json"]


def test_a_gitignored_file_does_not_count(git_repo):
    _tracked(".gitignore", "dist/bundle.json")
    Path(".gitignore").write_text("dist/\n")
    md = git_repo / "docs" / "x.md"
    _write(md, "Ships `bundle.json`.\n")
    assert len(docs_accuracy._check_source_file_references(md)) == 1


def test_a_ref_matching_ignore_refs_is_not_flagged(git_repo, write_config):
    write_config("hygiene:\n  docs_accuracy:\n    ignore_refs: ['.apic/*', 'THIRD_PARTY_NOTICES.md']\n")
    md = git_repo / "docs" / "x.md"
    # No "generated", "example" or similar nearby: those words are the
    # suggestion-context heuristic, and this test is about the knob alone.
    _write(md, "Captures go to `.apic/session.json` and the licences to `THIRD_PARTY_NOTICES.md`; `missing.json` is nowhere.\n")
    issues = docs_accuracy._check_source_file_references(md)
    assert [i["message"].split("`")[1] for i in issues] == ["missing.json"]


def test_check_source_file_references_suppresses_via_suggestion_context(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "For example, `something.py` could be created.\n")
    assert docs_accuracy._check_source_file_references(md) == []


def test_build_md_report_clean():
    md = docs_accuracy._build_md_report(
        {"issues": [], "issue_count": 0, "clean": True}, "2026-06-12 00:00:00 UTC"
    )
    assert "✅" in md
    assert "No issues found" in md


def test_build_md_report_with_issues_groups_by_type():
    data = {
        "issues": [
            {"type": "broken_link", "file": "docs/a.md", "line": 5, "message": "X"},
            {"type": "stale_task_ref", "file": "docs/b.md", "line": 10, "message": "Y"},
        ],
        "issue_count": 2,
        "clean": False,
    }
    md = docs_accuracy._build_md_report(data, "2026-06-12 00:00:00 UTC")
    assert "Found **2** accuracy issue(s)" in md
    assert "### Broken Internal Links" in md
    assert "### Stale Taskfile References" in md
    assert "docs/a.md" in md and "(line 5)" in md


def test_run_clean_returns_zero(isolated_cwd):
    _write(Path("docs/index.md"), "# docs\n")
    rc = docs_accuracy.run()
    assert rc == 0
    assert docs_accuracy.REPORT_JSON.exists()
    assert docs_accuracy.REPORT_MD.exists()
    data = json.loads(docs_accuracy.REPORT_JSON.read_text())
    assert data["clean"] is True
    assert data["issue_count"] == 0


def test_run_returns_two_when_docs_missing(isolated_cwd, capsys):
    rc = docs_accuracy.run()
    assert rc == 2
    assert "docs/ directory not found" in capsys.readouterr().out


def test_run_flags_broken_link(isolated_cwd):
    _write(Path("docs/x.md"), "See [gone](does-not-exist.md)\n")
    rc = docs_accuracy.run()
    assert rc == 1
    data = json.loads(docs_accuracy.REPORT_JSON.read_text())
    assert data["clean"] is False
    assert any(i["type"] == "broken_link" for i in data["issues"])


def test_excluded_docs_are_not_scanned_and_are_listed(write_config):
    write_config("hygiene:\n  docs:\n    exclude: [docs/course/**]\n")
    _write(Path("docs/index.md"), "# docs\n")
    _write(Path("docs/course/lesson.md"), "Create [main.go](cmd/main.go) in your tree.\n")
    assert docs_accuracy.run() == 0
    data = json.loads(docs_accuracy.REPORT_JSON.read_text())
    assert data["excluded"] == ["docs/course/lesson.md"]
    assert "`docs/course/lesson.md`" in docs_accuracy.REPORT_MD.read_text()


def test_extra_paths_do_not_pull_excluded_docs_back_in(write_config):
    write_config(
        "hygiene:\n  docs:\n    exclude: [docs/course/**]\n"
        "  docs_accuracy:\n    extra_paths: [docs/**/*.md]\n"
    )
    _write(Path("docs/index.md"), "# docs\n")
    _write(Path("docs/course/lesson.md"), "Run `task ss:nope`.\n")
    assert docs_accuracy._collect_extra_targets() == []
    assert docs_accuracy.run() == 0
    data = json.loads(docs_accuracy.REPORT_JSON.read_text())
    assert data["excluded"] == ["docs/course/lesson.md"]


def test_an_excluded_extra_path_outside_docs_is_listed_too(write_config, capsys):
    write_config(
        "hygiene:\n  docs:\n    exclude: [docs/archive/**, course/**]\n"
        "  docs_accuracy:\n    extra_paths: [course/*.md]\n"
    )
    _write(Path("docs/index.md"), "# docs\n")
    _write(Path("course/lesson.md"), "Run `task ss:nope`.\n")
    assert docs_accuracy.run() == 0
    data = json.loads(docs_accuracy.REPORT_JSON.read_text())
    assert data["excluded"] == ["course/lesson.md"]
    assert "1 doc(s) excluded by hygiene.docs.exclude" in capsys.readouterr().out


# ── extra_paths: files outside docs/ ─────────────────────────────
#
# Every piece of site/skill drift the repo review found lived in a file
# the docs/-only scan never read. `hygiene.docs_accuracy.extra_paths`
# brings those files into scope; HTML files get a repo-link check.


def test_collect_extra_targets_is_empty_by_default(isolated_cwd):
    assert docs_accuracy._collect_extra_targets() == []


def test_collect_extra_targets_expands_globs_and_dedupes(write_config):
    _write(Path("app/a.html"), "")
    _write(Path("app/b.html"), "")
    _write(Path(".claude/skills/x/SKILL.md"), "")
    write_config(
        "hygiene:\n  docs_accuracy:\n    extra_paths: [app/*.html, app/a.html, .claude/skills/**/*.md]\n"
    )
    assert docs_accuracy._collect_extra_targets() == [
        Path("app/a.html"),
        Path("app/b.html"),
        Path(".claude/skills/x/SKILL.md"),
    ]


def test_check_repo_links_flags_a_missing_path(isolated_cwd):
    html = Path("app/tools.html")
    _write(html, '<a href="https://github.com/acme/site/blob/main/scripts/gone.py">x</a>\n')
    issues = docs_accuracy._check_repo_links(html, "acme", "site")
    assert len(issues) == 1
    assert issues[0]["type"] == "broken_repo_link"
    assert "scripts/gone.py" in issues[0]["message"]


def test_check_repo_links_accepts_existing_paths_and_strips_fragments(isolated_cwd):
    _write(Path("docs/x/README.md"), "# x\n")
    html = Path("app/tools.html")
    _write(
        html,
        '<a href="https://github.com/acme/site/blob/main/docs/x/README.md#section">a</a>\n'
        '<a href="https://github.com/acme/site/tree/main/docs/x/">b</a>\n'
        '<a href="https://github.com/acme/site/blob/v1.2/docs/x/README.md?plain=1">c</a>\n',
    )
    assert docs_accuracy._check_repo_links(html, "acme", "site") == []


def test_check_repo_links_ignores_other_repositories(isolated_cwd):
    html = Path("app/tools.html")
    _write(html, '<a href="https://github.com/someone/else/blob/main/does/not/exist.md">x</a>\n')
    assert docs_accuracy._check_repo_links(html, "acme", "site") == []


def test_extra_markdown_gets_only_the_precise_checks(write_config, monkeypatch):
    """A skill describes an adopter's tree, so relative links and backtick
    paths in it are examples, not claims about this checkout. Only
    references that name a real target here are checked."""
    skill = Path(".claude/skills/demo/SKILL.md")
    _write(
        skill,
        "See [gone](missing.md), edit `vercel.json`, run `task ss:hygiene:nope`, "
        "read `.github/workflows/ss-gone.yml` and "
        "https://github.com/acme/site/blob/main/also/gone.py\n",
    )
    write_config("hygiene:\n  docs_accuracy:\n    extra_paths: [.claude/skills/**/*.md]\n")
    monkeypatch.setattr(docs_accuracy, "detect_owner_repo", lambda: ("acme", "site"))
    issues = docs_accuracy._collect_extra_issues(
        docs_accuracy._collect_extra_targets(), {"ss:hygiene:complexity"}, set()
    )
    assert sorted(i["type"] for i in issues) == [
        "broken_repo_link",
        "stale_task_ref",
        "stale_workflow_ref",
    ]


def test_extra_html_is_skipped_with_a_warning_when_repo_is_unknown(write_config, monkeypatch, capsys):
    _write(Path("app/x.html"), '<a href="https://github.com/a/b/blob/main/nope.md">x</a>\n')
    write_config("hygiene:\n  docs_accuracy:\n    extra_paths: [app/*.html]\n")
    monkeypatch.setattr(docs_accuracy, "detect_owner_repo", lambda: (None, None))
    issues = docs_accuracy._collect_extra_issues(docs_accuracy._collect_extra_targets(), set(), set())
    assert issues == []
    assert "were not checked" in capsys.readouterr().out


def test_run_scans_extra_paths(write_config, monkeypatch):
    _write(Path("docs/index.md"), "# map\n")
    _write(Path("app/x.html"), '<a href="https://github.com/acme/site/blob/main/nope.md">x</a>\n')
    write_config("hygiene:\n  docs_accuracy:\n    extra_paths: [app/*.html]\n")
    monkeypatch.setattr(docs_accuracy, "detect_owner_repo", lambda: ("acme", "site"))
    assert docs_accuracy.run() == 1
    assert "Broken Links Into This Repository" in docs_accuracy.REPORT_MD.read_text()


# ── task-reference boundaries ────────────────────────────────────


def test_check_task_references_sees_backticked_refs(isolated_cwd):
    """Docs write `task ss:x`; requiring whitespace before `task` exempted every one."""
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "Run `task ss:hygiene:nope` first.\n")
    issues = docs_accuracy._check_task_references(md, {"ss:hygiene:complexity"})
    assert [i["type"] for i in issues] == ["stale_task_ref"]
    assert "ss:hygiene:nope" in issues[0]["message"]


def test_check_task_references_ignores_wildcards(isolated_cwd):
    """`task ss:hygiene:*` in prose is a family, not a target."""
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "Every `task ss:hygiene:*` target and `task ss:security:*` too.\n")
    assert docs_accuracy._check_task_references(md, {"ss:hygiene:complexity"}) == []


def test_check_task_references_ignores_angle_placeholders(isolated_cwd):
    md = isolated_cwd / "docs" / "x.md"
    _write(md, "Invoke `task ss:<category>:<check>` for any check.\n")
    assert docs_accuracy._check_task_references(md, set()) == []


# ── review follow-ups: extra_paths robustness + link-shape false positives ──


def test_extra_paths_bad_patterns_warn_and_are_skipped(write_config, capsys):
    """An absolute or empty glob must never surface as a traceback."""
    _write(Path("app/x.html"), "<p>x</p>\n")
    write_config(
        "hygiene:\n  docs_accuracy:\n    extra_paths: [/abs/site/*.html, '', app/*.html]\n"
    )
    assert docs_accuracy._collect_extra_targets() == [Path("app/x.html")]
    out = capsys.readouterr().out
    assert "/abs/site/*.html" in out and "ignored" in out


def test_extra_paths_never_double_count_the_primary_scan(write_config):
    """`**/*.md` overlaps docs/ and the root entry files, which stay primary-only."""
    _write(Path("docs/hygiene/README.md"), "# h\n")
    _write(Path("README.md"), "# root\n")
    _write(Path("packages/a/README.md"), "# a\n")
    write_config("hygiene:\n  docs_accuracy:\n    extra_paths: ['**/*.md']\n")
    assert docs_accuracy._collect_extra_targets() == [Path("packages/a/README.md")]


@pytest.mark.parametrize(
    "text",
    [
        "<a href='https://github.com/acme/site/blob/main/docs/x/README.md'>a</a>",
        "<https://github.com/acme/site/blob/main/docs/x/README.md>",
        "see https://github.com/acme/site/blob/main/docs/x/README.md.",
        "`https://github.com/acme/site/blob/main/docs/x/README.md`",
        "https://github.com/Acme/Site/blob/feat/x/docs/x/README.md",
    ],
)
def test_check_repo_links_tolerates_common_link_shapes(isolated_cwd, text):
    """Quotes, autolink brackets, backticks, sentence punctuation and case
    must not turn a valid link into a `broken_repo_link`."""
    _write(Path("docs/x/README.md"), "# x\n")
    page = Path("app/tools.html")
    _write(page, text + "\n")
    assert docs_accuracy._check_repo_links(page, "acme", "site") == []


# ── review follow-ups (round 2): link resolution, task refs, extra_paths ──


def test_a_deleted_category_readme_is_not_masked_by_the_root_readme(isolated_cwd):
    """`docs/gone/README.md` must not 'resolve' because README.md exists at the root."""
    _write(Path("README.md"), "# root\n")
    page = Path("app/tools.html")
    _write(page, '<a href="https://github.com/acme/site/blob/main/docs/gone/README.md">x</a>\n')
    issues = docs_accuracy._check_repo_links(page, "acme", "site")
    assert [i["type"] for i in issues] == ["broken_repo_link"]
    assert "docs/gone/README.md" in issues[0]["message"]


def test_links_pinned_to_a_tag_are_checked_at_that_tag(isolated_cwd):
    """A permalink to a file as it existed at v1 is valid even after the file moved."""
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "-q", "-b", "main", "."], check=True)
    _write(Path("scripts/old.py"), "print(1)\n")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "v1"], check=True)
    subprocess.run([*git, "tag", "v1"], check=True)
    Path("scripts/old.py").unlink()
    page = Path("app/tools.html")
    _write(
        page,
        '<a href="https://github.com/acme/site/blob/v1/scripts/old.py">ok</a>\n'
        '<a href="https://github.com/acme/site/blob/v1/scripts/never.py">bad</a>\n'
        '<a href="https://github.com/acme/site/blob/main/scripts/old.py">moved</a>\n',
    )
    issues = docs_accuracy._check_repo_links(page, "acme", "site")
    assert sorted(i["message"].split("`")[1] for i in issues) == ["scripts/never.py", "scripts/old.py"]


def test_a_ref_this_checkout_cannot_resolve_is_not_checked(isolated_cwd):
    page = Path("app/tools.html")
    _write(page, '<a href="https://github.com/acme/site/blob/some-branch/nope.md">x</a>\n')
    assert docs_accuracy._check_repo_links(page, "acme", "site") == []


@pytest.mark.parametrize(
    "text,expected",
    [
        ("run `task ss:hygiene:<check>` for any check", []),
        ("run `task ss:hygiene:{name}`", []),
        ("run `task ss:hygiene:*`", []),
        ("(task ss:bogus:x)", ["ss:bogus:x"]),
        ('"task ss:bogus:y"', ["ss:bogus:y"]),
        ("subtask ss:bogus:z", []),
    ],
)
def test_task_ref_regex_skips_placeholders_and_accepts_any_prefix(text, expected):
    assert docs_accuracy._TASK_REF_RE.findall(text) == expected


def test_extra_paths_reject_parent_segments_and_warn_on_empty_matches(write_config, capsys):
    _write(Path("app/x.html"), "<p>x</p>\n")
    write_config(
        "hygiene:\n  docs_accuracy:\n    extra_paths: ['../elsewhere/*.md', 'site/**/*.mdx', app/*.html]\n"
    )
    assert docs_accuracy._collect_extra_targets() == [Path("app/x.html")]
    out = capsys.readouterr().out
    assert "'../elsewhere/*.md'" in out and "not a repo-relative glob" in out
    assert "'site/**/*.mdx' matched no files" in out


def test_extra_files_of_an_unscanned_type_are_reported_not_dropped(capsys):
    docs_accuracy._collect_extra_issues([Path("site/a.mdx"), Path("site/b.txt")], set(), set())
    out = capsys.readouterr().out
    assert "2 file(s) matched" in out and "only .md and .html are scanned" in out


# ── references the check used to skip ────────────────────────────


@pytest.fixture
def git_repo(isolated_cwd):
    subprocess.run(["git", "init", "-q"], cwd=isolated_cwd, check=True)
    return isolated_cwd


def _file_refs(body: str) -> list[str]:
    md = Path("docs/a.md")
    _write(md, body)
    return [i["message"].split("`")[1] for i in docs_accuracy._check_source_file_references(md)]


def test_a_stale_path_is_reported_whatever_the_next_sentence_says(git_repo):
    """"format" within 250 characters suppressed the reference, as did
    `naming` and `generat*`: a quarter of this repo's own references sat
    in such a window."""
    assert _file_refs("The report format is JSON. The entry point is `src/removed_thing.py`.\n") == ["src/removed_thing.py"]
    assert _file_refs("Reports are generated nightly.\n\nThe naming is fixed. See `src/removed_thing.py`.\n") == ["src/removed_thing.py"]


@pytest.mark.parametrize("body", [
    "For example, `something.py` could be created.\n",
    "Split it into focused files, e.g. `auth.py` and `billing.py`.\n",
    "Add them here as individual files. Examples:\n\n- `incident-response.md`, steps for an outage\n- `rollback.md`, how to roll back\n",
    "| Add a doc | Create a `NEW_TOPIC.md` beside it |\n",
])
def test_a_path_named_as_an_example_in_its_own_sentence_is_not_reported(git_repo, body):
    assert _file_refs(body) == []


def test_an_example_in_one_table_cell_does_not_excuse_the_next(git_repo):
    assert _file_refs("| e.g. a runbook | the entry point is `src/removed_thing.py` |\n") == ["src/removed_thing.py"]


@pytest.mark.parametrize("ref", ["src/removed_thing.ts", "cmd/removed.go", "src/removed.rs", "web/Removed.tsx", "app/Removed.java"])
def test_source_files_in_other_languages_are_checked(git_repo, ref):
    assert _file_refs(f"The entry point is `{ref}`.\n") == [ref]


def test_a_name_starting_with_http_is_a_file_not_a_url(git_repo):
    assert _file_refs("The client lives in `http_client_gone.py`.\n") == ["http_client_gone.py"]
    assert _file_refs("Fetch `https://example.com/setup.sh` first.\n") == []


def test_a_path_git_ignores_is_not_reported(git_repo):
    """A report or a build output is in no checkout; the doc that names it
    is not stale. Locally the file often exists, so only CI failed."""
    Path(".gitignore").write_text(".ss/reports/\ndist/\n")
    assert _file_refs("It writes `.ss/reports/seo/seo-report.md` and `dist/bundle.js`; see `src/removed.py`.\n") == ["src/removed.py"]


def _link_issues(body: str, path: str = "docs/a.md") -> list[str]:
    md = Path(path)
    _write(md, body)
    return [i["message"] for i in docs_accuracy._check_broken_links(md)]


def test_a_dead_link_into_a_monorepo_packages_directory_is_reported(isolated_cwd):
    """Any path through `packages`, `actions`, `projects`, `releases`… was
    skipped as a GitHub web page, so these links were never checked."""
    _write(Path("packages/core/README.md"), "# core\n")
    _write(Path(".github/actions/setup/action.yml"), "name: setup\n")
    assert _link_issues("[core](../packages/core/README.md) [setup](../.github/actions/setup/action.yml)\n") == []
    issues = _link_issues("[core](../packages/core/MISSING.md) [setup](../.github/actions/gone/action.yml)\n")
    assert len(issues) == 2 and "packages/core/MISSING.md" in issues[0] and "actions/gone" in issues[1]


def test_github_web_pages_written_as_relative_links_are_left_alone(isolated_cwd):
    assert _link_issues("[new issue](../../../issues/new) [runs](../../../actions) [tags](../releases)\n") == []
    assert _link_issues("[issues](../../issues) [wiki](../../wiki/Home)\n", path="README.md") == []


def test_reference_style_links_are_checked(isolated_cwd):
    _write(Path("pkgs/core/README.md"), "# core\n")
    body = "See [core][c] and [the guide][g].\n\n[c]: ../pkgs/core/MISSING.md\n[g]: ../pkgs/core/README.md \"Guide\"\n[site]: https://example.com\n"
    issues = _link_issues(body)
    assert issues == ["Broken link: [c]: ../pkgs/core/MISSING.md points to a path that does not exist"]


def _workflow_issues(body: str) -> list[str]:
    md = Path("docs/a.md")
    _write(md, body)
    _write(Path(".github/workflows/ss-security-sast-check.yml"), "name: x\n")
    _write(Path(".github/workflows/deploy.yaml"), "name: y\n")
    return [i["message"] for i in docs_accuracy._check_workflow_references(md, docs_accuracy._get_workflow_files())]


def test_a_bare_workflow_name_and_a_yaml_extension_are_checked(isolated_cwd):
    assert _workflow_issues("`ss-security-sast-check.yml` and `.github/workflows/deploy.yaml` run on every PR.\n") == []
    issues = _workflow_issues("`ss-deleted-check.yml` and `.github/workflows/deleted.yaml` run on every PR.\n")
    assert issues == [
        "Workflow reference `.github/workflows/deleted.yaml` does not exist",
        "Workflow reference `ss-deleted-check.yml` does not exist in `.github/workflows/`",
    ]


def test_a_bare_workflow_name_given_as_an_example_or_a_pattern_is_not_reported(isolated_cwd):
    assert _workflow_issues("Delete what was renamed. Examples: an `ss-old-check.yml` from an earlier release.\n") == []
    assert _workflow_issues("Every `ss-*.yml` and `ss-<check>.yml` is copied.\n") == []


def test_a_repo_with_no_workflows_does_not_judge_bare_names(isolated_cwd):
    md = Path("docs/a.md")
    _write(md, "The suite ships `ss-security-sast-check.yml`.\n")
    assert docs_accuracy._check_workflow_references(md, set()) == []


# ── files that cannot be read, and links that are not broken ─────


def test_a_file_that_is_not_utf8_is_checked_not_a_traceback(isolated_cwd):
    md = isolated_cwd / "docs" / "a.md"
    md.parent.mkdir()
    md.write_bytes(b"Caf\xe9 notes. Run `task ss:gone:task` and see [x](missing.md).\n")
    assert [i["type"] for i in docs_accuracy._check_broken_links(md)] == ["broken_link"]
    assert [i["type"] for i in docs_accuracy._check_task_references(md, set())] == ["stale_task_ref"]
    assert docs_accuracy._check_workflow_references(md, set()) == []
    assert docs_accuracy._check_source_file_references(md) == []


def test_a_dangling_symlink_under_docs_is_said_and_skipped(isolated_cwd, capsys):
    _write(Path("docs/README.md"), "# Docs\n")
    Path("docs/dangling.md").symlink_to("nowhere.md")
    assert docs_accuracy.run() == 0
    assert "docs/dangling.md is a symlink to a path that does not exist" in capsys.readouterr().out


@pytest.mark.parametrize("body", [
    '[readme](../README.md "The readme")\n',
    "[readme](../README.md 'The readme')\n",
    "[readme](/README.md)\n",
    "[my doc](my%20doc.md)\n",
    "[readme](<../README.md>)\n",
    "```markdown\n[example](not-a-real-file.md)\n```\n",
    "````markdown\n```\n[example](not-a-real-file.md)\n```\n````\n",
])
def test_links_that_resolve_are_not_reported_as_broken(isolated_cwd, body):
    _write(Path("README.md"), "# readme\n")
    _write(Path("docs/my doc.md"), "# spaced\n")
    assert _link_issues(body) == []


def test_a_dead_root_absolute_or_titled_link_is_still_reported(isolated_cwd):
    assert len(_link_issues('[gone](/GONE.md) [gone too](../GONE.md "title")\n')) == 2


def test_a_link_after_a_closed_fence_is_checked(isolated_cwd):
    assert len(_link_issues("```\ncode\n```\n\n[gone](gone.md)\n")) == 1


def test_tasks_of_an_included_taskfile_count(isolated_cwd):
    """`task docker:build` was reported as stale although Taskfile.yml
    includes docker/Taskfile.yml: only two fixed files were read."""
    _write(Path("Taskfile.yml"), (
        "version: '3'\nincludes:\n  docker: ./docker/Taskfile.yml\n  ops:\n    taskfile: ./ops\n    optional: true\n"
        "  gone: ./missing/Taskfile.yml\n\ntasks:\n  build:\n    cmds: []\n"
    ))
    _write(Path("docker/Taskfile.yml"), "version: '3'\nincludes:\n  compose: ./compose.yml\ntasks:\n  build:\n    cmds: []\n")
    _write(Path("docker/compose.yml"), "version: '3'\ntasks:\n  up:\n    cmds: []\n")
    _write(Path("ops/Taskfile.yml"), "version: '3'\ntasks:\n  deploy:\n    cmds: []\n")
    tasks = docs_accuracy._get_taskfile_tasks()
    assert {"build", "docker:build", "docker:compose:up", "ops:deploy"} <= tasks
    md = Path("docs/a.md")
    _write(md, "Run `task docker:build`, `task ops:deploy` and `task docker:gone`.\n")
    assert [i["message"] for i in docs_accuracy._check_task_references(md, tasks)] == [
        "Task reference `task docker:gone` not found in Taskfile.yml"
    ]
