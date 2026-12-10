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
