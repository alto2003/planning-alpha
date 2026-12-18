"""Phase 6: HTTP API and the web app.

    uvicorn planning_alpha.api.app:app --port 8080

Everything the web page shows comes from these endpoints, so anything you can click you can
also script.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from planning_alpha import __version__
from planning_alpha.api import keepawake
from planning_alpha.api.analysis import (
    DealRequest,
    UnknownCouncilError,
    resolve_request,
    simulate_deal,
    underwrite,
)
from planning_alpha.api.labels import FEATURE_LABELS, GLOSSARY
from planning_alpha.api.memo import build_memo
from planning_alpha.api.state import AppState, load_state
from planning_alpha.api.workbook import WorkbookError, read_assumptions
from planning_alpha.config import REPO_ROOT
from planning_alpha.engine.deal import DealInputs, Scenario, probability_weighted
from planning_alpha.engine.irr import irr_or_total_loss
from planning_alpha.engine.simulate import SimInputs, max_price_simulated, priced
from planning_alpha.examples import MONTHLY

STATIC = Path(__file__).parent / "static"
WORKBOOK = REPO_ROOT / "excel" / "planning_alpha_deal_engine.xlsx"
RATE_LIMIT = int(os.environ.get("PA_RATE_LIMIT_PER_MIN", "120"))
HEAVY = {"/v1/simulate", "/v1/max-price", "/v1/report"}


class RateLimiter:
    """Sliding one-minute window per client. Heavy endpoints count as five requests."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str, cost: int = 1) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) + cost > self.per_minute:
                return False
            q.extend([now] * cost)
            return True


_state: AppState | None = None


def state() -> AppState:
    global _state
    if _state is None:
        _state = load_state()
    return _state


@asynccontextmanager
async def lifespan(_: FastAPI) -> Any:
    state()
    map_blob()  # build the atlas payload before the first visitor asks for it
    stop = threading.Event()
    url = keepawake.keep_awake_url()
    if url:  # on Render only: stops the free instance from going to sleep
        keepawake.start(url, keepawake.interval_minutes(), stop)
    yield
    stop.set()


app = FastAPI(
    title="Planning Alpha",
    version=__version__,
    description="Prices Irish planning risk into land deals: approval odds, decision timing, "
    "returns, max bid.",
    lifespan=lifespan,
)
limiter = RateLimiter(RATE_LIMIT)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    path = request.url.path
    if path.startswith("/v1/") and path != "/v1/health":
        client = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
            request.client.host if request.client else "unknown"
        )
        if not limiter.allow(client, 5 if path in HEAVY else 1):
            return JSONResponse(
                {"detail": "Too many requests. Wait a minute and try again."}, status_code=429
            )
        length = int(request.headers.get("content-length") or 0)
        if length > 6 * 1024 * 1024:
            return JSONResponse({"detail": "Request is larger than 6 MB."}, status_code=413)
    response = await call_next(request)
    if path.startswith("/static/") and response.status_code in (200, 304):
        # Versioned links (?v=content hash, see index()) never change, so browsers keep them
        # for a year; fonts never change either. Anything else is rechecked hourly.
        long = "v" in request.query_params or path.startswith("/static/fonts/")
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if long else "public, max-age=3600"
        )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    return response


# --------------------------------------------------------------------------- meta
@app.get("/v1/health")
def health() -> dict[str, Any]:
    s = state()
    return {
        "status": "ok",
        "version": __version__,
        "data": s.manifest.get("data"),
        "snapshot": s.manifest.get("snapshot"),
        "models": s.manifest.get("version"),
    }


@app.get("/v1/meta")
def meta() -> dict[str, Any]:
    s = state()
    councils = s.scores.groupby("council").size().sort_values(ascending=False).index.tolist()
    return {
        "version": __version__,
        "data": s.manifest.get("data"),
        "snapshot": s.manifest.get("snapshot"),
        "built": s.manifest.get("built_utc"),
        "rows": s.manifest.get("rows"),
        "councils": councils,
        "glossary": GLOSSARY,
        "feature_labels": FEATURE_LABELS,
        "defaults": DealRequest().model_dump(),
        "example_deal": MONTHLY.model_dump(),
    }


# --------------------------------------------------------------------------- atlas
STATUS_CODES = ["pending", "granted", "refused", "split", "withdrawn", "invalid", "unrecorded"]
_map_blob: dict[str, tuple[bytes, bytes, str]] = {}


def map_blob() -> tuple[bytes, bytes, str]:
    """The atlas payload as JSON bytes, gzipped bytes and an ETag, built once per model version.

    It is about 2.4 MB of JSON; encoding and compressing it on every request took seconds on a
    small instance, so it is done once and the bytes are served as they are."""
    s = state()
    version = str(s.manifest.get("version"))
    if version not in _map_blob:
        raw = json.dumps(_map_payload(s), separators=(",", ":"), allow_nan=False).encode()
        etag = f'"map-{hashlib.sha256(raw).hexdigest()[:16]}"'
        _map_blob.clear()
        _map_blob[version] = (raw, gzip.compress(raw, compresslevel=6), etag)
    return _map_blob[version]


@app.get("/v1/map")
def map_points(request: Request) -> Response:
    """Every scheme as one compact row for the 3D atlas."""
    raw, gz, etag = map_blob()
    headers = {
        "ETag": etag,
        "Cache-Control": "public, max-age=600, stale-while-revalidate=86400",
        "Vary": "Accept-Encoding",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        zipped = {**headers, "Content-Encoding": "gzip"}
        return Response(gz, media_type="application/json", headers=zipped)
    return Response(raw, media_type="application/json", headers=headers)


def _map_payload(s: AppState) -> dict[str, Any]:
    # Ireland in ITM metres: drop missing or obviously wrong coordinates (e.g. 0, 0).
    df = s.scores[
        s.scores["x"].between(400_000, 800_000) & s.scores["y"].between(500_000, 1_000_000)
    ]
    councils = sorted(df["council"].unique().tolist())
    cidx = {c: i for i, c in enumerate(councils)}
    rows = []
    for r in df.itertuples(index=False):
        median = r.median_decision_months
        rows.append(
            [
                r.app_id,
                cidx[r.council],
                round((float(r.x) - 600_000) / 1000, 2),
                round((float(r.y) - 750_000) / 1000, 2),
                int(r.units),
                round(float(r.p_approval), 3),
                STATUS_CODES.index(r.final_outcome) if r.final_outcome in STATUS_CODES else 5,
                None if pd.isna(median) else int(median),
                str(pd.Timestamp(r.received).date()),
                str(r.description)[:150],
                1 if r.source == "shd" else 0,
                0 if r.odds_basis == "filing" else 1,
            ]
        )
    pending = df["final_outcome"] == "pending"
    out = {
        "fields": [
            "id",
            "council",
            "x_km",
            "y_km",
            "units",
            "p",
            "status",
            "median_months",
            "received",
            "description",
            "shd",
            "live",
        ],
        "statuses": STATUS_CODES,
        "councils": councils,
        "rows": rows,
        "summary": {
            "schemes": len(df),
            "homes": int(df["units"].sum()),
            "waiting": int(pending.sum()),
            "live": int((df["odds_basis"] != "filing").sum()),
            "homes_waiting": int(df.loc[pending, "units"].sum()),
            "avg_p": round(float(df["p_approval"].mean()), 4),
            "median_months": None
            if df["median_decision_months"].dropna().empty
            else float(df["median_decision_months"].median()),
            "councils": len(councils),
        },
        "data": s.manifest.get("data"),
        "snapshot": s.manifest.get("snapshot"),
    }
    return out


# --------------------------------------------------------------------------- sites
def _site_summary(r: pd.Series) -> dict[str, Any]:
    median = r["median_decision_months"]
    return {
        "app_id": r["app_id"],
        "council": r["council"],
        "description": str(r["description"])[:220],
        "units": int(r["units"]),
        "received": str(pd.Timestamp(r["received"]).date()),
        "status": r["final_outcome"],
        "p_approval": round(float(r["p_approval"]), 4),
        "p_filing": round(float(r.get("p_filing", r["p_approval"])), 4),
        "odds_basis": str(r.get("odds_basis", "filing")),
        "p_decided_12m": round(float(r["p_decided_12m"]), 4),
        "median_decision_months": None if pd.isna(median) else int(median),
        "source": r["source"],
    }


@app.get("/v1/sites")
def sites(
    q: str = Query(default="", max_length=100),
    council: str = Query(default="", max_length=100),
    status: str = Query(
        default="all", pattern="^(all|pending|granted|refused|split|withdrawn|invalid|unrecorded)$"
    ),
    min_units: int = Query(default=10, ge=0, le=10_000),
    sort: str = Query(default="recent", pattern="^(recent|odds_high|odds_low|size)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=1_000_000),
) -> dict[str, Any]:
    df = state().scores
    if council:
        df = df[df["council"] == council]
    if status != "all":
        df = df[df["final_outcome"] == status]
    df = df[df["units"] >= min_units]
    if q:
        text = df["description"].fillna("") + " " + df["app_id"]
        df = df[text.str.contains(q, case=False, regex=False)]
    order = {
        "recent": ("received", False),
        "odds_high": ("p_approval", False),
        "odds_low": ("p_approval", True),
        "size": ("units", False),
    }[sort]
    df = df.sort_values(order[0], ascending=order[1])
    page = df.iloc[offset : offset + limit]
    return {"total": len(df), "items": [_site_summary(r) for _, r in page.iterrows()]}


@app.get("/v1/sites/{app_id:path}")
def site_detail(app_id: str) -> dict[str, Any]:
    s = state()
    row = s.site(app_id)
    if row is None:
        raise HTTPException(404, f"No scheme with id {app_id!r}.")
    req = DealRequest(site_id=app_id)
    out = underwrite(s, req)["planning"]
    return {**_site_summary(row), **out}


# --------------------------------------------------------------------------- deals
def _run[T](fn: Callable[[], T]) -> T:
    try:
        return fn()
    except UnknownCouncilError as exc:
        raise HTTPException(
            404, f"No council called {exc.args[0]!r}. Use a name from /v1/meta."
        ) from exc
    except KeyError as exc:
        raise HTTPException(404, f"No scheme with id {exc.args[0]!r}.") from exc


@app.post("/v1/underwrite")
def underwrite_endpoint(req: DealRequest) -> dict[str, Any]:
    s = state()
    out = _run(lambda: underwrite(s, req))
    p = out["planning"]["p_approval"]
    values = out["values"]  # the values actually used (sized to the site if asked)
    scen = [
        Scenario(name="approval", probability=p, sale_price=values["approved"]),
        Scenario(name="refusal", probability=1 - p, sale_price=values["refused"]),
    ]
    curve = []
    deal = DealInputs(**out["effective_deal"])
    for share in np.linspace(0.5, 1.5, 21):
        trial = priced(deal, deal.price * float(share))
        w = probability_weighted(trial, scen)
        irr = irr_or_total_loss(w.expected_cf, w.periods_per_year)
        curve.append(
            {"price": round(trial.price, 0), "irr": None if irr is None else round(irr, 4)}
        )
    out["price_curve"] = curve
    return out


@app.post("/v1/simulate")
def simulate_endpoint(req: DealRequest) -> dict[str, Any]:
    s = state()
    return _run(lambda: simulate_deal(s, req, with_bid=False))


@app.post("/v1/max-price")
def max_price_endpoint(req: DealRequest) -> dict[str, Any]:
    s = state()
    req, _ = _run(lambda: resolve_request(s, req))
    base = _run(lambda: underwrite(s, req))
    pl = base["planning"]
    si = SimInputs(
        deal=req.deal,
        p_approval=pl["p_approval"],
        decision_cdf=pl["decision_cdf"],
        value_approved=req.value_approved,
        value_refused=req.value_refused,
        exit_vol=req.exit_vol,
        paths=min(req.paths, 3_000),
        seed=req.seed,
        options=req.options,
        hurdle=req.target_irr,
        filing_month=0 if pl["already_lodged"] else None,
    )
    bid = max_price_simulated(si, req.target_irr, tol=10_000)
    return {
        "target_irr": req.target_irr,
        "fixed_plan": base["max_bid"],
        "simulated": None if bid is None else round(bid, -3),
        "asking": req.deal.price,
    }


@app.post("/v1/report")
def report(req: DealRequest) -> Response:
    s = state()
    out = _run(lambda: simulate_deal(s, req, with_bid=True))
    pdf = build_memo(out, s.manifest, s.approval_card, s.timing_card)
    name = (req.site_id or "custom-deal").replace("/", "-").replace(" ", "-")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="IC-memo-{name}.pdf"'},
    )


@app.post("/v1/upload-assumptions")
async def upload_assumptions(file: UploadFile = File(...)) -> dict[str, Any]:  # noqa: B008
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(400, "Upload the Planning Alpha deal engine as an .xlsx file.")
    data = await file.read(6 * 1024 * 1024 + 1)
    try:
        return read_assumptions(data)
    except WorkbookError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/v1/model-report")
def model_report() -> dict[str, Any]:
    s = state()
    import json

    backtest_path = s.root / "backtest.json"
    backtest = (
        json.loads(backtest_path.read_text(encoding="utf-8")) if backtest_path.exists() else None
    )
    return {
        "data": s.manifest.get("data"),
        "approval": s.approval_card,
        "approval_live": s.approval_live_card or None,
        "live_scored": int((s.scores["odds_basis"] != "filing").sum()),
        "map_layers": s.manifest.get("map_layers") or {},
        "timing": s.timing_card,
        "backtest": backtest,
        "feature_labels": FEATURE_LABELS,
    }


@app.get("/download/deal-engine.xlsx")
def download_workbook() -> FileResponse:
    if not WORKBOOK.exists():
        raise HTTPException(404, "Workbook not bundled with this build.")
    return FileResponse(
        WORKBOOK,
        filename="Planning Alpha deal engine.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# --------------------------------------------------------------------------- web app
_index_html: str | None = None


def _versioned_index() -> str:
    """index.html with ?v=<content hash> on each local asset link, so a new deploy busts the
    browser cache and an unchanged file is never downloaded twice."""
    global _index_html
    if _index_html is None:

        def stamp(m: re.Match[str]) -> str:
            f = STATIC / m.group(1)
            if not f.is_file():
                return m.group(0)
            return f"/static/{m.group(1)}?v={hashlib.sha256(f.read_bytes()).hexdigest()[:10]}"

        html = (STATIC / "index.html").read_text(encoding="utf-8")
        _index_html = re.sub(r"/static/([\w./-]+\.(?:css|js))", stamp, html)
    return _index_html


@app.get("/", include_in_schema=False)
def index() -> Response:
    return Response(
        _versioned_index(), media_type="text/html", headers={"Cache-Control": "no-cache"}
    )


app.mount("/static", StaticFiles(directory=STATIC), name="static")
