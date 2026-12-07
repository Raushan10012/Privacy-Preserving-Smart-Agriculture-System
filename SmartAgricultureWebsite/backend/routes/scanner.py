"""Mobile camera QR bridge and local network discovery endpoints (consolidated from legacy server.py)."""

import socket
import threading

from flask import Blueprint, jsonify, request

from backend.auth import require_api_key
from backend.config import FLASK_PORT

scanner_bp = Blueprint("scanner", __name__)

_session_lock = threading.Lock()
_sessions_state = {}
_sessions_photos = {}


def get_local_ip() -> str:
    """Return the active LAN IPv4 address for this PC, falling back to localhost."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    finally:
        sock.close()

    try:
        hostname_ip = socket.gethostbyname(socket.gethostname())
        if hostname_ip and not hostname_ip.startswith("127."):
            return hostname_ip
    except Exception:
        pass

    return "127.0.0.1"


@scanner_bp.route("/network-info", methods=["GET"])
def network_info():
    local_ip = get_local_ip()
    host_header = request.host or f"127.0.0.1:{FLASK_PORT}"
    port = FLASK_PORT
    if ":" in host_header:
        try:
            port = int(host_header.rsplit(":", 1)[1])
        except ValueError:
            port = FLASK_PORT
    return jsonify({
        "status": "ok",
        "ip": local_ip,
        "port": port,
        "baseUrl": f"http://{local_ip}:{port}",
    })


@scanner_bp.route("/poll-session", methods=["GET"])
def poll_session():
    session_id = request.args.get("session", "").strip()
    if not session_id:
        return jsonify({"status": "error", "message": "session parameter is required"}), 400

    with _session_lock:
        state = dict(_sessions_state.get(session_id, {"connected": False, "permission": False}))
        photo_data = _sessions_photos.pop(session_id, None)

    return jsonify({
        "status": "ok",
        "session": session_id,
        "connected": state.get("connected", False),
        "permission": state.get("permission", False),
        "photo": photo_data,
    })


@scanner_bp.route("/upload-photo", methods=["POST"])
@require_api_key
def upload_photo():
    payload = request.get_json(silent=True) or {}
    session_id = str(payload.get("session", "")).strip()
    data_url = str(payload.get("dataUrl", ""))
    source = str(payload.get("source", "Connected Smartphone"))

    if not session_id or not data_url:
        return jsonify({"status": "error", "message": "session and dataUrl are required"}), 400

    with _session_lock:
        _sessions_photos[session_id] = {"dataUrl": data_url, "source": source}
        _sessions_state[session_id] = {"connected": True, "permission": True}

    return jsonify({"status": "success"})


@scanner_bp.route("/notify-status", methods=["POST"])
@require_api_key
def notify_status():
    payload = request.get_json(silent=True) or {}
    session_id = str(payload.get("session", "")).strip()
    event_type = str(payload.get("type", "")).strip()

    if not session_id:
        return jsonify({"status": "error", "message": "session is required"}), 400

    with _session_lock:
        curr = _sessions_state.setdefault(session_id, {"connected": False, "permission": False})
        if event_type == "DEVICE_CONNECTED":
            curr["connected"] = True
        elif event_type == "PERMISSION_GRANTED":
            curr["connected"] = True
            curr["permission"] = True

    return jsonify({"status": "success"})
