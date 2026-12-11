"""Phase 6: every endpoint the web app uses, on a synthetic build."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from planning_alpha.api import app as app_module
from planning_alpha.api.analysis import DealRequest, expected_decision_months
from planning_alpha.build import build_all
from planning_alpha.config import REPO_ROOT
from planning_alpha.examples import MONTHLY


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    root = tmp_path_factory.mktemp("artifacts")
    build_all(None, root, synthetic=True)
    mp = pytest.MonkeyPatch()
    mp.setenv("PA_ARTIFACTS", str(root))
    app_module._state = None
    app_module._map_blob.clear()
    app_module.limiter.hits.clear()
    with TestClient(app_module.app) as c:
        yield c
    app_module._state = None
    mp.undo()


@pytest.fixture(scope="module")
def site_id(client: TestClient) -> str:
    items = client.get("/v1/sites", params={"status": "pending", "limit": 1}).json()["items"]
    return str(items[0]["app_id"])


def _deal(**kw: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"deal": MONTHLY.model_dump(), "paths": 1000}
    body.update(kw)
    return body


def test_health_and_meta(client: TestClient) -> None:
    h = client.get("/v1/health").json()
    assert h["status"] == "ok"
    assert h["data"] == "synthetic"
    m = client.get("/v1/meta").json()
    assert "Dublin City Council" in m["councils"]
    assert "IRR" in m["glossary"]
    assert m["defaults"]["deal"]["periods_per_year"] == 12


def test_map_is_compact_and_complete(client: TestClient) -> None:
    r = client.get("/v1/map", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"
    m = r.json()
    assert m["summary"]["schemes"] == len(m["rows"])
    row = m["rows"][0]
    assert len(row) == len(m["fields"])
    assert -300 < row[2] < 300  # km from the ITM false origin
    assert 0 <= row[5] <= 1


def test_site_search_filters_and_pages(client: TestClient) -> None:
    all_ = client.get("/v1/sites", params={"limit": 5}).json()
    assert len(all_["items"]) == 5
    nxt = client.get("/v1/sites", params={"limit": 5, "offset": 5}).json()
    assert {i["app_id"] for i in all_["items"]}.isdisjoint({i["app_id"] for i in nxt["items"]})
    dcc = client.get("/v1/sites", params={"council": "Dublin City Council", "limit": 50}).json()
    assert {i["council"] for i in dcc["items"]} == {"Dublin City Council"}
    best = client.get("/v1/sites", params={"sort": "odds_high", "limit": 20}).json()["items"]
    odds = [i["p_approval"] for i in best]
    assert odds == sorted(odds, reverse=True)
    assert client.get("/v1/sites", params={"status": "nonsense"}).status_code == 422


def test_site_detail(client: TestClient, site_id: str) -> None:
    d = client.get(f"/v1/sites/{site_id}").json()
    assert d["app_id"] == site_id
    assert len(d["decision_cdf"]) == 61
    assert d["drivers"]
    assert client.get("/v1/sites/NOPE/123").status_code == 404


def test_underwrite(client: TestClient, site_id: str) -> None:
    u = client.post("/v1/underwrite", json=_deal(site_id=site_id)).json()
    assert u["planning"]["odds_source"] == "model"
    c = u["cases"]
    assert c["approval"]["multiple"] > c["weighted"]["multiple"] > c["refusal"]["multiple"]
    assert len(u["price_curve"]) == 21
    irrs = [p["irr"] for p in u["price_curve"] if p["irr"] is not None]
    assert irrs == sorted(irrs, reverse=True)  # paying more never raises the return
    assert u["headline"]


def test_auto_sale_month_follows_the_decision(client: TestClient, site_id: str) -> None:
    u = client.post("/v1/underwrite", json=_deal(site_id=site_id)).json()
    pl = u["planning"]
    filing = 0 if pl["already_lodged"] else MONTHLY.planning_spend_end
    expected = filing + round(expected_decision_months(pl["decision_cdf"])) + 6
    assert u["deal"]["hold_months"] == max(expected, MONTHLY.planning_spend_end)
    fixed = client.post("/v1/underwrite", json=_deal(site_id=site_id, auto_sale_month=False))
    assert fixed.json()["deal"]["hold_months"] == MONTHLY.hold_periods


def test_own_odds_override_the_model(client: TestClient, site_id: str) -> None:
    u = client.post("/v1/underwrite", json=_deal(site_id=site_id, p_approval=0.9)).json()
    assert u["planning"]["p_approval"] == 0.9
    assert u["planning"]["odds_source"] == "your input"


def test_custom_site_uses_council_average(client: TestClient) -> None:
    u = client.post("/v1/underwrite", json=_deal(council="Cork City Council")).json()
    assert u["planning"]["app_id"] is None
    assert u["planning"]["council"] == "Cork City Council"


def test_bad_input_is_rejected(client: TestClient) -> None:
    quarterly = _deal()
    quarterly["deal"]["periods_per_year"] = 4
    assert client.post("/v1/underwrite", json=quarterly).status_code == 422
    assert client.post("/v1/underwrite", json=_deal(p_approval=1.5)).status_code == 422
    assert client.post("/v1/underwrite", json=_deal(paths=10**6)).status_code == 422
    assert client.post("/v1/underwrite", json=_deal(site_id="NOPE")).status_code == 404


def test_simulate_and_max_price(client: TestClient, site_id: str) -> None:
    s = client.post("/v1/simulate", json=_deal(site_id=site_id)).json()["simulation"]
    assert s["paths"] == 1000
    assert sum(s["multiple_histogram"]["counts"]) == 1000
    assert 0 <= s["chance_of_loss"] <= 1
    mp = client.post("/v1/max-price", json=_deal(site_id=site_id)).json()
    assert mp["fixed_plan"] is None or mp["fixed_plan"] > 0
    assert mp["simulated"] is None or mp["simulated"] > 0


def test_ic_memo_pdf(client: TestClient, site_id: str) -> None:
    r = client.post("/v1/report", json=_deal(site_id=site_id))
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content[:5] == b"%PDF-"
    assert len(r.content) > 5_000


def test_upload_assumptions_from_the_workbook(client: TestClient) -> None:
    wb = REPO_ROOT / "excel" / "planning_alpha_deal_engine.xlsx"
    with wb.open("rb") as fh:
        r = client.post("/v1/upload-assumptions", files={"file": ("deal.xlsx", fh)})
    assert r.status_code == 200
    out = r.json()
    assert out["deal"]["price"] > 0
    assert 0 <= out["p_approval"] <= 1
    bad = client.post("/v1/upload-assumptions", files={"file": ("x.xlsx", b"not a workbook")})
    assert bad.status_code == 400
    wrong = client.post("/v1/upload-assumptions", files={"file": ("x.csv", b"a,b")})
    assert wrong.status_code == 400


def test_model_report_and_downloads(client: TestClient) -> None:
    r = client.get("/v1/model-report").json()
    assert r["approval"]["model"] == "approval"
    assert r["timing"]["model"] == "timing"
    assert r["backtest"]["quarters"]
    assert client.get("/download/deal-engine.xlsx").status_code == 200


def test_web_app_is_served(client: TestClient) -> None:
    page = client.get("/")
    assert page.status_code == 200
    assert "Planning Alpha" in page.text
    for asset in ("app.js", "atlas.js", "app.css", "ireland-itm.json"):
        assert client.get(f"/static/{asset}").status_code == 200
    assert page.headers["x-content-type-options"] == "nosniff"


def test_rate_limiter() -> None:
    lim = app_module.RateLimiter(per_minute=10)
    assert all(lim.allow("a") for _ in range(10))
    assert not lim.allow("a")
    assert lim.allow("b", cost=5)
    assert not lim.allow("b", cost=6)


def test_workbook_reader_rejects_large_files() -> None:
    from planning_alpha.api.workbook import WorkbookError, read_assumptions

    with pytest.raises(WorkbookError, match="5 MB"):
        read_assumptions(b"0" * (5 * 1024 * 1024 + 1))
    assert Path(REPO_ROOT / "excel").exists()


def test_site_facts_in_words() -> None:
    from planning_alpha.api.labels import site_facts

    facts = site_facts(
        pd.Series(
            {"zone_group": "residential_new", "zone_gzt": "R1", "flood_zone": "A", "on_rzlt": 1.0}
        )
    )
    labels = [f["label"] for f in facts]
    assert labels == ["Zoned: New housing (R1)", "Flood zone A", "On the 2026 RZLT map"]
    blank = pd.Series(
        {"zone_group": "unknown", "zone_gzt": pd.NA, "flood_zone": pd.NA, "on_rzlt": np.nan}
    )
    assert site_facts(blank) == []


def test_euros_put_the_sign_first() -> None:
    from planning_alpha.api.labels import eur

    assert eur(-2_780_000) == "−€2.78m"
    assert eur(-5_000) == "−€5,000"
    assert eur(8_000_000) == "€8.00m"


def test_unknown_council_is_refused_not_priced(client: TestClient) -> None:
    r = client.post("/v1/underwrite", json={"council": "Atlantis County Council"})
    assert r.status_code == 404
    assert "No council called" in r.json()["detail"]
    assert client.post("/v1/report", json={"council": "Atlantis County Council"}).status_code == 404


def test_workbook_download(client: TestClient) -> None:
    r = client.get("/download/deal-engine.xlsx")
    assert r.status_code == 200
    assert r.content[:2] == b"PK"


def test_repo_root_follows_pa_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from planning_alpha import config

    monkeypatch.setenv("PA_ROOT", str(tmp_path))
    assert config._repo_root() == tmp_path
    monkeypatch.delenv("PA_ROOT")
    assert (config._repo_root() / "excel" / "planning_alpha_deal_engine.xlsx").exists()


def test_map_is_cached_with_etag(client: TestClient) -> None:
    first = client.get("/v1/map")
    assert first.status_code == 200
    assert first.headers["content-encoding"] == "gzip"
    etag = first.headers["etag"]
    assert first.json()["rows"]
    again = client.get("/v1/map", headers={"If-None-Match": etag})
    assert again.status_code == 304
    plain = client.get("/v1/map", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers
    assert plain.json() == first.json()


def test_index_links_are_versioned_and_cached(client: TestClient) -> None:
    page = client.get("/")
    assert page.headers["cache-control"] == "no-cache"
    css = re.search(r'href="(/static/app\.css\?v=[0-9a-f]{10})"', page.text)
    js = re.search(r'src="(/static/app\.js\?v=[0-9a-f]{10})"', page.text)
    assert css
    assert js
    assert "immutable" in client.get(css.group(1)).headers["cache-control"]
    assert client.get("/static/app.js").headers["cache-control"] == "public, max-age=3600"
    assert 'href="/static/fonts/MonaSans-latin-var.woff2"' in page.text  # matches the CSS url


# ------------------------------------------------------------------ sizing a deal to a site
def test_size_terms_scales_money_and_keeps_everything_else() -> None:
    from planning_alpha.api.analysis import (
        OPTION_COST_FLOOR,
        SITE_VALUE_PER_HOME,
        DealRequest,
        size_terms,
    )

    base = DealRequest()
    custom = base.model_copy(
        update={
            "target_irr": 0.2,
            "deal": base.deal.model_copy(update={"ltv": 0.5, "interest_rate": 0.08}),
        }
    )
    sized, info = size_terms(custom, 1000, "Dublin City Council")
    value = 1000 * SITE_VALUE_PER_HOME["Greater Dublin Area"]
    k = value / base.value_approved
    assert info["region"] == "Greater Dublin Area"
    assert sized.value_approved == value
    assert sized.value_refused == round(base.value_refused * k, -3)
    assert sized.deal.price == round(base.deal.price * k, -3)
    assert sized.deal.acquisition_costs == round(base.deal.acquisition_costs * k, -3)
    assert sized.deal.planning_spend == round(base.deal.planning_spend * k, -3)
    assert sized.options.appeal_cost == round(base.options.appeal_cost * k, -3)
    # untouched: loan terms, target, timing, construction, size flag cleared
    assert (sized.deal.ltv, sized.deal.interest_rate, sized.target_irr) == (0.5, 0.08, 0.2)
    assert sized.deal.planning_spend_end == base.deal.planning_spend_end
    assert sized.deal.construction_cost == base.deal.construction_cost
    assert sized.size_to_site is False
    small, info_small = size_terms(base, 10, "Leitrim County Council")
    assert info_small["region"] == "Rest of Ireland"
    assert small.value_approved == 10 * SITE_VALUE_PER_HOME["Rest of Ireland"]
    assert small.options.appeal_cost == OPTION_COST_FLOOR["appeal_cost"]
    assert small.options.redesign_cost == OPTION_COST_FLOOR["redesign_cost"]


def test_sized_underwrite_matches_explicit_terms(client: TestClient, site_id: str) -> None:
    sized = client.post("/v1/underwrite", json=_deal(site_id=site_id, size_to_site=True)).json()
    z = sized["sizing"]
    site = client.get(f"/v1/sites/{site_id}").json()
    assert z["units"] == site["units"]
    assert z["value_approved"] == z["units"] * z["value_per_home"]
    explicit = MONTHLY.model_dump() | z["deal"]
    body = _deal(
        site_id=site_id,
        deal=explicit,
        value_approved=z["value_approved"],
        value_refused=z["value_refused"],
        options={**DealRequest().options.model_dump(), **z["options"]},
    )
    plain = client.post("/v1/underwrite", json=body).json()
    assert plain["sizing"] is None
    assert plain["cases"] == sized["cases"]
    assert plain["max_bid"] == sized["max_bid"]
    assert plain["price_curve"] == sized["price_curve"]
    assert sized["values"] == {"approved": z["value_approved"], "refused": z["value_refused"]}
    # the curve point at the deal's own price is the weighted IRR shown in the calculator
    at_price = [c for c in sized["price_curve"] if c["price"] == sized["deal"]["price"]]
    assert at_price
    assert at_price[0]["irr"] == pytest.approx(sized["cases"]["weighted"]["irr"], abs=1e-4)
    sim_a = client.post("/v1/simulate", json=_deal(site_id=site_id, size_to_site=True)).json()
    sim_b = client.post("/v1/simulate", json=body).json()
    assert sim_a["simulation"] == sim_b["simulation"]
    bid_a = client.post("/v1/max-price", json=_deal(site_id=site_id, size_to_site=True)).json()
    bid_b = client.post("/v1/max-price", json=body).json()
    assert bid_a == bid_b


def test_sizing_needs_a_known_site(client: TestClient) -> None:
    r = client.post("/v1/underwrite", json=_deal(site_id="no/such/site", size_to_site=True))
    assert r.status_code == 404
    custom = client.post("/v1/underwrite", json=_deal(size_to_site=True)).json()
    assert custom["sizing"] is None  # no site: nothing to size to
