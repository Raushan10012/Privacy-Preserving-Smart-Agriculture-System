"""
Real Agricultural CSV Dataset Loader for Federated Learning Clients.

Supports loading real farm sensor/irrigation CSVs directly on each independent
client machine (`python -m federated.fl_client --data-csv path/to/farm.csv`)
so raw agronomic data never leaves the local farm.

Accepted CSV formats:
1. Full 10-feature irrigation schema:
   soil_moisture, moisture_trend_24h, soil_temp, air_temp, humidity,
   forecast_rain, soil_ec, solar_radiation, et0, nitrogen_index, irrigation_label
   (`irrigation_label` in {0, 1, 2} or {'None', 'Light', 'Heavy'})
2. Standard public Smart-Farming / Crop-Recommendation CSV columns (partial):
   e.g. `N, P, K, temperature, humidity, ph, rainfall` (plus optional `moisture` / `label`)
   Missing sensor columns use physical mid-range agronomic defaults and FAO-56
   water-deficit rules assign `irrigation_label` if no label column exists.
"""

from __future__ import annotations

import csv
import os
from typing import Tuple

import numpy as np

from federated.fl_core import FEATURE_NAMES, FarmDataset, normalize_features

LABEL_MAP = {
    "0": 0, "none": 0, "no": 0, "off": 0, "low_need": 0,
    "1": 1, "light": 1, "moderate": 1, "medium": 1,
    "2": 2, "heavy": 2, "high": 2, "on": 2, "yes": 2,
}


def _col(row: dict, *names, default: float) -> float:
    lower_map = {k.strip().lower(): v for k, v in row.items() if k is not None}
    for n in names:
        v = lower_map.get(n.lower())
        if v is not None and str(v).strip() != "":
            try:
                return float(v)
            except ValueError:
                pass
    return float(default)


def _derive_irrigation_label(moisture_vwc: float, rain_mm: float, et0_mm: float) -> int:
    effective = moisture_vwc + 0.008 * rain_mm - 0.009 * et0_mm
    if effective < 0.17:
        return 2  # Heavy
    if effective < 0.25:
        return 1  # Light
    return 0      # None


def load_farm_csv(
    csv_path: str,
    farm_id: int = 0,
    soil_type: str = "Real-CSV",
    test_fraction: float = 0.2,
    seed: int = 0,
) -> FarmDataset:
    """Read a real agronomic CSV file into a normalized FarmDataset."""
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"Farm CSV not found: {csv_path}")

    rows_raw = []
    labels = []
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not row:
                continue
            m = _col(row, "soil_moisture", "moisture", "vwc", default=24.0)
            if m > 1.0:
                m = m / 100.0
            m = max(0.03, min(0.65, m))

            trend = _col(row, "moisture_trend_24h", "trend", default=-0.008)
            air_t = _col(row, "air_temp", "temperature", "temp", default=26.0)
            soil_t = _col(row, "soil_temp", default=air_t - 3.0)
            hum = _col(row, "humidity", "rh", default=58.0)
            rain = _col(row, "forecast_rain", "rainfall", "rain", "precipitation", default=0.5)
            ec = _col(row, "soil_ec", "ec", default=1.1)
            solar = _col(row, "solar_radiation", "solar", default=18.0)
            et0 = _col(row, "et0", "et0_mm", default=4.5)
            nitro = _col(row, "nitrogen_index", "n", "nitrogen", default=45.0)

            vec = [m, trend, soil_t, air_t, hum, rain, ec, solar, et0, nitro]

            lower_map = {k.strip().lower(): str(v).strip() for k, v in row.items() if k is not None and v is not None}
            raw_lbl = (
                lower_map.get("irrigation_label")
                or lower_map.get("irrigation")
                or lower_map.get("target")
                or ""
            ).lower()
            if raw_lbl in LABEL_MAP:
                lbl = LABEL_MAP[raw_lbl]
            else:
                lbl = _derive_irrigation_label(m, rain, et0)

            rows_raw.append(vec)
            labels.append(lbl)

    if len(rows_raw) < 10:
        raise ValueError(f"Need at least 10 rows in {csv_path}, found {len(rows_raw)}")

    raw_arr = np.asarray(rows_raw, dtype=np.float64)
    y_arr = np.asarray(labels, dtype=np.int64)

    rng = np.random.default_rng(seed)
    perm = rng.permutation(len(raw_arr))
    raw_arr = raw_arr[perm]
    y_arr = y_arr[perm]

    n_test = max(2, min(len(raw_arr) // 2, int(round(len(raw_arr) * test_fraction))))
    n_train = len(raw_arr) - n_test

    raw_train, raw_test = raw_arr[:n_train], raw_arr[n_train:]
    y_train, y_test = y_arr[:n_train], y_arr[n_train:]

    return FarmDataset(
        farm_id=int(farm_id),
        soil_type=soil_type,
        X_train=normalize_features(raw_train),
        y_train=y_train,
        X_test=normalize_features(raw_test),
        y_test=y_test,
        raw_train=raw_train,
        raw_test=raw_test,
    )
