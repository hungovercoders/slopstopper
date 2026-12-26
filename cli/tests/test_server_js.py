"""Tests for the bundled `server.js`: its header parsers and its routing.

The server is JavaScript, not Python, so these tests invoke `node` in a
subprocess to load `server.js` as a module, then exercise its exported
parsers against fixtures. Skipped (rather than failed) when `node` is
not on PATH, since slopstopper-cli's Python tests must run cleanly in
node-less environments too (e.g. lint-only CI matrices).
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from slopstopper import templates


SERVER_JS = templates.PACKAGE_DATA_DIR / "server.js"


def _run_node_assert(fixture_path: Path, parser_name: str) -> list[dict]:
    """Invoke `node -e '...'` to require server.js and run a parser.

    Returns the parsed rules as a Python list of dicts. Raises
    AssertionError (via the subprocess result) on failure.
    """
    script = (
        f"const s = require({json.dumps(str(SERVER_JS))});\n"
        f"const result = s.{parser_name}({json.dumps(str(fixture_path))});\n"
        f"process.stdout.write(JSON.stringify(result));\n"
    )
    proc = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


# Under CI node is always present (ss-setup / mise), so a missing node fails there rather than skipping.
if shutil.which("node") is None and not os.environ.get("CI"):
    pytest.skip("node not on PATH; server.js parser tests require node", allow_module_level=True)


# ── parseCloudflareHeaders ───────────────────────────────────────


def test_parses_simple_cloudflare_headers(tmp_path):
    fixture = tmp_path / "_headers"
    fixture.write_text(
        "/*\n"
        "  X-Frame-Options: DENY\n"
        "  Referrer-Policy: strict-origin-when-cross-origin\n"
        "\n"
        "/og-image.png\n"
        "  Cross-Origin-Resource-Policy: cross-origin\n"
    )
    rules = _run_node_assert(fixture, "parseCloudflareHeaders")
    assert rules == [
        {
            "for": "/*",
            "values": {
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "strict-origin-when-cross-origin",
            },
        },
        {
            "for": "/og-image.png",
            "values": {"Cross-Origin-Resource-Policy": "cross-origin"},
        },
    ]


def test_skips_pure_comment_lines(tmp_path):
    fixture = tmp_path / "_headers"
    fixture.write_text(
        "# top-of-file comment\n"
        "/*\n"
        "  # this comment doesn't belong inside a values block but we tolerate it\n"
        "  X-Content-Type-Options: nosniff\n"
    )
    rules = _run_node_assert(fixture, "parseCloudflareHeaders")
    assert rules == [{"for": "/*", "values": {"X-Content-Type-Options": "nosniff"}}]


def test_skips_blocks_without_path_pattern(tmp_path):
    """A block whose first non-comment line isn't a path pattern is skipped."""
    fixture = tmp_path / "_headers"
    fixture.write_text(
        "# slopstopper security headers begin\n"
        "# (intentionally commented-out block; install ships it disabled by default)\n"
        "\n"
        "/*\n"
        "  X-Frame-Options: DENY\n"
    )
    rules = _run_node_assert(fixture, "parseCloudflareHeaders")
    # The "# slopstopper..." block has no path pattern; only the active /* block produces a rule.
    assert rules == [{"for": "/*", "values": {"X-Frame-Options": "DENY"}}]


def test_handles_multiple_blocks(tmp_path):
    fixture = tmp_path / "_headers"
    fixture.write_text(
        "/blog/*\n"
        "  Cache-Control: public, max-age=60\n"
        "\n"
        "/assets/*\n"
        "  Cache-Control: public, max-age=31536000, immutable\n"
        "\n"
        "/api/*\n"
        "  Cache-Control: no-store\n"
        "  X-Robots-Tag: noindex\n"
    )
    rules = _run_node_assert(fixture, "parseCloudflareHeaders")
    assert len(rules) == 3
    assert rules[0]["for"] == "/blog/*"
    assert rules[2]["values"]["X-Robots-Tag"] == "noindex"


# ── pickParser auto-detection via loadHeaderRules ────────────────


def test_pick_parser_uses_cloudflare_for_underscore_headers(tmp_path):
    fixture = tmp_path / "_headers"
    fixture.write_text("/*\n  X-Frame-Options: DENY\n")
    # pickParser returns a function reference, but JSON-serialising a fn
    # gives null. Instead call loadHeaderRules which threads pickParser
    # internally and returns the parsed result.
    script = (
        f"const s = require({json.dumps(str(SERVER_JS))});\n"
        f"process.stdout.write(JSON.stringify(s.loadHeaderRules({json.dumps(str(fixture))})));\n"
    )
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    rules = json.loads(proc.stdout)
    assert rules == [{"for": "/*", "values": {"X-Frame-Options": "DENY"}}]


def test_pick_parser_uses_json_for_dot_json_extension(tmp_path):
    fixture = tmp_path / "headers.json"
    payload = [{"for": "/*", "values": {"X-Frame-Options": "DENY"}}]
    fixture.write_text(json.dumps(payload))
    script = (
        f"const s = require({json.dumps(str(SERVER_JS))});\n"
        f"process.stdout.write(JSON.stringify(s.loadHeaderRules({json.dumps(str(fixture))})));\n"
    )
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    rules = json.loads(proc.stdout)
    assert rules == payload


# ── headersForPath integration ───────────────────────────────────


def test_headers_for_path_matches_glob_and_exact(tmp_path):
    """End-to-end: load _headers, then ask which headers apply to a path."""
    fixture = tmp_path / "_headers"
    fixture.write_text(
        "/*\n"
        "  X-Frame-Options: DENY\n"
        "\n"
        "/og-image.png\n"
        "  Cross-Origin-Resource-Policy: cross-origin\n"
    )
    script = (
        f"const s = require({json.dumps(str(SERVER_JS))});\n"
        f"const rules = s.loadHeaderRules({json.dumps(str(fixture))});\n"
        f"const result = {{\n"
        f"  root: s.headersForPath(rules, '/'),\n"
        f"  blog: s.headersForPath(rules, '/blog/post'),\n"
        f"  og: s.headersForPath(rules, '/og-image.png'),\n"
        f"}};\n"
        f"process.stdout.write(JSON.stringify(result));\n"
    )
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    result = json.loads(proc.stdout)
    # /* matches everything → X-Frame-Options applies to every path
    assert result["root"] == {"X-Frame-Options": "DENY"}
    assert result["blog"] == {"X-Frame-Options": "DENY"}
    # The OG image gets both /* and its exact-match rule; later rules win for overlapping keys.
    assert result["og"]["X-Frame-Options"] == "DENY"
    assert result["og"]["Cross-Origin-Resource-Policy"] == "cross-origin"


# ── routing, against the real server ─────────────────────────────


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _clean_env() -> dict[str, str]:
    """The environment without the server's own settings, which another
    test in the same process may have left behind."""
    settings = ("SS_SERVER_HEADERS", "SERVE_HTML_HANDLING", "SERVE_ROOT", "PORT")
    return {key: value for key, value in os.environ.items() if key not in settings}


@pytest.fixture
def serve(tmp_path):
    """Start `node server.js` over a small site; yields a function that
    starts it (root and env are the caller's) and returns its base URL."""
    site = tmp_path / "site"
    (site / "docs").mkdir(parents=True)
    (site / "index.html").write_text("<h1>home</h1>")
    (site / "features.html").write_text("<h1>features</h1>")
    (site / "docs" / "index.html").write_text('<a href="guide.html">guide</a>')
    (site / "docs" / "guide.html").write_text("<h1>guide</h1>")
    (site / "hero.avif").write_bytes(b"avif")
    (site / "paper.pdf").write_bytes(b"%PDF-")
    (site / "app.wasm").write_bytes(b"\0asm")
    procs = []

    def start(root: Path = site, **env: str) -> str:
        port = _free_port()
        proc = subprocess.Popen(
            ["node", str(SERVER_JS)], cwd=tmp_path,
            env={**_clean_env(), "SERVE_ROOT": str(root), "PORT": str(port), **env},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        procs.append(proc)
        assert "Slopstopper server" in proc.stdout.readline()
        return f"http://127.0.0.1:{port}"

    yield start
    for proc in procs:
        proc.terminate()
        proc.wait(timeout=10)


def _get(url: str) -> tuple[int, dict[str, str], bytes]:
    """GET without following a redirect: (status, headers, body)."""

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(NoRedirect(), urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=10) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()), e.read()


def test_a_directory_without_its_slash_redirects_to_it(serve):
    """Served at /docs, the page's `guide.html` resolves to /guide.html, a
    404 that no real host produces: they redirect to /docs/ first."""
    base = serve()
    status, headers, _ = _get(f"{base}/docs")
    assert (status, headers["Location"]) == (301, "/docs/")
    assert _get(f"{base}/docs/")[0] == 200
    assert _get(f"{base}/docs/guide.html")[0] == 200


def test_the_redirect_keeps_the_query_and_never_names_another_host(serve):
    base = serve()
    assert _get(f"{base}/docs?utm=1")[1]["Location"] == "/docs/?utm=1"
    status, headers, _ = _get(f"{base}//docs")
    assert status == 301 and headers["Location"] == "/docs/"


def test_pretty_urls_resolve_by_default(serve):
    base = serve()
    assert _get(f"{base}/features")[0] == 200
    assert _get(f"{base}/")[0] == 200
    assert _get(f"{base}/nope")[0] == 404


def test_the_404_page_prints_the_path_as_text(serve):
    """The path is the client's text. Written into the page unescaped, a
    crafted link would run markup on the origin the developer is serving."""
    base = serve()
    status, headers, body = _get(f"{base}/%3Cimg%20src=x%20onerror=alert(1)%3E%22%27&amp")
    page = body.decode()
    assert status == 404 and headers["Content-Type"].startswith("text/html")
    assert "<img" not in page
    assert "<pre>/&lt;img src=x onerror=alert(1)&gt;&quot;&#39;&amp;amp</pre>" in page


def test_html_handling_none_serves_only_the_file_the_url_names(serve):
    """What a host with no HTML handling does (this repo's own Worker):
    /features is a 404 there, so it must be one here."""
    base = serve(SERVE_HTML_HANDLING="none")
    assert _get(f"{base}/")[0] == 200
    assert _get(f"{base}/features.html")[0] == 200
    assert _get(f"{base}/docs/index.html")[0] == 200
    assert _get(f"{base}/features")[0] == 404
    assert _get(f"{base}/docs")[0] == 404
    assert _get(f"{base}/docs/")[0] == 404


def test_an_unknown_html_handling_is_refused(tmp_path):
    proc = subprocess.run(
        ["node", str(SERVER_JS)], cwd=tmp_path, capture_output=True, text=True, timeout=30,
        env={**_clean_env(), "SERVE_ROOT": str(tmp_path), "SERVE_HTML_HANDLING": "pretty"},
    )
    assert proc.returncode == 1
    assert "not one of: auto, none" in proc.stderr


def test_a_symlinked_root_is_served(serve, tmp_path):
    """Every request answered 403: the root was compared by the path given
    and each file by its real path."""
    link = tmp_path / "linked"
    link.symlink_to(tmp_path / "site")
    base = serve(link)
    assert _get(f"{base}/")[0] == 200
    assert _get(f"{base}/docs/guide.html")[0] == 200


@pytest.mark.parametrize(
    ("name", "content_type"),
    [("hero.avif", "image/avif"), ("paper.pdf", "application/pdf"), ("app.wasm", "application/wasm")],
)
def test_common_assets_are_served_with_their_type(serve, name, content_type):
    assert _get(f"{serve()}/{name}")[1]["Content-Type"] == content_type
