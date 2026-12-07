"""SQL-backed Historical Analytics & CSV Export routes."""

import csv
import io

from flask import Blueprint, Response, jsonify, request

from backend.database import get_db

analytics_bp = Blueprint("analytics", __name__)


@analytics_bp.route("/summary", methods=["GET"])
def analytics_summary():
    device_id = (request.args.get("device_id") or "").strip()
    try:
        days = min(90, max(1, int(request.args.get("days", 7))))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "days must be an integer between 1 and 90"}), 400

    modifier = f"-{days} days"
    with get_db() as conn:
        if device_id:
            dev_exists = conn.execute("SELECT id FROM devices WHERE id = ?", (device_id,)).fetchone()
            if dev_exists is None:
                return jsonify({"status": "error", "message": "Device not found"}), 404

        where_sensor = "recorded_at >= datetime('now', ?)"
        params_sensor = [modifier]
        if device_id:
            where_sensor += " AND device_id = ?"
            params_sensor.append(device_id)

        kpi_row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS reading_count,
                ROUND(AVG(moisture), 2) AS avg_moisture,
                ROUND(MIN(moisture), 2) AS min_moisture,
                ROUND(MAX(moisture), 2) AS max_moisture,
                ROUND(AVG(temperature), 2) AS avg_temperature,
                ROUND(MIN(temperature), 2) AS min_temperature,
                ROUND(MAX(temperature), 2) AS max_temperature,
                ROUND(AVG(humidity), 2) AS avg_humidity
            FROM sensor_readings
            WHERE {where_sensor}
            """,
            params_sensor,
        ).fetchone()

        daily_rows = conn.execute(
            f"""
            SELECT
                DATE(recorded_at) AS day,
                COUNT(*) AS readings,
                ROUND(AVG(moisture), 2) AS avg_moisture,
                ROUND(AVG(temperature), 2) AS avg_temperature,
                ROUND(AVG(humidity), 2) AS avg_humidity,
                SUM(CASE WHEN pump_state = 1 THEN 1 ELSE 0 END) AS pump_on_samples
            FROM sensor_readings
            WHERE {where_sensor}
            GROUP BY DATE(recorded_at)
            ORDER BY day ASC
            """,
            params_sensor,
        ).fetchall()

        where_pump = "created_at >= datetime('now', ?)"
        params_pump = [modifier]
        if device_id:
            where_pump += " AND device_id = ?"
            params_pump.append(device_id)

        pump_stats = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total_events,
                SUM(CASE WHEN action = 'ON' THEN 1 ELSE 0 END) AS pump_on_events,
                SUM(CASE WHEN ack_status = 'acked' THEN 1 ELSE 0 END) AS acked_events,
                COALESCE(SUM(duration_sec), 0) AS total_duration_sec
            FROM pump_events
            WHERE {where_pump}
            """,
            params_pump,
        ).fetchone()

        recent_pump_events = conn.execute(
            f"""
            SELECT id, device_id, action, trigger_source, moisture_pct, threshold_pct, duration_sec, ack_status, created_at
            FROM pump_events
            WHERE {where_pump}
            ORDER BY id DESC
            LIMIT 20
            """,
            params_pump,
        ).fetchall()

        scan_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_scans,
                SUM(CASE WHEN is_plant = 1 THEN 1 ELSE 0 END) AS crop_scans,
                SUM(CASE WHEN is_plant = 0 THEN 1 ELSE 0 END) AS non_crop_scans
            FROM disease_scans
            WHERE created_at >= datetime('now', ?)
            """,
            (modifier,),
        ).fetchone()

        top_diseases = conn.execute(
            """
            SELECT disease, COUNT(*) AS count
            FROM disease_scans
            WHERE created_at >= datetime('now', ?) AND is_plant = 1
            GROUP BY disease
            ORDER BY count DESC
            LIMIT 5
            """,
            (modifier,),
        ).fetchall()

    return jsonify({
        "status": "ok",
        "window_days": days,
        "device_id": device_id or "all",
        "sensor_kpis": dict(kpi_row),
        "daily_series": [dict(r) for r in daily_rows],
        "pump_summary": dict(pump_stats),
        "recent_pump_events": [dict(r) for r in recent_pump_events],
        "disease_summary": {
            **dict(scan_stats),
            "top_conditions": [dict(r) for r in top_diseases],
        },
    })


@analytics_bp.route("/export.csv", methods=["GET"])
def export_analytics_csv():
    device_id = (request.args.get("device_id") or "").strip()
    try:
        days = min(90, max(1, int(request.args.get("days", 30))))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "days must be an integer"}), 400

    modifier = f"-{days} days"
    where = "recorded_at >= datetime('now', ?)"
    params = [modifier]
    if device_id:
        where += " AND device_id = ?"
        params.append(device_id)

    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT id, device_id, moisture, temperature, humidity, soil_ec, battery, pump_state, recorded_at
            FROM sensor_readings
            WHERE {where}
            ORDER BY id DESC
            LIMIT 5000
            """,
            params,
        ).fetchall()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "device_id", "moisture_pct", "temperature_c", "humidity_pct", "soil_ec", "battery_pct", "pump_state", "recorded_at"])
    for r in rows:
        writer.writerow([r["id"], r["device_id"], r["moisture"], r["temperature"], r["humidity"], r["soil_ec"], r["battery"], r["pump_state"], r["recorded_at"]])

    filename = f"smartagri_telemetry_{device_id or 'all'}_{days}d.csv"
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
