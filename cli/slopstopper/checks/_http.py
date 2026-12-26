"""HTTP plumbing shared by every URL-driven check.

Eight checks carried their own copy of the SSRF guard, seven their own
`urlopen` wrapper, four their own HEAD probe, three their own URL
joiner. Four of the `_fetch` copies were byte-identical down to the
`nosec` comments. Eight guards is eight places to forget one; this is
the one.

The guard is the point. `urllib.request.urlopen` happily handles
`file://` and `ftp://`, so a hostile `*_TEST_URL` value such as
`file:///etc/passwd` would be read by a checker and, on some paths,
echoed into a report. Every request a check makes goes through
`open_url`, which refuses anything but http/https before opening it
(raising ValueError, since that is a bad input) and again on every
redirect: urllib follows a `302 Location: ftp://…` on its own, so a guard
on the first URL alone is not a guard. A refused redirect is an HTTPError.
That is a fact about the target, reported like any other status and never
an abort.

Checks keep a module-level `_fetch` / `_head_ok` name that delegates
here, so tests can monkeypatch the check they are testing without
reaching into this module. Every check uses `DEFAULT_TIMEOUT`.
"""

from __future__ import annotations

import contextlib
import functools
import http.client
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterator, NamedTuple

ALLOWED_SCHEMES = ("http", "https")
DEFAULT_TIMEOUT = 15


def is_http_url(url: str) -> bool:
    """True for an http/https URL. This is the one scheme test every check shares."""
    return urllib.parse.urlparse(url).scheme.lower() in ALLOWED_SCHEMES


def require_safe_url(url: str, label: str = "slopstopper") -> None:
    """Reject any URL whose scheme isn't http/https (blocks file:// SSRF).

    `label` names the check in the error, e.g. "API health check".
    """
    if not is_http_url(url):
        scheme = urllib.parse.urlparse(url).scheme.lower()
        raise ValueError(
            f"{label} refuses scheme {scheme!r} (only http/https allowed). url={url!r}"
        )


# What a path, query or fragment may carry as it stands: the unreserved and
# reserved characters, and `%` so an escape already there is left alone.
_URL_SAFE = "/%:@!$&'()*+,;=~-._?#[]"


def request_url(url: str) -> str:
    """`url` as it can be sent: a space, a control character or a non-ASCII
    letter in the path or query is percent-encoded, as a browser encodes a
    link written `<a href="my page.html">`. Sent raw, `http.client` refuses
    the request line and the check dies on a page that works for visitors."""
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(
        parts._replace(
            path=urllib.parse.quote(parts.path, safe=_URL_SAFE),
            query=urllib.parse.quote(parts.query, safe=_URL_SAFE),
            fragment="",
        )
    )


@contextlib.contextmanager
def transport_errors() -> Iterator[None]:
    """Report a request that broke below HTTP as a `URLError`.

    `http.client` raises its own exceptions for a response cut short or a
    URL it will not send, and a connection reset during a read is a bare
    `OSError`. None of them is a `URLError`, so they passed every handler
    the checks have and ended the run with a traceback. An HTTP status, a
    `URLError` and a timeout pass through unchanged.
    """
    try:
        yield
    except (urllib.error.URLError, TimeoutError):
        raise
    except (http.client.HTTPException, OSError) as e:
        raise urllib.error.URLError(f"{type(e).__name__}: {e}") from e


class _GuardedRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to http/https. urllib's default handler also
    follows `ftp://`, which would walk straight past the first-hop guard.

    A refused redirect raises `HTTPError` carrying the 3xx response, which
    is what urllib raises for a `file://` redirect too, so every caller's
    existing HTTPError handling reports it as data about the target ("the
    endpoint answered 302 to somewhere we won't follow"), and the caller
    that handles the error owns closing the response.
    """

    def __init__(self, label: str) -> None:
        self.label = label

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_http_url(newurl):
            scheme = urllib.parse.urlparse(newurl).scheme.lower()
            raise urllib.error.HTTPError(
                newurl, code,
                f"{msg} - {self.label} refuses to follow a redirect to scheme "
                f"{scheme!r} (only http/https allowed)",
                headers, fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@functools.lru_cache(maxsize=None)
def _opener(label: str) -> urllib.request.OpenerDirector:
    """One opener per check label, built once. A sitemap crawl or a latency
    run makes hundreds of requests; none of them should pay for this."""
    return urllib.request.build_opener(_GuardedRedirects(label))


def _send(req: urllib.request.Request, timeout: int, label: str) -> Any:
    """Open an already-guarded request, re-guarding every redirect hop."""
    # The scheme is guarded on the first hop and on every redirect.
    # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
    with transport_errors():
        return _opener(label).open(req, timeout=timeout)  # nosec B310


def open_url(
    url: str,
    user_agent: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    label: str = "slopstopper",
) -> Any:
    """Open `url` after the scheme guard. Returns the response context manager.

    Raises the same things `urllib.request.urlopen` raises (HTTPError,
    URLError, TimeoutError) plus ValueError for a refused scheme on the URL
    itself. A redirect off http/https raises HTTPError with the 3xx status,
    so it lands in the handlers every check already has for statuses.
    """
    require_safe_url(url, label)
    request_headers = {"User-Agent": user_agent, **(headers or {})}
    req = urllib.request.Request(request_url(url), headers=request_headers, method=method)
    return _send(req, timeout, label)


class Response(NamedTuple):
    """A fetched body with what a caller needs to interpret it."""

    status: int
    content_type: str
    body: bytes
    url: str
    """Where the body came from: the URL the last redirect led to."""
    headers: dict[str, str]

    @property
    def text(self) -> str:
        """The body as text. A leading UTF-8 byte-order mark is dropped, as
        crawlers and browsers drop it. Left in, it sits on the first line
        and hides it: a robots.txt `User-agent` or an llms.txt title would
        not be recognised."""
        return self.body.decode("utf-8-sig", errors="replace")


def fetch(
    url: str, user_agent: str, *, timeout: int = DEFAULT_TIMEOUT, label: str = "slopstopper"
) -> Response:
    """GET the URL, following redirects. 4xx/5xx raise HTTPError."""
    with open_url(url, user_agent, timeout=timeout, label=label) as resp, transport_errors():
        return Response(
            resp.status,
            resp.headers.get("Content-Type", ""),
            resp.read(),
            resp.geturl(),
            {key.lower(): value for key, value in resp.headers.items()},
        )


def fetch_text(
    url: str, user_agent: str, *, timeout: int = DEFAULT_TIMEOUT, label: str = "slopstopper"
) -> tuple[int, str, str]:
    """GET the URL. Returns (status, content_type, body). 4xx/5xx raise HTTPError."""
    response = fetch(url, user_agent, timeout=timeout, label=label)
    return response.status, response.content_type, response.text


def head_ok(
    url: str, user_agent: str, *, timeout: int = DEFAULT_TIMEOUT, label: str = "slopstopper"
) -> tuple[bool, str]:
    """HEAD the URL. Returns (ok, detail), where ok means reachable and not 4xx/5xx."""
    try:
        with open_url(url, user_agent, method="HEAD", timeout=timeout, label=label) as resp:
            if resp.status >= 400:
                return False, f"HTTP {resp.status}"
            return True, f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        return False, f"{type(e).__name__}: {e}"


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Hand a 3xx back as the answer. urllib then raises it as an HTTPError,
    which `probe` reads like any other status."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_PROBE_OPENER = urllib.request.build_opener(_NoRedirects())


def probe(
    url: str, user_agent: str, *, timeout: int = DEFAULT_TIMEOUT, label: str = "slopstopper"
) -> tuple[int, dict[str, str]]:
    """GET `url` without following a redirect. Returns (status, headers).

    For a check whose question is what this URL itself answers: a 3xx, a
    4xx and a 5xx are all answers, so none of them raises. A host that
    does not answer raises URLError or TimeoutError, and a scheme other
    than http/https raises ValueError before any request.
    """
    require_safe_url(url, label)
    req = urllib.request.Request(request_url(url), headers={"User-Agent": user_agent}, method="GET")
    try:
        # The scheme is guarded above and no redirect is followed.
        # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
        with transport_errors(), _PROBE_OPENER.open(req, timeout=timeout) as resp:  # nosec B310
            return resp.status, dict(resp.headers.items())
    except urllib.error.HTTPError as e:
        with e:
            return e.code, dict(e.headers.items())


def join_url(url: str, base_path: str, path: str) -> str:
    """`https://host` + `/api/v1` + `health` → `https://host/api/v1/health`."""
    prefix = (base_path or "").rstrip("/")
    suffix = path if path.startswith("/") else f"/{path}"
    return f"{url.rstrip('/')}{prefix}{suffix}"
