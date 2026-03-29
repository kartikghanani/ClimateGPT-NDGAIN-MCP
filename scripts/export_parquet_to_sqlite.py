from pathlib import Path
import sqlite3
import pandas as pd

TABLE_NAME = "nd_gain_long"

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


def validate_columns(df: pd.DataFrame) -> None:
    missing_cols = [col for col in EXPECTED_COLUMNS if col not in df.columns]
    extra_cols = [col for col in df.columns if col not in EXPECTED_COLUMNS]

    if missing_cols:
        raise ValueError(f"Missing expected columns in Parquet: {missing_cols}")

    if extra_cols:
        print(f"WARNING: Extra columns found in Parquet and will also be written to SQLite: {extra_cols}")


def normalize_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    # Keep only expected columns in stable order
    df = df[EXPECTED_COLUMNS]

    # Normalize string columns
    text_cols = ["iso3", "country", "indicator", "category", "dimension", "sector", "component", "direction"]
    for col in text_cols:
        df[col] = df[col].where(df[col].notna(), None)
        df[col] = df[col].map(lambda x: x.strip() if isinstance(x, str) else x)

    # Normalize required fields
    df["iso3"] = df["iso3"].map(lambda x: x.upper() if isinstance(x, str) else x)
    df["indicator"] = df["indicator"].map(lambda x: x.lower() if isinstance(x, str) else x)
    df["category"] = df["category"].map(lambda x: x.lower() if isinstance(x, str) else x)

    # Numeric conversions
    df["year"] = pd.to_numeric(df["year"], errors="raise").astype(int)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")

    # SQLite stores booleans better as integers
    if df["is_missing"].dtype != "int64":
        df["is_missing"] = df["is_missing"].fillna(False).astype(int)

    return df


def create_indexes(conn: sqlite3.Connection) -> None:
    print("Creating indexes...")

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_nd_gain_iso3_year_indicator
        ON nd_gain_long (iso3, year, indicator)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_nd_gain_country_year_indicator
        ON nd_gain_long (country, year, indicator)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_nd_gain_indicator_year
        ON nd_gain_long (indicator, year)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_nd_gain_iso3_year
        ON nd_gain_long (iso3, year)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_nd_gain_category
        ON nd_gain_long (category)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_nd_gain_dimension_sector
        ON nd_gain_long (dimension, sector)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_nd_gain_direction
        ON nd_gain_long (direction)
    """)


def main():
    BASE_DIR = Path(__file__).resolve().parents[1]

    parquet_path = BASE_DIR / "data" / "processed" / "nd_gain_full_long.parquet"
    sqlite_path = BASE_DIR / "data" / "processed" / "nd_gain_full_long.sqlite"

    if not parquet_path.exists():
        raise FileNotFoundError(f"Parquet file not found: {parquet_path}")

    print(f"Reading Parquet from: {parquet_path}")
    df = pd.read_parquet(parquet_path)

    print(f"Loaded rows: {len(df)}")
    print(f"Loaded columns: {list(df.columns)}")

    validate_columns(df)

    print("Normalizing dataframe for SQLite export...")
    df = normalize_dataframe(df)

    print(f"Writing SQLite DB to: {sqlite_path}")
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(sqlite_path)

    try:
        df.to_sql(TABLE_NAME, conn, if_exists="replace", index=False)

        create_indexes(conn)
        conn.commit()

        row_count = conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()[0]
        col_info = conn.execute(f"PRAGMA table_info({TABLE_NAME})").fetchall()

        print(f"Done. Rows in SQLite: {row_count}")
        print("SQLite schema:")
        for col in col_info:
            print(f"  - {col[1]} ({col[2]})")

    finally:
        conn.close()


if __name__ == "__main__":
    main()