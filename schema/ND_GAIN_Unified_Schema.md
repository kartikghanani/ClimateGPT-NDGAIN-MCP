# ND-GAIN Unified Schema (Long Format) 
## Purpose

This schema standardizes ND-GAIN country-year values into a consistent
long format to support deterministic MCP tool retrieval and prevent
downstream integration errors.

## Canonical Fields

-   iso3 (string, uppercase, 3-letter ISO country code)
-   country (string, trimmed human-readable country name)
-   year (int, 4-digit year)
-   metric (string, optional in v1; used when combining multiple ND-GAIN
    tables such as gain, vulnerability, readiness)
-   value (float, nullable)

## Current Output Artifact

-   data/processed/nd_gain_gain_long.parquet
-   Source file: data/raw/resources/gain/gain.csv
-   Transformation: wide year columns (1995--2023) converted to long
    country-year rows

## Validation Rules

-   iso3: non-null, trimmed, uppercase
-   country: non-null, trimmed
-   year: integer within observed range (1995--2023 for gain.csv)
-   value: float; missing values preserved as null (NaN)

## Observed Statistics (gain.csv)

-   Unique countries: 192
-   Year range: 1995--2023 (29 years)
-   Missing numeric values: 145
