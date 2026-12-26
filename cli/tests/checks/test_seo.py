"""Tests for the reliability:seo check (in-CLI implementation, lifted
from .ss/scripts/check-seo-metatags.py)."""

from __future__ import annotations

import pytest

from slopstopper.checks import _http, seo


# ── arg / config plumbing ────────────────────────────────────────


def test_parse_args_defaults():
    parsed = seo._parse_args(None)
    assert parsed.url is None
    assert parsed.pages is None
    assert parsed.no_require_og_image is False
    assert parsed.no_verify_og_image is False
    assert parsed.og_image_base is None


def test_parse_args_explicit():
    parsed = seo._parse_args([
        "--url", "https://example.com",
        "--pages", "/,/blog",
        "--no-require-og-image",
        "--no-verify-og-image",
        "--og-image-base", "http://localhost:8080",
    ])
    assert parsed.url == "https://example.com"
    assert parsed.pages == "/,/blog"
    assert parsed.no_require_og_image is True
    assert parsed.no_verify_og_image is True
    assert parsed.og_image_base == "http://localhost:8080"


def test_env_enabled_defaults_on_and_honours_off_values(monkeypatch):
    monkeypatch.delenv("SEO_VERIFY_OG_IMAGE", raising=False)
    assert seo._env_enabled("SEO_VERIFY_OG_IMAGE") is True
    for off in ("0", "false", "No", " off "):
        monkeypatch.setenv("SEO_VERIFY_OG_IMAGE", off)
        assert seo._env_enabled("SEO_VERIFY_OG_IMAGE") is False
    monkeypatch.setenv("SEO_VERIFY_OG_IMAGE", "1")
    assert seo._env_enabled("SEO_VERIFY_OG_IMAGE") is True


def test_resolve_url_prefers_flag(monkeypatch):
    monkeypatch.setenv("SEO_TEST_URL", "https://from-env")
    assert seo._resolve_url("https://from-flag") == "https://from-flag"


def test_resolve_url_falls_back_to_env(monkeypatch):
    monkeypatch.setenv("SEO_TEST_URL", "https://from-env")
    assert seo._resolve_url(None) == "https://from-env"


def test_resolve_url_none_when_neither_set(monkeypatch):
    monkeypatch.delenv("SEO_TEST_URL", raising=False)
    assert seo._resolve_url(None) is None


def test_discover_pages_defaults_to_root_when_unconfigured(isolated_cwd):
    assert seo._discover_pages() == "/"


def test_discover_pages_returns_joined_paths(monkeypatch, isolated_cwd):
    monkeypatch.setattr(seo.discovery, "discover", lambda check, event: ["/", "/blog"])
    assert seo._discover_pages() == "/,/blog"


def test_resolve_pages_prefers_flag(monkeypatch, isolated_cwd):
    monkeypatch.setenv("SEO_PAGES", "/should-not-use")
    monkeypatch.setattr(seo.discovery, "discover", lambda check, event: ["/from-discover"])
    assert seo._resolve_pages("/from-flag,/x") == ["/from-flag", "/x"]


def test_resolve_pages_falls_back_to_env(monkeypatch, isolated_cwd):
    monkeypatch.setenv("SEO_PAGES", "/from-env,/y")
    assert seo._resolve_pages(None) == ["/from-env", "/y"]


def test_resolve_pages_uses_discovery_when_no_flag_or_env(monkeypatch, isolated_cwd):
    monkeypatch.delenv("SEO_PAGES", raising=False)
    monkeypatch.setattr(seo.discovery, "discover", lambda check, event: ["/blog"])
    assert seo._resolve_pages(None) == ["/blog"]


def test_resolve_pages_defaults_to_root(monkeypatch, isolated_cwd):
    monkeypatch.delenv("SEO_PAGES", raising=False)
    monkeypatch.setattr(seo.discovery, "discover", lambda check, event: [])
    assert seo._resolve_pages(None) == ["/"]


# ── safety ───────────────────────────────────────────────────────


def test_require_safe_url_accepts_http():
    _http.require_safe_url("http://example.com", seo._LABEL)
    _http.require_safe_url("https://example.com", seo._LABEL)


def test_require_safe_url_rejects_file_scheme():
    with pytest.raises(ValueError, match="refuses scheme 'file'"):
        _http.require_safe_url("file:///etc/passwd", seo._LABEL)


def test_require_safe_url_rejects_ftp_scheme():
    with pytest.raises(ValueError, match="refuses scheme 'ftp'"):
        _http.require_safe_url("ftp://example.com", seo._LABEL)


# ── HTML parsing ─────────────────────────────────────────────────


def test_head_parser_captures_title_and_meta():
    parser = seo.HeadParser()
    parser.feed(
        '<html><head>'
        '<title>Hello</title>'
        '<meta name="description" content="A site">'
        '<meta property="og:title" content="Hello OG">'
        '<link rel="canonical" href="https://example.com/">'
        '</head><body>ignored</body></html>'
    )
    assert parser.title == "Hello"
    assert any(m.get("name") == "description" for m in parser.metas)
    assert any(link.get("rel") == "canonical" for link in parser.links)


def test_head_parser_ignores_body_content():
    parser = seo.HeadParser()
    parser.feed(
        '<html><head><title>X</title></head>'
        '<body><meta name="evil" content="injection"></body></html>'
    )
    assert not any(m.get("name") == "evil" for m in parser.metas)


def test_get_meta_returns_content():
    metas = [{"name": "description", "content": "ok"}]
    assert seo._get_meta(metas, "name", "description") == "ok"


def test_get_meta_returns_none_when_absent():
    assert seo._get_meta([], "name", "description") is None


def test_get_meta_is_case_insensitive():
    metas = [{"name": "Description", "content": "ok"}]
    assert seo._get_meta(metas, "name", "description") == "ok"


def test_get_link_returns_href():
    links = [{"rel": "canonical", "href": "https://example.com/"}]
    assert seo._get_link(links, "canonical") == "https://example.com/"


# ── validation ───────────────────────────────────────────────────


def _empty_tags() -> dict[str, str]:
    return {k: "" for k in [
        "title", "description", "canonical", "viewport",
        "og:type", "og:title", "og:description", "og:url", "og:image",
        "twitter:card", "twitter:title", "twitter:description", "twitter:image",
    ]}


def test_validate_core_tags_flags_missing():
    issues: list[str] = []
    notes: list[str] = []
    seo._validate_core_tags(_empty_tags(), issues, notes)
    assert "Missing <title>" in issues
    assert "Missing <meta name=\"description\">" in issues
    assert "Missing <meta name=\"viewport\">" in issues
    assert "Missing <link rel=\"canonical\">" in issues


def test_validate_core_tags_warns_long_title():
    tags = _empty_tags()
    tags["title"] = "x" * 100
    tags["description"] = "short"
    tags["viewport"] = "width=device-width"
    tags["canonical"] = "https://example.com/"
    issues: list[str] = []
    notes: list[str] = []
    seo._validate_core_tags(tags, issues, notes)
    assert issues == []
    assert any("title> is 100 chars" in n for n in notes)


def test_validate_open_graph_tags_requires_og_image_when_flagged():
    tags = _empty_tags()
    issues: list[str] = []
    seo._validate_open_graph_tags(tags, issues, require_og_image=True)
    assert "Missing og:image" in issues


def test_validate_open_graph_tags_skips_og_image_when_disabled():
    tags = _empty_tags()
    tags["og:title"] = "x"
    tags["og:description"] = "x"
    tags["og:type"] = "website"
    tags["og:url"] = "https://example.com/"
    issues: list[str] = []
    seo._validate_open_graph_tags(tags, issues, require_og_image=False)
    assert "Missing og:image" not in issues


def test_validate_twitter_tags_warns_unknown_card():
    tags = _empty_tags()
    tags["twitter:card"] = "weird"
    tags["twitter:title"] = "x"
    tags["twitter:description"] = "x"
    tags["twitter:image"] = "x"
    issues: list[str] = []
    notes: list[str] = []
    seo._validate_twitter_tags(tags, issues, notes, require_og_image=True)
    assert "Missing twitter:card" not in issues
    assert any("twitter:card is 'weird'" in n for n in notes)


# ── og:image origin rewriting ────────────────────────────────────


def test_rewrite_origin_preserves_path_query():
    out = seo._rewrite_origin(
        "https://prod.example.com/og.png?v=1",
        "http://localhost:8080",
    )
    assert out == "http://localhost:8080/og.png?v=1"


def test_maybe_rewrite_no_base_returns_original():
    url, rewritten = seo._maybe_rewrite_og_image("https://prod.example.com/og.png", None)
    assert url == "https://prod.example.com/og.png"
    assert rewritten is False


def test_maybe_rewrite_same_origin_returns_original():
    url, rewritten = seo._maybe_rewrite_og_image(
        "https://prod.example.com/og.png",
        "https://prod.example.com",
    )
    assert rewritten is False


def test_maybe_rewrite_different_origin_rewrites():
    url, rewritten = seo._maybe_rewrite_og_image(
        "https://prod.example.com/og.png",
        "http://localhost:8080",
    )
    assert url == "http://localhost:8080/og.png"
    assert rewritten is True


# ── check_page integration (mocked HTTP) ─────────────────────────


# A page with something to read, so the served-content floor is met.
_BODY = "<body><main><h1>Hi</h1><p>" + "A sentence of real page content. " * 12 + "</p></main></body>"


def _fake_fetch_ok(url):
    return (
        200,
        "text/html; charset=utf-8",
        '<html><head>'
        '<title>Hi</title>'
        '<meta name="description" content="A page">'
        '<meta name="viewport" content="width=device-width">'
        '<link rel="canonical" href="https://example.com/">'
        '<meta property="og:title" content="t">'
        '<meta property="og:description" content="d">'
        '<meta property="og:type" content="website">'
        '<meta property="og:url" content="https://example.com/">'
        '<meta property="og:image" content="https://example.com/og.png">'
        '<meta name="twitter:card" content="summary_large_image">'
        '<meta name="twitter:title" content="t">'
        '<meta name="twitter:description" content="d">'
        '<meta name="twitter:image" content="https://example.com/og.png">'
        '</head>' + _BODY + '</html>',
    )


def test_check_page_returns_pass_when_all_tags_present(monkeypatch):
    monkeypatch.setattr(seo, "_fetch", _fake_fetch_ok)
    monkeypatch.setattr(seo, "_head_ok", lambda url: (True, "image/png"))
    result = seo._check_page(
        "https://example.com", "/", require_og_image=True, verify_og_image=True
    )
    assert result["status"] == "pass"
    assert result["issues"] == []


def test_check_page_returns_fail_on_missing_tags(monkeypatch):
    def fake_empty(url):
        return 200, "text/html", "<html><head></head></html>"

    monkeypatch.setattr(seo, "_fetch", fake_empty)
    monkeypatch.setattr(seo, "_head_ok", lambda url: (True, "image/png"))
    result = seo._check_page(
        "https://example.com", "/", require_og_image=True, verify_og_image=False
    )
    assert result["status"] == "fail"
    assert any("Missing <title>" in i for i in result["issues"])


def test_check_page_returns_error_on_fetch_failure(monkeypatch):
    import urllib.error

    def boom(url):
        raise urllib.error.URLError("nope")

    monkeypatch.setattr(seo, "_fetch", boom)
    result = seo._check_page(
        "https://example.com", "/", require_og_image=True, verify_og_image=False
    )
    assert result["status"] == "error"
    assert any("Failed to fetch" in i for i in result["issues"])


# ── report builders ──────────────────────────────────────────────


def test_build_markdown_report_clean():
    result = {
        "url": "https://example.com/",
        "status": "pass",
        "issues": [],
        "notes": [],
        "tags": _empty_tags(),
        "image_check": None,
    }
    md = seo._build_markdown_report([result], "https://example.com", overall_pass=True)
    assert "✅ PASS" in md
    assert "https://example.com/" in md


def test_build_markdown_report_with_failures():
    result = {
        "url": "https://example.com/",
        "status": "fail",
        "issues": ["Missing <title>"],
        "notes": [],
        "tags": _empty_tags(),
        "image_check": None,
    }
    md = seo._build_markdown_report([result], "https://example.com", overall_pass=False)
    assert "❌ FAIL" in md
    assert "Missing <title>" in md


# ── end-to-end run() ─────────────────────────────────────────────


def test_run_returns_two_when_url_missing(monkeypatch, isolated_cwd, capsys):
    monkeypatch.delenv("SEO_TEST_URL", raising=False)
    rc = seo.run([])
    assert rc == 2
    assert "SEO target URL is required" in capsys.readouterr().out


def test_run_returns_zero_when_all_pages_pass(monkeypatch, isolated_cwd, capsys):
    monkeypatch.setattr(seo, "_fetch", _fake_fetch_ok)
    monkeypatch.setattr(seo, "_head_ok", lambda url: (True, "image/png"))
    monkeypatch.setattr(seo, "_discover_pages", lambda: None)
    rc = seo.run(["--url", "https://example.com"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "All pages pass" in out
    assert seo.REPORT_DIR.joinpath("seo-metatags-report.md").exists()
    assert seo.REPORT_DIR.joinpath("seo-metatags-report.json").exists()


def test_run_allows_missing_og_images_when_disabled_by_environment(monkeypatch, isolated_cwd):
    monkeypatch.setenv("SEO_REQUIRE_OG_IMAGE", "0")
    monkeypatch.setenv("SEO_VERIFY_OG_IMAGE", "0")
    html = _fake_fetch_ok("https://example.com")[2].replace(
        '<meta property="og:image" content="https://example.com/og.png">', ""
    ).replace(
        '<meta name="twitter:image" content="https://example.com/og.png">', ""
    )
    monkeypatch.setattr(seo, "_fetch", lambda url: (200, "text/html", html))
    monkeypatch.setattr(seo, "_discover_pages", lambda: None)
    assert seo.run(["--url", "https://example.com"]) == 0


def test_run_skips_og_image_head_request_when_disabled_by_environment(monkeypatch, isolated_cwd):
    monkeypatch.setenv("SEO_VERIFY_OG_IMAGE", "0")
    monkeypatch.setattr(seo, "_fetch", _fake_fetch_ok)
    monkeypatch.setattr(seo, "_head_ok", lambda url: pytest.fail(f"unexpected HEAD request: {url}"))
    monkeypatch.setattr(seo, "_discover_pages", lambda: None)
    assert seo.run(["--url", "https://example.com"]) == 0


def test_run_returns_one_when_pages_fail(monkeypatch, isolated_cwd, capsys):
    def fake_empty(url):
        return 200, "text/html", "<html><head></head></html>"

    monkeypatch.setattr(seo, "_fetch", fake_empty)
    monkeypatch.setattr(seo, "_head_ok", lambda url: (True, "image/png"))
    monkeypatch.setattr(seo, "_discover_pages", lambda: None)
    rc = seo.run(["--url", "https://example.com"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "Failures detected" in out


def test_run_rejects_unsafe_url_scheme(monkeypatch, isolated_cwd, capsys):
    monkeypatch.setattr(seo, "_discover_pages", lambda: None)
    rc = seo.run(["--url", "file:///etc/passwd"])
    assert rc == 2
    assert "refuses scheme 'file'" in capsys.readouterr().out


def test_run_threads_og_image_base(monkeypatch, isolated_cwd):
    captured: dict = {}

    def fake_head(url):
        captured.setdefault("urls", []).append(url)
        return True, "image/png"

    monkeypatch.setattr(seo, "_fetch", _fake_fetch_ok)
    monkeypatch.setattr(seo, "_head_ok", fake_head)
    monkeypatch.setattr(seo, "_discover_pages", lambda: None)
    rc = seo.run([
        "--url", "https://example.com",
        "--og-image-base", "http://localhost:8080",
    ])
    assert rc == 0
    # og:image was https://example.com/og.png; should have been rewritten
    assert any("localhost:8080" in u for u in captured["urls"])


@pytest.mark.parametrize("og_image", ["data:image/png;base64,AA", "ftp://cdn.example/og.png"])
def test_a_non_http_og_image_is_a_finding_not_a_crash(og_image):
    """The scheme guard raises ValueError; for an og:image that is "not
    reachable" and is reported on the page. It is not a reason the check can't run."""
    ok, detail = seo._head_ok(og_image)
    assert ok is False
    assert "refuses scheme" in detail


# ── valid pages that failed, and broken tags that passed ─────────

_TAGS = (
    "<title>Hi</title>"
    '<meta name="description" content="A page">'
    '<meta name="viewport" content="width=device-width">'
    '<link rel="canonical" href="https://example.com/">'
    '<meta property="og:title" content="t">'
    '<meta property="og:description" content="d">'
    '<meta property="og:type" content="website">'
    '<meta property="og:url" content="https://example.com/">'
    '<meta property="og:image" content="https://example.com/og.png">'
    '<meta name="twitter:card" content="summary_large_image">'
    '<meta name="twitter:title" content="t">'
    '<meta name="twitter:description" content="d">'
    '<meta name="twitter:image" content="https://example.com/og.png">'
)


def _check(monkeypatch, html: str, head=lambda url: (True, "image/png")) -> dict:
    monkeypatch.setattr(seo, "_fetch", lambda url: (200, "text/html", html))
    monkeypatch.setattr(seo, "_head_ok", head)
    # These are about the head: the served-content floor is off.
    return seo._check_page("http://t", "/", True, True, min_text_chars=0)


def test_a_page_with_no_literal_head_tag_is_read(monkeypatch):
    """`<head>` is optional in HTML and minifiers drop it. Such a page got
    13 issues, `Missing <title>` through `Missing twitter:image`."""
    result = _check(monkeypatch, f"<!doctype html>{_TAGS}<h1>Hi</h1><p>body</p>")
    assert result["issues"] == [], result


def test_an_implied_head_ends_at_the_first_body_element(monkeypatch):
    html = f"<!doctype html><title>Hi</title><h1>Hi</h1>{_TAGS.replace('<title>Hi</title>', '')}"
    result = _check(monkeypatch, html)
    assert 'Missing <meta name="description">' in result["issues"]


def test_a_noscript_pixel_in_the_head_does_not_end_it(monkeypatch):
    pixel = '<noscript><img src="https://t.example/p.gif" alt=""></noscript>'
    for html in (f"<html><head>{pixel}{_TAGS}</head><body></body></html>", f"<!doctype html>{pixel}{_TAGS}<p>x</p>"):
        assert _check(monkeypatch, html)["issues"] == []


def test_twitter_tags_written_with_property_are_present(monkeypatch):
    html = "<head>" + _TAGS.replace('name="twitter:', 'property="twitter:') + "</head>"
    assert _check(monkeypatch, html)["issues"] == []


def test_open_graph_tags_written_with_name_are_present(monkeypatch):
    html = "<head>" + _TAGS.replace('property="og:', 'name="og:') + "</head>"
    assert _check(monkeypatch, html)["issues"] == []


def test_a_relative_og_image_and_a_nonsense_og_url_fail(monkeypatch):
    html = (
        "<head>"
        + _TAGS.replace('content="https://example.com/og.png"', 'content="og.png"', 1).replace(
            '<meta property="og:url" content="https://example.com/">', '<meta property="og:url" content="not a url">'
        )
        + "</head>"
    )
    issues = _check(monkeypatch, html)["issues"]
    assert "og:image is not an absolute http(s) URL: 'og.png'" in issues
    assert "og:url is not an absolute http(s) URL: 'not a url'" in issues


def test_a_relative_og_image_is_not_fetched(monkeypatch):
    fetched = []
    html = "<head>" + _TAGS.replace("https://example.com/og.png", "/og.png") + "</head>"
    _check(monkeypatch, html, head=lambda url: (fetched.append(url), (True, "image/png"))[1])
    assert fetched == []


def test_a_twitter_image_that_does_not_load_fails(monkeypatch):
    """Only og:image was ever fetched, so a 404 here passed."""
    html = "<head>" + _TAGS.replace(
        'name="twitter:image" content="https://example.com/og.png"',
        'name="twitter:image" content="https://example.com/does-not-exist.png"',
    ) + "</head>"
    result = _check(monkeypatch, html, head=lambda url: (url.endswith("/og.png"), "image/png" if url.endswith("/og.png") else "HTTP 404"))
    assert result["issues"] == [
        "twitter:image not reachable (https://example.com/does-not-exist.png): HTTP 404"
    ]
    assert result["image_check"]["ok"] is True


def test_a_twitter_image_that_is_the_og_image_is_fetched_once(monkeypatch):
    fetched = []
    _check(monkeypatch, f"<head>{_TAGS}</head>", head=lambda url: (fetched.append(url), (True, "image/png"))[1])
    assert fetched == ["https://example.com/og.png"]


def test_a_relative_canonical_is_noted_not_failed(monkeypatch):
    html = "<head>" + _TAGS.replace('rel="canonical" href="https://example.com/"', 'rel="canonical" href="/"') + "</head>"
    result = _check(monkeypatch, html)
    assert result["issues"] == []
    assert any("canonical" in note for note in result["notes"])


# ── a local run verifies the build's own share image ─────────────


def _local_check(monkeypatch, html: str, base: str = "http://127.0.0.1:8080") -> list[str]:
    fetched: list[str] = []
    monkeypatch.setattr(seo, "_fetch", lambda url: (200, "text/html", html))
    monkeypatch.setattr(seo, "_head_ok", lambda url: (fetched.append(url), (True, "image/png"))[1])
    assert seo._check_page(base, "/", True, True, min_text_chars=0)["issues"] == []
    return fetched


def test_a_local_run_fetches_the_sites_own_image_from_the_build(monkeypatch):
    """The page names `https://example.com/og.png`. Audited on localhost,
    the image to verify is the one in the build, which production may not
    carry yet."""
    assert _local_check(monkeypatch, f"<head>{_TAGS}</head>") == ["http://127.0.0.1:8080/og.png"]
    assert _local_check(monkeypatch, f"<head>{_TAGS}</head>", "http://localhost:3000") == ["http://localhost:3000/og.png"]


def test_a_local_run_leaves_an_image_on_another_origin_where_it_is(monkeypatch):
    html = "<head>" + _TAGS.replace("https://example.com/og.png", "https://cdn.example.net/og.png") + "</head>"
    assert _local_check(monkeypatch, html) == ["https://cdn.example.net/og.png"]


def test_a_deployed_run_fetches_the_image_the_tag_names(monkeypatch):
    assert _local_check(monkeypatch, f"<head>{_TAGS}</head>", "https://preview.example.dev") == ["https://example.com/og.png"]


# ── the content is in the served HTML ────────────────────────────

SHELL = f"<html><head>{_TAGS}</head><body><div id='root'></div><script>window.app = 'lots of text in a script ' * 99</script><noscript>You need to enable JavaScript to run this app, which is a long enough sentence.</noscript></body></html>"


def _content_check(monkeypatch, html: str, floor: int = seo.DEFAULT_MIN_TEXT_CHARS) -> dict:
    monkeypatch.setattr(seo, "_fetch", lambda url: (200, "text/html", html))
    monkeypatch.setattr(seo, "_head_ok", lambda url: (True, "image/png"))
    return seo._check_page("http://t", "/", True, True, min_text_chars=floor)


def test_an_app_shell_that_is_empty_until_javascript_runs_fails(monkeypatch):
    """Scripts and the noscript fallback are not page content."""
    result = _content_check(monkeypatch, SHELL)
    assert result["status"] == "fail"
    assert result["issues"] == [
        "Served HTML carries 0 characters of visible text in the page (floor 50): the content is not in "
        "the HTML the server sends, so a client that runs no JavaScript (most AI agents, some crawlers) "
        "reads an empty page",
    ]
    assert result["content"] == {"chars": 0, "where": "the page", "h1": ""}


def test_a_server_rendered_layout_around_an_empty_main_fails(monkeypatch):
    """Navigation and a footer are text, but they are not the page: with a
    `<main>`, the floor is measured inside it."""
    chrome = "<nav>" + "Home Products Pricing Documentation Blog About Contact " * 8 + "</nav>"
    html = f"<head>{_TAGS}</head><body>{chrome}<main><div id='app'></div></main><footer>Copyright</footer></body>"
    result = _content_check(monkeypatch, html)
    assert len(result["issues"]) == 1 and "0 characters of visible text in <main>" in result["issues"][0]


def test_a_page_with_its_content_in_the_html_passes_and_reports_the_count(monkeypatch):
    result = _content_check(monkeypatch, f"<head>{_TAGS}</head>{_BODY}")
    assert result["issues"] == [] and result["notes"] == []
    assert result["content"]["where"] == "<main>" and result["content"]["chars"] > 200
    assert result["content"]["h1"] == "Hi"


def test_text_is_measured_in_characters_so_unspaced_languages_count(monkeypatch):
    html = f"<head>{_TAGS}</head><body><h1>見出し</h1><p>{'これは日本語の本文です。' * 20}</p></body>"
    assert _content_check(monkeypatch, html)["issues"] == []


def test_a_served_page_without_an_h1_is_a_note(monkeypatch):
    html = f"<head>{_TAGS}</head><body><p>{'Plenty of words to read here. ' * 12}</p></body>"
    result = _content_check(monkeypatch, html)
    assert result["issues"] == [] and result["notes"] == ["No `<h1>` in the served HTML"]


def test_a_floor_of_zero_turns_the_assertion_off(monkeypatch):
    assert _content_check(monkeypatch, SHELL, floor=0)["issues"] == []


def test_a_response_that_is_not_html_is_not_measured(monkeypatch):
    monkeypatch.setattr(seo, "_fetch", lambda url: (200, "application/pdf", "%PDF"))
    monkeypatch.setattr(seo, "_head_ok", lambda url: (True, "image/png"))
    result = seo._check_page("http://t", "/doc.pdf", False, False)
    assert result["content"] is None
    assert not any("Served HTML" in issue for issue in result["issues"])


def test_the_floor_comes_from_the_flag_then_the_environment_then_the_config(monkeypatch, isolated_cwd, write_config, capsys):
    monkeypatch.delenv("SEO_MIN_TEXT_CHARS", raising=False)
    assert seo._resolve_min_text_chars(None) == 50
    write_config("reliability:\n  seo:\n    min_text_chars: 120\n")
    assert seo._resolve_min_text_chars(None) == 120
    monkeypatch.setenv("SEO_MIN_TEXT_CHARS", "75")
    assert seo._resolve_min_text_chars(None) == 75
    assert seo._resolve_min_text_chars(0) == 0
    monkeypatch.setenv("SEO_MIN_TEXT_CHARS", "lots")
    assert seo._resolve_min_text_chars(None) == 50
    assert "'lots' is not a whole number" in capsys.readouterr().out


def test_run_fails_an_app_shell_and_the_report_says_what_was_served(monkeypatch, isolated_cwd):
    monkeypatch.delenv("SEO_MIN_TEXT_CHARS", raising=False)
    monkeypatch.setattr(seo, "_fetch", lambda url: (200, "text/html", SHELL))
    monkeypatch.setattr(seo, "_head_ok", lambda url: (True, "image/png"))
    assert seo.run(["--url", "https://example.com"]) == 1
    report = seo.REPORT_MD.read_text()
    assert "- ❌ Served HTML carries 0 characters of visible text in the page (floor 50)" in report
    assert "**Served text:** 0 characters in the page (no JavaScript run)" in report
    assert seo.run(["--url", "https://example.com", "--min-text-chars", "0"]) == 0
