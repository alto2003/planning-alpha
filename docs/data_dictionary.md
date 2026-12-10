# Data dictionary

## Raw: `planning` snapshot

Source: National Planning Application Database, ArcGIS layer `IrishPlanningApplications/0`.
37 fields on the server; 34 kept. Meanings are as the field names state; confirm any that matter
against the source before modelling on them.

| Field | Type | Meaning | Notes |
| --- | --- | --- | --- |
| OBJECTID | integer | Row id on the server | Unique; used for paging |
| PlanningAuthority | text | Council that received the application | One of 31; checked by schema |
| ApplicationNumber | text | Council's reference | Unique within a council, not nationally |
| DevelopmentDescription | text | What is proposed | Source for parsed unit counts |
| DevelopmentAddress | text | Site address | Site, not applicant |
| DevelopmentPostcode | text | Eircode of the site | Often blank |
| ITMEasting, ITMNorthing | number | Site location, Irish Transverse Mercator (EPSG:2157), metres | |
| ApplicationStatus | text | Stage in the process | Council wording varies |
| ApplicationType | text | Permission, retention, outline... | |
| Decision | text | Council decision, as typed | Mapped by `pipeline/decisions.py` |
| LandUseCode | text | Land use category | |
| AreaofSite | number | Site area | Units not stated by source; check before use |
| NumResidentialUnits | integer | Number of homes | Blank in some councils (e.g. DLR) |
| OneOffHouse | text | Flag for a single house | |
| FloorArea | number | Floor area | Units not stated by source; check before use |
| ReceivedDate | timestamp (UTC) | Application received | Start of the timing clock |
| WithdrawnDate | timestamp (UTC) | Application withdrawn | |
| DecisionDate | timestamp (UTC) | Council decision made | |
| DecisionDueDate | timestamp (UTC) | Statutory due date | |
| GrantDate | timestamp (UTC) | Final grant | |
| ExpiryDate | timestamp (UTC) | Permission expires | Some far-future values (e.g. 9999) |
| AppealRefNumber | text | Appeal case reference | Blank if not appealed |
| AppealStatus | text | Appeal stage | |
| AppealDecision | text | Appeal outcome, as typed | Mapped with the same rules |
| AppealDecisionDate | timestamp (UTC) | Appeal decided | |
| AppealSubmittedDate | timestamp (UTC) | Appeal lodged | |
| FIRequestDate | timestamp (UTC) | Further information requested | Pauses the council clock |
| FIRecDate | timestamp (UTC) | Further information received | |
| LinkAppDetails | text | Link to the council's file | |
| OneOffKPI | text | As named by source | |
| ETL_DATE | timestamp (UTC) | When the source last loaded the row | |
| SiteId | text | As named by source | Candidate key for repeat applications on one site |
| ORIG_FID | integer | As named by source | |

**Never stored:** ApplicantForename, ApplicantSurname, ApplicantAddress.

## Raw: `shd` snapshot

Source: SHD applications made to An Bord Pleanála, ArcGIS layer `SHD_Applications/0` (polygons, ITM).

| Field | Type | Meaning |
| --- | --- | --- |
| OBJECTID | integer | Row id |
| ABPCASEID | text | Board case reference |
| DEVDESC | text | Development description |
| DEVADDRESS | text | Site address |
| LODGEDON | timestamp (UTC) | Lodged with the Board |
| DECISION | text | Board decision |
| DECIDED_ON | timestamp (UTC) | Decision date |
| LINKABPWEB | text | Link to the case |
| PLANINGATY | text | Planning authority area |
| CATEGORY | text | Case category |
| UPDATED_ON | timestamp (UTC) | Row last updated |
| Shape__Area, Shape__Length | number | Polygon size |
| itm_x, itm_y | number | Area-weighted centroid, ITM metres (added by us) |

## Derived (by `pipeline/profile.enrich`)

| Field | Values | How |
| --- | --- | --- |
| outcome | granted, refused, split, withdrawn, invalid, interim, appeal_withdrawn, none, other, unknown | `decisions.classify(Decision)` |
| appeal_outcome | same set | `decisions.classify(AppealDecision)` |
| units | integer or blank | Council count if > 0, else parsed from the description |
| units_source | field, parsed, missing | Where `units` came from |


The planning snapshot also carries **itm_x, itm_y**: the point geometry in ITM metres, added by us because the source's own coordinate fields are empty.

## Features: `artifacts/features/features.parquet`

One row per scheme of 10+ homes (student schemes excluded). Built by `features/build.py`. Every precedent feature counts only decisions made **before** the scheme was lodged.

| Field | Meaning |
| --- | --- |
| app_id | `<council>/<application number>` or `SHD/<case id>` |
| source | `council` or `shd` |
| council, description, units, units_source, x, y, received | From the snapshot (x, y in ITM metres) |
| final_outcome | granted, refused, split, withdrawn, invalid or pending (appeal wins when decided) |
| final_decision_date | Date of the final decision (blank unless decided) |
| approved | 1 granted or split, 0 refused, blank otherwise: the approval model's target |
| appealed, fi_requested | Went to appeal; further information was requested |
| is_apartment, is_house, btr, student, demolition, protected, mixed_use, tall, flood_text | Words found in the description (0/1) |
| post_reform | Lodged on or after 18 June 2025 (An Coimisiún Pleanála) |
| council_refusal_rate_3y | Council refusals in the 3 years before lodging, shrunk toward the national rate |
| local_refusal_rate_3y, local_decided_3y | Same within 1 km, and how many decisions that rests on |
| site_prior_apps, site_prior_refusal | Earlier applications, and any refusal, within 25 m |
| lrd, amend, retention, ext_duration, change_use, phase, care | More words found in the description (0/1): large-scale residential development, amendment, retention, extension of duration, change of use, a phase, nursing or older people's housing |
| storeys_max | Tallest storey count written in the description (blank if none) |
| log_desc_len | Log of the description's length in characters |
| log_density | Log of homes per hectare (blank when the site area is missing) |
| zone_gzt, zone_group | Development plan zoning (MyPlan GZT code) **in force on the lodging date**, and its group; `unknown` outside coverage or between plans |
| flood_zone, flood_a, flood_b | OPW flood extent the site sits in: A = 1 in 100 river or 1 in 200 sea, B = 1 in 1000; `none` outside; blank when the flood layers are missing |
| on_rzlt | 1 if the site is on the 2026 Residential Zoned Land Tax map. A site fact only, never a model input (the map postdates the decisions) |
| duration_months, event | Months from lodging to final decision (or to today / withdrawal when censored); 1 if decided |

## Site scores: `artifacts/site_scores.parquet`

Everything the app shows per scheme.

| Field | Meaning |
| --- | --- |
| p_approval | Best odds today: live odds for waiting schemes where the council asked for further information, otherwise at-filing odds |
| p_filing | Calibrated chance of planning from what was known at lodging |
| odds_basis | `filing` or `further_info` (which model gave p_approval) |
| p_decided_6m ... p_decided_24m | Chance the final decision has arrived by then |
| median_decision_months | Month by which half of similar schemes are decided |
| decision_cdf | JSON list: chance decided by month 0..60 |

## Other build outputs

| File | What |
| --- | --- |
| `models/approval/<version>/`, `models/approval_live/<version>/` and `models/timing/<version>/` | `model.joblib` plus `card.json` (metrics, quality checks, limits) |
| `backtest.json` | Walk-forward predicted vs actual approval by quarter |
| `manifest.json` | What was built, from which snapshot, headline metrics |
