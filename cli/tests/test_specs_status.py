"""The bundled Playwright specs, run for real against pages that do not answer.

A spec that never looks at the HTTP status passes on an error page: there
are no links on a 404 to be broken, the server's 404 page can be perfectly
accessible, and a styled 404 has a heading and the nav like any other
page. The same goes for a base URL that redirects to another origin (http
to https, apex to www), where every link used to be filtered out as
off-site. Skipped when the repo's Playwright install isn't present.
"""

from __future__ import annotations

import http.server
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
NODE_MODULES = REPO_ROOT / "node_modules"

pytestmark = pytest.mark.skipif(
    (shutil.which("npx") is None or not (NODE_MODULES / "@playwright" / "test").is_dir()) and not os.environ.get("CI"),
    reason="needs node and the repo's Playwright install (npm ci)",
)


def _page(title: str, nav: str, body: str = "") -> bytes:
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
        '<meta name="viewport" content="width=device-width, initial-scale=1"></head>'
        f'<body><header><nav aria-label="Primary">{nav}</nav></header>'
        f"<main><h1>{title}</h1>{body}</main></body></html>"
    ).encode()


NAV = '<a href="/">Home</a> <a href="/about/">About</a>'
HEALTHY = {"/": _page("Home", NAV), "/about/": _page("About", NAV)}
# The nav offers a page that answers 404 with a styled error page.
GONE_NAV = NAV + ' <a href="/pricing">Pricing</a>'
STYLED_404 = {"/": _page("Home", GONE_NAV), "/about/": _page("About", GONE_NAV)}
DEAD_LINK = {"/": _page("Home", NAV, '<p><a href="/dead">a dead link</a></p>'), "/about/": _page("About", NAV)}


def _serve(pages: dict[str, bytes] | None = None, *, redirect_to: str | None = None):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if redirect_to is not None:
                self.send_response(301)
                self.send_header("Location", redirect_to.rstrip("/") + self.path)
                self.end_headers()
                return
            body = (pages or {}).get(path)
            status = 200
            if body is None:
                status, body = 404, _page("Page not found", GONE_NAV)
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


@pytest.fixture
def site():
    servers = []

    def start(pages=None, *, redirect_to=None) -> str:
        server, url = _serve(pages, redirect_to=redirect_to)
        servers.append(server)
        return url

    yield start
    for server in servers:
        server.shutdown()


def _run(check: str, url: str, tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    if not (tmp_path / "node_modules").exists():
        (tmp_path / "node_modules").symlink_to(NODE_MODULES)
    return subprocess.run(
        [sys.executable, "-m", "slopstopper", "run", check, "--", url],
        cwd=tmp_path, env={**os.environ, "SMOKE_OG_IMAGE_PATH": "", **env},
        capture_output=True, text=True, timeout=300,
    )


def test_broken_links_fails_when_the_page_to_scan_is_gone(site, tmp_path):
    proc = _run("reliability:broken-links", site(HEALTHY), tmp_path, BROKEN_LINKS_PAGES="/no-such-page")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "/no-such-page returned 404" in proc.stdout + proc.stderr


def test_accessibility_fails_when_the_page_to_audit_is_gone(site, tmp_path):
    proc = _run("reliability:accessibility", site(HEALTHY), tmp_path, ACCESSIBILITY_PAGES="/no-such-page")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "got 404" in proc.stdout + proc.stderr


def test_e2e_fails_when_a_nav_link_lands_on_a_styled_404(site, tmp_path):
    proc = _run("reliability:e2e", site(STYLED_404), tmp_path)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "/pricing: destination should answer 2xx/3xx, got 404" in proc.stdout + proc.stderr


def test_the_healthy_site_passes_all_three(site, tmp_path):
    url = site(HEALTHY)
    for check in ("reliability:broken-links", "reliability:accessibility", "reliability:e2e"):
        proc = _run(check, url, tmp_path)
        assert proc.returncode == 0, check + "\n" + proc.stdout + proc.stderr


def test_broken_links_follows_a_base_that_redirects_to_another_origin(site, tmp_path):
    """Every link used to be dropped as off-site, so the dead one went unseen."""
    target = site(DEAD_LINK)
    proc = _run("reliability:broken-links", site(redirect_to=target), tmp_path)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "/dead returned 404" in proc.stdout + proc.stderr


def test_e2e_walks_the_nav_behind_a_base_that_redirects_to_another_origin(site, tmp_path):
    """And e2e used to skip every test and report a pass."""
    proc = _run("reliability:e2e", site(redirect_to=site(STYLED_404)), tmp_path)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "got 404" in proc.stdout + proc.stderr
