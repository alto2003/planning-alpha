# Changelog

## [1.0.0] - 2026-12-10

First full build: data to models to deal engine to web app.

### Added
- **Data pipeline.** Weekly snapshot of the national planning register (about 510,000 applications, 31 councils) and the SHD cases, with no personal fields ever requested. Validation, Dublin profile and review files.
- **Excel deal engine.** Monthly model with 11 checks, tied to the Python engine to the euro.
- **Feature table.** One row per scheme of 10+ homes, built only from what was known on the day it was lodged (tested for look-ahead).
- **Approval model.** Logistic regression and gradient-boosted trees compete on a held-out year; the winner is refitted on all years and calibrated. Walk-forward backtest by quarter.
- **Timing model.** Cox survival model with Kaplan-Meier tables; waiting and withdrawn applications are censored, not dropped.
- **Simulation.** 10,000 futures in under 2 s: decision timing, outcome and exit price, with a sell/appeal/redesign choice after refusal. LP/GP waterfall on every path. Simulated max bid.
- **API.** FastAPI: sites, underwrite, simulate, max price, IC memo PDF, Excel upload, model report, map. Rate limits, size limits, security headers, gzip.
- **Web app.**
  - Ridgeline Atlas of Ireland.
  - Wise-style deal calculator with live max bid.
  - Light and dark glass themes.
  - Model report in plain English.
- **Ops.**
  - Dockerfile.
  - CI with lint, types, tests, a container smoke test, pip-audit and gitleaks.
  - Weekly job that trains on real data and publishes to the `artifacts` branch.
  - Release and Cloud Run deploy workflow.
  - Load test.

### Fixed (found on real data)
- Location now comes from the point geometry. The national layer leaves `ITMEasting`/`ITMNorthing` empty.
- "Appealed" needs a real case number. Councils fill the reference field with blanks and placeholders such as `PL06D.`.
- Impossible dates (years like 20201) become blank instead of crashing the download.
- Negative home counts (council typos) warn instead of failing validation.
