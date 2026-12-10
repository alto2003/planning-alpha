"""Fire concurrent requests at a running Planning Alpha and report latency.

    python scripts/load_test.py http://localhost:8080 --concurrency 20 --rounds 5

Target from the production plan: p95 under 2 s for /v1/underwrite with 20 users at once.
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time

import httpx

ENDPOINTS = [
    ("GET", "/v1/health", None),
    ("GET", "/v1/sites?limit=20", None),
    ("POST", "/v1/underwrite", {}),
    ("POST", "/v1/simulate", {"paths": 2000}),
]


async def one(
    client: httpx.AsyncClient, method: str, path: str, body: object
) -> tuple[str, float, int]:
    t = time.perf_counter()
    r = await client.request(method, path, json=body)
    return path, time.perf_counter() - t, r.status_code


async def main(base: str, concurrency: int, rounds: int) -> int:
    results: dict[str, list[float]] = {}
    errors = 0
    async with httpx.AsyncClient(
        base_url=base, timeout=60, headers={"x-forwarded-for": "load-test"}
    ) as c:
        for _ in range(rounds):
            jobs = [
                one(c, m, p, b)
                for m, p, b in ENDPOINTS
                for _ in range(concurrency // len(ENDPOINTS) or 1)
            ]
            for path, secs, status in await asyncio.gather(*jobs):
                results.setdefault(path, []).append(secs)
                errors += status >= 400 and status != 429
    worst = 0.0
    for path, xs in results.items():
        xs.sort()
        p95 = xs[min(len(xs) - 1, int(len(xs) * 0.95))]
        worst = max(worst, p95) if path == "/v1/underwrite" else worst
        print(f"{path:28s} n={len(xs):3d}  median {statistics.median(xs):.3f}s  p95 {p95:.3f}s")
    print(f"errors: {errors}")
    ok = errors == 0 and worst < 2.0
    print("PASS" if ok else "FAIL", "(p95 of /v1/underwrite under 2 s, no errors)")
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--concurrency", type=int, default=20)
    ap.add_argument("--rounds", type=int, default=5)
    a = ap.parse_args()
    raise SystemExit(asyncio.run(main(a.base, a.concurrency, a.rounds)))
