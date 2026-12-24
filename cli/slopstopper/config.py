"""Read values from .slopstopper.yml.

Stdlib-only YAML subset parser, lifted from .ss/scripts/load_config.py
during the CLI pivot. Slopstopper deliberately avoids a PyYAML dependency
so the CLI's dependency surface stays minimal (lizard is the one runtime
dep, for the complexity check). The subset is enough for the
.slopstopper.yml shape: scalars, nested mappings, sequences of scalars,
inline lists, and `null`/empty values. Tab indentation, inline maps,
folded/literal block scalars, anchors and aliases, sequences of mappings
and quoted keys are not supported, and the parser warns on stderr when
it sees one.

Values are never coerced: numbers and booleans come back as the strings
the file spelled. Use get_int / get_bool / get_str rather than wrapping
get() in int() or bool(), because `bool("false")` is True, and get_list
for a list, because a single value iterates as its characters. A value that is set
but unusable (`max_ccn: fifteen`) falls back to the default AND warns on
stderr, for the same reason an unparsed line does: an override the
adopter thinks applied must never vanish silently.

If the file doesn't exist or a key is absent, get() returns the supplied
default. Errors during parsing are non-fatal. They fall back to defaults
and warn on stderr.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CONFIG_PATH = Path(".slopstopper.yml")

_INDENT_RE = re.compile(r"^( *)(.*)$")
_KV_RE = re.compile(r"^([A-Za-z0-9_\-]+):\s*(.*)$")
_LIST_ITEM_RE = re.compile(r"^-\s+(.*)$")
_INLINE_LIST_RE = re.compile(r"^\[(.*)\]$")
_DOCUMENT_MARKERS = frozenset({"---", "..."})
_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*$")
_ANCHOR_OR_ALIAS_RE = re.compile(r"^(&[A-Za-z0-9_\-]+(\s|$)|\*[A-Za-z0-9_\-]+$)")
_MAPPING_ITEM_RE = re.compile(r"^[A-Za-z0-9_\-]+:(\s|$)")

_KEYWORDS = {"": None, "null": None, "~": None, "true": True, "false": False}


def _parse_inline_list(s: str) -> list:
    inner = _INLINE_LIST_RE.match(s).group(1).strip()
    if not inner:
        return []
    return [_parse_scalar(part) for part in _split_inline_list(inner)]


def _split_inline_list(inner: str) -> list[str]:
    """Split on the commas that separate items: not one inside quotes, nor
    one inside the braces of a glob such as `**/*.{js,ts}`."""
    parts: list[str] = []
    current: list[str] = []
    quote: str | None = None
    depth = 0
    for ch in inner:
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
        elif ch == "," and not depth:
            parts.append("".join(current))
            current = []
            continue
        current.append(ch)
    parts.append("".join(current))
    return parts


def _strip_quotes(s: str) -> str | None:
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1]
    return None


def _parse_scalar(raw: str) -> object:
    s = raw.strip()
    keyword_value = _KEYWORDS.get(s.lower()) if s.lower() in _KEYWORDS else "MISS"
    if keyword_value != "MISS":
        return keyword_value
    unquoted = _strip_quotes(s)
    if unquoted is not None:
        return unquoted
    if _INLINE_LIST_RE.match(s):
        return _parse_inline_list(s)
    return s


# A quote opens a quoted scalar only at a scalar boundary: the start of the
# line, after whitespace, or after `[` / `,` inside an inline list. An
# apostrophe inside a plain scalar (`desc: don't panic`) is just a character.
_QUOTE_OPENERS = frozenset(" \t[,")


def _strip_comment(line: str) -> str:
    """Drop a trailing `# comment`, YAML-style.

    A `#` starts a comment only at the beginning of the line or after
    whitespace, which is the same rule real YAML applies. Without that rule an
    unquoted `url: https://example.com/#anchor` silently lost its
    fragment and became a different, valid-looking URL. Quoted scalars
    are skipped over, so `title: "a # b"` keeps its `#`.
    """
    if "#" not in line:
        return line
    quote: str | None = None  # the quote character that opened the current scalar
    for i, ch in enumerate(line):
        if quote is not None:
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            if i == 0 or line[i - 1] in _QUOTE_OPENERS:
                quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
    return line


def _pop_to_parent(stack: list, indent: int, list_item: bool = False) -> object | None:
    """The container a line at `indent` belongs to.

    A list item at the same indent as the key above it belongs to that
    key (`key:` then `- item` with no extra indent is valid YAML, and what
    many formatters write), so the key's container stays on the stack for
    it: still an empty mapping before the first item, a list after.
    """
    while stack and stack[-1][0] >= indent:
        top_indent, top = stack[-1]
        if list_item and top_indent == indent and (isinstance(top, list) or top == {}):
            break
        stack.pop()
    if not stack:
        return None
    return stack[-1][1]


def _handle_list_item(parent: object, item: re.Match, stack: list) -> bool:
    """Append a parsed list item (an `_LIST_ITEM_RE` match) to the parent.
    False when the item has no list to go in.

    If the parent is an empty dict opened by `key:` with no value, this is
    actually a block list. Retroactively convert it to a list under the
    grandparent, so the dict→list ambiguity inherent to YAML is resolved
    on the first list item encountered.
    """
    value = _parse_scalar(item.group(1))
    if isinstance(parent, list):
        parent.append(value)
        return True
    if isinstance(parent, dict) and not parent and len(stack) >= 2:
        grandparent = stack[-2][1]
        if isinstance(grandparent, dict):
            for k, v in grandparent.items():
                if v is parent:
                    new_list: list = [value]
                    grandparent[k] = new_list
                    stack[-1] = (stack[-1][0], new_list)
                    return True
    return False


def _unsupported_value(value_str: str) -> str | None:
    """Why a value is YAML this subset does not read, or None when it is fine.

    Each of these is valid YAML that used to be taken as a plain string
    without a word, so the key read as set while the check ran on a default.
    """
    if value_str.startswith("{"):
        return "an inline mapping is not supported, so write it as nested keys"
    if _BLOCK_SCALAR_RE.match(value_str):
        return "a block scalar is not supported, so put the value on one line"
    if _ANCHOR_OR_ALIAS_RE.match(value_str):
        return "anchors and aliases are not supported, so write the value out"
    return None


def _handle_key_value(parent: object, indent: int, kv: re.Match, stack: list) -> str | None:
    """Store a `key: value` line (a `_KV_RE` match) under the parent mapping.
    Returns why the line could not be read as written, or None."""
    if not isinstance(parent, dict):
        return "a key cannot go inside a list"
    key, value_str = kv.group(1), kv.group(2)
    if value_str == "":
        new_container: dict = {}
        parent[key] = new_container
        stack.append((indent, new_container))
        return None
    reason = _unsupported_value(value_str)
    # A block scalar's indicator is not its value; the others keep their text.
    parent[key] = None if reason and _BLOCK_SCALAR_RE.match(value_str) else _parse_scalar(value_str)
    return reason


_MAPPING_LIST = "a list of mappings is not supported, so it was read as a list of plain strings"


def _apply_line(
    parent: object, indent: int, body: str, item: re.Match | None, stack: list
) -> tuple[bool, str | None, bool]:
    """Apply one content line to the tree. Returns (warn, reason,
    skip_children): whether the line could not be read as written, why
    when there is something more exact to say than "outside the subset"
    (tab indentation, quoted keys…), and whether the deeper-indented
    lines under it belong to it and are skipped with it.
    """
    if item:
        if not _handle_list_item(parent, item, stack):
            # An item with no list to join would otherwise vanish, and the
            # key it was meant for would read as empty.
            return True, None, False
        if _MAPPING_ITEM_RE.match(item.group(1)):
            return True, _MAPPING_LIST, True
        return False, None, False
    kv = _KV_RE.match(body)
    if not kv:
        return True, None, False
    reason = _handle_key_value(parent, indent, kv, stack)
    return bool(reason), reason, bool(reason and _BLOCK_SCALAR_RE.match(kv.group(2)))


def _load_yaml_subset(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        # A byte that is not UTF-8 (a Latin-1 character in a comment) is
        # replaced rather than raised, and a leading byte-order mark dropped.
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as e:
        print(f"⚠  slopstopper.config: could not read {path} ({e}), so using defaults", file=sys.stderr)
        return {}

    root: dict = {}
    stack: list[tuple[int, object]] = [(-1, root)]

    # The indent of a line whose continuation lines are skipped: the body
    # of a block scalar, or the further keys of a mapping in a list. Each
    # was already warned about on the line that opened it.
    skip_deeper_than: int | None = None

    for lineno, raw_line in enumerate(raw.splitlines(), start=1):
        line = _strip_comment(raw_line)
        if not line.strip():
            continue
        match = _INDENT_RE.match(line)
        if not match:
            continue
        indent, body = len(match.group(1)), match.group(2)
        if skip_deeper_than is not None:
            if indent > skip_deeper_than:
                continue
            skip_deeper_than = None
        item = _LIST_ITEM_RE.match(body)
        parent = _pop_to_parent(stack, indent, list_item=bool(item))
        if parent is None:
            return root
        if indent == 0 and body in _DOCUMENT_MARKERS:
            # `---` / `...` are valid, common and carry nothing, so there
            # is nothing to warn about.
            continue
        warn, reason, skip_children = _apply_line(parent, indent, body, item, stack)
        if warn:
            # Say so: a silently skipped line means the check runs with a
            # default the adopter thinks they overrode, and there is
            # nothing in the output to tell them why.
            _warn_unparsed(path, lineno, raw_line, reason)
        if skip_children:
            skip_deeper_than = indent

    return _convert_empty_dicts_to_lists_if_needed(root, raw)


def _warn_unparsed(path: Path, lineno: int, raw_line: str, reason: str | None = None) -> None:
    if reason:
        print(
            f"⚠  slopstopper.config: {path}:{lineno} is outside the supported YAML subset"
            f" ({reason}): {raw_line.strip()!r}",
            file=sys.stderr,
        )
        return
    hint = ""
    if raw_line.startswith("\t"):
        hint = " (it uses tab indentation, so switch to spaces)"
    print(
        f"⚠  slopstopper.config: {path}:{lineno} is outside the supported YAML subset"
        f"{hint} and was ignored: {raw_line.strip()!r}",
        file=sys.stderr,
    )


def _convert_empty_dicts_to_lists_if_needed(node: object, raw_yaml: str) -> object:
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if isinstance(value, dict) and not value:
                pattern = re.compile(rf"^\s*{re.escape(key)}:\s*\n\s+-\s+", re.MULTILINE)
                if pattern.search(raw_yaml):
                    node[key] = []
            else:
                _convert_empty_dicts_to_lists_if_needed(value, raw_yaml)
    return node


_CACHE: dict | None = None
_CACHE_PATH: Path | None = None


def _config() -> dict:
    global _CACHE, _CACHE_PATH
    if _CACHE is None or _CACHE_PATH != CONFIG_PATH:
        _CACHE = _load_yaml_subset(CONFIG_PATH)
        _CACHE_PATH = CONFIG_PATH
    return _CACHE


def get(path: str, default: object = None) -> object:
    """Return the value at a dot-path in .slopstopper.yml, or default."""
    node: object = _config()
    for segment in path.split("."):
        if not isinstance(node, dict) or segment not in node:
            return default
        node = node[segment]
    if node is None:
        return default
    if isinstance(node, dict) and not node:
        return default
    return node


def get_list(path: str, default: list | None = None) -> list:
    """The list at a dot-path. A single value where a list is expected is a
    list of one: `disabled: ss-x.yml` means what `disabled: [ss-x.yml]`
    does. Iterating the bare string would walk it a character at a time.
    """
    raw = get(path)
    if raw is None:
        return list(default or [])
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        print(
            f"⚠  slopstopper.config: {path} should be a list, so using {list(default or [])!r}",
            file=sys.stderr,
        )
        return list(default or [])
    return [raw]


# ── typed accessors ──────────────────────────────────────────────
#
# The subset parser never coerces: `max_ccn: 15` comes back as the string
# '15', and `"false"` (quoted) as the string 'false'. Every check used to
# hand-roll its own int() / bool() around get(), four of them with a
# byte-identical helper and two with a bare int() that raised a traceback
# on `max_ccn: fifteen`. These are the one copy.

_TRUE_WORDS = frozenset({"true", "yes", "1", "on"})
_FALSE_WORDS = frozenset({"false", "no", "0", "off"})


def _warn_unusable(path: str, raw: object, kind: str, default: object) -> None:
    print(
        f"⚠  slopstopper.config: {path} is set to {raw!r}, which is not {kind}, so "
        f"using the default ({default!r})",
        file=sys.stderr,
    )


_UNSET = object()


def get_int(path: str, default: int | None = None) -> int | None:
    """Integer at `path`, or `default` when unset.

    A value that is set but not an integer (`max_ccn: fifteen`, or a bare
    `true`) also yields `default`. It warns on stderr too, so the override
    the adopter wrote doesn't silently turn into the default.
    """
    raw = get(path, _UNSET)
    if raw is _UNSET:
        return default
    if not isinstance(raw, bool):
        try:
            return int(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            pass
    _warn_unusable(path, raw, "an integer", default)
    return default


def get_bool(path: str, default: bool = False) -> bool:
    """Boolean at `path`, or `default` when unset.

    Accepts real booleans and the usual spellings as strings, so a quoted
    `"false"` is False rather than a non-empty (truthy) string. Anything
    else yields `default` and warns on stderr.
    """
    raw = get(path, _UNSET)
    if raw is _UNSET:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        word = raw.strip().lower()
        if word in _TRUE_WORDS:
            return True
        if word in _FALSE_WORDS:
            return False
    _warn_unusable(path, raw, "a boolean", default)
    return default


def get_str(path: str, default: str = "") -> str:
    """String at `path`, or `default` when unset."""
    raw = get(path, default)
    return default if raw is None else str(raw)


def reload() -> None:
    """Force re-read of .slopstopper.yml (for tests)."""
    global _CACHE, _CACHE_PATH
    _CACHE = None
    _CACHE_PATH = None
