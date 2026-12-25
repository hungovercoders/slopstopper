"""The markdown twin beside every page of the site, scripts/sitemarkdown.py.

Each page under app/ has `<page>.html.md` next to it: the page's `<main>`
as markdown, the form an AI agent reads most cheaply. The twins are
committed, because the site has no build step, so a page edited without
the generator ships a twin that says something the page does not. The
first test runs the generator's check mode; the rest pin what the
converter writes for the HTML the site uses. The script is loaded from
the repo checkout, the way test_sitemd.py loads its converter.
"""

from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

from slopstopper.checks import _pagetext

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "sitemarkdown.py"
URL = "https://slopstopper.dev/docs/page.html"


@pytest.fixture(scope="module")
def sitemarkdown():
    if not SCRIPT.exists():
        pytest.skip("scripts/sitemarkdown.py not present (running outside the repo checkout)")
    sys.path.insert(0, str(SCRIPT.parent))
    return importlib.import_module("sitemarkdown")


@pytest.fixture
def convert(sitemarkdown):
    """The markdown for a page whose `<main>` holds `body` under an `<h1>`."""
    def run(body: str, heading: str = "<h1>Title</h1>") -> str:
        page = f"<html><head><title>t</title></head><body><header><nav><a href='/'>Home</a></nav></header><main>{heading}{body}</main><footer>f</footer></body></html>"
        return sitemarkdown.to_markdown(page, URL)
    return run


# ── the committed twins ──────────────────────────────────────────


def test_every_page_has_a_current_twin_and_names_it():
    if not SCRIPT.exists():
        pytest.skip("scripts/sitemarkdown.py not present (running outside the repo checkout)")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        capture_output=True, text=True, check=False, cwd=REPO_ROOT,
    )
    assert result.returncode == 0, (
        "a page's markdown twin is stale, missing or stray, or a page does not name its twin; "
        "run `task contributing:site:markdown` and commit the result:\n" + result.stdout + result.stderr
    )


def test_each_twin_is_the_page_as_the_agent_markdown_check_judges_it(sitemarkdown):
    """What `reliability:agent-markdown` asserts over HTTP, read off disk:
    the twin carries the page's `<h1>` and most of its text, and is smaller."""
    pages = sitemarkdown.pages()
    assert len(pages) >= 50
    for page in pages:
        html = page.read_text(encoding="utf-8")
        twin = page.with_name(page.name + ".md").read_text(encoding="utf-8")
        seen = _pagetext.visible_text(html)
        assert twin.startswith("# "), f"{page.name}: the twin does not open with the page's heading"
        key = "".join(ch for ch in seen["h1"].lower() if ch.isalnum())
        assert key and key in "".join(ch for ch in twin.lower() if ch.isalnum()), page.name
        carried = len("".join(twin.split())) / seen["main_chars"]
        assert carried >= 0.9, f"{page.name}: the twin carries {carried:.0%} of the page's text"
        assert len(twin) < len(html), f"{page.name}: the twin is not smaller than the page"
        assert _pagetext.visible_text(html)["markdown_links"] == [page.name + ".md"]


def test_the_url_of_the_home_page_is_the_site_root(sitemarkdown):
    assert sitemarkdown.page_url(sitemarkdown.SITE / "index.html") == "https://slopstopper.dev/"
    assert sitemarkdown.page_url(sitemarkdown.SITE / "docs" / "x.html") == "https://slopstopper.dev/docs/x.html"


# ── what the converter writes ────────────────────────────────────


def test_only_main_is_read_and_the_h1_comes_first(convert):
    md = convert("<p>Body.</p>", heading="<span class='kicker'>Docs</span><h1>The <em>title</em></h1>")
    assert md == "# The *title*\n\nDocs\n\nBody.\n"
    assert "Home" not in md and "f\n" not in md


def test_a_page_without_main_or_h1_is_refused(sitemarkdown):
    with pytest.raises(ValueError, match="no <main>"):
        sitemarkdown.to_markdown("<body><h1>x</h1></body>", URL)
    with pytest.raises(ValueError, match="no <h1>"):
        sitemarkdown.to_markdown("<main><p>x</p></main>", URL)


def test_inline_markup(convert):
    md = convert('<p>Run <code>task ss:x</code>, <strong>then </strong>read <a href="../a.html#top">the <em>report</em></a>.</p>')
    assert "Run `task ss:x`, **then** read [the *report*](https://slopstopper.dev/a.html#top)." in md


def test_text_that_markdown_would_read_as_markup_is_escaped(convert):
    md = convert("<p>2 * 3 &lt; 7, a `tick` and a back\\slash</p><p># not a heading</p><p>1. not a list</p>")
    assert "2 \\* 3 \\< 7, a \\`tick\\` and a back\\\\slash" in md
    assert "\\# not a heading" in md and "\\1. not a list" in md


def test_code_keeps_its_text_as_written(convert):
    md = convert("<p><code>&lt;title&gt; a*b</code> and <code>a `b` c</code></p>")
    assert "`<title> a*b` and `` a `b` c ``" in md


def test_a_code_block_takes_its_language_from_the_wrapper(convert):
    md = convert(
        '<div class="codeblock codeblock--sh" data-copyable><pre><code>task ss:x\n  --flag &amp;&amp; echo *</code></pre></div>'
        '<div class="codeblock codeblock--out"><pre><code>✅ ok</code></pre></div>'
        "<pre><code>a\n```\nb</code></pre>"
    )
    assert "```sh\ntask ss:x\n  --flag && echo *\n```" in md
    assert "```\n✅ ok\n```" in md
    assert "````\na\n```\nb\n````" in md


def test_lists_nest_and_number(convert):
    md = convert("<ul><li>one</li><li>two<ol><li>first</li><li>second <code>x</code></li></ol></li></ul>")
    assert "- one\n- two\n\n  1. first\n  2. second `x`" in md


def test_a_list_item_with_blocks_keeps_them_under_the_item(convert):
    md = convert("<ol><li><p>Step.</p><pre><code>run</code></pre></li><li><p>Next.</p></li></ol>")
    assert "1. Step.\n\n   ```\n   run\n   ```\n2. Next." in md


def test_a_table(convert):
    md = convert(
        "<table><thead><tr><th>Key</th><th>Default</th></tr></thead>"
        "<tbody><tr><td><code>a|b</code></td><td>one<br>two</td></tr><tr><td>short</td></tr></tbody></table>"
    )
    assert "| Key | Default |\n| --- | --- |\n| `a\\|b` | one two |\n| short |  |" in md


def test_details_figures_quotes_and_rules(convert):
    md = convert(
        "<details><summary>What does it <code>do</code>?</summary><p>It writes.</p></details>"
        '<figure><img src="../assets/demo.svg" alt="A terminal."><figcaption>Real output.</figcaption></figure>'
        "<blockquote><p>One.</p><p>Two.</p></blockquote><hr>"
    )
    assert "**What does it `do`?**\n\nIt writes." in md
    assert "![A terminal.](https://slopstopper.dev/assets/demo.svg)\n\n*Real output.*" in md
    assert "> One.\n>\n> Two.\n\n---" in md


def test_decoration_is_dropped(convert):
    md = convert(
        '<div aria-hidden="true">→</div><svg><text>drawn</text></svg><button>Copy</button>'
        '<img class="only-light" src="a.svg" alt="Demo"><img class="only-dark" src="b.svg" alt="Demo">'
        '<img src="c.svg" alt=""><script>x()</script><p>Kept.</p>'
    )
    assert md == "# Title\n\n![Demo](https://slopstopper.dev/docs/a.svg)\n\nKept.\n"


def test_a_nav_is_one_line_of_links(convert):
    crumbs = convert('<nav class="doc-crumbs"><ol><li><a href="../docs.html">Docs</a></li><li aria-current="page">This page</li></ol></nav>')
    assert "[Docs](https://slopstopper.dev/docs.html) › This page" in crumbs
    pager = convert('<nav class="lesson-nav"><a href="01.html">← One</a><a href="03.html">Three →</a></nav>')
    assert "[← One](https://slopstopper.dev/docs/01.html) · [Three →](https://slopstopper.dev/docs/03.html)" in pager


def test_loose_text_in_a_container_is_a_paragraph_and_neighbours_are_words(convert):
    md = convert('<div class="card"><h3>Tool</h3><span class="licence">MIT</span><p>What it does.</p></div><ul><li><strong>Label</strong><code>value</code></li></ul>')
    assert "### Tool\n\nMIT\n\nWhat it does." in md
    assert "- **Label** `value`" in md


def test_a_link_that_wraps_blocks_is_its_content_then_its_target(convert):
    md = convert('<a class="card" href="learn/01.html"><h3>Lesson 1</h3><p>Install.</p></a>')
    assert "### Lesson 1\n\nInstall.\n\n<https://slopstopper.dev/docs/learn/01.html>" in md
