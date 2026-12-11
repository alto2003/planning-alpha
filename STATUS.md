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

## 📊 Real data (artifacts branch, models 20261210-194239)
- 10,463 schemes of 10+ homes, 831,573 homes, 31 councils (each application counted once; models 20261211-110128).
- **Waiting = no decision yet and lodged in the last 3 years: 917 schemes, 56,391 homes.** 1,674 older schemes with no decision on record are shown as "No decision on record" (council data gaps, some from 2005), not as waiting.
- **Approval at filing:** text-aware logistic. Test AUC 0.693 (baseline 0.673), Brier 0.123, average band miss 1.5 pts (largest 5.2). Backtest: 81% predicted vs 83% actual.
- **Live odds** (further information requested): test AUC 0.743. 348 waiting schemes have live odds.
- **Map layers:** zoning in force at lodging known for 29% of schemes; 4% in an OPW flood extent; 47% on the 2026 RZLT map (site fact only).
- **Timing: needs work.** Before the fix, decades-long fake waits slowed the model so it happened to match 2025-26 data. Without them it predicts decisions faster than seen for 2025-26 schemes (12 months: 78% predicted vs 64% observed); concordance 0.56. Next: calibrate timing to the latest decisions, as done for approval odds (do not pick a training window by looking at the test years).

## ⏭ Next (needs Anmol)
1. **Release:** GitHub → Releases → Draft a new release → tag `v1.0.0` on `main` → paste CHANGELOG 1.0.0 → attach `excel/planning_alpha_deal_engine.xlsx`. (This workspace may not create releases or push tags.)
2. **Go live:** add `GCP_PROJECT` + `GCP_SA_KEY` secrets, create the Artifact Registry repo (runbook §9), run "Release and deploy".
3. Hand-label `units_handcheck.csv` (200 rows); private beta with 3–5 testers; one outside review.

## 🔬 Model ideas still open
- Zoning covers 29% of schemes: more councils' expired plans on MyPlan would lift it.
- Agent/applicant type is personal data: do not use.
- Pre-planning meeting flags; PostGIS for faster joins once layers grow.

## ▶ How to resume
```bash
git clone https://github.com/alto2003/planning-alpha && cd planning-alpha
pip install -e ".[dev]" && make check
git fetch origin artifacts && git worktree add ../pa-artifacts origin/artifacts   # real models
PA_ARTIFACTS=../pa-artifacts uvicorn planning_alpha.api.app:app --port 8080
```
