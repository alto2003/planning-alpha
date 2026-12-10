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

## 📊 Real data (artifacts branch, built 10 Dec 2026, models 20261210-184353)
- 10,508 schemes of 10+ homes, 836,989 homes, 31 councils; 2,591 waiting for a decision.
- **Approval at filing:** text-aware logistic. Test AUC **0.693** (was 0.679; logistic baseline 0.673), Brier 0.123, average band miss **1.5 pts** (largest 5.2; chance alone moves a band up to 8). Backtest: 81% predicted vs 83% actual (gap 1.7 pts, was 3.6).
- **Live odds** (further information requested): test AUC **0.743**, passes the 0.70 check. Used for 637 waiting schemes.
- **Map layers:** GZT zoning in force at lodging known for 29% of schemes (86,530 current + 37,778 expired plan shapes); OPW flood extents (CFRAM river and coast, NIFM): 4% in a flood extent, 2% zone A; 2026 RZLT map: 47% (site fact only).
- Timing: share decided by 6/12/18 months within 3 pts of reality; concordance 0.56.
- Quality checks: at filing 1 of 3 approval checks pass (AUC 0.693 is just under 0.70; largest band 5.2 pts vs 5); live model passes AUC. Shown in the app, never hidden.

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
