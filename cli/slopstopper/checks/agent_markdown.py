"""Markdown-for-agents audit (in-CLI implementation).

Asks each page for a markdown version of itself, the form an AI agent
reads most cheaply, and checks that what comes back is the page. A page
can offer one three ways, and any of them counts:

  negotiate  a request with `Accept: text/markdown` is answered with
             `Content-Type: text/markdown` (a CDN can do this at the edge
             with no build change: Cloudflare's "Markdown for Agents")
  link       the page's head names it:
             `<link rel="alternate" type="text/markdown" href="…">`
  twin       a file at the page's URL plus `.md` (llmstxt.org), or the
             `.html` swapped for `.md`

Serving markdown is an unratified convention, so the bar follows
`reliability:llms-txt`: by default only what a site *offers and gets
wrong* fails. A markdown version that is HTML, is empty, lacks the page's
heading or carries a small fraction of its text fails; so does a `<link>`
that names a markdown file which is not there. A page that offers none is
a note, until `require` says otherwise:

  false     (default) a page without markdown is a note
  true      a page without markdown fails
  deployed  it fails, except on a local build (a loopback URL), where a
            CDN's conversion cannot be seen

Each page's markdown is also sized in tokens (the server's
`x-markdown-tokens` when it sends one, else an estimate), with a note
over `max_tokens`.

CLI surface:
  slopstopper run reliability:agent-markdown -- --url URL [--pages /,/docs]
        [--require {false,true,deployed}] [--routes negotiate,link,twin]

Stdlib-only (urllib + html.parser). Writes
.ss/reports/agent-markdown/agent-markdown-report.{md,json}.

Configuration (.slopstopper.yml, all optional):

    pages:
      agent_markdown: /,/docs     # falls back to pages.seo, then /
    reliability:
      agent_markdown:
        require: false            # false | true | deployed
        routes: [negotiate, link, twin]
        min_share: 0.25           # markdown text / page text, below which it fails
        max_tokens: 25000         # note when a page's markdown is larger; 0 = no note

Env-var equivalents the CLI also honours (precedence: flag > env > config):
  AGENT_MARKDOWN_TEST_URL   base URL to audit (required)
  AGENT_MARKDOWN_PAGES      comma-separated paths
  AGENT_MARKDOWN_REQUIRE    false | true | deployed

See .slopstopper.yml.example for the canonical schema.

Exit codes:
  0: every markdown version offered is sound (and present, where required)
  1: failures detected
  2: the URL is missing, or its scheme is not http/https
"""

from __future__ import annotations

import argparse
import math
import os
import re
import urllib.error
import urllib.parse
from pathlib import Path

from slopstopper import config, discovery, output
from slopstopper.checks import _http, _pagetext, _report
from slopstopper.checks._contract import refuse_unsafe_url

REPORT_DIR = Path(".ss/reports/agent-markdown")
REPORT_JSON = REPORT_DIR / "agent-markdown-report.json"
REPORT_MD = REPORT_DIR / "agent-markdown-report.md"
USER_AGENT = "SlopStopper-AgentMarkdown-Check/1.0"

ROUTES = ("negotiate", "link", "twin")
REQUIRE_MODES = ("false", "true", "deployed")
DEFAULT_MIN_SHARE = 0.25
DEFAULT_MAX_TOKENS = 25000
# What a client that prefers markdown sends. The HTML fallback keeps a
# server that knows nothing of markdown answering as it always does.
NEGOTIATE_ACCEPT = "text/markdown, text/html;q=0.8"
# Types a markdown file is served as. A static host that does not know
# `.md` sends the last one; an agent reads the body all the same.
MARKDOWN_TYPES = ("text/markdown", "text/x-markdown", "text/plain", "application/octet-stream")
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# Consumed by `slopstopper emit reliability:agent-markdown --target pr-comment`.
# No issue keys: the check's exit code fails the workflow, no main-branch
# issue is created.
META = {
    "report_path": str(REPORT_MD),
    "comment_discriminator": "📝 Markdown for agents",
}

_LABEL = "agent-markdown check"
_NOT_WORD = re.compile(r"[\W_]+", re.UNICODE)


# ── fetching ─────────────────────────────────────────────────────


def _fetch(url: str, accept: str = "text/html") -> _http.Response:
    """GET `url` with an `Accept` header. A 4xx/5xx is returned as a
    response with that status, not raised: a markdown twin that is not
    there is the common case, not an error."""
    try:
        with _http.open_url(url, USER_AGENT, headers={"Accept": accept}, label=_LABEL) as resp, _http.transport_errors():
            return _http.Response(
                resp.status,
                resp.headers.get("Content-Type", ""),
                resp.read(),
                resp.geturl(),
                {key.lower(): value for key, value in resp.headers.items()},
            )
    except urllib.error.HTTPError as e:
        return _http.Response(e.code, "", b"", url, {})


def _media_type(content_type: str) -> str:
    return content_type.split(";")[0].strip().lower()


def _looks_like_html(response: _http.Response) -> bool:
    start = response.text.lstrip()[:200].lower()
    return _media_type(response.content_type) in ("text/html", "application/xhtml+xml") or start.startswith(
        ("<!doctype html", "<html")
    )


def _is_markdown(response: _http.Response, strict: bool = False) -> bool:
    """A 200 with a body that is not HTML, served as a type markdown is
    served as. `strict` is for negotiation, where `text/markdown` is the
    whole of the contract."""
    if response.status != 200 or not response.text.strip() or _looks_like_html(response):
        return False
    kind = _media_type(response.content_type)
    return kind == "text/markdown" if strict else kind in MARKDOWN_TYPES


# ── the three routes ─────────────────────────────────────────────


def _twin_candidates(page_url: str) -> list[str]:
    """Where a page's markdown twin would be. llmstxt.org: the page's URL
    plus `.md`, and `index.html.md` for a URL with no file name. A site
    that writes `page.md` beside `page.html` is as common, so that too."""
    parts = urllib.parse.urlsplit(page_url)
    path = parts.path or "/"
    if path.endswith("/"):
        paths = [path + "index.html.md", path + "index.md"]
    else:
        paths = [path + ".md"]
        stem, dot, ext = path.rpartition(".")
        if dot and ext.lower() in ("html", "htm"):
            paths.append(stem + ".md")
    return [urllib.parse.urlunsplit(parts._replace(path=p, query="", fragment="")) for p in paths]


def _found(route: str, response: _http.Response) -> dict:
    return {"route": route, "url": response.url, "response": response}


def _try_negotiate(page_url: str, page: dict) -> tuple[dict | None, list[str]]:
    response = _fetch(page_url, NEGOTIATE_ACCEPT)
    return (_found("negotiate", response), []) if _is_markdown(response, strict=True) else (None, [])


def _try_link(page_url: str, page: dict) -> tuple[dict | None, list[str]]:
    """The page's own `<link rel="alternate" type="text/markdown">`. A link
    that names nothing readable is a failure whatever `require` says: the
    page tells every agent to fetch it."""
    for href in page["markdown_links"]:
        target = urllib.parse.urljoin(page_url, href)
        if not _http.is_http_url(target):
            return None, [f'`<link rel="alternate" type="text/markdown">` names `{href}`, which is not an http(s) URL']
        response = _fetch(target, "text/markdown, text/plain;q=0.9, */*;q=0.1")
        if _is_markdown(response):
            return _found("link", response), []
        got = "an HTML page" if response.status == 200 and _looks_like_html(response) else f"HTTP {response.status}"
        if response.status == 200 and not response.text.strip():
            got = "an empty body"
        return None, [f'`<link rel="alternate" type="text/markdown">` names `{href}`, which returned {got}']
    return None, []


def _try_twin(page_url: str, page: dict) -> tuple[dict | None, list[str]]:
    for candidate in _twin_candidates(page_url):
        response = _fetch(candidate, "text/markdown, text/plain;q=0.9, */*;q=0.1")
        if _is_markdown(response):
            return _found("twin", response), []
    return None, []


_TRY = {"negotiate": _try_negotiate, "link": _try_link, "twin": _try_twin}


# ── is the markdown the page? ────────────────────────────────────


def _key(text: str) -> str:
    """Letters and digits only, lowercased: `# Stop the *slop*.` and
    `Stop the slop.` compare equal."""
    return _NOT_WORD.sub("", text).lower()


def _tokens(response: _http.Response) -> tuple[int, bool]:
    """(tokens, estimated). The server's own count when it sends one,
    else roughly four characters to a token."""
    header = response.headers.get("x-markdown-tokens", "").strip()
    if header.isdigit():
        return int(header), False
    return math.ceil(len(response.text) / 4), True


def _judge(found: dict, page: dict, min_share: float, max_tokens: int) -> tuple[dict, list[str], list[str]]:
    """Compare a markdown version with the page it stands for. Returns
    (facts for the report, issues, notes)."""
    response: _http.Response = found["response"]
    issues: list[str] = []
    notes: list[str] = []
    markdown = response.text
    md_chars = len(_pagetext.squash(markdown).replace(" ", ""))
    in_main = page["main_chars"] is not None
    page_chars = page["main_chars"] if in_main else page["chars"]
    share = round(md_chars / page_chars, 2) if page_chars else None

    # The `<h1>` only: a `<title>` often carries the site's name too, which
    # a page's own markdown has no reason to repeat.
    heading = page["h1"]
    if _key(heading) and _key(heading) not in _key(markdown):
        issues.append(f"The markdown version does not contain the page's heading ({heading!r}): it is not this page")
    if share is not None and share < min_share:
        issues.append(
            f"The markdown version carries {md_chars} characters against the page's {page_chars} "
            f"({share:.0%}, floor {min_share:.0%}): most of the page is missing from it"
        )
    kind = _media_type(response.content_type)
    if kind not in ("text/markdown", "text/x-markdown"):
        notes.append(f"The markdown version is served as {kind or 'no content type'!r}, not `text/markdown`")

    tokens, estimated = _tokens(response)
    if max_tokens > 0 and tokens > max_tokens:
        notes.append(f"The markdown version is about {tokens:,} tokens, over the {max_tokens:,} noted as heavy for an agent's context")
    facts = {
        "route": found["route"],
        "markdown_url": found["url"],
        "tokens": tokens,
        "tokens_estimated": estimated,
        "markdown_chars": md_chars,
        "page_chars": page_chars,
        "share": share,
    }
    return facts, issues, notes


# ── one page ─────────────────────────────────────────────────────


def _is_local(url: str) -> bool:
    return (urllib.parse.urlsplit(url).hostname or "").lower() in _LOOPBACK_HOSTS


def _required_here(require: str, base: str) -> bool:
    return require == "true" or (require == "deployed" and not _is_local(base))


def _missing_reason(routes: tuple[str, ...]) -> str:
    tried = {
        "negotiate": "`Accept: text/markdown` was answered with HTML",
        "link": 'the page has no `<link rel="alternate" type="text/markdown">`',
        "twin": "no `.md` twin answered",
    }
    return "; ".join(tried[route] for route in routes)


def _check_page(base: str, path: str, settings: dict) -> dict:
    page_url = urllib.parse.urljoin(base.rstrip("/") + "/", path.lstrip("/"))
    result: dict = {"url": page_url, "status": "pass", "route": None, "issues": [], "notes": []}
    try:
        html = _fetch(page_url)
        if html.status != 200:
            result.update(status="fail", issues=[f"HTTP status {html.status}"])
            return result
        page = _pagetext.visible_text(html.text)
        found = None
        for route in settings["routes"]:
            found, issues = _TRY[route](page_url, page)
            result["issues"].extend(issues)
            if found or issues:
                break
        if found:
            facts, issues, notes = _judge(found, page, settings["min_share"], settings["max_tokens"])
            result.update(facts)
            result["issues"].extend(issues)
            result["notes"].extend(notes)
        elif not result["issues"]:
            missing = f"No markdown version: {_missing_reason(settings['routes'])}"
            result["missing"] = True
            (result["issues"] if _required_here(settings["require"], base) else result["notes"]).append(missing)
    except (urllib.error.URLError, TimeoutError) as e:
        result.update(status="error", issues=[f"Failed to fetch: {type(e).__name__}: {e}"])
        return result
    result["status"] = "fail" if result["issues"] else "pass"
    return result


# ── markdown report ──────────────────────────────────────────────


def _summary(results: list[dict]) -> dict:
    offered = [r for r in results if r.get("route")]
    return {
        "pages": len(results),
        "offered": len(offered),
        "failed": sum(1 for r in results if r["status"] != "pass"),
        "tokens": sum(r.get("tokens", 0) for r in offered),
    }


def _page_row(result: dict) -> str:
    icon = {"pass": "✅", "fail": "❌", "error": "💥"}.get(result["status"], "•")
    if not result.get("route"):
        return f"| {icon} `{result['url']}` | none | | | |"
    tokens = f"{'~' if result['tokens_estimated'] else ''}{result['tokens']:,}"
    share = f"{result['share']:.0%}" if result["share"] is not None else "n/a"
    return f"| {icon} `{result['url']}` | `{result['markdown_url']}` | {result['route']} | {tokens} | {share} |"


def _build_markdown_report(report: dict) -> str:
    results = report["pages"]
    summary = report["summary"]
    lines = [
        "# 📝 Markdown for agents Report",
        "",
        f"**Base URL:** {report['base_url']}",
        "",
        f"**Overall:** {'✅ PASS' if report['overall'] == 'pass' else '❌ FAIL'}",
        "",
        f"**Pages offering markdown:** {summary['offered']} of {summary['pages']} "
        f"(a page without one {'fails' if report['required'] else 'is a note'}: `require: {report['require']}`)",
        "",
        "| Page | Markdown version | Route | Tokens | Text carried |",
        "|---|---|---|---|---|",
    ]
    lines.extend(_page_row(result) for result in results)
    lines.append("")
    # A site that offers none says so once, not once a page.
    unoffered = [r for r in results if r.get("missing") and not r["issues"]]
    if unoffered:
        reason = _missing_reason(tuple(report["routes"]))
        lines.extend(_report.render_notes([f"{len(unoffered)} page(s) offer no markdown version: {reason}"]))
    for result in results:
        if not result["issues"] and (result in unoffered or not result["notes"]):
            continue
        lines.append(f"## {result['url']}")
        lines.append("")
        lines.extend(_report.render_issues(result["issues"]))
        lines.extend(_report.render_notes(result["notes"]))
    lines.extend([
        "---",
        "",
        "## How to Fix",
        "",
        "- **No markdown version** → pick one route. Behind Cloudflare: turn on **Markdown for Agents** "
        "(AI Crawl Control), which answers `Accept: text/markdown` at the edge with no build change. "
        "A static build: write a `.md` beside each page, or name one in the head with "
        '`<link rel="alternate" type="text/markdown" href="…">`; `slopstopper markdown build <dir>` '
        "does both for a directory of HTML pages. See "
        "[docs/reliability/AGENT_MARKDOWN.md](../../../docs/reliability/AGENT_MARKDOWN.md).",
        "- **Does not contain the page's heading / carries too little** → the markdown is not this page: a "
        "single-page app's fallback answering every path, a stale twin, or a conversion of an empty shell. "
        "Open the URL in the table.",
        "- **`<link>` names a file that is not there** → fix the `href` or publish the file. The page sends "
        "every agent to it.",
        "",
    ])
    return "\n".join(lines) + "\n"


def _write_reports(report: dict) -> None:
    _report.write_reports(REPORT_JSON, REPORT_MD, report, _build_markdown_report)


def _print_results(results: list[dict]) -> None:
    for result in results:
        icon = {"pass": "✅", "fail": "❌", "error": "💥"}.get(result["status"], "•")
        via = f"  ({result['route']}, {'~' if result['tokens_estimated'] else ''}{result['tokens']:,} tokens)" if result.get("route") else "  (no markdown)"
        output._emit(f"  {icon} {result['url']}{via}")
        for issue in result["issues"]:
            output._emit(f"      - {issue}")


# ── CLI entrypoint ───────────────────────────────────────────────


def _parse_args(args: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="slopstopper run reliability:agent-markdown", add_help=False)
    p.add_argument("url_positional", nargs="?", default=None, help="Base URL to audit")
    p.add_argument("--url", default=None, help="Base URL to audit")
    p.add_argument("--pages", default=None, help="Comma-separated paths (default: pages.agent_markdown, pages.seo, then /)")
    p.add_argument("--require", choices=REQUIRE_MODES, default=None, help="Whether a page without markdown fails")
    p.add_argument("--routes", default=None, help=f"Comma-separated routes to try, in order (default: {','.join(ROUTES)})")
    p.add_argument("--help", "-h", action="help")
    return p.parse_args(args or [])


def _resolve_url(parsed_url: str | None) -> str | None:
    return parsed_url or os.environ.get("AGENT_MARKDOWN_TEST_URL")


def _resolve_pages(parsed_pages: str | None) -> list[str]:
    """Flag, then AGENT_MARKDOWN_PAGES, then `pages.agent_markdown`, then
    the pages the SEO check audits, then `/`."""
    raw = parsed_pages or os.environ.get("AGENT_MARKDOWN_PAGES", "").strip()
    if not raw:
        raw = discovery.configured_pages_csv("agent_markdown", "") or discovery.configured_pages_csv("seo", "/")
    return [p.strip() for p in raw.split(",") if p.strip()] or ["/"]


def _resolve_require(flag: str | None) -> str:
    """A YAML `true` / `false` arrives as a boolean; `deployed` as text."""
    raw = flag or os.environ.get("AGENT_MARKDOWN_REQUIRE", "").strip() or config.get("reliability.agent_markdown.require", "false")
    value = str(raw).strip().lower()
    if value not in REQUIRE_MODES:
        output.info(f"reliability.agent_markdown.require: {raw!r} is not one of {', '.join(REQUIRE_MODES)}; using `false`.")
        return "false"
    return value


def _resolve_routes(flag: str | None) -> tuple[str, ...]:
    raw = [r.strip().lower() for r in flag.split(",")] if flag else [
        str(r).strip().lower() for r in config.get_list("reliability.agent_markdown.routes", list(ROUTES))
    ]
    routes = tuple(dict.fromkeys(r for r in raw if r in ROUTES))
    unknown = [r for r in raw if r and r not in ROUTES]
    if unknown:
        output.info(f"reliability.agent_markdown.routes: ignoring {', '.join(unknown)} (the routes are {', '.join(ROUTES)}).")
    return routes or ROUTES


def _resolve_number(key: str, default: float, cast: type) -> float:
    raw = config.get(f"reliability.agent_markdown.{key}")
    try:
        return max(0, cast(str(raw).strip())) if raw is not None else default
    except ValueError:
        output.info(f"reliability.agent_markdown.{key}: {raw!r} is not a number; using {default}.")
        return default


def _settings(parsed: argparse.Namespace) -> dict:
    return {
        "require": _resolve_require(parsed.require),
        "routes": _resolve_routes(parsed.routes),
        "min_share": float(_resolve_number("min_share", DEFAULT_MIN_SHARE, float)),
        "max_tokens": int(_resolve_number("max_tokens", DEFAULT_MAX_TOKENS, int)),
    }


def _verdict(report: dict) -> int:
    summary = report["summary"]
    output.separator()
    if report["overall"] != "pass":
        output.error("Failures detected. See .ss/reports/agent-markdown/agent-markdown-report.md for full details.")
        return 1
    if not summary["offered"]:
        output.success(f"No page offers a markdown version; nothing offered is broken (`require: {report['require']}`).")
        output._emit("   An agent reads these pages as HTML. docs/reliability/AGENT_MARKDOWN.md has the three ways to offer one.")
    else:
        output.success(f"{summary['offered']} of {summary['pages']} page(s) offer a sound markdown version.")
    return 0


def run(args: list[str] | None = None) -> int:
    parsed = _parse_args(args)
    url = _resolve_url(parsed.url_positional or parsed.url)
    if not url:
        output.error("agent-markdown target URL is required")
        output._emit("Usage:")
        output._emit("  slopstopper run reliability:agent-markdown -- --url https://your-site.example.com")
        output._emit("  AGENT_MARKDOWN_TEST_URL=https://your-site slopstopper run reliability:agent-markdown")
        return 2

    if (rc := refuse_unsafe_url(url, _LABEL)) is not None:
        return rc

    pages = _resolve_pages(parsed.pages)
    settings = _settings(parsed)

    output.status("📝", f"Markdown-for-agents audit against: {url}")
    output._emit(f"   Pages: {len(pages)} · routes: {', '.join(settings['routes'])} · require: {settings['require']}")
    output.separator()

    try:
        results = [_check_page(url, path, settings) for path in pages]
    except ValueError as e:
        # A bad input the up-front URL guard couldn't see (a configured path
        # that composes to an unusable URL): the check could not run.
        output.error(str(e))
        return 2

    report = {
        "base_url": url,
        "overall": "pass" if all(r["status"] == "pass" for r in results) else "fail",
        "require": settings["require"],
        "routes": list(settings["routes"]),
        "required": _required_here(settings["require"], url),
        "summary": _summary(results),
        "pages": results,
    }
    _write_reports(report)
    _print_results(results)
    return _verdict(report)
