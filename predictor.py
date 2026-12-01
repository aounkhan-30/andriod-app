"""Price prediction. Uses the trained model if ml/model.joblib exists, else a simple rule-based estimate."""
import os
import pandas as pd

MODEL_PATH = os.path.join(os.path.dirname(__file__), "ml", "model.joblib")
BRANDS = ["samsung", "xiaomi", "infinix", "tecno", "oppo", "vivo", "realme", "apple", "google", "oneplus", "other"]
_model = None


def _load():
    global _model
    if _model is None and os.path.exists(MODEL_PATH):
        import joblib
        _model = joblib.load(MODEL_PATH)
    return _model


def _row(d, pta_ok):
    brand = (d.get("brand") or "other").lower()
    return pd.DataFrame([{
        "brand": brand if brand in BRANDS else "other",
        "ram_gb": d.get("ram_gb") or 4, "storage_gb": d.get("storage_gb") or 64,
        "age_years": d.get("age_years") or 2,
        "battery_health": d.get("battery_health_pct") or 85,
        "cycle_count": d.get("cycle_count") if d.get("cycle_count") is not None else 300,
        "pta_approved": 1 if pta_ok else 0,
    }])


def predict(d, pta_status="unknown"):
    """Returns (price_pkr, low, high, source). Unknown PTA is treated as approved until checked."""
    pta_ok = pta_status != "not_approved"
    m = _load()
    if m is not None:
        price = float(m.predict(_row(d, pta_ok))[0])
        source = "ML model"
    else:
        new = 12000 + (d.get("ram_gb") or 4) * 5500 + (d.get("storage_gb") or 64) * 220
        bh = d.get("battery_health_pct") or 85
        price = new * (0.78 ** (d.get("age_years") or 2)) * (0.75 + 0.25 * min(max(bh - 60, 0), 40) / 40)
        price *= 1 if pta_ok else 0.7
        source = "rule-based estimate (train the model for ML prices)"
    price = max(3000, round(price / 500) * 500)
    return price, round(price * 0.92 / 500) * 500, round(price * 1.08 / 500) * 500, source


def grade(d):
    score = d.get("battery_health_pct") or 85
    if (d.get("battery_temp") or 0) > 45:
        score -= 10
    if d.get("battery_condition") not in (None, "Good", "Unknown"):
        score -= 20
    return "A" if score >= 88 else "B" if score >= 75 else "C"
