from pathlib import Path
import pandas as pd

RAW_DIR = Path("data/raw")

def list_raw_files():
    if not RAW_DIR.exists():
        raise FileNotFoundError(f"Missing folder: {RAW_DIR.resolve()}")

    # This finds CSV files in raw/ and all subfolders
    files = sorted(RAW_DIR.rglob("*.csv"))

    print(f"Found {len(files)} CSV file(s) under {RAW_DIR}:")
    for f in files[:20]:  # show only first 20 so terminal doesn't spam
        print(" -", f.relative_to(RAW_DIR))
    if len(files) > 20:
        print(f"... plus {len(files) - 20} more files")

    return files

if __name__ == "__main__":
    files = list_raw_files()

    if not files:
        print("No CSV files found. Put ND-GAIN CSVs inside data/raw/ subfolders.")
    else:
        # Read the first file to confirm reading works
        df = pd.read_csv(files[0])
        print("\nLoaded:", files[0].name)
        print("Rows, Cols:", df.shape)
        print("Columns:", list(df.columns))
        print("\nTop 5 rows:")
        print(df.head())


print("\n--- CONVERT WIDE -> LONG ---")

# 1) Identify year columns again
year_cols = [c for c in df.columns if str(c).isdigit()]

# 2) Convert (melt) into long format
long_df = df.melt(
    id_vars=["ISO3", "Name"],
    value_vars=year_cols,
    var_name="year",
    value_name="value"
)

# 3) Standardize column names to our canonical schema
long_df = long_df.rename(columns={"ISO3": "iso3", "Name": "country"})

# 4) Fix types
long_df["iso3"] = long_df["iso3"].astype(str).str.upper().str.strip()
long_df["country"] = long_df["country"].astype(str).str.strip()
long_df["year"] = long_df["year"].astype(int)
long_df["value"] = pd.to_numeric(long_df["value"], errors="coerce")  # keeps NaN properly

print("Long format rows, cols:", long_df.shape)
print(long_df.head(10))

print("\nMissing values in 'value':", long_df["value"].isna().sum())
print("Unique countries:", long_df["iso3"].nunique())
print("Year min/max:", long_df["year"].min(), long_df["year"].max())
print("\n--- BASIC SCHEMA CHECKS ---")
print("Missing ISO3:", df["ISO3"].isna().sum())
print("Missing Name:", df["Name"].isna().sum())

# Detect year columns (numbers like 1995, 1996...)
year_cols = [c for c in df.columns if str(c).isdigit()]
print("Year columns count:", len(year_cols))
print("Year range:", min(year_cols), "to", max(year_cols))

# Check if year columns are numeric
non_numeric_counts = {}
for c in year_cols:
    non_numeric_counts[c] = pd.to_numeric(df[c], errors="coerce").isna().sum() - df[c].isna().sum()

bad_years = [y for y, cnt in non_numeric_counts.items() if cnt > 0]
print("Years with non-numeric values:", bad_years[:10], "(showing up to 10)")



from pathlib import Path

OUT_DIR = Path("data/processed")
OUT_DIR.mkdir(parents=True, exist_ok=True)

out_path = OUT_DIR / "nd_gain_gain_long.parquet"
long_df.to_parquet(out_path, index=False)

print("\nSaved cleaned file to:", out_path)

