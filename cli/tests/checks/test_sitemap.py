"""Tests for the reliability:sitemap completeness + drift check."""

from __future__ import annotations

import urllib.error

import pytest

from slopstopper.checks import _http, sitemap


BASE = "http://t"

HTML_INDEX = '<a href="/a.html">A</a> <a href="/b.html">B</a> <a href="https://ext.example/x">ext</a>'
HTML_A = '<a href="/">home</a> <a href="/b.html">B</a>'
HTML_B = '<a href="/a.html">A</a>'

URLSET = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    "<url><loc>https://prod.example/</loc></url>"
    "<url><loc>https://prod.example/a.html</loc></url>"
    "<url><loc>https://prod.example/b.html</loc></url>"
    "</urlset>"
)

SITEMAP_INDEX = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    "<sitemap><loc>https://prod.example/sitemap-0.xml</loc></sitemap>"
    "</sitemapindex>"
)

LLMS = "# Site\n> summary\n- [Home](https://prod.example/)\n- [A](/a.html)\n- [B](/b.html)\n"


class FakeNet:
    """Keyed fake for _fetch/_head_ok. Unknown URLs 404."""

    def __init__(self, pages: dict[str, tuple[int, str, str]], heads: dict[str, tuple[bool, str]] | None = None):
        self.pages = pages
        self.heads = heads or {}

    def fetch(self, url: str) -> _http.Response:
        """A page is (status, content type, body), with an optional fourth
        item: the URL a redirect led to, or a dict of response headers."""
        if url not in self.pages:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        status, ctype, body, *rest = self.pages[url]
        extra = rest[0] if rest else None
        if isinstance(extra, str):
            status, ctype, body, *_ = self.pages[extra]
        raw = body if isinstance(body, bytes) else body.encode("utf-8")
        headers = extra if isinstance(extra, dict) else {}
        return _http.Response(status, ctype, raw, extra if isinstance(extra, str) else url, headers)

    def head_ok(self, url: str) -> tuple[bool, str]:
        return self.heads.get(url, (False, "HTTP 404"))

    def install(self, monkeypatch):
        monkeypatch.setattr(sitemap, "_fetch", self.fetch)
        monkeypatch.setattr(sitemap, "_head_ok", self.head_ok)
        return self


def _site(sitemap_body: str = URLSET, llms_body: str = LLMS, extra: dict | None = None) -> dict:
    pages = {
        "http://t/": (200, "text/html; charset=utf-8", HTML_INDEX),
        "http://t/a.html": (200, "text/html", HTML_A),
        "http://t/b.html": (200, "text/html", HTML_B),
        "http://t/sitemap.xml": (200, "application/xml", sitemap_body),
        "http://t/llms.txt": (200, "text/plain", llms_body),
    }
    if extra:
        pages.update(extra)
    return pages


def _audit(monkeypatch, pages, heads=None, **kw):
    FakeNet(pages, heads).install(monkeypatch)
    defaults = dict(
        sitemap_path="/sitemap.xml",
        llms_path="/llms.txt",
        max_pages=200,
        ignore_paths=[],
        llms_ignore_paths=[],
        allow_orphans=True,
        require_llms_complete=False,
    )
    defaults.update(kw)
    return sitemap._audit(BASE, **defaults)


# ── arg / config plumbing ────────────────────────────────────────


def test_parse_args_defaults():
    parsed = sitemap._parse_args(None)
    assert parsed.url is None
    assert parsed.path is None
    assert parsed.max_pages is None
    assert parsed.strict_orphans is False
    assert parsed.require_llms_complete is False


def test_parse_args_explicit():
    parsed = sitemap._parse_args(
        ["--url", "https://e.com", "--path", "/s.xml", "--llms-path", "/l.txt",
         "--max-pages", "5", "--ignore", "/api/*", "--llms-ignore", "/tags/*",
         "--strict-orphans", "--require-llms-complete"]
    )
    assert parsed.url == "https://e.com"
    assert parsed.path == "/s.xml"
    assert parsed.llms_path == "/l.txt"
    assert parsed.max_pages == 5
    assert parsed.ignore == ["/api/*"]
    assert parsed.llms_ignore == ["/tags/*"]
    assert parsed.strict_orphans is True
    assert parsed.require_llms_complete is True


def test_resolve_url_prefers_flag(monkeypatch):
    monkeypatch.setenv("SITEMAP_TEST_URL", "https://from-env")
    assert sitemap._resolve_url("https://from-flag") == "https://from-flag"


def test_resolve_url_falls_back_to_env(monkeypatch):
    monkeypatch.setenv("SITEMAP_TEST_URL", "https://from-env")
    assert sitemap._resolve_url(None) == "https://from-env"


def test_resolve_path_defaults(monkeypatch, isolated_cwd):
    monkeypatch.delenv("SITEMAP_PATH", raising=False)
    assert sitemap._resolve_path(None) == "/sitemap.xml"


def test_resolve_path_env_override(monkeypatch):
    monkeypatch.setenv("SITEMAP_PATH", "/custom.xml")
    assert sitemap._resolve_path(None) == "/custom.xml"


# ── safety ───────────────────────────────────────────────────────


def test_require_safe_url_accepts_http():
    _http.require_safe_url("http://example.com", sitemap._LABEL)
    _http.require_safe_url("https://example.com", sitemap._LABEL)


def test_require_safe_url_rejects_file_scheme():
    with pytest.raises(ValueError, match="refuses scheme 'file'"):
        _http.require_safe_url("file:///etc/passwd", sitemap._LABEL)


# ── path normalisation ───────────────────────────────────────────


def test_normalise_index_html_to_root():
    assert sitemap._normalise_path("/index.html") == "/"


def test_normalise_nested_index_html():
    assert sitemap._normalise_path("/blog/index.html") == "/blog"


def test_normalise_strips_trailing_slash_but_keeps_root():
    assert sitemap._normalise_path("/about/") == "/about"
    assert sitemap._normalise_path("/") == "/"
    assert sitemap._normalise_path("") == "/"


def test_ignored_matches_glob():
    assert sitemap._ignored("/api/users", ["/api/*"]) is True
    assert sitemap._ignored("/about", ["/api/*"]) is False


def test_rebase_puts_prod_loc_on_test_origin():
    assert sitemap._rebase("http://t", "https://prod.example/a.html") == "http://t/a.html"


def test_rebase_does_not_repeat_the_sub_path_of_the_address_under_test():
    base = "https://org.github.io/project"
    assert sitemap._rebase(base, "https://org.github.io/project/sitemap-0.xml") == f"{base}/sitemap-0.xml"
    assert sitemap._rebase(base + "/", "https://org.github.io/project/a/") == f"{base}/a/"
    assert sitemap._rebase(base, "https://org.github.io/project") == f"{base}/"


def test_rebase_keeps_a_path_that_only_starts_like_the_sub_path():
    base = "http://t/project"
    assert sitemap._rebase(base, "https://prod.example/projects/a.html") == f"{base}/projects/a.html"
    assert sitemap._rebase(base, "https://prod.example/a.html") == f"{base}/a.html"


def test_audit_passes_for_a_site_under_a_sub_path(monkeypatch):
    """A GitHub Pages project site: every `<loc>`, link and crawled path
    carries the sub-path, and the sitemap is an index (hungovercoders/slopstopper#629)."""
    base = "http://t/project"
    html = "text/html; charset=utf-8"
    index = SITEMAP_INDEX.replace("https://prod.example/", "https://org.github.io/project/")
    urlset = URLSET.replace("https://prod.example/", "https://org.github.io/project/")
    pages = {
        f"{base}/": (200, html, '<a href="/project/a.html">A</a> <a href="/project/b.html">B</a>'),
        f"{base}/a.html": (200, html, '<a href="/project/">home</a>'),
        f"{base}/b.html": (200, html, '<a href="/project/a.html">A</a>'),
        f"{base}/sitemap.xml": (200, "application/xml", index),
        f"{base}/sitemap-0.xml": (200, "application/xml", urlset),
        f"{base}/llms.txt": (200, "text/plain", LLMS.replace("https://prod.example/", "https://org.github.io/project/")
                             .replace("(/a.html)", "(/project/a.html)").replace("(/b.html)", "(/project/b.html)")),
    }
    FakeNet(pages).install(monkeypatch)
    result = sitemap._audit(base, "/sitemap.xml", "/llms.txt", 200, [], [], True, False)
    assert result["issues"] == [], result
    assert result["crawled_count"] == 3 and result["sitemap_count"] == 3


def test_a_dead_entry_under_a_sub_path_is_probed_where_it_would_be_served(monkeypatch):
    base = "http://t/project"
    probed = []
    monkeypatch.setattr(sitemap, "_head_ok", lambda url: (probed.append(url), (False, "HTTP 404"))[1])
    dead, _orphans = sitemap._diff_extra(base, {"/project/gone.html": "/project/gone.html"}, True, [], [])
    assert probed == [f"{base}/gone.html"]
    assert [d["path"] for d in dead] == ["/project/gone.html"]


# ── crawler ──────────────────────────────────────────────────────


def test_crawl_follows_internal_links_only(monkeypatch):
    FakeNet(_site()).install(monkeypatch)
    crawl = sitemap._crawl(BASE, 200, [])
    assert crawl.pages == {"/", "/a.html", "/b.html"}
    assert crawl.capped is False and crawl.start_ok is True


def test_crawl_skips_non_html(monkeypatch):
    pages = _site()
    pages["http://t/data.json"] = (200, "application/json", "{}")
    pages["http://t/"] = (200, "text/html", HTML_INDEX + '<a href="/data.json">d</a>')
    FakeNet(pages).install(monkeypatch)
    assert "/data.json" not in sitemap._crawl(BASE, 200, []).pages


def test_crawl_respects_ignore_paths(monkeypatch):
    pages = _site()
    pages["http://t/"] = (200, "text/html", HTML_INDEX + '<a href="/api/secret.html">s</a>')
    pages["http://t/api/secret.html"] = (200, "text/html", "x")
    FakeNet(pages).install(monkeypatch)
    assert "/api/secret.html" not in sitemap._crawl(BASE, 200, ["/api/*"]).pages


def test_crawl_caps_at_max_pages(monkeypatch):
    FakeNet(_site()).install(monkeypatch)
    crawl = sitemap._crawl(BASE, 2, [])
    assert crawl.capped is True
    assert len(crawl.pages) == 2


# ── sitemap collection ───────────────────────────────────────────


def test_collect_urlset(monkeypatch):
    FakeNet(_site()).install(monkeypatch)
    paths, err = sitemap._collect_sitemap(BASE, "http://t/sitemap.xml", set())
    assert err is None
    assert set(paths) == {"/", "/a.html", "/b.html"}


def test_collect_sitemap_index_recurses(monkeypatch):
    pages = _site(sitemap_body=SITEMAP_INDEX)
    pages["http://t/sitemap-0.xml"] = (200, "application/xml", URLSET)
    FakeNet(pages).install(monkeypatch)
    paths, err = sitemap._collect_sitemap(BASE, "http://t/sitemap.xml", set())
    assert err is None
    assert set(paths) == {"/", "/a.html", "/b.html"}


def test_collect_sitemap_invalid_xml(monkeypatch):
    pages = _site(sitemap_body="<not-xml")
    FakeNet(pages).install(monkeypatch)
    _paths, err = sitemap._collect_sitemap(BASE, "http://t/sitemap.xml", set())
    assert err is not None and "invalid sitemap XML" in err


def test_collect_sitemap_unreachable(monkeypatch):
    FakeNet(_site()).install(monkeypatch)
    _paths, err = sitemap._collect_sitemap(BASE, "http://t/missing.xml", set())
    assert err is not None and "not reachable" in err


# ── audit: flat vs nested pass equally ───────────────────────────


def test_audit_pass_flat_sitemap(monkeypatch):
    result = _audit(monkeypatch, _site())
    assert result["status"] == "pass"
    assert result["missing_pages"] == []
    assert result["dead_entries"] == []
    assert result["llms_gaps"] == []


def test_audit_pass_nested_sitemap_index(monkeypatch):
    pages = _site(sitemap_body=SITEMAP_INDEX)
    pages["http://t/sitemap-0.xml"] = (200, "application/xml", URLSET)
    result = _audit(monkeypatch, pages)
    assert result["status"] == "pass"
    assert result["missing_pages"] == []


# ── audit: hard-fails ────────────────────────────────────────────


def test_audit_missing_page_hard_fails(monkeypatch):
    # sitemap omits /b.html though it is reachable
    sm = URLSET.replace("<url><loc>https://prod.example/b.html</loc></url>", "")
    result = _audit(monkeypatch, _site(sitemap_body=sm))
    assert result["status"] == "fail"
    assert result["missing_pages"] == ["/b.html"]
    assert any("missing from sitemap" in i for i in result["issues"])


def test_audit_dead_entry_hard_fails(monkeypatch):
    # sitemap lists /gone.html which is not crawled and 404s on HEAD
    sm = URLSET.replace(
        "</urlset>", "<url><loc>https://prod.example/gone.html</loc></url></urlset>"
    )
    heads = {"http://t/gone.html": (False, "HTTP 404")}
    result = _audit(monkeypatch, _site(sitemap_body=sm), heads=heads)
    assert result["status"] == "fail"
    assert result["dead_entries"] == [{"path": "/gone.html", "detail": "HTTP 404"}]
    assert any("Stale sitemap entry" in i for i in result["issues"])


# ── audit: orphan advisory vs strict ─────────────────────────────


def test_audit_orphan_is_advisory_by_default(monkeypatch):
    # /extra.html in sitemap, reachable (HEAD 200) but not internally linked
    sm = URLSET.replace(
        "</urlset>", "<url><loc>https://prod.example/extra.html</loc></url></urlset>"
    )
    heads = {"http://t/extra.html": (True, "HTTP 200")}
    result = _audit(monkeypatch, _site(sitemap_body=sm), heads=heads)
    assert result["status"] == "pass"
    assert result["orphan_entries"] == ["/extra.html"]
    assert any("orphan" in n for n in result["notes"])


def test_audit_orphan_hard_fails_when_strict(monkeypatch):
    sm = URLSET.replace(
        "</urlset>", "<url><loc>https://prod.example/extra.html</loc></url></urlset>"
    )
    heads = {"http://t/extra.html": (True, "HTTP 200")}
    result = _audit(monkeypatch, _site(sitemap_body=sm), heads=heads, allow_orphans=False)
    assert result["status"] == "fail"
    assert any("orphan" in i for i in result["issues"])


# ── audit: llms cross-check ──────────────────────────────────────


def test_audit_llms_gap_is_advisory_by_default(monkeypatch):
    # llms.txt omits /b.html
    llms = "# Site\n- [Home](https://prod.example/)\n- [A](/a.html)\n"
    result = _audit(monkeypatch, _site(llms_body=llms))
    assert result["status"] == "pass"
    assert result["llms_gaps"] == ["/b.html"]
    assert any("not listed in llms.txt" in n for n in result["notes"])


def test_audit_llms_gap_hard_fails_when_required(monkeypatch):
    llms = "# Site\n- [Home](https://prod.example/)\n- [A](/a.html)\n"
    result = _audit(monkeypatch, _site(llms_body=llms), require_llms_complete=True)
    assert result["status"] == "fail"
    assert any("not listed in llms.txt" in i for i in result["issues"])


def test_llms_ignore_paths_drops_a_page_from_the_llms_diff_only(monkeypatch):
    """A taxonomy section left out of the curated llms.txt keeps its sitemap coverage (#456)."""
    llms = "# Site\n- [Home](https://prod.example/)\n- [A](/a.html)\n"
    sm = URLSET.replace("<url><loc>https://prod.example/b.html</loc></url>", "")
    result = _audit(monkeypatch, _site(sitemap_body=sm, llms_body=llms), llms_ignore_paths=["/b.html"])
    assert result["llms_gaps"] == []
    assert not any("llms.txt" in n for n in result["notes"])
    assert any("missing from sitemap.xml: /b.html" in i for i in result["issues"])


def test_llms_gaps_under_one_section_collapse_into_one_note():
    gaps = [f"/tags/{i}" for i in range(sitemap.LLMS_COLLAPSE_AT)] + ["/about", "/blog/x"]
    notes = sitemap._llms_gap_notes(gaps)
    assert len(notes) == 3
    assert any(n.startswith(f"{sitemap.LLMS_COLLAPSE_AT} reachable pages under /tags/") and "llms_ignore_paths" in n for n in notes)
    assert "Reachable page not listed in llms.txt: /about" in notes
    assert "Reachable page not listed in llms.txt: /blog/x" in notes


def test_a_few_llms_gaps_in_a_section_stay_individual():
    gaps = [f"/tags/{i}" for i in range(sitemap.LLMS_COLLAPSE_AT - 1)]
    assert len(sitemap._llms_gap_notes(gaps)) == sitemap.LLMS_COLLAPSE_AT - 1


def test_audit_missing_llms_is_note_only(monkeypatch):
    pages = _site()
    del pages["http://t/llms.txt"]
    result = _audit(monkeypatch, pages)
    assert result["status"] == "pass"
    assert any("skipping llms cross-check" in n for n in result["notes"])


def test_audit_llms_absolute_urls_match_by_path(monkeypatch):
    # llms uses absolute prod URLs; must not be dropped as "cross-origin"
    result = _audit(monkeypatch, _site())
    assert result["llms_gaps"] == []


# ── audit: sitemap unreachable / cap ─────────────────────────────


def test_audit_unreachable_sitemap_hard_fails(monkeypatch):
    pages = _site()
    del pages["http://t/sitemap.xml"]
    result = _audit(monkeypatch, pages)
    assert result["status"] == "fail"
    assert any("not reachable" in i for i in result["issues"])


def test_audit_cap_adds_note(monkeypatch):
    result = _audit(monkeypatch, _site(), max_pages=1)
    assert any("capped at max_pages" in n for n in result["notes"])


# ── report builders ──────────────────────────────────────────────


def _pass_result() -> dict:
    return {
        "url": BASE,
        "sitemap_url": "http://t/sitemap.xml",
        "status": "pass",
        "issues": [],
        "notes": [],
        "crawled_count": 3,
        "sitemap_count": 3,
        "missing_pages": [],
        "dead_entries": [],
        "orphan_entries": [],
        "llms_gaps": [],
    }


def test_build_markdown_report_pass():
    md = sitemap._build_markdown_report(_pass_result())
    assert "✅ PASS" in md
    assert "generate the file, not hand-edit it" in md


def test_build_markdown_report_fail_lists_issues():
    result = _pass_result()
    result.update(status="fail", issues=["Reachable page missing from sitemap.xml: /b.html"])
    md = sitemap._build_markdown_report(result)
    assert "❌ FAIL" in md
    assert "/b.html" in md


# ── end-to-end run() ─────────────────────────────────────────────


def test_run_returns_two_when_url_missing(monkeypatch, isolated_cwd, capsys):
    monkeypatch.delenv("SITEMAP_TEST_URL", raising=False)
    rc = sitemap.run([])
    assert rc == 2
    assert "sitemap target URL is required" in capsys.readouterr().out


def test_run_returns_zero_on_valid(monkeypatch, isolated_cwd, capsys):
    FakeNet(_site(), {"http://t/llms.txt": (True, "HTTP 200")}).install(monkeypatch)
    rc = sitemap.run(["--url", BASE])
    assert rc == 0
    out = capsys.readouterr().out
    assert "complete and free of dead entries" in out
    assert sitemap.REPORT_DIR.joinpath("sitemap-report.md").exists()
    assert sitemap.REPORT_DIR.joinpath("sitemap-report.json").exists()


def test_run_returns_one_on_missing_page(monkeypatch, isolated_cwd, capsys):
    sm = URLSET.replace("<url><loc>https://prod.example/b.html</loc></url>", "")
    FakeNet(_site(sitemap_body=sm)).install(monkeypatch)
    rc = sitemap.run(["--url", BASE])
    assert rc == 1
    assert "Failures detected" in capsys.readouterr().out


def test_run_rejects_unsafe_url_scheme(monkeypatch, isolated_cwd, capsys):
    rc = sitemap.run(["--url", "file:///etc/passwd"])
    assert rc == 2
    assert "refuses scheme 'file'" in capsys.readouterr().out


# ── the crawl sees what a browser sees ───────────────────────────

HTML = "text/html; charset=utf-8"


def _urlset(*paths: str) -> str:
    locs = "".join(f"<url><loc>https://prod.example{path}</loc></url>" for path in paths)
    return f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</urlset>'


def _pages(sitemap_body: str, **pages) -> dict:
    return {"http://t/sitemap.xml": (200, "application/xml", sitemap_body), "http://t/llms.txt": (200, "text/plain", "# S\n"), **pages}


def test_a_start_page_that_does_not_answer_is_a_failure_not_a_complete_sitemap(monkeypatch):
    """`/` answered 503 and the sitemap was fine: zero pages were crawled
    and the check reported the sitemap complete."""
    result = _audit(monkeypatch, _pages(_urlset("/")))
    assert result["status"] == "fail"
    assert any("could not be crawled" in issue for issue in result["issues"])


def test_relative_links_resolve_against_the_page_a_redirect_led_to(monkeypatch):
    """`/docs` redirects to `/docs/`, whose `page.html` is `/docs/page.html`.
    Joined against `/docs` it was requested as `/page.html`, a 404, and the
    unlisted page was never found."""
    pages = _pages(
        _urlset("/", "/docs/"),
        **{
            "http://t/": (200, HTML, '<a href="/docs">Docs</a>'),
            "http://t/docs": (200, HTML, "", "http://t/docs/"),
            "http://t/docs/": (200, HTML, '<a href="page.html">A page</a>'),
            "http://t/docs/page.html": (200, HTML, "<p>unlisted</p>"),
        },
    )
    result = _audit(monkeypatch, pages)
    assert result["missing_pages"] == ["/docs/page.html"], result


def test_a_link_that_redirects_is_the_page_it_lands_on(monkeypatch):
    """`/latest` → `/v2/`, and the sitemap lists `/v2/`. `/latest` is not a
    page; demanding it in the sitemap would list a redirect."""
    pages = _pages(
        _urlset("/", "/v2/"),
        **{
            "http://t/": (200, HTML, '<a href="/latest">Latest</a>'),
            "http://t/latest": (200, HTML, "", "http://t/v2/"),
            "http://t/v2/": (200, HTML, '<a href="/">home</a>'),
        },
    )
    result = _audit(monkeypatch, pages)
    assert result["issues"] == [], result
    assert result["crawled_count"] == 2


def test_a_redirect_off_the_site_is_not_a_page_of_it(monkeypatch):
    pages = _pages(
        _urlset("/"),
        **{
            "http://t/": (200, HTML, '<a href="/out">Out</a>'),
            "http://t/out": (200, HTML, "", "https://elsewhere.example/"),
            "https://elsewhere.example/": (200, HTML, '<a href="/more">more</a>'),
        },
    )
    result = _audit(monkeypatch, pages)
    assert result["issues"] == [] and result["crawled_count"] == 1, result


def test_an_unlinked_entry_is_probed_at_the_path_the_sitemap_wrote(monkeypatch):
    """`<loc>…/landing/</loc>` was probed as `/landing`, which a host with
    strict routing answers 404: a stale entry that is not stale."""
    probed = []
    pages = _pages(_urlset("/", "/landing/"), **{"http://t/": (200, HTML, "<p>home</p>")})
    FakeNet(pages).install(monkeypatch)
    monkeypatch.setattr(sitemap, "_head_ok", lambda url: (probed.append(url), (True, "HTTP 200"))[1])
    result = sitemap._audit(BASE, "/sitemap.xml", "/llms.txt", 200, [], [], True, False)
    assert probed == ["http://t/landing/"]
    assert result["issues"] == [], result


def test_the_crawl_stays_under_a_sub_path_base(monkeypatch):
    """A project site's link to the host root leaves the site."""
    base = "http://t/project"
    pages = {
        f"{base}/": (200, HTML, '<a href="/">the org</a> <a href="/project/a.html">A</a> <a href="/projects/x.html">X</a>'),
        f"{base}/a.html": (200, HTML, "<p>a</p>"),
        "http://t/": (200, HTML, '<a href="/other/">another project</a>'),
        "http://t/projects/x.html": (200, HTML, "<p>not this site</p>"),
        f"{base}/sitemap.xml": (200, "application/xml", _urlset("/project/", "/project/a.html")),
        f"{base}/llms.txt": (200, "text/plain", "# S\n"),
    }
    FakeNet(pages).install(monkeypatch)
    result = sitemap._audit(base, "/sitemap.xml", "/llms.txt", 200, [], [], True, False)
    assert result["issues"] == [], result
    assert result["crawled_count"] == 2


def test_a_sub_path_site_passes_with_its_production_url_configured(monkeypatch, write_config):
    """The page list other checks use is relative to `urls.production`'s
    path. This check compares paths as they are served, so the sitemap's
    must keep the sub-path the crawled ones carry."""
    write_config("urls:\n  production: https://org.github.io/project\n")
    base = "http://t/project"
    pages = {
        f"{base}/": (200, HTML, '<a href="/project/a.html">A</a>'),
        f"{base}/a.html": (200, HTML, '<a href="/project/">home</a>'),
        f"{base}/sitemap.xml": (200, "application/xml", _urlset("/project/", "/project/a.html")),
        f"{base}/llms.txt": (200, "text/plain", "# S\n"),
    }
    FakeNet(pages).install(monkeypatch)
    result = sitemap._audit(base, "/sitemap.xml", "/llms.txt", 200, [], [], True, False)
    assert result["issues"] == [], result
    assert result["crawled_count"] == 2 and result["sitemap_count"] == 2


@pytest.mark.parametrize(
    "page",
    [
        (200, HTML, '<meta name="robots" content="noindex, follow"><p>thanks</p>'),
        (200, HTML, '<meta name="ROBOTS" content="none">'),
        (200, HTML, "<p>thanks</p>", {"x-robots-tag": "noindex"}),
    ],
    ids=["meta", "none", "header"],
)
def test_a_noindex_page_is_not_demanded_in_the_sitemap(monkeypatch, page):
    """Listing it would be an error in Search Console."""
    pages = _pages(_urlset("/"), **{"http://t/": (200, HTML, '<a href="/thanks.html">t</a>'), "http://t/thanks.html": page})
    result = _audit(monkeypatch, pages)
    assert result["issues"] == [], result
    assert result["crawled_count"] == 1


def test_a_noindex_page_still_has_its_links_followed(monkeypatch):
    pages = _pages(
        _urlset("/"),
        **{
            "http://t/": (200, HTML, '<a href="/hub.html">hub</a>'),
            "http://t/hub.html": (200, HTML, '<meta name="robots" content="noindex"><a href="/deep.html">deep</a>'),
            "http://t/deep.html": (200, HTML, "<p>deep</p>"),
        },
    )
    assert _audit(monkeypatch, pages)["missing_pages"] == ["/deep.html"]


def test_a_noindex_page_the_sitemap_lists_is_noted(monkeypatch):
    pages = _pages(
        _urlset("/", "/thanks.html"),
        **{
            "http://t/": (200, HTML, '<a href="/thanks.html">t</a>'),
            "http://t/thanks.html": (200, HTML, '<meta name="robots" content="noindex">'),
        },
    )
    result = _audit(monkeypatch, pages)
    assert result["issues"] == [], result
    assert any("noindex" in note and "/thanks.html" in note for note in result["notes"])


def test_a_gzipped_child_sitemap_is_read(monkeypatch):
    import gzip

    index = (
        '<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<sitemap><loc>https://prod.example/sitemap-0.xml.gz</loc></sitemap></sitemapindex>"
    )
    pages = _pages(
        index,
        **{
            "http://t/": (200, HTML, "<p>home</p>"),
            "http://t/sitemap-0.xml.gz": (200, "application/gzip", gzip.compress(_urlset("/").encode())),
        },
    )
    result = _audit(monkeypatch, pages)
    assert result["issues"] == [] and result["sitemap_count"] == 1, result


def test_a_sitemap_that_does_not_parse_is_named(monkeypatch):
    index = (
        '<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<sitemap><loc>https://prod.example/sitemap-7.xml</loc></sitemap></sitemapindex>"
    )
    pages = _pages(index, **{"http://t/": (200, HTML, ""), "http://t/sitemap-7.xml": (200, "application/xml", "<urlset")})
    result = _audit(monkeypatch, pages)
    assert any(issue.startswith("/sitemap-7.xml: invalid sitemap XML") for issue in result["issues"]), result
