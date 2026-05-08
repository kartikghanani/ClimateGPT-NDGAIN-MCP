# ============================================================
# ND-GAIN MCP SERVER 
# Team C | Sprint 5
# Baseline version 
# Freeze date: 2026-04-16
# Version: Sprint5_Frozen_23Tools_v2
# Total tools: 23
# ============================================================



from __future__ import annotations

from pathlib import Path
from datetime import datetime, timezone
import asyncio
import hashlib
import io
import json
from collections import defaultdict
import logging
import re
import shutil
import sqlite3
import subprocess
import threading
import sys
import zipfile


import httpx
import pandas as pd
from mcp.server.fastmcp import FastMCP


# ===========================================================
# PATHS / CONSTANTS
# ===========================================================
BASE_DIR = Path(__file__).resolve().parents[1]

RAW_DIR = BASE_DIR / "data" / "raw"
RAW_RESOURCES_DIR = RAW_DIR / "resources"
PROCESSED_DIR = BASE_DIR / "data" / "processed"

DATA_PATH = PROCESSED_DIR / "nd_gain_full_long.parquet"
SQLITE_PATH = PROCESSED_DIR / "nd_gain_full_long.sqlite"
TABLE_NAME = "nd_gain_long"

CHECKSUM_PATH = RAW_DIR / "nd_gain_latest.sha256"
LAST_ZIP_PATH = RAW_DIR / "nd_gain_latest.zip"
DATA_STATUS_PATH = PROCESSED_DIR / "data_status.json"

BUILD_SCRIPT = BASE_DIR / "scripts" / "build_full_nd_gain_dataset.py"
EXPORT_SCRIPT = BASE_DIR / "scripts" / "export_parquet_to_sqlite.py"

MIN_YEAR = 1995
MAX_YEAR = 2023

DOWNLOAD_PAGE_CANDIDATES = [
    "https://gain.nd.edu/our-work/country-index/",
    "https://gain.nd.edu/our-work/country-index/download-data/",
    "https://gain.nd.edu/",
]

VALID_SECTORS = {
    "food",
    "water",
    "health",
    "ecosystems",
    "human_habitat",
    "infrastructure",
    "economic",
    "governance",
    "social",
}

SECTOR_ALIASES = {
    "habitat": "human_habitat",
    "human habitat": "human_habitat",
    "human_habitat": "human_habitat",
    "human-habitat": "human_habitat",
    "ecosystem": "ecosystems",
}

EXPECTED_SQLITE_COLUMNS = {
    "iso3",
    "country",
    "year",
    "indicator",
    "value",
    "category",
    "is_missing",
    "dimension",
    "sector",
    "component",
    "direction",
}

REGION_MAP: dict[str, list[str]] = {
    "west_africa": [
        "BEN", "BFA", "CPV", "CIV", "GMB", "GHA", "GIN", "GNB",
        "LBR", "MLI", "MRT", "NER", "NGA", "SEN", "SLE", "TGO",
    ],
    "east_africa": [
        "BDI", "COM", "DJI", "ERI", "ETH", "KEN", "MDG", "MUS",
        "MOZ", "RWA", "SOM", "SSD", "SDN", "TZA", "UGA",
    ],
    "south_asia": ["AFG", "BGD", "BTN", "IND", "MDV", "NPL", "PAK", "LKA"],
    "southeast_asia": [
        "BRN", "KHM", "TLS", "IDN", "LAO", "MYS", "MMR",
        "PHL", "SGP", "THA", "VNM",
    ],
    "latin_america": [
        "ARG", "BOL", "BRA", "CHL", "COL", "ECU", "GUY",
        "PRY", "PER", "SUR", "URY", "VEN",
    ],
    "central_america": ["BLZ", "CRI", "SLV", "GTM", "HND", "MEX", "NIC", "PAN"],
    "middle_east": [
        "BHR", "IRQ", "IRN", "ISR", "JOR", "KWT", "LBN",
        "OMN", "PSE", "QAT", "SAU", "SYR", "ARE", "YEM",
    ],
    "central_asia": ["KAZ", "KGZ", "TJK", "TKM", "UZB"],
    "sub_saharan_africa": [
        "AGO", "CMR", "CAF", "TCD", "COD", "COG", "GAB",
        "GNQ", "STP", "ZMB", "ZWE", "BWA", "LSO", "NAM",
        "SWZ", "ZAF", "MWI",
    ],
}

# ===========================================================
# LOGGING
# ===========================================================
# NOTE: Do NOT use logging.basicConfig() here.
# FastMCP/uvicorn configure the root logger before this code runs,
# so basicConfig() is silently ignored and the file handler is never attached.
# We attach handlers directly to a named logger instead.

LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

_log_fmt = logging.Formatter(
    fmt="%(asctime)s  %(levelname)-8s  %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

_file_handler = logging.FileHandler(
    LOG_DIR / "nd_gain_server.log", encoding="utf-8", mode="a"
)
_file_handler.setFormatter(_log_fmt)
_file_handler.setLevel(logging.DEBUG)

_console_handler = logging.StreamHandler()
_console_handler.setFormatter(_log_fmt)
_console_handler.setLevel(logging.INFO)

# Named logger — propagate=False prevents FastMCP's root handlers
# from double-printing our messages
log = logging.getLogger("ndgain")
log.setLevel(logging.DEBUG)
log.propagate = False
log.addHandler(_file_handler)
log.addHandler(_console_handler)

# Also pipe FastMCP / uvicorn logs into our file so everything is in one place
for _lib in ("fastmcp", "uvicorn", "uvicorn.error", "uvicorn.access"):
    logging.getLogger(_lib).addHandler(_file_handler)

# ===========================================================
# SERVER
# ===========================================================
mcp = FastMCP("nd-gain", host="0.0.0.0", port=8000)

# ===========================================================
# GLOBALS
# ===========================================================
_df: pd.DataFrame | None = None
conn: sqlite3.Connection | None = None


# ===========================================================
# CONNECTION / CACHE HELPERS
# ===========================================================
def get_conn() -> sqlite3.Connection:
    """
    Return a shared SQLite connection for tool queries.
    """
    global conn

    if conn is None:
        if not SQLITE_PATH.exists():
            raise FileNotFoundError(f"Missing SQLite file: {SQLITE_PATH}")

        conn = sqlite3.connect(SQLITE_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row

    return conn


def reset_runtime_state() -> None:
    """
    Clear cached dataframe and reconnect SQLite after data rebuild.
    """
    global _df, conn
    _df = None

    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
        conn = None


def load_df() -> pd.DataFrame:
    """
    Load the Parquet cache once and normalize commonly used fields.
    """
    global _df

    if _df is None:
        if not DATA_PATH.exists():
            raise FileNotFoundError(f"Missing Parquet file: {DATA_PATH}")

        log.info("Loading Parquet cache from %s", DATA_PATH)
        _df = pd.read_parquet(DATA_PATH)

        if "iso3" in _df.columns:
            _df["iso3"] = _df["iso3"].astype(str).str.strip().str.upper()

        if "country" in _df.columns:
            _df["country"] = _df["country"].astype(str).str.strip()

        if "indicator" in _df.columns:
            _df["indicator"] = _df["indicator"].astype(str).str.strip().str.lower()

        if "category" in _df.columns:
            _df["category"] = _df["category"].astype(str).str.strip().str.lower()

        if "year" in _df.columns:
            _df["year"] = pd.to_numeric(_df["year"], errors="coerce").astype("Int64")

        optional_cols = ["dimension", "sector", "component", "direction"]
        for col in optional_cols:
            if col not in _df.columns:
                _df[col] = None
            else:
                _df[col] = _df[col].apply(
                    lambda x: x.strip().lower() if isinstance(x, str) else x
                )

    return _df


# ===========================================================
# GENERIC HELPERS
# ===========================================================
def normalize_sector_name(sector: str) -> str:
    sector_clean = sector.strip().lower().replace("-", "_")
    return SECTOR_ALIASES.get(sector_clean, sector_clean)


def validate_year(year: int) -> dict | None:
    if year < MIN_YEAR or year > MAX_YEAR:
        return {
            "ok": False,
            "error": {
                "type": "YearOutOfRange",
                "message": f"Year must be between {MIN_YEAR} and {MAX_YEAR}",
            },
        }
    return None


def get_supported_indicators() -> set[str]:
    df = load_df()
    if "indicator" not in df.columns:
        return set()
    return set(df["indicator"].dropna().unique())


def country_to_iso3(country: str) -> str | None:
    df = load_df()
    country_clean = country.strip().lower()

    unique = df[["country", "iso3"]].drop_duplicates()
    hit = unique[unique["country"].str.lower() == country_clean]

    if hit.empty:
        return None

    return str(hit["iso3"].iloc[0])


def iso3_to_country(iso3: str) -> str | None:
    df = load_df()
    iso3_clean = iso3.strip().upper()

    unique = df[["country", "iso3"]].drop_duplicates()
    hit = unique[unique["iso3"] == iso3_clean]

    if hit.empty:
        return None

    return str(hit["country"].iloc[0])

def validate_iso3_exists(iso3: str) -> dict | None:
    """
    Confirm that an ISO3 code exists in the ND-GAIN country table.
    Return a standard CountryNotFound error if invalid.
    """
    iso3 = iso3.strip().upper()

    if iso3_to_country(iso3) is None:
        return {
            "ok": False,
            "error": {
                "type": "CountryNotFound",
                "message": f"No country found for ISO3 code: {iso3}",
            },
        }

    return None


def run_sql(query: str, params: tuple = ()) -> list[dict]:
    cur = get_conn().execute(query, params)
    return [dict(row) for row in cur.fetchall()]


def run_sql_one(query: str, params: tuple = ()) -> dict | None:
    cur = get_conn().execute(query, params)
    row = cur.fetchone()
    return dict(row) if row else None


def compute_badness(value: float | None, direction: str | None) -> float | None:
    """
    Convert an indicator into a unified 'badness' score.

    - higher_is_better -> badness = -value
    - lower_is_better  -> badness = value

    Larger badness means worse performance.
    """
    if value is None:
        return None

    value = float(value)

    if direction == "higher_is_better":
        return -value

    return value


def sort_entries_by_badness(entries: list[dict], top_n: int = 3) -> tuple[list[dict], list[dict]]:
    valid = []

    for entry in entries:
        value = entry.get("value")
        direction = entry.get("direction")
        badness = compute_badness(value, direction)

        if badness is not None:
            enriched = dict(entry)
            enriched["__badness"] = float(badness)
            valid.append(enriched)

    if not valid:
        return [], []

    worst = sorted(valid, key=lambda x: x["__badness"], reverse=True)[:top_n]
    best = sorted(valid, key=lambda x: x["__badness"])[:top_n]

    for row in worst:
        row.pop("__badness", None)
    for row in best:
        row.pop("__badness", None)

    return worst, best


def validate_sqlite_schema() -> None:
    """
    Confirm the SQLite table exists and contains the expected columns.
    """
    if not SQLITE_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite file: {SQLITE_PATH}")

    schema_rows = run_sql(f"PRAGMA table_info({TABLE_NAME})")
    found = {row["name"] for row in schema_rows}

    missing = EXPECTED_SQLITE_COLUMNS - found
    if missing:
        raise RuntimeError(
            f"SQLite table '{TABLE_NAME}' is missing expected columns: {sorted(missing)}"
        )
    get_conn().execute(
        f"""
        CREATE INDEX IF NOT EXISTS idx_ndgain_lookup
        ON {TABLE_NAME} (indicator, year, iso3)
        """
    )
    get_conn().commit()
    log.info("SQLite index idx_ndgain_lookup verified/created")    
    
def compute_percentile(rank: int, total: int) -> float | None:
    """
    Convert rank into percentile position.
    Returns percentile where higher means better relative standing.
    Example: rank 1 of 192 -> ~99.48
    """
    if total <= 0:
        return None
    return round((1 - ((rank - 1) / total)) * 100, 2)    


# ===========================================================
# INGESTION HELPERS
# ===========================================================
def _extract_zip_url_from_html(html: str, base_url: str) -> tuple[str, str] | None:
    """
    Find the first likely ND-GAIN ZIP link from page HTML.
    """
    matches = re.findall(r'href=["\']([^"\']+\.zip)["\']', html, flags=re.IGNORECASE)

    if not matches:
        return None

    for href in matches:
        if href.startswith("http://") or href.startswith("https://"):
            zip_url = href
        elif href.startswith("/"):
            root = re.match(r"^https?://[^/]+", base_url)
            if not root:
                continue
            zip_url = root.group(0) + href
        else:
            zip_url = base_url.rstrip("/") + "/" + href.lstrip("/")

        filename = zip_url.split("/")[-1]
        if filename.lower().endswith(".zip"):
            return zip_url, filename

    return None


async def _find_zip_url(client: httpx.AsyncClient) -> tuple[str, str]:
    """
    Discover the current ND-GAIN ZIP URL from the public site.
    """
    last_error = None

    for page_url in DOWNLOAD_PAGE_CANDIDATES:
        try:
            resp = await client.get(page_url)
            resp.raise_for_status()

            found = _extract_zip_url_from_html(resp.text, page_url)
            if found:
                return found
        except Exception as exc:
            last_error = exc
            continue

    if last_error:
        raise RuntimeError(f"Could not discover ND-GAIN ZIP URL: {last_error}")

    raise RuntimeError("Could not discover ND-GAIN ZIP URL from known pages.")


async def _download_zip(client: httpx.AsyncClient, zip_url: str) -> bytes:
    resp = await client.get(zip_url)
    resp.raise_for_status()
    return resp.content


def _replace_resources_from_zip(zip_bytes: bytes) -> int:
    """
    Replace data/raw/resources with the contents of the downloaded ZIP.
    Returns the number of extracted files.
    """
    RAW_RESOURCES_DIR.parent.mkdir(parents=True, exist_ok=True)

    temp_extract_dir = RAW_DIR / "_tmp_extract"

    if temp_extract_dir.exists():
        shutil.rmtree(temp_extract_dir)

    temp_extract_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        zf.extractall(temp_extract_dir)

    # Find the best candidate root that contains ND-GAIN folders
    candidates = [p for p in temp_extract_dir.rglob("*") if p.is_dir()]
    candidate_root = None

    for p in [temp_extract_dir] + candidates:
        child_names = {child.name.lower() for child in p.iterdir()} if p.exists() else set()
        if {"gain", "readiness", "vulnerability", "indicators"}.issubset(child_names):
            candidate_root = p
            break

    if candidate_root is None:
        shutil.rmtree(temp_extract_dir, ignore_errors=True)
        raise RuntimeError(
            "Downloaded ZIP extracted successfully, but no ND-GAIN resource root was found."
        )

    if RAW_RESOURCES_DIR.exists():
        shutil.rmtree(RAW_RESOURCES_DIR)

    shutil.copytree(candidate_root, RAW_RESOURCES_DIR)

    extracted_files = sum(1 for p in RAW_RESOURCES_DIR.rglob("*") if p.is_file())

    shutil.rmtree(temp_extract_dir, ignore_errors=True)
    return extracted_files


def _run_local_pipeline() -> tuple[int, int]:
    """
    Run the build and export scripts after new raw data arrives.
    Returns (parquet_rows, sqlite_rows).
    """
    if not BUILD_SCRIPT.exists():
        raise FileNotFoundError(f"Missing build script: {BUILD_SCRIPT}")

    if not EXPORT_SCRIPT.exists():
        raise FileNotFoundError(f"Missing export script: {EXPORT_SCRIPT}")

    build_result = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT)],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
    )
    if build_result.returncode != 0:
        raise RuntimeError(
            "build_full_nd_gain_dataset.py failed.\n"
            f"STDOUT:\n{build_result.stdout}\n\nSTDERR:\n{build_result.stderr}"
        )

    export_result = subprocess.run(
        [sys.executable, str(EXPORT_SCRIPT)],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
    )
    if export_result.returncode != 0:
        raise RuntimeError(
            "export_parquet_to_sqlite.py failed.\n"
            f"STDOUT:\n{export_result.stdout}\n\nSTDERR:\n{export_result.stderr}"
        )

    if not DATA_PATH.exists():
        raise RuntimeError("Parquet rebuild finished but Parquet file was not found.")

    if not SQLITE_PATH.exists():
        raise RuntimeError("SQLite export finished but SQLite file was not found.")

    parquet_rows = len(pd.read_parquet(DATA_PATH))
    row = sqlite3.connect(SQLITE_PATH).execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()
    sqlite_rows = int(row[0]) if row else 0

    reset_runtime_state()
    validate_sqlite_schema()

    return parquet_rows, sqlite_rows


# ===========================================================
# TOOL 1
# ===========================================================
@mcp.tool()
def lookup_iso3(country: str) -> dict:
    """
    Resolve a country name to its ISO3 code using the ND-GAIN country table.
    """
    iso3 = country_to_iso3(country)

    if iso3 is None:
        return {
            "ok": False,
            "error": {
                "type": "CountryNotFound",
                "message": f"Country not found: {country.strip()}",
            },
        }

    return {
        "ok": True,
        "data": {
            "country": iso3_to_country(iso3),
            "iso3": iso3,
        },
    }


# ===========================================================
# TOOL 2
# ===========================================================
@mcp.tool()
def get_indicator_value(iso3: str, year: int, indicator: str) -> dict:
    """
    Retrieve a single ND-GAIN indicator value for one country and one year.
    Returns value, missingness, and hierarchy metadata when available.
    """
    iso3 = iso3.strip().upper()
    indicator = indicator.strip().lower()

    iso3_error = validate_iso3_exists(iso3)
    if iso3_error:
     return iso3_error

    year_error = validate_year(year)
    if year_error:
        return year_error

    supported = get_supported_indicators()
    if indicator not in supported:
        return {
            "ok": False,
            "error": {
                "type": "IndicatorNotSupported",
                "message": f"Unsupported indicator: {indicator}. Call list_indicators to see valid names.",
            },
        }

    row = run_sql_one(
        f"""
        SELECT iso3, country, year, indicator, category, value, is_missing,
               dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE iso3 = ?
          AND year = ?
          AND indicator = ?
        LIMIT 1
        """,
        (iso3, year, indicator),
    )

    if row is None:
        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": iso3_to_country(iso3),
                "year": year,
                "indicator": indicator,
                "value": None,
                "is_missing": True,
            },
        }

    return {
        "ok": True,
        "data": {
            "iso3": row["iso3"],
            "country": row["country"],
            "year": int(row["year"]),
            "indicator": row["indicator"],
            "category": row["category"],
            "value": None if row["value"] is None else float(row["value"]),
            "is_missing": bool(row["is_missing"]),
            "dimension": row.get("dimension"),
            "sector": row.get("sector"),
            "component": row.get("component"),
            "direction": row.get("direction"),
        },
    }


# ===========================================================
# TOOL 3
# ===========================================================
@mcp.tool()
def get_indicator_timeseries(
    iso3: str,
    indicator: str,
    start_year: int = MIN_YEAR,
    end_year: int = MAX_YEAR,
) -> dict:
    """
    Return the year-by-year time series of one indicator for one country.
    """
    iso3 = iso3.strip().upper()
    indicator = indicator.strip().lower()

    iso3_error = validate_iso3_exists(iso3)
    if iso3_error:
     return iso3_error

    if start_year > end_year:
        return {
            "ok": False,
            "error": {
                "type": "InvalidYearRange",
                "message": "start_year must be <= end_year",
            },
        }

    if start_year < MIN_YEAR or end_year > MAX_YEAR:
        return {
            "ok": False,
            "error": {
                "type": "YearOutOfRange",
                "message": f"Year range must be within {MIN_YEAR}–{MAX_YEAR}",
            },
        }

    supported = get_supported_indicators()
    if indicator not in supported:
        return {
            "ok": False,
            "error": {
                "type": "IndicatorNotSupported",
                "message": f"Unsupported indicator: {indicator}",
            },
        }

    rows = run_sql(
        f"""
        SELECT iso3, country, year, indicator, category, value, is_missing,
               dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE iso3 = ?
          AND indicator = ?
          AND year BETWEEN ? AND ?
        ORDER BY year
        """,
        (iso3, indicator, start_year, end_year),
    )

    if not rows:
        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": iso3_to_country(iso3),
                "indicator": indicator,
                "start_year": start_year,
                "end_year": end_year,
                "series": [],
            },
        }

    series = [
        {
            "year": int(row["year"]),
            "value": None if row["value"] is None else float(row["value"]),
            "is_missing": bool(row["is_missing"]),
        }
        for row in rows
    ]

    first = rows[0]

    return {
        "ok": True,
        "data": {
            "iso3": iso3,
            "country": first["country"],
            "indicator": indicator,
            "category": first["category"],
            "dimension": first.get("dimension"),
            "sector": first.get("sector"),
            "component": first.get("component"),
            "direction": first.get("direction"),
            "start_year": start_year,
            "end_year": end_year,
            "series": series,
        },
    }


# ===========================================================
# TOOL 4
# ===========================================================
@mcp.tool()
def compare_countries_indicator(iso3_list: list[str], year: int, indicator: str) -> dict:
    """
    Compare multiple countries on the same indicator in the same year.
    """
    indicator = indicator.strip().lower()

    year_error = validate_year(year)
    if year_error:
        return year_error

    supported = get_supported_indicators()
    if indicator not in supported:
        return {
            "ok": False,
            "error": {
                "type": "IndicatorNotSupported",
                "message": f"Unsupported indicator: {indicator}",
            },
        }

    cleaned_iso3 = [x.strip().upper() for x in iso3_list if str(x).strip()]
    if not cleaned_iso3:
        return {
            "ok": False,
            "error": {
                "type": "InvalidInput",
                "message": "iso3_list must contain at least one ISO3 code",
            },
        }
    invalid_iso3 = [iso for iso in cleaned_iso3 if iso3_to_country(iso) is None]
    if invalid_iso3:
        return {
        "ok": False,
        "error": {
            "type": "CountryNotFound",
            "message": f"Invalid ISO3 code(s): {', '.join(invalid_iso3)}",
        },
    }

    placeholders = ",".join(["?"] * len(cleaned_iso3))
    rows = run_sql(
        f"""
        SELECT iso3, country, year, indicator, category, value, is_missing,
               dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE iso3 IN ({placeholders})
          AND year = ?
          AND indicator = ?
        """,
        tuple(cleaned_iso3) + (year, indicator),
    )

    row_map = {row["iso3"]: row for row in rows}
    results = []

    for iso in cleaned_iso3:
        row = row_map.get(iso)

        if row is None:
            results.append(
                {
                    "iso3": iso,
                    "country": iso3_to_country(iso),
                    "year": year,
                    "indicator": indicator,
                    "value": None,
                    "is_missing": True,
                }
            )
        else:
            results.append(
                {
                    "iso3": row["iso3"],
                    "country": row["country"],
                    "year": int(row["year"]),
                    "indicator": row["indicator"],
                    "category": row["category"],
                    "value": None if row["value"] is None else float(row["value"]),
                    "is_missing": bool(row["is_missing"]),
                    "dimension": row.get("dimension"),
                    "sector": row.get("sector"),
                    "component": row.get("component"),
                    "direction": row.get("direction"),
                }
            )

    return {
        "ok": True,
        "data": {
            "year": year,
            "indicator": indicator,
            "results": results,
        },
    }


# ===========================================================
# TOOL 5
# ===========================================================
@mcp.tool()
def top_countries_by_indicator(
    year: int,
    indicator: str,
    top_n: int = 10,
    ascending: bool = False,
) -> dict:
    """
    Rank countries by a single indicator in a given year.
    Set ascending=True for lowest-to-highest ordering.
    """
    indicator = indicator.strip().lower()

    year_error = validate_year(year)
    if year_error:
        return year_error

    if top_n <= 0 or top_n > 50:
        return {
            "ok": False,
            "error": {
                "type": "InvalidTopN",
                "message": "top_n must be between 1 and 50",
            },
        }

    supported = get_supported_indicators()
    if indicator not in supported:
        return {
            "ok": False,
            "error": {
                "type": "IndicatorNotSupported",
                "message": f"Unsupported indicator: {indicator}",
            },
        }

    order_dir = "ASC" if ascending else "DESC"

    rows = run_sql(
        f"""
        SELECT iso3, country, year, indicator, category, value,
               dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE year = ?
          AND indicator = ?
          AND is_missing = 0
          AND value IS NOT NULL
        ORDER BY value {order_dir}
        LIMIT ?
        """,
        (year, indicator, top_n),
    )

    results = [
        {
            "iso3": row["iso3"],
            "country": row["country"],
            "year": int(row["year"]),
            "indicator": row["indicator"],
            "category": row["category"],
            "value": float(row["value"]),
            "dimension": row.get("dimension"),
            "sector": row.get("sector"),
            "component": row.get("component"),
            "direction": row.get("direction"),
        }
        for row in rows
    ]

    return {
        "ok": True,
        "data": {
            "year": year,
            "indicator": indicator,
            "top_n": top_n,
            "ascending": ascending,
            "results": results,
        },
    }


# ===========================================================
# TOOL 6
# ===========================================================
@mcp.tool()
def get_country_breakdown(iso3: str, year: int, category: str = "index") -> dict:
    """
    Return all available indicators for one country in one year,
    optionally filtered by category.
    """
    iso3 = iso3.strip().upper()

    iso3_error = validate_iso3_exists(iso3)
    if iso3_error:
     return iso3_error

    year_error = validate_year(year)
    if year_error:
        return year_error

    params: list = [iso3, year]

    query = f"""
        SELECT indicator, category, value, is_missing,
               dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE iso3 = ?
          AND year = ?
    """

    if category:
        category = category.strip().lower()
        query += " AND category = ?"
        params.append(category)

    query += " ORDER BY category, indicator"

    rows = run_sql(query, tuple(params))

    results = [
        {
            "indicator": row["indicator"],
            "category": row["category"],
            "value": None if row["value"] is None else float(row["value"]),
            "is_missing": bool(row["is_missing"]),
            "dimension": row.get("dimension"),
            "sector": row.get("sector"),
            "component": row.get("component"),
            "direction": row.get("direction"),
        }
        for row in rows
    ]

    return {
        "ok": True,
        "data": {
            "iso3": iso3,
            "country": iso3_to_country(iso3),
            "year": year,
            "category": category,
            "results": results,
        },
    }


# ===========================================================
# TOOL 7
# ===========================================================
@mcp.tool()
def get_most_vulnerable_countries(year: int, top_n: int = 10) -> dict:
    """
    Convenience ranking tool for the vulnerability index.
    Higher vulnerability means worse climate risk exposure.
    """
    return top_countries_by_indicator(
        year=year,
        indicator="vulnerability",
        top_n=top_n,
        ascending=False,
    )


# ===========================================================
# TOOL 8
# ===========================================================
@mcp.tool()
def get_high_risk_countries(
    year: int,
    threshold_vulnerability: float = 0.60,
    threshold_readiness: float = 0.40,
    top_n: int = 25,
) -> dict:
    """
    Identify countries that are both highly vulnerable and poorly prepared.
    """
    year_error = validate_year(year)
    if year_error:
        return year_error

    if top_n <= 0 or top_n > 100:
        return {
            "ok": False,
            "error": {
                "type": "InvalidTopN",
                "message": "top_n must be between 1 and 100",
            },
        }

    rows = run_sql(
        f"""
        SELECT
            v.iso3 AS iso3,
            v.country AS country,
            v.value AS vulnerability,
            r.value AS readiness
        FROM {TABLE_NAME} v
        INNER JOIN {TABLE_NAME} r
            ON v.iso3 = r.iso3
           AND v.year = r.year
        WHERE v.year = ?
          AND v.indicator = 'vulnerability'
          AND r.indicator = 'readiness'
          AND v.is_missing = 0
          AND r.is_missing = 0
          AND v.value IS NOT NULL
          AND r.value IS NOT NULL
          AND v.value >= ?
          AND r.value <= ?
        ORDER BY v.value DESC, r.value ASC
        LIMIT ?
        """,
        (year, threshold_vulnerability, threshold_readiness, top_n),
    )

    results = [
        {
            "iso3": row["iso3"],
            "country": row["country"],
            "year": year,
            "vulnerability": float(row["vulnerability"]),
            "readiness": float(row["readiness"]),
        }
        for row in rows
    ]

    return {
        "ok": True,
        "data": {
            "year": year,
            "threshold_vulnerability": threshold_vulnerability,
            "threshold_readiness": threshold_readiness,
            "top_n": top_n,
            "results": results,
        },
    }


# ===========================================================
# TOOL 9
# ===========================================================
@mcp.tool()
def get_top_improvers_by_indicator(
    indicator: str,
    start_year: int,
    end_year: int,
    top_n: int = 10,
) -> dict:
    """
    Find the countries with the largest positive change in an indicator
    between two years.
    """
    indicator = indicator.strip().lower()

    supported = get_supported_indicators()
    if indicator not in supported:
        return {
            "ok": False,
            "error": {
                "type": "IndicatorNotSupported",
                "message": f"Unsupported indicator: {indicator}",
            },
        }

    if start_year < MIN_YEAR or end_year > MAX_YEAR or start_year >= end_year:
        return {
            "ok": False,
            "error": {
                "type": "InvalidYearRange",
                "message": f"Years must satisfy {MIN_YEAR} <= start_year < end_year <= {MAX_YEAR}",
            },
        }

    if top_n <= 0 or top_n > 50:
        return {
            "ok": False,
            "error": {
                "type": "InvalidTopN",
                "message": "top_n must be between 1 and 50",
            },
        }

    rows = run_sql(
        f"""
        SELECT
            s.iso3 AS iso3,
            s.country AS country,
            s.value AS start_value,
            e.value AS end_value,
            (e.value - s.value) AS change
        FROM {TABLE_NAME} s
        INNER JOIN {TABLE_NAME} e
            ON s.iso3 = e.iso3
           AND s.indicator = e.indicator
        WHERE s.indicator = ?
          AND s.year = ?
          AND e.year = ?
          AND s.is_missing = 0
          AND e.is_missing = 0
          AND s.value IS NOT NULL
          AND e.value IS NOT NULL
        ORDER BY change DESC
        LIMIT ?
        """,
        (indicator, start_year, end_year, top_n),
    )

    results = [
        {
            "iso3": row["iso3"],
            "country": row["country"],
            "indicator": indicator,
            "start_year": start_year,
            "end_year": end_year,
            "start_value": float(row["start_value"]),
            "end_value": float(row["end_value"]),
            "change": float(row["change"]),
        }
        for row in rows
    ]

    return {
        "ok": True,
        "data": {
            "indicator": indicator,
            "start_year": start_year,
            "end_year": end_year,
            "top_n": top_n,
            "results": results,
        },
    }


# ===========================================================
# TOOL 10
# ===========================================================
@mcp.tool()
def get_worsening_countries_by_indicator(
    indicator: str,
    start_year: int,
    end_year: int,
    top_n: int = 10,
) -> dict:
    """
    Find the countries with the largest negative change in an indicator
    between two years.
    """
    indicator = indicator.strip().lower()

    supported = get_supported_indicators()
    if indicator not in supported:
        return {
            "ok": False,
            "error": {
                "type": "IndicatorNotSupported",
                "message": f"Unsupported indicator: {indicator}",
            },
        }

    if start_year < MIN_YEAR or end_year > MAX_YEAR or start_year >= end_year:
        return {
            "ok": False,
            "error": {
                "type": "InvalidYearRange",
                "message": f"Years must satisfy {MIN_YEAR} <= start_year < end_year <= {MAX_YEAR}",
            },
        }

    if top_n <= 0 or top_n > 50:
        return {
            "ok": False,
            "error": {
                "type": "InvalidTopN",
                "message": "top_n must be between 1 and 50",
            },
        }

    rows = run_sql(
        f"""
        SELECT
            s.iso3 AS iso3,
            s.country AS country,
            s.value AS start_value,
            e.value AS end_value,
            (e.value - s.value) AS change
        FROM {TABLE_NAME} s
        INNER JOIN {TABLE_NAME} e
            ON s.iso3 = e.iso3
           AND s.indicator = e.indicator
        WHERE s.indicator = ?
          AND s.year = ?
          AND e.year = ?
          AND s.is_missing = 0
          AND e.is_missing = 0
          AND s.value IS NOT NULL
          AND e.value IS NOT NULL
        ORDER BY change ASC
        LIMIT ?
        """,
        (indicator, start_year, end_year, top_n),
    )

    results = [
        {
            "iso3": row["iso3"],
            "country": row["country"],
            "indicator": indicator,
            "start_year": start_year,
            "end_year": end_year,
            "start_value": float(row["start_value"]),
            "end_value": float(row["end_value"]),
            "change": float(row["change"]),
        }
        for row in rows
    ]

    return {
        "ok": True,
        "data": {
            "indicator": indicator,
            "start_year": start_year,
            "end_year": end_year,
            "top_n": top_n,
            "results": results,
        },
    }


# ===========================================================
# TOOL 11
# ===========================================================
@mcp.tool()
def get_country_driver_profile(iso3: str, year: int) -> dict:
    """
    Return index-level and sector-level signals for one country and year.
    Also identifies weakest and strongest sectors using direction-aware scoring.
    """
    iso3 = iso3.strip().upper()

    iso3_error = validate_iso3_exists(iso3)
    if iso3_error:
     return iso3_error

    year_error = validate_year(year)
    if year_error:
        return year_error

    rows = run_sql(
        f"""
        SELECT indicator, category, value, is_missing,
               dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE iso3 = ?
          AND year = ?
          AND category IN ('index', 'sector')
          AND indicator NOT LIKE '%_delta'
        ORDER BY category, indicator
        """,
        (iso3, year),
    )

    if not rows:
        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": iso3_to_country(iso3),
                "year": year,
                "index": [],
                "sectors": [],
                "weakest_sectors": [],
                "strongest_sectors": [],
            },
        }

    index_data = []
    sector_data = []

    for row in rows:
        entry = {
            "indicator": row["indicator"],
            "value": None if row["value"] is None else float(row["value"]),
            "is_missing": bool(row["is_missing"]),
            "dimension": row.get("dimension"),
            "sector": row.get("sector"),
            "component": row.get("component"),
            "direction": row.get("direction"),
        }

        if row["category"] == "index":
            index_data.append(entry)
        elif row["category"] == "sector":
            sector_data.append(entry)

    weakest, strongest = sort_entries_by_badness(sector_data, top_n=3)

    return {
        "ok": True,
        "data": {
            "iso3": iso3,
            "country": iso3_to_country(iso3),
            "year": year,
            "index": index_data,
            "sectors": sector_data,
            "weakest_sectors": weakest,
            "strongest_sectors": strongest,
        },
    }


# ===========================================================
# TOOL 12
# ===========================================================
@mcp.tool()
def get_sector_deep_dive(iso3: str, year: int, sector: str) -> dict:
    """
    Deep-dive into a sector using sub-indicators from the real metadata columns.
    This replaces the old prefix-based id_* lookup logic.
    """
    iso3 = iso3.strip().upper()
    sector = normalize_sector_name(sector)

    iso3_error = validate_iso3_exists(iso3)
    if iso3_error:
     return iso3_error

    year_error = validate_year(year)
    if year_error:
        return year_error

    if sector not in VALID_SECTORS:
        return {
            "ok": False,
            "error": {
                "type": "InvalidSector",
                "message": f"Unsupported sector: {sector}",
            },
        }

    rows = run_sql(
        f"""
        SELECT indicator, value, is_missing, dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE iso3 = ?
          AND year = ?
          AND category = 'sub_indicator'
          AND sector = ?
        ORDER BY indicator
        """,
        (iso3, year, sector),
    )

    if not rows:
        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": iso3_to_country(iso3),
                "year": year,
                "sector": sector,
                "sub_indicators": [],
                "weakest_drivers": [],
                "strongest_drivers": [],
                "summary": "No data available",
            },
        }

    sub_indicators = [
        {
            "indicator": row["indicator"],
            "value": None if row["value"] is None else float(row["value"]),
            "is_missing": bool(row["is_missing"]),
            "dimension": row.get("dimension"),
            "sector": row.get("sector"),
            "component": row.get("component"),
            "direction": row.get("direction"),
        }
        for row in rows
    ]

    weakest, strongest = sort_entries_by_badness(sub_indicators, top_n=3)
    country = iso3_to_country(iso3) or iso3

    if weakest:
        summary = (
            f"{country} {sector} performance is mainly driven by "
            + ", ".join(item["indicator"] for item in weakest)
        )
    else:
        summary = f"No clear drivers found for {country} in {sector}"

    return {
        "ok": True,
        "data": {
            "iso3": iso3,
            "country": country,
            "year": year,
            "sector": sector,
            "sub_indicators": sub_indicators,
            "weakest_drivers": weakest,
            "strongest_drivers": strongest,
            "summary": summary,
        },
    }


# ===========================================================
# TOOL 13
# ===========================================================
@mcp.tool()
def explain_country_risk(iso3: str, year: int, mode: str = "auto") -> dict:
    """
    Generate a structured explanation of a country's climate risk profile.

    mode parameter controls which dimension is explained:
      - "vulnerability" : explains only WHY the country is vulnerable
                          (uses vulnerability sectors: food, water, health,
                           ecosystems, human_habitat, infrastructure).
                          Use when the user asks: "why is X vulnerable?" or
                          "what makes X at risk from climate change?"
      - "readiness"     : explains only WHY the country has low/high readiness
                          (uses readiness sectors: economic, governance, social).
                          Use when the user asks: "why is X's readiness low?"
                          or "what limits X's adaptive capacity?"
      - "auto"          : explains both vulnerability AND readiness dimensions
                          and produces a combined gain summary.
                          Use for generic questions like "explain X's climate
                          situation", "why is X's gain score low?", or any
                          question that does not clearly target one dimension.

    The chain for each active dimension is:
      get_vulnerability_drivers / get_readiness_drivers
        -> get_sector_deep_dive (top 3 weakest sectors)
          -> natural-language summary
    """
    iso3 = iso3.strip().upper()
    mode = mode.strip().lower()

    iso3_error = validate_iso3_exists(iso3)
    if iso3_error:
     return iso3_error

    if mode not in ("vulnerability", "readiness", "auto"):
        return {
            "ok": False,
            "error": {
                "type": "InvalidMode",
                "message": (
                    f"Invalid mode '{mode}'. "
                    "Must be 'vulnerability', 'readiness', or 'auto'."
                ),
            },
        }

    year_error = validate_year(year)
    if year_error:
        return year_error

    country = iso3_to_country(iso3)
    country_label = country or iso3

    # ── helper: deep-dive into a list of weak sector entries ──────────────────
    def _analyse_sectors(weak_sectors: list[dict]) -> list[dict]:
        analysis = []
        for sector_entry in weak_sectors:
            sector_name = sector_entry["indicator"]
            deep = get_sector_deep_dive(iso3, year, sector_name)
            if not deep["ok"]:
                continue
            analysis.append(
                {
                    "sector": sector_name,
                    "sector_value": sector_entry["value"],
                    "direction": sector_entry.get("direction"),
                    "dimension": sector_entry.get("dimension"),
                    "weakest_sub_indicators": deep["data"]["weakest_drivers"],
                    "strongest_sub_indicators": deep["data"]["strongest_drivers"],
                }
            )
        return analysis

    # ── helper: build narrative for one dimension ─────────────────────────────
    def _build_narrative(analysis: list[dict], dimension: str) -> str:
        if not analysis:
            return f"No sufficient {dimension} sector data available for {country_label}."

        if dimension == "vulnerability":
            sector_names = [s["sector"] for s in analysis]
            base = (
                f"{country_label}'s vulnerability is primarily driven by weaknesses in "
                + ", ".join(sector_names) + "."
            )
        else:
            sector_names = [s["sector"] for s in analysis]
            base = (
                f"{country_label}'s readiness is weakest in "
                + ", ".join(sector_names)
                + ", limiting its adaptive capacity."
            )

        detail_parts = []
        for s in analysis:
            drivers = [d["indicator"] for d in s["weakest_sub_indicators"]]
            if drivers:
                detail_parts.append(
                    f"In {s['sector']}, key issues include " + ", ".join(drivers)
                )
        detail = ". ".join(detail_parts)
        return (base + " " + detail).strip() if detail else base

    # ── VULNERABILITY MODE ────────────────────────────────────────────────────
    if mode == "vulnerability":
        vuln = get_vulnerability_drivers(iso3, year)
        if not vuln["ok"]:
            return vuln

        weak_vuln = vuln["data"]["vulnerability_drivers"]
        analysis = _analyse_sectors(weak_vuln)
        summary = _build_narrative(analysis, "vulnerability")

        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": country,
                "year": year,
                "mode": "vulnerability",
                "vulnerability_analysis": analysis,
                "summary": summary,
            },
        }

    # ── READINESS MODE ────────────────────────────────────────────────────────
    if mode == "readiness":
        read = get_readiness_drivers(iso3, year)
        if not read["ok"]:
            return read

        weak_read = read["data"]["readiness_drivers"]
        analysis = _analyse_sectors(weak_read)
        summary = _build_narrative(analysis, "readiness")

        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": country,
                "year": year,
                "mode": "readiness",
                "readiness_analysis": analysis,
                "summary": summary,
            },
        }

    # ── AUTO MODE (both dimensions) ───────────────────────────────────────────
    vuln = get_vulnerability_drivers(iso3, year)
    read = get_readiness_drivers(iso3, year)

    weak_vuln = vuln["data"]["vulnerability_drivers"] if vuln["ok"] else []
    weak_read = read["data"]["readiness_drivers"] if read["ok"] else []

    vuln_analysis = _analyse_sectors(weak_vuln)
    read_analysis = _analyse_sectors(weak_read)

    vuln_narrative = _build_narrative(vuln_analysis, "vulnerability")
    read_narrative = _build_narrative(read_analysis, "readiness")

    # Fetch index-level scores for gain summary
    index_rows = run_sql(
        f"""
        SELECT indicator, value
        FROM {TABLE_NAME}
        WHERE iso3 = ? AND year = ?
          AND category = 'index'
          AND indicator IN ('vulnerability', 'readiness', 'gain')
        """,
        (iso3, year),
    )
    index_scores = {row["indicator"]: row["value"] for row in index_rows}
    gain_val  = index_scores.get("gain")
    vuln_val  = index_scores.get("vulnerability")
    read_val  = index_scores.get("readiness")

    score_line = ""
    if gain_val is not None:
        score_line = (
            f"{country_label}'s ND-GAIN score is {gain_val:.1f}"
        )
        if vuln_val is not None:
            score_line += f" (vulnerability index: {vuln_val:.3f}"
            score_line += ", higher = more vulnerable)"
        if read_val is not None:
            score_line += f", readiness index: {read_val:.3f}"
            score_line += " (higher = more ready)"
        score_line += ". "

    full_summary = score_line + vuln_narrative + " " + read_narrative

    return {
        "ok": True,
        "data": {
            "iso3": iso3,
            "country": country,
            "year": year,
            "mode": "auto",
            "index_scores": index_scores,
            "vulnerability_analysis": vuln_analysis,
            "readiness_analysis": read_analysis,
            "summary": full_summary,
        },
    }


# ===========================================================
# TOOL 14
# ===========================================================
@mcp.tool()
def get_vulnerability_drivers(iso3: str, year: int) -> dict:
    """
    Return the main vulnerability drivers for a country by identifying the weakest
    vulnerability sectors (food, water, health, ecosystems, human_habitat, infrastructure).
    Filters strictly to dimension='vulnerability' so readiness sectors are never included.
    Uses direction-aware badness scoring: lower_is_better indicators, so higher raw
    values indicate worse performance.
    """
    iso3 = iso3.strip().upper()

    iso3_error = validate_iso3_exists(iso3)
    if iso3_error:
     return iso3_error

    year_error = validate_year(year)
    if year_error:
        return year_error

    country = iso3_to_country(iso3)

    rows = run_sql(
        f"""
        SELECT indicator, category, value, is_missing,
               dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE iso3 = ?
          AND year = ?
          AND category = 'sector'
          AND dimension = 'vulnerability'
          AND indicator NOT LIKE '%_delta'
        ORDER BY indicator
        """,
        (iso3, year),
    )

    if not rows:
        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": country,
                "year": year,
                "vulnerability_drivers": [],
                "summary": f"No vulnerability sector data found for {iso3}",
            },
        }

    sector_data = [
        {
            "indicator": row["indicator"],
            "value": None if row["value"] is None else float(row["value"]),
            "is_missing": bool(row["is_missing"]),
            "dimension": row.get("dimension"),
            "sector": row.get("sector"),
            "component": row.get("component"),
            "direction": row.get("direction"),
        }
        for row in rows
    ]

    weakest, strongest = sort_entries_by_badness(sector_data, top_n=3)
    country_label = country or iso3

    if weakest:
        summary = (
            f"{country_label}'s vulnerability is primarily driven by weaknesses in "
            + ", ".join(item["indicator"] for item in weakest)
            + ". These are the sectors where climate exposure and sensitivity are highest."
        )
    else:
        summary = f"No clear vulnerability drivers found for {country_label}."

    return {
        "ok": True,
        "data": {
            "iso3": iso3,
            "country": country,
            "year": year,
            "vulnerability_drivers": weakest,
            "strongest_vulnerability_sectors": strongest,
            "summary": summary,
        },
    }


# ===========================================================
# TOOL 15 (new) — get_readiness_drivers
# ===========================================================
@mcp.tool()
def get_readiness_drivers(iso3: str, year: int) -> dict:
    """
    Return the main readiness weaknesses for a country by identifying the weakest
    readiness sectors (economic, governance, social).
    Filters strictly to dimension='readiness' so vulnerability sectors are never included.
    Uses direction-aware badness scoring: readiness indicators are higher_is_better,
    so lower raw values indicate worse performance (higher badness).
    """
    iso3 = iso3.strip().upper()

    iso3_error = validate_iso3_exists(iso3)
    if iso3_error:
     return iso3_error

    year_error = validate_year(year)
    if year_error:
        return year_error

    country = iso3_to_country(iso3)

    rows = run_sql(
        f"""
        SELECT indicator, category, value, is_missing,
               dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE iso3 = ?
          AND year = ?
          AND category = 'sector'
          AND dimension = 'readiness'
          AND indicator NOT LIKE '%_delta'
        ORDER BY indicator
        """,
        (iso3, year),
    )

    if not rows:
        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": country,
                "year": year,
                "readiness_drivers": [],
                "summary": f"No readiness sector data found for {iso3}",
            },
        }

    sector_data = [
        {
            "indicator": row["indicator"],
            "value": None if row["value"] is None else float(row["value"]),
            "is_missing": bool(row["is_missing"]),
            "dimension": row.get("dimension"),
            "sector": row.get("sector"),
            "component": row.get("component"),
            "direction": row.get("direction"),
        }
        for row in rows
    ]

    # sort_entries_by_badness handles higher_is_better correctly:
    # badness = -value, so lowest readiness score = highest badness = weakest sector
    weakest, strongest = sort_entries_by_badness(sector_data, top_n=3)
    country_label = country or iso3

    if weakest:
        summary = (
            f"{country_label}'s readiness is weakest in "
            + ", ".join(item["indicator"] for item in weakest)
            + ". These sectors limit the country's capacity to adapt to climate change."
        )
    else:
        summary = f"No clear readiness weaknesses found for {country_label}."

    return {
        "ok": True,
        "data": {
            "iso3": iso3,
            "country": country,
            "year": year,
            "readiness_drivers": weakest,
            "strongest_readiness_sectors": strongest,
            "summary": summary,
        },
    }


# ===========================================================
# TOOL 16 (renumbered from 15)
# ===========================================================
@mcp.tool()
async def ingest_ndgain_data(force_refresh: bool = False, dry_run: bool = False) -> dict:
    """
    Discover the latest public ND-GAIN ZIP, compare its checksum to the last downloaded copy,
    download and extract it when changed, then run the local build and SQLite export scripts.

    Parameters:
    - force_refresh: download and rebuild even if the checksum is unchanged
    - dry_run: only discover the ZIP URL and report status; do not write files
    """
    result = {
        "ok": True,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "zip_downloaded": False,
        "zip_url": None,
        "zip_filename": None,
        "zip_sha256": None,
        "dry_run": dry_run,
        "force_refresh": force_refresh,
        "resources_files_written": 0,
        "parquet_rows": 0,
        "sqlite_rows": 0,
    }

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    RAW_RESOURCES_DIR.parent.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    async with httpx.AsyncClient(
        headers={"User-Agent": "ClimateGPT-MCP/1.0"},
        follow_redirects=True,
        timeout=120,
    ) as client:
        try:
            zip_url, zip_filename = await _find_zip_url(client)
            result["zip_url"] = zip_url
            result["zip_filename"] = zip_filename
            log.info("ingest | found ZIP: %s", zip_url)
        except Exception as exc:
            log.error("ingest | DiscoveryError: %s", exc)
            return {
                "ok": False,
                "error": {"type": "DiscoveryError", "message": str(exc)},
            }

        if dry_run:
            result["status_detail"] = "dry_run_complete"
            return result

        try:
            zip_bytes = await _download_zip(client, zip_url)
        except Exception as exc:
            log.error("ingest | DownloadError: %s", exc)
            return {
                "ok": False,
                "error": {"type": "DownloadError", "message": str(exc)},
            }

    new_hash = hashlib.sha256(zip_bytes).hexdigest()
    result["zip_sha256"] = new_hash

    old_hash = CHECKSUM_PATH.read_text().strip() if CHECKSUM_PATH.exists() else ""
    if not force_refresh and old_hash == new_hash:
        result["status_detail"] = "no_new_data_checksum_unchanged"
        return result

    try:
        LAST_ZIP_PATH.write_bytes(zip_bytes)
        CHECKSUM_PATH.write_text(new_hash)
        result["zip_downloaded"] = True

        files_written = _replace_resources_from_zip(zip_bytes)
        result["resources_files_written"] = files_written

        parquet_rows, sqlite_rows = _run_local_pipeline()
        result["parquet_rows"] = parquet_rows
        result["sqlite_rows"] = sqlite_rows
        result["status_detail"] = "ingestion_complete"

        status_payload = {
            "last_ingest_utc": datetime.now(timezone.utc).isoformat(),
            "zip_sha256": new_hash,
            "parquet_rows": parquet_rows,
            "sqlite_rows": sqlite_rows,
            "zip_filename": zip_filename,
        }
        DATA_STATUS_PATH.write_text(json.dumps(status_payload, indent=2))
        log.info("ingest | data_status.json updated")

        return result

    except Exception as exc:
        log.error("ingest | PipelineRebuildError: %s", exc)
        return {
            "ok": False,
            "error": {
                "type": "PipelineRebuildError",
                "message": str(exc),
            },
        }
# ===========================================================
# TOOL 17 (renumbered from 16)
# ===========================================================    
    
@mcp.tool()
def get_indicator_rank(iso3: str, year: int, indicator: str) -> dict:
    """
    Return a country's global rank and percentile for a given indicator and year.
    Uses indicator direction to determine whether higher or lower values rank better.
    """
    iso3 = iso3.strip().upper()
    indicator = indicator.strip().lower()

    iso3_error = validate_iso3_exists(iso3)
    if iso3_error:
     return iso3_error

    year_error = validate_year(year)
    if year_error:
        return year_error

    supported = get_supported_indicators()
    if indicator not in supported:
        return {
            "ok": False,
            "error": {
                "type": "IndicatorNotSupported",
                "message": f"Unsupported indicator: {indicator}",
            },
        }

    # Get this country's value
    row = run_sql_one(
        f"""
        SELECT iso3, country, year, indicator, value, is_missing,
               category, dimension, sector, component, direction
        FROM {TABLE_NAME}
        WHERE iso3 = ?
          AND year = ?
          AND indicator = ?
        LIMIT 1
        """,
        (iso3, year, indicator),
    )

    if row is None or row["value"] is None or bool(row["is_missing"]):
        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": iso3_to_country(iso3),
                "year": year,
                "indicator": indicator,
                "value": None,
                "rank": None,
                "total_countries": 0,
                "percentile": None,
                "message": "No valid value available for ranking.",
            },
        }

    value = float(row["value"])
    direction = row.get("direction")

    # Decide ranking direction
    # higher_is_better -> rank 1 = highest value
    # lower_is_better  -> rank 1 = lowest value
    if direction == "lower_is_better":
        better_op = "<"
    else:
        better_op = ">"

    # Count countries with valid values
    total_row = run_sql_one(
        f"""
        SELECT COUNT(*) AS total
        FROM {TABLE_NAME}
        WHERE year = ?
          AND indicator = ?
          AND is_missing = 0
          AND value IS NOT NULL
        """,
        (year, indicator),
    )
    total = int(total_row["total"]) if total_row else 0

    if total == 0:
        return {
            "ok": True,
            "data": {
                "iso3": iso3,
                "country": row["country"],
                "year": year,
                "indicator": indicator,
                "value": value,
                "rank": None,
                "total_countries": 0,
                "percentile": None,
                "direction": direction,
                "message": "No valid countries available for ranking.",
            },
        }

    # Competition rank: countries strictly better + 1
    rank_row = run_sql_one(
        f"""
        SELECT COUNT(*) + 1 AS rank
        FROM {TABLE_NAME}
        WHERE year = ?
          AND indicator = ?
          AND is_missing = 0
          AND value IS NOT NULL
          AND value {better_op} ?
        """,
        (year, indicator, value),
    )
    rank = int(rank_row["rank"]) if rank_row else None
    percentile = compute_percentile(rank, total) if rank else None

    if direction == "lower_is_better":
        interpretation = "Lower values rank better for this indicator."
    else:
        interpretation = "Higher values rank better for this indicator."

    return {
        "ok": True,
        "data": {
            "iso3": row["iso3"],
            "country": row["country"],
            "year": int(row["year"]),
            "indicator": row["indicator"],
            "value": value,
            "rank": rank,
            "total_countries": total,
            "percentile": percentile,
            "category": row.get("category"),
            "dimension": row.get("dimension"),
            "sector": row.get("sector"),
            "component": row.get("component"),
            "direction": direction,
            "interpretation": interpretation,
        },
    }
# ===========================================================
# TOOL 18 (renumbered from 17)
# ===========================================================

@mcp.tool()
def compare_country_explanations(
    iso3_a: str,
    iso3_b: str,
    year: int,
    mode: str = "auto"
) -> dict:
    """
    Compare two countries' climate explanations in a structured way.

    mode:
    - vulnerability : compare vulnerability-side reasoning only
    - readiness     : compare readiness-side reasoning only
    - auto          : compare both dimensions
    """
    iso3_a = iso3_a.strip().upper()
    iso3_b = iso3_b.strip().upper()
    mode = mode.strip().lower()
    iso3_a_error = validate_iso3_exists(iso3_a)
    if iso3_a_error:
     return iso3_a_error

    iso3_b_error = validate_iso3_exists(iso3_b)
    if iso3_b_error:
     return iso3_b_error

    if mode not in ("vulnerability", "readiness", "auto"):
        return {
            "ok": False,
            "error": {
                "type": "InvalidMode",
                "message": "mode must be 'vulnerability', 'readiness', or 'auto'",
            },
        }

    year_error = validate_year(year)
    if year_error:
        return year_error

    country_a = iso3_to_country(iso3_a) or iso3_a
    country_b = iso3_to_country(iso3_b) or iso3_b

    exp_a = explain_country_risk(iso3_a, year, mode=mode)
    exp_b = explain_country_risk(iso3_b, year, mode=mode)

    if not exp_a["ok"]:
        return exp_a
    if not exp_b["ok"]:
        return exp_b

    data_a = exp_a["data"]
    data_b = exp_b["data"]

    def get_analysis_blocks(data: dict, selected_mode: str) -> dict:
        if selected_mode == "vulnerability":
            return {
                "vulnerability_analysis": data.get("vulnerability_analysis", []),
                "readiness_analysis": [],
            }
        if selected_mode == "readiness":
            return {
                "vulnerability_analysis": [],
                "readiness_analysis": data.get("readiness_analysis", []),
            }
        return {
            "vulnerability_analysis": data.get("vulnerability_analysis", []),
            "readiness_analysis": data.get("readiness_analysis", []),
        }

    analysis_a = get_analysis_blocks(data_a, mode)
    analysis_b = get_analysis_blocks(data_b, mode)

    def extract_sector_names(analysis_list: list[dict]) -> list[str]:
        return [item["sector"] for item in analysis_list if "sector" in item]

    vuln_sectors_a = extract_sector_names(analysis_a["vulnerability_analysis"])
    vuln_sectors_b = extract_sector_names(analysis_b["vulnerability_analysis"])

    read_sectors_a = extract_sector_names(analysis_a["readiness_analysis"])
    read_sectors_b = extract_sector_names(analysis_b["readiness_analysis"])

    def extract_driver_names(analysis_list: list[dict], sub_key: str) -> list[str]:
        names = []
        for block in analysis_list:
            for item in block.get(sub_key, []):
                indicator = item.get("indicator")
                if indicator:
                    names.append(indicator)

        seen = set()
        ordered = []
        for name in names:
            if name not in seen:
                seen.add(name)
                ordered.append(name)
        return ordered

    vuln_drivers_a = extract_driver_names(
        analysis_a["vulnerability_analysis"], "weakest_sub_indicators"
    )
    vuln_drivers_b = extract_driver_names(
        analysis_b["vulnerability_analysis"], "weakest_sub_indicators"
    )

    read_drivers_a = extract_driver_names(
        analysis_a["readiness_analysis"], "weakest_sub_indicators"
    )
    read_drivers_b = extract_driver_names(
        analysis_b["readiness_analysis"], "weakest_sub_indicators"
    )

    def build_comparison_block(list_a: list[str], list_b: list[str]) -> dict:
        shared = sorted(set(list_a).intersection(list_b))
        unique_a = [x for x in list_a if x not in shared]
        unique_b = [x for x in list_b if x not in shared]
        return {
            "shared": shared,
            "unique_to_a": unique_a,
            "unique_to_b": unique_b,
        }

    vulnerability_sector_comparison = build_comparison_block(vuln_sectors_a, vuln_sectors_b)
    readiness_sector_comparison = build_comparison_block(read_sectors_a, read_sectors_b)

    vulnerability_driver_comparison = build_comparison_block(vuln_drivers_a, vuln_drivers_b)
    readiness_driver_comparison = build_comparison_block(read_drivers_a, read_drivers_b)

    summary_parts = []

    if mode in ("vulnerability", "auto"):
        if vulnerability_sector_comparison["shared"]:
            summary_parts.append(
                f"Both {country_a} and {country_b} show vulnerability weaknesses in "
                + ", ".join(vulnerability_sector_comparison["shared"]) + "."
            )
        if vulnerability_sector_comparison["unique_to_a"]:
            summary_parts.append(
                f"{country_a} has more distinct vulnerability weakness in "
                + ", ".join(vulnerability_sector_comparison["unique_to_a"]) + "."
            )
        if vulnerability_sector_comparison["unique_to_b"]:
            summary_parts.append(
                f"{country_b} has more distinct vulnerability weakness in "
                + ", ".join(vulnerability_sector_comparison["unique_to_b"]) + "."
            )

    if mode in ("readiness", "auto"):
        if readiness_sector_comparison["shared"]:
            summary_parts.append(
                f"Both {country_a} and {country_b} share readiness weakness in "
                + ", ".join(readiness_sector_comparison["shared"]) + "."
            )
        if readiness_sector_comparison["unique_to_a"]:
            summary_parts.append(
                f"{country_a} has more distinct readiness weakness in "
                + ", ".join(readiness_sector_comparison["unique_to_a"]) + "."
            )
        if readiness_sector_comparison["unique_to_b"]:
            summary_parts.append(
                f"{country_b} has more distinct readiness weakness in "
                + ", ".join(readiness_sector_comparison["unique_to_b"]) + "."
            )

    if mode == "auto":
        index_scores_a = data_a.get("index_scores", {})
        index_scores_b = data_b.get("index_scores", {})

        gain_a = index_scores_a.get("gain")
        gain_b = index_scores_b.get("gain")
        vuln_a = index_scores_a.get("vulnerability")
        vuln_b = index_scores_b.get("vulnerability")
        read_a = index_scores_a.get("readiness")
        read_b = index_scores_b.get("readiness")

        score_bits = []
        if gain_a is not None and gain_b is not None:
            score_bits.append(
                f"ND-GAIN score: {country_a}={gain_a:.1f}, {country_b}={gain_b:.1f}"
            )
        if vuln_a is not None and vuln_b is not None:
            score_bits.append(
                f"vulnerability: {country_a}={vuln_a:.3f}, {country_b}={vuln_b:.3f}"
            )
        if read_a is not None and read_b is not None:
            score_bits.append(
                f"readiness: {country_a}={read_a:.3f}, {country_b}={read_b:.3f}"
            )

        if score_bits:
            summary_parts.insert(0, " | ".join(score_bits) + ".")

    if not summary_parts:
        summary_parts.append(
            f"No strong structured differences were found between {country_a} and {country_b}."
        )

    return {
        "ok": True,
        "data": {
            "year": year,
            "mode": mode,
            "country_a": {
                "iso3": iso3_a,
                "country": country_a,
                "summary": data_a.get("summary"),
                "vulnerability_analysis": analysis_a["vulnerability_analysis"],
                "readiness_analysis": analysis_a["readiness_analysis"],
                "index_scores": data_a.get("index_scores", {}),
            },
            "country_b": {
                "iso3": iso3_b,
                "country": country_b,
                "summary": data_b.get("summary"),
                "vulnerability_analysis": analysis_b["vulnerability_analysis"],
                "readiness_analysis": analysis_b["readiness_analysis"],
                "index_scores": data_b.get("index_scores", {}),
            },
            "comparison": {
                "vulnerability_sector_comparison": vulnerability_sector_comparison,
                "readiness_sector_comparison": readiness_sector_comparison,
                "vulnerability_driver_comparison": vulnerability_driver_comparison,
                "readiness_driver_comparison": readiness_driver_comparison,
                "summary": " ".join(summary_parts),
            },
        },
    }


# ===========================================================
# TOOL 19 — list_indicators
# ===========================================================
@mcp.tool()
def list_indicators(dimension: str | None = None, sector: str | None = None) -> dict:
    """
    Return all valid indicator names available in the dataset.
    Use this BEFORE calling any tool that accepts an indicator parameter
    to look up the exact name and avoid silent failures.

    Parameters:
    - dimension: optional filter e.g. 'vulnerability' or 'readiness'
    - sector: optional filter e.g. 'food', 'health', 'governance'
    """
    allowed_dimensions = {"vulnerability", "readiness"}
    allowed_sectors = {
        "food",
        "water",
        "health",
        "ecosystems",
        "human_habitat",
        "infrastructure",
        "economic",
        "governance",
        "social",
    }

    sector_aliases = {
        "habitat": "human_habitat",
        "human habitat": "human_habitat",
        "human-habitat": "human_habitat",
        "human_habitat": "human_habitat",
        "ecosystem": "ecosystems",
    }

    if dimension is not None:
        dimension = dimension.strip().lower()

        # optional typo normalization
        if dimension == "adaption":
            dimension = "adaptation"

        if dimension == "adaptation":
            return {
                "ok": False,
                "error": {
                    "type": "UnsupportedDimension",
                    "message": (
                        "Unsupported dimension: adaptation. "
                        "Valid dimensions are: vulnerability, readiness."
                    ),
                },
            }

        if dimension not in allowed_dimensions:
            return {
                "ok": False,
                "error": {
                    "type": "UnsupportedDimension",
                    "message": (
                        f"Unsupported dimension: {dimension}. "
                        "Valid dimensions are: vulnerability, readiness."
                    ),
                },
            }

    if sector is not None:
        sector = sector.strip().lower().replace("-", "_")
        sector = sector_aliases.get(sector, sector)

        if sector not in allowed_sectors:
            return {
                "ok": False,
                "error": {
                    "type": "UnsupportedSector",
                    "message": (
                        f"Unsupported sector: {sector}. "
                        "Valid sectors are: food, water, health, ecosystems, "
                        "human_habitat, infrastructure, economic, governance, social."
                    ),
                },
            }

    params: list = []

    query = f"""
        SELECT DISTINCT indicator, category, dimension, sector, direction
        FROM {TABLE_NAME}
        WHERE indicator IS NOT NULL
    """

    if dimension:
        query += " AND dimension = ?"
        params.append(dimension)

    if sector:
        query += " AND sector = ?"
        params.append(sector)

    query += " ORDER BY dimension, sector, indicator"

    rows = run_sql(query, tuple(params))

    results = [
        {
            "indicator": row["indicator"],
            "category": row["category"],
            "dimension": row["dimension"],
            "sector": row["sector"],
            "direction": row["direction"],
        }
        for row in rows
    ]

    grouped: dict = {}
    for r in results:
        dim = r["dimension"] or "other"
        grouped.setdefault(dim, []).append(r)

    return {
        "ok": True,
        "data": {
            "total": len(results),
            "filters": {
                "dimension": dimension,
                "sector": sector,
            },
            "grouped_by_dimension": grouped,
            "flat_list": [r["indicator"] for r in results],
        },
    }


# ===========================================================
# TOOL 20 — get_regional_summary
# ===========================================================
@mcp.tool()
def get_regional_summary(region: str, year: int, indicator: str = "vulnerability") -> dict:
    """
    Return aggregated climate statistics (mean, min, max, worst/best country)
    for a named region or a custom comma-separated list of ISO3 codes.

    Available regions: west_africa, east_africa, south_asia, southeast_asia,
    latin_america, central_america, middle_east, central_asia, sub_saharan_africa.
    Or pass custom ISO3 codes: e.g. 'IND,BGD,PAK,LKA'

    Parameters:
    - region: region name or comma-separated ISO3 list
    - year: year to query (1995-2023)
    - indicator: indicator to aggregate (default: 'vulnerability')
    """
    year_error = validate_year(year)
    if year_error:
        return year_error

    indicator = indicator.strip().lower()
    supported = get_supported_indicators()
    if indicator not in supported:
        return {
            "ok": False,
            "error": {
                "type": "IndicatorNotSupported",
                "message": f"Unsupported indicator: '{indicator}'. Call list_indicators to see valid names.",
            },
        }

    region_key = region.strip().lower().replace(" ", "_").replace("-", "_")

    if region_key in REGION_MAP:
        iso3_list = REGION_MAP[region_key]
        region_name = region_key.replace("_", " ").title()
    elif "," in region:
        iso3_list = [c.strip().upper() for c in region.split(",") if c.strip()]
        invalid_iso3 = [iso for iso in iso3_list if iso3_to_country(iso) is None]
        if invalid_iso3:
            return {
                "ok": False,
                "error": {
                    "type": "CountryNotFound",
                    "message": f"Invalid ISO3 code(s): {', '.join(invalid_iso3)}",
                },
            }
        region_name = "Custom region"
    else:
        return {
            "ok": False,
            "error": {
                "type": "RegionNotFound",
                "message": f"Unknown region: '{region}'. Available: {list(REGION_MAP.keys())}",
            },
        }

    if not iso3_list:
        return {
            "ok": False,
            "error": {
                "type": "EmptyRegion",
                "message": "Region has no countries.",
            },
        }

    placeholders = ",".join("?" * len(iso3_list))
    rows = run_sql(
        f"""
        SELECT iso3, country, value, direction
        FROM {TABLE_NAME}
        WHERE indicator = ?
          AND year = ?
          AND iso3 IN ({placeholders})
          AND is_missing = 0
          AND value IS NOT NULL
        ORDER BY value DESC
        """,
        tuple([indicator, year] + iso3_list),
    )

    if not rows:
        return {
            "ok": True,
            "data": {
                "region": region_name,
                "year": year,
                "indicator": indicator,
                "country_count": 0,
                "message": "No data found.",
            },
        }

    values = [float(r["value"]) for r in rows]
    direction = rows[0]["direction"] if rows else None
    higher_is_worse = direction == "lower_is_better"

    worst_row = rows[0] if higher_is_worse else rows[-1]
    best_row = rows[-1] if higher_is_worse else rows[0]

    return {
        "ok": True,
        "data": {
            "region": region_name,
            "year": year,
            "indicator": indicator,
            "direction": direction,
            "country_count": len(values),
            "mean": round(sum(values) / len(values), 4),
            "min": round(min(values), 4),
            "max": round(max(values), 4),
            "worst_country": {
                "iso3": worst_row["iso3"],
                "country": worst_row["country"],
                "value": float(worst_row["value"]),
            },
            "best_country": {
                "iso3": best_row["iso3"],
                "country": best_row["country"],
                "value": float(best_row["value"]),
            },
            "all_countries": [
                {
                    "iso3": r["iso3"],
                    "country": r["country"],
                    "value": float(r["value"]),
                }
                for r in rows
            ],
        },
    }


# ===========================================================
# TOOL 21 — find_peer_countries
# ===========================================================
@mcp.tool()
def find_peer_countries(iso3: str, year: int, top_n: int = 5) -> dict:
    """
    Find the N countries most similar to a given country based on Euclidean
    distance across all 9 sector scores. Use before compare_country_explanations
    to find meaningful peers without guessing.

    Parameters:
    - iso3: target country ISO3 code
    - year: year to compare (1995-2023)
    - top_n: number of peer countries to return (default 5, max 20)
    """
    iso3 = iso3.strip().upper()

    year_error = validate_year(year)
    if year_error:
        return year_error

    if top_n <= 0 or top_n > 20:
        return {
            "ok": False,
            "error": {
                "type": "InvalidTopN",
                "message": "top_n must be between 1 and 20",
            },
        }

    target_country = iso3_to_country(iso3)
    if not target_country:
        return {
            "ok": False,
            "error": {
                "type": "CountryNotFound",
                "message": f"No country found for ISO3 code: {iso3}",
            },
        }

    sectors = [
        "food",
        "water",
        "health",
        "ecosystems",
        "human_habitat",
        "infrastructure",
        "economic",
        "governance",
        "social",
    ]

    rows = run_sql(
        f"""
        SELECT iso3, country, sector, value
        FROM {TABLE_NAME}
        WHERE year = ?
          AND sector IN ({','.join('?' * len(sectors))})
          AND category = 'sector'
          AND is_missing = 0
          AND value IS NOT NULL
        ORDER BY iso3, sector
        """,
        tuple([year] + sectors),
    )

    if not rows:
        return {
            "ok": False,
            "error": {
                "type": "NoData",
                "message": f"No sector data found for year {year}",
            },
        }

    country_vectors: dict[str, dict[str, float]] = {}
    country_names: dict[str, str] = {}

    for row in rows:
        c = row["iso3"]
        country_vectors.setdefault(c, {})
        country_vectors[c][row["sector"]] = float(row["value"])
        country_names[c] = row["country"]

    if iso3 not in country_vectors:
        return {
            "ok": False,
            "error": {
                "type": "NoData",
                "message": f"No sector data for {iso3} in {year}",
            },
        }

    target_vec = country_vectors[iso3]
    target_sectors = set(target_vec.keys())

    distances = []
    for other_iso3, other_vec in country_vectors.items():
        if other_iso3 == iso3:
            continue

        common = target_sectors & set(other_vec.keys())
        if len(common) < 3:
            continue

        dist = sum((target_vec[s] - other_vec[s]) ** 2 for s in common) ** 0.5

        distances.append(
            {
                "iso3": other_iso3,
                "country": country_names.get(other_iso3, other_iso3),
                "distance": round(dist, 4),
                "sectors_compared": len(common),
            }
        )

    distances.sort(key=lambda x: x["distance"])

    return {
        "ok": True,
        "data": {
            "iso3": iso3,
            "country": target_country,
            "year": year,
            "peers": distances[:top_n],
            "note": "Lower distance = more similar climate profile. Use compare_country_explanations on these pairs for deeper analysis.",
        },
    }

# ===========================================================
# TOOL 22 — batch_country_profiles
# ===========================================================
@mcp.tool()
def batch_country_profiles(iso3_list: list[str], year: int) -> dict:
    """
    Return a compact climate profile (vulnerability, readiness, gain + weakest sectors)
    for multiple countries in a single call. Collapses many separate tool calls into one.

    Parameters:
    - iso3_list: list of ISO3 codes, up to 20
    - year: year to query (1995-2023)
    """
    if not iso3_list:
        return {
            "ok": False,
            "error": {
                "type": "EmptyInput",
                "message": "iso3_list cannot be empty",
            },
        }

    if len(iso3_list) > 20:
        return {
            "ok": False,
            "error": {
                "type": "TooManyCountries",
                "message": "Maximum 20 countries per batch call",
            },
        }

    year_error = validate_year(year)
    if year_error:
        return year_error

    iso3_list = [c.strip().upper() for c in iso3_list]

    invalid_iso3 = [iso for iso in iso3_list if iso3_to_country(iso) is None]
    if invalid_iso3:
      return {
        "ok": False,
        "error": {
            "type": "CountryNotFound",
            "message": f"Invalid ISO3 code(s): {', '.join(invalid_iso3)}",
        },
    }

    placeholders = ",".join("?" * len(iso3_list))

    index_rows = run_sql(
        f"""
        SELECT iso3, country, indicator, value, direction
        FROM {TABLE_NAME}
        WHERE year = ?
          AND iso3 IN ({placeholders})
          AND category = 'index'
          AND is_missing = 0
          AND value IS NOT NULL
        ORDER BY iso3, indicator
        """,
        tuple([year] + iso3_list),
    )

    sector_rows = run_sql(
        f"""
        SELECT iso3, sector, dimension, value, direction
        FROM {TABLE_NAME}
        WHERE year = ?
          AND iso3 IN ({placeholders})
          AND category = 'sector'
          AND is_missing = 0
          AND value IS NOT NULL
        ORDER BY iso3, dimension, sector
        """,
        tuple([year] + iso3_list),
    )

    index_scores: dict[str, dict] = {}
    for row in index_rows:
        c = row["iso3"]
        index_scores.setdefault(c, {"country": row["country"]})
        index_scores[c][row["indicator"]] = {
            "value": float(row["value"]),
            "direction": row["direction"],
        }

    sector_scores: dict[str, dict] = defaultdict(lambda: defaultdict(list))
    for row in sector_rows:
        badness = compute_badness(float(row["value"]), row["direction"])
        sector_scores[row["iso3"]][row["dimension"]].append(
            {
                "sector": row["sector"],
                "value": float(row["value"]),
                "badness": badness,
            }
        )

    profiles = []
    not_found = []

    for iso3 in iso3_list:
        if iso3 not in index_scores:
            not_found.append(iso3)
            continue

        idx = index_scores[iso3]
        vuln_sectors = sorted(
            sector_scores[iso3].get("vulnerability", []),
            key=lambda x: (x["badness"] or 0),
            reverse=True,
        )
        ready_sectors = sorted(
            sector_scores[iso3].get("readiness", []),
            key=lambda x: (x["badness"] or 0),
            reverse=True,
        )

        profiles.append(
            {
                "iso3": iso3,
                "country": idx.get("country", iso3),
                "year": year,
                "scores": {
                    "vulnerability": idx.get("vulnerability", {}).get("value"),
                    "readiness": idx.get("readiness", {}).get("value"),
                    "gain": idx.get("gain", {}).get("value"),
                },
                "weakest_vulnerability_sector": vuln_sectors[0]["sector"] if vuln_sectors else None,
                "weakest_readiness_sector": ready_sectors[0]["sector"] if ready_sectors else None,
            }
        )

    return {
        "ok": True,
        "data": {
            "year": year,
            "requested": len(iso3_list),
            "found": len(profiles),
            "not_found": not_found,
            "profiles": profiles,
        },
    }

# ===========================================================
# TOOL 23 — get_data_status
# ===========================================================
@mcp.tool()
def get_data_status() -> dict:
    """
    Return the status of the ND-GAIN dataset currently loaded on the server.
    Shows last ingest time, row counts, year range, and checksum.
    Useful for verifying data freshness without triggering a new ingest.
    """
    status: dict = {
        "sqlite_exists": SQLITE_PATH.exists(),
        "parquet_exists": DATA_PATH.exists(),
        "checksum_exists": CHECKSUM_PATH.exists(),
    }

    if CHECKSUM_PATH.exists():
        status["last_zip_sha256"] = CHECKSUM_PATH.read_text().strip()

    if DATA_STATUS_PATH.exists():
        try:
            saved = json.loads(DATA_STATUS_PATH.read_text())
            status["last_ingest_utc"] = saved.get("last_ingest_utc")
            status["parquet_rows"] = saved.get("parquet_rows")
            status["sqlite_rows"] = saved.get("sqlite_rows")
            status["zip_filename"] = saved.get("zip_filename")
        except Exception:
            status["status_file_error"] = "Could not read data_status.json"
    else:
        status["last_ingest_utc"] = None
        status["note"] = "No status file yet. Run ingest_ndgain_data once to create it."

    if SQLITE_PATH.exists():
        try:
            row = run_sql_one(f"SELECT COUNT(*) AS cnt FROM {TABLE_NAME}")
            status["live_sqlite_rows"] = row["cnt"] if row else None
        except Exception:
            status["live_sqlite_rows"] = None

    if SQLITE_PATH.exists():
        try:
            row = run_sql_one(
                f"SELECT MIN(year) AS min_year, MAX(year) AS max_year FROM {TABLE_NAME}"
            )
            if row:
                status["year_range"] = {
                    "min": row["min_year"],
                    "max": row["max_year"],
                }
        except Exception:
            pass

    return {
        "ok": True,
        "data": status,
    }

# ===========================================================
# STARTUP
# ===========================================================
if __name__ == "__main__":
    print("🚀 Starting ND-GAIN MCP server")
    print(f"📁 SQLite DB: {SQLITE_PATH}")
    print(f"📁 Parquet Cache: {DATA_PATH}")

    # ── SQLite check — build from Parquet if missing ──────────────────────
    # If the SQLite file doesn't exist yet but Parquet does, run the export
    # script automatically so the server is fully functional on first boot.
    if not SQLITE_PATH.exists():
        if DATA_PATH.exists():
            print("⚠️  SQLite file not found — building from existing Parquet ...")
            log.info("SQLite missing — running export_parquet_to_sqlite.py ...")
            try:
                proc = subprocess.run(
                    [sys.executable, str(EXPORT_SCRIPT)],
                    capture_output=True,
                    text=True,
                    cwd=str(BASE_DIR),
                )
                if proc.returncode == 0:
                    print("✅ SQLite created successfully")
                    log.info("SQLite created successfully from Parquet")
                else:
                    print(f"❌ SQLite export failed:\n{proc.stderr[-500:]}")
                    log.error("SQLite export failed: %s", proc.stderr[-500:])
            except Exception as exc:
                print(f"❌ SQLite export error: {exc}")
                log.error("SQLite export error: %s", exc)
        else:
            print("❌ Neither SQLite nor Parquet found — run ingest_ndgain_data first")
            log.error("Neither SQLite nor Parquet found at startup")
    else:
        try:
            validate_sqlite_schema()
            print("✅ SQLite schema validated")
            log.info("SQLite schema validated OK")
        except Exception as exc:
            print(f"⚠️ SQLite validation warning: {exc}")
            log.warning("SQLite validation warning: %s", exc)

    print("\n📊 Core Data Tools:")
    print("- lookup_iso3")
    print("- get_indicator_value")
    print("- get_indicator_timeseries")
    print("- compare_countries_indicator")
    print("- top_countries_by_indicator")
    print("- get_country_breakdown")
    print("- get_indicator_rank")
    print("- list_indicators")

    print("\n📈 Analytical Tools:")
    print("- get_most_vulnerable_countries")
    print("- get_high_risk_countries")
    print("- get_top_improvers_by_indicator")
    print("- get_worsening_countries_by_indicator")
    print("- get_regional_summary")
    print("- find_peer_countries")
    print("- batch_country_profiles")

    print("\n🧠 Intelligence Tools:")
    print("- get_country_driver_profile")
    print("- get_sector_deep_dive")
    print("- explain_country_risk")
    print("- get_vulnerability_drivers")
    print("- get_readiness_drivers")
    print("- compare_country_explanations")

    print("\n🔄 Operations Tools:")
    print("- ingest_ndgain_data")
    print("- get_data_status")

    print("\n🌐 Server running at: http://0.0.0.0:8000/sse\n")

    # ── Auto-startup ingest check ──────────────────────────────────────────
    # Runs ingest_ndgain_data in a background daemon thread on every boot.
    # If the ND-GAIN ZIP checksum is unchanged → logs "data is current".
    # If new data is detected → downloads, rebuilds Parquet + SQLite, resets cache.
    # daemon=True means this thread will not block server shutdown.
    def _startup_ingest() -> None:
        log.info("Startup ingest check: beginning background data freshness check …")
        try:
            result = asyncio.run(
                ingest_ndgain_data(dry_run=False, force_refresh=False)
            )
            if not result.get("ok"):
                log.warning(
                    "Startup ingest check: finished with error — %s",
                    result.get("error", {}).get("message", "unknown error"),
                )
            elif result.get("status_detail", "").startswith("no_new_data"):
                log.info("Startup ingest check: data is current — no update needed")
            elif result.get("status_detail") == "ingestion_complete":
                log.info(
                    "Startup ingest check: NEW DATA ingested — "
                    "parquet_rows=%s  sqlite_rows=%s",
                    result.get("parquet_rows", "?"),
                    result.get("sqlite_rows", "?"),
                )
            else:
                log.info("Startup ingest check: completed — %s", result.get("status_detail"))
        except Exception as exc:
            log.error("Startup ingest check: unexpected error — %s", exc, exc_info=True)

    threading.Thread(target=_startup_ingest, daemon=True, name="startup-ingest").start()
    log.info("Startup ingest thread launched (background)")

    import os
    mcp.run(transport="sse")