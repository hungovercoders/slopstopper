"""`slopstopper markdown build`: a markdown twin beside every HTML page.

The twins are what an AI agent reads in place of the page, so a
construct the converter mishandles ships as a wrong page. The first
half pins what the converter writes for the HTML sites use, tidy or not;
the second half pins what the command touches on disk: the twin, one
line in a page's head, and nothing else.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from slopstopper import markdown

URL = "https://example.test/docs/page.html"
LINK = '<link rel="alternate" type="text/markdown" href="index.html.md">'


def page(body: str, heading: str = "<h1>Title</h1>", head: str = "<title>t</title>") -> str:
    return (
        f"<!doctype html>\n<html>\n<head>\n  {head}\n</head>\n<body><header><nav><a href='/'>Home</a></nav></header>"
        f"<main>{heading}{body}</main><footer>foot</footer></body>\n</html>\n"
    )


def convert(body: str, heading: str = "<h1>Title</h1>", url: str | None = URL) -> str:
    return markdown.to_markdown(page(body, heading), url)


@pytest.fixture
def site(tmp_path, monkeypatch):
    """An empty site directory in a repo with no .slopstopper.yml."""
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "site"
    root.mkdir()
    return root


# ── what the converter writes ────────────────────────────────────


def test_only_main_is_read_and_the_h1_comes_first():
    md = convert("<p>Body.</p>", heading="<span class='kicker'>Docs</span><h1>The <em>title</em></h1>")
    assert md == "# The *title*\n\nDocs\n\nBody.\n"


@pytest.mark.parametrize("wrapper", ['<div role="main">{}</div>', "<article>{}</article>", "<div id='content'>{}</div>"])
def test_a_page_without_main_still_yields_its_content(wrapper):
    html = (
        "<html><head><title>Site</title><style>p{}</style></head><body><header><h1>Brand</h1></header>"
        "<nav><a href='/'>Home</a></nav>" + wrapper.format("<h1>Real heading</h1><p>Body.</p>")
        + "<aside>Related</aside><footer>foot</footer></body></html>"
    )
    md = markdown.to_markdown(html)
    assert md.endswith("Real heading\n\nBody.\n")
    assert "Home" not in md and "Related" not in md and "foot" not in md
    # With a content element the chrome's own <h1> is out of the picture;
    # without one the chrome is cut from the body, <h1> and all.
    assert "Brand" not in md


def test_the_title_stands_in_for_a_missing_h1():
    md = markdown.to_markdown("<html><head><title> Status  page </title></head><body><main><h2>Now</h2><p>Up.</p></main></body></html>")
    assert md == "# Status page\n\n## Now\n\nUp.\n"


def test_a_page_with_nothing_to_say_is_refused():
    with pytest.raises(ValueError, match="no content"):
        markdown.to_markdown("<html><body><script>render()</script><div id='root'></div></body></html>")


def test_end_tags_an_author_left_out_are_put_back():
    md = convert("<p>One<p>Two<ul><li>a<li>b <b>bold</b></ul><dl><dt>Term<dd>Meaning<dt>Other<dd>Thing</dl><table><tr><th>K<th>V<tr><td>a<td>b</table>")
    assert "One\n\nTwo\n\n- a\n- b **bold**" in md
    assert "**Term**\n\nMeaning\n\n**Other**\n\nThing" in md
    assert "| K | V |\n| --- | --- |\n| a | b |" in md


def test_inline_markup():
    md = convert('<p>Run <code>task ss:x</code>, <strong>then </strong>read <a href="../a.html#top">the <em>report</em></a>, <del>not</del> <kbd>Ctrl</kbd>.</p>')
    assert "Run `task ss:x`, **then** read [the *report*](https://example.test/a.html#top), ~~not~~ `Ctrl`." in md


def test_links_stay_as_written_without_a_base_url():
    md = convert('<p><a href="../a.html#top">up</a> <a href="my page.html">space</a> <img src="img/a b.png" alt="Pic"></p>', url=None)
    assert "[up](../a.html#top) [space](my%20page.html) ![Pic](img/a%20b.png)" in md


def test_a_link_without_a_target_or_a_label():
    md = convert('<p><a>plain</a> <a href="javascript:void(0)">script</a> <a href="/x"></a><a href="/y" aria-label="Icon link"><svg></svg></a></p>')
    assert "plain script [Icon link](https://example.test/y)" in md
    assert "/x" not in md


def test_text_that_markdown_would_read_as_markup_is_escaped():
    md = convert("<p>2 * 3 &lt; 7, a `tick` and a back\\slash</p><p># not a heading</p><p>1. not a list</p>")
    assert "2 \\* 3 \\< 7, a \\`tick\\` and a back\\\\slash" in md
    assert "\\# not a heading" in md and "\\1. not a list" in md


def test_code_keeps_its_text_as_written():
    md = convert("<p><code>&lt;title&gt; a*b</code> and <code>a `b` c</code></p>")
    assert "`<title> a*b` and `` a `b` c ``" in md


def test_a_code_block_takes_its_language_from_itself_or_its_wrapper():
    md = convert(
        '<div class="codeblock codeblock--sh"><pre><code>task ss:x\n  --flag &amp;&amp; echo *</code></pre></div>'
        '<div class="codeblock codeblock--out"><pre><code>✅ ok</code></pre></div>'
        '<pre><code class="language-yaml">a: 1</code></pre>'
        '<div class="highlight-source-js"><pre>let x</pre></div>'
        "<pre><code>a\n```\nb</code></pre>"
    )
    assert "```sh\ntask ss:x\n  --flag && echo *\n```" in md
    assert "```\n✅ ok\n```" in md
    assert "```yaml\na: 1\n```" in md
    assert "```js\nlet x\n```" in md
    assert "````\na\n```\nb\n````" in md


def test_lists_nest_and_number():
    md = convert("<ul><li>one</li><li>two<ol><li>first</li><li>second <code>x</code></li></ol></li></ul>")
    assert "- one\n- two\n\n  1. first\n  2. second `x`" in md


def test_a_list_item_with_blocks_keeps_them_under_the_item():
    md = convert("<ol><li><p>Step.</p><pre><code>run</code></pre></li><li><p>Next.</p></li></ol>")
    assert "1. Step.\n\n   ```\n   run\n   ```\n2. Next." in md


def test_a_table():
    md = convert(
        "<table><caption>Keys</caption><thead><tr><th>Key</th><th>Default</th></tr></thead>"
        "<tbody><tr><td><code>a|b</code></td><td>one<br>two</td></tr><tr><td>short</td></tr></tbody></table>"
    )
    assert "| Key | Default |\n| --- | --- |\n| `a\\|b` | one two |\n| short |  |" in md


def test_details_figures_quotes_and_rules():
    md = convert(
        "<details><summary>What does it <code>do</code>?</summary><p>It writes.</p></details>"
        '<figure><img src="../assets/demo.svg" alt="A terminal."><figcaption>Real output.</figcaption></figure>'
        "<blockquote><p>One.</p><p>Two.</p></blockquote><hr>"
    )
    assert "**What does it `do`?**\n\nIt writes." in md
    assert "![A terminal.](https://example.test/assets/demo.svg)\n\n*Real output.*" in md
    assert "> One.\n>\n> Two.\n\n---" in md


def test_what_is_not_content_is_dropped():
    md = convert(
        '<div aria-hidden="true">→</div><p hidden>secret</p><svg><text>drawn</text></svg><button>Copy</button>'
        '<iframe src="https://x.test"></iframe><form><input value="typed"><select><option>pick</select></form>'
        '<img class="light" src="a.svg" alt="Demo"><img class="dark" src="b.svg" alt="Demo">'
        '<img src="c.svg" alt=""><script>x()</script><style>p{}</style><p>Kept.</p>'
    )
    assert md == "# Title\n\n![Demo](https://example.test/docs/a.svg)\n\nKept.\n"


def test_two_different_images_are_both_kept():
    md = convert('<p><img src="a.png" alt="Before"> <img src="b.png" alt="After"> <img src="c.png" alt="Before"></p>', url=None)
    assert "![Before](a.png) ![After](b.png) ![Before](c.png)" in md


def test_a_nav_is_one_line_of_links():
    crumbs = convert('<nav class="doc-crumbs"><ol><li><a href="../docs.html">Docs</a></li><li aria-current="page">This page</li></ol></nav>')
    assert "[Docs](https://example.test/docs.html) › This page" in crumbs
    pager = convert('<nav class="lesson-nav"><a href="01.html">← One</a><a href="03.html">Three →</a></nav>')
    assert "[← One](https://example.test/docs/01.html) · [Three →](https://example.test/docs/03.html)" in pager


def test_loose_text_in_a_container_is_a_paragraph_and_neighbours_are_words():
    md = convert('<div class="card"><h3>Tool</h3><span class="licence">MIT</span><p>What it does.</p></div><ul><li><strong>Label</strong><code>value</code></li></ul>')
    assert "### Tool\n\nMIT\n\nWhat it does." in md
    assert "- **Label** `value`" in md


def test_a_link_that_wraps_blocks_is_its_content_then_its_target():
    md = convert('<a class="card" href="learn/01.html"><h3>Lesson 1</h3><p>Install.</p></a>')
    assert "### Lesson 1\n\nInstall.\n\n<https://example.test/docs/learn/01.html>" in md


def test_the_url_of_a_page():
    root = Path("site")
    assert markdown.page_url(root / "index.html", root, "https://example.test") == "https://example.test/"
    assert markdown.page_url(root / "docs" / "x.html", root, "https://example.test/project/") == "https://example.test/project/docs/x.html"
    assert markdown.page_url(root / "x.html", root, None) is None


# ── the link in the page's head ──────────────────────────────────


def test_the_link_goes_in_as_the_last_line_of_the_head(tmp_path):
    name = tmp_path / "index.html"
    linked = markdown.with_link(page(""), name)
    assert f"  <title>t</title>\n  {LINK}\n</head>" in linked
    assert linked.replace(f"  {LINK}\n", "") == page("")
    assert markdown.names_twin(linked, name) and not markdown.names_twin(page(""), name)


def test_the_link_in_a_minified_or_crlf_page(tmp_path):
    name = tmp_path / "index.html"
    assert markdown.with_link("<html><head><title>t</title></HEAD><body></body></html>", name) == (
        f"<html><head><title>t</title>{LINK}</HEAD><body></body></html>"
    )
    crlf = "<html>\r\n<head>\r\n\t<title>t</title>\r\n</head>\r\n<body></body>\r\n</html>\r\n"
    assert markdown.with_link(crlf, name) == crlf.replace("</head>", f"\t{LINK}\r\n</head>")
    assert markdown.with_link("<main><h1>fragment</h1></main>", name) is None


def test_a_link_already_there_is_recognised_however_it_is_written(tmp_path):
    name = tmp_path / "my page.html"
    for tag in (
        "<link href='my%20page.html.md' type='text/markdown' rel='alternate'>",
        '<LINK REL="alternate" TYPE="text/markdown" HREF="my page.html.md" />',
    ):
        assert markdown.names_twin(f"<head>{tag}</head>", name)
    assert not markdown.names_twin('<head><link rel="alternate" type="application/rss+xml" href="my page.html.md"></head>', name)
    assert not markdown.names_twin('<head><link rel="alternate" type="text/markdown" href="other.html.md"></head>', name)
    assert 'href="my%20page.html.md"' in markdown.link_tag(name)


# ── the command ──────────────────────────────────────────────────


def test_build_writes_a_twin_and_a_link_and_a_second_run_changes_nothing(site, capsys):
    (site / "index.html").write_text(page("<p>Home.</p>"))
    (site / "blog").mkdir()
    (site / "blog" / "post.htm").write_text(page("<p>Post.</p>", heading="<h1>Post</h1>"))

    assert markdown.build(site, check=True) == 1
    assert not (site / "index.html.md").exists()
    assert markdown.build(site) == 0
    assert (site / "index.html.md").read_text() == "# Title\n\nHome.\n"
    assert (site / "blog" / "post.htm.md").read_text() == "# Post\n\nPost.\n"
    assert LINK in (site / "index.html").read_text()
    assert 'href="post.htm.md"' in (site / "blog" / "post.htm").read_text()

    before = {path: path.read_bytes() for path in site.rglob("*") if path.is_file()}
    capsys.readouterr()
    assert markdown.build(site) == 0
    assert "0 written, 2 already current" in capsys.readouterr().out
    assert markdown.build(site, check=True) == 0
    assert {path: path.read_bytes() for path in site.rglob("*") if path.is_file()} == before


def test_check_names_a_stale_twin_and_writes_nothing(site, capsys):
    (site / "index.html").write_text(page("<p>Home.</p>"))
    markdown.build(site)
    (site / "index.html").write_text((site / "index.html").read_text().replace("Home.", "Home, edited."))
    capsys.readouterr()
    assert markdown.build(site, check=True) == 1
    assert "index.html.md is stale" in capsys.readouterr().out
    assert (site / "index.html.md").read_text() == "# Title\n\nHome.\n"


def test_no_link_leaves_the_pages_alone(site):
    source = page("<p>Home.</p>")
    (site / "index.html").write_text(source)
    assert markdown.build(site, link=False) == 0
    assert (site / "index.html").read_text() == source
    assert markdown.build(site, check=True, link=False) == 0
    assert markdown.build(site, check=True) == 1


def test_a_base_url_makes_links_absolute(site):
    (site / "docs").mkdir()
    (site / "docs" / "a.html").write_text(page('<p><a href="../b.html">b</a></p>'))
    markdown.build(site, base_url="https://example.test/project")
    assert "[b](https://example.test/project/b.html)" in (site / "docs" / "a.html.md").read_text()
    markdown.build(site)
    assert "[b](../b.html)" in (site / "docs" / "a.html.md").read_text()


def test_excluded_pages_and_tool_directories_are_skipped(site):
    for rel in ("index.html", "404.html", "drafts/wip.html", ".cache/c.html", "node_modules/pkg/doc.html"):
        target = site / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page("<p>x</p>"))
    assert markdown.build(site, exclude=["404.html", "/drafts/*"]) == 0
    assert sorted(path.relative_to(site).as_posix() for path in site.rglob("*.md")) == ["index.html.md"]
    assert LINK not in (site / "404.html").read_text()


def test_a_twin_whose_page_is_gone_is_named_and_kept(site, capsys):
    (site / "index.html").write_text(page("<p>Home.</p>"))
    (site / "gone.html.md").write_text("# Gone\n")
    (site / "notes.md").write_text("# Not a twin\n")
    assert markdown.build(site) == 0
    out = capsys.readouterr().out
    assert "gone.html.md has no page beside it" in out and "notes.md" not in out
    assert (site / "gone.html.md").exists()
    assert markdown.build(site, check=True) == 1
    assert "gone.html.md has no page beside it; delete it" in capsys.readouterr().out


def test_a_page_with_no_content_gets_no_twin_and_no_link(site, capsys):
    shell = "<html><head><title></title></head><body><div id='root'></div><script>x()</script></body></html>"
    (site / "index.html").write_text(page("<p>Home.</p>"))
    (site / "app.html").write_text(shell)
    assert markdown.build(site) == 0
    assert "app.html: the page has no content to convert" in capsys.readouterr().out
    assert not (site / "app.html.md").exists() and (site / "app.html").read_text() == shell
    assert markdown.build(site, check=True) == 0


def test_line_endings_and_other_encodings_survive(site, capsys):
    crlf = page("<p>Home.</p>").replace("\n", "\r\n").encode()
    (site / "index.html").write_bytes(crlf)
    latin = page("<p>caf\u00e9</p>").encode("cp1252")
    (site / "old.html").write_bytes(latin)
    assert markdown.build(site) == 0
    assert (site / "index.html").read_bytes() == crlf.replace(b"</head>", b"  " + LINK.encode() + b"\r\n</head>")
    assert (site / "old.html").read_bytes() == latin
    assert "old.html is not UTF-8" in capsys.readouterr().out
    assert (site / "old.html.md").read_text(encoding="utf-8") == "# Title\n\ncaf\u00e9\n"


def test_nothing_to_read_cannot_run(site, capsys):
    assert markdown.build(site) == 2
    assert markdown.command(str(site / "missing"), check=False, base_url=None, link=True, exclude=None) == 2
    out = capsys.readouterr().out + capsys.readouterr().err
    assert "No .html pages" in out or "not a directory" in out


def test_the_base_url_defaults_to_the_configured_production_url(site):
    (site / "index.html").write_text(page('<p><a href="a.html">a</a></p>'))
    (site.parent / ".slopstopper.yml").write_text("urls:\n  production: https://example.test\n")

    def run(*flags: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "slopstopper", "markdown", "build", "site", *flags],
            cwd=site.parent, capture_output=True, text=True, check=False,
        )

    built = run()
    assert built.returncode == 0, built.stdout + built.stderr
    assert "[a](https://example.test/a.html)" in (site / "index.html.md").read_text()
    assert run("--check").returncode == 0
    assert run("--base-url", "", "--check").returncode == 1
    assert run("--base-url", "").returncode == 0
    assert "[a](a.html)" in (site / "index.html.md").read_text()
    assert run("--help").stdout.count("Exit codes") == 1
    missing = subprocess.run(
        [sys.executable, "-m", "slopstopper", "markdown", "build", "nowhere"], cwd=site.parent, capture_output=True, text=True, check=False,
    )
    assert missing.returncode == 2
