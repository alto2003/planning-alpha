# Decision log

One line per choice and why. Newest first.

| Date | Area | Decision | Why |
| --- | --- | --- | --- |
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
