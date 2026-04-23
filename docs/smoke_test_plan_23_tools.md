# Team C — Smoke Test Plan for 23 Tools
Version: Sprint4_Frozen_23Tools_v1
Purpose: Baseline smoke validation before deeper testing

## Smoke Test Rules
- Each tool must be called at least once with a valid input
- Goal is to confirm tool execution, parameter acceptance, and stable output shape
- This is not final quality evaluation
- Pass = tool runs successfully and returns expected structured response without crash
- Fail = tool crashes, rejects valid input incorrectly, returns unstable/empty structure, or produces obvious structural error

## Result Status Values
- PASS
- FAIL
- PASS WITH NOTE

## Core Data Tools

1. **lookup_iso3**
- Test input: country="India"
- Expected behavior: returns ISO3 = IND

2. **get_indicator_value**
- Test input: iso3="IND", year=2023, indicator="vulnerability"
- Expected behavior: returns one structured value record

3. **get_indicator_timeseries**
- Test input: iso3="IND", indicator="vulnerability", start_year=2020, end_year=2023
- Expected behavior: returns ordered series for 2020–2023

4. **compare_countries_indicator**
- Test input: iso3_list=["IND","BGD","PAK"], year=2023, indicator="vulnerability"
- Expected behavior: returns per-country comparison list

5. **top_countries_by_indicator**
- Test input: year=2023, indicator="vulnerability", top_n=5, ascending=False
- Expected behavior: returns ranked top 5 list

6. **get_country_breakdown**
- Test input: iso3="IND", year=2023, category="index"
- Expected behavior: returns vulnerability, readiness, gain style index results

7. **get_indicator_rank**
- Test input: iso3="IND", year=2023, indicator="vulnerability"
- Expected behavior: returns rank and percentile

8. **list_indicators**
- Test input: dimension="vulnerability"
- Expected behavior: returns valid indicator names grouped by dimension

## Analytical Tools

9. **get_most_vulnerable_countries**
- Test input: year=2023, top_n=5
- Expected behavior: returns 5 most vulnerable countries

10. **get_high_risk_countries**
- Test input: year=2023, threshold_vulnerability=0.60, threshold_readiness=0.40, top_n=10
- Expected behavior: returns filtered high-risk list

11. **get_top_improvers_by_indicator**
- Test input: indicator="readiness", start_year=2010, end_year=2023, top_n=5
- Expected behavior: returns improvement ranking

12. **get_worsening_countries_by_indicator**
- Test input: indicator="readiness", start_year=2010, end_year=2023, top_n=5
- Expected behavior: returns worsening ranking

13. **get_regional_summary**
- Test input: region="south_asia", year=2023, indicator="vulnerability"
- Expected behavior: returns region summary stats and country list

14. **find_peer_countries**
- Test input: iso3="IND", year=2023, top_n=5
- Expected behavior: returns peer countries with distance scores

15. **batch_country_profiles**
- Test input: iso3_list=["IND","BGD","PAK","LKA"], year=2023
- Expected behavior: returns compact multi-country profiles

## Intelligence Tools

16. **get_country_driver_profile**
- Test input: iso3="IND", year=2023
- Expected behavior: returns index + sectors + weakest/strongest sectors

17. **get_sector_deep_dive**
- Test input: iso3="IND", year=2023, sector="water"
- Expected behavior: returns sub-indicators and weakest/strongest drivers

18. **explain_country_risk**
- Test input: iso3="IND", year=2023, mode="auto"
- Expected behavior: returns explanation summary with vulnerability/readiness analysis

19. **get_vulnerability_drivers**
- Test input: iso3="IND", year=2023
- Expected behavior: returns weakest vulnerability sectors

20. **get_readiness_drivers**
- Test input: iso3="IND", year=2023
- Expected behavior: returns weakest readiness sectors

21. **compare_country_explanations**
- Test input: iso3_a="IND", iso3_b="BGD", year=2023, mode="auto"
- Expected behavior: returns structured comparison and summary

## Operations Tools

22. **ingest_ndgain_data**
- Test input: dry_run=True, force_refresh=False
- Expected behavior: returns discovery/status information without changing files

23. **get_data_status**
- Test input: no parameters
- Expected behavior: returns operational status summary