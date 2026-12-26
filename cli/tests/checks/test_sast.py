"""Tests for the security:sast check (semgrep wrapper)."""

from __future__ import annotations

import json

import pytest

from slopstopper.checks import _tools, sast


ERROR_FINDING = {
    "check_id": "rule.x.error",
    "path": "src/risky.py",
    "start": {"line": 42, "col": 1, "offset": 0},
    "extra": {"severity": "ERROR", "message": "Hardcoded secret detected"},
}

WARNING_FINDING = {
    "check_id": "rule.y.warning",
    "path": "src/other.py",
    "start": {"line": 99, "col": 1, "offset": 0},
    "extra": {"severity": "WARNING", "message": "Possibly unsafe call"},
}

INFO_FINDING = {
    "check_id": "rule.z.info",
    "path": "src/log.py",
    "start": {"line": 5},
    "extra": {"severity": "INFO", "message": "Informational"},
}


# ── helpers ──────────────────────────────────────────────────────


def test_categorize_findings_buckets_by_uppercase_severity():
    errors, warnings = sast._categorize_findings([ERROR_FINDING, WARNING_FINDING, INFO_FINDING])
    assert errors == [ERROR_FINDING]
    # WARNING + INFO both bucket as warnings (non-ERROR)
    assert warnings == [WARNING_FINDING, INFO_FINDING]


def test_format_finding_row_truncates_long_message():
    long = {
        **ERROR_FINDING,
        "extra": {"severity": "ERROR", "message": "x" * 200},
    }
    row = sast._format_finding_row(long)
    assert "..." in row
    assert "src/risky.py:42" in row


def test_format_finding_row_normalises_newlines():
    multi = {
        **WARNING_FINDING,
        "extra": {"severity": "WARNING", "message": "line one\nline two"},
    }
    row = sast._format_finding_row(multi)
    assert "\n" not in row.replace("\n", "", 0)  # row itself is one line
    # the newline in message was replaced with space
    assert "line one line two" in row


def test_format_findings_section_renders_table():
    section = sast._format_findings_section([ERROR_FINDING], "Error Findings", "🔴")
    assert "🔴 Error Findings" in section
    assert "| Rule | Severity | Location | Message |" in section
    assert "rule.x.error" in section


def test_format_findings_section_empty():
    assert sast._format_findings_section([], "Heading", "ICON") == ""


def test_mixed_scan_errors_are_all_reported_without_a_clean_status():
    md = sast._build_md_report({"results": [], "errors": [
        {"type": ["PartialParsing"], "path": "login.py", "spans": [{"start": {"line": 42}}]},
        {"type": "Timeout", "path": "charge.ts", "message": "Too slow\nextra detail"},
        {"type": ["OutOfMemory"], "path": "big.js"},
    ]})
    assert "PartialParsing" in md and "login.py" in md and "line 42" in md
    assert "Timeout" in md and "charge.ts" in md and "Too slow" in md
    assert "OutOfMemory" in md and "big.js" in md
    assert "extra detail" not in md
    assert "YAML" not in md
    assert "No findings detected" not in md
    assert "Results may be incomplete" in md


def test_format_scan_errors_explanation_yaml_path():
    errors = [
        {"type": ["PartialParsing"], "path": ".github/workflows/x.yml",
         "spans": [{"start": {"line": 1}}]},
        {"type": ["PartialParsing"], "path": ".github/workflows/y.yml",
         "spans": [{"start": {"line": 2}}]},
    ]
    out = sast._format_scan_errors_explanation(errors)
    assert "PartialParsing" in out and "line 2" in out
    assert "`.github/workflows/x.yml`" in out
    assert "safe to ignore" not in out.lower()


def test_format_scan_errors_explanation_generic_path():
    errors = [{"type": ["Random"], "path": "x.py", "message": "Something broke"}]
    out = sast._format_scan_errors_explanation(errors)
    assert "Semgrep reported 1 error(s)" in out
    assert "Something broke" in out


WORKFLOW_PARSE = {"type": ["PartialParsing"], "path": ".github/workflows/ci.yml", "spans": [{"start": {"line": 7}}]}
MIXED_ERRORS = [
    {"type": ["PartialParsing"], "path": "src/auth/login.py", "spans": [{"start": {"line": 42}}]},
    {"type": "Timeout", "path": "src/payments/charge.ts", "message": "Timeout when running rule x"},
    WORKFLOW_PARSE,
]


def test_workflow_parse_errors_alone_leave_the_status_green():
    """Semgrep cannot read the shell in a workflow's `run:` block as YAML
    and skips that span. Nothing is left unscanned, so a repo whose only
    scan errors are those keeps its clean status."""
    md = sast._build_md_report({"results": [], "errors": [WORKFLOW_PARSE]})
    assert "## ✅ SAST Status" in md
    assert "1. PartialParsing in `.github/workflows/ci.yml` (line 7)" in md
    assert "1 of these are partial parses of workflow files" in md
    assert "They do not make the scan incomplete." in md
    assert "The other" not in md


def test_the_workflow_note_covers_workflow_files_and_nothing_else():
    md = sast._build_md_report({"results": [], "errors": MIXED_ERRORS})
    assert "## ✅ SAST Status" not in md
    assert "No findings were reported in the code scanned. Review the scan errors above." in md
    assert "1 of these are partial parses of workflow files" in md
    assert "The other 2 did: a finding in one of those files would not appear in this report." in md


def test_a_partial_parse_outside_the_workflows_is_not_reassured():
    out = sast._format_scan_errors_explanation([MIXED_ERRORS[0]])
    assert "1. PartialParsing in `src/auth/login.py` (line 42)" in out
    assert "workflow files" not in out


def test_the_report_names_the_task_that_exists():
    assert "`task ss:security:sast`" in sast._build_md_report({"results": [], "errors": []})


def test_format_scan_errors_explanation_empty():
    assert sast._format_scan_errors_explanation([]) == ""


def test_build_md_report_clean():
    md = sast._build_md_report({"results": [], "errors": []})
    assert "✅ SAST Status" in md
    assert "No findings detected" in md


def test_build_md_report_with_findings_counts_severities():
    md = sast._build_md_report({"results": [ERROR_FINDING, WARNING_FINDING], "errors": []})
    assert "| Total findings | 2 |" in md
    assert "| Errors | 1 |" in md
    assert "| Warnings | 1 |" in md
    assert "🔴 Error Findings" in md
    assert "⚠️ Warning Findings" in md


def test_build_md_report_includes_errors_summary():
    md = sast._build_md_report({
        "results": [],
        "errors": [{"type": ["PartialParsing"], "path": "x.yml", "spans": [{"start": {"line": 1}}]}],
    })
    assert "Semgrep encountered 1 scan error(s)" in md
    assert "PartialParsing" in md and "x.yml" in md


# ── subprocess / runtime ─────────────────────────────────────────


def test_semgrep_available_via_which(monkeypatch):
    monkeypatch.setattr(sast.shutil, "which", lambda _: "/usr/bin/semgrep")
    assert sast._semgrep_available() is True
    monkeypatch.setattr(sast.shutil, "which", lambda _: None)
    assert sast._semgrep_available() is False


def test_read_data_is_none_when_file_missing(isolated_cwd):
    assert sast._read_data() is None


def test_read_data_is_none_for_malformed_json(isolated_cwd):
    sast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    sast.REPORT_JSON.write_text("not json")
    assert sast._read_data() is None


def test_read_data_parses_payload(isolated_cwd):
    sast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    sast.REPORT_JSON.write_text(json.dumps({"results": [ERROR_FINDING], "errors": []}))
    data = sast._read_data()
    assert data["results"] == [ERROR_FINDING]


def test_run_returns_two_when_semgrep_missing(monkeypatch, isolated_cwd, capsys):
    """A missing tool is 'could not run', not 'the repo failed'."""
    monkeypatch.setattr(sast, "_semgrep_available", lambda: False)
    rc = sast.run()
    assert rc == 2
    assert "semgrep is not installed" in capsys.readouterr().out


def test_run_clean_when_no_results(monkeypatch, isolated_cwd, capsys):
    def fake_semgrep():
        sast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        sast.REPORT_JSON.write_text(json.dumps({"results": [], "errors": []}))
        return 0, []

    monkeypatch.setattr(sast, "_semgrep_available", lambda: True)
    monkeypatch.setattr(sast, "_run_semgrep", fake_semgrep)
    rc = sast.run()
    assert rc == 0
    assert "✅ No findings detected" in capsys.readouterr().out
    assert "No findings detected" in sast.REPORT_MD.read_text()


def _stub_semgrep(monkeypatch, *findings):
    def fake_semgrep():
        sast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        sast.REPORT_JSON.write_text(json.dumps({"results": list(findings), "errors": []}))
        return 0, []

    monkeypatch.setattr(sast, "_semgrep_available", lambda: True)
    monkeypatch.setattr(sast, "_run_semgrep", fake_semgrep)


def test_run_with_an_error_finding_returns_one_and_writes_report(monkeypatch, isolated_cwd, capsys):
    """The check is the gate. The workflow used to re-derive this from the
    JSON in a Python heredoc; now the exit code is the verdict."""
    _stub_semgrep(monkeypatch, ERROR_FINDING, WARNING_FINDING)
    rc = sast.run()
    assert rc == 1
    out = capsys.readouterr().out
    assert "Found 2 finding(s)" in out
    assert "1 finding(s) at or above `fail_on: error`" in out
    md = sast.REPORT_MD.read_text()
    assert "rule.x.error" in md
    assert "rule.y.warning" in md


def test_warnings_alone_do_not_fail_by_default(monkeypatch, isolated_cwd, capsys):
    _stub_semgrep(monkeypatch, WARNING_FINDING)
    assert sast.run() == 0
    assert "none at or above `fail_on: error`" in capsys.readouterr().out


def test_fail_on_warning_makes_warnings_fail(monkeypatch, write_config):
    write_config("security:\n  sast:\n    fail_on: warning\n")
    _stub_semgrep(monkeypatch, WARNING_FINDING)
    assert sast.run() == 1


def test_fail_on_none_never_fails(monkeypatch, write_config):
    write_config("security:\n  sast:\n    fail_on: none\n")
    _stub_semgrep(monkeypatch, ERROR_FINDING)
    assert sast.run() == 0


def test_unknown_fail_on_warns_and_uses_the_default(monkeypatch, write_config, capsys):
    write_config("security:\n  sast:\n    fail_on: loud\n")
    _stub_semgrep(monkeypatch, WARNING_FINDING)
    assert sast.run() == 0
    assert "not one of error, warning, info, none" in capsys.readouterr().out


def test_blocking_findings_ranks_severities():
    info = {"extra": {"severity": "INFO"}}
    assert sast._blocking_findings([ERROR_FINDING, WARNING_FINDING, info], "error") == [ERROR_FINDING]
    assert sast._blocking_findings([ERROR_FINDING, WARNING_FINDING, info], "warning") == [
        ERROR_FINDING, WARNING_FINDING
    ]
    assert len(sast._blocking_findings([ERROR_FINDING, WARNING_FINDING, info], "info")) == 3
    assert sast._blocking_findings([ERROR_FINDING], "none") == []


# ── review follow-ups ─────────────────────────────────────────────


def test_run_returns_two_when_semgrep_writes_no_report(monkeypatch, isolated_cwd, capsys):
    """A crashed scan is 'could not run', never a clean pass."""
    monkeypatch.setattr(sast, "_semgrep_available", lambda: True)
    monkeypatch.setattr(sast, "_run_semgrep", lambda: (0, []))
    assert sast.run() == 2
    assert "did not complete" in capsys.readouterr().out
    assert "Scan did not complete" in sast.REPORT_MD.read_text()


def test_incomplete_report_carries_semgreps_stderr_tail(monkeypatch, isolated_cwd):
    """The reason the scan died travels with the report, not just the terminal."""
    monkeypatch.setattr(sast, "_semgrep_available", lambda: True)
    monkeypatch.setattr(
        sast, "_run_semgrep",
        lambda: (1, ["mise ERROR osemgrep is not a valid shim. This likely means you uninstalled a tool"]),
    )
    assert sast.run() == 2
    md = sast.REPORT_MD.read_text()
    assert "Semgrep exited 1 and wrote no readable report" in md
    assert "osemgrep is not a valid shim" in md
    assert "slopstopper doctor" in md


def test_incomplete_report_says_when_stderr_was_empty(monkeypatch, isolated_cwd):
    monkeypatch.setattr(sast, "_semgrep_available", lambda: True)
    monkeypatch.setattr(sast, "_run_semgrep", lambda: (2, []))
    assert sast.run() == 2
    assert "printed nothing to stderr" in sast.REPORT_MD.read_text()


def test_run_semgrep_tees_stderr_and_keeps_the_tail(monkeypatch, isolated_cwd, capsys):
    lines = [f"line {i}\n" for i in range(sast.STDERR_TAIL_LINES + 5)] + ["\n"]

    class FakeProc:
        stderr = iter(lines)

        def wait(self):
            return 2

    monkeypatch.setattr(_tools.subprocess, "Popen", lambda *a, **k: FakeProc())
    rc, tail = sast._run_semgrep()
    assert rc == 2
    assert len(tail) == sast.STDERR_TAIL_LINES
    assert tail[-1] == f"line {sast.STDERR_TAIL_LINES + 4}"
    assert "line 0" in capsys.readouterr().err


def test_run_semgrep_reports_an_exec_failure(monkeypatch, isolated_cwd):
    def boom(*a, **k):
        raise OSError("Exec format error")

    monkeypatch.setattr(_tools.subprocess, "Popen", boom)
    assert sast._run_semgrep() == (127, ["Exec format error"])


def test_run_returns_two_when_the_report_is_malformed(monkeypatch, isolated_cwd):
    def fake_semgrep():
        sast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        sast.REPORT_JSON.write_text('{"results": [')
        return 0, []

    monkeypatch.setattr(sast, "_semgrep_available", lambda: True)
    monkeypatch.setattr(sast, "_run_semgrep", fake_semgrep)
    assert sast.run() == 2


@pytest.mark.parametrize("severity", ["CRITICAL", "HIGH", "SOMETHING-NEW"])
def test_new_and_unknown_severities_block_by_default(monkeypatch, isolated_cwd, severity):
    """Registry rules may report CRITICAL/HIGH; an unrecognised label must
    not rank below the gate."""
    _stub_semgrep(monkeypatch, {"check_id": "r", "extra": {"severity": severity}})
    assert sast.run() == 1


def test_medium_and_low_rank_as_warning_and_info():
    medium = {"extra": {"severity": "MEDIUM"}}
    low = {"extra": {"severity": "LOW"}}
    assert sast._blocking_findings([medium, low], "error") == []
    assert sast._blocking_findings([medium, low], "warning") == [medium]


def test_fail_on_false_warns_instead_of_silently_defaulting(monkeypatch, write_config, capsys):
    write_config("security:\n  sast:\n    fail_on: false\n")
    _stub_semgrep(monkeypatch, WARNING_FINDING)
    assert sast.run() == 0
    assert "not one of error, warning, info, none" in capsys.readouterr().out


# ── round-3 contract gaps ────────────────────────────────────────


class _FakeSemgrep:
    """What `_run_semgrep` drives: a Popen with a stderr stream and a wait()."""

    def __init__(self, returncode, report=None):
        self.returncode = returncode
        self.stderr = iter([])
        if report is not None:
            sast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
            sast.REPORT_JSON.write_text(json.dumps(report))

    def wait(self):
        return self.returncode


def test_a_fatal_semgrep_exit_is_not_a_clean_pass(monkeypatch, isolated_cwd, capsys):
    """Semgrep can exit 2/7 yet still write `{"results": [], "errors": [...]}`."""
    monkeypatch.setattr(sast, "_semgrep_available", lambda: True)
    monkeypatch.setattr(_tools.subprocess, "Popen",
                        lambda *a, **k: _FakeSemgrep(7, {"results": [], "errors": [{"level": "error"}]}))
    assert sast.run() == 2
    assert "did not complete" in capsys.readouterr().out


def test_a_previous_runs_sast_report_cannot_stand_in_for_this_one(monkeypatch, isolated_cwd):
    sast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    sast.REPORT_JSON.write_text(json.dumps({"results": [], "errors": []}))
    monkeypatch.setattr(sast, "_semgrep_available", lambda: True)
    monkeypatch.setattr(_tools.subprocess, "Popen", lambda *a, **k: _FakeSemgrep(0))  # writes nothing
    assert sast.run() == 2


def test_a_missing_semgrep_is_could_not_run_with_no_report(monkeypatch, isolated_cwd, capsys):
    """CI runners never carry semgrep until ss-setup installs it, and a
    missing scanner must never read as a clean scan."""
    monkeypatch.setattr(sast.shutil, "which", lambda name: None)
    assert sast.run() == 2
    assert not sast.REPORT_JSON.exists()
