"""What a page's served HTML says, to a client that runs no JavaScript.

`visible_text` walks an HTML document and returns the text a reader would
see in its body, with everything a script would have to produce left out.
`reliability:seo` uses it to catch a page that is empty until JavaScript
runs; `reliability:agent-markdown` compares a page's markdown version
with it.

Stdlib-only (`html.parser`), and forgiving: the `<head>` and `<body>`
tags are optional in HTML and minifiers drop them.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Optional

# Elements whose text is not page content: code, styling, markup held for
# a script to use, and the fallback shown only where scripts are off
# (usually "enable JavaScript").
_SKIPPED = frozenset({"script", "style", "noscript", "template", "svg", "title"})

# Elements that have no end tag, so they never open a skipped region.
_VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr",
})

_SPACE = re.compile(r"\s+")


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.skip_tag: Optional[str] = None
        self.in_title = False
        self.h1_depth = 0
        self.h1_done = False
        self.main_depth = 0
        self.saw_main = False
        self.main_parts: list[str] = []
        self.markdown_links: list[str] = []
        self.title_parts: list[str] = []
        self.h1_parts: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag == "title" and not self.skip_depth:
            self.in_title = True
        if tag == "link" and not self.skip_depth:
            self._alternate(dict(attrs))
        if self.skip_depth:
            if tag == self.skip_tag:
                self.skip_depth += 1
            return
        if tag in _SKIPPED and tag not in _VOID:
            self.skip_tag = tag
            self.skip_depth = 1
            return
        if tag == "h1" and not self.h1_done:
            self.h1_depth += 1
        if tag == "main":
            self.saw_main = True
            self.main_depth += 1

    def _alternate(self, attrs: dict[str, Optional[str]]) -> None:
        """`<link rel="alternate" type="text/markdown" href="…">`: the page
        naming its own markdown version."""
        rel = (attrs.get("rel") or "").lower().split()
        kind = (attrs.get("type") or "").split(";")[0].strip().lower()
        if "alternate" in rel and kind == "text/markdown" and attrs.get("href"):
            self.markdown_links.append(attrs["href"] or "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if self.skip_depth:
            if tag == self.skip_tag:
                self.skip_depth -= 1
                if not self.skip_depth:
                    self.skip_tag = None
            return
        if tag == "h1" and self.h1_depth:
            self.h1_depth -= 1
            self.h1_done = not self.h1_depth
        if tag == "main" and self.main_depth:
            self.main_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.skip_depth:
            return
        self.parts.append(data)
        if self.main_depth:
            self.main_parts.append(data)
        if self.h1_depth:
            self.h1_parts.append(data)


def squash(text: str) -> str:
    """Collapse every run of whitespace to one space."""
    return _SPACE.sub(" ", text).strip()


def visible_text(html: str) -> dict:
    """`{text, chars, main_chars, title, h1, markdown_links}` for a served
    HTML document.

    `text` is the body's visible text with whitespace collapsed; `chars`
    counts its non-space characters (a measure that works for languages
    written without spaces between words, where a word count does not);
    `main_chars` is the same count inside `<main>`, or None when the page
    has no `<main>` element; `title` is the `<title>`; `h1` is the first
    `<h1>`'s text, or "" when the served HTML has none; `markdown_links`
    is every `href` of a `<link rel="alternate" type="text/markdown">`, as
    written.
    """
    parser = _TextParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # noqa: BLE001 - malformed markup: keep what was read
        pass
    text = squash(" ".join(parser.parts))
    return {
        "text": text,
        "chars": len(text.replace(" ", "")),
        "main_chars": len(squash(" ".join(parser.main_parts)).replace(" ", "")) if parser.saw_main else None,
        "title": squash("".join(parser.title_parts)),
        "h1": squash("".join(parser.h1_parts)),
        "markdown_links": parser.markdown_links,
    }
