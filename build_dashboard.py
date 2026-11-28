import json
import os
import warnings

import numpy as np
import pandas as pd
from sklearn.linear_model import LassoCV
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")

df = pd.read_csv("data/02-processed/merged_full_RELEASE_DATES_FILTERED.csv")
df["release_year"] = pd.to_datetime(df["approx_release_date_dt"]).dt.year
df = df.rename(columns={"brand_all": "brand", "product_all": "product_line"})
df = df.dropna(subset=["release_year", "brand"])
df["release_year"] = df["release_year"].astype(int)

product_level = (
    df.groupby(["product_line", "brand"])
    .agg(
        release_year=("release_year", "min"),
        shade_count=("hex", "nunique"),
        lightness_var=("lightness", "var"),
    )
    .reset_index()
)

# unique hexes per line, lightest first
shades = (
    df.sort_values("lightness", ascending=False)
    .drop_duplicates(["product_line", "brand", "hex"])
    .groupby(["product_line", "brand"])["hex"]
    .apply(list)
)

rng = np.random.default_rng(42)
lines = []
for row in product_level.itertuples():
    hexes = [h.upper() for h in shades[(row.product_line, row.brand)]]
    lines.append({
        "p": row.product_line,
        "b": row.brand,
        "y": int(row.release_year),
        "n": int(row.shade_count),
        "v": None if pd.isna(row.lightness_var) else round(float(row.lightness_var), 5),
        "h": hexes,
        "m": hexes[len(hexes) // 2],
        "j": round(float(rng.uniform(-0.3, 0.3)), 3),
    })

years = (
    product_level.groupby("release_year")["shade_count"]
    .agg(["median", "count"])
    .reset_index()
)

slope, intercept = np.polyfit(product_level["release_year"], product_level["shade_count"], 1)

lv = product_level[product_level["lightness_var"] > 0]
lv_slope, lv_intercept = np.polyfit(lv["release_year"], lv["lightness_var"], 1)

# m3: lasso on year + brand dummies, same settings as the notebook
dummies = pd.get_dummies(product_level["brand"], drop_first=True)
X = np.column_stack([product_level["release_year"].values, dummies.values.astype(float)])
m3 = Pipeline([
    ("scaler", StandardScaler()),
    ("lasso", LassoCV(cv=5, random_state=42, alphas=200, max_iter=20000)),
])
m3.fit(X, product_level["shade_count"].values)
coefs = m3.named_steps["lasso"].coef_
names = ["Release year"] + list(dummies.columns)
kept = sorted(
    [(name, round(float(c), 3)) for name, c in zip(names, coefs) if abs(c) > 1e-8],
    key=lambda t: t[1],
)

# cross-validation results from fenty_effect_109_final.ipynb (tables 1 and 2 in the report)
models = {
    "shade": [
        {"name": "M1", "label": "Year only", "train": 13.03, "cv": 13.08},
        {"name": "M2", "label": "Year + brand", "train": 9.42, "cv": 14.38},
        {"name": "M3", "label": "LASSO", "train": 12.23, "cv": 13.00},
        {"name": "M4", "label": "Segmented + LASSO", "train": 12.23, "cv": 13.00},
    ],
    "light": [
        {"name": "L1", "label": "Year only", "train": 0.0131, "cv": 0.0129},
        {"name": "L2", "label": "Year + brand", "train": 0.0090, "cv": 0.0151},
        {"name": "L3", "label": "LASSO", "train": 0.0100, "cv": 0.0128},
    ],
}

payload = {
    "lines": lines,
    "years": [
        {"year": int(r.release_year), "median": float(r["median"]), "count": int(r["count"])}
        for _, r in years.iterrows()
    ],
    "trend": {"slope": round(float(slope), 4), "intercept": round(float(intercept), 2)},
    "lvTrend": {"slope": float(lv_slope), "intercept": float(lv_intercept)},
    "lasso": {"names": [k[0] for k in kept], "coefs": [k[1] for k in kept]},
    "models": models,
    "defaults": {
        "a": "Pro Filt'r Soft Matte Longwear Foundation",
        "b": "Dream Radiant Liquid Foundation",
    },
}

summary = {
    "LINES": f"{len(product_level)}",
    "BRANDS": f"{product_level['brand'].nunique()}",
    "MEDIAN": f"{product_level['shade_count'].median():.0f}",
    "PRE2017": f"{(product_level['release_year'] < 2017).sum()}",
    "SHADES": f"{sum(len(l['h']) for l in lines):,}",
    "KEPT": f"{len(kept)}",
    "TOTALCOEF": f"{len(coefs)}",
}

with open("dashboard_template.html") as f:
    html = f.read()

html = html.replace("__DATA__", json.dumps(payload, ensure_ascii=False))
for key, value in summary.items():
    html = html.replace(f"__{key}__", value)

os.makedirs("docs", exist_ok=True)
with open("docs/index.html", "w") as f:
    f.write(html)

print(f"built docs/index.html ({len(lines)} lines, {len(kept)} lasso terms kept)")
