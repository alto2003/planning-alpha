# 📍 Build status (handoff file)

Updated after every finished step. If a session stops, start here.

## ✅ Done
| Phase | What | Where |
|---|---|---|
| 0 | Data pipeline: download, no personal data, validation, profile | `src/planning_alpha/pipeline/` |
| 1 | Excel deal engine (6,126 formulas, 0 errors) tied to Python to the euro | `excel/`, `src/planning_alpha/engine/` |
| 2 | Feature table, one row per scheme, no look-ahead (tested) | `src/planning_alpha/features/` |
| 3 | Approval model: candidates compete on unseen years, calibrated | `src/planning_alpha/models/approval.py` |
| 4 | Timing model: Cox + Kaplan-Meier, censoring handled | `src/planning_alpha/models/timing.py` |
| 5 | Monte Carlo: outcome, timing, exit price, sell/appeal/redesign choice, LP/GP on every path | `src/planning_alpha/engine/simulate.py` |
| 7a | One-command build + walk-forward backtest | `src/planning_alpha/build.py`, `models/backtest.py` |

## 🔨 In progress
- Phase 6: FastAPI app + web page + PDF IC memo (`src/planning_alpha/api/`)

## ⏭ Remaining, in order
1. Phase 6 API + UI + memo, tests
2. Model tournament: add Weibull/log-normal timing models and pick by held-out score
3. Real data: weekly-data workflow on GitHub → download artifact → `pa build` → real metrics
4. Phase 7: load test, pip-audit + gitleaks in CI
5. Phase 8: Dockerfile, deploy + release workflows, CHANGELOG, docs, v1.0.0 tag

## ▶ How to resume
```bash
git clone https://github.com/alto2003/planning-alpha && cd planning-alpha
pip install -e ".[dev]" && make check     # all tests must pass
pa build --synthetic --out artifacts       # demo build in ~5 s
gh run list                                # latest weekly data run
```
