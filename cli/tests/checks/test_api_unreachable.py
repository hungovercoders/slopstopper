"""An API that cannot be reached is "could not run", not a verdict.

`security:api-headers` and `hygiene:openapi` exited 1 for a refused
connection, so a preview that was not up yet read as a failed check
(`security:https` exits 2 for the same thing). A server that closed the
socket without replying ended api-headers with a traceback.
"""

from __future__ import annotations

import http.server
import json
import socket
import threading
from pathlib import Path

import pytest

from slopstopper.checks import api_headers, openapi


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def hangs_up():
    """A server that accepts a connection and closes it without replying."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    stop = threading.Event()

    def serve() -> None:
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except OSError:
                continue
            conn.recv(1024)
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    stop.set()
    listener.close()


@pytest.fixture
def half_up():
    """An API where `/health` answers and `/gone` drops the connection."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/health":
                self.connection.close()
                return
            self.send_response(200)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def _spec(isolated_cwd: Path, paths: list[str]) -> None:
    (isolated_cwd / "openapi.json").write_text(json.dumps(
        {"openapi": "3.0.0", "paths": {path: {"get": {}} for path in paths}}
    ))


# ── security:api-headers ─────────────────────────────────────────


def test_api_headers_exits_two_when_nothing_is_listening(isolated_cwd, capsys):
    url = f"http://127.0.0.1:{_closed_port()}"
    assert api_headers.run(["--url", url, "--path", "/health", "--path", "/v1/items"]) == 2
    assert "The check could not run" in capsys.readouterr().out
    report = Path(".ss/reports/api-headers/api-headers-report.md").read_text()
    assert "**Overall:** ⚠️ DID NOT RUN" in report and "❌ FAIL" not in report
    assert "This is not a verdict on the API" in report


def test_api_headers_reports_a_dropped_connection_without_a_traceback(isolated_cwd, hangs_up):
    assert api_headers.run(["--url", hangs_up, "--path", "/health"]) == 2
    data = json.loads(Path(".ss/reports/api-headers/api-headers-report.json").read_text())
    assert data["status"] == "unreachable"
    assert "endpoint not reachable" in data["paths"][0]["issues"][0]


def test_api_headers_still_fails_when_one_endpoint_of_several_is_down(isolated_cwd, half_up):
    assert api_headers.run(["--url", half_up, "--path", "/health", "--path", "/gone"]) == 1
    data = json.loads(Path(".ss/reports/api-headers/api-headers-report.json").read_text())
    assert [page["http_status"] for page in data["paths"]] == [200, None]


# ── hygiene:openapi ──────────────────────────────────────────────


def test_openapi_exits_two_when_nothing_is_listening(isolated_cwd, capsys):
    _spec(isolated_cwd, ["/health", "/v1/items"])
    url = f"http://127.0.0.1:{_closed_port()}"
    assert openapi.run(["--url", url, "--spec", "openapi.json"]) == 2
    assert "The check could not run" in capsys.readouterr().out
    data = json.loads(Path(".ss/reports/openapi/openapi-report.json").read_text())
    assert data["status"] == "unreachable" and data["issues"] == []
    assert any("nothing answered" in note and "2 documented path(s)" in note for note in data["notes"])
    assert "**Overall:** ⚠️ DID NOT RUN" in Path(".ss/reports/openapi/openapi-report.md").read_text()


def test_openapi_reports_a_dropped_connection_without_a_traceback(isolated_cwd, hangs_up):
    _spec(isolated_cwd, ["/health"])
    assert openapi.run(["--url", hangs_up, "--spec", "openapi.json"]) == 2


def test_openapi_still_fails_when_one_path_of_several_never_lands(isolated_cwd, half_up):
    _spec(isolated_cwd, ["/health", "/gone"])
    assert openapi.run(["--url", half_up, "--spec", "openapi.json"]) == 1
    data = json.loads(Path(".ss/reports/openapi/openapi-report.json").read_text())
    assert data["issues"] == ["`/gone` is documented but the request never landed"]


def test_an_unreachable_api_does_not_hide_a_spec_that_is_not_one(isolated_cwd):
    (isolated_cwd / "openapi.json").write_text(json.dumps({"paths": {"/health": {"get": {}}}}))
    url = f"http://127.0.0.1:{_closed_port()}"
    assert openapi.run(["--url", url, "--spec", "openapi.json"]) == 1
