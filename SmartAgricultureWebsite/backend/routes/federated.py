import json
import math
import os
import time

import numpy as np
from flask import Blueprint, jsonify, request

from backend.auth import require_api_key
from backend.config import PROJECT_ROOT
from federated.fl_core import IRRIGATION_LABELS, IrrigationMLP, normalize_features

federated_bp = Blueprint("federated", __name__)
RESULTS_FILE = os.path.join(PROJECT_ROOT, "federated", "results.json")
MODEL_DIR = os.path.join(PROJECT_ROOT, "federated", "models")
GLOBAL_MODEL_FILE = os.path.join(MODEL_DIR, "irrigation_global.npy")
STATUS_FILE = os.path.join(MODEL_DIR, "status.json")

_cache = {"mtime": None, "weights": None}


def _read_json_safe(path, retries=5):
    for attempt in range(retries):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            if attempt == retries - 1:
                return None
            time.sleep(0.02 * (attempt + 1))


def _load_weights():
    """Return (weights, source, version).

    Uses the model trained by the real federated run (federated/models/) when it exists,
    otherwise falls back to the frozen weights stored in results.json.
    """
    if os.path.exists(GLOBAL_MODEL_FILE):
        try:
            mtime = os.path.getmtime(GLOBAL_MODEL_FILE)
            if _cache["mtime"] != mtime or _cache["weights"] is None:
                _cache["weights"] = np.load(GLOBAL_MODEL_FILE).tolist()
                _cache["mtime"] = mtime
        except (OSError, ValueError):
            pass
        if _cache["weights"] is not None:
            version = None
            if os.path.exists(STATUS_FILE):
                status_data = _read_json_safe(STATUS_FILE)
                if isinstance(status_data, dict):
                    version = status_data.get("model_version")
            return _cache["weights"], "federated_run", version
    if os.path.exists(RESULTS_FILE):
        data = _read_json_safe(RESULTS_FILE)
        weights = data.get("global_dp_model_weights") if isinstance(data, dict) else None
        if weights:
            return weights, "results_json", None
    return None, None, None


@federated_bp.route("/status", methods=["GET"])
def get_federated_status():
    """Progress of the latest real federated run (written by federated/fl_server.py)."""
    if not os.path.exists(STATUS_FILE):
        return jsonify({"status": "idle", "message": "No federated run yet. Run: python -m federated.run_demo"}), 200
    data = _read_json_safe(STATUS_FILE)
    if data is None:
        return jsonify({"status": "busy", "message": "Federated status file is updating, retry shortly"}), 503
    return jsonify({"status": "ok", "run": data})


@federated_bp.route("/results", methods=["GET"])
def get_federated_results():
    if not os.path.exists(RESULTS_FILE):
        return jsonify({"status": "error", "message": "federated/results.json not found"}), 404
    with open(RESULTS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    return jsonify({"status": "ok", "results": data})


@federated_bp.route("/predict", methods=["POST"])
@require_api_key
def predict_irrigation():
    weights, source, version = _load_weights()
    if not weights:
        return jsonify({"status": "error", "message": "Model weights not found"}), 404

    payload = request.get_json(silent=True) or {}

    try:
        if "soil_moisture" in payload and payload["soil_moisture"] is not None:
            soil_moisture = float(payload["soil_moisture"])
            # Accept either VWC fraction (0..1) or percentage (>1) transparently if caller passes soil_moisture
            if soil_moisture > 1.0:
                soil_moisture = soil_moisture / 100.0
        elif "moisture_pct" in payload and payload["moisture_pct"] is not None:
            soil_moisture = float(payload["moisture_pct"]) / 100.0
        elif "moisture" in payload and payload["moisture"] is not None:
            m_val = float(payload["moisture"])
            soil_moisture = m_val / 100.0 if m_val > 1.0 else m_val
        else:
            soil_moisture = 0.22

        features = [
            soil_moisture,
            float(payload.get("moisture_trend_24h", -0.01)),
            float(payload.get("soil_temp", payload.get("temp", 23.0))),
            float(payload.get("air_temp", payload.get("temp", 28.0))),
            float(payload.get("humidity", 55.0)),
            float(payload.get("forecast_rain", 0.5)),
            float(payload.get("soil_ec", 1.1)),
            float(payload.get("solar_radiation", 19.0)),
            float(payload.get("et0", 4.8)),
            float(payload.get("nitrogen_index", 45.0)),
        ]
    except (TypeError, ValueError) as exc:
        return jsonify({"status": "error", "message": f"Invalid numeric feature: {exc}"}), 400

    if not all(math.isfinite(x) for x in features):
        return jsonify({"status": "error", "message": "Features must be finite numbers"}), 400

    model = IrrigationMLP(seed=0)
    model.set_weights(weights)
    probs, _ = model.forward(normalize_features([features]))
    prob_list = [round(float(p) * 100.0, 1) for p in probs[0]]
    pred_idx = int(max(range(len(prob_list)), key=lambda i: prob_list[i]))

    return jsonify({
        "status": "ok",
        "prediction": IRRIGATION_LABELS[pred_idx],
        "probabilities": dict(zip(IRRIGATION_LABELS, prob_list)),
        "vwc_fraction": round(soil_moisture, 4),
        "model_source": source,
        "model_version": version,
    })
