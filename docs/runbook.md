# Runbook

How to set up, run and fix Planning Alpha. Commands assume the repo root.

## 1. First-time setup (about 20 minutes)

1. Create a **private** GitHub repo called `planning-alpha` (no README, no licence).
2. From this folder:
   ```bash
   git init -b main
   git add .
   git commit -m "Phase 0 and Phase 1: pipeline, finance engine, Excel model"
   git remote add origin https://github.com/<your-username>/planning-alpha.git
   git push -u origin main
   ```
3. On GitHub, open **Actions**. The **CI** workflow runs on the push. It must go green.
4. Open **Actions > Weekly data snapshot > Run workflow** to run the data job once by hand.
   When it finishes, download the `snapshot-<run id>` artifact: it holds the Parquet files,
   manifests and the Dublin review files.
5. Phase 0 gate: the weekly job runs green twice (once by hand, once on the Monday schedule).

## 2. Long-term storage in Google Cloud Storage (optional, before launch)

Workflow artifacts are kept 90 days. Raw snapshots must be kept for good, because the planning
database only holds 10 years and old records drop off.

1. In Google Cloud, create a bucket, e.g. `planning-alpha-raw` (region `europe-west1`).
2. Create a service account with **Storage Object Admin** on that bucket only. Create a JSON key.
3. In GitHub: **Settings > Secrets and variables > Actions**, add:
   - `GCP_SA_KEY`: the whole JSON key
   - `GCS_BUCKET`: the bucket name
4. Set billing alerts at EUR 10 and EUR 20.

The upload steps switch on by themselves once `GCS_BUCKET` is set.

## 3. Running locally

```bash
pa download --source all     # writes data/raw/<source>/<YYYY-MM-DD>/
pa validate
pa profile                   # writes data/reports/
```

A full planning download is about 256 requests of 2,000 rows.

## 4. When the weekly job fails

The job opens a GitHub issue with a link to the run. The site keeps serving the last good snapshot.

| Symptom in the log | Likely cause | Fix |
| --- | --- | --- |
| `Gave up after 5 attempts` | Source server down or slow | Re-run later from the Actions tab |
| `server counted N rows but we got M` | Records changed mid-download | Re-run; if it repeats, compare manifests |
| `personal-data columns present` | Source added a personal field | Add it to `drop_fields` in `config/sources.yaml` |
| Schema check fails on `PlanningAuthority` | New or renamed council name | Update `PLANNING_AUTHORITIES` in `pipeline/schemas.py`; note it in the changelog |
| Schema check fails on a missing column | Source renamed a field | Update the schema and any code using the field; re-run from the raw snapshot |

## 5. Review files after each new snapshot

- `decision_review.csv`: filter `outcome = unknown`. Add a rule in `pipeline/decisions.py` and a
  test in `tests/pipeline/test_decisions.py` for each new wording.
- `units_agreement.csv`: the text parser should agree with councils that fill the unit count.
  If `exact_pct` for 10+ homes falls below about 90%, look at the misses before trusting parsed
  counts.
- `units_handcheck.csv`: fill `true_units_by_hand` for the 200 rows once (Phase 2 gate).

## 6. Changing the Excel model

1. Edit inputs in Excel (yellow cells only) and save, so Excel stores the results.
2. Run `pytest tests/engine/test_excel_tieout.py`. It reruns the Python engine on the workbook's
   inputs and must match.
3. If you change formulas or layout, change `excel/build_deal_engine.py` too, rebuild with
   `make excel`, open and save in Excel, and run the tests.
