import os
import sqlite3
from contextlib import contextmanager

from backend.config import DATABASE_PATH

DEFAULT_DEVICES = [
    {
        "id": "DEV-ESP32-01",
        "name": "[DEMO] Greenhouse Alpha - Soil Probe",
        "type": "Soil & Climate Multi-Probe",
        "protocol": "HTTP REST (MQTT optional/demo)",
        "zone": "Zone A (North Greenhouse)",
        "mac": "24:6F:28:B4:72:A0",
        "status": "online",
        "moisture": 32.4,
        "temp": 24.2,
        "humidity": 65.0,
        "npk_n": 42,
        "npk_p": 28,
        "npk_k": 35,
        "pump_state": 0,
        "auto_irrigate": 1,
        "moisture_threshold": 30.0,
        "battery": 92,
        "last_seen": "Demo seed",
    },
    {
        "id": "DEV-RPI-02",
        "name": "[DEMO] Open Field - Potato Plot Node",
        "type": "Edge Computing & Vision Gateway",
        "protocol": "HTTP REST (4G-LTE / LoRaWAN demo)",
        "zone": "Zone B (South Field)",
        "mac": "DC:A6:32:18:99:E4",
        "status": "online",
        "moisture": 26.8,
        "temp": 28.5,
        "humidity": 52.0,
        "npk_n": 35,
        "npk_p": 20,
        "npk_k": 30,
        "pump_state": 1,
        "auto_irrigate": 1,
        "moisture_threshold": 30.0,
        "battery": 88,
        "last_seen": "Demo seed",
    },
]


def get_connection():
    """Create a configured SQLite connection with Row mapping and foreign keys enforced."""
    db_dir = os.path.dirname(os.path.abspath(DATABASE_PATH))
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def get_db():
    """Context manager that commits on success and closes the SQLite connection."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_column(conn, table: str, column: str, definition: str):
    """Idempotently add a column to an existing SQLite table during upgrades."""
    existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def upsert_user(uid: str, email: str = "", display_name: str = ""):
    """Record or update an authenticated user profile in the users table."""
    if not uid:
        return
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO users (uid, email, display_name)
            VALUES (?, ?, ?)
            ON CONFLICT(uid) DO UPDATE SET
                email = COALESCE(NULLIF(excluded.email, ''), users.email),
                display_name = COALESCE(NULLIF(excluded.display_name, ''), users.display_name)
            """,
            (uid, email or "", display_name or ""),
        )


def row_to_device_dict(row):
    """Convert a SQLite devices row to the JSON shape used by the frontend."""
    keys = row.keys()
    return {
        "id": row["id"],
        "name": row["name"],
        "type": row["type"],
        "protocol": row["protocol"],
        "zone": row["zone"],
        "mac": row["mac"],
        "status": row["status"],
        "moisture": row["moisture"],
        "temp": row["temp"],
        "humidity": row["humidity"],
        "soilEc": row["soil_ec"] if "soil_ec" in keys else 1.1,
        "npk": {
            "n": row["npk_n"],
            "p": row["npk_p"],
            "k": row["npk_k"],
        },
        "pumpState": bool(row["pump_state"]),
        "autoIrrigate": bool(row["auto_irrigate"]),
        "moistureThreshold": row["moisture_threshold"],
        "battery": row["battery"],
        "farmId": row["farm_id"] if "farm_id" in keys else None,
        "userUid": row["user_uid"] if "user_uid" in keys else None,
        "firmwareVersion": row["firmware_version"] if "firmware_version" in keys else "1.0.0",
        "lastSeen": row["last_seen"],
    }


def init_db():
    """Initialize relational SQLite schema, migrate legacy tables, and seed demo records if empty."""
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                uid TEXT PRIMARY KEY,
                email TEXT NOT NULL DEFAULT '',
                display_name TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT 'farmer',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS farms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_uid TEXT REFERENCES users(uid) ON DELETE SET NULL,
                name TEXT NOT NULL,
                location TEXT NOT NULL DEFAULT '',
                lat REAL,
                lon REAL,
                soil_type TEXT NOT NULL DEFAULT 'Loam',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY,
                user_uid TEXT REFERENCES users(uid) ON DELETE SET NULL,
                farm_id INTEGER REFERENCES farms(id) ON DELETE SET NULL,
                name TEXT NOT NULL,
                type TEXT NOT NULL DEFAULT 'Soil & Climate Multi-Probe',
                protocol TEXT NOT NULL DEFAULT 'WiFi / MQTT',
                zone TEXT NOT NULL DEFAULT 'Field Zone 1',
                mac TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'online',
                moisture REAL NOT NULL DEFAULT 32.0,
                temp REAL NOT NULL DEFAULT 25.0,
                humidity REAL NOT NULL DEFAULT 60.0,
                soil_ec REAL NOT NULL DEFAULT 1.1,
                npk_n INTEGER NOT NULL DEFAULT 40,
                npk_p INTEGER NOT NULL DEFAULT 25,
                npk_k INTEGER NOT NULL DEFAULT 30,
                pump_state INTEGER NOT NULL DEFAULT 0,
                auto_irrigate INTEGER NOT NULL DEFAULT 1,
                moisture_threshold REAL NOT NULL DEFAULT 30.0,
                battery INTEGER NOT NULL DEFAULT 100,
                firmware_version TEXT NOT NULL DEFAULT '1.0.0',
                last_seen TEXT NOT NULL DEFAULT 'Just now',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sensor_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                moisture REAL NOT NULL,
                temperature REAL NOT NULL,
                humidity REAL NOT NULL,
                soil_ec REAL NOT NULL DEFAULT 1.1,
                battery INTEGER NOT NULL DEFAULT 100,
                pump_state INTEGER NOT NULL DEFAULT 0,
                recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pump_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL,
                action TEXT NOT NULL,
                trigger_source TEXT NOT NULL DEFAULT 'manual',
                moisture_pct REAL,
                threshold_pct REAL,
                duration_sec INTEGER NOT NULL DEFAULT 0,
                ack_status TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                acked_at TIMESTAMP,
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS disease_scans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_uid TEXT REFERENCES users(uid) ON DELETE SET NULL,
                device_id TEXT REFERENCES devices(id) ON DELETE SET NULL,
                is_plant INTEGER NOT NULL DEFAULT 1,
                detected_subject TEXT NOT NULL DEFAULT '',
                crop TEXT NOT NULL,
                disease TEXT NOT NULL,
                pathogen TEXT NOT NULL DEFAULT '',
                severity TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0.0,
                source TEXT NOT NULL DEFAULT 'Web Upload',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS weather_cache (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cache_key TEXT UNIQUE NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                payload_json TEXT NOT NULL,
                fetched_at INTEGER NOT NULL
            )
            """
        )

        # Migrate pre-existing tables cleanly if upgrading an older smart_agri.db
        _ensure_column(conn, "devices", "user_uid", "TEXT REFERENCES users(uid) ON DELETE SET NULL")
        _ensure_column(conn, "devices", "farm_id", "INTEGER REFERENCES farms(id) ON DELETE SET NULL")
        _ensure_column(conn, "devices", "soil_ec", "REAL NOT NULL DEFAULT 1.1")
        _ensure_column(conn, "devices", "firmware_version", "TEXT NOT NULL DEFAULT '1.0.0'")
        _ensure_column(conn, "sensor_readings", "soil_ec", "REAL NOT NULL DEFAULT 1.1")
        _ensure_column(conn, "sensor_readings", "battery", "INTEGER NOT NULL DEFAULT 100")
        _ensure_column(conn, "disease_scans", "user_uid", "TEXT REFERENCES users(uid) ON DELETE SET NULL")
        _ensure_column(conn, "disease_scans", "device_id", "TEXT REFERENCES devices(id) ON DELETE SET NULL")
        _ensure_column(conn, "disease_scans", "is_plant", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "disease_scans", "detected_subject", "TEXT NOT NULL DEFAULT ''")

        # Indexes for historical analytics & device queries
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sensor_readings_dev_time ON sensor_readings(device_id, recorded_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pump_events_dev_time ON pump_events(device_id, created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_disease_scans_time ON disease_scans(created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_devices_user ON devices(user_uid)")

        farm_count = conn.execute("SELECT COUNT(*) FROM farms").fetchone()[0]
        if farm_count == 0:
            conn.execute(
                "INSERT INTO farms (name, location, lat, lon, soil_type) VALUES (?, ?, ?, ?, ?)",
                ("[DEMO] Research Farm Plot", "Demo Zone", 28.6139, 77.2090, "Loam"),
            )
        demo_farm_id = conn.execute("SELECT id FROM farms ORDER BY id ASC LIMIT 1").fetchone()[0]

        count = conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
        if count == 0:
            for dev in DEFAULT_DEVICES:
                row = {**dev, "farm_id": demo_farm_id}
                conn.execute(
                    """
                    INSERT INTO devices (
                        id, farm_id, name, type, protocol, zone, mac, status,
                        moisture, temp, humidity, npk_n, npk_p, npk_k,
                        pump_state, auto_irrigate, moisture_threshold, battery, last_seen
                    ) VALUES (
                        :id, :farm_id, :name, :type, :protocol, :zone, :mac, :status,
                        :moisture, :temp, :humidity, :npk_n, :npk_p, :npk_k,
                        :pump_state, :auto_irrigate, :moisture_threshold, :battery, :last_seen
                    )
                    """,
                    row,
                )
