# Licence log

Check this before using any source in a paid feature. "To confirm" means not yet checked: do
not use commercially until it is.

| Source | Used for | Licence | Status | Attribution text | Notes |
| --- | --- | --- | --- | --- | --- |
| [National Planning Application Database](https://data.gov.ie/dataset/national-planning-applications) | Outcomes, dates, appeals, scheme size | CC BY 4.0 | Confirmed (data.gov.ie) | "Contains planning application data from the Department of Housing, Local Government and Heritage, licensed under CC BY 4.0." | Last 10 years only. Holds personal data we never request. |
| [SHD applications](https://data.gov.ie/dataset/strategic-housing-development-applications) | Schemes of 100+ homes, 2017–2022 | To confirm | To confirm | | Publisher says data is not guaranteed complete; invalid and withdrawn cases may be missing. |
| [MyPlan](https://www.myplan.ie/help/) | Zoning layers | Department terms | Confirmed | Credit the Department | Commercial use allowed; the data may not be further copyrighted without agreement. |
| [GZT Current Plan](https://data-housinggovie.opendata.arcgis.com/datasets/housinggovie::gzt-current-plan) and GZT Expired Plan | Zoning in force at lodging (model input, site fact) | CC BY 4.0 (open data portal) | Confirmed | "Contains Generalised Zoning data from the Department of Housing, Local Government and Heritage (MyPlan.ie), CC BY 4.0." | Some councils not yet supplied. |
| [RZLT final map for 2026](https://data.gov.ie/dataset/residential-zoned-land-tax-final-map-for-2026) | Site fact: on the serviced-land tax map | CC BY 4.0 | Confirmed (data.gov.ie) | "Contains Residential Zoned Land Tax map data from the Department of Housing, Local Government and Heritage, CC BY 4.0." | Shapes only; no owner fields requested. |
| [Property Price Register](https://propertypriceregister.ie/) | Sale comparables | To confirm | To confirm | | Not a price index; known errors; no floor area. |
| [RTB/ESRI Rent Index](https://rtb.ie/data-insights/rtb-research-reports/rtb-esri-rent-index/) | Rents | To confirm | To confirm | | Area averages only. |
| [SEAI BER data](https://www.seai.ie/ber/support-for-ber-assessors/ber-assessment-data) | Energy ratings | Registration terms | To confirm | | Full files are restricted (personal data). |
| [Valuation Office API](https://data.gov.ie/dataset/valuation-office-api) | Commercial property | CC BY 4.0 | Confirmed (data.gov.ie) | "Contains Tailte Éireann data, CC BY 4.0." | Revalued areas only; some property types withheld. |
| [PSRA Commercial Leases (Dublin CSVs)](https://data.gov.ie/dataset/dublin-commercial-lease-register) | Commercial rents | CC BY | Confirmed (data.gov.ie) | Credit the PSRA | Open CSVs stop at 2019. |
| [CSO PxStat](https://www.cso.ie/en/aboutus/whoweare/copyrightpolicy) | Demographics, housing | CC BY 4.0 | Confirmed | "Source: CSO" | |
| [OPW CFRAM river and coastal, and NIFM river flood extents](https://data.gov.ie/en_GB/dataset/cfram-river-flood-extents-current-scenario/resource/d4f4ee24-ef46-4e1a-bccc-a8f273fd5208) | Flood zone A/B (model input, site fact) | CC BY-NC-ND 4.0 | Confirmed | "Contains OPW flood map data, CC BY-NC-ND 4.0." | **No commercial use, no derivatives.** Portfolio version only; OPW says maps are not for single-property judgments. |
| [Natural Earth 1:10m land](https://www.naturalearthdata.com/about/terms-of-use/) (via the world-atlas npm package) | Island outline in the Atlas | Public domain | Confirmed | Not required ("Made with Natural Earth" welcome) | Reprojected to ITM by `scripts/make_ireland_outline.py` |
| [Mona Sans](https://github.com/github/mona-sans) | Typeface in the app and IC memo | SIL Open Font License 1.1 | Confirmed | Licence file shipped in `static/fonts/` | |
