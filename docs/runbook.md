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

## 7. Models and the `artifacts` branch

The weekly job runs `pa build` after the download: features, both models, site scores and the backtest. It force-pushes the result to the `artifacts` branch (one commit, replaced weekly).

- Read `manifest.json` on that branch for the headline numbers and the quality checks.
- To rebuild locally from a snapshot: `pa build --root data/raw --out artifacts`.
- For the demo without data: `pa build --synthetic --out artifacts`.
- A quality check that fails does **not** stop the build. It is shown in the app's model report and the IC memo. Do not hide it.

## 8. Running the app

```bash
pa build --synthetic --out artifacts              # or copy the artifacts branch here
PA_ARTIFACTS=artifacts uvicorn planning_alpha.api.app:app --port 8080
open http://localhost:8080
```

| Setting | Default | Meaning |
| --- | --- | --- |
| `PA_ARTIFACTS` | `artifacts` | Folder with `manifest.json`, models and scores |
| `PA_DEMO_IF_EMPTY` | `1` | Build a synthetic demo at start-up if the folder is empty (the container sets 0) |
| `PA_RATE_LIMIT_PER_MIN` | `120` | Requests per minute per client; simulate, max price and memo count as 5 |

Load test (needs a running server): `python scripts/load_test.py http://localhost:8080`. The target is p95 under 2 s for `/v1/underwrite` with 20 users at once.

## 9. Release and deploy

1. Update `CHANGELOG.md`, then `git tag v1.0.0 && git push --tags`.
2. **Release and deploy** publishes a GitHub release with the Excel model attached.
3. It builds the container with the latest `artifacts` branch and smoke-tests it.
4. If these secrets exist it deploys to Cloud Run:

| Secret / variable | What |
| --- | --- |
| `GCP_PROJECT` (secret) | Google Cloud project id |
| `GCP_SA_KEY` (secret) | Service account JSON with Artifact Registry Writer and Cloud Run Admin |
| `GCP_REGION` (variable) | Optional, default `europe-west1` |

One-time setup: `gcloud artifacts repositories create planning-alpha --repository-format=docker --location=europe-west1`.

Without the secrets the workflow still builds and tests the image. Any container host works: `docker build -t planning-alpha . && docker run -p 8080:8080 planning-alpha`.


## 10. Hosting on Render

The app runs on Render as one Docker web service, set up by `render.yaml`.

1. Every weekly data run force-pushes the `live` branch: the code from `main` plus that week's
   models in `deploy/artifacts`. Render watches `live` and redeploys on each push, so the site
   picks up new data by itself every Monday. Run the weekly job once by hand (Actions ›
   Weekly data snapshot › Run workflow) to create `live` the first time.
2. In Render: New › Blueprint, connect the GitHub repo `alto2003/planning-alpha` (allow Render's
   GitHub app to see this private repo), pick `main` as the Blueprint branch and apply. Render
   reads `render.yaml` and creates the `planning-alpha` web service on the `live` branch.
3. Plan: free for now. One worker fits in 512 MB (about 425 MB with real models). It sleeps
   after 15 idle minutes, so the first visit after a quiet spell waits about a minute, and with
   0.1 CPU the simulation and memo take longer. Before launch, switch to Starter (`0.5c-512mb`,
   about $7 a month, never sleeps): change `plan` in `render.yaml`, or Settings › Instance Type
   in Render.
4. Region: Frankfurt (closest to Ireland). It cannot be changed after the service is created.
5. Check: open `https://<service>.onrender.com/v1/health`, then the home page. The Model report tab
   shows the model version, which should match the latest `artifacts` branch commit.
6. Custom domain (optional): Settings › Custom Domains in Render, then the DNS record it shows.

If a deploy fails, Render keeps serving the previous one. The deploy log is under the service's
Events tab; the usual cause is a failed weekly job, which also opens a GitHub issue.
