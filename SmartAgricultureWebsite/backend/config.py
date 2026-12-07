import os
import tempfile
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)

_is_vercel = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))
_default_db_dir = tempfile.gettempdir() if (_is_vercel or not os.access(BASE_DIR, os.W_OK)) else BASE_DIR
DATABASE_PATH = os.environ.get(
    "SMART_AGRI_DB",
    os.path.join(_default_db_dir, "smart_agri.db"),
)

FLASK_HOST = os.environ.get("FLASK_HOST", "127.0.0.1")
FLASK_PORT = int(os.environ.get("FLASK_PORT", "5000"))
FLASK_DEBUG = os.environ.get("FLASK_DEBUG", "false").lower() in ("1", "true", "yes")

API_KEY = os.environ.get("SMART_AGRI_API_KEY", "smartagri-dev-key-change-me")

_origin_defaults = [f"http://127.0.0.1:{FLASK_PORT}", f"http://localhost:{FLASK_PORT}"]
_vercel_url = os.environ.get("VERCEL_URL", "").strip()
if _vercel_url:
    _origin_defaults.append(f"https://{_vercel_url}")
if _is_vercel:
    _origin_defaults.append("*")
_default_origins = ",".join(_origin_defaults)
CORS_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CORS_ORIGINS", _default_origins).split(",")
    if origin.strip()
]

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

FIREBASE_PROJECT_ID = os.environ.get("FIREBASE_PROJECT_ID", "smart-agri-a0b4b").strip()
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

DEFAULT_WEATHER_LAT = float(os.environ.get("DEFAULT_WEATHER_LAT", "28.6139"))
DEFAULT_WEATHER_LON = float(os.environ.get("DEFAULT_WEATHER_LON", "77.2090"))
