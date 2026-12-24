"""`_http.fetch_text`, against a real local server."""

from __future__ import annotations

import http.server
import threading

from slopstopper.checks import _http


def _serve(body: bytes):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_fetch_text_drops_a_leading_byte_order_mark():
    """Crawlers and browsers ignore it; left in, it hides the first line
    (an llms.txt `# title` read as "Missing H1 title")."""
    server = _serve(b"\xef\xbb\xbf# Title\n\n> summary\n")
    try:
        _, _, body = _http.fetch_text(f"http://127.0.0.1:{server.server_port}/llms.txt", "test")
    finally:
        server.shutdown()
    assert body.startswith("# Title")


def test_fetch_text_keeps_a_body_without_one_as_it_is():
    server = _serve("# Café\n".encode())
    try:
        _, _, body = _http.fetch_text(f"http://127.0.0.1:{server.server_port}/llms.txt", "test")
    finally:
        server.shutdown()
    assert body == "# Café\n"


# ── URLs a browser would send, and requests that break below HTTP ────


def test_request_url_encodes_what_http_client_refuses_to_send():
    assert _http.request_url("http://h/my page.html") == "http://h/my%20page.html"
    assert _http.request_url("http://h/caf\u00e9/?q=a b") == "http://h/caf%C3%A9/?q=a%20b"


def test_request_url_leaves_a_url_that_is_already_sendable_alone():
    for url in ("http://h/a%20b.html", "http://h/a/b?x=1&y=2", "https://h:8443/~me/(x)/", "http://h/"):
        assert _http.request_url(url) == url


def test_a_link_with_a_space_is_fetched_as_a_browser_fetches_it():
    """`<a href="my page.html">` works for visitors. Sent raw it raised
    `http.client.InvalidURL`, which no check handles."""
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        do_HEAD = do_GET

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        assert _http.fetch(f"{base}/my page.html", "test").text == "ok"
        assert _http.head_ok(f"{base}/my page.html", "test")[0] is True
        assert _http.probe(f"{base}/my page.html", "test")[0] == 200
    finally:
        server.shutdown()
    assert seen == ["/my%20page.html"] * 3


def test_fetch_reports_the_url_a_redirect_led_to_and_the_headers():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/docs":
                self.send_response(301)
                self.send_header("Location", "/docs/")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("X-Robots-Tag", "noindex")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        response = _http.fetch(f"{base}/docs", "test")
    finally:
        server.shutdown()
    assert response.url == f"{base}/docs/"
    assert response.headers["x-robots-tag"] == "noindex"


def test_a_response_cut_short_is_a_url_error_not_a_traceback():
    """`http.client.IncompleteRead` is not a `URLError`, so it passed every
    handler the checks have."""
    import urllib.error

    import pytest

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", "500")
            self.end_headers()
            self.wfile.write(b"only this much")

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(urllib.error.URLError, match="IncompleteRead"):
            _http.fetch(f"http://127.0.0.1:{server.server_port}/", "test")
    finally:
        server.shutdown()


def test_transport_errors_leaves_a_status_and_a_timeout_as_they_are():
    import urllib.error

    import pytest

    with pytest.raises(urllib.error.HTTPError):
        with _http.transport_errors():
            raise urllib.error.HTTPError("http://h/", 404, "Not Found", {}, None)
    with pytest.raises(TimeoutError):
        with _http.transport_errors():
            raise TimeoutError("timed out")
    with pytest.raises(urllib.error.URLError, match="ConnectionResetError"):
        with _http.transport_errors():
            raise ConnectionResetError("reset by peer")
