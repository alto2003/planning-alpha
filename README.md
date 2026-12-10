# Planning Alpha

Prices Irish planning uncertainty into private-equity real-estate returns.

A site's value depends on a planning decision nobody knows yet. Planning Alpha estimates the chance of approval and when the decision lands, then runs the deal through debt, returns and an LP/GP waterfall to answer one question: **what is the most an investor should pay today?**

> All deal numbers in this repo are illustrative. Nothing here is planning, legal or investment advice.

## Status

| Phase | What | State |
| --- | --- | --- |
| 0 | Repo, CI, weekly snapshot job, decision map, Dublin data profile | Code done and tested; first live run pending (needs the GitHub repo) |
| 1 | Excel deal engine | Done: monthly model, 11 checks, tied to Python to the euro |
| 2 | Data pipeline (clean, join, features) | Not started |
| 3 | Approval model + V0 demo (14 Feb 2027) | Not started |
| 4 | Timing model | Not started |
| 5 | Python engine + simulation | Engine core done (cash flows, IRR, waterfall, reverse underwriting); simulation not started |
| 6–8 | API, web app, validation, release (2 May 2027) | Not started |

## Repo map

```
config/sources.yaml          public data sources and the personal fields never requested
src/planning_alpha/
  pipeline/arcgis.py         ArcGIS REST client: paging, retries, personal-data guard
  pipeline/download.py       dated Parquet snapshot + manifest per source
  pipeline/decisions.py      raw decision text -> granted / refused / split / withdrawn / ...
  pipeline/units.py          number of homes read from the description text
  pipeline/schemas.py        pandera rules a snapshot must pass
  pipeline/profile.py        Dublin profile and hand-review files
  engine/deal.py             monthly/quarterly deal ledger, scenarios, reverse underwriting
  engine/irr.py              IRR / XIRR that never returns a wrong number
  engine/waterfall.py        European waterfall: capital, 8% pref, catch-up, 80/20
  cli.py                     the `pa` command
excel/planning_alpha_deal_engine.xlsx   Phase 1 model (all formulas)
excel/build_deal_engine.py   rebuilds the workbook
tests/                       167 tests, incl. Excel tie-out on 3 deals and property-based checks
docs/                        runbook, decision log, licence log, data dictionary
.github/workflows/           CI on every push; weekly data snapshot (Mondays 06:00 UTC)
```

## Quick start

Needs Python 3.12 or newer.

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pa deal-example            # the corrected deal from the brief
pytest                     # all tests
```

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
