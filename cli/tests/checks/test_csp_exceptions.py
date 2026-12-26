"""Tests for the hygiene:csp-exceptions check."""

from __future__ import annotations

import json as _json
from pathlib import Path

import pytest

from slopstopper import headers_adapters
from slopstopper.checks import csp_exceptions
from tests.helpers import meta_page


HEADERS_JSON_TWO_EXCEPTIONS = _json.dumps([
    {
        "for": "/*",
        "values": {"Content-Security-Policy": "default-src 'self'; script-src 'self'"},
    },
    {
        "for": "/discuss",
        "values": {
            "Content-Security-Policy":
                "default-src 'self'; script-src 'self' https://giscus.app; "
                "frame-src https://giscus.app"
        },
    },
])


CSP_DOC_MATCHES = """# CSP Exceptions

Some preamble.

## Exceptions

### `/discuss`

- **Origin allowed:** `https://giscus.app`
- **Directives added:** `script-src https://giscus.app`, `frame-src https://giscus.app`
- **Loader SRI:** sha384-real-hash-here
- **Why:** giscus widget needs it
- **Approved by:** dataGriff
- **Data leaving site:** comments
- **Refresh policy:** check quarterly
"""


def test_extract_csp_origins_picks_only_external():
    origins = headers_adapters.csp_origins(
        "default-src 'self'; script-src 'self' https://giscus.app; frame-src https://giscus.app/"
    )
    assert origins == {"https://giscus.app"}


def test_extract_csp_origins_ignores_keywords():
    assert headers_adapters.csp_origins("default-src 'self' 'unsafe-inline'") == set()


# Every form the old parser could not see: it kept only tokens that
# start with http:// or https://.
WIDE_OPEN = (
    "script-src 'self' cdn.evil.example *.tracker.example 'unsafe-inline' 'UNSAFE-EVAL' https: *; "
    "connect-src wss://ws.evil.example; img-src data: *"
)


def test_csp_sources_sees_every_way_a_policy_is_relaxed():
    assert headers_adapters.csp_sources(WIDE_OPEN) == {
        "cdn.evil.example", "*.tracker.example", "'unsafe-inline'", "'unsafe-eval'",
        "https:", "*", "wss://ws.evil.example", "data:",
    }


def test_csp_sources_leaves_out_what_relaxes_nothing():
    strict = (
        "default-src 'self'; script-src 'nonce-abc123' 'strict-dynamic' 'sha256-AbCd=' 'report-sample'; "
        "object-src 'none'; frame-ancestors 'none'; sandbox allow-scripts; upgrade-insecure-requests; "
        "require-trusted-types-for 'script'; report-to csp-endpoint"
    )
    assert headers_adapters.csp_sources(strict) == set()


def test_csp_sources_reads_the_directives_that_are_not_fetch_directives():
    assert headers_adapters.csp_sources(
        "frame-ancestors https://partner.example; form-action pay.example; report-uri https://reports.example/csp/"
    ) == {"https://partner.example", "pay.example", "https://reports.example/csp"}


def test_csp_origins_names_hosts_and_open_sources_names_the_rest():
    assert headers_adapters.csp_origins(WIDE_OPEN) == {
        "cdn.evil.example", "*.tracker.example", "wss://ws.evil.example",
    }
    assert headers_adapters.csp_open_sources(WIDE_OPEN) == {"https:", "*"}


def test_parse_exceptions_doc_picks_up_section(isolated_cwd):
    doc = isolated_cwd / "csp.md"
    doc.write_text(CSP_DOC_MATCHES)
    entries = csp_exceptions._parse_exceptions_doc(doc)
    assert set(entries) == {"/discuss"}
    e = entries["/discuss"]
    assert "https://giscus.app" in e["origins"]
    assert e["sri"] == "sha384-real-hash-here"
    assert csp_exceptions.REQUIRED_FIELDS.issubset(e["fields_seen"])


def test_parse_exceptions_doc_reads_a_site_wide_entry_like_any_other(isolated_cwd):
    doc = isolated_cwd / "csp.md"
    doc.write_text(
        "## Exceptions\n\n### `/*`\n- **Origin allowed:** none\n\n### `/x`\n- **Origin allowed:** `https://a.com`\n"
    )
    entries = csp_exceptions._parse_exceptions_doc(doc)
    assert set(entries) == {"/*", "/x"}


def test_a_nested_list_under_a_field_is_its_value(isolated_cwd):
    doc = isolated_cwd / "csp.md"
    doc.write_text(
        "## Exceptions\n\n### `/x`\n"
        "- **Origin allowed:**\n  - `https://a.example`\n  - `'unsafe-inline'`\n"
        "- **Why:**\n\nA paragraph that is not indented belongs to no field.\n"
    )
    entry = csp_exceptions._parse_exceptions_doc(doc)["/x"]
    assert {"https://a.example", "unsafe-inline"} <= entry["origins"]
    assert entry["fields_filled"] == {"Origin allowed"}


def test_parse_exceptions_doc_returns_empty_on_missing_file(isolated_cwd):
    assert csp_exceptions._parse_exceptions_doc(isolated_cwd / "no-such.md") == {}


def test_headers_exception_map_skips_baseline_and_no_csp():
    rules = [
        {"for": "/*", "csp": "default-src 'self' https://baseline.example"},
        {"for": "/none", "csp": None},
        {"for": "/keep", "csp": "default-src https://other.example"},
    ]
    assert csp_exceptions._headers_exception_map(rules) == {
        "/keep": {"https://other.example"},
    }


def test_sri_issues_warns_on_placeholder():
    issues = csp_exceptions._sri_issues("/x", "TODO-replace")
    assert len(issues) == 1
    assert issues[0]["severity"] == "warn"


def test_sri_issues_warns_on_empty():
    issues = csp_exceptions._sri_issues("/x", "")
    assert len(issues) == 1
    assert "no Loader SRI" in issues[0]["message"]


def test_sri_issues_silent_on_real_value():
    assert csp_exceptions._sri_issues("/x", "sha384-real") == []


def test_compare_flags_missing_doc_entry():
    rules = [
        {"for": "/x", "csp": "default-src https://example.com"},
    ]
    issues = csp_exceptions._compare(rules, {}, "test")
    assert any(i["severity"] == "error" and i["path"] == "/x" for i in issues)


def _entry(sources: str, **fields: str) -> dict:
    entry = csp_exceptions._new_entry()
    values = {name: "x" for name in csp_exceptions.REQUIRED_FIELDS} | {"Origin allowed": sources} | fields
    for name, value in values.items():
        csp_exceptions._apply_doc_field(entry, name, value)
    return entry


def _errors(rules: list[dict], doc_entries: dict) -> list[str]:
    return [i["message"] for i in csp_exceptions._compare(rules, doc_entries, "headers.json") if i["severity"] == "error"]


def test_compare_flags_a_relaxation_that_is_not_an_https_origin():
    rules = [{"for": "/*", "csp": "default-src 'self'"}, {"for": "/embed", "csp": WIDE_OPEN}]
    (error,) = _errors(rules, {})
    assert "`/embed` in headers.json allows external origins" in error
    for source in ("cdn.evil.example", "'unsafe-inline'", "https:", "wss://ws.evil.example", "data:"):
        assert source in error


def test_compare_wants_every_relaxation_listed_as_the_policy_writes_it():
    rules = [{"for": "/embed", "csp": "script-src 'self' 'unsafe-inline' cdn.example.com; img-src data:"}]
    (error,) = _errors(rules, {"/embed": _entry("`cdn.example.com`")})
    assert "allows 'unsafe-inline', data:" in error and "written as the policy writes it" in error
    listed = _entry("`cdn.example.com`", **{"Directives added": "`script-src 'unsafe-inline' cdn.example.com`, `img-src data:`."})
    assert _errors(rules, {"/embed": listed}) == []
    # Quotes and case round a keyword do not count.
    assert _errors(rules, {"/embed": _entry("cdn.example.com, Unsafe-Inline, DATA:")}) == []


def test_compare_wants_a_value_for_every_field():
    """A label with nothing after it used to count as documented."""
    rules = [{"for": "/embed", "csp": "script-src https://cdn.example.com"}]
    blank = _entry("https://cdn.example.com", **{"Why": "", "Approved by": "", "Data leaving site": ""})
    (error,) = _errors(rules, {"/embed": blank})
    assert error == "`/embed` has no value for field(s) in CSP_EXCEPTIONS.md: Approved by, Data leaving site, Why"
    # An empty Loader SRI stays the warning it was.
    assert _errors(rules, {"/embed": _entry("https://cdn.example.com", **{"Loader SRI": ""})}) == []


BASELINE_RELAXED = [{"for": "/*", "csp": "script-src 'self' 'unsafe-inline' https://cdn.anything.example"}]


def test_the_site_wide_policy_needs_no_entry():
    assert _errors(BASELINE_RELAXED, {}) == []


def test_a_site_wide_entry_has_to_document_what_the_policy_relaxes():
    """The DAST gate reads `### /*` as "accept CSP findings on every path".
    A bare heading used to buy that for nothing."""
    errors = _errors(BASELINE_RELAXED, {"/*": csp_exceptions._new_entry()})
    assert any("`/*` allows 'unsafe-inline', https://cdn.anything.example" in e for e in errors)
    assert any("`/*` is missing required field(s)" in e for e in errors)
    documented = _entry("`https://cdn.anything.example`, `'unsafe-inline'`")
    assert _errors(BASELINE_RELAXED, {"/*": documented}) == []


def test_a_site_wide_entry_over_a_strict_policy_is_drift():
    (error,) = _errors([{"for": "/*", "csp": "default-src 'self'"}], {"/*": _entry("none")})
    assert "the DAST gate" in error and error.endswith("Remove it")


def test_compare_flags_stale_doc_entry():
    issues = csp_exceptions._compare(
        rules=[],
        doc_entries={"/orphan": csp_exceptions._new_entry()},
        source_label="test",
    )
    assert any(i["severity"] == "error" and i["path"] == "/orphan" for i in issues)


def test_compare_clean_against_matching_doc(isolated_cwd):
    rules = [
        {"for": "/discuss", "csp": "script-src 'self' https://giscus.app"},
    ]
    doc = isolated_cwd / "csp.md"
    doc.write_text(CSP_DOC_MATCHES)
    doc_entries = csp_exceptions._parse_exceptions_doc(doc)
    issues = csp_exceptions._compare(rules, doc_entries, "test")
    # No errors; warnings only allowed if SRI is placeholder. SRI is real here.
    assert all(i["severity"] != "error" for i in issues)


def test_overall_status_fail_warn_pass():
    assert csp_exceptions._overall_status([{"severity": "error", "path": "/x", "message": "m"}]) == "❌ FAIL"
    assert csp_exceptions._overall_status([{"severity": "warn", "path": "/x", "message": "m"}]) == "⚠️ WARN"
    assert csp_exceptions._overall_status([]) == "✅ PASS"


def test_build_md_report_contains_status_and_source():
    md = csp_exceptions._build_md_report(
        [],
        {"doc_entries": 1, "headers_exceptions": 1, "source": "worker/headers.json", "format": "json"},
    )
    assert "✅ PASS" in md
    assert "worker/headers.json" in md
    assert "format: `json`" in md


def test_resolve_source_skip_when_unset(write_config):
    write_config("smoke:\n  og_image_path: /og-image.png\n")
    path, fmt, reason = csp_exceptions._resolve_source()
    assert path is None
    assert reason is not None


def test_resolve_source_skip_when_missing(write_config):
    write_config("headers:\n  source: missing/headers.json\n  format: json\n")
    path, fmt, reason = csp_exceptions._resolve_source()
    assert path == Path("missing/headers.json")
    assert "does not exist" in reason


def test_resolve_source_ok_when_present(isolated_cwd, write_config):
    headers = isolated_cwd / "headers.json"
    headers.write_text("[]")
    write_config("headers:\n  source: headers.json\n  format: json\n")
    path, fmt, reason = csp_exceptions._resolve_source()
    assert path == Path("headers.json")
    assert fmt == "json"
    assert reason is None


def _seed_csp_doc(text: str = CSP_DOC_MATCHES) -> None:
    target = Path("docs/security/CSP_EXCEPTIONS.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def test_run_skips_gracefully_when_no_source(isolated_cwd, capsys):
    rc = csp_exceptions.run()
    assert rc == 0
    assert "skipping" in capsys.readouterr().out


def test_run_returns_two_when_doc_missing(isolated_cwd, write_config, capsys):
    headers = isolated_cwd / "headers.json"
    headers.write_text(HEADERS_JSON_TWO_EXCEPTIONS)
    write_config("headers:\n  source: headers.json\n  format: json\n")
    rc = csp_exceptions.run()
    assert rc == 2
    assert "CSP_EXCEPTIONS.md not found" in capsys.readouterr().out


def test_run_returns_two_on_unknown_format(isolated_cwd, write_config, capsys):
    headers = isolated_cwd / "headers.json"
    headers.write_text("[]")
    write_config("headers:\n  source: headers.json\n  format: bogus\n")
    rc = csp_exceptions.run()
    assert rc == 2
    assert "Unknown headers.format" in capsys.readouterr().out


def test_run_returns_one_on_drift(isolated_cwd, write_config):
    headers = isolated_cwd / "headers.json"
    headers.write_text(HEADERS_JSON_TWO_EXCEPTIONS)
    write_config("headers:\n  source: headers.json\n  format: json\n")
    _seed_csp_doc("# CSP Exceptions\n\n## Exceptions\n\n(empty section)\n")
    rc = csp_exceptions.run()
    assert rc == 1
    report = _json.loads(csp_exceptions.REPORT_JSON.read_text())
    assert any(i["severity"] == "error" for i in report["issues"])


def test_run_clean_returns_zero(isolated_cwd, write_config):
    headers = isolated_cwd / "headers.json"
    headers.write_text(HEADERS_JSON_TWO_EXCEPTIONS)
    write_config("headers:\n  source: headers.json\n  format: json\n")
    _seed_csp_doc()
    rc = csp_exceptions.run()
    assert rc == 0
    report = _json.loads(csp_exceptions.REPORT_JSON.read_text())
    assert all(i["severity"] != "error" for i in report["issues"])


# ── headers.format: meta (#422) ──────────────────────────────────


def _built_site(root: Path, discuss_csp: str | None) -> None:
    for rel, csp in {"index.html": "default-src 'self'", "about.html": "default-src 'self'", "discuss/index.html": discuss_csp}.items():
        meta_page(root / "dist", rel, csp)


GISCUS_CSP = "default-src 'self'; script-src 'self' https://giscus.app; frame-src https://giscus.app"


def test_meta_source_flags_an_undocumented_relaxation(isolated_cwd, write_config):
    _built_site(isolated_cwd, GISCUS_CSP)
    write_config("headers:\n  source: dist\n  format: meta\n")
    _seed_csp_doc("# CSP Exceptions\n\n## Exceptions\n\n(empty section)\n")
    assert csp_exceptions.run() == 1
    report = _json.loads(csp_exceptions.REPORT_JSON.read_text())
    assert [i["path"] for i in report["issues"]] == ["/discuss/"]


def test_meta_source_passes_when_the_relaxation_is_documented(isolated_cwd, write_config):
    _built_site(isolated_cwd, GISCUS_CSP)
    write_config("headers:\n  source: dist\n  format: meta\n")
    _seed_csp_doc(CSP_DOC_MATCHES.replace("### `/discuss`", "### `/discuss/`"))
    assert csp_exceptions.run() == 0


def test_meta_source_warns_on_a_page_with_no_policy(isolated_cwd, write_config):
    _built_site(isolated_cwd, None)
    write_config("headers:\n  source: dist\n  format: meta\n")
    _seed_csp_doc("# CSP Exceptions\n\n## Exceptions\n\n(empty section)\n")
    assert csp_exceptions.run() == 0
    report = _json.loads(csp_exceptions.REPORT_JSON.read_text())
    assert [(i["severity"], i["path"]) for i in report["issues"]] == [("warn", "/discuss/")]


def test_meta_source_unbuilt_is_could_not_run_in_ci(isolated_cwd, write_config, monkeypatch, capsys):
    write_config("headers:\n  source: dist\n  format: meta\n")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert csp_exceptions.run() == 2
    assert "build the site" in capsys.readouterr().out


def test_meta_source_unbuilt_skips_locally(isolated_cwd, write_config, monkeypatch, capsys):
    write_config("headers:\n  source: dist\n  format: meta\n")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert csp_exceptions.run() == 0
    assert "build the site" in capsys.readouterr().out


def test_a_meta_source_with_no_pages_is_unbuilt(isolated_cwd, write_config, monkeypatch, capsys):
    Path("dist").mkdir()
    write_config("headers:\n  source: dist\n  format: meta\n")
    _seed_csp_doc()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert csp_exceptions.run() == 2
    assert "no HTML pages" in capsys.readouterr().out


def test_auto_treats_a_missing_extensionless_source_as_unbuilt_in_ci(isolated_cwd, write_config, monkeypatch, capsys):
    write_config("headers:\n  source: dist\n  format: auto\n")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert csp_exceptions.run() == 2
    assert "build the site" in capsys.readouterr().out


@pytest.mark.parametrize("fmt", ["auto", "json", "cloudflare-text"])
def test_a_missing_headers_file_is_could_not_run_in_ci(isolated_cwd, write_config, monkeypatch, capsys, fmt):
    """A renamed or deleted headers file used to switch the check off."""
    write_config(f"headers:\n  source: worker/headers.json\n  format: {fmt}\n")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert csp_exceptions.run() == 2
    out = capsys.readouterr().out
    assert "worker/headers.json does not exist" in out and "skipping" not in out


def test_a_missing_headers_file_is_a_noted_skip_locally(isolated_cwd, write_config, monkeypatch, capsys):
    write_config("headers:\n  source: dist/_headers\n  format: cloudflare-text\n")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert csp_exceptions.run() == 0
    assert "so skipping. In CI this is exit 2" in capsys.readouterr().out


@pytest.mark.parametrize(
    "payload,reason",
    [
        ('{"headers": [{"source": "/(.*)", "headers": []}]}', "not the array"),
        ('[{"for": "/x", "values": "nope"}]', "entry 0 is not"),
        ("[not json", "could not be read as its headers.format"),
    ],
)
def test_a_source_that_is_not_in_its_format_is_could_not_run(isolated_cwd, write_config, capsys, payload, reason):
    (isolated_cwd / "headers.json").write_text(payload)
    write_config("headers:\n  source: headers.json\n  format: json\n")
    _seed_csp_doc("# CSP Exceptions\n\n## Exceptions\n")
    assert csp_exceptions.run() == 2
    assert reason in capsys.readouterr().out


def test_run_fails_on_the_relaxations_the_old_parser_missed(isolated_cwd, write_config):
    (isolated_cwd / "headers.json").write_text(_json.dumps([
        {"for": "/*", "values": {"Content-Security-Policy": "default-src 'self'"}},
        {"for": "/embed", "values": {"content-security-policy": WIDE_OPEN}},
    ]))
    write_config("headers:\n  source: headers.json\n  format: json\n")
    _seed_csp_doc("# CSP Exceptions\n\n## Exceptions\n")
    assert csp_exceptions.run() == 1
