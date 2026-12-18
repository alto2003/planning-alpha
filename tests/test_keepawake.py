"""Keep-awake: only on Render, pings the health address, never raises."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from planning_alpha.api import keepawake


class _Handler(BaseHTTPRequestHandler):
    hits: list[tuple[str, str]] = []  # noqa: RUF012 - shared on purpose across requests

    def do_GET(self) -> None:
        _Handler.hits.append((self.path, self.headers.get("User-Agent", "")))
        code = 200 if self.path == "/v1/health" else 500
        self.send_response(code)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[str]:
    _Handler.hits = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, None),  # local runs and tests: off
        ({"RENDER_EXTERNAL_URL": "https://pa.onrender.com"}, "https://pa.onrender.com/v1/health"),
        ({"RENDER_EXTERNAL_URL": "https://pa.onrender.com/"}, "https://pa.onrender.com/v1/health"),
        ({"RENDER_EXTERNAL_URL": "https://pa.onrender.com", "PA_KEEP_AWAKE": "0"}, None),
        (
            {"RENDER_EXTERNAL_URL": "https://a.onrender.com", "PA_KEEP_AWAKE_URL": "https://b.ie"},
            "https://b.ie/v1/health",
        ),
        ({"RENDER_EXTERNAL_URL": "file:///etc/passwd"}, None),
        ({"RENDER_EXTERNAL_URL": "  "}, None),
    ],
)
def test_url_only_on_render(env: dict[str, str], expected: str | None) -> None:
    assert keepawake.keep_awake_url(env) == expected


@pytest.mark.parametrize(
    ("value", "expected"), [(None, 10.0), ("5", 5.0), ("0", 10.0), ("-3", 10.0), ("ten", 10.0)]
)
def test_interval(value: str | None, expected: float) -> None:
    env = {} if value is None else {"PA_KEEP_AWAKE_MINUTES": value}
    assert keepawake.interval_minutes(env) == expected


def test_ping_reports_success_and_failure_without_raising(server: str) -> None:
    assert keepawake.ping(server + "/v1/health") is True
    assert keepawake.ping(server + "/broken") is False  # 500
    assert keepawake.ping("http://127.0.0.1:9/v1/health", timeout=2) is False  # nothing listening
    assert _Handler.hits[0] == ("/v1/health", "planning-alpha-keep-awake")


def test_thread_pings_until_stopped(server: str) -> None:
    stop = threading.Event()
    thread = keepawake.start(server + "/v1/health", 0.002, stop)  # every 0.12 s
    assert thread.daemon
    deadline = threading.Event()
    for _ in range(50):
        if len(_Handler.hits) >= 2:
            break
        deadline.wait(0.1)
    stop.set()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert len(_Handler.hits) >= 2
    assert {path for path, _ in _Handler.hits} == {"/v1/health"}
