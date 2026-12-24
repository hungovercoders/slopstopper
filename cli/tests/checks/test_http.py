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
