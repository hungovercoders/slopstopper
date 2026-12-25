"""Tests for the reliability:robots-txt check."""

from __future__ import annotations

import urllib.error

import pytest

from slopstopper.checks import _http, robots_txt


VALID_BODY = (
    "User-agent: *\n"
    "Allow: /\n"
    "\n"
    "Sitemap: https://slopstopper.dev/sitemap.xml\n"
    "Llms: https://slopstopper.dev/llms.txt\n"
)

DISALLOW_ALL_BODY = "User-agent: *\nDisallow: /\n\nSitemap: https://e.com/sitemap.xml\n"


# ── arg / config plumbing ────────────────────────────────────────


def test_parse_args_defaults():
    parsed = robots_txt._parse_args(None)
    assert parsed.url is None
    assert parsed.path is None
    assert parsed.check_links is False
    assert parsed.allow_disallow_all is False


def test_parse_args_explicit():
    parsed = robots_txt._parse_args(
        ["--url", "https://example.com", "--path", "/r.txt", "--check-links",
         "--allow-disallow-all"]
    )
    assert parsed.url == "https://example.com"
    assert parsed.path == "/r.txt"
    assert parsed.check_links is True
    assert parsed.allow_disallow_all is True


def test_resolve_url_prefers_flag(monkeypatch):
    monkeypatch.setenv("ROBOTS_TXT_TEST_URL", "https://from-env")
    assert robots_txt._resolve_url("https://from-flag") == "https://from-flag"


def test_resolve_url_falls_back_to_env(monkeypatch):
    monkeypatch.setenv("ROBOTS_TXT_TEST_URL", "https://from-env")
    assert robots_txt._resolve_url(None) == "https://from-env"


def test_resolve_path_defaults(monkeypatch):
    monkeypatch.delenv("ROBOTS_TXT_PATH", raising=False)
    assert robots_txt._resolve_path(None) == "/robots.txt"


def test_resolve_path_env_override(monkeypatch):
    monkeypatch.setenv("ROBOTS_TXT_PATH", "/custom.txt")
    assert robots_txt._resolve_path(None) == "/custom.txt"


# ── safety ───────────────────────────────────────────────────────


def test_require_safe_url_accepts_http():
    _http.require_safe_url("http://example.com", robots_txt._LABEL)
    _http.require_safe_url("https://example.com", robots_txt._LABEL)


def test_require_safe_url_rejects_file_scheme():
    with pytest.raises(ValueError, match="refuses scheme 'file'"):
        _http.require_safe_url("file:///etc/passwd", robots_txt._LABEL)


# ── robots.txt parsing ───────────────────────────────────────────


def test_global_directive_extracts_sitemaps():
    sitemaps = robots_txt._global_directive(VALID_BODY, "Sitemap")
    assert sitemaps == ["https://slopstopper.dev/sitemap.xml"]


def test_global_directive_is_case_insensitive():
    assert robots_txt._global_directive("sitemap: https://e.com/s.xml", "Sitemap") == [
        "https://e.com/s.xml"
    ]


def test_directive_strips_comments():
    assert robots_txt._directive("Disallow: /admin  # secret") == ("disallow", "/admin")


def test_blocks_all_true_for_wildcard_disallow_root():
    assert robots_txt._blocks_all_crawlers(DISALLOW_ALL_BODY) is True


def test_blocks_all_false_for_scoped_disallow():
    assert robots_txt._blocks_all_crawlers("User-agent: *\nDisallow: /admin\n") is False


def test_blocks_all_false_when_disallow_root_targets_other_agent():
    body = "User-agent: BadBot\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    assert robots_txt._blocks_all_crawlers(body) is False


def test_blocks_all_true_when_star_shares_group_with_other_agent():
    body = "User-agent: BadBot\nUser-agent: *\nDisallow: /\n"
    assert robots_txt._blocks_all_crawlers(body) is True


@pytest.mark.parametrize("pattern", ["/", "/*", "/**", "*"])
def test_blocks_all_true_for_every_spelling_of_everything(pattern):
    """Crawlers read `/*` and `*` as every path, the same as `/`."""
    assert robots_txt._blocks_all_crawlers(f"User-agent: *\nDisallow: {pattern}\n") is True


@pytest.mark.parametrize("pattern", ["", "/admin", "/*.pdf", "/*?", "/$"])
def test_blocks_all_false_for_a_pattern_that_is_not_everything(pattern):
    """An empty Disallow allows everything; the rest match only some paths."""
    assert robots_txt._blocks_all_crawlers(f"User-agent: *\nDisallow: {pattern}\n") is False


def test_a_byte_order_mark_does_not_hide_the_first_line(isolated_cwd, monkeypatch):
    """A file saved with a UTF-8 BOM is read by crawlers as if it had none.
    Left in, it hid the first `User-agent`, and the blanket Disallow under it."""
    import http.server
    import threading

    body = b"\xef\xbb\xbfUser-agent: *\nDisallow: /\nSitemap: https://example.com/sitemap.xml\n"

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
        assert robots_txt.run(["--url", f"http://127.0.0.1:{server.server_port}"]) == 1
    finally:
        server.shutdown()


# ── audit integration (mocked HTTP) ──────────────────────────────


def test_audit_pass_on_valid_body(monkeypatch):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", VALID_BODY))
    result = robots_txt._audit("https://example.com", "/robots.txt", False, False)
    assert result["status"] == "pass"
    assert result["issues"] == []
    assert result["sitemap_count"] == 1
    assert any("`Llms:` is not a robots.txt directive" in n for n in result["notes"])


def test_audit_fails_on_blanket_disallow(monkeypatch):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", DISALLOW_ALL_BODY))
    result = robots_txt._audit("https://example.com", "/robots.txt", False, False)
    assert result["status"] == "fail"
    assert any("de-indexes the entire site" in i for i in result["issues"])


def test_audit_allow_disallow_all_downgrades_to_note(monkeypatch):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", DISALLOW_ALL_BODY))
    result = robots_txt._audit(
        "https://example.com", "/robots.txt", False, allow_disallow_all=True
    )
    assert result["status"] == "pass"
    assert any("allowed by allow_disallow_all" in n for n in result["notes"])


def test_audit_fails_when_no_sitemap(monkeypatch):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", "User-agent: *\nAllow: /\n"))
    result = robots_txt._audit("https://example.com", "/robots.txt", False, False)
    assert result["status"] == "fail"
    assert any("No `Sitemap:`" in i for i in result["issues"])


def test_audit_fails_when_empty(monkeypatch):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", "   "))
    result = robots_txt._audit("https://example.com", "/robots.txt", False, False)
    assert result["status"] == "fail"
    assert any("empty" in i for i in result["issues"])


def test_audit_fails_when_unreachable(monkeypatch):
    def boom(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    monkeypatch.setattr(robots_txt, "_fetch", boom)
    result = robots_txt._audit("https://example.com", "/robots.txt", False, False)
    assert result["status"] == "fail"
    assert result["sitemap_count"] == 0
    assert any("not reachable" in i for i in result["issues"])


def test_audit_content_type_note(monkeypatch):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/html", VALID_BODY))
    result = robots_txt._audit("https://example.com", "/robots.txt", False, False)
    assert result["status"] == "pass"
    assert any("Content-Type" in n for n in result["notes"])


def test_a_body_without_llms_gets_no_llms_note(monkeypatch):
    body = "User-agent: *\nAllow: /\n\nSitemap: https://e.com/s.xml\n"
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", body))
    result = robots_txt._audit("https://example.com", "/robots.txt", False, allow_disallow_all=False)
    assert result["status"] == "pass"
    assert not any("Llms" in n for n in result["notes"])


def test_the_require_llms_knob_is_ignored_with_a_note(monkeypatch, write_config, capsys):
    """A retired knob never fails a run and never silently does nothing."""
    body = "User-agent: *\nAllow: /\n\nSitemap: https://e.com/s.xml\n"
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", body))
    write_config("reliability:\n  robots_txt:\n    require_llms: true\n")
    assert robots_txt.run(["--url", "https://example.com"]) == 0
    assert "require_llms is ignored" in capsys.readouterr().out


def test_audit_check_links_records_reachability(monkeypatch):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", VALID_BODY))
    monkeypatch.setattr(robots_txt, "_head_ok", lambda url: (True, "HTTP 200"))
    result = robots_txt._audit("https://example.com", "/robots.txt", check_links=True, allow_disallow_all=False)
    assert result["status"] == "pass"
    assert len(result["link_checks"]) == 1


def test_audit_check_links_notes_dead_link(monkeypatch):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", VALID_BODY))
    monkeypatch.setattr(robots_txt, "_head_ok", lambda url: (False, "HTTP 404"))
    result = robots_txt._audit("https://example.com", "/robots.txt", check_links=True, allow_disallow_all=False)
    # dead links are advisory, so it still passes
    assert result["status"] == "pass"
    assert any("not reachable" in n for n in result["notes"])


# ── report builders ──────────────────────────────────────────────


def test_build_markdown_report_pass():
    result = {
        "url": "https://example.com/robots.txt",
        "status": "pass",
        "issues": [],
        "notes": [],
        "sitemap_count": 1,
        "link_checks": [],
    }
    md = robots_txt._build_markdown_report(result)
    assert "✅ PASS" in md
    assert "https://example.com/robots.txt" in md


def test_build_markdown_report_fail():
    result = {
        "url": "https://example.com/robots.txt",
        "status": "fail",
        "issues": ["`User-agent: *` has a blanket `Disallow: /`, which de-indexes the entire site"],
        "notes": [],
        "sitemap_count": 0,
        "llms_count": 0,
        "link_checks": [],
    }
    md = robots_txt._build_markdown_report(result)
    assert "❌ FAIL" in md
    assert "de-indexes" in md


# ── end-to-end run() ─────────────────────────────────────────────


def test_run_returns_two_when_url_missing(monkeypatch, isolated_cwd, capsys):
    monkeypatch.delenv("ROBOTS_TXT_TEST_URL", raising=False)
    rc = robots_txt.run([])
    assert rc == 2
    assert "robots.txt target URL is required" in capsys.readouterr().out


def test_run_returns_zero_on_valid(monkeypatch, isolated_cwd, capsys):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", VALID_BODY))
    rc = robots_txt.run(["--url", "https://example.com"])
    assert rc == 0
    assert "healthy" in capsys.readouterr().out
    assert robots_txt.REPORT_DIR.joinpath("robots-txt-report.md").exists()
    assert robots_txt.REPORT_DIR.joinpath("robots-txt-report.json").exists()


def test_run_returns_one_on_failure(monkeypatch, isolated_cwd, capsys):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", DISALLOW_ALL_BODY))
    rc = robots_txt.run(["--url", "https://example.com"])
    assert rc == 1
    assert "Failures detected" in capsys.readouterr().out


def test_run_rejects_unsafe_url_scheme(monkeypatch, isolated_cwd, capsys):
    rc = robots_txt.run(["--url", "file:///etc/passwd"])
    assert rc == 2
    assert "refuses scheme 'file'" in capsys.readouterr().out


# ── AI agents ────────────────────────────────────────────────────

SITEMAP = "Sitemap: https://e.com/sitemap.xml\n"
OPEN = "User-agent: *\nAllow: /\n\n" + SITEMAP
# What a CDN's managed robots.txt prepends when its AI policies block.
MANAGED = (
    "User-Agent: *\nContent-signal: search=yes, ai-train=no, use=reference\nAllow: /\n\n"
    "User-agent: GPTBot\nDisallow: /\n\n"
    "User-agent: ClaudeBot\nDisallow: /\n\n"
    "User-agent: *\nDisallow: /private/\n\n" + SITEMAP
)


def _rows(body: str, extra=()) -> dict[str, dict]:
    return {row["agent"]: row for row in robots_txt._assess_agents(body, list(extra))}


def test_groups_split_on_a_user_agent_line_that_follows_a_rule():
    body = "User-agent: a\nUser-agent: b\nDisallow: /x\nUser-agent: c\nAllow: /\n"
    assert robots_txt._groups(body) == [
        (["a", "b"], [("disallow", "/x")]),
        (["c"], [("allow", "/")]),
    ]


def test_an_open_file_lets_every_known_agent_in():
    rows = _rows(OPEN)
    assert len(rows) == len(robots_txt.AI_AGENTS)
    assert not any(row["blocked"] for row in rows.values())
    assert {row["decided_by"] for row in rows.values()} == {"User-agent: *"}


def test_an_agent_named_in_its_own_group_obeys_that_group_not_the_wildcard():
    rows = _rows(MANAGED)
    assert rows["GPTBot"] == {"agent": "GPTBot", "use": "training", "blocked": True, "decided_by": "User-agent: GPTBot"}
    assert rows["ClaudeBot"]["blocked"] is True
    assert rows["Claude-User"] == {"agent": "Claude-User", "use": "answers", "blocked": False, "decided_by": "User-agent: *"}


def test_agent_names_compare_without_case():
    assert _rows("user-agent: gptbot\ndisallow: /\n")["GPTBot"]["blocked"] is True


def test_a_wildcard_disallow_shuts_out_every_agent_without_its_own_group():
    rows = _rows("User-agent: *\nDisallow: /\n\nUser-agent: GPTBot\nAllow: /\n")
    assert rows["GPTBot"]["blocked"] is False
    assert rows["ClaudeBot"]["blocked"] is True


def test_a_file_with_no_group_for_an_agent_has_no_rule_and_lets_it_in():
    rows = _rows("User-agent: Googlebot\nDisallow: /\n")
    assert rows["GPTBot"] == {"agent": "GPTBot", "use": "training", "blocked": False, "decided_by": "no rule"}


@pytest.mark.parametrize("rules, blocked", [
    ("Disallow: /\n", True),
    ("Disallow: /*\n", True),
    ("Disallow: /\nAllow: /\n", False),          # an equally specific Allow wins
    ("Disallow: /\nAllow: /public/\n", True),    # most of the site is still shut
    ("Disallow: /private/\n", False),
    ("Disallow:\n", False),
])
def test_what_counts_as_shut_out(rules, blocked):
    assert _rows("User-agent: GPTBot\n" + rules)["GPTBot"]["blocked"] is blocked


def test_groups_that_name_the_same_agent_twice_are_merged():
    body = "User-agent: GPTBot\nDisallow: /a\n\nUser-agent: GPTBot\nDisallow: /\n"
    assert _rows(body)["GPTBot"]["blocked"] is True


def test_extra_agents_are_assessed_and_default_to_answers():
    extra = robots_txt._extra_agents(["MyBot", "Scraper:training", " ", "gptbot"])
    assert extra == [("MyBot", "answers"), ("Scraper", "training"), ("gptbot", "answers")]
    rows = _rows("User-agent: MyBot\nDisallow: /\n", extra)
    assert rows["MyBot"]["blocked"] is True and rows["Scraper"]["use"] == "training"
    assert "gptbot" not in rows, "a listed agent is not assessed twice"


def _validate(body: str, **ai):
    return robots_txt._validate_body(200, "text/plain", body, False, ai)


def test_blocked_agents_fail_nothing_until_the_config_states_an_intent():
    issues, notes, parsed = _validate(MANAGED)
    assert issues == [] and notes == []
    assert parsed["content_signal"] == {"search": "yes", "ai-train": "no", "use": "reference"}


def test_allow_fails_on_an_agent_that_is_shut_out():
    issues, _, _ = _validate(MANAGED, training="allow", answers="allow")
    assert issues == [
        "2 AI training agent(s) are disallowed from the whole site (GPTBot, ClaudeBot), "
        "but reliability.robots_txt.ai_training is `allow`",
    ]


def test_block_fails_on_an_agent_that_is_let_in():
    issues, _, _ = _validate(MANAGED, training="block")
    assert len(issues) == 1
    assert issues[0].startswith("6 AI training agent(s) are not disallowed (Google-Extended, ")
    assert "GPTBot" not in issues[0]
    assert _validate(MANAGED, answers="block")[0][0].startswith("6 AI answers agent(s) are not disallowed")


def test_a_content_signal_that_contradicts_the_intent_is_a_note():
    _, notes, _ = _validate(MANAGED, training="allow")
    assert notes == ["`Content-Signal: ai-train=no` says the opposite of reliability.robots_txt.ai_training: `allow`"]
    assert _validate(MANAGED, training="block")[1] == []


def test_the_report_always_carries_the_agent_table(monkeypatch, isolated_cwd):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", MANAGED))
    assert robots_txt.run(["--url", "https://e.com"]) == 0
    report = robots_txt.REPORT_MD.read_text()
    assert "## AI agents" in report
    assert "2 of 14 known AI agents are disallowed from the whole site" in report
    assert "| `GPTBot` | training | 🚫 disallowed | `User-agent: GPTBot` |" in report
    assert "| `Claude-User` | answers | ✅ allowed | `User-agent: *` |" in report
    assert "**Content-Signal (`User-agent: *`):** search=yes, ai-train=no, use=reference" in report


def test_the_intent_comes_from_the_flag_then_the_config(monkeypatch, isolated_cwd, write_config, capsys):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", MANAGED))
    write_config("reliability:\n  robots_txt:\n    ai_training: allow\n    ai_extra_agents: [MyBot]\n")
    assert robots_txt.run(["--url", "https://e.com"]) == 1
    assert "- ❌ 2 AI training agent(s) are disallowed" in robots_txt.REPORT_MD.read_text()
    assert "| `MyBot` | answers |" in robots_txt.REPORT_MD.read_text()
    assert robots_txt.run(["--url", "https://e.com", "--ai-training", "ignore"]) == 0
    assert "2 of 15 known AI agents are disallowed: GPTBot, ClaudeBot" in capsys.readouterr().out


def test_an_intent_that_is_not_one_of_the_three_is_ignored_with_a_note(monkeypatch, isolated_cwd, write_config, capsys):
    monkeypatch.setattr(robots_txt, "_fetch", lambda url: (200, "text/plain", MANAGED))
    write_config("reliability:\n  robots_txt:\n    ai_training: yes-please\n")
    assert robots_txt.run(["--url", "https://e.com"]) == 0
    assert "'yes-please' is not one of allow, block, ignore" in capsys.readouterr().out
