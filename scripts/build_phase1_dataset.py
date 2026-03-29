from pathlib import Path
import pandas as pd

GAIN_CSV = Path("data/raw/resources/gain/gain.csv")
READINESS_CSV = Path("data/raw/resources/readiness/readiness.csv")
VULN_CSV = Path("data/raw/resources/vulnerability/vulnerability.csv")

OUT_PARQUET = Path("data/processed/nd_gain_phase1_long.parquet")
OUT_PARQUET.parent.mkdir(parents=True, exist_ok=True)


def wide_to_long(csv_path: Path, metric_name: str) -> pd.DataFrame:
    if not csv_path.exists():
        raise FileNotFoundError(f"Missing file: {csv_path}")

    df = pd.read_csv(csv_path)

    if "ISO3" not in df.columns or "Name" not in df.columns:
        raise ValueError(f"{csv_path} must contain ISO3 and Name columns")

    year_cols = [c for c in df.columns if c.isdigit()]
    if not year_cols:
        raise ValueError(f"No year columns found in {csv_path}")

    long_df = df.melt(
        id_vars=["ISO3", "Name"],
        value_vars=year_cols,
        var_name="year",
        value_name="value",
    )

    long_df["iso3"] = long_df["ISO3"].astype(str).str.strip().str.upper()
    long_df["country"] = long_df["Name"].astype(str).str.strip()
    long_df["year"] = long_df["year"].astype(int)
    long_df["metric"] = metric_name
    long_df["value"] = pd.to_numeric(long_df["value"], errors="coerce")

    return long_df[["iso3", "country", "year", "metric", "value"]]


def main():
    gain_long = wide_to_long(GAIN_CSV, "gain")
    readiness_long = wide_to_long(READINESS_CSV, "readiness")
    vulnerability_long = wide_to_long(VULN_CSV, "vulnerability")

    phase1 = pd.concat([gain_long, readiness_long, vulnerability_long], ignore_index=True)

    print("Phase 1 rows:", phase1.shape[0])
    print("Metrics:", sorted(phase1["metric"].unique()))
    print("Year min/max:", phase1["year"].min(), phase1["year"].max())
    print("Missing values:", phase1["value"].isna().sum())

    phase1.to_parquet(OUT_PARQUET, index=False)
    print("Saved:", OUT_PARQUET)


if __name__ == "__main__":
    main()