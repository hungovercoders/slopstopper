"""Tests for the reliability:agent-markdown check.

Each test serves a small fake site through `_fetch`: a dict of URL to
`(status, content type, body)`, where a key ending ` [md]` is what the
URL answers when the request prefers markdown.
"""

from __future__ import annotations

import functools
import http.server
import json
import threading
import urllib.error

import pytest

from slopstopper.checks import _http, agent_markdown

BASE = "https://e.com"
TEXT = "Lanterns light the way home after dark, and this page says how. " * 6
PAGE = f"<html><head><title>Lanterns · Example</title>{{head}}</head><body><nav>Home Docs</nav><main><h1>Lanterns</h1><p>{TEXT}</p></main></body></html>"
MARKDOWN = f"# Lanterns\n\n{TEXT}\n"
SETTINGS = {"require": "false", "routes": agent_markdown.ROUTES, "min_share": 0.25, "max_tokens": 25000}


def _site(monkeypatch, pages: dict, headers: dict | None = None) -> list[tuple[str, str]]:
    """Serve `pages`; returns the list of (url, accept) requests made."""
    calls: list[tuple[str, str]] = []

    def fetch(url: str, accept: str = "text/html") -> _http.Response:
        calls.append((url, accept))
        wants_markdown = accept.startswith("text/markdown")
        hit = (pages.get(url + " [md]") if wants_markdown else None) or pages.get(url)
        if hit is None:
            return _http.Response(404, "", b"", url, {})
        if isinstance(hit, Exception):
            raise hit
        status, ctype, body = hit
        return _http.Response(status, ctype, body.encode(), url, (headers or {}).get(url, {}))

    monkeypatch.setattr(agent_markdown, "_fetch", fetch)
    return calls


def _html(head: str = "") -> tuple[int, str, str]:
    return 200, "text/html; charset=utf-8", PAGE.format(head=head)


def _check(path: str = "/guide.html", **overrides) -> dict:
    return agent_markdown._check_page(BASE, path, {**SETTINGS, **overrides})


# ── the three routes ─────────────────────────────────────────────


def test_content_negotiation_is_found_and_the_servers_token_count_is_used(monkeypatch):
    url = f"{BASE}/guide.html"
    calls = _site(
        monkeypatch,
        {url: _html(), url + " [md]": (200, "text/markdown; charset=utf-8", MARKDOWN)},
        headers={url: {"x-markdown-tokens": "321"}},
    )
    result = _check()
    assert (result["status"], result["route"], result["markdown_url"]) == ("pass", "negotiate", url)
    assert (result["tokens"], result["tokens_estimated"]) == (321, False)
    assert result["issues"] == [] and result["notes"] == []
    assert calls == [(url, "text/html"), (url, agent_markdown.NEGOTIATE_ACCEPT)], "nothing else is tried once one route answers"


def test_negotiation_needs_the_markdown_content_type(monkeypatch):
    """A server that ignores `Accept` answers with the HTML page."""
    url = f"{BASE}/guide.html"
    _site(monkeypatch, {url: _html(), url + " [md]": (200, "text/plain", MARKDOWN)})
    assert _check(routes=("negotiate",))["route"] is None


def test_a_link_in_the_head_is_followed_relative_to_the_page(monkeypatch):
    head = '<link rel="alternate" type="text/markdown" href="md/guide.md">'
    _site(monkeypatch, {f"{BASE}/docs/guide.html": _html(head), f"{BASE}/docs/md/guide.md": (200, "text/markdown", MARKDOWN)})
    result = _check("/docs/guide.html")
    assert (result["route"], result["markdown_url"], result["status"]) == ("link", f"{BASE}/docs/md/guide.md", "pass")
    assert result["tokens_estimated"] is True and result["tokens"] == -(-len(MARKDOWN) // 4)


@pytest.mark.parametrize("path, twin", [
    ("/guide.html", "/guide.html.md"),
    ("/guide.html", "/guide.md"),
    ("/guide", "/guide.md"),
    ("/docs/", "/docs/index.html.md"),
    ("/docs/", "/docs/index.md"),
    ("/", "/index.html.md"),
])
def test_a_twin_is_found_where_llmstxt_org_and_common_practice_put_it(monkeypatch, path, twin):
    _site(monkeypatch, {BASE + path: _html(), BASE + twin: (200, "text/markdown", MARKDOWN)})
    result = _check(path)
    assert (result["route"], result["markdown_url"], result["status"]) == ("twin", BASE + twin, "pass")


def test_twin_candidates_drop_the_query_and_fragment():
    assert agent_markdown._twin_candidates("https://e.com/a.html?x=1#top") == ["https://e.com/a.html.md", "https://e.com/a.md"]


def test_a_twin_served_as_plain_text_is_accepted_with_a_note(monkeypatch):
    _site(monkeypatch, {f"{BASE}/guide.html": _html(), f"{BASE}/guide.md": (200, "application/octet-stream", MARKDOWN)})
    result = _check()
    assert result["status"] == "pass"
    assert result["notes"] == ["The markdown version is served as 'application/octet-stream', not `text/markdown`"]


def test_only_the_configured_routes_are_tried(monkeypatch):
    url = f"{BASE}/guide.html"
    calls = _site(monkeypatch, {url: _html(), url + " [md]": (200, "text/markdown", MARKDOWN)})
    assert _check(routes=("twin",))["route"] is None
    assert (url, agent_markdown.NEGOTIATE_ACCEPT) not in calls


# ── a page that offers none ──────────────────────────────────────


def test_a_page_without_markdown_is_a_note_by_default(monkeypatch):
    _site(monkeypatch, {f"{BASE}/guide.html": _html()})
    result = _check()
    assert (result["status"], result["route"], result["issues"]) == ("pass", None, [])
    assert result["notes"] == [
        "No markdown version: `Accept: text/markdown` was answered with HTML; "
        'the page has no `<link rel="alternate" type="text/markdown">`; no `.md` twin answered',
    ]


@pytest.mark.parametrize("require, base, fails", [
    ("true", "https://e.com", True),
    ("true", "http://localhost:8080", True),
    ("deployed", "https://e.com", True),
    ("deployed", "http://localhost:8080", False),   # a CDN's conversion cannot be seen on a local build
    ("deployed", "http://127.0.0.1:3000", False),
    ("false", "https://e.com", False),
])
def test_require_decides_whether_a_missing_markdown_version_fails(monkeypatch, require, base, fails):
    _site(monkeypatch, {f"{base}/": _html()})
    result = agent_markdown._check_page(base, "/", {**SETTINGS, "require": require})
    assert (result["status"] == "fail") is fails
    assert bool(result["issues"]) is fails and bool(result["notes"]) is not fails


def test_a_single_page_apps_fallback_is_not_a_twin(monkeypatch):
    """An app that answers every path with its index page returns 200 for
    `/guide.md` too. HTML is not markdown, whatever the URL ends in."""
    shell = _html()
    _site(monkeypatch, {f"{BASE}/guide.html": shell, f"{BASE}/guide.html.md": shell, f"{BASE}/guide.md": shell})
    assert _check()["route"] is None


def test_html_served_with_a_markdown_content_type_is_not_markdown(monkeypatch):
    url = f"{BASE}/guide.html"
    _site(monkeypatch, {url: _html(), url + " [md]": (200, "text/markdown", "<!DOCTYPE html><html><body>hi</body></html>")})
    assert _check(routes=("negotiate",))["route"] is None


# ── what is offered must work, whatever `require` says ───────────


@pytest.mark.parametrize("target, got", [
    (None, "HTTP 404"),
    ((200, "text/html", "<html><body>not found page</body></html>"), "an HTML page"),
    ((200, "text/markdown", "  \n"), "an empty body"),
    ((500, "text/plain", "boom"), "HTTP 500"),
])
def test_a_link_that_names_nothing_readable_fails(monkeypatch, target, got):
    head = '<link rel="alternate" type="text/markdown" href="/guide.md">'
    pages = {f"{BASE}/guide.html": _html(head)}
    if target:
        pages[f"{BASE}/guide.md"] = target
    _site(monkeypatch, pages)
    result = _check()
    assert result["status"] == "fail"
    assert result["issues"] == [f'`<link rel="alternate" type="text/markdown">` names `/guide.md`, which returned {got}']


def test_a_link_to_something_that_is_not_http_fails_without_a_request(monkeypatch):
    head = '<link rel="alternate" type="text/markdown" href="file:///etc/passwd">'
    calls = _site(monkeypatch, {f"{BASE}/guide.html": _html(head)})
    result = _check(routes=("link",))
    assert result["issues"] == ['`<link rel="alternate" type="text/markdown">` names `file:///etc/passwd`, which is not an http(s) URL']
    assert len(calls) == 1


def test_markdown_for_another_page_fails_on_the_heading(monkeypatch):
    other = "# Welcome\n\n" + "A different page entirely, with plenty to say for itself. " * 8
    _site(monkeypatch, {f"{BASE}/guide.html": _html(), f"{BASE}/guide.md": (200, "text/markdown", other)})
    result = _check()
    assert result["status"] == "fail"
    assert result["issues"] == ["The markdown version does not contain the page's heading ('Lanterns'): it is not this page"]


def test_the_heading_is_matched_through_markdown_formatting(monkeypatch):
    page = _html()[2].replace("<h1>Lanterns</h1>", "<h1>Stop the <em>slop</em>.</h1>")
    md = f"# Stop the *slop*.\n\n{TEXT}\n"
    _site(monkeypatch, {f"{BASE}/guide.html": (200, "text/html", page), f"{BASE}/guide.md": (200, "text/markdown", md)})
    assert _check()["issues"] == []


def test_a_page_with_no_h1_is_not_held_to_its_title(monkeypatch):
    page = _html()[2].replace("<h1>Lanterns</h1>", "")
    _site(monkeypatch, {f"{BASE}/guide.html": (200, "text/html", page), f"{BASE}/guide.md": (200, "text/markdown", TEXT)})
    assert _check()["issues"] == []


def test_a_husk_fails_on_the_share_of_text_it_carries(monkeypatch):
    """What a conversion of an empty shell, or a stub, looks like."""
    _site(monkeypatch, {f"{BASE}/guide.html": _html(), f"{BASE}/guide.md": (200, "text/markdown", "# Lanterns\n\nSee the site.\n")})
    result = _check()
    assert result["status"] == "fail" and len(result["issues"]) == 1
    assert result["issues"][0].startswith("The markdown version carries 20 characters against the page's 320 (6%, ")
    assert "floor 25%): most of the page is missing from it" in result["issues"][0]
    assert _check(min_share=0.0)["issues"] == []


def test_the_share_is_measured_against_main_not_the_whole_page(monkeypatch):
    _site(monkeypatch, {f"{BASE}/guide.html": _html(), f"{BASE}/guide.md": (200, "text/markdown", MARKDOWN)})
    result = _check()
    main_chars = len(("Lanterns" + TEXT).replace(" ", ""))
    assert result["page_chars"] == main_chars and result["share"] == pytest.approx(1.0, abs=0.05)


def test_a_heavy_page_is_a_note_not_a_failure(monkeypatch):
    big = "# Lanterns\n\n" + TEXT * 40
    _site(monkeypatch, {f"{BASE}/guide.html": _html(), f"{BASE}/guide.md": (200, "text/markdown", big)})
    result = _check(max_tokens=1000)
    assert result["status"] == "pass"
    assert len(result["notes"]) == 1 and "tokens, over the 1,000 noted as heavy" in result["notes"][0]
    assert _check(max_tokens=0)["notes"] == []


# ── the page itself ──────────────────────────────────────────────


def test_a_page_that_is_not_there_fails(monkeypatch):
    _site(monkeypatch, {})
    result = _check()
    assert (result["status"], result["issues"]) == ("fail", ["HTTP status 404"])


def test_a_page_that_cannot_be_reached_is_an_error_row(monkeypatch):
    _site(monkeypatch, {f"{BASE}/guide.html": urllib.error.URLError("connection refused")})
    result = _check()
    assert result["status"] == "error" and result["issues"][0].startswith("Failed to fetch: URLError")


def test_fetch_returns_an_http_error_as_a_status(monkeypatch):
    def refuse(*args, **kwargs):
        raise urllib.error.HTTPError("https://e.com/x.md", 404, "Not Found", {}, None)

    monkeypatch.setattr(_http, "open_url", refuse)
    response = agent_markdown._fetch("https://e.com/x.md", "text/markdown")
    assert (response.status, response.text) == (404, "")


# ── settings ─────────────────────────────────────────────────────


def test_pages_come_from_the_flag_the_environment_its_own_list_then_the_seo_list(monkeypatch, isolated_cwd, write_config):
    monkeypatch.delenv("AGENT_MARKDOWN_PAGES", raising=False)
    assert agent_markdown._resolve_pages(None) == ["/"]
    write_config("pages:\n  seo: /,/a\n")
    assert agent_markdown._resolve_pages(None) == ["/", "/a"]
    write_config("pages:\n  seo: /,/a\n  agent_markdown: /docs\n")
    assert agent_markdown._resolve_pages(None) == ["/docs"]
    monkeypatch.setenv("AGENT_MARKDOWN_PAGES", "/env, /other")
    assert agent_markdown._resolve_pages(None) == ["/env", "/other"]
    assert agent_markdown._resolve_pages("/flag") == ["/flag"]


def test_require_reads_a_yaml_boolean_and_the_word_deployed(monkeypatch, isolated_cwd, write_config, capsys):
    monkeypatch.delenv("AGENT_MARKDOWN_REQUIRE", raising=False)
    assert agent_markdown._resolve_require(None) == "false"
    write_config("reliability:\n  agent_markdown:\n    require: true\n")
    assert agent_markdown._resolve_require(None) == "true"
    write_config("reliability:\n  agent_markdown:\n    require: deployed\n")
    assert agent_markdown._resolve_require(None) == "deployed"
    monkeypatch.setenv("AGENT_MARKDOWN_REQUIRE", "false")
    assert agent_markdown._resolve_require(None) == "false"
    assert agent_markdown._resolve_require("true") == "true"
    monkeypatch.setenv("AGENT_MARKDOWN_REQUIRE", "always")
    assert agent_markdown._resolve_require(None) == "false"
    assert "'always' is not one of false, true, deployed" in capsys.readouterr().out


def test_routes_keep_their_order_and_drop_what_is_not_a_route(isolated_cwd, write_config, capsys):
    assert agent_markdown._resolve_routes(None) == agent_markdown.ROUTES
    assert agent_markdown._resolve_routes("twin, negotiate,twin") == ("twin", "negotiate")
    write_config("reliability:\n  agent_markdown:\n    routes: [link, sitemap]\n")
    assert agent_markdown._resolve_routes(None) == ("link",)
    assert "ignoring sitemap" in capsys.readouterr().out
    assert agent_markdown._resolve_routes("nonsense") == agent_markdown.ROUTES


def test_numbers_fall_back_to_their_default_when_unreadable(isolated_cwd, write_config, capsys):
    write_config("reliability:\n  agent_markdown:\n    min_share: 0.5\n    max_tokens: lots\n")
    settings = agent_markdown._settings(agent_markdown._parse_args([]))
    assert settings["min_share"] == 0.5 and settings["max_tokens"] == 25000
    assert "max_tokens: 'lots' is not a number" in capsys.readouterr().out


# ── run ──────────────────────────────────────────────────────────


def test_run_returns_two_without_a_url(monkeypatch, isolated_cwd, capsys):
    monkeypatch.delenv("AGENT_MARKDOWN_TEST_URL", raising=False)
    assert agent_markdown.run([]) == 2
    assert "target URL is required" in capsys.readouterr().out


def test_run_refuses_a_url_that_is_not_http(monkeypatch, isolated_cwd):
    assert agent_markdown.run(["--url", "file:///etc/passwd"]) == 2


def test_run_passes_a_site_that_offers_nothing_and_says_so(monkeypatch, isolated_cwd, capsys):
    monkeypatch.delenv("AGENT_MARKDOWN_REQUIRE", raising=False)
    _site(monkeypatch, {f"{BASE}/": _html(), f"{BASE}/a.html": _html()})
    assert agent_markdown.run(["--url", BASE, "--pages", "/,/a.html"]) == 0
    assert "No page offers a markdown version; nothing offered is broken" in capsys.readouterr().out
    report = agent_markdown.REPORT_MD.read_text()
    assert "**Pages offering markdown:** 0 of 2 (a page without one is a note: `require: false`)" in report
    assert "| ✅ `https://e.com/` | none | | | |" in report
    assert report.count("offer no markdown version") == 1, "said once, not once a page"
    assert (
        "- ⚠️  2 page(s) offer no markdown version: `Accept: text/markdown` was answered with HTML; "
        'the page has no `<link rel="alternate" type="text/markdown">`; no `.md` twin answered'
    ) in report
    assert "## https://e.com/" not in report


def test_run_fails_the_same_site_once_markdown_is_required(monkeypatch, isolated_cwd):
    _site(monkeypatch, {f"{BASE}/": _html()})
    assert agent_markdown.run(["--url", BASE, "--pages", "/", "--require", "true"]) == 1
    report = agent_markdown.REPORT_MD.read_text()
    assert "- ❌ No markdown version:" in report and "(a page without one fails: `require: true`)" in report


def test_run_reports_each_page_and_the_json_carries_the_facts(monkeypatch, isolated_cwd, capsys):
    monkeypatch.delenv("AGENT_MARKDOWN_REQUIRE", raising=False)
    _site(monkeypatch, {
        f"{BASE}/": _html(), f"{BASE}/index.html.md": (200, "text/markdown", MARKDOWN),
        f"{BASE}/b.html": _html(), f"{BASE}/b.md": (200, "text/markdown", "# Lanterns\n\nstub\n"),
    })
    assert agent_markdown.run(["--url", BASE, "--pages", "/,/b.html"]) == 1
    out = capsys.readouterr().out
    assert "✅ https://e.com/  (twin, ~" in out and "❌ https://e.com/b.html  (twin, ~" in out
    data = json.loads(agent_markdown.REPORT_JSON.read_text())
    assert data["overall"] == "fail" and data["required"] is False
    assert data["summary"]["pages"] == 2 and data["summary"]["offered"] == 2 and data["summary"]["failed"] == 1
    assert data["pages"][0]["route"] == "twin" and data["pages"][0]["markdown_url"] == "https://e.com/index.html.md"
    report = agent_markdown.REPORT_MD.read_text()
    assert "| ✅ `https://e.com/` | `https://e.com/index.html.md` | twin | ~" in report
    assert "## https://e.com/b.html" in report and "- ❌ The markdown version carries" in report


# ── against a real server ────────────────────────────────────────


@pytest.fixture
def served(tmp_path):
    """`tmp_path/site` over HTTP from a stdlib server; yields (root, base URL)."""
    root = tmp_path / "site"
    root.mkdir()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield root, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_twins_and_a_link_are_found_over_real_http(served, isolated_cwd, monkeypatch):
    monkeypatch.delenv("AGENT_MARKDOWN_REQUIRE", raising=False)
    root, base = served
    (root / "index.html").write_text(PAGE.format(head=""))
    (root / "index.html.md").write_text(MARKDOWN)
    (root / "linked.html").write_text(PAGE.format(head='<link rel="alternate" type="text/markdown" href="md/linked.txt">'))
    (root / "md").mkdir()
    (root / "md" / "linked.txt").write_text(MARKDOWN)
    (root / "bare.html").write_text(PAGE.format(head=""))
    (root / "dead.html").write_text(PAGE.format(head='<link rel="alternate" type="text/markdown" href="gone.md">'))

    assert agent_markdown.run([base, "--pages", "/,/linked.html,/bare.html"]) == 0
    pages = {p["url"].removeprefix(base): p for p in json.loads(agent_markdown.REPORT_JSON.read_text())["pages"]}
    assert (pages["/"]["route"], pages["/"]["markdown_url"]) == ("twin", f"{base}/index.html.md")
    assert (pages["/linked.html"]["route"], pages["/linked.html"]["markdown_url"]) == ("link", f"{base}/md/linked.txt")
    assert pages["/bare.html"]["route"] is None and pages["/bare.html"]["notes"]

    assert agent_markdown.run([base, "--pages", "/dead.html"]) == 1
    assert "names `gone.md`, which returned HTTP 404" in agent_markdown.REPORT_MD.read_text()
    # A local build is not held to `deployed`; the same site is, under `true`.
    assert agent_markdown.run([base, "--pages", "/bare.html", "--require", "deployed"]) == 0
    assert agent_markdown.run([base, "--pages", "/bare.html", "--require", "true"]) == 1
