"""The served-HTML text reader that `reliability:seo` and
`reliability:agent-markdown` share."""

from __future__ import annotations

from slopstopper.checks import _pagetext


def test_scripts_styles_templates_and_the_noscript_fallback_are_not_text():
    html = (
        "<html><head><title>My  Page</title><style>p{color:red}</style></head><body>"
        "<script>var words = 'not page text';</script><template><p>held for a script</p></template>"
        "<noscript>Enable JavaScript</noscript><svg><text>icon label</text></svg><p>Real text.</p></body></html>"
    )
    assert _pagetext.visible_text(html) == {
        "text": "Real text.", "chars": 9, "main_chars": None, "title": "My Page", "h1": "", "markdown_links": [],
    }


def test_the_first_h1_is_read_through_inline_markup_and_later_ones_are_not():
    found = _pagetext.visible_text("<h1>Hello <em>world</em></h1><p>Body &amp; more.</p><h1>Second</h1>")
    assert found["h1"] == "Hello world"
    assert found["text"] == "Hello world Body & more. Second"


def test_text_inside_main_is_counted_on_its_own():
    found = _pagetext.visible_text("<nav>Home About</nav><main><p>Four words of content</p></main><footer>Foot</footer>")
    assert found["main_chars"] == len("Fourwordsofcontent")
    assert found["chars"] == len("HomeAboutFourwordsofcontentFoot")


def test_an_empty_main_is_zero_not_missing():
    assert _pagetext.visible_text("<main><div id=app></div></main>")["main_chars"] == 0
    assert _pagetext.visible_text("<div id=app></div>")["main_chars"] is None


def test_a_page_with_no_head_or_body_tags_is_read():
    found = _pagetext.visible_text("<!doctype html><title>T</title><p>Just text")
    assert (found["title"], found["text"]) == ("T", "Just text")


def test_malformed_markup_returns_what_was_read():
    assert _pagetext.visible_text("<p>before <script>never closed")["text"] == "before"


def test_squash_collapses_whitespace():
    assert _pagetext.squash("  a\n\tb   c ") == "a b c"


def test_a_page_naming_its_markdown_version_is_read():
    html = (
        '<head><link rel="stylesheet" href="a.css">'
        '<link rel="alternate" type="application/rss+xml" href="/feed.xml">'
        '<link rel="Alternate" type="text/markdown; charset=utf-8" href="/page.md"></head><p>x'
    )
    assert _pagetext.visible_text(html)["markdown_links"] == ["/page.md"]
