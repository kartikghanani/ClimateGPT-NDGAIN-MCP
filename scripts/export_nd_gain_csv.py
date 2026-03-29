import pandas as pd
from pathlib import Path

# paths
input_file = Path("data/processed/nd_gain_full_long.parquet")
output_file = Path("data/processed/nd_gain_full_long.csv")

print("Loading parquet dataset...")

df = pd.read_parquet(input_file)

print("Rows:", len(df))
print("Indicators:", df["indicator"].nunique())
print("Countries:", df["iso3"].nunique())

print("\nExporting CSV...")

df.to_csv(output_file, index=False)

print("\nCSV Export Complete")
print("Saved to:", output_file)