"""Write a markdown twin beside every page of the site.

An AI agent reading a page pays in context for everything the server
sends, and a page's HTML is mostly chrome: head, navigation, scripts,
markup. Each page here gets the same content as markdown at its own URL
plus `.md` (the llmstxt.org convention: `/features.html.md`, and
`/index.html.md` for `/`), and names it in its head with
`<link rel="alternate" type="text/markdown">`. The files are static, so
they are served by any host and are there on a pull request's local
build. `ss:reliability:agent-markdown` audits them
(`reliability.agent_markdown.require: true` in `.slopstopper.yml`).

The twin is written from the page's `<main>`, not from the page's
source: the hand-written pages have no markdown source, and a generated
page's links are already the site's. So one converter covers every page
and the twin cannot say something the page does not.

It covers the HTML the site uses and nothing more: headings, paragraphs,
bold, emphasis, inline code, links (made absolute), images with alt text,
code blocks, tables, lists nested to any depth, blockquotes, rules,
`<details>` (its summary in bold, then its body), figures and their
captions, and `<nav>` as one line of links. Decoration is dropped: inline
SVG, buttons, anything `aria-hidden`, and the dark-theme copy of an image
that has a light one.

    python scripts/sitemarkdown.py            # write every twin
    python scripts/sitemarkdown.py --check    # report stale, missing or stray twins, write nothing

`task contributing:site:markdown` runs it, and `contributing:docs:site`
and `contributing:learn:site` run it after writing their pages. Exit
codes follow the checks' contract: 0 every twin written or current, 1 a
twin is stale, missing or stray, or a page lacks its `<link>`, 2 there
are no pages to read.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "app"
SITE_URL = "https://slopstopper.dev/"
TASK = "task contributing:site:markdown"

VOID = {"img", "br", "hr", "input", "meta", "link", "source", "wbr", "col"}
# Never content: drawing, behaviour and form controls.
DROPPED = {"svg", "script", "style", "template", "button", "input", "select", "textarea"}
INLINE = {"a", "code", "strong", "b", "em", "i", "span", "br", "img", "time", "small", "kbd", "sup", "sub", "label", "abbr", "mark"}
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
_SPACE = re.compile(r"\s+")
_LANGUAGE = re.compile(r"codeblock--(\w+)|language-(\w+)")
# A paragraph that would otherwise open a heading, quote or list.
_BLOCK_OPENER = re.compile(r"^(#{1,6} |> ?|[-+] |\d+[.)] )")


@dataclass
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["Node | str"] = field(default_factory=list)

    def classes(self) -> list[str]:
        return self.attrs.get("class", "").split()

    def text(self) -> str:
        """Every text node under this one, as written."""
        return "".join(c if isinstance(c, str) else c.text() for c in self.children)


class _Tree(HTMLParser):
    """The page as nested `Node`s. `main` is the page's `<main>` element."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]
        self.main: Node | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {name: value or "" for name, value in attrs})
        self.stack[-1].children.append(node)
        if tag == "main" and self.main is None:
            self.main = node
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.stack[-1].children.append(Node(tag, {name: value or "" for name, value in attrs}))

    def handle_endtag(self, tag: str) -> None:
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth].tag == tag:
                del self.stack[depth:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def _skipped(node: Node) -> bool:
    return (
        node.tag in DROPPED
        or node.attrs.get("aria-hidden") == "true"
        or (node.tag == "img" and "only-dark" in node.classes())
    )


def _is_inline(child: "Node | str") -> bool:
    return isinstance(child, str) or child.tag in INLINE


# ── inline ───────────────────────────────────────────────────────


def _escape(text: str) -> str:
    """Text as markdown reads it literally: the characters that would
    start emphasis, code or an HTML tag are escaped."""
    return re.sub(r"([\\*`<])", r"\\\1", text)


def _wrap(marker: str, inner: str) -> str:
    """`**inner**`, with the spaces that were inside the element left
    outside the markers, where markdown needs them."""
    core = inner.strip()
    if not core:
        return inner
    lead = inner[: len(inner) - len(inner.lstrip())]
    trail = inner[len(inner.rstrip()) :]
    return f"{lead}{marker}{core}{marker}{trail}"


def _code(node: Node) -> str:
    text = _SPACE.sub(" ", node.text()).strip()
    if not text:
        return ""
    return f"`` {text} ``" if "`" in text else f"`{text}`"


def _link(node: Node, base: str) -> str:
    label = _inline(node.children, base).strip() or _escape(node.attrs.get("aria-label", ""))
    href = node.attrs.get("href", "")
    if not label:
        return ""
    if not href:
        return label
    return f"[{label}]({urljoin(base, href)})"


def _image(node: Node, base: str) -> str:
    alt = _SPACE.sub(" ", node.attrs.get("alt", "")).strip()
    src = node.attrs.get("src", "")
    return f"![{_escape(alt)}]({urljoin(base, src)})" if alt and src else ""


def _inline_node(node: Node, base: str) -> str:
    if _skipped(node):
        return ""
    if node.tag == "a":
        return _link(node, base)
    if node.tag == "code":
        return _code(node)
    if node.tag == "img":
        return _image(node, base)
    if node.tag == "br":
        return "\n"
    inner = _inline(node.children, base)
    if node.tag in ("strong", "b"):
        return _wrap("**", inner)
    if node.tag in ("em", "i"):
        return _wrap("*", inner)
    return inner


def _inline(children: list["Node | str"], base: str) -> str:
    """A run of inline content as one line of markdown. Whitespace is
    collapsed as a browser collapses it; a `<br>` survives as a newline."""
    parts: list[str] = []
    after_element = False
    for child in children:
        part = _SPACE.sub(" ", _escape(child)) if isinstance(child, str) else _inline_node(child, base)
        if not part:
            continue
        # Two elements with nothing between them (a label and its value,
        # laid out by CSS) are two words, not one.
        if after_element and not isinstance(child, str) and parts and not parts[-1].endswith((" ", "\n")):
            parts.append(" ")
        parts.append(part)
        after_element = not isinstance(child, str)
    text = re.sub(r" {2,}", " ", "".join(parts))
    return re.sub(r" *\n *", "\n", text)


def _paragraph(children: list["Node | str"], base: str) -> list[str]:
    text = _inline(children, base).strip()
    if not text:
        return []
    lines = [line for line in text.split("\n") if line]
    lines[0] = _BLOCK_OPENER.sub(lambda m: "\\" + m.group(0), lines[0])
    return ["  \n".join(lines)]


# ── blocks ───────────────────────────────────────────────────────


def _indent(block: str, prefix: str) -> str:
    return "\n".join(prefix + line if line else line for line in block.split("\n"))


def _fence(node: Node, language: str) -> list[str]:
    code = node.text().strip("\n")
    if not code.strip():
        return []
    ticks = "````" if "```" in code else "```"
    return [f"{ticks}{language}\n{code}\n{ticks}"]


def _language(node: Node) -> str:
    """`sh`, `yaml`, … from the site's `codeblock--<lang>` wrapper or a
    `language-<lang>` class. `out` is terminal output: no language."""
    for name in node.classes():
        match = _LANGUAGE.fullmatch(name)
        if match:
            found = match.group(1) or match.group(2)
            return "" if found == "out" else found
    return ""


def _list(node: Node, base: str) -> list[str]:
    items = []
    number = 0
    for child in node.children:
        if isinstance(child, str) or child.tag != "li" or _skipped(child):
            continue
        number += 1
        marker = f"{number}. " if node.tag == "ol" else "- "
        blocks = _blocks(child.children, base) or [""]
        body = "\n\n".join(blocks) if any(not _is_inline(c) for c in child.children if not isinstance(c, str)) else "\n".join(blocks)
        items.append(marker + _indent(body, " " * len(marker)).lstrip())
    return ["\n".join(items)] if items else []


def _cell(node: Node, base: str) -> str:
    return _inline(node.children, base).strip().replace("\n", " ").replace("|", "\\|")


def _rows(node: Node) -> list[Node]:
    rows = []
    for child in node.children:
        if isinstance(child, str):
            continue
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in ("thead", "tbody", "tfoot"):
            rows.extend(_rows(child))
    return rows


def _table(node: Node, base: str) -> list[str]:
    rows = [
        [_cell(cell, base) for cell in row.children if not isinstance(cell, str) and cell.tag in ("th", "td")]
        for row in _rows(node)
    ]
    rows = [row for row in rows if row]
    if not rows:
        return []
    width = max(len(row) for row in rows)
    lines = ["| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows]
    lines.insert(1, "| " + " | ".join(["---"] * width) + " |")
    return ["\n".join(lines)]


def _details(node: Node, base: str) -> list[str]:
    summary = [c for c in node.children if not isinstance(c, str) and c.tag == "summary"]
    rest = [c for c in node.children if isinstance(c, str) or c.tag != "summary"]
    title = _inline(summary[0].children, base).strip() if summary else ""
    return ([f"**{title}**"] if title else []) + _blocks(rest, base)


def _nav(node: Node, base: str) -> list[str]:
    """A `<nav>` as one line: its links and its unlinked items, in order."""
    items: list[str] = []

    def walk(current: Node) -> None:
        for child in current.children:
            if isinstance(child, str) or _skipped(child):
                continue
            if child.tag == "a":
                items.append(_link(child, base).replace("\n", " "))
            elif child.tag == "li" and all(isinstance(c, str) or c.tag in INLINE - {"a"} for c in child.children):
                items.append(_inline(child.children, base).strip())
            else:
                walk(child)

    walk(node)
    separator = " › " if any("crumbs" in name for name in node.classes()) else " · "
    line = separator.join(item for item in items if item)
    return [line] if line else []


def _block(node: Node, base: str, language: str) -> list[str]:
    """One block-level element as markdown blocks."""
    if node.tag in HEADINGS:
        text = _inline(node.children, base).strip().replace("\n", " ")
        return [f"{'#' * HEADINGS[node.tag]} {text}"] if text else []
    if node.tag == "p":
        return _paragraph(node.children, base)
    if node.tag in ("ul", "ol"):
        return _list(node, base)
    if node.tag == "pre":
        return _fence(node, _language(node) or language)
    if node.tag == "table":
        return _table(node, base)
    if node.tag == "blockquote":
        return [_indent("\n\n".join(_blocks(node.children, base)), "> ").replace("\n\n", "\n>\n")]
    if node.tag == "hr":
        return ["---"]
    if node.tag == "details":
        return _details(node, base)
    if node.tag == "nav":
        return _nav(node, base)
    if node.tag == "figcaption":
        caption = _inline(node.children, base).strip()
        return [f"*{caption}*"] if caption else []
    return _blocks(node.children, base, _language(node) or language)


def _blocks(children: list["Node | str"], base: str, language: str = "") -> list[str]:
    """A container's children as markdown blocks. Inline content that sits
    directly in a container (a card's label, a list item's text) becomes a
    paragraph of its own between the blocks around it."""
    blocks: list[str] = []
    run: list["Node | str"] = []
    for child in children:
        if not isinstance(child, str) and _skipped(child):
            continue
        if _is_inline(child) and not (isinstance(child, Node) and _holds_blocks(child)):
            run.append(child)
            continue
        blocks.extend(_paragraph(run, base))
        run = []
        if child.tag == "a":  # a card that is one link: its content, then where it goes
            blocks.extend(_blocks(child.children, base, language))
            blocks.append(f"<{urljoin(base, child.attrs.get('href', ''))}>")
        else:
            blocks.extend(_block(child, base, language))
    blocks.extend(_paragraph(run, base))
    return blocks


def _holds_blocks(node: Node) -> bool:
    return any(not isinstance(c, str) and (c.tag not in INLINE or _holds_blocks(c)) and not _skipped(c) for c in node.children)


# ── a page ───────────────────────────────────────────────────────


def page_url(page: Path) -> str:
    rel = page.relative_to(SITE).as_posix()
    return SITE_URL if rel == "index.html" else SITE_URL + rel


def to_markdown(html: str, url: str) -> str:
    """The page's `<main>` as markdown, its `<h1>` first."""
    tree = _Tree()
    tree.feed(html)
    tree.close()
    if tree.main is None:
        raise ValueError("the page has no <main>")
    blocks = _blocks(tree.main.children, url)
    title = next((i for i, block in enumerate(blocks) if block.startswith("# ")), None)
    if title is None:
        raise ValueError("the page's <main> has no <h1>")
    blocks.insert(0, blocks.pop(title))
    return "\n\n".join(blocks) + "\n"


def link_tag(page: Path) -> str:
    """What each page's head carries to name its twin."""
    return f'<link rel="alternate" type="text/markdown" href="{page.name}.md">'


def pages() -> list[Path]:
    return sorted(SITE.rglob("*.html"))


def _twin(page: Path) -> Path:
    return page.with_name(page.name + ".md")


def _sync_page(page: Path, check: bool) -> int:
    rel = page.relative_to(ROOT)
    source = page.read_text(encoding="utf-8")
    problems = 0
    if link_tag(page) not in source:
        print(f"✗ {rel} does not name its twin; add `{link_tag(page)}` to its <head>")
        problems += 1
    try:
        wanted = to_markdown(source, page_url(page))
    except ValueError as error:
        print(f"✗ {rel}: {error}")
        return problems + 1
    twin = _twin(page)
    if twin.exists() and twin.read_text(encoding="utf-8") == wanted:
        return problems
    if check:
        print(f"✗ {twin.relative_to(ROOT)} is {'stale' if twin.exists() else 'missing'}; run `{TASK}`")
        return problems + 1
    twin.write_text(wanted, encoding="utf-8")
    print(f"✓ {twin.relative_to(ROOT)}")
    return problems


def _sync_strays(wanted: set[Path], check: bool) -> int:
    problems = 0
    for stray in sorted(SITE.rglob("*.html.md")):
        if stray in wanted:
            continue
        if check:
            print(f"✗ {stray.relative_to(ROOT)} has no page; run `{TASK}`")
            problems += 1
        else:
            stray.unlink()
            print(f"✓ removed {stray.relative_to(ROOT)}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="report stale, missing or stray twins and write nothing")
    args = parser.parse_args()

    found = pages()
    if not found:
        print(f"sitemarkdown: no pages under {SITE.relative_to(ROOT)}/")
        return 2
    problems = sum(_sync_page(page, args.check) for page in found)
    problems += _sync_strays({_twin(page) for page in found}, args.check)
    if problems:
        print(f"sitemarkdown: {problems} problem(s)")
        return 1
    print(f"sitemarkdown: {len(found)} twin(s) {'current' if args.check else 'written or current'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
