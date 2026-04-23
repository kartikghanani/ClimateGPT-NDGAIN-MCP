import asyncio
import csv
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from mcp import ClientSession
from mcp.client.sse import sse_client

print("### FINAL CLIMATE INTEGRATION SCRIPT LOADED ###")

MCP_SERVER_URL = "http://127.0.0.1:8000/sse"
CLIMATEGPT_URL = "https://erasmus.ai/models/climategpt_8b_latest/v1"
CLIMATEGPT_AUTH = ("ai", "4climate")
MODEL = "/cache/climategpt_8b_latest"
REQUEST_TIMEOUT = 90

TEST_CASES_FILE = "tests/tool_use_cases.json"

INDICATOR_ALIASES = {
    "vulnerability score": "vulnerability",
    "readiness score": "readiness",
    "gain score": "gain",
    "vulnerability index": "vulnerability",
    "readiness index": "readiness",
    "nd-gain score": "gain",
}

INDICATOR_LABELS = {
    "projected_change_of_deaths_from_climate_change_induced_diseases": "projected deaths from climate-related diseases",
    "projected_change_in_vector_borne_disease": "projected spread of vector-borne disease",
    "medical_staff": "availability of medical staff",
    "agricultural_capacity": "agricultural capacity",
    "projected_change_of_cereal_yields": "projected change in cereal yields",
    "child_malnutrition": "child malnutrition",
    "water_dependency_ratio": "water dependency ratio",
    "slum_population": "share of population living in slums",
    "business_environment": "business environment",
    "access_to_improved_sanitation_facilities": "access to improved sanitation facilities",
    "rural_population": "rural population pressure",
}

TOOL_EQUIVALENTS = {
    "get_vulnerability_drivers": {"get_vulnerability_drivers", "explain_country_risk"},
    "explain_country_risk": {"explain_country_risk", "get_vulnerability_drivers"},
    "compare_country_explanations": {"compare_country_explanations"},
    "get_indicator_value": {"get_indicator_value"},
    "get_indicator_rank": {"get_indicator_rank"},
    "get_indicator_timeseries": {"get_indicator_timeseries"},
    "compare_countries_indicator": {"compare_countries_indicator"},
    "top_countries_by_indicator": {"top_countries_by_indicator"},
    "get_country_breakdown": {"get_country_breakdown"},
    "get_most_vulnerable_countries": {"get_most_vulnerable_countries"},
    "get_high_risk_countries": {"get_high_risk_countries"},
    "get_top_improvers_by_indicator": {"get_top_improvers_by_indicator"},
    "get_worsening_countries_by_indicator": {"get_worsening_countries_by_indicator"},
    "get_sector_deep_dive": {"get_sector_deep_dive"},
    "get_readiness_drivers": {"get_readiness_drivers"},
}

VALID_SECTOR_NAMES = {
    "food",
    "water",
    "health",
    "ecosystems",
    "ecosystem services",
    "human habitat",
    "infrastructure",
    "economic",
    "governance",
    "social",
}

REGION_DISPLAY_TO_KEY = {
    "west africa": "west_africa",
    "east africa": "east_africa",
    "south asia": "south_asia",
    "southeast asia": "southeast_asia",
    "latin america": "latin_america",
    "central america": "central_america",
    "middle east": "middle_east",
    "central asia": "central_asia",
    "sub-saharan africa": "sub_saharan_africa",
    "sub saharan africa": "sub_saharan_africa",
}


def normalize_quotes(text: str) -> str:
    return (
        text.replace("’", "'")
        .replace("‘", "'")
        .replace("“", '"')
        .replace("”", '"')
        .strip()
    )


def try_parse_json(text: str) -> dict:
    try:
        return json.loads(text)
    except Exception:
        return {}
    
def extract_fallback_tool_call_from_content(message: dict) -> tuple[str, dict] | None:
    content = message.get("content")
    if not isinstance(content, str):
        return None

    parsed = try_parse_json(content)
    if not isinstance(parsed, dict):
        return None

    name = parsed.get("name")
    arguments = parsed.get("arguments")

    if not isinstance(name, str) or not isinstance(arguments, dict):
        return None

    return name, arguments    


def clean_text(text: str | None) -> str:
    if not text:
        return ""
    return " ".join(str(text).split()).strip()


def format_number(value: Any, decimals: int = 4) -> str:
    try:
        return f"{float(value):.{decimals}f}"
    except Exception:
        return str(value)


def normalize_sector_name(name: str) -> str:
    text = clean_text(str(name).replace("_", " ").lower())
    if text == "ecosystem":
        return "ecosystems"
    if text == "habitat":
        return "human habitat"
    return text


def is_valid_sector_name(name: str) -> bool:
    return normalize_sector_name(name) in VALID_SECTOR_NAMES


def humanize_indicator_name(name: str) -> str:
    if not name:
        return ""

    normalized = str(name).strip().lower()
    if normalized in INDICATOR_LABELS:
        return INDICATOR_LABELS[normalized]

    replacements = {
        "gdp": "GDP",
        "hdi": "HDI",
        "co2": "CO2",
        "nd": "ND",
    }

    parts = []
    for word in normalized.replace("_", " ").split():
        parts.append(replacements.get(word, word))

    return " ".join(parts).strip()


def is_routing_match(expected_tool: str, actual_tool_path: list[str]) -> bool | str:
    if not expected_tool:
        return ""
    if not actual_tool_path:
        return False

    allowed = TOOL_EQUIVALENTS.get(expected_tool, {expected_tool})
    return any(tool_name in allowed for tool_name in actual_tool_path)


def normalize_indicator_name(indicator: str) -> str:
    value = indicator.strip().lower()
    return INDICATOR_ALIASES.get(value, value)


def normalize_iso3_code(value: str) -> str:
    code = clean_text(value).upper()

    manual_map = {
        "PK": "PAK",
        "IN": "IND",
        "BD": "BGD",
        "US": "USA",
        "UK": "GBR",
    }

    return manual_map.get(code, code)
def normalize_iso3_list(values: list[str]) -> list[str]:
    manual_list_map = {
        "NP": "NPL",
        "MVR": "MDV",
        "CHD": "TCD",
        "SL": "LKA",
        "BH": "BTN",
    }

    normalized = []
    for value in values:
        code = clean_text(str(value)).upper()
        code = manual_list_map.get(code, code)
        code = normalize_iso3_code(code)
        normalized.append(code)

    return normalized

MIN_YEAR = 1995
MAX_YEAR = 2023


def extract_years_from_query(text: str) -> list[int]:
    return [int(y) for y in re.findall(r"\b(?:19|20)\d{2}\b", text)]


def validate_query_years(user_query: str) -> str | None:
    years = extract_years_from_query(user_query)
    if not years:
        return None

    invalid_years = [y for y in years if y < MIN_YEAR or y > MAX_YEAR]
    if not invalid_years:
        return None

    if len(invalid_years) == 1:
        return f"Year must be between {MIN_YEAR} and {MAX_YEAR}. I found {invalid_years[0]}."

    return (
        f"All years must be between {MIN_YEAR} and {MAX_YEAR}. "
        f"I found invalid years: {', '.join(str(y) for y in invalid_years)}."
    )


def format_indicator_label(indicator: str) -> str:
    mapping = {
        "vulnerability": "vulnerability",
        "readiness": "readiness",
        "gain": "ND-GAIN score",
    }
    return mapping.get(str(indicator).lower(), str(indicator).replace("_", " "))


def get_indicator_meaning(indicator: str) -> str:
    indicator = str(indicator).lower()
    if indicator == "vulnerability":
        return "A higher vulnerability score means greater climate risk."
    if indicator == "readiness":
        return "A lower readiness score means weaker ability to prepare for and respond to climate-related challenges."
    if indicator == "gain":
        return "The ND-GAIN score combines vulnerability and readiness into one overall climate resilience measure."
    return "This result is based on the ND-GAIN framework."


def format_list_natural(items: list[str], max_items: int = 3) -> str:
    clean_items = [clean_text(x) for x in items if clean_text(x)]
    clean_items = clean_items[:max_items]

    if not clean_items:
        return ""
    if len(clean_items) == 1:
        return clean_items[0]
    if len(clean_items) == 2:
        return f"{clean_items[0]} and {clean_items[1]}"
    return f"{', '.join(clean_items[:-1])}, and {clean_items[-1]}"


def extract_named_items(value: Any) -> list[str]:
    items: list[str] = []

    if isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                text = clean_text(item)
                if text:
                    items.append(humanize_indicator_name(text))
            elif isinstance(item, dict):
                for key in ["sector", "name", "indicator", "component", "driver", "label", "title"]:
                    if item.get(key):
                        text = clean_text(str(item[key]))
                        if text:
                            if key == "sector":
                                items.append(text.replace("_", " ").lower())
                            else:
                                items.append(humanize_indicator_name(text))
                        break
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, (int, float, str, dict, list)):
                text = clean_text(str(key))
                if text:
                    items.append(humanize_indicator_name(text))

    deduped: list[str] = []
    seen = set()
    for item in items:
        low = item.lower()
        if low not in seen:
            seen.add(low)
            deduped.append(item)
    return deduped


def format_driver_list(drivers: list[str], max_items: int = 3) -> str:
    cleaned = [humanize_indicator_name(d) for d in drivers if clean_text(d)]
    cleaned = cleaned[:max_items]
    return format_list_natural(cleaned, max_items=max_items)


def describe_vulnerability_change(delta: float) -> str:
    if delta < 0:
        return "became less vulnerable"
    if delta > 0:
        return "became more vulnerable"
    return "stayed at the same vulnerability level"


def describe_readiness_change(delta: float) -> str:
    if delta < 0:
        return "became weaker"
    if delta > 0:
        return "became stronger"
    return "stayed at the same readiness level"


def load_test_cases() -> list[dict]:
    path = Path(TEST_CASES_FILE)
    if not path.exists():
        raise FileNotFoundError(f"Test cases file not found: {TEST_CASES_FILE}")

    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_test_results(results: list[dict]) -> tuple[str, str]:
    ts = datetime.now().strftime("%Y-%m-%d_at_%I-%M-%S_%p")
    results_dir = Path("tests/results")
    results_dir.mkdir(parents=True, exist_ok=True)

    json_path = results_dir / f"test_run_{ts}.json"
    csv_path = results_dir / f"test_run_{ts}.csv"

    with json_path.open("w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    headers = [
        "test_id",
        "query",
        "query_type",
        "case_type",
        "expected_tool",
        "actual_tool_path",
        "mode",
        "latency_sec",
        "final_answer",
        "routing_match",
    ]

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()

        for r in results:
            writer.writerow({
                "test_id": r.get("test_id", ""),
                "query": r.get("query", ""),
                "query_type": r.get("query_type", ""),
                "case_type": r.get("case_type", ""),
                "expected_tool": r.get("expected_tool", ""),
                "actual_tool_path": " -> ".join(r.get("tool_path", [])),
                "mode": r.get("mode", ""),
                "latency_sec": r.get("latency_sec", ""),
                "final_answer": r.get("final_answer", ""),
                "routing_match": r.get("routing_match", ""),
            })

    return str(json_path), str(csv_path)


def mcp_tool_to_openai(tool) -> dict:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": tool.inputSchema,
        },
    }


def call_climategpt(messages: list, tools: list | None = None) -> dict:
    payload = {
        "model": MODEL,
        "messages": messages,
    }
    if tools is not None:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    last_error = None

    for attempt in range(3):
        try:
            print("\n[INFO] Sending request to ClimateGPT...")
            start = time.time()

            response = requests.post(
                f"{CLIMATEGPT_URL}/chat/completions",
                auth=CLIMATEGPT_AUTH,
                headers={"Content-Type": "application/json"},
                json=payload,
                timeout=REQUEST_TIMEOUT,
            )

            elapsed = time.time() - start
            print(f"[INFO] ClimateGPT response received in {elapsed:.2f}s")

            response.raise_for_status()
            return response.json()

        except requests.exceptions.HTTPError as e:
            last_error = e
            status_code = e.response.status_code if e.response is not None else None
            response_text = e.response.text if e.response is not None else ""

            print(f"[WARN] HTTP error: status={status_code}")
            if response_text:
              print(f"[WARN] Response body: {response_text[:1000]}")

            if status_code == 503 and attempt < 2:
             wait_seconds = 2 * (attempt + 1)
             print(f"[WARN] ClimateGPT returned 503. Retrying in {wait_seconds}s...")
             time.sleep(wait_seconds)
             continue

            raise

        except requests.exceptions.RequestException as e:
            last_error = e
            print(f"[WARN] Request failed: {repr(e)}")

            if attempt < 2:
                wait_seconds = 2 * (attempt + 1)
                print(f"[WARN] Retrying in {wait_seconds}s...")
                time.sleep(wait_seconds)
                continue

            raise

    raise last_error


def extract_tool_result_text(tool_result) -> str:
    if not getattr(tool_result, "content", None):
        return json.dumps({})


    parts = []
    for item in tool_result.content:
        text = getattr(item, "text", None)
        parts.append(text if text is not None else str(item))

    return "\n".join(parts)


def _extract_row_list(data: dict, candidate_keys: list[str]) -> list[dict]:
    for key in candidate_keys:
        value = data.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
    return []

def compress_tool_result_for_model(tool_name: str, result_text: str) -> str:
    if len(result_text) <= 6000:
        return result_text

    parsed = try_parse_json(result_text)
    if not isinstance(parsed, dict):
        return result_text[:6000] + "\n... [truncated]"

    if tool_name == "batch_country_profiles":
        data = parsed.get("data", {})
        profiles = data.get("profiles", [])
        compact_profiles = []

        for row in profiles:
            if not isinstance(row, dict):
                continue
            compact_profiles.append({
                "iso3": row.get("iso3"),
                "country": row.get("country"),
                "year": row.get("year"),
                "scores": row.get("scores"),
                "weakest_vulnerability_sector": row.get("weakest_vulnerability_sector"),
                "weakest_readiness_sector": row.get("weakest_readiness_sector"),
            })

        compact = {
            "ok": parsed.get("ok"),
            "data": {
                "year": data.get("year"),
                "requested": data.get("requested"),
                "found": data.get("found"),
                "not_found": data.get("not_found"),
                "profiles_compact": compact_profiles,
                "profiles_total_count": len(compact_profiles),
            },
        }
        return json.dumps(compact, ensure_ascii=False)

    return result_text[:6000] + "\n... [truncated]"


def summarize_indicator_value_from_json(tool_json: dict) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    value = data.get("value")
    country = data.get("country")
    year = data.get("year")
    indicator = data.get("indicator")

    if value is None or not country or year is None or not indicator:
        return None

    return (
        f"{country}'s {format_indicator_label(indicator)} in {year} was {format_number(value)}. "
        f"{get_indicator_meaning(indicator)}"
    )


def summarize_indicator_rank_from_json(tool_json: dict) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    country = data.get("country")
    year = data.get("year")
    indicator = data.get("indicator")
    rank = data.get("rank")
    total = (
        data.get("total_valid_countries")
        or data.get("total_countries")
        or data.get("n_countries")
    )
    percentile = data.get("percentile")

    if not country or year is None or not indicator or rank is None or total is None:
        return None

    percentile_sentence = ""
    if percentile is not None:
        try:
            percentile_sentence = f" It was in the {format_number(float(percentile), 2)}th percentile in this ranking."
        except Exception:
            percentile_sentence = ""

    return (
        f"{country} ranked {rank} out of {total} countries on {format_indicator_label(indicator)} in {year}."
        f"{percentile_sentence} {get_indicator_meaning(indicator)}"
    ).strip()


def summarize_timeseries_from_json(tool_json: dict, country: str, indicator: str) -> str:
    data = tool_json.get("data", {})
    series = data.get("series", [])

    valid = [row for row in series if row.get("value") is not None]
    if not valid:
        return f"No valid {indicator} values were found for {country} in the requested year range."

    start = valid[0]
    end = valid[-1]
    start_value = float(start["value"])
    end_value = float(end["value"])
    change = end_value - start_value

    if indicator == "vulnerability":
        direction_phrase = describe_vulnerability_change(change)
        meaning = "A higher vulnerability score means greater climate risk."
    elif indicator == "readiness":
        direction_phrase = describe_readiness_change(change)
        meaning = "A lower readiness score means weaker ability to prepare for and respond to climate-related challenges."
    else:
        direction_phrase = "increased" if change > 0 else "decreased" if change < 0 else "stayed the same"
        meaning = "This reflects a change in the country's overall ND-GAIN score."

    if change == 0:
        return (
            f"{country}'s {format_indicator_label(indicator)} stayed the same between {start['year']} and {end['year']}, "
            f"remaining at {format_number(start_value)}. {meaning}"
        )

    if indicator == "vulnerability":
        return (
            f"{country} {direction_phrase} between {start['year']} and {end['year']}. "
            f"The vulnerability score changed from {format_number(start_value)} to {format_number(end_value)}, a net change of {format_number(change)}. "
            f"{meaning}"
        )

    return (
        f"{country}'s {format_indicator_label(indicator)} {direction_phrase} between {start['year']} and {end['year']}. "
        f"Its score changed from {format_number(start_value)} to {format_number(end_value)}, a net change of {format_number(change)}. "
        f"{meaning}"
    )


def _extract_sector_entries(data: dict) -> list[dict]:
    entries = (
        data.get("weakest_sectors")
        or data.get("weak_sectors")
        or data.get("top_sectors")
        or data.get("priority_sectors")
        or data.get("primary_sectors")
        or []
    )
    return entries if isinstance(entries, list) else []


def summarize_driver_tool_from_json(tool_json: dict, mode: str) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    country = data.get("country")
    year = data.get("year")

    if not country:
        return None

    sector_names: list[str] = []
    sector_chunks: list[str] = []
    if mode == "vulnerability" and isinstance(data.get("vulnerability_drivers"), list):
        for row in data.get("vulnerability_drivers", [])[:3]:
            if not isinstance(row, dict):
                continue

            raw_sector = row.get("sector")
            raw_component = row.get("component")
            raw_indicator = row.get("indicator")

            sector_name = ""
            if raw_sector:
                sector_name = normalize_sector_name(raw_sector)
            elif raw_component:
                sector_name = clean_text(str(raw_component)).lower()
            elif raw_indicator:
                sector_name = clean_text(str(raw_indicator)).lower()

            if not sector_name:
                continue

            sector_names.append(sector_name)
            value = row.get("value")
            if value is not None:
                sector_chunks.append(
                    f"{sector_name.capitalize()} is one of the main pressure areas, with a score of {format_number(value)}."
                )

    elif mode == "readiness" and isinstance(data.get("readiness_drivers"), list):
        for row in data.get("readiness_drivers", [])[:3]:
            if not isinstance(row, dict):
                continue
            if row.get("sector") is None:
                continue
            sector_name = normalize_sector_name(row.get("sector") or row.get("indicator") or "")
            if not sector_name or not is_valid_sector_name(sector_name):
                continue
            sector_names.append(sector_name)
            value = row.get("value")
            if value is not None:
                sector_chunks.append(
                    f"{sector_name.capitalize()} is one of the weakest readiness areas, with a score of {format_number(value)}."
                )

    else:
        sector_entries = _extract_sector_entries(data)
        for sector in sector_entries[:3]:
            if not isinstance(sector, dict):
                continue
            sector_name = normalize_sector_name(sector.get("sector", ""))
            if not sector_name or not is_valid_sector_name(sector_name):
                continue
            sector_names.append(sector_name)
            drivers = (
                sector.get("drivers")
                or sector.get("weakest_drivers")
                or sector.get("top_drivers")
                or sector.get("priority_drivers")
                or []
            )
            driver_text = format_driver_list(drivers, max_items=3)
            if driver_text:
                sector_chunks.append(f"{sector_name.capitalize()} risk is being pushed up by {driver_text}.")

    sector_names = list(dict.fromkeys(sector_names))
    sector_text = format_list_natural(sector_names, max_items=3)

    if mode == "vulnerability" and sector_text:
        extra = ""
        if sector_chunks:
            extra = " " + " ".join(sector_chunks[:3])
        return (
            f"{country}'s vulnerability in {year} is mainly driven by weaknesses in {sector_text}.{extra} "
            f"A higher vulnerability score means greater climate risk."
        ).replace("..", ".").strip()

    if mode == "readiness" and sector_text:
        extra = ""
        if sector_chunks:
            extra = " " + " ".join(sector_chunks[:3])
        return (
            f"{country}'s readiness in {year} is mainly limited by weaknesses in {sector_text}.{extra} "
            f"A lower readiness score means weaker ability to adapt and respond to climate-related challenges."
        ).replace("..", ".").strip()

    summary = clean_text(data.get("summary"))
    return summary or None

def summarize_sector_deep_dive_from_json(tool_json: dict) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    country = clean_text(data.get("country"))
    year = data.get("year")
    sector = clean_text(data.get("sector"))

    rows = data.get("sub_indicators", [])
    if not isinstance(rows, list) or not rows:
        return clean_text(data.get("summary")) or None

    valid_rows = [r for r in rows if isinstance(r, dict) and r.get("value") is not None]
    if not valid_rows:
        return clean_text(data.get("summary")) or None

    top_rows = sorted(valid_rows, key=lambda r: float(r.get("value", 0)), reverse=True)[:3]

    parts = []
    for row in top_rows:
        label = humanize_indicator_name(row.get("indicator", ""))
        value = row.get("value")
        component = clean_text(row.get("component"))
        if label and value is not None:
            if component:
                parts.append(f"{label} ({component}, {format_number(value)})")
            else:
                parts.append(f"{label} ({format_number(value)})")

    if not parts:
        return clean_text(data.get("summary")) or None

    return (
        f"{country}'s {sector} vulnerability in {year} is mainly shaped by {format_list_natural(parts, max_items=3)}. "
        f"Higher values here indicate stronger pressure within this vulnerability area."
    )


def summarize_explain_country_risk_from_json(tool_json: dict) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    country = clean_text(data.get("country"))
    year = data.get("year")

    index_scores = data.get("index_scores", {}) if isinstance(data.get("index_scores"), dict) else {}
    gain = index_scores.get("gain")
    readiness = index_scores.get("readiness")
    vulnerability = index_scores.get("vulnerability")

    vulnerability_analysis = data.get("vulnerability_analysis", [])
    readiness_analysis = data.get("readiness_analysis", [])

    vuln_sectors = []
    for item in vulnerability_analysis[:2]:
        if isinstance(item, dict):
            sector = clean_text(item.get("sector"))
            if sector:
                vuln_sectors.append(sector)

    ready_sectors = []
    for item in readiness_analysis[:3]:
        if isinstance(item, dict):
            sector = clean_text(item.get("sector"))
            if sector:
                ready_sectors.append(sector)

    vuln_text = format_list_natural(vuln_sectors, max_items=2)
    ready_text = format_list_natural(ready_sectors, max_items=3)

    score_text = []
    if gain is not None:
        score_text.append(f"ND-GAIN score {format_number(gain)}")
    if readiness is not None:
        score_text.append(f"readiness {format_number(readiness)}")
    if vulnerability is not None:
        score_text.append(f"vulnerability {format_number(vulnerability)}")

    lead = f"{country} in {year}"
    if score_text:
        lead += f" has {', '.join(score_text)}"

    detail_parts = []
    if vuln_text:
        detail_parts.append(f"Main vulnerability pressure comes from {vuln_text}")
    if ready_text:
        detail_parts.append(f"Readiness is weakest in {ready_text}")

    if detail_parts:
        return lead + ". " + ". ".join(detail_parts) + "."

    return lead + "."


def summarize_two_country_metric_comparison(tool_json: dict, mode: str, year: int) -> str:
    results = tool_json.get("data", {}).get("results", [])
    valid = [r for r in results if r.get("value") is not None]

    if len(valid) < 2:
        return f"Could not compare the two countries on {mode} in {year} because valid data was not available."

    a, b = valid[0], valid[1]
    a_val = float(a["value"])
    b_val = float(b["value"])

    if mode == "vulnerability":
        if a_val > b_val:
            more_country, less_country = a["country"], b["country"]
            more_val, less_val = a_val, b_val
        else:
            more_country, less_country = b["country"], a["country"]
            more_val, less_val = b_val, a_val

        return (
            f"In {year}, {more_country} was more vulnerable than {less_country}. "
            f"The vulnerability scores were {format_number(more_val)} for {more_country} and {format_number(less_val)} for {less_country}. "
            f"A higher vulnerability score means greater climate risk."
        )

    if mode == "readiness":
        if a_val < b_val:
            weaker_country, stronger_country = a["country"], b["country"]
            weaker_val, stronger_val = a_val, b_val
        else:
            weaker_country, stronger_country = b["country"], a["country"]
            weaker_val, stronger_val = b_val, a_val

        return (
            f"In {year}, {weaker_country} had lower readiness than {stronger_country}. "
            f"The readiness scores were {format_number(weaker_val)} for {weaker_country} and {format_number(stronger_val)} for {stronger_country}. "
            f"A lower readiness score means weaker ability to adapt and respond to climate-related challenges."
        )

    return f"Comparison completed for {mode} in {year}."

def summarize_multi_country_metric_comparison(tool_json: dict, indicator: str, year: int) -> str:
    results = tool_json.get("data", {}).get("results", [])
    valid = [r for r in results if isinstance(r, dict) and r.get("value") is not None]

    if len(valid) < 2:
        return f"Could not compare the countries on {indicator} in {year} because valid data was not available."

    ranked = sorted(valid, key=lambda r: float(r["value"]), reverse=True)

    parts = []
    for row in ranked:
        country = clean_text(row.get("country"))
        value = row.get("value")
        if country and value is not None:
            parts.append(f"{country} ({format_number(value)})")

    if not parts:
        return f"Could not compare the countries on {indicator} in {year} because valid data was not available."

    return (
        f"In {year}, the comparison for {format_indicator_label(indicator)} was: "
        + "; ".join(parts)
        + f". {get_indicator_meaning(indicator)}"
    )


def summarize_two_country_why_comparison(
    tool_json: dict,
    metric_json: dict | None = None,
    country_a_name: str | None = None,
    country_b_name: str | None = None,
    mode: str | None = None,
    year: int | None = None,
) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {}) if isinstance(tool_json.get("data", {}), dict) else {}
    comparison = data.get("comparison", {}) if isinstance(data.get("comparison", {}), dict) else {}
    country_a = data.get("country_a", {}) if isinstance(data.get("country_a", {}), dict) else {}
    country_b = data.get("country_b", {}) if isinstance(data.get("country_b", {}), dict) else {}

    a_name = country_a.get("country") or country_a_name or "Country A"
    b_name = country_b.get("country") or country_b_name or "Country B"
    year = data.get("year", year)
    mode = data.get("mode", mode)

    a_score = country_a.get("score", country_a.get("value"))
    b_score = country_b.get("score", country_b.get("value"))

    if metric_json and metric_json.get("ok"):
        for row in metric_json.get("data", {}).get("results", []):
            if not isinstance(row, dict):
                continue
            if clean_text(row.get("country")) == a_name and row.get("value") is not None:
                a_score = row.get("value")
            elif clean_text(row.get("country")) == b_name and row.get("value") is not None:
                b_score = row.get("value")

    def extract_vulnerability_sectors(country_block: dict) -> list[str]:
        sectors: list[str] = []
        for item in country_block.get("vulnerability_analysis", []) or []:
            if not isinstance(item, dict):
                continue
            sector_name = normalize_sector_name(item.get("sector", ""))
            if sector_name and is_valid_sector_name(sector_name):
                sectors.append(sector_name)
        return list(dict.fromkeys(sectors))

    a_sectors = extract_vulnerability_sectors(country_a)
    b_sectors = extract_vulnerability_sectors(country_b)

    shared_sectors: list[str] = []
    for item in comparison.get("vulnerability_sector_comparison", []) or []:
        if not isinstance(item, dict):
            continue
        sector_name = normalize_sector_name(item.get("sector", ""))
        if sector_name and is_valid_sector_name(sector_name):
            shared_sectors.append(sector_name)
    if not shared_sectors:
        shared_sectors = [s for s in a_sectors if s in b_sectors]
    shared_sectors = list(dict.fromkeys(shared_sectors))

    if mode == "vulnerability" and a_score is not None and b_score is not None:
        a_score = float(a_score)
        b_score = float(b_score)

        if a_score >= b_score:
            higher_name, lower_name = a_name, b_name
            higher_score, lower_score = a_score, b_score
            higher_sectors, lower_sectors = a_sectors, b_sectors
        else:
            higher_name, lower_name = b_name, a_name
            higher_score, lower_score = b_score, a_score
            higher_sectors, lower_sectors = b_sectors, a_sectors

        diff = abs(higher_score - lower_score)
        lead = (
            f"{higher_name} is more vulnerable than {lower_name} in {year}. "
            f"The vulnerability scores are {format_number(higher_score)} versus {format_number(lower_score)}, "
            f"a difference of {format_number(diff)}. "
        )

        shared_text = ""
        if shared_sectors:
            shared_text = f"Both countries show weakness in {format_list_natural(shared_sectors, max_items=2)}. "

        distinct_sectors = [s for s in higher_sectors if s not in lower_sectors]
        if distinct_sectors:
            distinct_text = (
                f"{higher_name} also shows extra pressure in {format_list_natural(distinct_sectors, max_items=2)}, "
                f"which helps explain the higher overall climate risk. "
            )
        else:
            distinct_text = (
                f"{higher_name} faces stronger pressure overall within those weak sectors, which helps explain the higher climate risk. "
            )

        return (lead + shared_text + distinct_text + "A higher vulnerability score means greater climate risk.").strip()

    if mode == "readiness" and a_score is not None and b_score is not None:
        a_score = float(a_score)
        b_score = float(b_score)

        if a_score >= b_score:
            stronger_name, weaker_name = a_name, b_name
            stronger_score, weaker_score = a_score, b_score
        else:
            stronger_name, weaker_name = b_name, a_name
            stronger_score, weaker_score = b_score, a_score

        diff = abs(stronger_score - weaker_score)
        return (
            f"{stronger_name} has stronger readiness than {weaker_name} in {year}. "
            f"The readiness scores are {format_number(stronger_score)} versus {format_number(weaker_score)}, "
            f"a difference of {format_number(diff)}. "
            f"A lower readiness score means weaker ability to adapt and respond to climate-related challenges."
        )

    summary = clean_text(comparison.get("summary")) or clean_text(data.get("summary"))
    return summary or None


def summarize_top_countries_by_indicator_from_json(tool_json: dict, indicator: str, year: int, top_n: int) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    rows = _extract_row_list(data, ["results", "countries", "top_countries", "top", "items"])
    if not rows:
        return None

    ascending = bool(data.get("ascending", False))

    parts = []
    for idx, row in enumerate(rows[:top_n], start=1):
        country = clean_text(row.get("country"))
        value = row.get("value")
        if country and value is not None:
            parts.append(f"{idx}. {country} ({format_number(value)})")

    if not parts:
        return None

    indicator_lower = str(indicator).lower()

    if indicator_lower == "readiness":
        if ascending:
            lead = f"The 10 countries with the weakest readiness in {year} were "
            meaning = "Lower readiness scores indicate weaker ability to prepare for and respond to climate-related challenges."
        else:
            lead = f"The top {min(top_n, len(parts))} countries by readiness in {year} were "
            meaning = "Higher readiness scores indicate stronger ability to prepare for and respond to climate-related challenges."
    elif indicator_lower == "vulnerability":
        lead = f"The top {min(top_n, len(parts))} countries by vulnerability in {year} were "
        meaning = "A higher vulnerability score means greater climate risk."
    else:
        lead = f"The top {min(top_n, len(parts))} countries by {format_indicator_label(indicator)} in {year} were "
        meaning = get_indicator_meaning(indicator)

    return f"{lead}{'; '.join(parts)}. {meaning}"


def summarize_country_breakdown_from_json(tool_json: dict, country_name: str, year: int) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    rows = _extract_row_list(data, ["results", "breakdown", "items", "rows"])
    if not rows:
        return clean_text(data.get("summary")) or None

    indicator_map: dict[str, float] = {}
    for row in rows:
        indicator = clean_text(row.get("indicator")).lower()
        value = row.get("value")
        if indicator in {"vulnerability", "readiness", "gain"} and value is not None:
            indicator_map[indicator] = float(value)

    parts = []
    if "vulnerability" in indicator_map:
        parts.append(f"vulnerability {format_number(indicator_map['vulnerability'])}")
    if "readiness" in indicator_map:
        parts.append(f"readiness {format_number(indicator_map['readiness'])}")
    if "gain" in indicator_map:
        parts.append(f"ND-GAIN score {format_number(indicator_map['gain'])}")

    if not parts:
        return clean_text(data.get("summary")) or None

    return (
        f"{country_name} in {year}: {', '.join(parts)}. "
        f"A higher vulnerability score means greater climate risk, while a lower readiness score means weaker ability to adapt and respond."
    )


def summarize_most_vulnerable_from_json(tool_json: dict, year: int, top_n: int = 5) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    rows = _extract_row_list(data, ["results", "countries", "top_countries", "most_vulnerable"])
    if not rows:
        return None

    parts = []
    for idx, row in enumerate(rows[:top_n], start=1):
        country = clean_text(row.get("country"))
        value = row.get("value")
        if country and value is not None:
            parts.append(f"{idx}. {country} ({format_number(value)})")

    if not parts:
        return None

    return (
        f"The most vulnerable countries in {year} were {', '.join(parts)}. "
        f"A higher vulnerability score means greater climate risk."
    )


def summarize_high_risk_from_json(tool_json: dict, year: int, top_n: int = 5) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    rows = _extract_row_list(data, ["results", "countries", "high_risk_countries", "items"])
    if not rows:
        return None

    parts = []
    for idx, row in enumerate(rows[:top_n], start=1):
        country = clean_text(row.get("country"))
        vuln = row.get("vulnerability")
        ready = row.get("readiness")
        if country:
            if vuln is not None and ready is not None:
                parts.append(
                    f"{idx}. {country} (vulnerability {format_number(vuln)}, readiness {format_number(ready)})"
                )
            else:
                parts.append(f"{idx}. {country}")

    if not parts:
        return None

    return (
        f"The high-risk countries in {year} included {', '.join(parts)}. "
        f"These countries combine high vulnerability with low readiness."
    )


def summarize_improvers_from_json(tool_json: dict, indicator: str, start_year: int, end_year: int, top_n: int = 5) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    rows = _extract_row_list(data, ["results", "countries", "top_improvers", "items"])
    if not rows:
        return None

    parts = []
    for idx, row in enumerate(rows[:top_n], start=1):
        country = clean_text(row.get("country"))
        change = row.get("change")
        if country:
            if change is not None:
                parts.append(f"{idx}. {country} ({format_number(change)})")
            else:
                parts.append(f"{idx}. {country}")

    if not parts:
        return None

    return (
        f"The countries that improved the most on {format_indicator_label(indicator)} from {start_year} to {end_year} were "
        f"{', '.join(parts)}."
    )


def summarize_worsening_from_json(tool_json: dict, indicator: str, start_year: int, end_year: int, top_n: int = 5) -> str | None:
    if not tool_json.get("ok"):
        return None

    data = tool_json.get("data", {})
    rows = _extract_row_list(data, ["results", "countries", "worsening_countries", "items"])
    if not rows:
        return None

    parts = []
    for idx, row in enumerate(rows[:top_n], start=1):
        country = clean_text(row.get("country"))
        change = row.get("change")
        if not country:
            continue

        if change is not None:
            parts.append(f"{idx}. {country} ({format_number(change)})")
        else:
            parts.append(f"{idx}. {country}")

    if not parts:
        return None

    indicator = str(indicator).lower()

    if indicator == "vulnerability":
        return (
            f"The tool returned these countries for vulnerability change from {start_year} to {end_year}: "
            f"{', '.join(parts)}. "
            f"For vulnerability, a lower score means lower climate risk, so negative change values should be interpreted carefully."
        )

    return (
        f"The countries that worsened the most on {format_indicator_label(indicator)} from {start_year} to {end_year} were "
        f"{', '.join(parts)}."
    )

def summarize_batch_country_profiles_from_json(tool_json: dict) -> str | None:
    if not tool_json.get("ok"):
        error = tool_json.get("error", {})
        message = clean_text(error.get("message"))
        return message or "The batch country profile request could not be completed."

    data = tool_json.get("data", {})
    profiles = data.get("profiles", [])
    if not isinstance(profiles, list):
        profiles = []

    if not profiles:
        requested = data.get("requested")
        found = data.get("found")
        not_found = data.get("not_found", [])
        not_found_text = ""
        if isinstance(not_found, list) and not_found:
            not_found_text = f" Not found: {', '.join(str(x) for x in not_found)}."
        return (
            f"No country profiles were returned."
            + (f" Requested={requested}, found={found}." if requested is not None and found is not None else "")
            + not_found_text
        ).strip()

    lines = []
    for row in profiles:
        if not isinstance(row, dict):
            continue

        country = clean_text(row.get("country")) or clean_text(row.get("iso3")) or "Unknown"
        scores = row.get("scores", {}) if isinstance(row.get("scores"), dict) else {}

        vulnerability = scores.get("vulnerability")
        readiness = scores.get("readiness")
        gain = scores.get("gain")

        weakest_v = row.get("weakest_vulnerability_sector")
        weakest_r = row.get("weakest_readiness_sector")

        weakest_v_text = (
            normalize_sector_name(str(weakest_v)).title()
            if clean_text(weakest_v)
            else "Not available"
        )
        weakest_r_text = (
            normalize_sector_name(str(weakest_r)).title()
            if clean_text(weakest_r)
            else "Not available"
        )

        lines.append(
            "\n".join([
                f"**{country}**",
                f"- Vulnerability: {format_number(vulnerability, 3) if vulnerability is not None else 'Not available'}",
                f"- Readiness: {format_number(readiness, 3) if readiness is not None else 'Not available'}",
                f"- Gain: {format_number(gain, 1) if gain is not None else 'Not available'}",
                f"- Weakest Vulnerability Sector: {weakest_v_text}",
                f"- Weakest Readiness Sector: {weakest_r_text}",
            ])
        )

    requested = data.get("requested")
    found = data.get("found")
    not_found = data.get("not_found", [])
    header = "Here is the compact profile set returned by the tool:"

    summary_bits = []
    if requested is not None and found is not None:
        summary_bits.append(f"requested={requested}")
        summary_bits.append(f"found={found}")
    if isinstance(not_found, list) and not_found:
        summary_bits.append(f"not_found={', '.join(str(x) for x in not_found)}")

    if summary_bits:
        header += " (" + "; ".join(summary_bits) + ")"

    return header + "\n\n" + "\n\n".join(lines)

def summarize_get_data_status_from_json(tool_json: dict) -> str | None:
    if not tool_json.get("ok"):
        error = tool_json.get("error", {})
        return clean_text(error.get("message")) or "Could not retrieve data status."

    data = tool_json.get("data", {})
    if not isinstance(data, dict):
        return "Could not retrieve data status."

    lines = []

    sqlite_exists = data.get("sqlite_exists")
    parquet_exists = data.get("parquet_exists")
    checksum_exists = data.get("checksum_exists")
    live_sqlite_rows = data.get("live_sqlite_rows")
    year_range = data.get("year_range", {}) if isinstance(data.get("year_range"), dict) else {}
    last_ingest_utc = data.get("last_ingest_utc")
    zip_filename = data.get("zip_filename")
    checksum = data.get("last_zip_sha256")
    note = clean_text(data.get("note"))

    lines.append("Current ND-GAIN server data status:")

    if sqlite_exists is not None:
        lines.append(f"- SQLite available: {'Yes' if sqlite_exists else 'No'}")
    if parquet_exists is not None:
        lines.append(f"- Parquet available: {'Yes' if parquet_exists else 'No'}")
    if checksum_exists is not None:
        lines.append(f"- Checksum file available: {'Yes' if checksum_exists else 'No'}")

    if live_sqlite_rows is not None:
        lines.append(f"- Live SQLite rows: {live_sqlite_rows}")

    if year_range.get("min") is not None and year_range.get("max") is not None:
        lines.append(f"- Year range: {year_range['min']} to {year_range['max']}")

    if last_ingest_utc:
        lines.append(f"- Last ingest UTC: {last_ingest_utc}")
    else:
        lines.append("- Last ingest UTC: not available")

    if zip_filename:
        lines.append(f"- Latest recorded zip file: {zip_filename}")

    if checksum:
        lines.append(f"- Latest recorded checksum: {checksum}")

    if note:
        lines.append(f"- Note: {note}")

    return "\n".join(lines)


def build_end_user_answer_override(tool_history: list[dict], model_final_answer: str | None) -> str | None:
    if not tool_history:
        return model_final_answer

    last = tool_history[-1]
    tool_name = last.get("tool_name")
    parsed_json = last.get("parsed_json", {})
    args = last.get("arguments", {})

    if tool_name == "get_indicator_value":
        return summarize_indicator_value_from_json(parsed_json) or model_final_answer

    if tool_name == "get_indicator_rank":
        return summarize_indicator_rank_from_json(parsed_json) or model_final_answer

    if tool_name == "get_vulnerability_drivers":
        return summarize_driver_tool_from_json(parsed_json, "vulnerability") or model_final_answer

    if tool_name == "get_readiness_drivers":
        return summarize_driver_tool_from_json(parsed_json, "readiness") or model_final_answer

    if tool_name == "explain_country_risk":
        return summarize_explain_country_risk_from_json(parsed_json) or model_final_answer
    
    if tool_name == "get_sector_deep_dive":
        return summarize_sector_deep_dive_from_json(parsed_json) or model_final_answer

    if tool_name == "compare_country_explanations":
        metric_json = None
        for item in reversed(tool_history[:-1]):
            if item.get("tool_name") == "compare_countries_indicator":
                metric_json = item.get("parsed_json", {})
                break
        return (
            summarize_two_country_why_comparison(
                parsed_json,
                metric_json=metric_json,
                mode=args.get("mode"),
                year=args.get("year"),
            )
            or model_final_answer
        )

    if tool_name == "compare_countries_indicator":
        mode = args.get("indicator")
        year = args.get("year")
        results = parsed_json.get("data", {}).get("results", [])

        if mode and year is not None:
            if isinstance(results, list) and len(results) >= 3:
                return summarize_multi_country_metric_comparison(parsed_json, mode, year)
            return summarize_two_country_metric_comparison(parsed_json, mode, year)

    if tool_name == "top_countries_by_indicator":
        return summarize_top_countries_by_indicator_from_json(
            parsed_json,
            args.get("indicator", ""),
            int(args.get("year", 0)),
            int(args.get("top_n", 5)),
        ) or model_final_answer

    if tool_name == "get_country_breakdown":
        country_name = (
            clean_text(parsed_json.get("data", {}).get("country"))
            or clean_text(args.get("country"))
            or clean_text(args.get("iso3"))
            or "The country"
        )
        return summarize_country_breakdown_from_json(
            parsed_json,
            country_name,
            int(args.get("year", 0)),
        ) or model_final_answer

    if tool_name == "get_most_vulnerable_countries":
        return summarize_most_vulnerable_from_json(parsed_json, int(args.get("year", 0)), int(args.get("top_n", 5))) or model_final_answer

    if tool_name == "get_high_risk_countries":
        return summarize_high_risk_from_json(parsed_json, int(args.get("year", 0)), int(args.get("top_n", 5))) or model_final_answer

    if tool_name == "get_top_improvers_by_indicator":
        return summarize_improvers_from_json(
            parsed_json,
            args.get("indicator", ""),
            int(args.get("start_year", 0)),
            int(args.get("end_year", 0)),
            int(args.get("top_n", 5)),
        ) or model_final_answer

    if tool_name == "get_worsening_countries_by_indicator":
        return summarize_worsening_from_json(
            parsed_json,
            args.get("indicator", ""),
            int(args.get("start_year", 0)),
            int(args.get("end_year", 0)),
            int(args.get("top_n", 5)),
        ) or model_final_answer
    
    if tool_name == "batch_country_profiles":
        return summarize_batch_country_profiles_from_json(parsed_json) or model_final_answer

    if tool_name == "get_data_status":
        return summarize_get_data_status_from_json(parsed_json) or model_final_answer

    return model_final_answer


def parse_single_country_trend_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()

    print(f"[DEBUG] Normalized query: {q}")

    trend_signal = any(
        phrase in q_lower
        for phrase in ["how has", "changed", "change", "trend", "over time", "from", "between", "to"]
    )
    if not trend_signal:
        print("[DEBUG] No trend signal found.")
        return None

    indicators = ["readiness", "vulnerability", "gain"]
    found = [ind for ind in indicators if ind in q_lower]
    if len(found) != 1:
        print(f"[DEBUG] Indicator detection failed. Found: {found}")
        return None
    indicator = found[0]

    years = re.findall(r"\b(?:19|20)\d{2}\b", q)
    if len(years) < 2:
        print(f"[DEBUG] Year detection failed. Years found: {years}")
        return None
    start_year, end_year = int(years[0]), int(years[1])

    if start_year >= end_year:
        print(f"[DEBUG] Invalid year order: {start_year}, {end_year}")
        return None

    if any(word in q_lower for word in ["compare", "countries", "which countries", "top", "most", "worst"]):
        print("[DEBUG] Looks like cross-country query. Skipping direct trend route.")
        return None

    country = None

    patterns = [
        r"how has\s+(.+?)'s\s+(?:readiness|vulnerability|gain)",
        r"how has\s+(.+?)\s+(?:readiness|vulnerability|gain)\s+changed",
        r"(?:for|of)\s+(.+?)\s+(?:from|between)\s+(?:19|20)\d{2}",
    ]

    for pattern in patterns:
        m = re.search(pattern, q, re.IGNORECASE)
        if m:
            country = m.group(1).strip(" ?,.")
            break

    if not country:
        print("[DEBUG] Country extraction failed.")
        return None

    parsed = {
        "country": country,
        "indicator": indicator,
        "start_year": start_year,
        "end_year": end_year,
    }
    print(f"[DEBUG] Parsed trend query: {parsed}")
    return parsed


def parse_two_country_comparison_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()

    comparison_signal = any(
        phrase in q_lower
        for phrase in ["more vulnerable than", "more ready than", "compare", "compared to", "vs", "versus"]
    )
    if not comparison_signal:
        return None

    year_match = re.search(r"\b(?:19|20)\d{2}\b", q)
    year = int(year_match.group(0)) if year_match else None
    if year is None:
        return None

    mode = None
    if "vulnerable" in q_lower or "vulnerability" in q_lower:
        mode = "vulnerability"
    elif "ready" in q_lower or "readiness" in q_lower:
        mode = "readiness"
    else:
        return None

    is_why = "why" in q_lower

    country_a = None
    country_b = None

    m1 = re.search(r"why is\s+(.+?)\s+more\s+(?:vulnerable|ready)\s+than\s+(.+?)\s+in\s+\d{4}", q, re.IGNORECASE)
    if m1:
        country_a = m1.group(1).strip(" ?,.")
        country_b = m1.group(2).strip(" ?,.")
    else:
        m2 = re.search(r"compare\s+(.+?)\s+and\s+(.+?)\s+", q, re.IGNORECASE)
        if m2:
            country_a = m2.group(1).strip(" ?,.")
            country_b = m2.group(2).strip(" ?,.")
        else:
            m3 = re.search(r"(.+?)\s+vs\.?\s+(.+?)\s+in\s+\d{4}", q, re.IGNORECASE)
            if m3:
                country_a = m3.group(1).strip(" ?,.")
                country_b = m3.group(2).strip(" ?,.")
            else:
                m4 = re.search(r"(.+?)\s+versus\s+(.+?)\s+in\s+\d{4}", q, re.IGNORECASE)
                if m4:
                    country_a = m4.group(1).strip(" ?,.")
                    country_b = m4.group(2).strip(" ?,.")
                else:
                    m5 = re.search(r"why is\s+(.+?)\s+less\s+(?:vulnerable|ready)\s+than\s+(.+?)\s+in\s+\d{4}", q, re.IGNORECASE)
                    if m5:
                        country_a = m5.group(1).strip(" ?,.")
                        country_b = m5.group(2).strip(" ?,.")
                        country_a, country_b = country_b, country_a

    if not country_a or not country_b:
        return None

    return {
        "country_a": country_a,
        "country_b": country_b,
        "year": year,
        "mode": mode,
        "comparison_kind": "why" if is_why else "metric",
    }

def parse_multi_country_comparison_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()

    comparison_signal = any(
        phrase in q_lower
        for phrase in ["compare", "compared to", "versus", "vs", "across"]
    )
    if not comparison_signal:
        return None

    year_match = re.search(r"\b(?:19|20)\d{2}\b", q)
    if not year_match:
        return None
    year = int(year_match.group(0))

    indicator = None
    if "vulnerability" in q_lower or "vulnerable" in q_lower:
        indicator = "vulnerability"
    elif "readiness" in q_lower or "ready" in q_lower:
        indicator = "readiness"
    elif "gain" in q_lower or "nd-gain" in q_lower:
        indicator = "gain"

    if not indicator:
        return None

    temp = q
    temp = re.sub(r"\bcompare\b", "", temp, flags=re.IGNORECASE)
    temp = re.sub(r"\bcompared to\b", ",", temp, flags=re.IGNORECASE)
    temp = re.sub(r"\bversus\b|\bvs\.?\b|\bacross\b", ",", temp, flags=re.IGNORECASE)
    temp = re.sub(r"\band\b", ",", temp, flags=re.IGNORECASE)

    temp = re.sub(r"\b(?:19|20)\d{2}\b", "", temp)
    temp = re.sub(
        r"\b(vulnerability|readiness|gain|nd-gain|score|scores|country|countries|in)\b",
        "",
        temp,
        flags=re.IGNORECASE,
    )

    candidates = [clean_text(x.strip(" ,.?")) for x in temp.split(",") if clean_text(x.strip(" ,.?"))]
    candidates = list(dict.fromkeys(candidates))

    if len(candidates) < 3:
        return None

    return {
        "countries": candidates,
        "year": year,
        "indicator": indicator,
    }


def parse_phase1_top_countries_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()

    year_match = re.search(r"\b(?:19|20)\d{2}\b", q)
    if not year_match:
        return None

    indicator = None
    if "readiness" in q_lower:
        indicator = "readiness"
    elif "vulnerability" in q_lower:
        indicator = "vulnerability"
    elif "gain" in q_lower or "nd-gain" in q_lower:
        indicator = "gain"

    if not indicator:
        return None

    ranking_signal = any(
        phrase in q_lower
        for phrase in [
            "top countries by",
            "topped the global",
            "ranked highest on",
            "highest on",
            "global readiness ranking",
            "global vulnerability ranking",
            "top 10 countries by",
            "top 5 countries by",
            "weakest readiness",
            "lowest readiness",
        ]
    )
    if not ranking_signal:
        return None

    top_match = re.search(r"\btop\s+(\d+)\b", q_lower)
    if top_match:
        top_n = int(top_match.group(1))
    elif "10 countries" in q_lower or "top ten" in q_lower or "ten countries" in q_lower:
        top_n = 10
    elif "5 countries" in q_lower or "top five" in q_lower or "five countries" in q_lower:
        top_n = 5
    else:
        top_n = 10

    ascending = False
    if indicator == "readiness" and any(phrase in q_lower for phrase in ["weakest readiness", "lowest readiness"]):
        ascending = True

    return {
        "indicator": indicator,
        "year": int(year_match.group(0)),
        "top_n": top_n,
        "ascending": ascending,
    }


def parse_phase1_country_breakdown_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()
    
        # Do not let country-breakdown routing steal regional summary prompts.
    if any(region_name in q_lower for region_name in REGION_DISPLAY_TO_KEY.keys()):
        return None

    # Also avoid stealing indicator-specific summary prompts that should go to regional logic.
    if "summarize" in q_lower and any(word in q_lower for word in ["vulnerability", "readiness"]):
        return None

    if not any(
        phrase in q_lower
        for phrase in [
            "country breakdown",
            "core country breakdown",
            "core nd-gain picture",
            "summarize",
            "overall in nd-gain terms",
            "nd-gain snapshot",
            "overall snapshot",
            "overall picture",
        ]
    ):
        return None

    year_match = re.search(r"\b(?:19|20)\d{2}\b", q)
    if not year_match:
        return None

    country = None
    patterns = [
        r"for\s+(.+?)\s+in\s+\d{4}",
        r"of\s+(.+?)\s+in\s+\d{4}",
        r"summarize\s+(.+?)'s",
        r"summarize\s+(.+?)\s+in\s+\d{4}",
        r"what does\s+(.+?)\s+look like overall",
        r"give me\s+(.+?)'s\s+overall",
        r"give me\s+(.+?)\s+overall",
    ]

    for pattern in patterns:
        m = re.search(pattern, q, re.IGNORECASE)
        if m:
            country = m.group(1).strip(" ?,.")
            break

    if not country:
        return None

    return {
        "country": country,
        "year": int(year_match.group(0)),
        "category": "index",
    }


def parse_phase1_most_vulnerable_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()

    if "vulnerable" not in q_lower:
        return None

    matched = any(
    phrase in q_lower
    for phrase in [
        "most vulnerable countries",
        "most vulnerable in",
        "were the most vulnerable",
        "ranked highest on vulnerability",
        "top 10 most vulnerable",
        "top 5 most vulnerable",
        "five most vulnerable",
        "very top of climate vulnerability",
        "top of climate vulnerability",
        "highest vulnerability",
    ]
)
    
    if not matched:
        return None

    year_match = re.search(r"\b(?:19|20)\d{2}\b", q)
    if not year_match:
        return None

    top_match = re.search(r"\btop\s+(\d+)\b", q_lower)
    if top_match:
        top_n = int(top_match.group(1))
    elif "five" in q_lower:
        top_n = 5
    elif "ten" in q_lower:
        top_n = 10
    else:
        top_n = 5

    return {
        "year": int(year_match.group(0)),
        "top_n": top_n,
    }


def parse_phase1_high_risk_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()

    matched = any(
        phrase in q_lower
        for phrase in [
        "high-risk",
        "high risk",
        "highly vulnerable and poorly prepared",
        "combined high vulnerability with low readiness",
        "high vulnerability and low readiness",
        "both highly vulnerable and poorly prepared",
        "highly climate-vulnerable and not very ready",
        "not very ready",

        ]
    )
    if not matched:
        return None

    vuln_signal = "vulnerab" in q_lower
    ready_signal = any(
        phrase in q_lower
        for phrase in ["readiness",
        "prepared",
        "poorly prepared",
        "low readiness",
        "not very ready",
        "ready",]
    )
    if not (vuln_signal and ready_signal):
        return None

    year_match = re.search(r"\b(?:19|20)\d{2}\b", q)
    if not year_match:
        return None

    top_match = re.search(r"\btop\s+(\d+)\b", q_lower)
    if top_match:
        top_n = int(top_match.group(1))
    else:
        top_n = 10

    return {
        "year": int(year_match.group(0)),
        "top_n": top_n,
    }


def parse_phase1_improvers_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()

    matched = any(
        phrase in q_lower
        for phrase in [
            "improved the most",
            "improved most",
            "improvers",
            "top readiness improvers",
            "top 10 readiness improvers",
            "strongest gains in readiness",
            "gains in readiness",
            "made the strongest gains in readiness",
        ]
    )
    if not matched:
        return None

    indicator = None
    if "readiness" in q_lower:
        indicator = "readiness"
    elif "vulnerability" in q_lower:
        indicator = "vulnerability"
    elif "nd-gain" in q_lower or "gain score" in q_lower:
        indicator = "gain"

    if not indicator:
        return None

    years = re.findall(r"\b(?:19|20)\d{2}\b", q)
    if len(years) < 2:
        return None

    top_match = re.search(r"\btop\s+(\d+)\b", q_lower)
    if top_match:
        top_n = int(top_match.group(1))
    elif "ten" in q_lower:
        top_n = 10
    elif "five" in q_lower:
        top_n = 5
    else:
        top_n = 10

    return {
        "indicator": indicator,
        "start_year": int(years[0]),
        "end_year": int(years[1]),
        "top_n": top_n,
    }


def parse_phase1_worsening_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()

    matched = any(
        phrase in q_lower
        for phrase in [
            "got worse on",
            "worsened on",
            "worse on",
            "worsened the most on",
            "worsened the most",
            "countries worsened the most on",
            "lost the most ground on",
            "lost the most ground",
            "increase in vulnerability",
            "vulnerability increased the most",
            "biggest increase in vulnerability",
        ]
    )
    if not matched:
        return None

    indicator = None
    if "readiness" in q_lower:
        indicator = "readiness"
    elif "vulnerability" in q_lower:
        indicator = "vulnerability"
    elif "nd-gain" in q_lower or "gain score" in q_lower:
        indicator = "gain"

    if not indicator:
        return None

    years = re.findall(r"\b(?:19|20)\d{2}\b", q)
    if len(years) < 2:
        return None

    top_match = re.search(r"\btop\s+(\d+)\b", q_lower)
    if top_match:
        top_n = int(top_match.group(1))
    elif "ten" in q_lower:
        top_n = 10
    elif "five" in q_lower:
        top_n = 5
    else:
        top_n = 10

    return {
        "indicator": indicator,
        "start_year": int(years[0]),
        "end_year": int(years[1]),
        "top_n": top_n,
    }

def parse_phaseb_regional_summary_query(user_query: str) -> dict | None:
    q = normalize_quotes(user_query)
    q_lower = q.lower()

    if "summarize" not in q_lower:
        return None

    year_match = re.search(r"\b(?:19|20)\d{2}\b", q)
    if not year_match:
        return None

    year = int(year_match.group(0))

    indicator = None
    if "vulnerability" in q_lower:
        indicator = "vulnerability"
    elif "readiness" in q_lower:
        indicator = "readiness"
    elif "gain" in q_lower or "nd-gain" in q_lower:
        indicator = "gain"

    if not indicator:
        return None

    # 1) Known named regions
    for display_name, region_key in REGION_DISPLAY_TO_KEY.items():
        if display_name in q_lower:
            return {
                "region": region_key,
                "year": year,
                "indicator": indicator,
            }

    # 2) Custom ISO3 region groups
    iso3_codes = re.findall(r"\b[A-Z]{3}\b", q)
    if len(iso3_codes) >= 2:
        return {
            "region": ",".join(iso3_codes),
            "year": year,
            "indicator": indicator,
        }

    # 3) Fallback: capture a region-like subject even if it is invalid,
    # so the regional tool can return a proper controlled error.
    subject_patterns = [
        r"^summarize\s+(.+?)'s\s+(?:vulnerability|readiness|gain|nd-gain)\s+in\s+\d{4}",
        r"^summarize\s+(.+?)\s+(?:vulnerability|readiness|gain|nd-gain)\s+in\s+\d{4}",
    ]

    for pattern in subject_patterns:
        m = re.search(pattern, q, re.IGNORECASE)
        if m:
            subject = clean_text(m.group(1))
            if not subject:
                continue

            subject_lower = subject.lower()

            # Route obvious region-like phrases or invalid placeholders to the regional tool.
            if any(token in subject_lower for token in [
                "asia", "africa", "america", "europe", "middle east",
                "east", "west", "central", "sub-saharan", "sub saharan",
                "atlantis"
            ]):
                return {
                    "region": subject,
                    "year": year,
                    "indicator": indicator,
                }

    return None


async def call_remote_tool(session: ClientSession, tool_name: str, arguments: dict) -> tuple[str, dict]:
    print("\n--- TOOL CALL DETECTED ---")
    print(f"Tool name: {tool_name}")
    print(f"Arguments: {arguments}")

    print(f"[INFO] Executing remote MCP tool: {tool_name}")
    tool_start = time.time()

    tool_result = await session.call_tool(tool_name, arguments)

    tool_elapsed = time.time() - tool_start
    print(f"[INFO] Tool result received in {tool_elapsed:.2f}s")

    result_text = extract_tool_result_text(tool_result)

    print("\n--- TOOL EXECUTION RESULT ---")
    preview = result_text[:1000] + ("..." if len(result_text) > 1000 else "")
    print(preview)

    parsed_json = try_parse_json(result_text)

    return result_text, {
        "tool_name": tool_name,
        "arguments": arguments,
        "elapsed_sec": round(tool_elapsed, 2),
        "parsed_json": parsed_json,
    }


async def resolve_country_to_iso3(session: ClientSession, country: str) -> tuple[str | None, str | None]:
    _, lookup_meta = await call_remote_tool(session, "lookup_iso3", {"country": country})
    lookup_json = lookup_meta["parsed_json"]

    if not lookup_json.get("ok"):
        return None, None

    data = lookup_json.get("data", {})
    return data.get("iso3"), data.get("country")


async def run_direct_single_country_trend(
    session: ClientSession,
    user_query: str,
    parsed: dict,
) -> dict[str, Any]:
    print("[INFO] Single-country trend query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    overall_start = time.time()

    iso3, resolved_country = await resolve_country_to_iso3(session, parsed["country"])
    if not iso3:
        final_answer = f"Could not resolve country name: {parsed['country']}"
        print("\n── Final Answer ──────────────────────────")
        print(final_answer)
        return {
            "query": user_query,
            "mode": "direct_single_country_trend",
            "tool_path": ["lookup_iso3"],
            "final_answer": final_answer,
            "latency_sec": round(time.time() - overall_start, 2),
        }

    _, timeseries_meta = await call_remote_tool(
        session,
        "get_indicator_timeseries",
        {
            "iso3": iso3,
            "indicator": parsed["indicator"],
            "start_year": parsed["start_year"],
            "end_year": parsed["end_year"],
        },
    )

    final_answer = summarize_timeseries_from_json(
        timeseries_meta["parsed_json"],
        resolved_country or parsed["country"],
        parsed["indicator"],
    )

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_single_country_trend",
        "tool_path": ["lookup_iso3", "get_indicator_timeseries"],
        "final_answer": final_answer,
        "latency_sec": round(time.time() - overall_start, 2),
    }


async def run_direct_two_country_comparison(
    session: ClientSession,
    user_query: str,
    parsed: dict,
) -> dict[str, Any]:
    print("[INFO] Two-country comparison query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    overall_start = time.time()

    iso3_a, resolved_a = await resolve_country_to_iso3(session, parsed["country_a"])
    iso3_b, resolved_b = await resolve_country_to_iso3(session, parsed["country_b"])

    tool_path = ["lookup_iso3", "lookup_iso3"]

    if not iso3_a or not iso3_b:
        missing = []
        if not iso3_a:
            missing.append(parsed["country_a"])
        if not iso3_b:
            missing.append(parsed["country_b"])
        final_answer = f"Could not resolve country name(s): {', '.join(missing)}"
        print("\n── Final Answer ──────────────────────────")
        print(final_answer)
        return {
            "query": user_query,
            "mode": "direct_two_country_comparison",
            "tool_path": tool_path,
            "final_answer": final_answer,
            "latency_sec": round(time.time() - overall_start, 2),
        }

    if parsed["comparison_kind"] == "why":
        _, compare_meta = await call_remote_tool(
            session,
            "compare_country_explanations",
            {
                "iso3_a": iso3_a,
                "iso3_b": iso3_b,
                "year": parsed["year"],
                "mode": parsed["mode"],
            },
        )
        tool_path.append("compare_country_explanations")

        _, metric_meta = await call_remote_tool(
            session,
            "compare_countries_indicator",
            {
                "iso3_list": [iso3_a, iso3_b],
                "year": parsed["year"],
                "indicator": parsed["mode"],
            },
        )
        tool_path.append("compare_countries_indicator")

        final_answer = (
            summarize_two_country_why_comparison(
                compare_meta["parsed_json"],
                metric_json=metric_meta["parsed_json"],
                country_a_name=resolved_a or parsed["country_a"],
                country_b_name=resolved_b or parsed["country_b"],
                mode=parsed["mode"],
                year=parsed["year"],
            )
            or "The comparison completed successfully, but the explanation output was limited."
        )
    else:
        _, compare_meta = await call_remote_tool(
            session,
            "compare_countries_indicator",
            {
                "iso3_list": [iso3_a, iso3_b],
                "year": parsed["year"],
                "indicator": parsed["mode"],
            },
        )
        tool_path.append("compare_countries_indicator")
        final_answer = summarize_two_country_metric_comparison(
            compare_meta["parsed_json"],
            parsed["mode"],
            parsed["year"],
        )

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_two_country_comparison",
        "tool_path": tool_path,
        "final_answer": final_answer,
        "latency_sec": round(time.time() - overall_start, 2),
    }

async def run_direct_multi_country_comparison(
    session: ClientSession,
    user_query: str,
    parsed: dict,
) -> dict[str, Any]:
    print("[INFO] Multi-country comparison query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    start_time = time.time()

    iso3_list = []
    unresolved = []

    for country in parsed["countries"]:
        iso3, _resolved_country = await resolve_country_to_iso3(session, country)
        if not iso3:
            unresolved.append(country)
        else:
            iso3_list.append(iso3)

    tool_path = ["lookup_iso3"] * len(parsed["countries"])

    if unresolved:
        final_answer = f"Could not resolve country name(s): {', '.join(unresolved)}"
        print("\n── Final Answer ──────────────────────────")
        print(final_answer)
        return {
            "query": user_query,
            "mode": "direct_multi_country_comparison",
            "tool_path": tool_path,
            "final_answer": final_answer,
            "latency_sec": round(time.time() - start_time, 2),
        }

    _, compare_meta = await call_remote_tool(
        session,
        "compare_countries_indicator",
        {
            "iso3_list": iso3_list,
            "year": parsed["year"],
            "indicator": parsed["indicator"],
        },
    )

    tool_path.append("compare_countries_indicator")

    final_answer = summarize_multi_country_metric_comparison(
        compare_meta["parsed_json"],
        parsed["indicator"],
        parsed["year"],
    )

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_multi_country_comparison",
        "tool_path": tool_path,
        "final_answer": final_answer,
        "latency_sec": round(time.time() - start_time, 2),
    }


async def run_direct_phase1_top_countries(session: ClientSession, user_query: str, parsed: dict) -> dict[str, Any]:
    print("[INFO] Phase 1 top-countries query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    start_time = time.time()

    _, meta = await call_remote_tool(
        session,
        "top_countries_by_indicator",
        {
            "indicator": parsed["indicator"],
            "year": parsed["year"],
            "top_n": parsed["top_n"],
            "ascending": parsed["ascending"],
        },
    )

    final_answer = (
        summarize_top_countries_by_indicator_from_json(
            meta["parsed_json"],
            parsed["indicator"],
            parsed["year"],
            parsed["top_n"],
        )
        or "The ranking completed successfully, but the output format was limited."
    )

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_phase1_top_countries",
        "tool_path": ["top_countries_by_indicator"],
        "final_answer": final_answer,
        "latency_sec": round(time.time() - start_time, 2),
    }


async def run_direct_phase1_country_breakdown(session: ClientSession, user_query: str, parsed: dict) -> dict[str, Any]:
    print("[INFO] Phase 1 country-breakdown query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    start_time = time.time()

    iso3, resolved_country = await resolve_country_to_iso3(session, parsed["country"])
    if not iso3:
        final_answer = f"Could not resolve country name: {parsed['country']}"
        print("\n── Final Answer ──────────────────────────")
        print(final_answer)
        return {
            "query": user_query,
            "mode": "direct_phase1_country_breakdown",
            "tool_path": ["lookup_iso3"],
            "final_answer": final_answer,
            "latency_sec": round(time.time() - start_time, 2),
        }

    _, meta = await call_remote_tool(
        session,
        "get_country_breakdown",
        {
            "iso3": iso3,
            "year": parsed["year"],
            "category": parsed.get("category", "index"),
        },
    )

    final_answer = (
        summarize_country_breakdown_from_json(
            meta["parsed_json"],
            resolved_country or parsed["country"],
            parsed["year"],
        )
        or "The country breakdown completed successfully, but the output format was limited."
    )

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_phase1_country_breakdown",
        "tool_path": ["lookup_iso3", "get_country_breakdown"],
        "final_answer": final_answer,
        "latency_sec": round(time.time() - start_time, 2),
    }


async def run_direct_phase1_most_vulnerable(session: ClientSession, user_query: str, parsed: dict) -> dict[str, Any]:
    print("[INFO] Phase 1 most-vulnerable query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    start_time = time.time()

    _, meta = await call_remote_tool(
        session,
        "get_most_vulnerable_countries",
        {
            "year": parsed["year"],
            "top_n": parsed["top_n"],
        },
    )

    final_answer = (
        summarize_most_vulnerable_from_json(meta["parsed_json"], parsed["year"], parsed["top_n"])
        or "The most-vulnerable-country query completed successfully, but the output format was limited."
    )

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_phase1_most_vulnerable",
        "tool_path": ["get_most_vulnerable_countries"],
        "final_answer": final_answer,
        "latency_sec": round(time.time() - start_time, 2),
    }


async def run_direct_phase1_high_risk(session: ClientSession, user_query: str, parsed: dict) -> dict[str, Any]:
    print("[INFO] Phase 1 high-risk query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    start_time = time.time()

    _, meta = await call_remote_tool(
        session,
        "get_high_risk_countries",
        {
            "year": parsed["year"],
            "top_n": parsed["top_n"],
        },
    )

    final_answer = (
        summarize_high_risk_from_json(meta["parsed_json"], parsed["year"], parsed["top_n"])
        or "The high-risk-country query completed successfully, but the output format was limited."
    )

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_phase1_high_risk",
        "tool_path": ["get_high_risk_countries"],
        "final_answer": final_answer,
        "latency_sec": round(time.time() - start_time, 2),
    }


async def run_direct_phase1_improvers(session: ClientSession, user_query: str, parsed: dict) -> dict[str, Any]:
    print("[INFO] Phase 1 top-improvers query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    start_time = time.time()

    _, meta = await call_remote_tool(
        session,
        "get_top_improvers_by_indicator",
        {
            "indicator": parsed["indicator"],
            "start_year": parsed["start_year"],
            "end_year": parsed["end_year"],
            "top_n": parsed["top_n"],
        },
    )

    final_answer = (
        summarize_improvers_from_json(
            meta["parsed_json"],
            parsed["indicator"],
            parsed["start_year"],
            parsed["end_year"],
            parsed["top_n"],
        )
        or "The top-improvers query completed successfully, but the output format was limited."
    )

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_phase1_improvers",
        "tool_path": ["get_top_improvers_by_indicator"],
        "final_answer": final_answer,
        "latency_sec": round(time.time() - start_time, 2),
    }


async def run_direct_phase1_worsening(session: ClientSession, user_query: str, parsed: dict) -> dict[str, Any]:
    print("[INFO] Phase 1 worsening-countries query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    start_time = time.time()

    _, meta = await call_remote_tool(
        session,
        "get_worsening_countries_by_indicator",
        {
            "indicator": parsed["indicator"],
            "start_year": parsed["start_year"],
            "end_year": parsed["end_year"],
            "top_n": parsed["top_n"],
        },
    )

    final_answer = (
        summarize_worsening_from_json(
            meta["parsed_json"],
            parsed["indicator"],
            parsed["start_year"],
            parsed["end_year"],
            parsed["top_n"],
        )
        or "The worsening-countries query completed successfully, but the output format was limited."
    )

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_phase1_worsening",
        "tool_path": ["get_worsening_countries_by_indicator"],
        "final_answer": final_answer,
        "latency_sec": round(time.time() - start_time, 2),
    }

async def run_direct_phaseb_regional_summary(
    session: ClientSession,
    user_query: str,
    parsed: dict,
) -> dict[str, Any]:
    print("[INFO] Phase B regional-summary query detected.")
    print(f"[INFO] Direct routing with parsed values: {parsed}")

    start_time = time.time()

    _, meta = await call_remote_tool(
        session,
        "get_regional_summary",
        {
            "region": parsed["region"],
            "year": parsed["year"],
            "indicator": parsed["indicator"],
        },
    )

    parsed_json = meta["parsed_json"]
    final_answer = None

    if not parsed_json.get("ok"):
        error = parsed_json.get("error", {})
        final_answer = clean_text(error.get("message")) or "The regional summary request could not be completed."

    if parsed_json.get("ok"):
        data = parsed_json.get("data", {})
        region = data.get("region", parsed["region"])
        indicator = data.get("indicator", parsed["indicator"])
        year = data.get("year", parsed["year"])
        mean = data.get("mean")
        worst = data.get("worst_country", {})
        best = data.get("best_country", {})
        count = data.get("country_count")

        parts = [f"{region} in {year}"]
        if count is not None:
            parts.append(f"covers {count} countries")
        if mean is not None:
            parts.append(f"with mean {indicator} of {format_number(mean)}")

        sentence = ", ".join(parts) + "."

        worst_text = ""
        if isinstance(worst, dict) and worst.get("country") and worst.get("value") is not None:
            worst_text = f" Worst country: {worst['country']} ({format_number(worst['value'])})."

        best_text = ""
        if isinstance(best, dict) and best.get("country") and best.get("value") is not None:
            best_text = f" Best country: {best['country']} ({format_number(best['value'])})."

        final_answer = sentence + worst_text + best_text

    print("\n── Final Answer ──────────────────────────")
    print(final_answer)

    return {
        "query": user_query,
        "mode": "direct_phaseb_regional_summary",
        "tool_path": ["get_regional_summary"],
        "final_answer": final_answer,
        "latency_sec": round(time.time() - start_time, 2),
    }


async def run_agentic_loop(session: ClientSession, user_query: str) -> dict[str, Any]:
    print("[INFO] Connecting to MCP server...")
    tools_result = await session.list_tools()
    remote_tools = tools_result.tools
    openai_tools = [mcp_tool_to_openai(t) for t in remote_tools]
    print(f"[INFO] Loaded {len(openai_tools)} tools from MCP server")

    messages = [
        {
            "role": "system",
            "content": (
                "You are a climate data assistant. "
                "Use the available tools whenever needed. "
                "Use simple canonical indicator names: vulnerability, readiness, and gain. "
                "If a user says 'vulnerability score', interpret it as 'vulnerability'. "
                "If a user says 'readiness score', interpret it as 'readiness'. "
                "If a user says 'gain score' or 'ND-GAIN score', interpret it as 'gain'. "
                "When a tool result is returned, answer using only the exact information present in that tool output. "
                "Do not infer numeric comparisons, rankings, capacities, causal explanations, policy recommendations, "
                "or broader development claims unless they are explicitly stated in the tool result. "
                "Do not rewrite indicators into broader claims unless the tool output already says so. "
                "Do not translate sector names, drivers, or indicator labels into broader explanatory language unless "
                "the tool output explicitly states that explanation. "
                "For comparison tools, summarize shared drivers, unique drivers, and shared sectors exactly as returned. "
                "If the tool output is limited, say so plainly. "
                "Keep the answer concise, grounded, and faithful to the tool result."
            ),
        },
        {"role": "user", "content": user_query},
    ]

    used_tools: list[str] = []
    tool_history: list[dict] = []
    resolved_iso3_by_country: dict[str, str] = {}
    recent_lookup_country: str | None = None
    start_time = time.time()

    while True:
        response = call_climategpt(messages, openai_tools)

        print("\n── Model Response ─────────────────────────")
        print(json.dumps(response, indent=2))

        message = response["choices"][0]["message"]
        finish_reason = response["choices"][0]["finish_reason"]
        messages.append(message)
        if finish_reason == "stop" or not message.get("tool_calls"):
            fallback_tool = extract_fallback_tool_call_from_content(message)

            if fallback_tool:
                fn_name, fn_args = fallback_tool
                print("[WARN] Fallback tool-call parser activated from assistant content.")

                if "indicator" in fn_args and isinstance(fn_args["indicator"], str):
                 fn_args["indicator"] = normalize_indicator_name(fn_args["indicator"])

                if "iso3" in fn_args and isinstance(fn_args["iso3"], str):
                 fn_args["iso3"] = normalize_iso3_code(fn_args["iso3"])

                if "iso3_list" in fn_args and isinstance(fn_args["iso3_list"], list):
                 fn_args["iso3_list"] = normalize_iso3_list(fn_args["iso3_list"])    

                used_tools.append(fn_name)

                result_text, meta = await call_remote_tool(session, fn_name, fn_args)
                tool_history.append(meta)

                safe_result_text = compress_tool_result_for_model(fn_name, result_text)

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": f"fallback-{fn_name}",
                        "content": safe_result_text,
                    }
                )
                continue

            model_final_answer = message.get("content")
            final_answer = build_end_user_answer_override(tool_history, model_final_answer)
            print("\n── Final Answer ──────────────────────────")
            print(final_answer)
            return {
                "query": user_query,
                "mode": "agentic",
                "tool_path": used_tools,
                "final_answer": final_answer,
                "latency_sec": round(time.time() - start_time, 2),
            }

        for tool_call in message["tool_calls"]:
            fn_name = tool_call["function"]["name"]
            fn_args = json.loads(tool_call["function"]["arguments"])

            if "indicator" in fn_args and isinstance(fn_args["indicator"], str):
              fn_args["indicator"] = normalize_indicator_name(fn_args["indicator"])

            if "iso3" in fn_args and isinstance(fn_args["iso3"], str):
              fn_args["iso3"] = normalize_iso3_code(fn_args["iso3"])

            if "iso3_list" in fn_args and isinstance(fn_args["iso3_list"], list):
              fn_args["iso3_list"] = normalize_iso3_list(fn_args["iso3_list"])
                

            if fn_name == "lookup_iso3":
                recent_lookup_country = clean_text(fn_args.get("country"))
            elif "iso3" in fn_args and resolved_iso3_by_country:
                query_text = normalize_quotes(user_query).lower()
                for country_name, resolved_iso3 in resolved_iso3_by_country.items():
                    if country_name.lower() in query_text and fn_args.get("iso3") != resolved_iso3:
                        fn_args["iso3"] = resolved_iso3
                        break

            used_tools.append(fn_name)

            result_text, meta = await call_remote_tool(session, fn_name, fn_args)
            tool_history.append(meta)

            if fn_name == "lookup_iso3":
                lookup_json = meta.get("parsed_json", {})
                lookup_data = lookup_json.get("data", {}) if isinstance(lookup_json, dict) else {}
                resolved_country = clean_text(lookup_data.get("country")) or recent_lookup_country
                resolved_iso3 = clean_text(lookup_data.get("iso3")).upper()
                if resolved_country and resolved_iso3:
                    resolved_iso3_by_country[resolved_country] = resolved_iso3
                    if recent_lookup_country:
                        resolved_iso3_by_country[recent_lookup_country] = resolved_iso3
                recent_lookup_country = None

            print("[INFO] Sending tool result back to ClimateGPT for final answer...")

            safe_result_text = compress_tool_result_for_model(fn_name, result_text)

            messages.append(
                {"role": "tool", "tool_call_id": tool_call["id"], "content": safe_result_text}
            )


async def run_one_query(session: ClientSession, test_case: dict) -> dict[str, Any]:
    user_query = test_case["query"]
    expected_tool = test_case.get("expected_tool", "")
    query_type = test_case.get("query_type", "")
    case_type = test_case.get("case_type", "")
    test_id = test_case.get("test_id", "")

    q = normalize_quotes(user_query)
    q_lower = q.lower()

    year_error = validate_query_years(user_query)
    if year_error:
        return {
            "query": user_query,
            "mode": "year_validation_block",
            "tool_path": [],
            "final_answer": year_error,
            "latency_sec": 0,
            "test_id": test_id,
            "expected_tool": expected_tool,
            "query_type": query_type,
            "case_type": case_type,
            "routing_match": False,
        }

    # Special handling for natural-language ranking phrasing
    if "ranked highest on vulnerability" in q_lower:
        year_match = re.search(r"\b(?:19|20)\d{2}\b", q)
        parsed = {
            "indicator": "vulnerability",
            "year": int(year_match.group(0)) if year_match else 2023,
            "top_n": 10,
            "ascending": False,
        }
        result = await run_direct_phase1_top_countries(session, user_query, parsed)

    # Special handling for vulnerability increase phrasing
    elif (
        "biggest increase in vulnerability" in q_lower
        or "vulnerability increased the most" in q_lower
    ):
        years = re.findall(r"\b(?:19|20)\d{2}\b", q)
        parsed = {
            "indicator": "vulnerability",
            "start_year": int(years[0]),
            "end_year": int(years[1]),
            "top_n": 10,
        }
        result = await run_direct_phase1_worsening(session, user_query, parsed)
    else:
        parsed_trend = parse_single_country_trend_query(user_query)
        if parsed_trend:
            result = await run_direct_single_country_trend(session, user_query, parsed_trend)
        else:
            parsed_compare = parse_two_country_comparison_query(user_query)
            if parsed_compare:
                result = await run_direct_two_country_comparison(session, user_query, parsed_compare)
            else:
                parsed_multi_compare = parse_multi_country_comparison_query(user_query)
                if parsed_multi_compare:
                    result = await run_direct_multi_country_comparison(session, user_query, parsed_multi_compare)
                else:
                    parsed_phase1_top = parse_phase1_top_countries_query(user_query)
                    if parsed_phase1_top:
                        result = await run_direct_phase1_top_countries(session, user_query, parsed_phase1_top)
                    else:
                        parsed_phaseb_region = parse_phaseb_regional_summary_query(user_query)
                        if parsed_phaseb_region:
                            result = await run_direct_phaseb_regional_summary(session, user_query, parsed_phaseb_region)
                        else:
                            parsed_phase1_breakdown = parse_phase1_country_breakdown_query(user_query)
                            if parsed_phase1_breakdown:
                                result = await run_direct_phase1_country_breakdown(session, user_query, parsed_phase1_breakdown)
                            else:
                                parsed_phase1_most_vuln = parse_phase1_most_vulnerable_query(user_query)
                                if parsed_phase1_most_vuln:
                                    result = await run_direct_phase1_most_vulnerable(session, user_query, parsed_phase1_most_vuln)
                                else:
                                    parsed_phase1_high_risk = parse_phase1_high_risk_query(user_query)
                                    if parsed_phase1_high_risk:
                                        result = await run_direct_phase1_high_risk(session, user_query, parsed_phase1_high_risk)
                                    else:
                                        parsed_phase1_improvers = parse_phase1_improvers_query(user_query)
                                        if parsed_phase1_improvers:
                                            result = await run_direct_phase1_improvers(session, user_query, parsed_phase1_improvers)
                                        else:
                                            parsed_phase1_worsening = parse_phase1_worsening_query(user_query)
                                            if parsed_phase1_worsening:
                                                result = await run_direct_phase1_worsening(session, user_query, parsed_phase1_worsening)
                                            else:
                                                result = await run_agentic_loop(session, user_query)

    result["test_id"] = test_id
    result["expected_tool"] = expected_tool
    result["query_type"] = query_type
    result["case_type"] = case_type

    tool_path = result.get("tool_path", [])
    result["routing_match"] = is_routing_match(expected_tool, tool_path)

    return result

async def run_query(user_query: str) -> dict[str, Any]:
    print("[INFO] Connecting to MCP server...")
    async with sse_client(MCP_SERVER_URL) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("[INFO] MCP session initialized.")
            return await run_one_query(
                session,
                {
                    "test_id": "MANUAL",
                    "query": user_query,
                    "expected_tool": "",
                    "query_type": "manual",
                    "case_type": "manual",
                },
            )
async def run_chat_turn(
    session: ClientSession,
    user_query: str,
    conversation_history: list[dict[str, Any]],
) -> dict[str, Any]:
    print("[INFO] Loading tools from MCP server...")
    tools_result = await session.list_tools()
    remote_tools = tools_result.tools
    openai_tools = [mcp_tool_to_openai(t) for t in remote_tools]
    print(f"[INFO] Loaded {len(openai_tools)} tools from MCP server")

    conversation_history.append({"role": "user", "content": user_query})

    used_tools: list[str] = []
    tool_history: list[dict] = []
    resolved_iso3_by_country: dict[str, str] = {}
    recent_lookup_country: str | None = None
    start_time = time.time()

    while True:
        response = call_climategpt(conversation_history, openai_tools)

        print("\n── Model Response ─────────────────────────")
        print(json.dumps(response, indent=2))

        message = response["choices"][0]["message"]
        finish_reason = response["choices"][0]["finish_reason"]
        conversation_history.append(message)

        if finish_reason == "stop" or not message.get("tool_calls"):
            fallback_tool = extract_fallback_tool_call_from_content(message)

            if fallback_tool:
                fn_name, fn_args = fallback_tool
                print("[WARN] Fallback tool-call parser activated from assistant content.")

                if "indicator" in fn_args and isinstance(fn_args["indicator"], str):
                 fn_args["indicator"] = normalize_indicator_name(fn_args["indicator"])

                if "iso3" in fn_args and isinstance(fn_args["iso3"], str):
                 fn_args["iso3"] = normalize_iso3_code(fn_args["iso3"])

                if "iso3_list" in fn_args and isinstance(fn_args["iso3_list"], list):
                 fn_args["iso3_list"] = normalize_iso3_list(fn_args["iso3_list"])

                used_tools.append(fn_name)

                result_text, meta = await call_remote_tool(session, fn_name, fn_args)
                tool_history.append(meta)

                safe_result_text = compress_tool_result_for_model(fn_name, result_text)

                conversation_history.append(
                    {
                        "role": "tool",
                        "tool_call_id": f"fallback-{fn_name}",
                        "content": safe_result_text,
                    }
                )
                continue

            model_final_answer = message.get("content")
            final_answer = build_end_user_answer_override(tool_history, model_final_answer)

            conversation_history[-1] = {
                "role": "assistant",
                "content": final_answer,
            }

            return {
                "query": user_query,
                "mode": "interactive_chat",
                "tool_path": used_tools,
                "final_answer": final_answer,
                "latency_sec": round(time.time() - start_time, 2),
            }

        for tool_call in message["tool_calls"]:
            fn_name = tool_call["function"]["name"]
            fn_args = json.loads(tool_call["function"]["arguments"])

            if "indicator" in fn_args and isinstance(fn_args["indicator"], str):
              fn_args["indicator"] = normalize_indicator_name(fn_args["indicator"])
 
            if "iso3" in fn_args and isinstance(fn_args["iso3"], str):
              fn_args["iso3"] = normalize_iso3_code(fn_args["iso3"])

            if "iso3_list" in fn_args and isinstance(fn_args["iso3_list"], list):
               fn_args["iso3_list"] = normalize_iso3_list(fn_args["iso3_list"])    

            if fn_name == "lookup_iso3":
                recent_lookup_country = clean_text(fn_args.get("country"))
            elif "iso3" in fn_args and resolved_iso3_by_country:
                query_text = normalize_quotes(user_query).lower()
                for country_name, resolved_iso3 in resolved_iso3_by_country.items():
                    if country_name.lower() in query_text and fn_args.get("iso3") != resolved_iso3:
                        fn_args["iso3"] = resolved_iso3
                        break

            used_tools.append(fn_name)

            result_text, meta = await call_remote_tool(session, fn_name, fn_args)
            tool_history.append(meta)

            if fn_name == "lookup_iso3":
                lookup_json = meta.get("parsed_json", {})
                lookup_data = lookup_json.get("data", {}) if isinstance(lookup_json, dict) else {}
                resolved_country = clean_text(lookup_data.get("country")) or recent_lookup_country
                resolved_iso3 = clean_text(lookup_data.get("iso3")).upper()
                if resolved_country and resolved_iso3:
                    resolved_iso3_by_country[resolved_country] = resolved_iso3
                    if recent_lookup_country:
                        resolved_iso3_by_country[recent_lookup_country] = resolved_iso3
                recent_lookup_country = None

            print("[INFO] Sending tool result back to ClimateGPT for final answer...")

            safe_result_text = compress_tool_result_for_model(fn_name, result_text)

            conversation_history.append(
                {"role": "tool", "tool_call_id": tool_call["id"], "content": safe_result_text}
            )


async def run_interactive_chat() -> None:
    print("[INFO] Connecting to MCP server...")
    async with sse_client(MCP_SERVER_URL) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("[INFO] MCP session initialized.")
            print("ClimateGPT chat started. Type 'exit' to quit.\n")

            conversation_history: list[dict[str, Any]] = [
                {
                    "role": "system",
                    "content": (
                        "You are a climate data assistant. "
                        "Use the available tools whenever needed. "
                        "Use simple canonical indicator names: vulnerability, readiness, and gain. "
                        "If a user says 'vulnerability score', interpret it as 'vulnerability'. "
                        "If a user says 'readiness score', interpret it as 'readiness'. "
                        "If a user says 'gain score' or 'ND-GAIN score', interpret it as 'gain'. "
                        "When a tool result is returned, answer using only the exact information present in that tool output. "
                        "Do not infer numeric comparisons, rankings, capacities, causal explanations, policy recommendations, "
                        "or broader development claims unless they are explicitly stated in the tool result. "
                        "Keep the answer concise, grounded, and faithful to the tool result."
                    ),
                }
            ]

            while True:
                user_query = input("\nYou: ").strip()

                if not user_query:
                    continue

                if user_query.lower() in {"exit", "quit", "bye"}:
                    print("\n[INFO] Chat ended.")
                    break

                result = await run_chat_turn(session, user_query, conversation_history)

                print("\nClimateGPT:")
                print(result["final_answer"])

async def run_batch_tests(test_cases: list[dict]) -> list[dict[str, Any]]:
    print("[INFO] Connecting to MCP server for batch tests...")
    results: list[dict[str, Any]] = []

    async with sse_client(MCP_SERVER_URL) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("[INFO] MCP session initialized.")

            for i, test_case in enumerate(test_cases, start=1):
                query = test_case["query"]
                print("\n" + "=" * 80)
                print(f"[BATCH] Query {i}/{len(test_cases)}")
                print(f"[BATCH] {test_case.get('test_id', '')} :: {query}")
                print("=" * 80)

                try:
                    result = await run_one_query(session, test_case)
                    results.append(result)
                except Exception as e:
                    error_result = {
                        "test_id": test_case.get("test_id", ""),
                        "query": query,
                        "expected_tool": test_case.get("expected_tool", ""),
                        "query_type": test_case.get("query_type", ""),
                        "case_type": test_case.get("case_type", ""),
                        "mode": "error",
                        "tool_path": [],
                        "final_answer": f"ERROR: {e}",
                        "latency_sec": "",
                        "routing_match": False,
                    }
                    results.append(error_result)
                    print(f"[ERROR] {e}")

    return results


def print_batch_summary(results: list[dict[str, Any]]) -> None:
    print("\n" + "#" * 100)
    print("BATCH TEST SUMMARY")
    print("#" * 100)

    for i, result in enumerate(results, start=1):
        print(f"\n[{i}] Test ID: {result.get('test_id', '')}")
        print(f"    Query: {result['query']}")
        print(f"    Query Type: {result.get('query_type', '')}")
        print(f"    Case Type: {result.get('case_type', '')}")
        print(f"    Expected Tool: {result.get('expected_tool', '')}")
        print(f"    Tool Path: {result.get('tool_path', [])}")
        print(f"    Routing Match: {result.get('routing_match', '')}")
        print(f"    Mode: {result['mode']}")
        print(f"    Latency: {result.get('latency_sec', '')}s")
        print(f"    Final answer: {result['final_answer']}")


if __name__ == "__main__":
    try:
        print("\nChoose mode:")
        print("1. Single query")
        print("2. Run all test cases from JSON")
        print("3. Interactive chat")
        mode = input("Enter 1, 2, or 3: ").strip()

        if mode == "2":
            test_cases = load_test_cases()
            batch_results = asyncio.run(run_batch_tests(test_cases))
            print_batch_summary(batch_results)

            json_path, csv_path = save_test_results(batch_results)
            print("\n[INFO] Test results saved:")
            print(f"  JSON: {json_path}")
            print(f"  CSV : {csv_path}")

        elif mode == "3":
            asyncio.run(run_interactive_chat())

        else:
            query = input("Ask ClimateGPT: ").strip()
            if not query:
                print("No query provided.")
                sys.exit(1)

            asyncio.run(run_query(query))

    except KeyboardInterrupt:
        print("\n[INFO] Stopped by user.")
    except requests.exceptions.Timeout:
        print("\n[ERROR] ClimateGPT request timed out.")
    except requests.exceptions.RequestException as e:
        print(f"\n[ERROR] HTTP request failed: {e}")
    except Exception as e:
        print(f"\n[ERROR] Unexpected failure: {e}")