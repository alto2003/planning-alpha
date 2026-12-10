# 📍 Build status (handoff file)

Updated after every finished step. If a session stops, start here.

## ✅ Done (v1.0.0)
| Phase | What | Where |
|---|---|---|
| 0 | Data pipeline, validation, weekly job on GitHub (real national data downloads fine) | `pipeline/`, `.github/workflows/weekly-data.yml` |
| 1 | Excel deal engine tied to Python to the euro | `excel/`, `engine/` |
| 2 | Feature table, no look-ahead (tested) | `features/` |
| 3 | Approval model (logistic vs boosting, calibrated) + walk-forward backtest | `models/approval.py`, `models/backtest.py` |
| 4 | Timing model (Cox + Kaplan-Meier) | `models/timing.py` |
| 5 | Monte Carlo with sell/appeal/redesign choice, LP/GP per path | `engine/simulate.py` |
| 6 | API + web app (ridgeline Atlas, calculator, model report, IC memo PDF, Excel upload) | `api/` |
| 7 | Load test (p95 0.85 s at 20 users), container + pip-audit + gitleaks in CI | `scripts/load_test.py`, `ci.yml` |
| 8 | Dockerfile, release + Cloud Run deploy workflow, docs, CHANGELOG | `Dockerfile`, `deploy.yml`, `docs/` |

## 🔨 In progress
- First real-data model build on GitHub → `artifacts` branch. Check `manifest.json` there for real metrics and quality checks.

## ⏭ Next
1. Read real metrics; tune models if quality checks fail (they are shown honestly in the app either way).
2. Tag `v1.0.0` → GitHub release; add GCP secrets to deploy to Cloud Run (docs/runbook.md §9).
3. Hand-label `units_handcheck.csv` (200 rows) for the unit-parser quality gate.

## ▶ How to resume
```bash
git clone https://github.com/alto2003/planning-alpha && cd planning-alpha
pip install -e ".[dev]" && make check
git fetch origin artifacts && git worktree add ../pa-artifacts origin/artifacts   # real models
PA_ARTIFACTS=../pa-artifacts uvicorn planning_alpha.api.app:app --port 8080
```
