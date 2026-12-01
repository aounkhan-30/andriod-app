"""Train the price model and log every run to MLflow.
Run from the project folder:  python ml/train.py
Then view runs with:          mlflow ui --backend-store-uri sqlite:///mlflow.db
Put real listings (OLX/PakWheels) in data/phones.csv to replace the synthetic data."""
import os, sys
import numpy as np, pandas as pd, joblib, mlflow, mlflow.sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(ROOT, "data", "phones.csv")
FEATURES = ["brand", "ram_gb", "storage_gb", "age_years", "battery_health", "cycle_count", "pta_approved"]
BRAND_MULT = {"samsung": 1.15, "xiaomi": 0.95, "infinix": 0.7, "tecno": 0.68, "oppo": 0.9, "vivo": 0.9,
              "realme": 0.85, "apple": 2.2, "google": 1.3, "oneplus": 1.1, "other": 0.7}


def make_synthetic(n=1500, seed=42):
    r = np.random.default_rng(seed)
    brand = r.choice(list(BRAND_MULT), n, p=[.22, .18, .12, .1, .09, .08, .06, .07, .02, .03, .03])
    ram = r.choice([3, 4, 6, 8, 12], n, p=[.1, .3, .25, .27, .08])
    storage = r.choice([32, 64, 128, 256], n, p=[.1, .35, .4, .15])
    age = r.integers(0, 7, n)
    cycles = np.clip(age * 130 + r.normal(0, 90, n), 20, 1200).astype(int)
    bh = np.clip(100 - cycles * 0.035 + r.normal(0, 3, n), 60, 100).round()
    pta = r.choice([1, 0], n, p=[.82, .18])
    new = np.array([BRAND_MULT[b] for b in brand]) * (12000 + ram * 5500 + storage * 220)
    used = new * 0.78 ** age * (0.75 + 0.25 * (bh - 60) / 40) * np.where(pta == 1, 1, 0.7) * r.lognormal(0, 0.06, n)
    return pd.DataFrame(dict(brand=brand, ram_gb=ram, storage_gb=storage, age_years=age, battery_health=bh,
                             cycle_count=cycles, pta_approved=pta, price_pkr=used.round(-2)))


def main():
    if not os.path.exists(CSV):
        os.makedirs(os.path.dirname(CSV), exist_ok=True)
        make_synthetic().to_csv(CSV, index=False)
        print("No data/phones.csv found: created SYNTHETIC data. Replace it with real listings for real prices.")
    df = pd.read_csv(CSV)
    X, y = df[FEATURES], df["price_pkr"]
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=1)
    prep = ColumnTransformer([("b", OneHotEncoder(handle_unknown="ignore"), ["brand"])], remainder="passthrough")
    candidates = {
        "LinearRegression": (LinearRegression(), {}),
        "RandomForest": (RandomForestRegressor(n_estimators=200, random_state=1), {"n_estimators": 200}),
        "GradientBoosting": (GradientBoostingRegressor(random_state=1), {"learning_rate": 0.1}),
    }
    mlflow.set_tracking_uri("sqlite:///" + os.path.join(ROOT, "mlflow.db"))
    mlflow.set_experiment("phonescope-price-prediction")
    best, best_mae = None, float("inf")
    for name, (est, params) in candidates.items():
        pipe = Pipeline([("prep", prep), ("model", est)])
        with mlflow.start_run(run_name=name):
            pipe.fit(Xtr, ytr)
            pred = pipe.predict(Xte)
            mae, r2 = mean_absolute_error(yte, pred), r2_score(yte, pred)
            mlflow.log_param("model", name)
            mlflow.log_params(params)
            mlflow.log_param("rows", len(df))
            mlflow.log_metric("mae_pkr", mae)
            mlflow.log_metric("r2", r2)
            mlflow.sklearn.log_model(pipe, "model", serialization_format="cloudpickle")
            print(f"{name:18s} MAE = Rs {mae:,.0f}   R2 = {r2:.3f}")
        if mae < best_mae:
            best, best_mae, best_name = pipe, mae, name
    joblib.dump(best, os.path.join(ROOT, "ml", "model.joblib"))
    print(f"Saved best model: {best_name}")


if __name__ == "__main__":
    sys.exit(main())
