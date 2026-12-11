"""Browser tests: a real server and a real Chromium, every flow a person can take.

Run with PA_E2E=1 (CI does, after `playwright install chromium`). Uses synthetic data unless
PA_E2E_ARTIFACTS points at a real artifacts folder. Every test fails on any console error,
uncaught page error or failed request.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

if os.environ.get("PA_E2E") != "1":
    pytest.skip("browser tests run with PA_E2E=1", allow_module_level=True)

playwright_sync = pytest.importorskip("playwright.sync_api")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="session")
def artifacts(tmp_path_factory: pytest.TempPathFactory) -> Path:
    real = os.environ.get("PA_E2E_ARTIFACTS")
    if real:
        return Path(real)
    from planning_alpha.build import build_all

    root = tmp_path_factory.mktemp("e2e-artifacts")
    build_all(None, root, synthetic=True)
    return root


@pytest.fixture(scope="session")
def base_url(artifacts: Path) -> Iterator[str]:
    port = _free_port()
    env = {
        **os.environ,
        "PA_ARTIFACTS": str(artifacts),
        "PA_DEMO_IF_EMPTY": "0",
        "PA_RATE_LIMIT_PER_MIN": "100000",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "planning_alpha.api.app:app", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            urllib.request.urlopen(f"{url}/v1/health", timeout=1)
            break
        except OSError:
            time.sleep(0.5)
    else:
        proc.kill()
        raise RuntimeError("server did not start")
    yield url
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="session")
def browser() -> Iterator[Any]:
    with playwright_sync.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


class Watched:
    """A page plus everything that went wrong on it."""

    def __init__(self, page: Any) -> None:
        self.page = page
        self.problems: list[str] = []
        self.requests: list[str] = []
        page.on(
            "console",
            lambda m: (
                self.problems.append(f"console {m.type}: {m.text}") if m.type == "error" else None
            ),
        )
        page.on("pageerror", lambda e: self.problems.append(f"page error: {e}"))
        page.on(
            "requestfailed",
            lambda r: (
                self.problems.append(f"request failed: {r.url} {r.failure}")
                if "abort" not in str(r.failure).lower()
                else None
            ),
        )
        page.on(
            "response",
            lambda r: self.problems.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None,
        )
        page.on("request", lambda r: self.requests.append(f"{r.method} {r.url}"))


@pytest.fixture
def make_page(browser: Any, base_url: str) -> Iterator[Any]:
    made: list[tuple[Any, Watched]] = []

    def make(**ctx: Any) -> Watched:
        context = browser.new_context(
            viewport=ctx.pop("viewport", {"width": 1440, "height": 900}),
            accept_downloads=True,
            **ctx,
        )
        page = context.new_page()
        page.set_default_timeout(20_000)
        w = Watched(page)
        made.append((context, w))
        return w

    yield make
    problems = [p for _, w in made for p in w.problems]
    for context, _ in made:
        context.close()
    assert not problems, "\n".join(problems)
