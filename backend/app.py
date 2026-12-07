import os
import sys

# Ensure project root is on sys.path when executed directly (e.g. `py -3.13 -m backend.app`)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from flask import Flask, abort, jsonify, send_from_directory
from flask_cors import CORS

from backend.config import API_KEY, CORS_ORIGINS, FLASK_DEBUG, FLASK_HOST, FLASK_PORT
from backend.database import get_db, init_db
from backend.routes.analytics import analytics_bp
from backend.routes.devices import devices_bp
from backend.routes.disease import disease_bp
from backend.routes.federated import federated_bp, get_federated_results
from backend.routes.scanner import scanner_bp
from backend.routes.sensors import sensors_bp
from backend.routes.weather import weather_bp

ALLOWED_HTML_PAGES = {
    "index.html",
    "dashboard.html",
    "login.html",
    "disease-detection.html",
    "device-manager.html",
    "telemetry.html",
    "federated-learning.html",
    "scanner-mobile.html",
}

FIGURES_DIR = os.path.join(PROJECT_ROOT, "federated", "figures")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 30 * 1024 * 1024
app.config["SMART_AGRI_API_KEY"] = API_KEY

CORS(
    app,
    resources={
        r"/api/*": {
            "origins": CORS_ORIGINS,
            "allow_headers": ["Content-Type", "Authorization", "X-API-Key", "X-Gemini-Key"],
        }
    },
)

init_db()


@app.after_request
def add_security_cache_headers(response):
    if response.mimetype == "text/html":
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


app.register_blueprint(devices_bp, url_prefix="/api/devices")
app.register_blueprint(sensors_bp, url_prefix="/api/sensors")
app.register_blueprint(disease_bp, url_prefix="/api/disease")
app.register_blueprint(federated_bp, url_prefix="/api/federated")
app.register_blueprint(weather_bp, url_prefix="/api/weather")
app.register_blueprint(analytics_bp, url_prefix="/api/analytics")
app.register_blueprint(scanner_bp, url_prefix="/api")


@app.route("/api/results", methods=["GET"])
def results_alias():
    return get_federated_results()


@app.route("/api/status", methods=["GET"])
def status():
    with get_db() as conn:
        conn.execute("SELECT 1").fetchone()
    return jsonify({
        "backend": "Online",
        "database": "Connected",
        "authRequired": True,
    })


@app.route("/")
def serve_index():
    return send_from_directory(PROJECT_ROOT, "index.html")


@app.route("/<page>")
def serve_html_page(page):
    if page in ALLOWED_HTML_PAGES:
        return send_from_directory(PROJECT_ROOT, page)
    abort(404)


@app.route("/css/<path:filename>")
def serve_css(filename):
    return send_from_directory(os.path.join(PROJECT_ROOT, "css"), filename)


@app.route("/js/<path:filename>")
def serve_js(filename):
    return send_from_directory(os.path.join(PROJECT_ROOT, "js"), filename)


@app.route("/assets/<path:filename>")
def serve_assets(filename):
    return send_from_directory(os.path.join(PROJECT_ROOT, "assets"), filename)


@app.route("/federated/results.json")
def serve_federated_results_file():
    return send_from_directory(os.path.join(PROJECT_ROOT, "federated"), "results.json")


@app.route("/federated/figures/<path:filename>")
@app.route("/api/figures/<path:filename>")
def serve_figures(filename):
    if not os.path.isdir(FIGURES_DIR):
        abort(404)
    return send_from_directory(FIGURES_DIR, filename)


@app.route("/favicon.ico")
def favicon():
    return ("", 204)


if __name__ == "__main__":
    print("=" * 64)
    print("  SmartAgri Unified Flask Server")
    print(f"  Dashboard:   http://{FLASK_HOST}:{FLASK_PORT}/index.html")
    print(f"  API Status:  http://{FLASK_HOST}:{FLASK_PORT}/api/status")
    print(f"  Debug mode:  {FLASK_DEBUG}")
    print("=" * 64)
    app.run(debug=FLASK_DEBUG, host=FLASK_HOST, port=FLASK_PORT)