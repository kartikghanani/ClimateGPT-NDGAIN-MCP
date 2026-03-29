import pandas as pd
from pathlib import Path

# ====================================
# PATH CONFIGURATION
# ====================================

BASE_DIR = Path("data/raw/resources")
OUTPUT_DIR = Path("data/processed")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_PARQUET = OUTPUT_DIR / "nd_gain_full_long.parquet"
OUTPUT_CSV = OUTPUT_DIR / "nd_gain_full_long.csv"

all_dfs = []

# Delta files to always skip
DELTA_NAMES = {"readiness_delta", "vulnerability_delta", "gain_delta"}

# Expected schema
EXPECTED_COLUMNS = [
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
]

VALID_CATEGORIES = {"index", "sector", "sub_indicator"}

# ====================================
# HELPERS
# ====================================

def normalize_text(value):
    if pd.isna(value):
        return None
    text = str(value).strip()
    return text if text else None


def normalize_indicator(value):
    if pd.isna(value):
        return None
    text = str(value).strip().lower()
    return text if text else None


def get_year_columns(df: pd.DataFrame) -> list[str]:
    """
    Return only columns that look like year columns: 1995, 1996, ... 2023
    """
    year_cols = []
    for col in df.columns:
        col_str = str(col).strip()
        if col_str.isdigit():
            year_cols.append(col)
    return year_cols


def wide_to_long(df: pd.DataFrame, indicator_name: str, category: str) -> pd.DataFrame:
    """
    Convert one ND-GAIN CSV from wide format to canonical long format.
    Expected ID columns: ISO3, Name
    Year columns are detected dynamically.
    """
    required_cols = {"ISO3", "Name"}
    missing = required_cols - set(df.columns)
    if missing:
        raise ValueError(
            f"Missing required columns {missing} for indicator={indicator_name}, category={category}"
        )

    year_cols = get_year_columns(df)
    if not year_cols:
        raise ValueError(
            f"No year columns found for indicator={indicator_name}, category={category}"
        )

    df_long = df.melt(
        id_vars=["ISO3", "Name"],
        value_vars=year_cols,
        var_name="year",
        value_name="value"
    )

    df_long.rename(columns={"ISO3": "iso3", "Name": "country"}, inplace=True)

    df_long["iso3"] = df_long["iso3"].map(normalize_text)
    df_long["iso3"] = df_long["iso3"].str.upper()

    df_long["country"] = df_long["country"].map(normalize_text)
    df_long["year"] = pd.to_numeric(df_long["year"], errors="coerce")
    df_long["value"] = pd.to_numeric(df_long["value"], errors="coerce")

    df_long["indicator"] = normalize_indicator(indicator_name)
    df_long["category"] = normalize_indicator(category)

    return df_long[["iso3", "country", "year", "indicator", "value", "category"]]


# ====================================
# 1. CORE INDEX FILES
# ====================================

print("\nLoading core index files...")

core_files = {
    "gain": BASE_DIR / "gain" / "gain.csv",
    "readiness": BASE_DIR / "readiness" / "readiness.csv",
    "vulnerability": BASE_DIR / "vulnerability" / "vulnerability.csv"
}

for name, path in core_files.items():
    if path.exists():
        print(f"Loading core index: {name}")
        df = pd.read_csv(path)
        df_long = wide_to_long(df, name, "index")
        all_dfs.append(df_long)
    else:
        print(f"Missing core file: {path}")


# ====================================
# 2. SECTOR INDICATORS
# ====================================

print("\nLoading sector indicators...")

sector_dirs = {
    "readiness": BASE_DIR / "readiness",
    "vulnerability": BASE_DIR / "vulnerability"
}

for _, folder in sector_dirs.items():
    if not folder.exists():
        print(f"Missing sector folder: {folder}")
        continue

    for file in sorted(folder.glob("*.csv")):
        if file.name in {"readiness.csv", "vulnerability.csv"}:
            continue

        indicator_name = normalize_indicator(file.stem)

        if indicator_name in DELTA_NAMES:
            print(f"Skipping delta file: {file.name}")
            continue

        print(f"Loading sector: {indicator_name}")
        df = pd.read_csv(file)
        df_long = wide_to_long(df, indicator_name, "sector")
        all_dfs.append(df_long)


# ====================================
# 3. SUB-INDICATORS
# ====================================

print("\nScanning indicator folders...")

indicator_root = BASE_DIR / "indicators"

if indicator_root.exists():
    for indicator_folder in sorted(indicator_root.iterdir()):
        if not indicator_folder.is_dir():
            continue

        score_file = indicator_folder / "score.csv"

        if score_file.exists():
            indicator_name = normalize_indicator(indicator_folder.name)
            print(f"Loading sub-indicator: {indicator_name}")
            df = pd.read_csv(score_file)
            df_long = wide_to_long(df, indicator_name, "sub_indicator")
            all_dfs.append(df_long)
        else:
            print(f"Missing score.csv in: {indicator_folder}")
else:
    print(f"Missing indicators root: {indicator_root}")


# ====================================
# VALIDATE WE HAVE DATA
# ====================================

if not all_dfs:
    raise RuntimeError("No ND-GAIN dataframes were loaded. Check your raw resource paths.")


# ====================================
# COMBINE DATASETS
# ====================================

print("\nCombining all indicators...")

final_df = pd.concat(all_dfs, ignore_index=True)

# Drop rows missing essential fields
final_df = final_df.dropna(subset=["iso3", "country", "year", "indicator", "category"])

# Standard cleanup
final_df["iso3"] = final_df["iso3"].astype(str).str.strip().str.upper()
final_df["country"] = final_df["country"].astype(str).str.strip()
final_df["indicator"] = final_df["indicator"].astype(str).str.strip().str.lower()
final_df["category"] = final_df["category"].astype(str).str.strip().str.lower()

# Convert year safely
final_df["year"] = final_df["year"].astype(int)

# Mark missing values instead of deleting them
final_df["is_missing"] = final_df["value"].isna()

# Remove duplicate rows
final_df = final_df.drop_duplicates(
    subset=["iso3", "country", "year", "indicator", "category"]
)


# ====================================
# RENAME id_* CODES -> HUMAN LABELS
# ====================================

RENAME = {
    "id_food_01": "projected_change_of_cereal_yields",
    "id_food_02": "projected_population_change",
    "id_food_03": "food_import_dependency",
    "id_food_04": "rural_population",
    "id_food_05": "agricultural_capacity",
    "id_food_06": "child_malnutrition",

    "id_wate_01": "projected_change_of_annual_runoff",
    "id_wate_02": "projected_change_of_annual_groundwater_recharge",
    "id_wate_03": "fresh_water_withdrawal_rate",
    "id_wate_04": "water_dependency_ratio",
    "id_wate_05": "dam_capacity",
    "id_wate_06": "access_to_reliable_drinking_water",

    "id_heal_01": "projected_change_of_deaths_from_climate_change_induced_diseases",
    "id_heal_02": "projected_change_in_vector_borne_disease",
    "id_heal_03": "slum_population",
    "id_heal_04": "dependency_on_external_resource_for_health_services",
    "id_heal_05": "medical_staff",
    "id_heal_06": "access_to_improved_sanitation_facilities",

    "id_ecos_01": "projected_change_of_biome_distribution",
    "id_ecos_02": "projected_change_of_marine_biodiversity",
    "id_ecos_03": "natural_capital_dependency",
    "id_ecos_04": "ecological_footprint",
    "id_ecos_05": "protected_biomes",
    "id_ecos_06": "engagement_in_international_environmental_conventions",

    "id_habi_01": "projected_change_of_warm_periods",
    "id_habi_02": "projected_change_of_flood_hazard",
    "id_habi_03": "urban_concentration",
    "id_habi_04": "age_dependency_ratio",
    "id_habi_05": "quality_of_trade_and_transport_infrastructure",
    "id_habi_06": "paved_roads",

    "id_infr_01": "projected_change_of_hydropower_generation_capacity",
    "id_infr_02": "projected_change_of_sea_level_rise_impacts",
    "id_infr_03": "dependency_on_imported_energy",
    "id_infr_04": "population_living_below_5m_above_sea_level",
    "id_infr_05": "electricity_access",
    "id_infr_06": "disaster_preparedness",

    "id_econ_01": "doing_business",

    "id_gove_01": "political_stability",
    "id_gove_02": "control_of_corruption",
    "id_gove_03": "rule_of_law",
    "id_gove_04": "regulatory_quality",

    "id_soci_01": "social_inequality",
    "id_soci_02": "ict_infrastructure",
    "id_soci_03": "education",
    "id_soci_04": "innovation",
}

final_df["indicator"] = final_df["indicator"].replace(RENAME)
print(f"Renamed {len(RENAME)} id_* codes to human-readable names")


# ====================================
# ADD HIERARCHY COLUMNS
# dimension | sector | component
# ====================================

HIERARCHY = {
    # Top-level
    "gain":               ("overall",            None,             None),
    "readiness":          ("readiness",     None,             None),
    "vulnerability":      ("vulnerability", None,             None),

    # Sector-level vulnerability
    "food":               ("vulnerability", "food",           None),
    "water":              ("vulnerability", "water",          None),
    "health":             ("vulnerability", "health",         None),
    "ecosystems":         ("vulnerability", "ecosystems",     None),
    "habitat":            ("vulnerability", "human_habitat",  None),
    "infrastructure":     ("vulnerability", "infrastructure", None),

    # Cross-cutting vulnerability components
    "exposure":           ("vulnerability", None,             "exposure"),
    "sensitivity":        ("vulnerability", None,             "sensitivity"),
    "capacity":           ("vulnerability", None,             "adaptive_capacity"),

    # Sector-level readiness
    "economic":           ("readiness",     "economic",       None),
    "governance":         ("readiness",     "governance",     None),
    "social":             ("readiness",     "social",         None),

    # Vulnerability sub-indicators — Food
    "projected_change_of_cereal_yields":           ("vulnerability", "food", "exposure"),
    "projected_population_change":                 ("vulnerability", "food", "exposure"),
    "food_import_dependency":                      ("vulnerability", "food", "sensitivity"),
    "rural_population":                            ("vulnerability", "food", "sensitivity"),
    "agricultural_capacity":                       ("vulnerability", "food", "adaptive_capacity"),
    "child_malnutrition":                          ("vulnerability", "food", "adaptive_capacity"),

    # Water
    "projected_change_of_annual_runoff":               ("vulnerability", "water", "exposure"),
    "projected_change_of_annual_groundwater_recharge": ("vulnerability", "water", "exposure"),
    "fresh_water_withdrawal_rate":                     ("vulnerability", "water", "sensitivity"),
    "water_dependency_ratio":                          ("vulnerability", "water", "sensitivity"),
    "dam_capacity":                                    ("vulnerability", "water", "adaptive_capacity"),
    "access_to_reliable_drinking_water":               ("vulnerability", "water", "adaptive_capacity"),

    # Health
    "projected_change_of_deaths_from_climate_change_induced_diseases": ("vulnerability", "health", "exposure"),
    "projected_change_in_vector_borne_disease":                        ("vulnerability", "health", "exposure"),
    "slum_population":                                                 ("vulnerability", "health", "sensitivity"),
    "dependency_on_external_resource_for_health_services":             ("vulnerability", "health", "sensitivity"),
    "medical_staff":                                                   ("vulnerability", "health", "adaptive_capacity"),
    "access_to_improved_sanitation_facilities":                        ("vulnerability", "health", "adaptive_capacity"),

    # Ecosystems
    "projected_change_of_biome_distribution":                ("vulnerability", "ecosystems", "exposure"),
    "projected_change_of_marine_biodiversity":               ("vulnerability", "ecosystems", "exposure"),
    "natural_capital_dependency":                            ("vulnerability", "ecosystems", "sensitivity"),
    "ecological_footprint":                                  ("vulnerability", "ecosystems", "sensitivity"),
    "protected_biomes":                                      ("vulnerability", "ecosystems", "adaptive_capacity"),
    "engagement_in_international_environmental_conventions": ("vulnerability", "ecosystems", "adaptive_capacity"),

    # Human habitat
    "projected_change_of_warm_periods":              ("vulnerability", "human_habitat", "exposure"),
    "projected_change_of_flood_hazard":              ("vulnerability", "human_habitat", "exposure"),
    "urban_concentration":                           ("vulnerability", "human_habitat", "sensitivity"),
    "age_dependency_ratio":                          ("vulnerability", "human_habitat", "sensitivity"),
    "quality_of_trade_and_transport_infrastructure": ("vulnerability", "human_habitat", "adaptive_capacity"),
    "paved_roads":                                   ("vulnerability", "human_habitat", "adaptive_capacity"),

    # Infrastructure
    "projected_change_of_hydropower_generation_capacity": ("vulnerability", "infrastructure", "exposure"),
    "projected_change_of_sea_level_rise_impacts":         ("vulnerability", "infrastructure", "exposure"),
    "dependency_on_imported_energy":                      ("vulnerability", "infrastructure", "sensitivity"),
    "population_living_below_5m_above_sea_level":         ("vulnerability", "infrastructure", "sensitivity"),
    "electricity_access":                                 ("vulnerability", "infrastructure", "adaptive_capacity"),
    "disaster_preparedness":                              ("vulnerability", "infrastructure", "adaptive_capacity"),

    # Readiness sub-indicators
    "doing_business":        ("readiness", "economic",   "economic"),
    "political_stability":   ("readiness", "governance", "governance"),
    "control_of_corruption": ("readiness", "governance", "governance"),
    "rule_of_law":           ("readiness", "governance", "governance"),
    "regulatory_quality":    ("readiness", "governance", "governance"),
    "social_inequality":     ("readiness", "social",     "social"),
    "ict_infrastructure":    ("readiness", "social",     "social"),
    "education":             ("readiness", "social",     "social"),
    "innovation":            ("readiness", "social",     "social"),

    # Optional context indicators
    "gdp":                   ("context", None, None),
    "hdi":                   ("context", None, None),
    "pop":                   ("context", None, None),
}


# ====================================
# DIRECTION MAP
# ====================================

DIRECTION = {
    # Top-level
    "gain": "higher_is_better",
    "readiness": "higher_is_better",
    "vulnerability": "lower_is_better",

    # Vulnerability sectors
    "food": "lower_is_better",
    "water": "lower_is_better",
    "health": "lower_is_better",
    "ecosystems": "lower_is_better",
    "habitat": "lower_is_better",
    "infrastructure": "lower_is_better",

    # Cross-cutting vulnerability components
    "exposure": "lower_is_better",
    "sensitivity": "lower_is_better",
    "capacity": "lower_is_better",

    # Readiness sectors
    "economic": "higher_is_better",
    "governance": "higher_is_better",
    "social": "higher_is_better",

    # Vulnerability sub-indicators
    "projected_change_of_cereal_yields": "lower_is_better",
    "projected_population_change": "lower_is_better",
    "food_import_dependency": "lower_is_better",
    "rural_population": "lower_is_better",
    "agricultural_capacity": "lower_is_better",
    "child_malnutrition": "lower_is_better",
    "projected_change_of_annual_runoff": "lower_is_better",
    "projected_change_of_annual_groundwater_recharge": "lower_is_better",
    "fresh_water_withdrawal_rate": "lower_is_better",
    "water_dependency_ratio": "lower_is_better",
    "dam_capacity": "lower_is_better",
    "access_to_reliable_drinking_water": "lower_is_better",
    "projected_change_of_deaths_from_climate_change_induced_diseases": "lower_is_better",
    "projected_change_in_vector_borne_disease": "lower_is_better",
    "slum_population": "lower_is_better",
    "dependency_on_external_resource_for_health_services": "lower_is_better",
    "medical_staff": "lower_is_better",
    "access_to_improved_sanitation_facilities": "lower_is_better",
    "projected_change_of_biome_distribution": "lower_is_better",
    "projected_change_of_marine_biodiversity": "lower_is_better",
    "natural_capital_dependency": "lower_is_better",
    "ecological_footprint": "lower_is_better",
    "protected_biomes": "lower_is_better",
    "engagement_in_international_environmental_conventions": "lower_is_better",
    "projected_change_of_warm_periods": "lower_is_better",
    "projected_change_of_flood_hazard": "lower_is_better",
    "urban_concentration": "lower_is_better",
    "age_dependency_ratio": "lower_is_better",
    "quality_of_trade_and_transport_infrastructure": "lower_is_better",
    "paved_roads": "lower_is_better",
    "projected_change_of_hydropower_generation_capacity": "lower_is_better",
    "projected_change_of_sea_level_rise_impacts": "lower_is_better",
    "dependency_on_imported_energy": "lower_is_better",
    "population_living_below_5m_above_sea_level": "lower_is_better",
    "electricity_access": "lower_is_better",
    "disaster_preparedness": "lower_is_better",

    # Readiness sub-indicators
    "doing_business": "higher_is_better",
    "political_stability": "higher_is_better",
    "control_of_corruption": "higher_is_better",
    "rule_of_law": "higher_is_better",
    "regulatory_quality": "higher_is_better",
    "social_inequality": "higher_is_better",
    "ict_infrastructure": "higher_is_better",
    "education": "higher_is_better",
    "innovation": "higher_is_better",

    # Optional context indicators
    "gdp": "higher_is_better",
    "hdi": "higher_is_better",
    "pop": "higher_is_better",
}

final_df["dimension"] = final_df["indicator"].map({k: v[0] for k, v in HIERARCHY.items()})
final_df["sector"] = final_df["indicator"].map({k: v[1] for k, v in HIERARCHY.items()})
final_df["component"] = final_df["indicator"].map({k: v[2] for k, v in HIERARCHY.items()})
final_df["direction"] = final_df["indicator"].map(DIRECTION)

unmapped_hierarchy = sorted(
    final_df.loc[final_df["dimension"].isna(), "indicator"].dropna().unique().tolist()
)

missing_direction = sorted(
    final_df.loc[final_df["direction"].isna(), "indicator"].dropna().unique().tolist()
)

if unmapped_hierarchy:
    print(f"WARNING: {len(unmapped_hierarchy)} indicator(s) missing hierarchy mapping: {unmapped_hierarchy}")
else:
    print("Hierarchy columns added — all indicators mapped")

if missing_direction:
    print(f"WARNING: {len(missing_direction)} indicator(s) missing direction mapping: {missing_direction}")
else:
    print("Direction column added — all indicators mapped")


# ====================================
# VALIDATIONS
# ====================================

found_categories = set(final_df["category"].dropna().unique())
invalid_categories = found_categories - VALID_CATEGORIES
if invalid_categories:
    raise ValueError(f"Invalid category values found: {sorted(invalid_categories)}")

invalid_iso3 = sorted(
    final_df.loc[
        final_df["iso3"].isna() | (final_df["iso3"].str.len() != 3),
        "iso3"
    ].dropna().unique().tolist()
)
if invalid_iso3:
    print(f"WARNING: Found invalid ISO3 values: {invalid_iso3[:20]}")

min_year = int(final_df["year"].min())
max_year = int(final_df["year"].max())
if min_year < 1995 or max_year > 2023:
    print(f"WARNING: Unexpected year range detected: {min_year}–{max_year}")
else:
    print(f"Year range validated: {min_year}–{max_year}")


# ====================================
# FINAL SORT + COLUMN ORDER
# ====================================

final_df = final_df.sort_values(
    by=["iso3", "year", "category", "indicator"]
).reset_index(drop=True)

final_df = final_df[
    [
        "iso3", "country", "year",
        "indicator", "value", "category", "is_missing",
        "dimension", "sector", "component", "direction"
    ]
]

missing_cols = [c for c in EXPECTED_COLUMNS if c not in final_df.columns]
extra_cols = [c for c in final_df.columns if c not in EXPECTED_COLUMNS]

if missing_cols:
    raise ValueError(f"Missing expected columns: {missing_cols}")

if extra_cols:
    print(f"WARNING: Extra columns found: {extra_cols}")


# ====================================
# EXPORT DATASET
# ====================================

final_df.to_parquet(OUTPUT_PARQUET, index=False)
final_df.to_csv(OUTPUT_CSV, index=False)

print("\n=================================")
print("ND-GAIN DATASET BUILT SUCCESSFULLY")
print("Total Rows:", len(final_df))
print("Indicators:", final_df["indicator"].nunique())
print("Countries:", final_df["iso3"].nunique())
print("Missing Values:", int(final_df["is_missing"].sum()))
print("Saved Parquet to:", OUTPUT_PARQUET)
print("Saved CSV to:", OUTPUT_CSV)
print("=================================")