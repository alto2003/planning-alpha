"""Independent number audit.

Every figure the app shows is recomputed here from first principles, without the engine:
cash flows month by month, IRRs with a scalar root finder, totals straight from the scores
file. Runs on synthetic artifacts in CI; set PA_AUDIT_ARTIFACTS to a real artifacts folder
to audit the live data (e.g. the "artifacts" branch).
"""

from __future__ import annotations

import io
import itertools
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from scipy.optimize import brentq

from planning_alpha.api import app as app_module
from planning_alpha.build import build_all

TOL_IRR = 1e-4  # the API rounds IRRs to 4 decimals
TOL_EUR = 1.0  # and euro amounts to the euro


# ------------------------------------------------------------------ fixtures
@pytest.fixture(scope="module")
def artifacts(tmp_path_factory: pytest.TempPathFactory) -> Path:
    real = os.environ.get("PA_AUDIT_ARTIFACTS")
    if real:
        return Path(real)
    root = tmp_path_factory.mktemp("audit-artifacts")
    build_all(None, root, synthetic=True)
    return root


@pytest.fixture(scope="module")
def client(artifacts: Path) -> Iterator[TestClient]:
    mp = pytest.MonkeyPatch()
    mp.setenv("PA_ARTIFACTS", str(artifacts))
    mp.setattr(app_module.limiter, "per_minute", 10**9)
    app_module._state = None
    app_module._map_blob.clear()
    with TestClient(app_module.app) as c:
        yield c
    app_module._state = None
    app_module._map_blob.clear()
    mp.undo()


@pytest.fixture(scope="module")
def raw_scores(artifacts: Path) -> pd.DataFrame:
    return pd.read_parquet(artifacts / "site_scores.parquet")


@pytest.fixture(scope="module")
def scores(raw_scores: pd.DataFrame) -> pd.DataFrame:
    """One row per application, as the app serves them (the rule is tested in features)."""
    from planning_alpha.features.build import one_row_per_application

    return one_row_per_application(raw_scores).reset_index(drop=True)


@pytest.fixture(scope="module")
def defaults(client: TestClient) -> dict[str, Any]:
    return dict(client.get("/v1/meta").json()["defaults"])


def _sample_sites(scores: pd.DataFrame) -> list[str]:
    """A spread of schemes: waiting (with and without further info), decided, tiny, huge."""
    picks: list[str] = []
    pending = scores[scores["final_outcome"] == "pending"]
    for frame in (
        pending.nlargest(2, "units"),
        pending.nsmallest(2, "units"),
        pending[pending["odds_basis"] != "filing"].head(2)
        if "odds_basis" in pending
        else pending.head(0),
        scores[scores["final_outcome"] == "granted"].nlargest(2, "units"),
        scores[scores["final_outcome"] == "refused"].head(2),
        scores.sample(4, random_state=7),
    ):
        picks += [str(a) for a in frame["app_id"]]
    return list(dict.fromkeys(picks))


# ------------------------------------------------------------------ independent maths
def irr_annual(cf: np.ndarray) -> float | None:
    """Monthly IRR by Brent's method on NPV, annualised. None when flows never change sign."""
    if (cf < 0).any() and not (cf > 0).any():
        return -1.0  # money in, nothing back: a total loss
    if not ((cf < 0).any() and (cf > 0).any()):
        return None
    t = np.arange(len(cf))

    def npv(r: float) -> float:
        return float(np.sum(cf / (1.0 + r) ** t))

    lo, hi = -0.99, 1.0
    if np.sign(npv(lo)) == np.sign(npv(hi)):
        return None
    r = brentq(npv, lo, hi, xtol=1e-14, maxiter=500)
    return float((1.0 + r) ** 12 - 1.0)


def equity_flows(deal: dict[str, Any], sale_price: float) -> np.ndarray:
    """Equity cash flow by month, written out from the deal terms (not the engine)."""
    n = int(deal["hold_periods"])
    rate = deal["interest_rate"] / 12
    debt = deal["ltv"] * deal["price"]
    out = np.zeros(n + 1)
    out[0] -= deal["price"] + deal["acquisition_costs"]
    out[0] += debt  # the loan is drawn on completion
    months = deal["planning_spend_end"] - deal["planning_spend_start"] + 1
    for m in range(deal["planning_spend_start"], deal["planning_spend_end"] + 1):
        out[m] -= deal["planning_spend"] / months
    if deal["construction_periods"]:
        start = deal["construction_start"]
        for m in range(start, start + deal["construction_periods"]):
            out[m] -= deal["construction_cost"] / deal["construction_periods"]
    balance = debt
    for m in range(1, n + 1):
        interest = balance * rate
        if deal["interest_mode"] == "rolled":
            balance += interest
        else:
            out[m] -= interest
    out[n] += sale_price * (1 - deal["selling_costs_pct"]) - balance
    return out


def multiple(cf: np.ndarray) -> float:
    return float(np.maximum(cf, 0).sum() / np.maximum(-cf, 0).sum())


def case_check(case: dict[str, Any], cf: np.ndarray) -> None:
    assert case["equity_in"] == pytest.approx(np.maximum(-cf, 0).sum(), abs=TOL_EUR)
    assert case["equity_out"] == pytest.approx(np.maximum(cf, 0).sum(), abs=TOL_EUR)
    assert case["multiple"] == pytest.approx(multiple(cf), abs=1e-4)
    want = irr_annual(cf)
    if want is None:
        assert case["irr"] is None
    else:
        assert case["irr"] == pytest.approx(want, abs=TOL_IRR)


def priced(deal: dict[str, Any], price: float) -> dict[str, Any]:
    share = deal["acquisition_costs"] / deal["price"]
    return deal | {"price": price, "acquisition_costs": price * share}


def weighted_irr(deal: dict[str, Any], p: float, v_ok: float, v_no: float) -> float | None:
    return irr_annual(p * equity_flows(deal, v_ok) + (1 - p) * equity_flows(deal, v_no))


# ------------------------------------------------------------------ the deal calculator
def test_every_underwrite_number_rebuilds(
    client: TestClient, scores: pd.DataFrame, defaults: dict[str, Any]
) -> None:
    lag = defaults["options"]["sale_lag_months"]
    checked = 0
    for site in _sample_sites(scores):
        for sized in (False, True):
            body = {**defaults, "site_id": site, "size_to_site": sized, "paths": 1000}
            u = client.post("/v1/underwrite", json=body).json()
            pl, deal = u["planning"], u["effective_deal"]
            v_ok, v_no = u["values"]["approved"], u["values"]["refused"]
            p = pl["p_approval"]

            # the site's odds and timing come straight from the scores file
            row = scores.loc[scores["app_id"] == site].iloc[0]
            assert p == pytest.approx(round(float(row["p_approval"]), 4), abs=1e-9)
            cdf = np.asarray(pl["decision_cdf"])
            assert np.all(np.diff(cdf) >= -1e-9)
            median = int((cdf >= 0.5).argmax()) if cdf[-1] >= 0.5 else None
            assert pl["median_decision_months"] == median

            # sale month = lodging + expected wait + months to sell
            filing = 0 if pl["already_lodged"] else deal["planning_spend_end"]
            expected_wait = float(np.sum(1 - cdf[:-1]))
            assert u["deal"]["expected_decision_months"] == pytest.approx(expected_wait, abs=0.05)
            floor = deal["planning_spend_end"] if deal["planning_spend"] > 0 else 1
            assert deal["hold_periods"] == max(filing + round(expected_wait) + lag, floor)

            # each case, from scratch
            ok, no = equity_flows(deal, v_ok), equity_flows(deal, v_no)
            case_check(u["cases"]["approval"], ok)
            case_check(u["cases"]["refusal"], no)
            case_check(u["cases"]["weighted"], p * ok + (1 - p) * no)
            loss = p * (ok.sum() < 0) + (1 - p) * (no.sum() < 0)
            assert u["cases"]["weighted"]["chance_of_loss"] == pytest.approx(loss, abs=1e-4)

            # sizing: value per home x homes, ratios of the default deal kept
            if sized:
                z = u["sizing"]
                assert z["units"] == int(row["units"])
                assert v_ok == z["units"] * z["value_per_home"]
                k = v_ok / defaults["value_approved"]
                assert deal["price"] == round(defaults["deal"]["price"] * k, -3)
                assert v_no == round(defaults["value_refused"] * k, -3)
            else:
                assert u["sizing"] is None
                assert (v_ok, v_no) == (defaults["value_approved"], defaults["value_refused"])

            # max bid: meets the target, and a little more does not
            bid, target = u["max_bid"], u["target_irr"]
            if bid is not None:
                at_bid = weighted_irr(priced(deal, bid - 2_000), p, v_ok, v_no)
                above = weighted_irr(priced(deal, bid + 2_000), p, v_ok, v_no)
                assert at_bid is not None
                assert at_bid >= target
                assert above is None or above < target

            # price curve: every point rebuilds, and it only falls as price rises
            irrs = []
            for point in u["price_curve"]:
                want = weighted_irr(priced(deal, point["price"]), p, v_ok, v_no)
                if want is None:
                    assert point["irr"] is None
                else:
                    assert point["irr"] == pytest.approx(want, abs=TOL_IRR)
                    irrs.append(want)
            assert all(a >= b - 1e-9 for a, b in itertools.pairwise(irrs))

            # a planning delay only ever costs return
            for months in (6, 12):
                late = equity_flows(deal | {"hold_periods": deal["hold_periods"] + months}, v_ok)
                got = u["approval_irr_if_delayed"][f"{months}m"]
                want = irr_annual(late)
                assert got == pytest.approx(want, abs=TOL_IRR)
                assert want is not None
                assert want <= (u["cases"]["approval"]["irr"] or 0) + 1e-9
            checked += 1
    assert checked >= 10


def test_council_and_national_odds(client: TestClient, scores: pd.DataFrame) -> None:
    for council in [None, *sorted(scores["council"].unique())[:5]]:
        u = client.post("/v1/underwrite", json={"council": council}).json()
        rows = scores if council is None else scores[scores["council"] == council]
        assert u["planning"]["p_approval"] == pytest.approx(rows["p_approval"].mean(), abs=1e-4)


# ------------------------------------------------------------------ the simulation
def test_simulation_with_no_uncertainty_equals_the_fixed_plan() -> None:
    from planning_alpha.engine.deal import DealInputs, run_deal
    from planning_alpha.engine.simulate import OptionTerms, SimInputs, run, simulate, step_cdf
    from planning_alpha.examples import MONTHLY

    deal = MONTHLY
    no_options = OptionTerms(allow_appeal=False, allow_redesign=False)
    for p, value in ((1.0, 15_000_000), (0.0, 7_500_000)):
        si = SimInputs(
            deal=deal,
            p_approval=p,
            decision_cdf=step_cdf(9),
            value_approved=15_000_000,
            value_refused=7_500_000,
            exit_vol=0.0,
            paths=500,
            options=no_options,
        )
        lag = no_options.sale_lag_months if p else no_options.refusal_sale_lag_months
        sale = deal.planning_spend_end + 9 + lag
        fixed = run_deal(DealInputs(**(deal.model_dump() | {"hold_periods": sale})), value)
        flex = simulate(si)
        assert np.all(flex.sale_month == sale)
        assert np.allclose(flex.irr_annual, fixed.irr_annual, atol=1e-9)
        summary = run(si)
        assert summary["expected_irr"] == pytest.approx(fixed.irr_annual, abs=1e-9)
        assert summary["chance_of_loss"] == float(fixed.profit < 0)


def test_simulation_summary_is_internally_consistent(
    client: TestClient, scores: pd.DataFrame, defaults: dict[str, Any]
) -> None:
    for site in _sample_sites(scores)[:6]:
        body = {**defaults, "site_id": site, "size_to_site": True, "paths": 2000}
        out = client.post("/v1/simulate", json=body).json()
        s = out["simulation"]
        assert sum(s["histogram"]["counts"]) <= s["paths"]
        assert sum(s["multiple_histogram"]["counts"]) == s["paths"]
        for key in ("irr_percentiles", "multiple_percentiles"):
            q = [s[key][f"p{n}"] for n in (5, 25, 50, 75, 95)]
            assert q == sorted(q)
        for share in ("chance_of_loss", "chance_below_hurdle", "approved_share"):
            assert 0 <= s[share] <= 1
        refused_first = sum(s["refusal_action"].values())
        assert 0 <= refused_first <= 1
        # the decision month the paths drew averages to the curve's expected wait
        filing = 0 if out["planning"]["already_lodged"] else body["deal"]["planning_spend_end"]
        want = filing + float(np.sum(1 - np.asarray(out["planning"]["decision_cdf"])[:-1]))
        assert s["mean_decision_month"] == pytest.approx(want, abs=1.0)
        # first-time approvals match the model's odds; appeals and redesigns only add to them
        p = out["planning"]["p_approval"]
        se = max((p * (1 - p) / s["paths"]) ** 0.5, 1e-3)
        assert 1 - refused_first == pytest.approx(p, abs=4 * se)
        assert s["approved_share"] >= 1 - refused_first - 1e-9


def test_simulated_max_bid_meets_the_target(
    client: TestClient, scores: pd.DataFrame, defaults: dict[str, Any]
) -> None:
    from planning_alpha.api.analysis import DealRequest, resolve_request
    from planning_alpha.engine.simulate import SimInputs, _expected_irr, priced, simulate

    site = _sample_sites(scores)[0]
    body = {**defaults, "site_id": site, "size_to_site": True, "paths": 3000}
    out = client.post("/v1/max-price", json=body).json()
    bid = out["simulated"]
    if bid is None:
        pytest.skip("no price meets the target for this site")
    req, _ = resolve_request(app_module.state(), DealRequest(**body))
    u = client.post("/v1/underwrite", json=body).json()
    si = SimInputs(
        deal=req.deal,
        p_approval=u["planning"]["p_approval"],
        decision_cdf=u["planning"]["decision_cdf"],
        value_approved=req.value_approved,
        value_refused=req.value_refused,
        exit_vol=req.exit_vol,
        paths=3000,
        seed=req.seed,
        options=req.options,
        hurdle=req.target_irr,
        filing_month=0 if u["planning"]["already_lodged"] else None,
    )

    def irr_at(price: float) -> float | None:
        trial = si.model_copy(update={"deal": priced(si.deal, price)})
        return _expected_irr(simulate(trial, with_irr=False).cf)

    below = irr_at(bid - 10_000)
    above = irr_at(bid + 20_000)
    assert below is not None
    assert below >= req.target_irr
    assert above is None or above < req.target_irr


# ------------------------------------------------------------------ the atlas and the list
def test_atlas_totals_match_the_scores_file(client: TestClient, scores: pd.DataFrame) -> None:
    m = client.get("/v1/map").json()
    inside = scores[scores["x"].between(400_000, 800_000) & scores["y"].between(500_000, 1_000_000)]
    pending = inside["final_outcome"] == "pending"
    s = m["summary"]
    assert s["schemes"] == len(inside) == len(m["rows"])
    assert s["homes"] == int(inside["units"].sum())
    assert s["waiting"] == int(pending.sum())
    assert s["homes_waiting"] == int(inside.loc[pending, "units"].sum())
    assert s["avg_p"] == pytest.approx(inside["p_approval"].mean(), abs=1e-4)
    assert s["councils"] == inside["council"].nunique()
    by_id = inside.set_index("app_id")
    for row in m["rows"][:: max(1, len(m["rows"]) // 400)]:
        r = by_id.loc[row[0]]
        assert m["councils"][row[1]] == r["council"]
        assert row[2] == pytest.approx((r["x"] - 600_000) / 1000, abs=0.006)
        assert row[3] == pytest.approx((r["y"] - 750_000) / 1000, abs=0.006)
        assert row[4] == int(r["units"])
        assert row[5] == pytest.approx(r["p_approval"], abs=6e-4)
        assert m["statuses"][row[6]] == r["final_outcome"]


def test_site_list_counts_and_order(client: TestClient, scores: pd.DataFrame) -> None:
    for status, rows in scores.groupby("final_outcome"):
        got = client.get("/v1/sites", params={"status": status, "limit": 5}).json()
        assert got["total"] == len(rows)
    assert client.get("/v1/sites", params={"status": "all", "limit": 1}).json()["total"] == len(
        scores
    )
    recent = client.get("/v1/sites", params={"sort": "recent", "limit": 40}).json()["items"]
    dates = [i["received"] for i in recent]
    assert dates == sorted(dates, reverse=True)
    low = client.get("/v1/sites", params={"sort": "odds_low", "limit": 40}).json()["items"]
    odds = [i["p_approval"] for i in low]
    assert odds == sorted(odds)
    word = str(scores["description"].iloc[0]).split()[0]
    hits = client.get("/v1/sites", params={"q": word, "limit": 40}).json()
    text = scores["description"].fillna("") + " " + scores["app_id"]
    assert hits["total"] == int(text.str.contains(word, case=False, regex=False).sum())
    full = scores.set_index("app_id")["description"].fillna("")
    assert all(word.lower() in (full[i["app_id"]] + i["app_id"]).lower() for i in hits["items"])


# ------------------------------------------------------------------ the memo and the workbook
def test_memo_shows_the_same_numbers(
    client: TestClient, scores: pd.DataFrame, defaults: dict[str, Any]
) -> None:
    pypdf = pytest.importorskip("pypdf")
    site = _sample_sites(scores)[0]
    body = {**defaults, "site_id": site, "size_to_site": True, "paths": 1000}
    pdf = client.post("/v1/report", json=body)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    text = " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf.content)).pages)
    text = re.sub(r"\s+", " ", text)
    u = client.post("/v1/underwrite", json=body).json()
    from planning_alpha.api.labels import eur, pct

    assert pct(u["cases"]["weighted"]["irr"]) in text
    assert pct(u["planning"]["p_approval"], 0) in text
    if u["max_bid"] is not None:
        assert eur(u["max_bid"]) in text
    assert eur(u["effective_deal"]["price"]) in text


def test_workbook_downloads_and_round_trips(client: TestClient) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    r = client.get("/download/deal-engine.xlsx")
    assert r.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames
    up = client.post(
        "/v1/upload-assumptions",
        files={"file": ("deal.xlsx", r.content, "application/octet-stream")},
    )
    assert up.status_code == 200
    terms = up.json()
    assert terms["deal"]["price"] > 0
    assert terms["value_approved"] > 0


def test_one_row_and_one_answer_per_scheme(
    client: TestClient, raw_scores: pd.DataFrame, scores: pd.DataFrame
) -> None:
    """Every scheme id is unique once loaded, and every one of them can be priced."""
    state = app_module.state()
    assert not state.scores.index.duplicated().any()
    assert not state.features.index.duplicated().any()
    assert len(state.scores) == raw_scores["app_id"].nunique()
    repeated = raw_scores.loc[raw_scores["app_id"].duplicated(), "app_id"].unique()[:10]
    for app_id in [*repeated, *_sample_sites(scores)[:3]]:
        assert client.get(f"/v1/sites/{app_id}").status_code == 200
        assert client.post("/v1/underwrite", json={"site_id": app_id}).status_code == 200


def test_total_loss_reads_minus_100_percent(client: TestClient, scores: pd.DataFrame) -> None:
    """Paying far more than the site is worth loses all the equity: -100%, never blank."""
    site = _sample_sites(scores)[0]
    z = client.post("/v1/underwrite", json={"site_id": site, "size_to_site": True}).json()
    body = {
        "site_id": site,
        "deal": z["effective_deal"] | {"price": z["values"]["approved"] * 20},
        "value_approved": z["values"]["approved"],
        "value_refused": z["values"]["refused"],
        "paths": 1000,
    }
    u = client.post("/v1/underwrite", json=body).json()
    for case in ("approval", "refusal", "weighted"):
        assert u["cases"][case]["equity_out"] == 0
        assert u["cases"][case]["irr"] == -1.0
    s = client.post("/v1/simulate", json=body).json()["simulation"]
    assert s["irr_percentiles"]["p95"] == -1.0
    assert s["expected_irr"] == -1.0
    assert s["chance_of_loss"] == 1.0
