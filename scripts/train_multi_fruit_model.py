#!/usr/bin/env python3
"""Train FreshGuard v3.0.0 Multi-Fruit AI Bundle (5 fruits + baseline normalization + bruise-aware shelf life).

Combines:
1. Multi-fruit physics-calibrated dataset (banana, mango, tomato, apple, strawberry)
2. Existing banana dataset (data/external/combined_banana_dataset.csv)
3. Any real labeled hardware recordings present under data/raw/*.csv (weighted 3x)

Outputs:
- models/model.joblib (v3.0.0 with legacy 3-feature fallback embedded)
- models/model_v3.joblib
- outputs/training_metrics_v3.json
- outputs/multi_fruit_evaluation.png
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor, RandomForestClassifier
from sklearn.metrics import (
    ConfusionMatrixDisplay,
    accuracy_score,
    classification_report,
    confusion_matrix,
    mean_absolute_error,
    mean_squared_error,
)
from sklearn.model_selection import GroupKFold

from src.ai_engine import (
    DEFAULT_BASELINE_MQ3,
    DEFAULT_BASELINE_MQ135,
    FEATURES_V3,
    LABELS,
    STANDARD_FEATURES,
    get_node_calibration,
)
from src.produce_profiles import SUPPORTED_FRUITS, get_profile, normalize_fruit_type
from src.simulator import generate_multi_fruit_dataset

MODEL_OUT = ROOT / "models" / "model.joblib"
MODEL_V3_OUT = ROOT / "models" / "model_v3.joblib"
METRICS_OUT = ROOT / "outputs" / "training_metrics_v3.json"
PLOT_OUT = ROOT / "outputs" / "multi_fruit_evaluation.png"

LABEL_MAP = {"FRESH": "FRESH", "RIPE": "RIPENING", "RIPENING": "RIPENING", "SPOILED": "SPOILED", "ROTTEN": "SPOILED"}


def _prepare_legacy_banana_df() -> pd.DataFrame:
    """Load and transform data/external/combined_banana_dataset.csv into FEATURES_V3 format."""
    combined = ROOT / "data" / "external" / "combined_banana_dataset.csv"
    if not combined.is_file():
        return pd.DataFrame()

    raw = pd.read_csv(combined)
    raw["spoilage_label"] = raw["spoilage_label"].astype(str).str.strip().str.upper().map(LABEL_MAP)
    raw = raw.dropna(subset=["gas_raw", "temperature_c", "humidity_percent", "spoilage_label", "sample_id"]).copy()

    # Compute remaining days per sample_id
    rem_rows: List[float] = []
    spoil_day_by_id: Dict[str, float] = {}
    for sid, grp in raw.groupby("sample_id"):
        sp = grp[grp["spoilage_label"] == "SPOILED"]["day"]
        spoil_day_by_id[str(sid)] = float(sp.min()) if len(sp) > 0 else 8.0
    for _, r in raw.iterrows():
        rem_rows.append(max(0.0, spoil_day_by_id[str(r["sample_id"])] - float(r["day"])))

    rng = np.random.default_rng(77)
    gas_mq3_norm = np.maximum(0.1, raw["gas_raw"].to_numpy(dtype=float) / DEFAULT_BASELINE_MQ3)
    profile = get_profile("banana")
    ratio_scale = profile.mq135_sensitivity / profile.mq3_sensitivity
    gas_mq135_norm = np.maximum(0.1, gas_mq3_norm * ratio_scale + rng.normal(0.0, 0.04, len(raw)))

    return pd.DataFrame({
        "group_id": raw["sample_id"].astype(str) + "_BANANA_EXT",
        "fruit_type": "banana",
        "gas_raw": raw["gas_raw"].astype(float),
        "gas_mq135": np.rint(gas_mq135_norm * DEFAULT_BASELINE_MQ135),
        "gas_mq3_norm": gas_mq3_norm,
        "gas_mq135_norm": gas_mq135_norm,
        "gas_cross_ratio": (gas_mq3_norm + 1e-3) / (gas_mq135_norm + 1e-3),
        "temperature_c": raw["temperature_c"].astype(float),
        "humidity_percent": raw["humidity_percent"].astype(float),
        "cumulative_bruise_load": 0.0,
        "fruit_code": profile.fruit_code,
        "spoilage_label": raw["spoilage_label"],
        "remaining_days": rem_rows,
        "sample_weight": 1.0,
        "origin": "external_banana",
    })


def _load_real_raw_datasets() -> pd.DataFrame:
    """Incorporate any real labeled recordings in data/raw/*.csv (auto-normalized)."""
    raw_dir = ROOT / "data" / "raw"
    if not raw_dir.is_dir():
        return pd.DataFrame()

    frames: List[pd.DataFrame] = []
    for path in sorted(raw_dir.glob("*.csv")):
        try:
            df = pd.read_csv(path)
        except Exception:
            continue
        if "spoilage_label" not in df.columns or "gas_raw" not in df.columns:
            continue
        df["spoilage_label"] = df["spoilage_label"].astype(str).str.strip().str.upper().map(LABEL_MAP)
        df = df.dropna(subset=["gas_raw", "temperature_c", "humidity_percent", "spoilage_label"]).copy()
        if df.empty:
            continue

        fruit = normalize_fruit_type(str(df["fruit_type"].iloc[0])) if "fruit_type" in df.columns else "banana"
        profile = get_profile(fruit)
        sid = str(df["specimen_id"].iloc[0]) if "specimen_id" in df.columns else path.stem
        nid = str(df["node_id"].iloc[0]) if "node_id" in df.columns else None
        cal = get_node_calibration(nid, sid)

        b_mq3 = float(cal.get("baseline_mq3", max(200.0, float(df["gas_raw"].quantile(0.10)))))
        mq3_norm = np.maximum(0.1, df["gas_raw"].to_numpy(dtype=float) / b_mq3)
        if "gas_mq135" in df.columns:
            b_mq135 = float(cal.get("baseline_mq135", max(200.0, float(df["gas_mq135"].quantile(0.10)))))
            mq135_norm = np.maximum(0.1, df["gas_mq135"].to_numpy(dtype=float) / b_mq135)
        else:
            mq135_norm = mq3_norm * (profile.mq135_sensitivity / profile.mq3_sensitivity)

        # Infer remaining days conservatively from label when unknown
        rem_map = {"FRESH": profile.max_shelf_days * 0.75, "RIPENING": profile.max_shelf_days * 0.3, "SPOILED": 0.15}
        frames.append(pd.DataFrame({
            "group_id": f"REAL_{path.stem}",
            "fruit_type": fruit,
            "gas_raw": df["gas_raw"].astype(float),
            "gas_mq135": df["gas_mq135"].astype(float) if "gas_mq135" in df.columns else np.rint(mq135_norm * DEFAULT_BASELINE_MQ135),
            "gas_mq3_norm": mq3_norm,
            "gas_mq135_norm": mq135_norm,
            "gas_cross_ratio": (mq3_norm + 1e-3) / (mq135_norm + 1e-3),
            "temperature_c": df["temperature_c"].astype(float),
            "humidity_percent": df["humidity_percent"].astype(float),
            "cumulative_bruise_load": 0.0,
            "fruit_code": profile.fruit_code,
            "spoilage_label": df["spoilage_label"],
            "remaining_days": df["spoilage_label"].map(rem_map).astype(float),
            "sample_weight": 3.0,
            "origin": "real_raw",
        }))

    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _train_legacy_banana_fallback() -> tuple[Any, Any]:
    """Keep 3-feature legacy classifier/regressor so legacy API callers remain compatible."""
    combined = ROOT / "data" / "external" / "combined_banana_dataset.csv"
    if not combined.is_file():
        return None, None
    df = pd.read_csv(combined)
    df["spoilage_label"] = df["spoilage_label"].astype(str).str.strip().str.upper().map(LABEL_MAP)
    df = df.dropna(subset=STANDARD_FEATURES + ["spoilage_label", "sample_id"]).copy()

    clf = RandomForestClassifier(n_estimators=200, class_weight="balanced", random_state=42, n_jobs=-1, max_depth=12)
    clf.fit(df[STANDARD_FEATURES], df["spoilage_label"])

    shelf_rows = []
    for sid, grp in df.groupby("sample_id"):
        sp = grp[grp["spoilage_label"] == "SPOILED"]["day"]
        sp_day = float(sp.min()) if len(sp) > 0 else 8.0
        for _, r in grp.iterrows():
            shelf_rows.append({
                "gas_raw": r["gas_raw"],
                "temperature_c": r["temperature_c"],
                "humidity_percent": r["humidity_percent"],
                "remaining_days": max(0.0, sp_day - float(r["day"])),
            })
    sdf = pd.DataFrame(shelf_rows)
    reg = GradientBoostingRegressor(n_estimators=200, max_depth=4, random_state=42, learning_rate=0.1)
    reg.fit(sdf[STANDARD_FEATURES], sdf["remaining_days"])
    return clf, reg


def build_training_frame(batches_per_fruit: int = 20, steps_per_batch: int = 48) -> pd.DataFrame:
    sim_df = generate_multi_fruit_dataset(
        fruits=SUPPORTED_FRUITS,
        batches_per_fruit=batches_per_fruit,
        steps_per_batch=steps_per_batch,
        seed=2026,
    )
    sim_df["gas_mq3_norm"] = sim_df["gas_raw"] / np.maximum(10.0, sim_df["baseline_mq3"])
    sim_df["gas_mq135_norm"] = sim_df["gas_mq135"] / np.maximum(10.0, sim_df["baseline_mq135"])
    sim_df["gas_cross_ratio"] = (sim_df["gas_mq3_norm"] + 1e-3) / (sim_df["gas_mq135_norm"] + 1e-3)
    sim_df["fruit_code"] = sim_df["fruit_type"].map(lambda f: get_profile(f).fruit_code)
    sim_df["sample_weight"] = 1.0
    sim_df["origin"] = "physics_sim_v3"

    cols = [
        "group_id", "fruit_type", "gas_raw", "gas_mq135", *FEATURES_V3,
        "spoilage_label", "remaining_days", "sample_weight", "origin",
    ]
    parts = [sim_df[cols]]

    ext_df = _prepare_legacy_banana_df()
    if not ext_df.empty:
        parts.append(ext_df[cols])

    real_df = _load_real_raw_datasets()
    if not real_df.empty:
        parts.append(real_df[cols])

    return pd.concat(parts, ignore_index=True)


def train_and_save(batches_per_fruit: int = 20, steps_per_batch: int = 48) -> dict:
    df = build_training_frame(batches_per_fruit=batches_per_fruit, steps_per_batch=steps_per_batch)
    X = df[FEATURES_V3]
    y_cls = df["spoilage_label"]
    y_reg = df["remaining_days"]
    groups = df["group_id"]
    weights = df["sample_weight"].to_numpy(dtype=float)

    print("=" * 64)
    print(" FreshGuard v3.0.0 Multi-Fruit AI Training")
    print("=" * 64)
    print(f" Total rows: {len(df):,} | Distinct batches: {groups.nunique()} | Origins: {df['origin'].value_counts().to_dict()}")
    print(f" Fruits:     {df['fruit_type'].value_counts().to_dict()}")
    print(f" Classes:    {df['spoilage_label'].value_counts().to_dict()}")

    gkf = GroupKFold(n_splits=5)
    oof_preds = pd.Series(index=df.index, dtype=object)
    oof_shelf = np.zeros(len(df), dtype=float)
    cv_accs, cv_maes, cv_rmses = [], [], []

    for tr, te in gkf.split(X, y_cls, groups=groups):
        c = RandomForestClassifier(n_estimators=250, class_weight="balanced", random_state=42, n_jobs=-1, max_depth=14)
        c.fit(X.iloc[tr], y_cls.iloc[tr], sample_weight=weights[tr])
        p = c.predict(X.iloc[te])
        oof_preds.iloc[te] = p
        cv_accs.append(accuracy_score(y_cls.iloc[te], p))

        r = GradientBoostingRegressor(n_estimators=250, max_depth=4, learning_rate=0.08, random_state=42)
        r.fit(X.iloc[tr], y_reg.iloc[tr], sample_weight=weights[tr])
        pr = np.maximum(0.0, r.predict(X.iloc[te]))
        oof_shelf[te] = pr
        cv_maes.append(mean_absolute_error(y_reg.iloc[te], pr))
        cv_rmses.append(float(np.sqrt(mean_squared_error(y_reg.iloc[te], pr))))

    per_fruit_metrics: Dict[str, Dict[str, float]] = {}
    for fruit in SUPPORTED_FRUITS:
        mask = df["fruit_type"] == fruit
        if mask.any():
            per_fruit_metrics[fruit] = {
                "samples": int(mask.sum()),
                "cv_accuracy": round(float(accuracy_score(y_cls[mask], oof_preds[mask])), 4),
                "shelf_life_mae_days": round(float(mean_absolute_error(y_reg[mask], oof_shelf[mask])), 3),
            }

    print(f"\n GroupKFold 5-fold Classifier Accuracy: {np.mean(cv_accs):.4f} +/- {np.std(cv_accs):.4f}")
    print(f" GroupKFold 5-fold Shelf-Life MAE:     {np.mean(cv_maes):.3f} +/- {np.std(cv_maes):.3f} days")
    print(classification_report(y_cls, oof_preds, labels=LABELS))
    print(" Per-fruit breakdown:", json.dumps(per_fruit_metrics, indent=2))

    # Final models trained on full dataset
    final_clf = RandomForestClassifier(n_estimators=250, class_weight="balanced", random_state=42, n_jobs=-1, max_depth=14)
    final_clf.fit(X, y_cls, sample_weight=weights)

    final_reg = GradientBoostingRegressor(n_estimators=250, max_depth=4, learning_rate=0.08, random_state=42)
    final_reg.fit(X, y_reg, sample_weight=weights)

    legacy_clf, legacy_reg = _train_legacy_banana_fallback()

    metrics_payload = {
        "version": "3.0.0",
        "features": FEATURES_V3,
        "supported_fruits": list(SUPPORTED_FRUITS),
        "total_readings": int(len(df)),
        "total_samples": int(groups.nunique()),
        "origins": {str(k): int(v) for k, v in df["origin"].value_counts().items()},
        "classifier_cv_accuracy": round(float(np.mean(cv_accs)), 4),
        "shelf_life_mae_days": round(float(np.mean(cv_maes)), 3),
        "shelf_life_rmse_days": round(float(np.mean(cv_rmses)), 3),
        "per_fruit": per_fruit_metrics,
        "feature_importances": {
            f: round(float(imp), 4) for f, imp in zip(FEATURES_V3, final_clf.feature_importances_)
        },
    }

    bundle = {
        "classifier": final_clf,
        "regressor": final_reg,
        "legacy_classifier": legacy_clf,
        "legacy_regressor": legacy_reg,
        "features": FEATURES_V3,
        "classes": LABELS,
        "supported_fruits": list(SUPPORTED_FRUITS),
        "dataset_info": metrics_payload,
        "thresholds": {
            lbl: {
                "gas_min": int(df[df["spoilage_label"] == lbl]["gas_raw"].min()),
                "gas_max": int(df[df["spoilage_label"] == lbl]["gas_raw"].max()),
                "gas_mean": int(df[df["spoilage_label"] == lbl]["gas_raw"].mean()),
                "norm_mean": round(float(df[df["spoilage_label"] == lbl]["gas_mq3_norm"].mean()), 3),
            }
            for lbl in LABELS
        },
        "version": "3.0.0",
    }

    MODEL_OUT.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, MODEL_OUT)
    joblib.dump(bundle, MODEL_V3_OUT)

    METRICS_OUT.parent.mkdir(parents=True, exist_ok=True)
    METRICS_OUT.write_text(json.dumps(metrics_payload, indent=2), encoding="utf-8")

    # Save diagnostic evaluation figure
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.5))
    cm = confusion_matrix(y_cls, oof_preds, labels=LABELS)
    ConfusionMatrixDisplay(cm, display_labels=LABELS).plot(ax=axes[0], colorbar=False, cmap="YlGn")
    axes[0].set_title("5-Fruit OOF Confusion Matrix")

    imps = pd.Series(final_clf.feature_importances_, index=FEATURES_V3).sort_values()
    imps.plot(kind="barh", ax=axes[1], color="#12B3A4")
    axes[1].set_title("Feature Importance")

    fruit_accs = [per_fruit_metrics[f]["cv_accuracy"] * 100.0 for f in SUPPORTED_FRUITS if f in per_fruit_metrics]
    fruit_names = [f.capitalize() for f in SUPPORTED_FRUITS if f in per_fruit_metrics]
    axes[2].bar(fruit_names, fruit_accs, color="#FFC531", edgecolor="#17140D")
    axes[2].set_ylim(0, 105)
    axes[2].set_ylabel("Accuracy (%)")
    axes[2].set_title("Per-Fruit CV Accuracy")

    fig.tight_layout()
    fig.savefig(PLOT_OUT, dpi=150)
    plt.close(fig)

    print(f"\nSaved bundle -> {MODEL_OUT} & {MODEL_V3_OUT}")
    print(f"Saved metrics -> {METRICS_OUT}")
    print(f"Saved plots   -> {PLOT_OUT}")
    return metrics_payload


def main() -> None:
    ap = argparse.ArgumentParser(description="Train FreshGuard v3.0.0 Multi-Fruit AI Model")
    ap.add_argument("--batches", type=int, default=20, help="Simulated batches per fruit")
    ap.add_argument("--steps", type=int, default=48, help="Steps per simulated batch")
    args = ap.parse_args()
    train_and_save(batches_per_fruit=args.batches, steps_per_batch=args.steps)


if __name__ == "__main__":
    main()
