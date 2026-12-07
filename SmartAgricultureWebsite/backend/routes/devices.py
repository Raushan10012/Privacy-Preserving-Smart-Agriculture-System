import random
import string
from flask import Blueprint, jsonify, request

from backend.auth import require_api_key
from backend.database import get_db, row_to_device_dict

devices_bp = Blueprint("devices", __name__)


def _generate_device_id():
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    return f"DEV-{suffix}"


@devices_bp.route("", methods=["GET"])
@devices_bp.route("/", methods=["GET"])
def list_devices():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM devices ORDER BY created_at ASC").fetchall()
    return jsonify({"status": "ok", "devices": [row_to_device_dict(r) for r in rows]})


@devices_bp.route("/<device_id>", methods=["GET"])
def get_device(device_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
    if row is None:
        return jsonify({"status": "error", "message": "Device not found"}), 404
    return jsonify({"status": "ok", "device": row_to_device_dict(row)})


@devices_bp.route("", methods=["POST"])
@devices_bp.route("/", methods=["POST"])
@require_api_key
def create_device():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    if not name:
        return jsonify({"status": "error", "message": "Device name is required"}), 400

    try:
        device_id = str(data.get("id", "")).strip() or _generate_device_id()
        moisture = float(data.get("moisture", round(28.0 + random.random() * 15.0, 1)))
        threshold = float(data.get("moistureThreshold", data.get("moisture_threshold", 30.0)))
        temp = float(data.get("temp", round(22.0 + random.random() * 6.0, 1)))
        humidity = float(data.get("humidity", round(55.0 + random.random() * 18.0, 1)))
        npk = data.get("npk") or {}
        npk_n = int(npk.get("n", 40))
        npk_p = int(npk.get("p", 25))
        npk_k = int(npk.get("k", 30))
        battery = int(data.get("battery", 100))
    except (TypeError, ValueError) as exc:
        return jsonify({"status": "error", "message": f"Invalid numeric field: {exc}"}), 400

    auto_irrigate = bool(data.get("autoIrrigate", data.get("auto_irrigate", True)))
    pump_state = bool(data.get("pumpState", moisture < threshold if auto_irrigate else False))

    record = {
        "id": device_id,
        "name": name,
        "type": str(data.get("type", "Soil & Climate Multi-Probe")),
        "protocol": str(data.get("protocol", "HTTP REST (MQTT optional/demo)")),
        "zone": str(data.get("zone", "Field Zone 1")).strip() or "Field Zone 1",
        "mac": str(data.get("mac", "")).strip(),
        "status": str(data.get("status", "online")),
        "moisture": moisture,
        "temp": temp,
        "humidity": humidity,
        "npk_n": npk_n,
        "npk_p": npk_p,
        "npk_k": npk_k,
        "pump_state": 1 if pump_state else 0,
        "auto_irrigate": 1 if auto_irrigate else 0,
        "moisture_threshold": threshold,
        "battery": battery,
        "last_seen": str(data.get("lastSeen", "Just now")),
    }

    with get_db() as conn:
        existing = conn.execute("SELECT id FROM devices WHERE id = ?", (device_id,)).fetchone()
        if existing is not None:
            return jsonify({"status": "error", "message": "Device ID already exists"}), 409

        conn.execute(
            """
            INSERT INTO devices (
                id, name, type, protocol, zone, mac, status,
                moisture, temp, humidity, npk_n, npk_p, npk_k,
                pump_state, auto_irrigate, moisture_threshold, battery, last_seen
            ) VALUES (
                :id, :name, :type, :protocol, :zone, :mac, :status,
                :moisture, :temp, :humidity, :npk_n, :npk_p, :npk_k,
                :pump_state, :auto_irrigate, :moisture_threshold, :battery, :last_seen
            )
            """,
            record,
        )
        created = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()

    return jsonify({"status": "ok", "device": row_to_device_dict(created)}), 201


@devices_bp.route("/<device_id>", methods=["PUT", "PATCH"])
@require_api_key
def update_device(device_id):
    data = request.get_json(silent=True) or {}
    field_map = {
        "name": ("name", str),
        "type": ("type", str),
        "protocol": ("protocol", str),
        "zone": ("zone", str),
        "mac": ("mac", str),
        "status": ("status", str),
        "moisture": ("moisture", float),
        "temp": ("temp", float),
        "humidity": ("humidity", float),
        "pumpState": ("pump_state", lambda v: 1 if bool(v) else 0),
        "pump_state": ("pump_state", lambda v: 1 if bool(v) else 0),
        "autoIrrigate": ("auto_irrigate", lambda v: 1 if bool(v) else 0),
        "auto_irrigate": ("auto_irrigate", lambda v: 1 if bool(v) else 0),
        "moistureThreshold": ("moisture_threshold", float),
        "moisture_threshold": ("moisture_threshold", float),
        "battery": ("battery", int),
        "lastSeen": ("last_seen", str),
    }

    updates = {}
    try:
        for key, val in data.items():
            if key in field_map and val is not None:
                col, caster = field_map[key]
                updates[col] = caster(val)
    except (TypeError, ValueError) as exc:
        return jsonify({"status": "error", "message": f"Invalid field value: {exc}"}), 400

    if not updates:
        return jsonify({"status": "error", "message": "No valid fields to update"}), 400

    with get_db() as conn:
        existing = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        if existing is None:
            return jsonify({"status": "error", "message": "Device not found"}), 404

        prev_pump = int(existing["pump_state"])
        set_clause = ", ".join(f"{col} = ?" for col in updates)
        params = list(updates.values()) + [device_id]
        conn.execute(f"UPDATE devices SET {set_clause} WHERE id = ?", params)

        if "pump_state" in updates and int(updates["pump_state"]) != prev_pump:
            action = "ON" if int(updates["pump_state"]) == 1 else "OFF"
            conn.execute(
                """
                INSERT INTO pump_events (device_id, action, trigger_source, moisture_pct, threshold_pct, ack_status)
                VALUES (?, ?, 'manual_web', ?, ?, 'pending')
                """,
                (device_id, action, float(existing["moisture"]), float(existing["moisture_threshold"])),
            )

        updated = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()

    return jsonify({"status": "ok", "device": row_to_device_dict(updated)})


@devices_bp.route("/<device_id>/pump-command", methods=["GET"])
@require_api_key
def get_pump_command(device_id):
    """Lightweight polling endpoint for ESP32 relay controller."""
    with get_db() as conn:
        dev = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        if dev is None:
            return jsonify({"status": "error", "message": "Device not found"}), 404
        pending = conn.execute(
            """
            SELECT id, action, created_at FROM pump_events
            WHERE device_id = ? AND ack_status = 'pending'
            ORDER BY id DESC LIMIT 1
            """,
            (device_id,),
        ).fetchone()
    return jsonify({
        "status": "ok",
        "device_id": device_id,
        "pumpState": bool(dev["pump_state"]),
        "autoIrrigate": bool(dev["auto_irrigate"]),
        "moistureThreshold": float(dev["moisture_threshold"]),
        "pendingEventId": pending["id"] if pending else None,
        "pendingAction": pending["action"] if pending else None,
    })


@devices_bp.route("/<device_id>/pump-ack", methods=["POST"])
@require_api_key
def ack_pump_command(device_id):
    """Hardware relay acknowledgement callback from ESP32 after switching GPIO."""
    data = request.get_json(silent=True) or {}
    event_id = data.get("event_id") or data.get("pendingEventId")
    actual_state = bool(data.get("pumpState", True))
    try:
        duration_sec = max(0, int(data.get("duration_sec", 0)))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "duration_sec must be an integer"}), 400

    with get_db() as conn:
        dev = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        if dev is None:
            return jsonify({"status": "error", "message": "Device not found"}), 404

        if event_id:
            conn.execute(
                """
                UPDATE pump_events
                SET ack_status = 'acked', duration_sec = ?, acked_at = CURRENT_TIMESTAMP
                WHERE id = ? AND device_id = ?
                """,
                (duration_sec, int(event_id), device_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO pump_events (device_id, action, trigger_source, moisture_pct, threshold_pct, duration_sec, ack_status, acked_at)
                VALUES (?, ?, 'esp32_relay_ack', ?, ?, ?, 'acked', CURRENT_TIMESTAMP)
                """,
                (device_id, "ON" if actual_state else "OFF", float(dev["moisture"]), float(dev["moisture_threshold"]), duration_sec),
            )
        conn.execute(
            "UPDATE devices SET pump_state = ?, status = 'online', last_seen = 'Just now' WHERE id = ?",
            (1 if actual_state else 0, device_id),
        )
    return jsonify({"status": "ok", "device_id": device_id, "pumpState": actual_state, "ack_status": "acked"})


@devices_bp.route("/<device_id>/pump-events", methods=["GET"])
def list_pump_events(device_id):
    try:
        limit = min(100, max(1, int(request.args.get("limit", 25))))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "limit must be an integer"}), 400
    with get_db() as conn:
        dev = conn.execute("SELECT id FROM devices WHERE id = ?", (device_id,)).fetchone()
        if dev is None:
            return jsonify({"status": "error", "message": "Device not found"}), 404
        rows = conn.execute(
            """
            SELECT id, device_id, action, trigger_source, moisture_pct, threshold_pct, duration_sec, ack_status, created_at, acked_at
            FROM pump_events
            WHERE device_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (device_id, limit),
        ).fetchall()
    return jsonify({"status": "ok", "events": [dict(r) for r in rows]})


@devices_bp.route("/<device_id>", methods=["DELETE"])
@require_api_key
def delete_device(device_id):
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
    if cursor.rowcount == 0:
        return jsonify({"status": "error", "message": "Device not found"}), 404
    return jsonify({"status": "ok", "deleted": device_id})
