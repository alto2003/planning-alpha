# Decision log

One line per choice and why. Newest first.

| Date | Area | Decision | Why |
| --- | --- | --- | --- |
| 2026-12-18 | Deploy | On Render the app pings its own public health address every 10 minutes (RENDER_EXTERNAL_URL; off with PA_KEEP_AWAKE=0) | The free instance sleeps after 15 idle minutes and on 18 Dec failed to wake (502 until a manual redeploy). A scheduled GitHub Action would use up the private repo's free Actions minutes; one always-on free service stays inside Render's 750 free hours a month |
| 2026-12-18 | Web | Map panels sized for laptop screens: the intro card shrinks below 880 px and 760 px of height, the scheme card stops above the filters and scrolls its middle, so both Underwrite buttons stay in view | At 1440x790 and smaller the intro ran into the colour key and the card's button fell off the screen |
| 2026-12-11 | Engine | Picking a site sizes the deal to it: value with planning = homes x EUR 60k (Greater Dublin Area) or EUR 46k (rest of Ireland); price, fees, planning spend, value if refused and appeal/redesign costs keep their ratio to it in the default deal (appeal and redesign floors EUR 25k / EUR 50k) | A 1,043-home scheme priced like an 86-home one made picking a site look like nothing happened. Per-home values: SCSI Real Cost of New Housing Delivery 2023 (land about 13% of a EUR 461k GDA / EUR 354k North-West home); SCSI 2025 apartments, up to EUR 65k a unit |
| 2026-12-11 | Data | One row per application: a decided outcome beats waiting beats no record, then the latest decision, then the first listed | The council feed lists some multi-part sites more than once: 36 applications appeared 81 times, overcounting 45 schemes and crashing every lookup of them (HTTP 500) |
| 2026-12-11 | Engine | A total loss reads -100%, not 'no IRR', in every case, the price curve, the delay cases and each simulated path | Blank IRRs read as a bug, and dropping total-loss paths made the IRR percentiles look better than they are |
| 2026-12-11 | Engine | Simulation IRRs: bracketed bisection then Illinois false position, each path compounded to its own last cash flow | Same answers to 1e-11, 5x faster, and no overflow or underflow at the ends of the bracket |
| 2026-12-11 | Web | The atlas picks the front-most ridge whose silhouette covers the pointer | Ridges hide what is behind them; the old nearest-line rule opened cards for hidden areas (a click on Dublin's peak opened Louth) |
| 2026-12-11 | Tests | Independent number audit (tests/audit) and a browser suite (tests/e2e) in CI | Every number is rebuilt from first principles; every flow runs in Chromium and fails on any console error |
| 2026-12-10 | Model | Calibration carries half of the latest yearly change in approval log-odds forward | Approval rose every year 2022-2026 (70% to 85%); an unadjusted model trails it. Weight 0.5 chosen on 2023 to 2024 before the 2025+ test years were seen; it cut the test decile gap and the backtest gap (3.6 to 1.4 points) |
| 2026-12-10 | Model | Deployed odds: slope from out-of-time refits, level matched to the latest fifth of decided schemes | The final model has already seen recent years, so an out-of-time intercept would double-count the catch-up |
| 2026-12-10 | Model | Separate "live" model with the further-information flag, used only for waiting schemes once FI is requested | FI is known weeks after lodging, so it cannot sit in the at-filing model; with it, test AUC is 0.74. "No FI yet" is not used: councils report it late |
| 2026-12-10 | Data | Zoning = the plan in force on the lodging date (current plus expired GZT plans) | Today's zoning reflects what got built, which would leak the outcome into older rows |
| 2026-12-10 | Data | RZLT map is a site fact only, not a model input | The 2026 map drops land that has since been developed, so it encodes past outcomes |
| 2026-12-10 | Data | Flood zones from OPW extents (A = 1 in 100 river or 1 in 200 sea, B = 1 in 1000) | Physical hazard with no look-ahead; mirrors the Planning System and Flood Risk Management Guidelines. Non-commercial licence |
| 2026-12-10 | Data | Location = point geometry in ITM (EPSG:2157) | The national layer's `ITMEasting`/`ITMNorthing` attributes are empty for all 515,083 rows |
| 2026-12-10 | Data | "Appealed" needs a case number with 4+ digits, or a real appeal decision | 493,154 rows hold a blank reference; others hold placeholders like `PL06D.` |
| 2026-12-10 | Models | Approval: logistic vs gradient boosting, chosen by Brier score on the year after training; final refit on all years with out-of-time calibration | Honest out-of-sample choice, and the deployed model still learns the post-June-2025 regime |
| 2026-12-10 | Models | Timing: Cox proportional hazards with censoring; constant columns dropped before fitting | Pending and withdrawn cases carry information; ignoring them flatters slow councils |
| 2026-12-10 | Engine | Default sale month = lodging + expected decision + months to sell | A fixed 30-month hold made the fixed view and the simulation disagree badly for sites near a decision |
| 2026-12-10 | Engine | Applications already lodged use the decision curve conditional on time already waited | A scheme 10 months in has a different clock from a new one |
| 2026-12-10 | Engine | IRR roots by Brent's method inside each bracketing grid cell | Same precision as bisection, 10x faster; underwriting fell from 0.39 s to 0.04 s |
| 2026-12-10 | Web | One FastAPI service serves the API and a no-build web app (plain HTML/CSS/JS) | Replaces the planned Next.js/Vercel front end: one container, one deploy, nothing to keep in sync |
| 2026-12-10 | Web | Atlas is a 2D ridgeline map, not a 3D city | Two 3D versions were tried and rejected as hard to read; ridgelines show density and odds at a glance and run on any device |
| 2026-12-10 | Web | Colour: moss = approval, heather = refusal, gorse = max bid; both themes pass colour-blind checks | One meaning per colour across every chart, table and the PDF |
| 2026-12-10 | Ops | Built models published to an `artifacts` branch by the weekly job | Small, no personal data, and reachable by the deploy job without cloud storage credentials |
| 2026-12-10 | Excel | Reverse underwriting interpolates over a 21-row price grid | Formula-only (no Goal Seek), so it updates live; Python solves exactly and the gap is tested (under EUR 2,000) |
| 2026-12-10 | Excel | Every input is a named cell (`Price`, `LoanToValue`, ...) | Formulas read like the logic; tests read the workbook by name, not by cell position |
| 2026-12-10 | Excel | Model runs monthly for 60 months; the brief's example is quarterly | Monthly is the Phase 1 spec. Monthly IRRs are within 0.5 points of the quarterly brief (31.7% vs 32.1% approved) |
| 2026-12-10 | Engine | Delay case = approved, sale `DelayMonths` later; not in the probability weighting | Shows the cost of planning delay on its own (12 months cuts approved IRR from 31.7% to 19.9%) before a timing model exists |
| 2026-12-10 | Engine | Reverse underwriting holds acquisition costs fixed in the brief's example, scales them by default | Matches the brief (EUR 7.50m at 15%); real stamp duty and fees move with price (EUR 7.53m) |
| 2026-12-10 | Engine | Probability-weighted IRR = IRR of the weighted cash flows | An average of IRRs has no cash meaning |
| 2026-12-10 | Engine | IRR returns "no IRR" with a reason when flows never change sign, and flags several roots | A wrong number is worse than no number |
| 2026-12-10 | Engine | Equity pays the planning spend and interest; the loan is 60% of price only | Matches lender practice for an acquisition loan; fixes the brief's original 2.28x |
| 2026-12-10 | Engine | European waterfall: return of capital, 8% compounding pref, 100% catch-up, 80/20; contributions earn pref from the next period | Common market terms; same timing rule in Excel and Python |
| 2026-12-10 | Data | Applicant names and addresses are never requested (explicit `outFields`), plus a name-pattern guard | GDPR: the product never needs to know who applied |
| 2026-12-10 | Data | Raw snapshots keep source values; only dates become UTC timestamps | "Snapshot before you transform": cleaning is a later, repeatable step |
| 2026-12-10 | Data | SHD polygons are reduced to an area-weighted ITM centroid | Spatial joins need a point; polygons are not needed for v1.0 |
| 2026-12-10 | Data | Decision text maps to 10 outcomes; "Withdrawn at ABP stage" is `appeal_withdrawn`, not `withdrawn` | The council decision stands when an appeal is withdrawn |
| 2026-12-10 | Data | Unit counts: council field when filled (>0), else parsed from text; parsed = max(stated total, sum of house/apartment parts) | Dún Laoghaire-Rathdown leaves the field blank; demolitions and non-residential units are skipped |
| 2026-12-10 | Stack | Python 3.12, src layout, ruff + mypy strict + pytest + hypothesis | One language end to end; strict checks catch errors before they reach numbers |
