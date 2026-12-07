"""Integration & unit tests for Firebase RS256 auth, relational DB, relay commands, weather, analytics, local ML, and real CSV FL clients."""

import base64
import datetime
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from PIL import Image

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

_UPGRADE_DB_DIR = tempfile.TemporaryDirectory()
os.environ.setdefault("SMART_AGRI_DB", os.path.join(_UPGRADE_DB_DIR.name, "test_smart_agri.db"))
os.environ.setdefault("SMART_AGRI_API_KEY", "test-secret-key")

from backend.app import app  # noqa: E402
from backend.ml.leaf_classifier import classify_leaf_image_locally  # noqa: E402
from federated.fl_server import FLServer, create_app  # noqa: E402
from federated.real_dataset import load_farm_csv  # noqa: E402


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _png_bytes(rgb_tuple) -> bytes:
    img = Image.new("RGB", (128, 128), rgb_tuple)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestPlatformUpgrades(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        cls.api_headers = {"X-API-Key": os.environ.get("SMART_AGRI_API_KEY", "test-secret-key")}

    def test_01_firebase_rs256_jwt_auth_and_users_table(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "firebase-test")])
        now_dt = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now_dt - datetime.timedelta(minutes=5))
            .not_valid_after(now_dt + datetime.timedelta(hours=1))
            .sign(key, hashes.SHA256())
        )
        pem = cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")

        header = _b64url(json.dumps({"alg": "RS256", "kid": "test-kid"}).encode("utf-8"))
        now_ts = int(now_dt.timestamp())
        payload = _b64url(json.dumps({
            "aud": "smart-agri-a0b4b",
            "iss": "https://securetoken.google.com/smart-agri-a0b4b",
            "sub": "firebase-user-uid-99",
            "email": "farmer@example.com",
            "name": "Raushan Farmer",
            "iat": now_ts - 10,
            "exp": now_ts + 3600,
        }).encode("utf-8"))
        sig = _b64url(key.sign(f"{header}.{payload}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256()))
        good_jwt = f"{header}.{payload}.{sig}"

        with patch("backend.auth._fetch_firebase_certs", return_value={"test-kid": pem}):
            r_ok = self.client.post(
                "/api/devices",
                json={"id": "DEV-FB-01", "name": "Firebase Node"},
                headers={"Authorization": f"Bearer {good_jwt}"},
            )
            self.assertEqual(r_ok.status_code, 201)

            # Wrong audience must be rejected with 401
            bad_payload = _b64url(json.dumps({
                "aud": "wrong-project",
                "iss": "https://securetoken.google.com/smart-agri-a0b4b",
                "sub": "firebase-user-uid-99",
                "iat": now_ts - 10,
                "exp": now_ts + 3600,
            }).encode("utf-8"))
            bad_sig = _b64url(key.sign(f"{header}.{bad_payload}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256()))
            r_bad = self.client.post(
                "/api/devices",
                json={"name": "Bad Aud"},
                headers={"Authorization": f"Bearer {header}.{bad_payload}.{bad_sig}"},
            )
            self.assertEqual(r_bad.status_code, 401)

    def test_02_pump_command_ack_and_analytics_csv(self):
        # Ensure device exists with moisture_threshold=35 and pump off
        self.client.post(
            "/api/devices",
            json={"id": "DEV-RELAY-1", "name": "Relay Node", "moisture": 42.0, "moistureThreshold": 35.0, "pumpState": False},
            headers=self.api_headers,
        )
        # Ingest dry reading -> auto triggers pump ON and creates pending pump_event
        ing = self.client.post(
            "/api/sensors/ingest",
            json={"device_id": "DEV-RELAY-1", "moisture": 22.0, "temperature": 25.0, "humidity": 55.0, "soil_ec": 1.3, "battery": 91},
            headers=self.api_headers,
        )
        self.assertEqual(ing.status_code, 201)
        ing_json = ing.get_json()
        self.assertTrue(ing_json["pumpState"])
        event_id = ing_json["pendingEventId"]
        self.assertIsNotNone(event_id)

        # ESP32 polls /pump-command and acknowledges /pump-ack
        cmd = self.client.get("/api/devices/DEV-RELAY-1/pump-command", headers=self.api_headers)
        self.assertEqual(cmd.status_code, 200)
        self.assertTrue(cmd.get_json()["pumpState"])

        ack = self.client.post(
            "/api/devices/DEV-RELAY-1/pump-ack",
            json={"event_id": event_id, "pumpState": True, "duration_sec": 45},
            headers=self.api_headers,
        )
        self.assertEqual(ack.status_code, 200)
        self.assertEqual(ack.get_json()["ack_status"], "acked")

        # Historical SQL analytics & CSV export reflect the stored telemetry and acked event
        ana = self.client.get("/api/analytics/summary?device_id=DEV-RELAY-1&days=7")
        self.assertEqual(ana.status_code, 200)
        ana_json = ana.get_json()
        self.assertGreaterEqual(ana_json["sensor_kpis"]["reading_count"], 1)
        self.assertGreaterEqual(ana_json["pump_summary"]["acked_events"], 1)

        csv_res = self.client.get("/api/analytics/export.csv?device_id=DEV-RELAY-1&days=7")
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("DEV-RELAY-1", csv_res.get_data(as_text=True))

    def test_03_weather_api_open_meteo_mock(self):
        class _FakeWeatherResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        fake_om = {
            "current": {
                "temperature_2m": 29.4,
                "relative_humidity_2m": 62,
                "precipitation": 0.0,
                "weather_code": 1,
                "wind_speed_10m": 8.2,
                "shortwave_radiation": 420.0,
            },
            "daily": {
                "time": ["2026-12-08", "2026-12-09"],
                "weather_code": [1, 63],
                "temperature_2m_max": [31.0, 27.0],
                "temperature_2m_min": [18.0, 17.0],
                "precipitation_sum": [0.2, 12.5],
                "precipitation_probability_max": [15, 85],
                "et0_fao_evapotranspiration": [4.3, 3.1],
            },
        }
        with patch("backend.routes.weather._fetch_open_meteo", return_value=fake_om):
            res = self.client.get("/api/weather?lat=19.07&lon=72.87")
            self.assertEqual(res.status_code, 200)
            w = res.get_json()["weather"]
            self.assertEqual(w["agronomy"]["forecast_rain_mm"], 0.2)
            self.assertEqual(w["agronomy"]["et0_mm"], 4.3)
            self.assertEqual(len(w["forecast"]), 2)

    def test_04_local_ml_leaf_vs_skin_and_object_guard(self):
        # Skin/face hue -> must reject as non-crop human_face
        skin_res = classify_leaf_image_locally(_png_bytes((212, 152, 118)))
        self.assertFalse(skin_res["is_plant_or_leaf"])
        self.assertEqual(skin_res["category"], "human_face")

        # Blue screen/object -> must reject as non-crop
        blue_res = classify_leaf_image_locally(_png_bytes((40, 90, 210)))
        self.assertFalse(blue_res["is_plant_or_leaf"])

        # Healthy green foliage -> must detect as plant
        green_res = classify_leaf_image_locally(_png_bytes((46, 150, 52)))
        self.assertTrue(green_res["is_plant_or_leaf"])
        self.assertIn("Healthy", green_res["disease"])

    def test_05_real_csv_dataset_and_fl_server_token_auth(self):
        with tempfile.TemporaryDirectory() as td:
            csv_path = os.path.join(td, "real_farm.csv")
            with open(csv_path, "w", encoding="utf-8") as f:
                f.write("soil_moisture,air_temp,humidity,forecast_rain,et0,nitrogen_index,irrigation_label\n")
                for i in range(25):
                    lbl = "Heavy" if i % 3 == 0 else ("Light" if i % 3 == 1 else "None")
                    f.write(f"{0.15 + (i % 5) * 0.05:.2f},26.5,58.0,1.0,4.5,45,{lbl}\n")

            farm = load_farm_csv(csv_path, farm_id=7, soil_type="Alluvial")
            self.assertEqual(farm.farm_id, 7)
            self.assertEqual(farm.X_train.shape[1], 10)
            self.assertGreaterEqual(len(farm.y_train), 15)
            self.assertGreaterEqual(len(farm.y_test), 2)

            srv = FLServer(num_clients=2, rounds=1, model_dir=td)
            fl_app = create_app(srv, client_token="farm-secret-token")
            fl_c = fl_app.test_client()
            self.assertEqual(fl_c.get("/global").status_code, 401)
            self.assertEqual(fl_c.get("/global", headers={"X-FL-Token": "farm-secret-token"}).status_code, 200)

    def test_06_offline_weather_503_cnn_status_and_prepare_dataset(self):
        import urllib.error
        from ml.prepare_dataset import find_class_root

        # 1. /api/disease/ai-status reports local_cnn status fields
        st = self.client.get("/api/disease/ai-status")
        self.assertEqual(st.status_code, 200)
        st_json = st.get_json()
        self.assertIn("local_cnn", st_json)
        self.assertIn("torch_installed", st_json["local_cnn"])
        self.assertIn("model_file_present", st_json["local_cnn"])
        self.assertIn("loaded", st_json["local_cnn"])

        # 2. Offline weather (no cached coords + network error) returns 503 with offline=True
        with patch("backend.routes.weather._fetch_open_meteo", side_effect=urllib.error.URLError("offline")):
            r_off = self.client.get("/api/weather?lat=12.34&lon=56.78")
            self.assertEqual(r_off.status_code, 503)
            body_off = r_off.get_json()
            self.assertTrue(body_off.get("offline"))
            self.assertIn("unreachable", body_off.get("message", "").lower())

        # 3. ml/prepare_dataset splits nested class folders cleanly into train/ and val/
        with tempfile.TemporaryDirectory() as td:
            nested = os.path.join(td, "raw", "PlantVillage")
            for cls_name in ("Tomato___healthy", "Tomato___Late_blight"):
                os.makedirs(os.path.join(nested, cls_name), exist_ok=True)
                for idx in range(5):
                    with open(os.path.join(nested, cls_name, f"img_{idx}.png"), "wb") as f:
                        f.write(_png_bytes((40, 150, 50)))
            self.assertEqual(os.path.normpath(find_class_root(os.path.join(td, "raw"))), os.path.normpath(nested))

            dst = os.path.join(td, "split")
            import subprocess
            proc = subprocess.run(
                [sys.executable, "-m", "ml.prepare_dataset", "--src", os.path.join(td, "raw"), "--dst", dst, "--val-split", "0.2"],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(len(os.listdir(os.path.join(dst, "train", "Tomato___healthy"))), 4)
            self.assertEqual(len(os.listdir(os.path.join(dst, "val", "Tomato___healthy"))), 1)


if __name__ == "__main__":
    unittest.main()
