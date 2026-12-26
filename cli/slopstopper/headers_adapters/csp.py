"""What a Content-Security-Policy value says, for every adapter and the
drift check (its own module so an adapter can import it without a
circular import through the package)."""

from __future__ import annotations

import re

CSP_HEADER = "Content-Security-Policy"

# Directives whose value is a source list, beyond every `*-src`.
_SOURCE_LIST_DIRECTIVES = frozenset({"base-uri", "form-action", "frame-ancestors", "navigate-to"})
# Source expressions that let nothing in from outside the site: the site
# itself, nothing at all, a script the page vouches for by nonce or hash,
# and the two keywords that only qualify those.
_KEEPS_IT_CLOSED = frozenset({"'self'", "'none'", "'strict-dynamic'", "'report-sample'"})
_VOUCHED_FOR = ("'nonce-", "'sha256-", "'sha384-", "'sha512-")
_SCHEME_ONLY = re.compile(r"^[a-z][a-z0-9+.-]*:$")


def find_header(headers: dict, name: str) -> object:
    """A header's value whatever case its name is written in (names are
    case-insensitive, and `content-security-policy` is as common)."""
    wanted = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == wanted:
            return value
    return None


def _source(token: str) -> str | None:
    """A source expression as the drift check names it, or None when it
    relaxes nothing. Keywords and bare schemes are case-insensitive, so
    they are lower-cased; a host is kept as written, trailing slash dropped."""
    low = token.lower()
    if low in _KEEPS_IT_CLOSED or low.startswith(_VOUCHED_FOR):
        return None
    if low.startswith("'") or _SCHEME_ONLY.match(low):
        return low
    return token.rstrip("/")


def csp_sources(csp: str) -> set[str]:
    """Everything a policy lets in beyond the site itself: an origin, a
    bare host (`cdn.example.com`, `*.example.com`), a scheme (`https:`,
    `data:`), `*`, and a keyword that loosens the policy
    (`'unsafe-inline'`, `'unsafe-eval'`). `report-uri` endpoints count
    too: reports leave the site for them."""
    sources: set[str] = set()
    for directive in csp.split(";"):
        tokens = directive.split()
        if not tokens:
            continue
        name = tokens[0].lower()
        if name == "report-uri":
            sources.update(t.rstrip("/") for t in tokens[1:] if "://" in t)
        elif name.endswith("-src") or name in _SOURCE_LIST_DIRECTIVES:
            sources.update(s for s in map(_source, tokens[1:]) if s)
    return sources


def csp_open_sources(csp: str) -> set[str]:
    """The sources that name no host and so allow any: `*` and a bare
    network scheme. `data:` and `blob:` reach no one, so they are not here."""
    return {s for s in csp_sources(csp) if s == "*" or s in {"https:", "http:", "wss:", "ws:"}}


def csp_origins(csp: str) -> set[str]:
    """The sources that name a host: the third parties a policy allows."""
    return {
        s for s in csp_sources(csp)
        if s != "*" and not s.startswith("'") and not _SCHEME_ONLY.match(s.lower())
    }
