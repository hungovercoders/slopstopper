"""Tests for the security:dast check (OWASP ZAP wrapper)."""

from __future__ import annotations

import json

import pytest

from slopstopper.checks import dast


HIGH_ALERT = {
    "name": "SQL Injection",
    "riskcode": "3",
    "confidence": 3,
    "desc": "SQL injection in /search",
    "instances": [{"uri": "/search"}],
    "solution": "Parameterize queries",
}

MEDIUM_ALERT = {
    "name": "Content Security Policy Missing",
    "riskcode": "2",
    "confidence": 2,
    "desc": "No CSP header",
    "instances": [{"uri": "/"}],
    "solution": "Add CSP",
}

LOW_ALERT = {
    "name": "Cookie No HttpOnly",
    "riskcode": "1",
    "confidence": 2,
    "desc": "Cookie missing HttpOnly",
    "instances": [{"uri": "/"}, {"uri": "/login"}],
    "solution": "Set HttpOnly",
}

INFO_ALERT = {
    "name": "Informational X",
    "riskcode": "0",
    "confidence": 1,
    "desc": "FYI only",
    "instances": [{"uri": "/"}],
    "solution": "n/a",
}


def _zap_payload(*alerts: dict) -> dict:
    return {"site": [{"@name": "http://test", "alerts": list(alerts)}]}


# ── helpers ──────────────────────────────────────────────────────


def test_parse_args_defaults_to_localhost():
    parsed = dast._parse_args(None)
    assert parsed.target == dast.DEFAULT_TARGET


def test_parse_args_accepts_explicit_target():
    parsed = dast._parse_args(["--target", "https://staging.example.com"])
    assert parsed.target == "https://staging.example.com"


def test_target_is_localhost_recognises_variants():
    assert dast._target_is_localhost("http://localhost:8080") is True
    assert dast._target_is_localhost("http://127.0.0.1:3000") is True
    assert dast._target_is_localhost("https://example.com") is False


def test_docker_host_target_macos(monkeypatch):
    monkeypatch.setattr(dast.platform, "system", lambda: "Darwin")
    assert dast._docker_host_target("http://localhost:8080") == "http://host.docker.internal:8080"


def test_docker_host_target_linux(monkeypatch):
    monkeypatch.setattr(dast.platform, "system", lambda: "Linux")
    assert dast._docker_host_target("http://localhost:8080") == "http://172.17.0.1:8080"


def test_docker_host_target_preserves_non_default_port(monkeypatch):
    monkeypatch.setattr(dast.platform, "system", lambda: "Linux")
    assert dast._docker_host_target("http://localhost:3000") == "http://172.17.0.1:3000"


def test_docker_host_target_defaults_port_when_omitted(monkeypatch):
    monkeypatch.setattr(dast.platform, "system", lambda: "Linux")
    assert dast._docker_host_target("http://localhost") == "http://172.17.0.1:8080"


def test_collect_alerts_buckets_by_riskcode():
    data = _zap_payload(HIGH_ALERT, MEDIUM_ALERT, LOW_ALERT, INFO_ALERT)
    alerts = dast._collect_alerts(data)
    assert [a["name"] for a in alerts["3"]] == ["SQL Injection"]
    assert [a["name"] for a in alerts["2"]] == ["Content Security Policy Missing"]
    assert [a["name"] for a in alerts["1"]] == ["Cookie No HttpOnly"]
    assert [a["name"] for a in alerts["0"]] == ["Informational X"]


def test_collect_alerts_counts_instances():
    data = _zap_payload(LOW_ALERT)
    alerts = dast._collect_alerts(data)
    assert alerts["1"][0]["instances"] == 2


def test_collect_alerts_normalises_newlines_in_desc():
    multi = {**HIGH_ALERT, "desc": "line one\nline two"}
    alerts = dast._collect_alerts(_zap_payload(multi))
    assert alerts["3"][0]["desc"] == "line one line two"


def test_collect_alerts_empty():
    assert dast._collect_alerts({}) == {"3": [], "2": [], "1": [], "0": []}


def test_format_alert_row_truncates_long_desc():
    long = {**dast._collect_alerts(_zap_payload(HIGH_ALERT))["3"][0], "desc": "x" * 200}
    row = dast._format_alert_row(long)
    assert "..." in row
    assert "SQL Injection" in row
    assert "High" in row


def test_format_alert_section_renders_table():
    alerts = dast._collect_alerts(_zap_payload(HIGH_ALERT))["3"]
    section = dast._format_alert_section(alerts, "High Risk Alerts", "🔴")
    assert "🔴 High Risk Alerts" in section
    assert "| Alert | Risk | Instances | Description |" in section
    assert "SQL Injection" in section


def test_format_alert_section_empty():
    assert dast._format_alert_section([], "Heading", "ICON") == ""


def test_build_md_report_clean():
    md = dast._build_md_report({"site": []})
    assert "✅ DAST Status" in md
    assert "No alerts detected" in md


def test_build_md_report_with_findings_counts_by_severity():
    md = dast._build_md_report(_zap_payload(HIGH_ALERT, MEDIUM_ALERT, LOW_ALERT, INFO_ALERT))
    assert "| 🔴 High | 1 |" in md
    assert "| 🟡 Medium | 1 |" in md
    assert "| 🔵 Low | 1 |" in md
    assert "| ℹ️ Informational | 1 |" in md
    assert "| **Total** | **4** |" in md
    assert "🔴 High Risk Alerts" in md
    assert "🟡 Medium Risk Alerts" in md


# ── subprocess / runtime ─────────────────────────────────────────


def test_docker_available_via_which(monkeypatch):
    monkeypatch.setattr(dast.shutil, "which", lambda _: "/usr/bin/docker")
    assert dast._docker_available() is True
    monkeypatch.setattr(dast.shutil, "which", lambda _: None)
    assert dast._docker_available() is False


def test_read_data_returns_empty_when_file_missing(isolated_cwd):
    assert dast._read_data() == {}


def test_read_data_handles_malformed_json(isolated_cwd):
    dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    dast.REPORT_JSON.write_text("not json")
    assert dast._read_data() == {}


def test_read_data_treats_non_object_json_as_no_report(isolated_cwd):
    """Valid JSON that is not an object is truthy, and would crash the
    report builder; it is no report."""
    dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    dast.REPORT_JSON.write_text(json.dumps([1, 2, 3]))
    assert dast._read_data() == {}
    dast.REPORT_JSON.write_text("null")
    assert dast._read_data() == {}


def test_read_data_treats_undecodable_bytes_as_no_report(isolated_cwd):
    dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    dast.REPORT_JSON.write_bytes(b"\xff\xfe not utf-8")
    assert dast._read_data() == {}


def test_read_data_parses_payload(isolated_cwd):
    dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    dast.REPORT_JSON.write_text(json.dumps(_zap_payload(HIGH_ALERT)))
    data = dast._read_data()
    assert data["site"][0]["alerts"][0]["name"] == "SQL Injection"


def test_run_returns_two_when_docker_missing(monkeypatch, isolated_cwd, capsys):
    monkeypatch.setattr(dast, "_docker_available", lambda: False)
    rc = dast.run()
    assert rc == 2
    assert "Docker is required" in capsys.readouterr().out


def test_run_returns_two_for_localhost_with_no_server(monkeypatch, isolated_cwd, capsys):
    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_localhost_responding", lambda url="http://localhost:8080": False)
    monkeypatch.setattr(dast, "_start_local_server", lambda target: None)
    rc = dast.run(["--target", "http://localhost:8080"])
    assert rc == 2
    assert "Nothing listening" in capsys.readouterr().out


def test_localhost_probe_uses_the_target_port(monkeypatch, isolated_cwd):
    """A server on :8099 counts when that is the target. The probe used to
    hit :8080 whatever the URL said, so `-- http://localhost:8099` exited 2
    with a server listening on 8099 (the course serves there, since 8080
    is often taken)."""
    probed: list[str] = []

    def responding(url="http://localhost:8080"):
        probed.append(url)
        return url == "http://localhost:8099"

    monkeypatch.setattr(dast, "_localhost_responding", responding)
    monkeypatch.setattr(dast, "_start_local_server", lambda target: pytest.fail("server.js must not be tried while 8099 answers"))
    monkeypatch.setattr(dast.platform, "system", lambda: "Linux")
    target, proc = dast._prepare_localhost_target("http://localhost:8099")
    assert probed == ["http://localhost:8099"]
    assert target == "http://172.17.0.1:8099"
    assert proc is None


def test_portless_localhost_probes_and_rewrites_to_8080(monkeypatch, isolated_cwd):
    """`http://localhost` means :8080 here, for the probe as much as for the
    Docker rewrite; the two used to disagree (probe :80, rewrite :8080), so a
    server on 8080 read as "nothing listening"."""
    probed: list[str] = []

    def responding(url="http://localhost:8080"):
        probed.append(url)
        return True

    monkeypatch.setattr(dast, "_localhost_responding", responding)
    monkeypatch.setattr(dast.platform, "system", lambda: "Linux")
    target, proc = dast._prepare_localhost_target("http://localhost")
    assert probed == ["http://localhost:8080"]
    assert target == "http://172.17.0.1:8080"
    assert proc is None


def test_fallback_server_listens_on_the_target_port(monkeypatch, isolated_cwd):
    """With nothing on the target port and a server.js present, the fallback
    must come up on that port, not :8080, or ZAP is pointed at a closed port."""
    dast.Path("server.js").write_text("")
    probed: list[str] = []
    popen_env: dict = {}

    class FakeProc:
        def terminate(self):
            pass

    def fake_popen(cmd, env=None, **_kwargs):
        popen_env.update(env or {})
        return FakeProc()

    def responding(url="http://localhost:8080"):
        probed.append(url)
        return len(probed) > 1

    monkeypatch.setattr(dast.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(dast, "_localhost_responding", responding)
    monkeypatch.setattr(dast.time, "sleep", lambda _s: None)
    monkeypatch.setattr(dast.platform, "system", lambda: "Linux")
    target, proc = dast._prepare_localhost_target("http://localhost:8099")
    assert popen_env["PORT"] == "8099"
    assert set(probed) == {"http://localhost:8099"}
    assert target == "http://172.17.0.1:8099"
    assert isinstance(proc, FakeProc)


def test_run_clean_when_no_alerts(monkeypatch, isolated_cwd, capsys):
    def fake_zap(_target, **_kwargs):
        dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        dast.REPORT_JSON.write_text(json.dumps({"site": []}))
        return 0, []

    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_run_zap", fake_zap)
    rc = dast.run(["--target", "https://example.com"])
    assert rc == 0
    assert "✅ No alerts detected" in capsys.readouterr().out
    assert "No alerts detected" in dast.REPORT_MD.read_text()


def test_run_with_blocking_alerts(monkeypatch, isolated_cwd, capsys):
    """run() returns 1 when the gate detects blocking alerts.

    Pre-Phase-2 the gate was external (workflow) so run() always
    exited 0. Post-Phase-2 the gate is wired into the check itself,
    so blocking alerts surface as a non-zero exit. The summary and
    report content are unchanged.
    """
    def fake_zap(_target, **_kwargs):
        dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        dast.REPORT_JSON.write_text(json.dumps(_zap_payload(HIGH_ALERT, MEDIUM_ALERT, LOW_ALERT)))
        return 0, []

    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_run_zap", fake_zap)
    rc = dast.run(["--target", "https://example.com"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "Found 2 high/medium" in out
    assert "blocking finding(s)" in out
    md = dast.REPORT_MD.read_text()
    assert "SQL Injection" in md
    assert "Content Security Policy Missing" in md


def test_run_with_only_low_or_info(monkeypatch, isolated_cwd, capsys):
    def fake_zap(_target, **_kwargs):
        dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        dast.REPORT_JSON.write_text(json.dumps(_zap_payload(LOW_ALERT, INFO_ALERT)))
        return 0, []

    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_run_zap", fake_zap)
    rc = dast.run(["--target", "https://example.com"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Found 2 alert(s), but none are high/medium" in out


def test_a_crashed_scan_writes_a_report_that_says_why(monkeypatch, isolated_cwd, capsys):
    """ZAP dying (a rules row it can't parse, #454) must surface in the
    report the emit step posts, not as 'Report not found' (#455)."""
    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(
        dast, "_run_zap",
        lambda *_a, **_k: (1, ["Traceback (most recent call last):", "ValueError: invalid literal for int() with base 10: '10055-5'"]),
    )
    assert dast.run(["--target", "https://example.com"]) == 2
    assert "did not complete" in capsys.readouterr().out
    md = dast.REPORT_MD.read_text()
    assert "Scan did not complete" in md
    assert "ZAP exited 1 and wrote no readable report" in md
    assert "invalid literal for int()" in md


def test_a_crashed_scan_with_no_stderr_says_so(monkeypatch, isolated_cwd):
    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_run_zap", lambda *_a, **_k: (125, []))
    assert dast.run(["--target", "https://example.com"]) == 2
    assert "ZAP printed nothing to stderr" in dast.REPORT_MD.read_text()


def test_a_previous_runs_report_cannot_stand_in_for_this_one(monkeypatch, isolated_cwd):
    dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    dast.REPORT_JSON.write_text(json.dumps({"site": []}))
    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast._tools, "run_tailing_stderr", lambda *_a, **_k: (2, []))
    assert dast.run(["--target", "https://example.com"]) == 2


# ── scan-mode selection (ZAP API scan) ───────────────────────────


def _cmd(*args, **kwargs) -> str:
    return " ".join(dast._zap_command(*args, **kwargs))


def test_baseline_is_the_default_mode():
    """No spec configured → the original site spider, unchanged."""
    cmd = _cmd("http://localhost:8080")
    assert "zap-baseline.py" in cmd
    assert "zap-api-scan.py" not in cmd
    assert "-f openapi" not in cmd
    assert "-t http://localhost:8080" in cmd


def test_spec_switches_to_the_api_scan():
    cmd = _cmd("https://api.example.com", spec="https://api.example.com/openapi.json")
    assert "zap-api-scan.py" in cmd
    assert "zap-baseline.py" not in cmd
    # The spec is ZAP's target in API mode; the URL becomes the host override.
    assert "-t https://api.example.com/openapi.json" in cmd
    assert "-f openapi" in cmd
    assert "-O https://api.example.com" in cmd


def test_host_override_can_be_turned_off():
    cmd = _cmd("https://api.example.com", spec="spec.yaml", host_override=False)
    assert "-O" not in cmd.split()


def test_both_modes_keep_the_report_and_warn_flags():
    for cmd in (_cmd("http://x:8080"), _cmd("http://x:8080", spec="s.json")):
        assert "-J dast-report.json" in cmd
        assert cmd.split()[-1] == "-I"


def test_staged_rules_are_passed_in_both_modes():
    for cmd in (_cmd("http://x:8080", rules="zap-rules.tsv"), _cmd("http://x:8080", spec="s.json", rules="zap-rules.tsv")):
        assert "-c zap-rules.tsv" in cmd
        assert ".zap" not in cmd
    assert "-c" not in _cmd("http://x:8080").split()


def test_zap_sees_only_the_plugin_id_rows_of_rules_tsv(isolated_cwd):
    """zap-baseline.py parses column 1 as an int, so an alert ref would crash it (#454)."""
    (isolated_cwd / ".zap").mkdir()
    (isolated_cwd / ".zap/rules.tsv").write_text(
        "# why\n10055-5\tIGNORE\t# meta CSP can't set frame-ancestors\n10038\tIGNORE\n"
        "\u00b2\tIGNORE\t# a Unicode digit: str.isdigit() says yes, int() says no\n\n"
    )
    assert dast._stage_zap_rules() == "zap-rules.tsv"
    staged = (dast.REPORT_DIR / "zap-rules.tsv").read_text().splitlines()
    assert staged == ["10038\tIGNORE"]
    assert all(line.split("\t")[0].isascii() and line.split("\t")[0].isdigit() for line in staged)
    dast._cleanup_zap_rules()
    assert not (dast.REPORT_DIR / "zap-rules.tsv").exists()


def test_run_stages_the_rules_for_zap_and_cleans_them_up(monkeypatch, isolated_cwd):
    """The wiring: run() hands _run_zap the staged file name, the staged
    file holds only plugin-id rows while ZAP runs, and it is gone after."""
    (isolated_cwd / ".zap").mkdir()
    (isolated_cwd / ".zap/rules.tsv").write_text("10055-5\tIGNORE\n10038\tIGNORE\n")
    seen = {}

    def fake_zap(_target, **kwargs):
        seen["rules"] = kwargs.get("rules")
        seen["staged"] = (dast.REPORT_DIR / "zap-rules.tsv").read_text()
        dast.REPORT_JSON.write_text(json.dumps({"site": []}))
        return 0, ""

    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_run_zap", fake_zap)
    assert dast.run(["--target", "https://example.com"]) == 0
    assert seen["rules"] == "zap-rules.tsv"
    assert seen["staged"] == "10038\tIGNORE\n"
    assert not (dast.REPORT_DIR / "zap-rules.tsv").exists()


def test_a_row_limited_to_a_path_never_reaches_zap(isolated_cwd):
    """ZAP has no notion of the path: handed the row, it would ignore the
    plugin on every page."""
    (isolated_cwd / ".zap").mkdir()
    (isolated_cwd / ".zap/rules.tsv").write_text(
        "10038\tIGNORE\t# the host answers /cdn-cgi/ itself\t/cdn-cgi/*\n10099\tIGNORE\t# site-wide\n"
    )
    assert dast._stage_zap_rules() == "zap-rules.tsv"
    assert (dast.REPORT_DIR / "zap-rules.tsv").read_text() == "10099\tIGNORE\t# site-wide\n"
    dast._cleanup_zap_rules()


def test_a_rules_tsv_of_alert_refs_only_gives_zap_no_config(isolated_cwd):
    (isolated_cwd / ".zap").mkdir()
    (isolated_cwd / ".zap/rules.tsv").write_text("10055-5\tIGNORE\n10055-6\tIGNORE\n")
    assert dast._stage_zap_rules() is None
    assert not (dast.REPORT_DIR / "zap-rules.tsv").exists()


def test_no_rules_tsv_gives_zap_no_config(isolated_cwd):
    assert dast._stage_zap_rules() is None


# ── spec resolution ──────────────────────────────────────────────


def test_spec_comes_from_config(write_config):
    write_config("api:\n  openapi:\n    spec: openapi.yaml\n")
    assert dast._resolve_spec(None) == "openapi.yaml"


def test_flag_beats_config(write_config):
    write_config("api:\n  openapi:\n    spec: from-config.yaml\n")
    assert dast._resolve_spec("from-flag.yaml") == "from-flag.yaml"


def test_no_spec_anywhere_is_none(write_config):
    write_config("urls:\n  production: https://x\n")
    assert dast._resolve_spec(None) is None


def test_blank_spec_is_treated_as_unset(write_config):
    write_config("api:\n  openapi:\n    spec: '  '\n")
    assert dast._resolve_spec(None) is None


@pytest.mark.parametrize(
    "spec,is_url",
    [
        ("https://api.example.com/openapi.json", True),
        ("http://localhost:8080/openapi.json", True),
        ("openapi.yaml", False),
        ("docs/api/openapi.json", False),
    ],
)
def test_spec_url_detection(spec, is_url):
    assert dast._spec_is_url(spec) is is_url


# ── local spec staging ───────────────────────────────────────────


def test_local_spec_is_staged_into_the_mounted_report_dir(isolated_cwd):
    """ZAP only sees /zap/wrk/, so a repo file has to be copied in."""
    (isolated_cwd / "openapi.yaml").write_text("openapi: 3.0.0\n")
    staged = dast._stage_spec_file("openapi.yaml")
    assert staged == "/zap/wrk/openapi-spec.yaml"
    assert (dast.REPORT_DIR / "openapi-spec.yaml").read_text() == "openapi: 3.0.0\n"


def test_staged_spec_keeps_the_original_extension(isolated_cwd):
    (isolated_cwd / "spec.json").write_text("{}")
    assert dast._stage_spec_file("spec.json") == "/zap/wrk/openapi-spec.json"


def test_missing_spec_file_stages_nothing(isolated_cwd):
    assert dast._stage_spec_file("nope.yaml") is None


def test_staged_spec_is_cleaned_up(isolated_cwd):
    (isolated_cwd / "openapi.yaml").write_text("openapi: 3.0.0\n")
    dast._stage_spec_file("openapi.yaml")
    dast._cleanup_staged_spec()
    assert not list(dast.REPORT_DIR.glob("openapi-spec.*"))


# ── run() wiring ─────────────────────────────────────────────────


def test_run_fails_clearly_when_the_spec_file_is_missing(
    monkeypatch, isolated_cwd, write_config, capsys
):
    write_config("api:\n  openapi:\n    spec: missing.yaml\n")
    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    rc = dast.run(["--target", "https://api.example.com"])
    assert rc == 2
    assert "OpenAPI spec not found" in capsys.readouterr().out


def test_run_passes_the_spec_through_to_zap(monkeypatch, isolated_cwd, write_config):
    write_config("api:\n  openapi:\n    spec: https://api.example.com/openapi.json\n")
    seen: dict = {}

    def fake_zap(target, **kwargs):
        seen.update(target=target, **kwargs)
        dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        dast.REPORT_JSON.write_text(json.dumps({"site": []}))
        return 0, []

    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_run_zap", fake_zap)
    assert dast.run(["--target", "https://api.example.com"]) == 0
    assert seen["spec"] == "https://api.example.com/openapi.json"
    assert seen["host_override"] is True


def test_run_honours_the_host_override_config(monkeypatch, isolated_cwd, write_config):
    write_config(
        "api:\n  openapi:\n    spec: https://x/openapi.json\n    host_override: false\n"
    )
    seen: dict = {}

    def fake_zap(target, **kwargs):
        seen.update(kwargs)
        dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        dast.REPORT_JSON.write_text(json.dumps({"site": []}))
        return 0, []

    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_run_zap", fake_zap)
    assert dast.run(["--target", "https://x"]) == 0
    assert seen["host_override"] is False


def test_run_without_a_spec_stays_on_baseline(monkeypatch, isolated_cwd, write_config):
    write_config("urls:\n  production: https://example.com\n")
    seen: dict = {}

    def fake_zap(target, **kwargs):
        seen.update(kwargs)
        dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        dast.REPORT_JSON.write_text(json.dumps({"site": []}))
        return 0, []

    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_run_zap", fake_zap)
    assert dast.run(["--target", "https://example.com"]) == 0
    assert seen["spec"] is None


# ── localhost: what counts as listening, and what ZAP is pointed at ──


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("http://localhost", True),
        ("http://LOCALHOST:8080/api", True),
        ("http://127.0.0.1:3000/health", True),
        ("http://[::1]:3000", True),
        ("http://app.localhost:8080", True),
        ("https://example.com/localhost", False),
        ("https://notlocalhost.example.com", False),
        ("https://example.com/?next=http://127.0.0.1", False),
    ],
)
def test_localhost_is_read_from_the_hostname(target, expected):
    assert dast._target_is_localhost(target) is expected


def test_an_api_whose_root_is_a_404_is_listening():
    """`curl -sf` on the root failed for any 4xx, so a JSON API with no `/`
    route got "Nothing listening on localhost" while it was listening."""
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
    try:
        assert dast._localhost_responding(f"http://127.0.0.1:{port}") is True
        assert dast._localhost_responding(f"http://127.0.0.1:{port}/api/v1/health") is True
    finally:
        server.shutdown()
        server.server_close()
    assert dast._localhost_responding(f"http://127.0.0.1:{port}") is False


def test_the_docker_rewrite_keeps_the_path_and_query(monkeypatch):
    monkeypatch.setattr(dast.platform, "system", lambda: "Linux")
    assert dast._docker_host_target("http://localhost:18765/api/v1/health") == "http://172.17.0.1:18765/api/v1/health"
    assert dast._docker_host_target("http://localhost:8080/search?q=1") == "http://172.17.0.1:8080/search?q=1"
    assert dast._docker_host_target("http://localhost:8080/") == "http://172.17.0.1:8080"


def test_a_localhost_spec_url_is_rewritten_for_the_container(monkeypatch, isolated_cwd, write_config):
    """ZAP fetches the spec from inside its container, where localhost is
    the container: the spec URL was passed through as written."""
    write_config("api:\n  openapi:\n    spec: http://localhost:8099/openapi.json\n")
    seen: dict = {}

    def fake_zap(target, **kwargs):
        seen.update(target=target, **kwargs)
        dast.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        dast.REPORT_JSON.write_text(json.dumps({"site": []}))
        return 0, []

    monkeypatch.setattr(dast, "_docker_available", lambda: True)
    monkeypatch.setattr(dast, "_localhost_responding", lambda url="http://localhost:8080": True)
    monkeypatch.setattr(dast.platform, "system", lambda: "Linux")
    monkeypatch.setattr(dast, "_run_zap", fake_zap)
    assert dast.run(["--target", "http://localhost:8099/api/v1"]) == 0
    assert seen["spec"] == "http://172.17.0.1:8099/openapi.json"
    assert seen["target"] == "http://172.17.0.1:8099/api/v1"


def test_the_port_is_read_from_any_host_form(monkeypatch):
    monkeypatch.setattr(dast.platform, "system", lambda: "Linux")
    assert dast._target_port("http://[::1]:3000/x") == "3000"
    assert dast._with_port("http://[::1]/x") == "http://[::1]:8080/x"
    assert dast._with_port("http://localhost/api?q=1") == "http://localhost:8080/api?q=1"
    assert dast._with_port("http://localhost:3000") == "http://localhost:3000"
    assert dast._docker_host_target("http://[::1]:3000/x") == "http://172.17.0.1:3000/x"
