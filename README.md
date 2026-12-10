# Planning Alpha

Prices Irish planning uncertainty into private-equity real-estate returns.

A site's value depends on a planning decision nobody knows yet. Planning Alpha estimates the chance of approval and when the decision lands, then runs the deal through debt, returns and an LP/GP waterfall to answer one question: **what is the most an investor should pay today?**

> All deal numbers in this repo are illustrative. Nothing here is planning, legal or investment advice.

## What's in v1.0

| Part | What it does |
| --- | --- |
| 🗺️ **Atlas** | Ridgeline map of every housing scheme in Ireland: ridge height = homes planned, colour = chance of planning. Click an area to see its schemes. |
| 🧮 **Underwrite** | Type a land price, see the odds-weighted return and the **max bid** for your target IRR. Approval odds, decision timing, returns if approved/refused, 5,000 simulated futures, LP/GP view. |
| 📄 **IC memo** | One-click PDF with the same numbers, written for an investment committee. |
| 📊 **Model report** | How good the models are on years they never saw, quality checks shown pass or fail. |
| 📗 **Excel deal engine** | The same deal maths in a formula-only workbook, tied to Python to the euro. Upload it to the app to load its assumptions. |

Light and dark themes, works on phones, no paid map service.

## How it works

1. **Data.** Weekly snapshot of the national planning register (~510,000 applications, 31 councils) plus fast-track SHD cases. Applicant names and addresses are never requested.
2. **Features.** One row per scheme of 10+ homes, using only what was known on the day it was lodged.
3. **Approval odds.** Two model types compete on a held-out year; the winner is refitted on all years and calibrated. Walk-forward backtest by quarter.
4. **Decision timing.** Survival model, with waiting and withdrawn cases kept (censored).
5. **Deal engine.** Monthly cash flows, debt, IRR/XIRR, European waterfall, reverse underwriting.
6. **Simulation.** Timing, outcome and exit price together, with the best of sell/appeal/redesign after a refusal.

## Repo map

```
config/sources.yaml            data sources and the personal fields never requested
src/planning_alpha/
  pipeline/                    download, validation, decision mapping, unit parsing, profile
  features/build.py            the feature table (no look-ahead)
  models/                      approval, timing, registry, walk-forward backtest
  engine/                      deal ledger, IRR, waterfall, Monte Carlo simulation
  api/                         FastAPI app, underwriting logic, IC memo, web app (static/)
  build.py                     `pa build`: features -> models -> site scores -> backtest
  synthetic.py                 made-up data in the real schema, for tests and the demo
excel/                         the Excel deal engine and its builder
scripts/                       load test, coastline builder
tests/                         221 tests: Excel tie-out, look-ahead, API, simulation golden tests
docs/                          runbook, decision log, licence log, data dictionary
.github/workflows/             CI, weekly data + model build, release and deploy
Dockerfile                     one container: API + web app
```

## Quick start

Needs Python 3.12 or newer.

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pa build --synthetic --out artifacts                   # demo models in about 5 s
PA_ARTIFACTS=artifacts uvicorn planning_alpha.api.app:app --port 8080
# open http://localhost:8080
pytest                                                 # all tests
```

With real data: `pa download --source all && pa build --root data/raw --out artifacts`, or check out the `artifacts` branch that the weekly job publishes.

`pa deal-example` prints:

```
Case                     Equity in   Equity back  Multiple      IRR
approval (55%)               5.40m        10.12m     1.87x    32.1%
refusal (45%)                5.40m         2.62m     0.49x   -28.3%
Probability-weighted         5.40m         6.75m     1.25x    10.5%
Max price for 15% (costs fixed at EUR 0.5m): EUR 7.50m
```

## Getting the data

```bash
pa download --source all     # ~510,000 planning records + SHD cases -> data/raw/<source>/<date>/
pa validate                  # schema checks; non-zero exit if anything fails
pa profile                   # Dublin profile + review files -> data/reports/
```

Applicant names and addresses are never requested from the server, and a name check refuses any personal-looking field before data is saved. `data/` is git-ignored.

Review after the first run:

- `data/reports/decision_review.csv`: every raw decision string with its mapped outcome. Fix any `unknown` rows in `pipeline/decisions.py`.
- `data/reports/units_handcheck.csv`: 200 Dublin rows to label by hand (Phase 2 gate).
- `data/reports/units_agreement.csv`: how often the text parser matches councils that do fill the unit count.

## The Excel model

Open `excel/planning_alpha_deal_engine.xlsx`. Change only yellow cells with blue text on **Inputs**; the **Checks** sheet must say `ALL PASS`. Every input has a name used in formulas (`=Price*LoanToValue`), so each formula reads like the logic it implements.

`tests/engine/test_excel_tieout.py` reads the workbook's inputs and results and checks the Python engine gives the same answers to the euro. If you change inputs, save in Excel (so results are stored) and run `pytest`.

## Checks

```bash
make check       # ruff lint + format check, mypy (strict), pytest with coverage
```

CI runs the same on every push.

## Licences

Planning data: CC BY 4.0, Department of Housing, Local Government and Heritage. See `docs/licence_log.md` for every source and its terms before any commercial use.
