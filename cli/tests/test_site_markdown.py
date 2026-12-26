"""The markdown twin beside every page of the site.

Each page under app/ has `<page>.html.md` next to it: the page's `<main>`
as markdown, the form an AI agent reads most cheaply, written by
`slopstopper markdown build app` (`task contributing:site:markdown`).
The twins are committed, because the site has no build step, so a page
edited without the command ships a twin that says something the page
does not. This runs the command's check mode in the job that runs on
every pull request; cli/tests/test_markdown.py covers the converter.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from slopstopper import markdown
from slopstopper.checks import _pagetext

REPO_ROOT = Path(__file__).resolve().parents[2]
SITE = REPO_ROOT / "app"

pytestmark = pytest.mark.skipif(
    not (SITE / "index.html").exists(), reason="app/ not present (running outside the repo checkout)"
)


def test_every_page_has_a_current_twin_and_names_it():
    result = subprocess.run(
        [sys.executable, "-m", "slopstopper", "markdown", "build", "app", "--check"],
        capture_output=True, text=True, check=False, cwd=REPO_ROOT,
    )
    assert result.returncode == 0, (
        "a page's markdown twin is stale, missing or stray, or a page does not name its twin; "
        "run `task contributing:site:markdown` and commit the result:\n" + result.stdout + result.stderr
    )


def test_each_twin_is_the_page_as_the_agent_markdown_check_judges_it():
    """What `reliability:agent-markdown` asserts over HTTP, read off disk:
    the twin carries the page's `<h1>` and most of its text, and is smaller."""
    pages = markdown.pages(SITE, [])
    assert len(pages) >= 50
    for page in pages:
        html = page.read_text(encoding="utf-8")
        twin = markdown.twin_of(page).read_text(encoding="utf-8")
        seen = _pagetext.visible_text(html)
        assert twin.startswith("# "), f"{page.name}: the twin does not open with the page's heading"
        key = "".join(ch for ch in seen["h1"].lower() if ch.isalnum())
        assert key and key in "".join(ch for ch in twin.lower() if ch.isalnum()), page.name
        carried = len("".join(twin.split())) / seen["main_chars"]
        assert carried >= 0.9, f"{page.name}: the twin carries {carried:.0%} of the page's text"
        assert len(twin) < len(html), f"{page.name}: the twin is not smaller than the page"
        assert seen["markdown_links"] == [page.name + ".md"]
