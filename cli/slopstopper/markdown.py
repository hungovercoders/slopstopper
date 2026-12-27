"""`slopstopper markdown build`: a markdown twin beside every HTML page.

An AI agent reading a page pays in context for everything the server
sends, and a page's HTML is mostly chrome: head, navigation, scripts,
markup. This writes each page's content as markdown at the page's own
path plus `.md` (`guide.html.md`, and `index.html.md` for a directory
URL: the llmstxt.org convention) and names it in the page's head with
`<link rel="alternate" type="text/markdown">`. The files are static, so
any host serves them and a pull request's local build has them.
`reliability:agent-markdown` is the check that audits the result.

It is for a site whose pages are HTML files on disk: a hand-written
site, or the output directory of a build. A site generated from markdown
is better served by publishing that source; a site behind a CDN that
converts on request needs neither.

The twin is written from the page's content element: `<main>`, else
`[role=main]`, else the first `<article>`, else `<body>` without its
header, footer, nav and aside. Its `<h1>` comes first (the `<title>`
stands in when the page has none). What is converted: headings,
paragraphs, bold, emphasis, strikethrough, inline code, links, images
with alt text, code blocks with their language, tables, lists nested to
any depth, definition lists, blockquotes, rules, `<details>` (its summary
in bold, then its body), figure captions, and `<nav>` as one line of
links. What is dropped: scripts, styles, inline SVG, form controls,
embedded frames and media, anything `hidden` or `aria-hidden`, and the
second of two adjacent images with the same alt text (a theme variant).

Links are kept as written, which is right for a twin that sits beside
its page; with a base URL (`--base-url`, else `urls.production` in
.slopstopper.yml) they are made absolute, so the markdown still reads
correctly once it is copied out of the site.

Two things are written and nothing is deleted: the twin, and one line
in a page's head when the page does not name its twin yet (`--no-link`
leaves the pages alone). A twin whose page is gone is named, for you to
delete. `--check` writes nothing and reports what a run would change, so
a repo that commits its twins can gate on them.

Stdlib-only. Exit codes follow the checks' contract: 0 every twin
written or current, 1 (`--check`) a twin is stale, missing or stray, or a
page does not name its twin, 2 there is no directory or no page to read.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin

from slopstopper import config, output

VOID = {"img", "br", "hr", "input", "meta", "link", "source", "wbr", "col", "area", "base", "embed", "track"}
# Never content: drawing, behaviour, form controls, embedded frames and media.
DROPPED = {
    "svg", "script", "style", "template", "button", "input", "select", "textarea",
    "iframe", "canvas", "video", "audio", "object", "embed", "head",
}
# Chrome, dropped only when the page has no content element to start from.
CHROME = {"header", "footer", "nav", "aside"}
INLINE = {
    "a", "code", "strong", "b", "em", "i", "span", "br", "img", "time", "small", "kbd", "sup", "sub", "label",
    "abbr", "mark", "del", "s", "strike", "ins", "u", "q", "cite", "var", "samp", "dfn", "picture", "source",
    "bdi", "bdo", "data", "font", "wbr",
}
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
WRAPPED = {"strong": "**", "b": "**", "em": "*", "i": "*", "del": "~~", "s": "~~", "strike": "~~"}
# An element that ends an open one of the tags it maps to, as a browser
# ends it: `<li>` ends the `<li>` before it, a block ends an open `<p>`.
_ENDS = {
    "li": {"li"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"}, "tr": {"tr", "td", "th"},
    "td": {"td", "th"}, "th": {"td", "th"}, "thead": {"tr", "td", "th"}, "tbody": {"tr", "td", "th", "thead"},
    "option": {"option"},
}
_ENDS_P = {
    "p", "ul", "ol", "dl", "pre", "table", "blockquote", "hr", "details", "figure", "div", "section", "article",
    "nav", "header", "footer", "aside", "main", "form", *HEADINGS,
}
# What an implied end tag never reaches past.
_SCOPES = {"ul", "ol", "dl", "table", "td", "th", "blockquote", "details", "div", "section", "article", "main", "body"}
_SPACE = re.compile(r"\s+")
_LANGUAGE = re.compile(r"(?:codeblock--|language-|lang-|highlight-source-)([\w+#-]+)")
# A paragraph that would otherwise open a heading, quote or list.
_BLOCK_OPENER = re.compile(r"^(#{1,6} |> ?|[-+] |\d+[.)] )")
_HEAD_END = re.compile(r"</head\s*>", re.IGNORECASE)
_LINK_TAG = re.compile(r"<link\b[^>]*>", re.IGNORECASE)


@dataclass
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["Node | str"] = field(default_factory=list)

    def classes(self) -> list[str]:
        return self.attrs.get("class", "").split()

    def text(self) -> str:
        """Every text node under this one, as written; a `<br>` is a newline."""
        return "".join(c if isinstance(c, str) else ("\n" if c.tag == "br" else c.text()) for c in self.children)

    def elements(self) -> list["Node"]:
        return [c for c in self.children if isinstance(c, Node)]

    def find(self, match) -> "Node | None":
        """The first element under this one, in document order, that `match` accepts."""
        for child in self.elements():
            if match(child):
                return child
            found = child.find(match)
            if found is not None:
                return found
        return None


class _Tree(HTMLParser):
    """The page as nested `Node`s, with the end tags HTML lets an author
    leave out put back, so `<li>one<li>two` is two items."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]

    def _imply_end(self, tag: str) -> None:
        closes = set(_ENDS.get(tag, ()))
        if tag in _ENDS_P:
            closes.add("p")
        cut = None
        for depth in range(len(self.stack) - 1, 0, -1):
            open_tag = self.stack[depth].tag
            if open_tag in closes:
                cut = depth  # keep looking: a new row ends the open cell and its row
            elif open_tag in _SCOPES:
                break
        if cut is not None:
            del self.stack[cut:]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._imply_end(tag)
        node = Node(tag, {name: value or "" for name, value in attrs})
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._imply_end(tag)
        self.stack[-1].children.append(Node(tag, {name: value or "" for name, value in attrs}))

    def handle_endtag(self, tag: str) -> None:
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth].tag == tag:
                del self.stack[depth:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def _skipped(node: Node) -> bool:
    return node.tag in DROPPED or node.attrs.get("aria-hidden") == "true" or "hidden" in node.attrs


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


def _href(base: str | None, target: str) -> str:
    """`target` as the markdown carries it: absolute under a base URL,
    as written without one. Spaces are encoded, since markdown ends a
    link target at the first one."""
    return (urljoin(base, target) if base else target).replace(" ", "%20")


def _link(node: Node, base: str | None) -> str:
    label = _inline(node.children, base).strip().replace("\n", " ") or _escape(node.attrs.get("aria-label", ""))
    href = node.attrs.get("href", "")
    if not label:
        return ""
    if not href or href.lower().startswith("javascript:"):
        return label
    return f"[{label}]({_href(base, href)})"


def _image(node: Node, base: str | None) -> str:
    alt = _SPACE.sub(" ", node.attrs.get("alt", "")).strip()
    src = node.attrs.get("src", "")
    return f"![{_escape(alt)}]({_href(base, src)})" if alt and src else ""


def _inline_node(node: Node, base: str | None) -> str:
    if _skipped(node):
        return ""
    if node.tag == "a":
        return _link(node, base)
    if node.tag in ("code", "kbd", "samp"):
        return _code(node)
    if node.tag == "img":
        return _image(node, base)
    if node.tag == "br":
        return "\n"
    inner = _inline(node.children, base)
    return _wrap(WRAPPED[node.tag], inner) if node.tag in WRAPPED else inner


def _inline(children: list["Node | str"], base: str | None) -> str:
    """A run of inline content as one line of markdown. Whitespace is
    collapsed as a browser collapses it; a `<br>` survives as a newline."""
    parts: list[str] = []
    after_element = False
    last_alt = ""
    for child in children:
        element = isinstance(child, Node)
        alt = child.attrs.get("alt", "").strip() if element and child.tag == "img" else ""
        if alt and alt == last_alt:
            continue  # the same picture again: a dark-theme or high-density variant
        part = _inline_node(child, base) if element else _SPACE.sub(" ", _escape(child))
        if not part:
            continue
        # Two elements with nothing between them (a label and its value,
        # laid out by CSS) are two words, not one.
        if after_element and element and parts and not parts[-1].endswith((" ", "\n")):
            parts.append(" ")
        parts.append(part)
        after_element = element
        if part.strip():
            last_alt = alt
    text = re.sub(r" {2,}", " ", "".join(parts))
    return re.sub(r" *\n *", "\n", text)


def _paragraph(children: list["Node | str"], base: str | None) -> list[str]:
    text = _inline(children, base).strip()
    if not text:
        return []
    lines = [line for line in text.split("\n") if line]
    lines[0] = _BLOCK_OPENER.sub(lambda m: "\\" + m.group(0), lines[0])
    return ["  \n".join(lines)]


# ── blocks ───────────────────────────────────────────────────────


def _indent(block: str, prefix: str) -> str:
    return "\n".join(prefix + line if line else line for line in block.split("\n"))


def _language(node: Node) -> str:
    """`sh`, `yaml`, … from a `language-<lang>` class (or a wrapper's
    `codeblock--<lang>`). `out` and `text` are not languages."""
    for name in node.classes():
        match = _LANGUAGE.fullmatch(name)
        if match:
            return "" if match.group(1) in ("out", "text", "plaintext", "none") else match.group(1)
    return ""


def _fence(node: Node, base: str | None, language: str) -> list[str]:
    code = node.text().strip("\n")
    if not code.strip():
        return []
    inner = node.find(lambda n: n.tag == "code")
    language = _language(node) or (_language(inner) if inner else "") or language
    ticks = "````" if "```" in code else "```"
    return [f"{ticks}{language}\n{code}\n{ticks}"]


def _list(node: Node, base: str | None, language: str) -> list[str]:
    items = []
    for child in node.elements():
        if child.tag != "li" or _skipped(child):
            continue
        marker = f"{len(items) + 1}. " if node.tag == "ol" else "- "
        blocks = _blocks(child.children, base) or [""]
        loose = any(not _is_inline(c) for c in child.elements())
        body = ("\n\n" if loose else "\n").join(blocks)
        items.append(marker + _indent(body, " " * len(marker)).lstrip())
    return ["\n".join(items)] if items else []


def _cell(node: Node, base: str | None) -> str:
    return _inline(node.children, base).strip().replace("\n", " ").replace("|", "\\|")


def _rows(node: Node) -> list[Node]:
    rows = []
    for child in node.elements():
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in ("thead", "tbody", "tfoot"):
            rows.extend(_rows(child))
    return rows


def _table(node: Node, base: str | None, language: str) -> list[str]:
    rows = [[_cell(cell, base) for cell in row.elements() if cell.tag in ("th", "td")] for row in _rows(node)]
    rows = [row for row in rows if row]
    if not rows:
        return []
    width = max(len(row) for row in rows)
    lines = ["| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows]
    lines.insert(1, "| " + " | ".join(["---"] * width) + " |")
    return ["\n".join(lines)]


def _details(node: Node, base: str | None, language: str) -> list[str]:
    summary = [c for c in node.elements() if c.tag == "summary"]
    rest = [c for c in node.children if isinstance(c, str) or c.tag != "summary"]
    title = _inline(summary[0].children, base).strip().replace("\n", " ") if summary else ""
    return ([f"**{title}**"] if title else []) + _blocks(rest, base, language)


def _nav(node: Node, base: str | None, language: str) -> list[str]:
    """A `<nav>` as one line: its links and its unlinked items, in order."""
    items: list[str] = []

    def walk(current: Node) -> None:
        for child in current.elements():
            if _skipped(child):
                continue
            if child.tag == "a":
                items.append(_link(child, base))
            elif child.tag == "li" and all(isinstance(c, str) or c.tag in INLINE - {"a"} for c in child.children):
                items.append(_inline(child.children, base).strip().replace("\n", " "))
            else:
                walk(child)

    walk(node)
    label = " ".join(node.classes() + [node.attrs.get("aria-label", "")]).lower()
    line = (" › " if "crumb" in label else " · ").join(item for item in items if item)
    return [line] if line else []


def _heading(node: Node, base: str | None, language: str) -> list[str]:
    text = _inline(node.children, base).strip().replace("\n", " ")
    return [f"{'#' * HEADINGS[node.tag]} {text}"] if text else []


def _quote(node: Node, base: str | None, language: str) -> list[str]:
    inner = _blocks(node.children, base, language)
    return [_indent("\n\n".join(inner), "> ").replace("\n\n", "\n>\n")] if inner else []


def _emphasised(marker: str):
    def render(node: Node, base: str | None, language: str) -> list[str]:
        text = _inline(node.children, base).strip().replace("\n", " ")
        return [f"{marker}{text}{marker}"] if text else []

    return render


_RENDER = {
    **{tag: _heading for tag in HEADINGS},
    "p": lambda node, base, language: _paragraph(node.children, base),
    "ul": _list,
    "ol": _list,
    "pre": _fence,
    "table": _table,
    "blockquote": _quote,
    "hr": lambda node, base, language: ["---"],
    "details": _details,
    "nav": _nav,
    "figcaption": _emphasised("*"),
    "dt": _emphasised("**"),
}


def _holds_blocks(node: Node) -> bool:
    return any((c.tag not in INLINE or _holds_blocks(c)) and not _skipped(c) for c in node.elements())


def _blocks(children: list["Node | str"], base: str | None, language: str = "") -> list[str]:
    """A container's children as markdown blocks. Inline content that sits
    directly in a container (a card's label, a list item's text) becomes a
    paragraph of its own between the blocks around it."""
    blocks: list[str] = []
    run: list["Node | str"] = []
    for child in children:
        if isinstance(child, Node) and _skipped(child):
            continue
        if _is_inline(child) and not (isinstance(child, Node) and _holds_blocks(child)):
            run.append(child)
            continue
        blocks.extend(_paragraph(run, base))
        run = []
        if child.tag == "a":  # a card that is one link: its content, then where it goes
            blocks.extend(_blocks(child.children, base, language))
            blocks.append(f"<{_href(base, child.attrs.get('href', ''))}>")
        elif child.tag in _RENDER:
            blocks.extend(_RENDER[child.tag](child, base, language))
        else:
            blocks.extend(_blocks(child.children, base, _language(child) or language))
    blocks.extend(_paragraph(run, base))
    return blocks


# ── a page ───────────────────────────────────────────────────────


def _without_chrome(node: Node) -> Node:
    """`node` with every header, footer, nav and aside under it removed."""
    kept = [
        child if isinstance(child, str) else _without_chrome(child)
        for child in node.children
        if isinstance(child, str) or child.tag not in CHROME
    ]
    return Node(node.tag, node.attrs, kept)


def _content(root: Node) -> Node:
    """Where the page's content is: `<main>`, `[role=main]`, the first
    `<article>`, else the body with its chrome taken out."""
    for match in (
        lambda n: n.tag == "main",
        lambda n: n.attrs.get("role") == "main",
        lambda n: n.tag == "article",
    ):
        found = root.find(match)
        if found is not None:
            return found
    return _without_chrome(root.find(lambda n: n.tag == "body") or root)


def to_markdown(html: str, url: str | None = None) -> str:
    """The page's content as markdown, its heading first. `url` is the
    page's own address: with it links are absolute, without it they are
    kept as written. Raises ValueError for a page with nothing to say."""
    tree = _Tree()
    tree.feed(html)
    tree.close()
    blocks = _blocks(_content(tree.root).children, url)
    heading = next((i for i, block in enumerate(blocks) if block.startswith("# ")), None)
    if heading is not None:
        blocks.insert(0, blocks.pop(heading))
    else:
        title = tree.root.find(lambda n: n.tag == "title")
        text = _SPACE.sub(" ", _escape(title.text())).strip() if title else ""
        if text:
            blocks.insert(0, f"# {text}")
    if not blocks:
        raise ValueError("the page has no content to convert")
    return "\n\n".join(blocks) + "\n"


def twin_of(page: Path) -> Path:
    return page.with_name(page.name + ".md")


def link_tag(page: Path) -> str:
    """What a page's head carries to name its twin."""
    return f'<link rel="alternate" type="text/markdown" href="{quote(page.name)}.md">'


def names_twin(html: str, page: Path) -> bool:
    """Whether the page's head has a markdown `<link rel="alternate">`
    for its twin, however the attributes are ordered or quoted."""
    names = (f"{page.name}.md".lower(), f"{quote(page.name)}.md".lower())
    for tag in _LINK_TAG.findall(html):
        low = tag.lower()
        if "alternate" in low and "text/markdown" in low and any(name in low for name in names):
            return True
    return False


def with_link(html: str, page: Path) -> str | None:
    """`html` with the twin's `<link>` added at the end of its head, or
    None when the page has no `</head>` to put it before. Where `</head>`
    starts a line the tag gets a line of its own, indented like the line
    above it; in a minified page it goes straight in front."""
    match = _HEAD_END.search(html)
    if not match:
        return None
    line_start = html.rfind("\n", 0, match.start()) + 1
    if html[line_start : match.start()].strip():
        return html[: match.start()] + link_tag(page) + html[match.start() :]
    above = html[:line_start].rstrip().rsplit("\n", 1)[-1]
    indent = above[: len(above) - len(above.lstrip())]
    newline = "\r\n" if "\r\n" in html else "\n"
    return html[:line_start] + indent + link_tag(page) + newline + html[line_start:]


def page_url(page: Path, root: Path, base_url: str | None) -> str | None:
    if not base_url:
        return None
    rel = page.relative_to(root).as_posix()
    base = base_url.rstrip("/") + "/"
    return base if rel in ("index.html", "index.htm") else base + quote(rel)


def pages(root: Path, exclude: list[str]) -> list[Path]:
    """Every `.html` / `.htm` file under `root`, skipping dot-directories,
    `node_modules` and whatever `exclude` globs (matched against the path
    under `root`) name."""
    found = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.suffix.lower() not in (".html", ".htm") or not path.is_file():
            continue
        if any(part.startswith(".") or part == "node_modules" for part in rel.parts):
            continue
        if any(fnmatch.fnmatch(rel.as_posix(), pattern.lstrip("/")) for pattern in exclude):
            continue
        found.append(path)
    return found


# ── the command ──────────────────────────────────────────────────


@dataclass
class Result:
    twins: int = 0
    written: int = 0
    linked: int = 0
    problems: int = 0


def _read(page: Path) -> tuple[str, bool]:
    """The page's text as it is on disk, line endings included, and
    whether it is UTF-8. A page that is not is read as Windows-1252, the
    usual other encoding, and never written back."""
    raw = page.read_bytes()
    try:
        return raw.decode("utf-8"), True
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), False


def _sync_link(page: Path, source: str, clean: bool, check: bool, result: Result) -> None:
    """Make sure the page's head names its twin."""
    if names_twin(source, page):
        return
    if check:
        output._emit(f"✗ {page} does not name its twin: its <head> needs {link_tag(page)}")
        result.problems += 1
        return
    linked = with_link(source, page) if clean else None
    if linked is None:
        why = "has no </head>" if clean else "is not UTF-8"
        output.warn(f"{page} {why}, so it was not given a <link> to its twin; add {link_tag(page)} by hand.")
        return
    page.write_bytes(linked.encode("utf-8"))
    result.linked += 1


def _sync_page(page: Path, url: str | None, check: bool, link: bool, result: Result) -> None:
    source, clean = _read(page)
    try:
        wanted = to_markdown(source, url)
    except ValueError as error:
        output.info(f"{page}: {error}; no twin written.")
        return
    result.twins += 1
    if link:
        _sync_link(page, source, clean, check, result)
    twin = twin_of(page)
    if twin.exists() and _read(twin)[0] == wanted:
        return
    if check:
        output._emit(f"✗ {twin} is {'stale' if twin.exists() else 'missing'}")
        result.problems += 1
        return
    twin.write_bytes(wanted.encode("utf-8"))
    output._emit(f"✓ {twin}")
    result.written += 1


def strays(root: Path) -> list[Path]:
    """Twins under `root` with no page beside them."""
    return [
        path
        for path in sorted(root.rglob("*.md"))
        if path.name.lower().endswith((".html.md", ".htm.md")) and not path.with_suffix("").exists()
    ]


def _report_strays(root: Path, check: bool, result: Result) -> None:
    """A twin whose page is gone is named and left: a file this command
    did not write could have the same shape of name."""
    for stray in strays(root):
        if check:
            output._emit(f"✗ {stray} has no page beside it; delete it")
            result.problems += 1
        else:
            output.warn(f"{stray} has no page beside it. Delete it if it is a twin left behind.")


def build(root: Path, *, base_url: str | None = None, check: bool = False, link: bool = True, exclude: list[str] | None = None) -> int:
    """Write (or with `check`, compare) the twin of every page under `root`."""
    found = pages(root, exclude or [])
    if not found:
        output.error(f"No .html pages under {root}/.")
        return 2
    result = Result()
    for page in found:
        _sync_page(page, page_url(page, root, base_url), check, link, result)
    _report_strays(root, check, result)
    if result.problems:
        output.error(f"{result.problems} problem(s) under {root}/. `slopstopper markdown build {root}` writes the twins and the links it can; the rest it names.")
        return 1
    if check:
        output.success(f"{result.twins} markdown twin(s) under {root}/ are current.")
        return 0
    added = f"; {result.linked} page(s) given a <link> to their twin" if result.linked else ""
    output.success(f"{result.twins} markdown twin(s) under {root}/: {result.written} written, {result.twins - result.written} already current{added}.")
    return 0


def command(directory: str, *, check: bool, base_url: str | None, link: bool, exclude: list[str] | None) -> int:
    """`slopstopper markdown build <directory>`."""
    root = Path(directory)
    if not root.is_dir():
        output.error(f"{root} is not a directory. Name the directory the site's .html pages are in.")
        return 2
    base = base_url if base_url is not None else config.get_str("urls.production")
    return build(root, base_url=base or None, check=check, link=link, exclude=exclude)
