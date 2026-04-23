# Team C — Frozen Tool Inventory
Version: Sprint4_Frozen_23Tools_v1
Freeze Date: 2026-04-16
Server File: server/nd_gain_mcp_server.py

## Core Data Tools

1. **lookup_iso3**
- Layer: Core Data
- Purpose: Resolve country name to ISO3
- Main parameters: country
- Output: single country + ISO3 mapping
- Testing priority: High

2. **get_indicator_value**
- Layer: Core Data
- Purpose: Return one indicator value for one country and year
- Main parameters: iso3, year, indicator
- Output: single structured value record
- Testing priority: High

3. **get_indicator_timeseries**
- Layer: Core Data
- Purpose: Return year-by-year series for one country and indicator
- Main parameters: iso3, indicator, start_year, end_year
- Output: ordered time series
- Testing priority: High

4. **compare_countries_indicator**
- Layer: Core Data
- Purpose: Compare multiple countries on one indicator in one year
- Main parameters: iso3_list, year, indicator
- Output: per-country comparison list
- Testing priority: High

5. **top_countries_by_indicator**
- Layer: Core Data
- Purpose: Rank countries by indicator for a year
- Main parameters: year, indicator, top_n, ascending
- Output: ranked result list
- Testing priority: High

6. **get_country_breakdown**
- Layer: Core Data
- Purpose: Return country breakdown for one year, optionally by category
- Main parameters: iso3, year, category
- Output: list of indicators/categories
- Testing priority: High

7. **get_indicator_rank**
- Layer: Core Data
- Purpose: Return global rank and percentile for one country on an indicator
- Main parameters: iso3, year, indicator
- Output: rank + percentile context
- Testing priority: High

8. **list_indicators**
- Layer: Core Data
- Purpose: Return valid indicator names with optional filters
- Main parameters: dimension, sector
- Output: flat list + grouped indicator metadata
- Testing priority: Very High

## Analytical Tools

9. **get_most_vulnerable_countries**
- Layer: Analytics
- Purpose: Return highest-vulnerability countries for a year
- Main parameters: year, top_n
- Output: ranked country list
- Testing priority: High

10. **get_high_risk_countries**
- Layer: Analytics
- Purpose: Return countries with high vulnerability and low readiness
- Main parameters: year, threshold_vulnerability, threshold_readiness, top_n
- Output: filtered high-risk list
- Testing priority: High

11. **get_top_improvers_by_indicator**
- Layer: Analytics
- Purpose: Return countries with largest positive change over time
- Main parameters: indicator, start_year, end_year, top_n
- Output: ranked improvement list
- Testing priority: Very High

12. **get_worsening_countries_by_indicator**
- Layer: Analytics
- Purpose: Return countries with largest negative change over time
- Main parameters: indicator, start_year, end_year, top_n
- Output: ranked worsening list
- Testing priority: Very High

13. **get_regional_summary**
- Layer: Analytics
- Purpose: Return aggregated stats for a named region or custom ISO3 group
- Main parameters: region, year, indicator
- Output: mean/min/max/best/worst + all countries
- Testing priority: Very High

14. **find_peer_countries**
- Layer: Analytics
- Purpose: Return most similar countries using sector-profile distance
- Main parameters: iso3, year, top_n
- Output: ranked peer list with distance
- Testing priority: Very High

15. **batch_country_profiles**
- Layer: Analytics
- Purpose: Return compact multi-country climate profiles in one call
- Main parameters: iso3_list, year
- Output: list of batch profiles
- Testing priority: Very High

## Intelligence Tools

16. **get_country_driver_profile**
- Layer: Intelligence
- Purpose: Return index and sector signals, including weakest/strongest sectors
- Main parameters: iso3, year
- Output: index + sector profile
- Testing priority: High

17. **get_sector_deep_dive**
- Layer: Intelligence
- Purpose: Return sub-indicator-level deep dive for one sector
- Main parameters: iso3, year, sector
- Output: weakest/strongest sub-indicators + summary
- Testing priority: High

18. **explain_country_risk**
- Layer: Intelligence
- Purpose: Build structured explanation for vulnerability/readiness/auto mode
- Main parameters: iso3, year, mode
- Output: narrative explanation + supporting analysis
- Testing priority: Very High
- Typical usage: Multi-tool / end-to-end

19. **get_vulnerability_drivers**
- Layer: Intelligence
- Purpose: Return weakest vulnerability sectors
- Main parameters: iso3, year
- Output: vulnerability driver summary
- Testing priority: High

20. **get_readiness_drivers**
- Layer: Intelligence
- Purpose: Return weakest readiness sectors
- Main parameters: iso3, year
- Output: readiness driver summary
- Testing priority: Very High

21. **compare_country_explanations**
- Layer: Intelligence
- Purpose: Compare two countries’ vulnerability/readiness explanations
- Main parameters: iso3_a, iso3_b, year, mode
- Output: structured comparison + summary
- Testing priority: Very High
- Typical usage: Multi-tool / end-to-end

## Operations Tools

22. **ingest_ndgain_data**
- Layer: Operations
- Purpose: Discover/download/rebuild ND-GAIN data pipeline
- Main parameters: force_refresh, dry_run
- Output: ingest status and rebuild metadata
- Testing priority: Medium

23. **get_data_status**
- Layer: Operations
- Purpose: Return data freshness, row counts, year range, checksum status
- Main parameters: none
- Output: operational status summary
- Testing priority: High

## Baseline Runtime Behavior
- Startup freshness check is enabled in this frozen version.
- On server boot, the system checks whether ND-GAIN data has changed.
- If checksum is unchanged, rebuild is skipped.
- True weekly scheduling is not part of Sprint4_Frozen_23Tools_v1.

## Freeze Rules
- Do not rename tools.
- Do not rename parameters.
- Do not rewrite tool descriptions/docstrings.
- Do not change output structures.
- Only critical bug fixes are allowed after freeze.
- Any post-freeze fix must be versioned.

## Patch Rule
If a critical issue is found after freeze:
1. Log the issue.
2. Apply the patch.
3. Create a new version label (for example: Sprint4_Frozen_23Tools_v1.1).
4. Re-run affected tests.

---

**Freeze note:** This inventory reflects the frozen baseline server behavior as of Sprint4_Frozen_23Tools_v1.