"""Keep the free Render instance awake.

Render's free web services sleep after 15 minutes without outside traffic, and waking one
can fail: on 18 Dec 2026 the site answered 502 until it was redeployed by hand. A request
from the app to its own public address passes through Render's edge like any visitor's, so
one every ten minutes keeps the instance running.

It only runs where a public address is known (Render sets RENDER_EXTERNAL_URL), can be
switched off with PA_KEEP_AWAKE=0, and never raises: a failed ping is logged and the next
one tries again.
"""

from __future__ import annotations

import logging
import os
import threading
import urllib.request
from collections.abc import Mapping

log = logging.getLogger("uvicorn.error")

DEFAULT_MINUTES = 10.0  # Render sleeps after 15 idle minutes


def keep_awake_url(env: Mapping[str, str] | None = None) -> str | None:
    """The health address to ping, or None when keep-awake should not run."""
    env = os.environ if env is None else env
    if env.get("PA_KEEP_AWAKE", "1").strip() == "0":
        return None
    base = (env.get("PA_KEEP_AWAKE_URL") or env.get("RENDER_EXTERNAL_URL") or "").strip()
    if not base.startswith(("https://", "http://")):
        return None
    return base.rstrip("/") + "/v1/health"


def interval_minutes(env: Mapping[str, str] | None = None) -> float:
    env = os.environ if env is None else env
    try:
        minutes = float(env.get("PA_KEEP_AWAKE_MINUTES", DEFAULT_MINUTES))
    except ValueError:
        return DEFAULT_MINUTES
    return minutes if minutes > 0 else DEFAULT_MINUTES


def ping(url: str, timeout: float = 30.0) -> bool:
    """One request to the app's own health address. True on a 2xx answer."""
    request = urllib.request.Request(url, headers={"User-Agent": "planning-alpha-keep-awake"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= int(response.status) < 300
    except Exception as exc:  # a network blip must never take the app down
        log.warning("keep-awake: ping to %s failed: %s", url, exc)
        return False


def start(url: str, minutes: float, stop: threading.Event) -> threading.Thread:
    """Ping `url` every `minutes` until `stop` is set. Runs in a daemon thread."""

    def run() -> None:
        while not stop.wait(minutes * 60):
            ping(url)

    thread = threading.Thread(target=run, name="keep-awake", daemon=True)
    thread.start()
    log.info("keep-awake: pinging %s every %g minutes", url, minutes)
    return thread
