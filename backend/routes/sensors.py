import math
from flask import Blueprint, jsonify, request

from backend.auth import require_api_key
from backend.database import get_db, row_to_device_dict

sensors_bp = Blueprint("sensors", __name__)


def _parse_bounded_float(payload, keys, label, min_val, max_val, required=True):
    raw = None
    for k in keys:
        if k in payload and payload[k] is not None and payload[k] != "":
            raw = payload[k]
            break

    if raw is None:
        if required:
            return None, f"{label} is required"
        return None, None

    if isinstance(raw, bool):
        return None, f"{label} must be numeric"

    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None, f"{label} must be numeric"

    if not math.isfinite(val) or val < min_val or val > max_val:
        return None, f"{label} must be between {min_val} and {max_val}"

    return val, None


@sensors_bp.route("", methods=["GET"])
@sensors_bp.route("/", methods=["GET"])
@sensors_bp.route("/latest", methods=["GET"])
def get_latest_sensors():
    device_id = request.args.get("device_id")
    with get_db() as conn:
        if device_id:
            row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
            if row is None:
                return jsonify({"status": "error", "message": "Device not found"}), 404
            return jsonify({"status": "ok", "device": row_to_device_dict(row)})

        rows = conn.execute("SELECT * FROM devices ORDER BY created_at ASC").fetchall()
    return jsonify({"status": "ok", "devices": [row_to_device_dict(r) for r in rows]})


@sensors_bp.route("/<device_id>", methods=["GET"])
def get_device_sensor_history(device_id):
    try:
        limit = min(100, max(1, int(request.args.get("limit", 25))))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "limit must be an integer"}), 400

    with get_db() as conn:
        device = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        if device is None:
            return jsonify({"status": "error", "message": "Device not found"}), 404

        readings = conn.execute(
            """
            SELECT id, device_id, moisture, temperature, humidity, pump_state, recorded_at
            FROM sensor_readings
            WHERE device_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (device_id, limit),
        ).fetchall()

    return jsonify({
        "status": "ok",
        "device": row_to_device_dict(device),
        "readings": [dict(r) for r in reversed(readings)],
    })


@sensors_bp.route("", methods=["POST"])
@sensors_bp.route("/", methods=["POST"])
@sensors_bp.route("/ingest", methods=["POST"])
@require_api_key
def ingest_sensor_reading():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "JSON object payload required"}), 400

    device_id = str(data.get("device_id", data.get("deviceId", ""))).strip()
    if not device_id:
        return jsonify({"status": "error", "message": "device_id is required"}), 400

    moisture, err = _parse_bounded_float(data, ("moisture",), "moisture", 0.0, 100.0, required=True)
    if err:
        return jsonify({"status": "error", "message": err}), 400

    temperature, err = _parse_bounded_float(
        data, ("temperature", "temp"), "temperature", -20.0, 70.0, required=True
    )
    if err:
        return jsonify({"status": "error", "message": err}), 400

    humidity, err = _parse_bounded_float(data, ("humidity",), "humidity", 0.0, 100.0, required=True)
    if err:
        return jsonify({"status": "error", "message": err}), 400

    soil_ec, err = _parse_bounded_float(
        data, ("soil_ec", "ec"), "soil_ec", 0.0, 20.0, required=False
    )
    if err:
        return jsonify({"status": "error", "message": err}), 400

    battery_val, err = _parse_bounded_float(
        data, ("battery",), "battery", 0.0, 100.0, required=False
    )
    if err:
        return jsonify({"status": "error", "message": err}), 400

    with get_db() as conn:
        device = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        if device is None:
            return jsonify({"status": "error", "message": "Device not found"}), 404

        threshold = float(device["moisture_threshold"])
        auto_irrigate = bool(device["auto_irrigate"])
        prev_pump = bool(device["pump_state"])
        pump_state = prev_pump

        if auto_irrigate:
            if moisture < threshold:
                pump_state = True
            elif moisture >= threshold + 6.0:
                pump_state = False

        ec_to_save = soil_ec if soil_ec is not None else float(device["soil_ec"] if "soil_ec" in device.keys() else 1.1)
        bat_to_save = int(round(battery_val)) if battery_val is not None else int(device["battery"])
        pump_int = 1 if pump_state else 0
        conn.execute(
            """
            UPDATE devices
            SET moisture = ?, temp = ?, humidity = ?, soil_ec = ?, battery = ?, pump_state = ?, status = 'online', last_seen = 'Just now'
            WHERE id = ?
            """,
            (moisture, temperature, humidity, ec_to_save, bat_to_save, pump_int, device_id),
        )
        conn.execute(
            """
            INSERT INTO sensor_readings (device_id, moisture, temperature, humidity, soil_ec, battery, pump_state)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (device_id, moisture, temperature, humidity, ec_to_save, bat_to_save, pump_int),
        )
        pending_event_id = None
        if pump_state != prev_pump:
            cur = conn.execute(
                """
                INSERT INTO pump_events (device_id, action, trigger_source, moisture_pct, threshold_pct, ack_status)
                VALUES (?, ?, 'auto_ingest', ?, ?, 'pending')
                """,
                (device_id, "ON" if pump_state else "OFF", moisture, threshold),
            )
            pending_event_id = cur.lastrowid
        updated = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()

    return jsonify({
        "status": "ok",
        "device": row_to_device_dict(updated),
        "vwc_fraction": round(moisture / 100.0, 4),
        "soil_ec": ec_to_save,
        "battery": bat_to_save,
        "pumpState": pump_state,
        "pendingEventId": pending_event_id,
    }), 201
