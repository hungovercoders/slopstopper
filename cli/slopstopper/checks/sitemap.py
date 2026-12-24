"""sitemap.xml completeness + drift audit (in-CLI implementation).

Crawls a live site from `/` and cross-checks the served discovery files
against the pages it actually reaches. Where `reliability:llms-txt` and
`reliability:robots-txt` assert those files *exist and are well-formed*,
this check asserts they are *complete and current*. It is a black-box
assertion that the served `sitemap.xml` mirrors the reachable site,
**independent of how the file is produced** (hand-authored or generated).

The headline guarantee: **is `sitemap.xml` an accurate, current mirror of
the reachable site?** A reachable page absent from the sitemap is an
incompleteness bug; a `<loc>` that 404s is stale drift. Both hard-fail.
A page is the URL a link lands on after any redirect, under the base URL,
that does not ask to be left out of search results (`noindex`).
`llms.txt` is a *curated* map, so its page gaps are advisory by default.

Why the check still matters when a site generates these files at build
time: dynamic generation *prevents* drift, but the generator can still
have bugs (a collection left out of the iterator, an over-aggressive
`draft` filter). Prevention and independent detection are complementary,
so the remediation advice recommends generating the file from the route
inventory rather than hand-patching the missing `<loc>`.

Both a flat `<urlset>` and a nested `<sitemapindex>` → child sitemaps
(`sitemap-0.xml`, …) are supported transparently; neither shape is
flagged. A flat sitemap is spec-valid, because the index is only the *optional*
scale-out mechanism past the 50k-URL / 50MB limit.

CLI surface:
  slopstopper run reliability:sitemap -- --url URL [--path /sitemap.xml]
        [--llms-path /llms.txt] [--max-pages N] [--ignore GLOB ...]
        [--llms-ignore GLOB ...] [--strict-orphans] [--require-llms-complete]

Stdlib-only (urllib + html.parser + ElementTree). Writes
.ss/reports/sitemap/sitemap-report.{md,json}.

Configuration (.slopstopper.yml, all optional):

    reliability:
      sitemap:
        max_pages: 200              # crawl bound; hitting it is logged, not silent
        ignore_paths: []             # globs excluded from crawl + diff
        llms_ignore_paths: []        # globs excluded from the llms.txt diff only
        allow_orphans: true          # sitemap entries not internally linked → advisory
        require_llms_complete: false # escalate llms.txt page gaps to hard-fail
        sitemap_path: /sitemap.xml
        llms_path: /llms.txt

Env-var equivalents the CLI also honours (precedence: flag > env > config):
  SITEMAP_TEST_URL   base URL to audit (required)
  SITEMAP_PATH       path to the sitemap (default: /sitemap.xml)

See .slopstopper.yml.example for the canonical schema.

Exit codes:
  0: sitemap present, complete and free of dead entries
  1: failures detected, including a start page that could not be crawled
  2: the URL is missing, or its scheme is not http/https
"""

from __future__ import annotations

import argparse
import fnmatch
import gzip
import io
import os
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import NamedTuple

from slopstopper import config, output
from slopstopper.checks import _http, _report
from slopstopper.checks._contract import refuse_unsafe_url
from slopstopper.checks.llms_txt import _extract_links
from slopstopper.discovery import SITEMAP_NS

REPORT_DIR = Path(".ss/reports/sitemap")
REPORT_JSON = REPORT_DIR / "sitemap-report.json"
REPORT_MD = REPORT_DIR / "sitemap-report.md"
USER_AGENT = "SlopStopper-Sitemap-Check/1.0"
DEFAULT_PATH = "/sitemap.xml"
DEFAULT_LLMS_PATH = "/llms.txt"
DEFAULT_MAX_PAGES = 200
HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml")
# The protocol caps a sitemap at 50 MB uncompressed; a `.gz` that unpacks
# to more than this is not read further.
MAX_SITEMAP_BYTES = 50 * 1024 * 1024
_GZIP_MAGIC = b"\x1f\x8b"
# What a request that got no usable answer raises. An HTTP status
# (HTTPError) is a URLError.
_FETCH_ERRORS = (urllib.error.URLError, TimeoutError, ValueError)

# Consumed by `slopstopper emit reliability:sitemap --target pr-comment`.
# No issue keys: the check's exit code fails the workflow, no
# main-branch issue is created.
META = {
    "report_path": str(REPORT_MD),
    "comment_discriminator": "🗺️ sitemap",
}


# ── safety ───────────────────────────────────────────────────────


_LABEL = "sitemap check"


def _fetch(url: str) -> _http.Response:
    return _http.fetch(url, USER_AGENT, label=_LABEL)


def _head_ok(url: str) -> tuple[bool, str]:
    """Return (ok, detail) for a link target; ok means reachable and not 4xx/5xx."""
    return _http.head_ok(url, USER_AGENT, label=_LABEL)


# ── path helpers ─────────────────────────────────────────────────


def _origin(url: str) -> tuple[str, str]:
    p = urllib.parse.urlparse(url)
    return p.scheme.lower(), p.netloc.lower()


def _same_origin(base: str, url: str) -> bool:
    return _origin(base) == _origin(url)


def _normalise_path(path: str) -> str:
    """Canonicalise a path for set comparison.

    `/index.html` → `/`, a trailing `index.html` is dropped, and a trailing
    slash is stripped from everything but the root. Applied identically to
    crawled and sitemap paths so trailing-slash / index.html differences
    wash out of the diff.
    """
    if not path:
        return "/"
    if path.endswith("/index.html"):
        path = path[: -len("index.html")]
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return path or "/"


def _ignored(path: str, ignore_paths: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, glob) for glob in ignore_paths)


def _within_base(base: str, path: str) -> bool:
    """Whether `path` is part of the site at `base`. For a site served
    under a sub-path (`https://org.github.io/project/`) the host root and
    its other projects are someone else's site."""
    prefix = urllib.parse.urlparse(base).path.rstrip("/")
    return not prefix or path == prefix or path.startswith(prefix + "/")


def _under_test(base: str, path: str) -> str:
    """The URL of a site path on the address under test.

    `path` is absolute on its host, the way a `<loc>` or a crawled page
    carries it. A base with a sub-path (a GitHub Pages project site,
    `https://org.github.io/project`) is where that path's own leading
    `/project` already points, so the prefix is taken off before the
    join; kept, it would be requested as `/project/project/…`. A path
    outside the sub-path is joined as it is: that is a build made for
    the host root and served under the base.
    """
    prefix = urllib.parse.urlparse(base).path.rstrip("/")
    if prefix and (path == prefix or path.startswith(prefix + "/")):
        path = path[len(prefix):]
    return urllib.parse.urljoin(base.rstrip("/") + "/", path.lstrip("/"))


def _rebase(base: str, loc: str) -> str:
    """Rebase a sitemap/llms `<loc>` onto the test origin.

    Sitemaps carry absolute production URLs even when served from a local
    build, so audit them against the origin under test. Never HEAD prod
    from a localhost run.
    """
    return _under_test(base, urllib.parse.urlparse(loc).path)


# ── crawl ────────────────────────────────────────────────────────


class _PageParser(HTMLParser):
    """The `<a href>` targets on a page, and its `<meta name="robots">`."""

    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []
        self.robots: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        if tag == "a" and values.get("href"):
            self.hrefs.append(values["href"])
        elif tag == "meta" and values.get("name", "").strip().lower() == "robots":
            self.robots.append(values.get("content", ""))


def _extract_hrefs(body: str) -> list[str]:
    parser = _PageParser()
    parser.feed(body)
    return parser.hrefs


def _is_html(ctype: str) -> bool:
    return any(ct in ctype.lower() for ct in HTML_CONTENT_TYPES)


def _fetch_html(url: str) -> _http.Response | None:
    """Fetch a URL; return the response iff it is a reachable 200 HTML page."""
    try:
        response = _fetch(url)
    except _FETCH_ERRORS:
        return None
    if response.status != 200 or not _is_html(response.content_type):
        return None
    return response


def _is_noindex(directives: list[str]) -> bool:
    """Whether robots directives (a meta tag's content, an `X-Robots-Tag`
    header) keep the page out of search results. Such a page does not
    belong in a sitemap, so its absence is not a gap."""
    words = {word.strip().lower() for value in directives for word in value.split(",")}
    return bool(words & {"noindex", "none"})


def _next_links(base: str, url: str, hrefs: list[str], visited: set[str], ignore_paths: list[str]) -> list[str]:
    """Unseen `<a href>` targets on the page at `url` that are part of the
    site: same origin, under the base, not ignored. `url` is where the
    page was served from after any redirect, which is what a browser
    resolves its relative links against."""
    out: list[str] = []
    for href in hrefs:
        target = urllib.parse.urljoin(url, href.strip())
        parsed = urllib.parse.urlparse(target)
        if not _http.is_http_url(target) or not _same_origin(base, target):
            continue
        if not _within_base(base, parsed.path or "/"):
            continue
        npath = _normalise_path(parsed.path or "/")
        if npath in visited or _ignored(npath, ignore_paths):
            continue
        out.append(parsed._replace(query="", fragment="").geturl())
    return out


class _Crawl(NamedTuple):
    pages: set[str]
    """Normalised paths of the indexable HTML pages reached."""
    capped: bool
    noindex: set[str]
    """Pages reached that ask to be left out of search results."""
    start_ok: bool
    """Whether the start page itself answered 200 with HTML."""


def _visit(base: str, url: str) -> tuple[str, list[str], bool] | None:
    """Fetch one page. Returns (its path, its links, whether it is
    noindex), or None when it is not an HTML page of this site.

    The path is the one the page was served from. A link to `/latest`
    that redirects to `/v2/` reaches the page `/v2/`, and that is the
    entry a sitemap should carry."""
    response = _fetch_html(url)
    if response is None:
        return None
    final = response.url or url
    final_path = urllib.parse.urlparse(final).path or "/"
    if not _same_origin(base, final) or not _within_base(base, final_path):
        return None
    parser = _PageParser()
    parser.feed(response.text)
    noindex = _is_noindex([*parser.robots, response.headers.get("x-robots-tag", "")])
    return _normalise_path(final_path), [urllib.parse.urljoin(final, h.strip()) for h in parser.hrefs], noindex


def _crawl(base: str, max_pages: int, ignore_paths: list[str]) -> _Crawl:
    """BFS from `/`, following same-origin `<a href>` links under the base.

    Only server-rendered links are seen, so a JS-rendered SPA under-crawls.
    Point the check at built static output for those.
    """
    start = urllib.parse.urljoin(base.rstrip("/") + "/", "")
    queue: list[str] = [start]
    visited: set[str] = set()
    crawled: set[str] = set()
    noindex: set[str] = set()
    start_ok = False

    while queue:
        url = queue.pop(0)
        requested = _normalise_path(urllib.parse.urlparse(url).path or "/")
        if requested in visited:
            continue
        visited.add(requested)

        page = _visit(base, url)
        if page is None:
            continue
        path, links, page_noindex = page
        start_ok = start_ok or url == start
        visited.add(path)
        if not _ignored(path, ignore_paths):
            (noindex if page_noindex else crawled).add(path)
        if len(crawled) >= max_pages:
            return _Crawl(crawled, True, noindex, start_ok)

        queue.extend(_next_links(base, url, links, visited, ignore_paths))

    return _Crawl(crawled, False, noindex, start_ok)


# ── sitemap parsing ──────────────────────────────────────────────


def _collect_index(base: str, root: ET.Element, seen: set[str]) -> tuple[dict[str, str], str | None]:
    """Recurse a `<sitemapindex>` into its child sitemaps over HTTP."""
    paths: dict[str, str] = {}
    for sitemap_el in root.findall(f"{SITEMAP_NS}sitemap"):
        loc = sitemap_el.find(f"{SITEMAP_NS}loc")
        if loc is None or not loc.text:
            continue
        child_paths, err = _collect_sitemap(base, _rebase(base, loc.text.strip()), seen)
        if err:
            return {}, err
        paths = {**child_paths, **paths}
    return paths, None


def _sitemap_text(response: _http.Response) -> str:
    """The sitemap's XML. A child sitemap may be served gzipped
    (`sitemap-0.xml.gz`); the protocol allows it and generators emit it."""
    if not response.body.startswith(_GZIP_MAGIC):
        return response.text
    with gzip.GzipFile(fileobj=io.BytesIO(response.body)) as unpacked:
        return unpacked.read(MAX_SITEMAP_BYTES).decode("utf-8-sig", errors="replace")


def _parse_sitemap_xml(body: str) -> tuple[ET.Element | None, str | None]:
    """Parse sitemap bytes into a root element, or (None, error)."""
    try:
        # Encode so ElementTree accepts the `<?xml encoding=...?>` declaration.
        # nosemgrep: python.lang.security.use-defused-xml-parse.use-defused-xml-parse
        return ET.fromstring(body.encode("utf-8")), None  # nosec B314
    except ET.ParseError as e:
        return None, f"invalid sitemap XML: {e}"


def _urlset_paths(root: ET.Element) -> dict[str, str]:
    """`<loc>` paths of a `<urlset>`, keyed by their normalised form.

    The value is the path as the sitemap wrote it. That is the one to
    request: `/landing/` and `/landing` compare equal, but a host with
    strict routing answers only the first."""
    paths: dict[str, str] = {}
    for url_el in root.findall(f"{SITEMAP_NS}url"):
        loc = url_el.find(f"{SITEMAP_NS}loc")
        if loc is None or not loc.text:
            continue
        path = urllib.parse.urlparse(loc.text.strip()).path or "/"
        paths.setdefault(_normalise_path(path), path)
    return paths


def _collect_sitemap(base: str, sitemap_url: str, seen: set[str]) -> tuple[dict[str, str], str | None]:
    """Fetch + parse a sitemap, recursing into index files over HTTP.

    Returns (normalised path → path as written, error). The error is a
    string on an unreachable / invalid sitemap (a hard-fail), else None.
    Child sitemap URLs are rebased onto the test origin.
    """
    if sitemap_url in seen:
        return {}, None
    seen.add(sitemap_url)
    name = urllib.parse.urlparse(sitemap_url).path

    try:
        response = _fetch(sitemap_url)
    except _FETCH_ERRORS as e:
        return {}, f"sitemap not reachable ({name}): {type(e).__name__}: {e}"
    if response.status != 200:
        return {}, f"{name}: HTTP status {response.status} (expected 200)"

    try:
        body = _sitemap_text(response)
    except (OSError, EOFError) as e:
        return {}, f"{name}: could not be unpacked as gzip: {e}"
    root, parse_err = _parse_sitemap_xml(body)
    if parse_err:
        return {}, f"{name}: {parse_err}"

    if root.tag == f"{SITEMAP_NS}sitemapindex":
        return _collect_index(base, root, seen)
    if root.tag == f"{SITEMAP_NS}urlset":
        return _urlset_paths(root), None
    return {}, f"{name}: unexpected root element {root.tag!r} (expected urlset or sitemapindex)"


# ── llms.txt parsing ─────────────────────────────────────────────


def _llms_paths(base: str, llms_path: str) -> tuple[set[str] | None, str | None]:
    """Return (set of normalised link paths, error).

    A missing / unreachable llms.txt yields (None, note). The `llms-txt`
    check owns its existence, so here it's advisory only.

    Links are compared by path, not origin: llms.txt commonly points at its
    pages with absolute production URLs, so an origin filter would wrongly
    drop every internal link on a localhost run (and behave differently in
    CI vs prod). External links (github, other sites) simply won't share a
    path with a crawled page, so they don't create false coverage.
    """
    url = urllib.parse.urljoin(base.rstrip("/") + "/", llms_path.lstrip("/"))
    try:
        response = _fetch(url)
    except _FETCH_ERRORS as e:
        return None, f"llms.txt not reachable ({type(e).__name__}), so skipping llms cross-check"
    if response.status != 200:
        return None, f"llms.txt returned HTTP {response.status}, so skipping llms cross-check"

    paths: set[str] = set()
    for link in _extract_links(response.text):
        target = urllib.parse.urljoin(url, link)
        parsed = urllib.parse.urlparse(target)
        if not _http.is_http_url(target):
            continue
        paths.add(_normalise_path(parsed.path or "/"))
    return paths, None


# ── audit ────────────────────────────────────────────────────────


def _result(
    base: str,
    sitemap_url: str,
    crawled: set[str],
    sitemap_count: int,
    issues: list[str],
    notes: list[str],
    missing: list[str],
    dead: list[dict],
    orphans: list[str],
    llms_gaps: list[str],
) -> dict:
    return {
        "url": base,
        "sitemap_url": sitemap_url,
        "status": "fail" if issues else "pass",
        "issues": issues,
        "notes": notes,
        "crawled_count": len(crawled),
        "sitemap_count": sitemap_count,
        "missing_pages": missing,
        "dead_entries": dead,
        "orphan_entries": orphans,
        "llms_gaps": llms_gaps,
    }


def _diff_extra(
    base: str, extra: dict[str, str], allow_orphans: bool, issues: list[str], notes: list[str]
) -> tuple[list[dict], list[str]]:
    """Classify sitemap entries not in the crawl → dead (fail) or orphan (advisory).

    `extra` maps each entry's normalised path to the path its `<loc>`
    carries, which is the one probed."""
    dead: list[dict] = []
    orphans: list[str] = []
    for path in sorted(extra):
        ok, detail = _head_ok(_under_test(base, extra[path]))
        if not ok:
            dead.append({"path": path, "detail": detail})
            issues.append(f"Stale sitemap entry (unreachable {detail}): {path}")
        else:
            orphans.append(path)
            (notes if allow_orphans else issues).append(
                f"Sitemap entry not internally linked (orphan): {path}"
            )
    return dead, orphans


# Advisory llms.txt gaps sharing a first path segment collapse into one
# note from this many pages: taxonomy and listing pages come in dozens.
LLMS_COLLAPSE_AT = 5


def _llms_gap_notes(gaps: list[str]) -> list[str]:
    """One note per gap, except a section of LLMS_COLLAPSE_AT+ pages, which gets one line."""
    by_section: dict[str, list[str]] = {}
    for path in gaps:
        section = path.split("/", 2)[1] if path.count("/") >= 2 else ""
        by_section.setdefault(section, []).append(path)
    notes: list[str] = []
    for section, paths in by_section.items():
        if section and len(paths) >= LLMS_COLLAPSE_AT:
            notes.append(
                f"{len(paths)} reachable pages under /{section}/ are not listed in llms.txt "
                f"(llms.txt is curated; `llms_ignore_paths: ['/{section}/*']` silences a listing section)"
            )
        else:
            notes.extend(f"Reachable page not listed in llms.txt: {path}" for path in paths)
    return notes


def _diff_llms(
    base: str,
    llms_path: str,
    crawled: set[str],
    llms_ignore_paths: list[str],
    require_llms_complete: bool,
    issues: list[str],
    notes: list[str],
) -> list[str]:
    """Advisory (unless required) diff of crawled pages against llms.txt links.

    `llms_ignore_paths` drops pages from this diff only, so a taxonomy
    section can be left out of the curated llms.txt without losing its
    sitemap coverage.
    """
    llms_paths, llms_err = _llms_paths(base, llms_path)
    if llms_err:
        notes.append(llms_err)
        return []
    if llms_paths is None:
        return []
    gaps = sorted(p for p in crawled - llms_paths if not _ignored(p, llms_ignore_paths))
    if require_llms_complete:
        issues.extend(f"Reachable page not listed in llms.txt: {path}" for path in gaps)
    else:
        notes.extend(_llms_gap_notes(gaps))
    return gaps


def _audit(
    base: str,
    sitemap_path: str,
    llms_path: str,
    max_pages: int,
    ignore_paths: list[str],
    llms_ignore_paths: list[str],
    allow_orphans: bool,
    require_llms_complete: bool,
) -> dict:
    _http.require_safe_url(base, _LABEL)  # fail fast; the crawl/collect loops swallow scheme errors
    issues: list[str] = []
    notes: list[str] = []

    crawl = _crawl(base, max_pages, ignore_paths)
    crawled = crawl.pages
    if not crawl.start_ok:
        # Nothing was compared against the sitemap, so "complete" would be
        # a verdict on no evidence.
        issues.append(
            "The start page did not answer 200 with HTML, so the site could not be crawled "
            "and the sitemap was not compared against it"
        )
    if crawl.capped:
        output.warn(f"Crawl hit max_pages={max_pages}; diff covers the first {len(crawled)} pages only")
        notes.append(f"Crawl capped at max_pages={max_pages}; pages beyond the cap were not checked")

    sitemap_url = urllib.parse.urljoin(base.rstrip("/") + "/", sitemap_path.lstrip("/"))
    sitemap_paths, sitemap_err = _collect_sitemap(base, sitemap_url, set())
    if sitemap_err:
        issues.append(sitemap_err)
        return _result(base, sitemap_url, crawled, 0, issues, notes, [], [], [], [])

    sitemap_paths = {p: loc for p, loc in sitemap_paths.items() if not _ignored(p, ignore_paths)}

    # crawled − sitemap → reachable but unlisted → incompleteness (hard-fail)
    missing_pages = sorted(crawled - sitemap_paths.keys())
    for path in missing_pages:
        issues.append(f"Reachable page missing from sitemap.xml: {path}")

    for path in sorted(crawl.noindex & sitemap_paths.keys()):
        notes.append(f"Sitemap lists a page that asks not to be indexed (noindex): {path}")
    extra = {p: loc for p, loc in sitemap_paths.items() if p not in crawled and p not in crawl.noindex}
    dead_entries, orphan_entries = _diff_extra(base, extra, allow_orphans, issues, notes)
    llms_gaps = _diff_llms(
        base, llms_path, crawled, llms_ignore_paths, require_llms_complete, issues, notes
    )

    return _result(
        base, sitemap_url, crawled, len(sitemap_paths), issues, notes,
        missing_pages, dead_entries, orphan_entries, llms_gaps,
    )


# ── markdown report ──────────────────────────────────────────────


def _build_markdown_report(result: dict) -> str:
    lines: list[str] = []
    lines.append("# 🗺️ sitemap Report")
    lines.append("")
    lines.append(f"**Site:** {result['url']}")
    lines.append("")
    lines.append(f"**Sitemap:** {result['sitemap_url']}")
    lines.append("")
    lines.append(f"**Overall:** {'✅ PASS' if result['status'] == 'pass' else '❌ FAIL'}")
    lines.append("")
    lines.append(
        f"**Pages crawled:** {result['crawled_count']} · "
        f"**Sitemap entries:** {result['sitemap_count']}"
    )
    lines.append("")
    lines.extend(_report.render_issues(result["issues"]))
    lines.extend(_report.render_notes(result["notes"]))
    lines.append("---")
    lines.append("")
    lines.append("## How to Fix")
    lines.append("")
    lines.append(
        "- **The durable fix is to generate the file, not hand-edit it.** Missing and stale entries "
        "mean your sitemap has drifted from your routes. Rather than hand-patching each "
        "`<loc>`, generate `sitemap.xml` (and `llms.txt`) from your route inventory at "
        "build time, using a framework sitemap integration (e.g. `@astrojs/sitemap`) or a "
        "build-time endpoint that iterates your content. A generated file can't drift. "
        "See [docs/reliability/SITEMAP.md](../../../docs/reliability/SITEMAP.md)."
    )
    lines.append(
        "- **Reachable page missing from sitemap** → add it (or, better, regenerate it as "
        "described above). This is the incompleteness the check guards against."
    )
    lines.append(
        "- **Stale sitemap entry (unreachable)** → the `<loc>` 404s; remove the deleted "
        "page or fix its URL."
    )
    lines.append(
        "- **Orphan** → a real page that nothing links to. Add an internal link, or accept "
        "it (`reliability.sitemap.allow_orphans: true`, the default, keeps orphans advisory)."
    )
    lines.append("")
    return "\n".join(lines) + "\n"


def _write_reports(result: dict) -> None:
    _report.write_reports(REPORT_JSON, REPORT_MD, result, _build_markdown_report)


def _print_result(result: dict) -> None:
    icon = "✅" if result["status"] == "pass" else "❌"
    output._emit(f"  {icon} {result['url']} ({result['crawled_count']} pages crawled)")
    for issue in result["issues"]:
        output._emit(f"      - {issue}")


# ── CLI entrypoint ───────────────────────────────────────────────


def _parse_args(args: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="slopstopper run reliability:sitemap", add_help=False)
    p.add_argument("url_positional", nargs="?", default=None, help="Base URL to audit")
    p.add_argument("--url", default=None, help="Base URL to audit")
    p.add_argument("--path", default=None, help="Path to sitemap.xml (default: /sitemap.xml)")
    p.add_argument("--llms-path", default=None, help="Path to llms.txt (default: /llms.txt)")
    p.add_argument("--max-pages", type=int, default=None, help="Crawl bound (default: 200)")
    p.add_argument("--ignore", action="append", default=None, help="Glob to exclude (repeatable)")
    p.add_argument(
        "--llms-ignore", action="append", default=None,
        help="Glob to leave out of the llms.txt diff only (repeatable)",
    )
    p.add_argument(
        "--strict-orphans",
        action="store_true",
        help="Fail on sitemap entries that nothing links to",
    )
    p.add_argument(
        "--require-llms-complete",
        action="store_true",
        help="Fail if a reachable page is missing from llms.txt",
    )
    p.add_argument("--help", "-h", action="help")
    return p.parse_args(args or [])


def _resolve_url(parsed_url: str | None) -> str | None:
    return parsed_url or os.environ.get("SITEMAP_TEST_URL")


def _resolve_path(parsed_path: str | None) -> str:
    return (
        parsed_path
        or os.environ.get("SITEMAP_PATH")
        or config.get("reliability.sitemap.sitemap_path")
        or DEFAULT_PATH
    )


def _resolve_opts(parsed: argparse.Namespace) -> dict:
    """Resolve every knob (flag > env > config) into `_audit` kwargs."""
    return {
        "sitemap_path": _resolve_path(parsed.path),
        "llms_path": parsed.llms_path or config.get("reliability.sitemap.llms_path") or DEFAULT_LLMS_PATH,
        "max_pages": parsed.max_pages or config.get_int("reliability.sitemap.max_pages", DEFAULT_MAX_PAGES),
        "ignore_paths": list(parsed.ignore or config.get("reliability.sitemap.ignore_paths", []) or []),
        "llms_ignore_paths": list(
            parsed.llms_ignore or config.get("reliability.sitemap.llms_ignore_paths", []) or []
        ),
        "allow_orphans": not parsed.strict_orphans
        and config.get_bool("reliability.sitemap.allow_orphans", True),
        "require_llms_complete": parsed.require_llms_complete
        or config.get_bool("reliability.sitemap.require_llms_complete", False),
    }


def run(args: list[str] | None = None) -> int:
    parsed = _parse_args(args)
    url = _resolve_url(parsed.url_positional or parsed.url)
    if not url:
        output.error("sitemap target URL is required")
        output._emit("Usage:")
        output._emit("  slopstopper run reliability:sitemap -- --url https://your-site.example.com")
        output._emit("  SITEMAP_TEST_URL=https://your-site slopstopper run reliability:sitemap")
        return 2

    if (rc := refuse_unsafe_url(url, _LABEL)) is not None:
        return rc

    output.status("🗺️", f"sitemap completeness audit against: {url}")
    output.separator()

    try:
        result = _audit(url, **_resolve_opts(parsed))
    except ValueError as e:
        # A bad input the up-front URL guard couldn't see (a configured path
        # that composes to an unusable URL): the check could not run.
        output.error(str(e))
        return 2

    _write_reports(result)
    _print_result(result)

    output.separator()
    if result["status"] == "pass":
        output.success("sitemap.xml is complete and free of dead entries.")
        return 0
    output.error("Failures detected. See .ss/reports/sitemap/sitemap-report.md for full details.")
    return 1
