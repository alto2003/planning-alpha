"""Every flow in the web app, in a real browser, checked against the API."""

from __future__ import annotations

import io
import math
import re
from typing import Any

import pytest

SETTLED = """() => {
  const busy = !document.querySelector('#sim-updating').hidden
    || document.querySelector('#sim-stats').textContent.includes('Working')
    || typeof S === 'undefined' || !S.under || !S.sim;
  return !busy;
}"""


def open_app(w: Any, base_url: str, path: str = "/") -> Any:
    page = w.page
    page.goto(base_url + path)
    page.wait_for_function("() => window.__atlasTest && window.__atlasTest.ready()")
    page.wait_for_function(SETTLED)
    return page


def settle(page: Any) -> None:
    page.wait_for_timeout(300)  # let debounced work start
    page.wait_for_function(SETTLED)
    page.wait_for_timeout(250)
    page.wait_for_function(SETTLED)


def fresh(page: Any, path: str = "/v1/underwrite") -> dict[str, Any]:
    """The API's answer for exactly the inputs the page holds now."""
    return dict(
        page.evaluate(
            """async (path) => (await fetch(path, {method: 'POST',
                 headers: {'Content-Type': 'application/json'},
                 body: JSON.stringify(S.req)})).json()""",
            path,
        )
    )


def pct(v: float | None, d: int = 1) -> str:
    if v is None:
        return "n/a"
    s = f"{abs(v) * 100:.{d}f}%"
    return ("−" if v < 0 else "") + s


def eur_m(v: float) -> str:
    a = abs(v)
    sign = "−" if v < 0 else ""
    if a >= 1e6:
        return f"{sign}€{a / 1e6:.{0 if a >= 1e8 else 2}f}m"
    if a >= 1e4:
        return f"{sign}€{round(a / 1e3):,}k"
    return f"{sign}€{round(a):,}"


def assert_page_matches_api(page: Any) -> dict[str, Any]:
    """What the calculator shows is the API's answer for the inputs on screen."""
    settle(page)
    u = fresh(page)
    assert page.evaluate("S.under.cases") == u["cases"]
    assert page.evaluate("S.under.max_bid") == u["max_bid"]
    assert page.inner_text("#calc-irr") == pct(u["cases"]["weighted"]["irr"])
    bid = page.inner_text("#bid-number")
    assert bid == ("No price works" if u["max_bid"] is None else eur_m(u["max_bid"]))
    price = page.input_value("#calc-price").replace(",", "")
    assert float(price) == pytest.approx(page.evaluate("S.req.deal.price"), abs=1)
    sim = fresh(page, "/v1/simulate")["simulation"]
    assert page.evaluate("S.sim.expected_irr") == sim["expected_irr"]
    return u


# ------------------------------------------------------------------ atlas
def test_atlas_loads_with_the_api_totals(make_page: Any, base_url: str) -> None:
    w = make_page()
    page = open_app(w, base_url)
    summary = page.evaluate("async () => (await (await fetch('/v1/map')).json()).summary")
    stats = page.inner_text("#atlas-stats")
    assert f"{summary['schemes']:,}" in stats
    assert f"{summary['homes']:,}" in stats
    assert f"{summary['waiting']:,}" in stats
    assert page.is_hidden("#atlas-fallback")
    assert "done" in page.get_attribute("#atlas-loading", "class")


def test_hover_and_click_hit_the_visible_ridge(make_page: Any, base_url: str) -> None:
    """Paint every ridge into an ID buffer the way the atlas draws them (back to front, each
    hiding what is behind it) and check the pointer picks the ridge you can actually see."""
    w = make_page()
    page = open_app(w, base_url)
    result = page.evaluate(
        """() => {
      const A = window.__atlasTest, v = A.view(), L = A.lines(), b = A.bbox();
      const c = document.createElement('canvas'); c.width = v.w; c.height = v.h;
      const g = c.getContext('2d', { willReadFrequently: true });
      g.imageSmoothingEnabled = false;
      const step = A.stepKm;
      for (let j = 0; j < L.length; j++) {
        for (const [x0, x1] of L[j].intervals) {
          const pts = [];
          for (let x = Math.ceil((x0 - b.minX) / step) * step + b.minX; x <= x1; x += step) {
            const y = A.curve(j, x); if (y != null) pts.push([v.ox + x * v.scale, y]);
          }
          if (pts.length < 2) continue;
          const id = j + 1;
          g.fillStyle = `rgb(${id & 255}, ${(id >> 8) & 255}, 7)`;
          g.beginPath(); g.moveTo(pts[0][0], A.base(j) + 2);
          pts.forEach(([x, y]) => g.lineTo(x, y - 3));
          g.lineTo(pts[pts.length - 1][0], A.base(j) + 2); g.closePath(); g.fill();
        }
      }
      const img = g.getImageData(0, 0, v.w, v.h).data;
      const idAt = (x, y) => {
        if (x < 0 || y < 0 || x >= v.w || y >= v.h) return -1;
        const i = (y * v.w + x) * 4;
        return img[i + 2] === 7 && img[i + 3] === 255 ? img[i] + (img[i + 1] << 8) - 1 : -1;
      };
      let agree = 0, total = 0;
      const wrong = [];
      for (let k = 0; k < 30000; k++) {
        const mx = Math.floor(Math.random() * v.w), my = Math.floor(Math.random() * v.h);
        const truth = idAt(mx, my);
        if (truth < 0) continue;
        // skip anti-aliased edges: the pixels around must belong to the same ridge
        const same = [[-1, 0], [1, 0], [0, -1], [0, 1]]
          .every(([dx, dy]) => idAt(mx + dx, my + dy) === truth);
        if (!same) continue;
        const hit = A.locate(mx, my);
        total += 1;
        if (hit && hit.j === truth) agree += 1;
        else if (wrong.length < 5) wrong.push([mx, my, truth, hit && hit.j]);
      }
      return { agree, total, wrong };
    }"""
    )
    assert result["total"] > 300
    assert result["agree"] / result["total"] > 0.995, result["wrong"]


def _open_card_on_biggest_peak(page: Any) -> dict[str, Any]:
    peak = page.evaluate("window.__atlasTest.peaks()[0]")
    page.mouse.click(peak["x"], peak["y"] + 8)
    page.wait_for_selector("#atlas-card:not([hidden])")
    return dict(page.evaluate("window.__atlasTest.selected()"))


def test_area_card_totals(make_page: Any, base_url: str) -> None:
    w = make_page()
    page = open_app(w, base_url)
    sel = _open_card_on_biggest_peak(page)
    m = page.evaluate("async () => await (await fetch('/v1/map')).json()")
    area = page.evaluate("window.__atlasTest.areaKm")
    rows = [r for r in m["rows"] if math.hypot(r[2] - sel["x"], r[3] - sel["y"]) <= area]
    homes = sum(r[4] for r in rows)
    weighted = sum(r[4] * r[5] for r in rows) / homes
    assert (
        page.inner_text("#ac-title")
        == f"{len(rows)} scheme{'s' if len(rows) > 1 else ''}, {homes:,} homes"
    )
    assert page.inner_text("#ac-p") == f"{round(weighted * 100)}%"
    waiting = sum(1 for r in rows if m["statuses"][r[6]] == "pending")
    assert f"{waiting} of {len(rows)}" in page.inner_text("#ac-facts")
    biggest = max(rows, key=lambda r: r[4])
    first = page.inner_text("#ac-list li:first-child")
    assert f"{biggest[4]:,} homes" in first


def test_card_button_underwrites_that_scheme_sized_to_it(make_page: Any, base_url: str) -> None:
    w = make_page()
    page = open_app(w, base_url)
    before = page.evaluate("S.req.site_id")
    _open_card_on_biggest_peak(page)
    label = page.inner_text("#ac-go")
    page.click("#ac-go")
    page.wait_for_function("document.body.dataset.view === 'underwrite'")
    settle(page)
    site = page.evaluate("S.site")
    assert page.evaluate("S.req.site_id") == site["app_id"] != before
    if "waiting" in label:
        assert site["status"] == "pending"
    detail = page.evaluate(
        "async (id) => await (await fetch('/v1/sites/' + id)).json()", site["app_id"]
    )
    z = page.evaluate("S.sizing")
    assert z["units"] == detail["units"]
    assert page.evaluate("S.req.value_approved") == z["units"] * z["value_per_home"]
    assert page.evaluate("S.req.deal.price") == z["deal"]["price"]
    note = page.inner_text("#site-note")
    assert f"{detail['units']:,} homes" in note
    ref = site["app_id"].split("/", 1)[1]
    assert page.inner_text("#site-meta").endswith(ref)
    assert_page_matches_api(page)


def test_atlas_filter_waiting(make_page: Any, base_url: str) -> None:
    w = make_page()
    page = open_app(w, base_url)
    page.click("[data-atlas-filter=pending]")
    page.wait_for_timeout(2600)
    page.wait_for_function("() => window.__atlasTest.ready()")
    sel = _open_card_on_biggest_peak(page)
    assert sel["rows"] >= 1
    facts = page.inner_text("#ac-facts")
    n = int(re.search(r"(\d+) of (\d+)", facts).group(2))  # type: ignore[union-attr]
    assert f"{n} of {n}" in facts  # every scheme shown is waiting


# ------------------------------------------------------------------ underwrite
def test_site_list_filters_sort_search_and_pick(make_page: Any, base_url: str) -> None:
    w = make_page()
    page = open_app(w, base_url, "/#underwrite")
    for status in page.eval_on_selector_all("#site-status option", "o => o.map(x => x.value)"):
        page.select_option("#site-status", status)
        page.wait_for_timeout(400)
        total = page.evaluate(
            "async (s) => (await (await fetch('/v1/sites?status=' + s + '&limit=1')).json()).total",
            status,
        )
        assert page.evaluate("S.total") == total
    page.select_option("#site-status", "all")
    for sort in ("recent", "odds_high", "odds_low", "size"):
        page.select_option("#site-sort", sort)
        page.wait_for_timeout(400)
    page.select_option("#site-sort", "size")
    page.wait_for_timeout(400)
    units = page.evaluate("S.sites.map(s => s.units)")
    assert units == sorted(units, reverse=True)
    page.click("#site-more")
    page.wait_for_function("S.sites.length > 40 || S.sites.length === S.total")
    word = page.evaluate("S.sites[0].description.split(' ')[0]")
    page.fill("#site-q", word)
    page.wait_for_timeout(900)
    api = page.evaluate(
        """async (q) => (await (await fetch('/v1/sites?status=all&sort=size&limit=40&q='
             + encodeURIComponent(q))).json())""",
        word,
    )
    assert page.evaluate("S.total") == api["total"]
    assert page.evaluate("S.sites.map(s => s.app_id)") == [i["app_id"] for i in api["items"]]
    page.click(".site-row[data-id] >> nth=0")
    settle(page)
    assert page.evaluate("S.req.site_id") == page.evaluate("S.sites[0].app_id")
    assert_page_matches_api(page)
    page.click("#custom-site")
    settle(page)
    assert page.evaluate("S.req.site_id") is None
    assert "not on the register" in page.inner_text("#site-title")
    # your own site starts from the default deal, not the last scheme's size
    defaults = page.evaluate("S.defaults")
    assert page.evaluate("S.req.deal.price") == defaults["deal"]["price"]
    assert page.evaluate("S.req.value_approved") == defaults["value_approved"]
    assert_page_matches_api(page)


def test_every_deal_term_recomputes(make_page: Any, base_url: str) -> None:
    w = make_page()
    page = open_app(w, base_url, "/#underwrite")
    page.evaluate("document.querySelectorAll('#terms details').forEach(d => d.open = true)")
    fields = page.eval_on_selector_all(
        "#terms input[data-k]:not([disabled])",
        "els => els.map(e => ({id: e.id, k: e.dataset.k, t: e.dataset.t,"
        " min: e.dataset.min, max: e.dataset.max}))",
    )
    assert len(fields) >= 15
    for f in fields:
        current = page.evaluate("(k) => k.split('.').reduce((o, p) => o[p], S.req)", f["k"])
        if f["t"] == "eur":
            new = str(round(current * 1.1 + 1000))
        elif f["t"] == "pct":
            hi = float(f["max"] or 100)
            new = str(round(min(hi, current * 100 + 1), 2))
        else:
            lo, hi = int(f["min"] or 0), int(f["max"] or 10**6)
            new = str(min(hi, max(lo, int(current) + 1)))
        page.fill(f"#{f['id']}", new)
        settle(page)
        assert page.get_attribute(f"#{f['id']}", "aria-invalid") == "false", f
        assert_page_matches_api(page)
    # a bad value is flagged and sends nothing
    sent = len(w.requests)
    page.fill("#f-deal-ltv", "250")
    page.wait_for_timeout(600)
    assert page.get_attribute("#f-deal-ltv", "aria-invalid") == "true"
    assert page.inner_text("#terms-status")
    assert len(w.requests) == sent
    page.fill("#f-deal-ltv", "55")
    settle(page)
    assert_page_matches_api(page)


def test_odds_sale_month_reset_use_bid_and_rerun(make_page: Any, base_url: str) -> None:
    w = make_page()
    page = open_app(w, base_url, "/#underwrite")
    page.click("[data-odds=own]")
    page.fill("#f-p-approval", "50")
    settle(page)
    assert page.evaluate("S.under.planning.p_approval") == 0.5
    assert "50%" in page.inner_text("#calc-steps")
    assert_page_matches_api(page)
    page.click("[data-odds=model]")
    settle(page)
    assert page.evaluate("S.req.p_approval") is None
    page.click("[data-sale=fixed]")
    page.fill("#f-deal-hold_periods", "40")
    settle(page)
    assert page.evaluate("S.under.deal.hold_months") == 40
    assert_page_matches_api(page)
    page.click("[data-sale=auto]")
    settle(page)
    sized_price = page.evaluate("S.sizing && S.sizing.deal.price")
    page.fill("#calc-price", "12,345,000")
    settle(page)
    assert page.evaluate("S.req.deal.price") == 12_345_000
    assert "your edits" in page.inner_text("#site-note")
    page.click("#reset-terms")
    settle(page)
    if sized_price:
        assert page.evaluate("S.req.deal.price") == sized_price
    u = assert_page_matches_api(page)
    if u["max_bid"] is not None and abs(u["max_bid"] - u["deal"]["price"]) >= 1000:
        page.click("#use-bid")
        settle(page)
        u = assert_page_matches_api(page)
        assert u["cases"]["weighted"]["irr"] == pytest.approx(u["target_irr"], abs=0.003)
    seed = page.evaluate("S.req.seed")
    hist = page.evaluate("S.sim.multiple_histogram.counts")
    page.click("#rerun")
    settle(page)
    assert page.evaluate("S.req.seed") != seed
    assert page.evaluate("S.sim.multiple_histogram.counts") != hist
    assert_page_matches_api(page)


def test_rapid_edits_end_on_the_last_value(make_page: Any, base_url: str) -> None:
    w = make_page()
    page = open_app(w, base_url, "/#underwrite")
    box = page.locator("#calc-price")
    for v in ("9000000", "10000000", "11000000", "12500000"):
        box.fill(v)
        page.wait_for_timeout(60)
    settle(page)
    assert page.evaluate("S.req.deal.price") == 12_500_000
    assert page.evaluate("S.under.deal.price") == 12_500_000
    assert_page_matches_api(page)


def test_memo_excel_download_and_upload(make_page: Any, base_url: str, tmp_path: Any) -> None:
    pypdf = pytest.importorskip("pypdf")
    openpyxl = pytest.importorskip("openpyxl")
    w = make_page()
    page = open_app(w, base_url, "/#underwrite")
    with page.expect_download() as d:
        page.click("#download-memo")
    pdf = tmp_path / "memo.pdf"
    d.value.save_as(pdf)
    text = " ".join(p.extract_text() for p in pypdf.PdfReader(str(pdf)).pages)
    assert pct(page.evaluate("S.under.cases.weighted.irr")) in re.sub(r"\s+", " ", text)
    with page.expect_download() as d:
        page.click("text=Excel model")
    xlsx = tmp_path / "model.xlsx"
    d.value.save_as(xlsx)
    assert openpyxl.load_workbook(io.BytesIO(xlsx.read_bytes())).sheetnames
    page.set_input_files("#upload-xlsx", str(xlsx))
    page.wait_for_function("document.querySelector('#toast').textContent.length > 0")
    settle(page)
    assert_page_matches_api(page)


def test_slow_start_keeps_the_site_picked_in_the_atlas(make_page: Any, base_url: str) -> None:
    """Clicking a scheme on the map before the list finishes loading must not be undone."""
    w = make_page()
    page = w.page

    def slow(route: Any) -> None:
        page.wait_for_timeout(2500)
        route.continue_()

    page.route("**/v1/sites?*", slow)
    page.goto(base_url + "/")
    page.wait_for_function("() => window.__atlasTest && window.__atlasTest.ready()")
    _open_card_on_biggest_peak(page)
    page.click("#ac-go")
    picked = page.evaluate("S.site && S.site.app_id")
    page.wait_for_function(SETTLED, timeout=30_000)
    page.wait_for_timeout(3000)
    assert page.evaluate("S.req.site_id") == picked
    page.unroute("**/v1/sites?*")


# ------------------------------------------------------------------ other views, themes, mobile
def test_model_report_and_method(make_page: Any, base_url: str) -> None:
    w = make_page()
    page = open_app(w, base_url)
    page.click("#tab-models")
    page.wait_for_function("document.querySelector('#view-models').innerText.length > 400")
    report = page.evaluate("async () => await (await fetch('/v1/model-report')).json()")
    text = page.inner_text("#view-models")
    auc = report["approval"]["test"]["auc"]
    assert f"Ranks correctly\n{round(auc * 100)}%" in text
    page.click("#tab-method")
    page.wait_for_timeout(500)
    assert len(page.inner_text("#view-method")) > 400
    page.click("#tab-atlas")
    page.wait_for_timeout(500)
    assert page.evaluate("document.body.dataset.view") == "atlas"


def test_themes_and_reduced_motion(make_page: Any, base_url: str) -> None:
    for scheme in ("light", "dark"):
        w = make_page(color_scheme=scheme, reduced_motion="reduce")
        page = open_app(w, base_url, "/#underwrite")
        for choice in ("dark", "light", "auto"):
            page.click(f"[data-theme-choice={choice}]")
            page.wait_for_timeout(150)
        assert_page_matches_api(page)


def test_mobile_layout_has_no_sideways_scroll(make_page: Any, base_url: str) -> None:
    w = make_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    page = open_app(w, base_url, "/#underwrite")
    for jump in page.eval_on_selector_all(
        ".mobile-nav [data-jump]", "b => b.map(x => x.dataset.jump)"
    ):
        page.click(f".mobile-nav [data-jump='{jump}']")
        page.wait_for_timeout(400)
    for view in ("underwrite", "models", "method", "atlas"):
        page.click(f"#tab-{view}")
        page.wait_for_timeout(600)
        wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        assert wide <= 1, f"{view} scrolls sideways by {wide}px"
    pill = page.evaluate(
        "(() => { const p = document.querySelector('.tab-pill').getBoundingClientRect(),"
        " t = document.querySelector('[role=tab][aria-selected=true]').getBoundingClientRect();"
        " return [Math.round(p.left - t.left), Math.round(p.width - t.width)]; })()"
    )
    assert [abs(v) <= 1 for v in pill] == [True, True]


_BOX = (
    "e => { const r = e.getBoundingClientRect();"
    " return {top: r.top, bottom: r.bottom, shown: getComputedStyle(e).display !== 'none'}; }"
)
_CLICKABLE = (
    "id => { const r = document.getElementById(id).getBoundingClientRect();"
    " const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
    " return !!e && !!e.closest('#' + id); }"
)


@pytest.mark.parametrize(
    "size",
    [(1280, 600), (1366, 650), (1440, 790), (1536, 730), (1920, 960), (375, 667)],
    ids=lambda s: f"{s[0]}x{s[1]}",
)
def test_atlas_panels_fit_laptop_and_phone_screens(
    make_page: Any, base_url: str, size: tuple[int, int]
) -> None:
    """Nothing on the map page overlaps, and both Underwrite buttons can be clicked."""
    width, height = size
    phone = width <= 920
    w = make_page(viewport={"width": width, "height": height}, is_mobile=phone, has_touch=phone)
    page = open_app(w, base_url)
    intro = page.eval_on_selector(".atlas-intro", _BOX)
    legend = page.eval_on_selector(".atlas-legend", _BOX)
    if legend["shown"]:
        assert intro["bottom"] + 8 <= legend["top"], "intro card runs into the colour key"
    assert page.evaluate(_CLICKABLE, "atlas-start"), "'Underwrite a site' is covered or off screen"
    _open_card_on_biggest_peak(page)
    page.wait_for_timeout(400)
    card = page.eval_on_selector("#atlas-card", _BOX)
    filters = page.eval_on_selector(".atlas-controls", _BOX)
    assert card["bottom"] <= height
    if not phone:
        assert card["bottom"] + 8 <= filters["top"], "card covers the filters"
    assert page.evaluate(_CLICKABLE, "ac-go"), "the card's Underwrite button is hidden"
