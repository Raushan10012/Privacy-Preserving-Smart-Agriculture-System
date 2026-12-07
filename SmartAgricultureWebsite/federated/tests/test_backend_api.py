"""Integration tests for the consolidated Flask backend, auth, and strict sensor validation."""

import os
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

_TEST_DB_DIR = tempfile.TemporaryDirectory()
os.environ["SMART_AGRI_DB"] = os.path.join(_TEST_DB_DIR.name, "test_smart_agri.db")
os.environ["SMART_AGRI_API_KEY"] = "test-secret-key"

from backend.app import app  # noqa: E402


class TestBackendAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = app.test_client()
        cls.headers = {"X-API-Key": "test-secret-key"}

    def test_01_static_and_status_routes(self):
        with self.client.get("/") as r_root:
            self.assertEqual(r_root.status_code, 200)
            self.assertIn("no-store", r_root.headers.get("Cache-Control", ""))
        with self.client.get("/dashboard.html") as r_dash:
            self.assertEqual(r_dash.status_code, 200)
            self.assertIn("no-store", r_dash.headers.get("Cache-Control", ""))
        with self.client.get("/login.html") as r_login:
            self.assertEqual(r_login.status_code, 200)
        with self.client.get("/federated-learning.html") as r_fl:
            self.assertEqual(r_fl.status_code, 200)
        # Sensitive internal files must never be served statically
        self.assertEqual(self.client.get("/.env").status_code, 404)
        self.assertEqual(self.client.get("/backend/config.py").status_code, 404)

        res = self.client.get("/api/status")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["database"], "Connected")

    def test_02_write_endpoints_require_api_key(self):
        unauth_calls = [
            ("post", "/api/devices", {"name": "Unauthorized Node"}),
            ("post", "/api/sensors/ingest", {"device_id": "DEV-ESP32-01", "moisture": 30, "temperature": 24, "humidity": 60}),
            ("post", "/api/disease/scan", {"disease": "Healthy"}),
            ("post", "/api/federated/predict", {"soil_moisture": 0.22}),
            ("post", "/api/notify-status", {"session": "S1", "type": "DEVICE_CONNECTED"}),
            ("post", "/api/upload-photo", {"session": "S1", "dataUrl": "data:image/png;base64,AA=="}),
        ]
        for method, url, body in unauth_calls:
            res = getattr(self.client, method)(url, json=body)
            self.assertEqual(res.status_code, 401, f"{method.upper()} {url} should require X-API-Key")

        bad_res = self.client.post(
            "/api/devices",
            json={"name": "Bad Key Node"},
            headers={"X-API-Key": "wrong-key"},
        )
        self.assertEqual(bad_res.status_code, 401)

    def test_03_sensor_ingestion_rejects_missing_or_invalid_fields(self):
        # Missing temperature & humidity must return 400 (no hardcoded defaults)
        r_missing = self.client.post(
            "/api/sensors/ingest",
            json={"device_id": "DEV-ESP32-01", "moisture": 35.0},
            headers=self.headers,
        )
        self.assertEqual(r_missing.status_code, 400)

        # Non-numeric moisture must return 400
        r_nan = self.client.post(
            "/api/sensors/ingest",
            json={"device_id": "DEV-ESP32-01", "moisture": "abc", "temperature": 24.0, "humidity": 60.0},
            headers=self.headers,
        )
        self.assertEqual(r_nan.status_code, 400)

        # Out-of-range humidity must return 400
        r_range = self.client.post(
            "/api/sensors/ingest",
            json={"device_id": "DEV-ESP32-01", "moisture": 35.0, "temperature": 24.0, "humidity": 150.0},
            headers=self.headers,
        )
        self.assertEqual(r_range.status_code, 400)

        # Valid payload succeeds with 201 and VWC conversion
        r_ok = self.client.post(
            "/api/sensors/ingest",
            json={"device_id": "DEV-ESP32-01", "moisture": 24.0, "temperature": 26.5, "humidity": 58.0},
            headers=self.headers,
        )
        self.assertEqual(r_ok.status_code, 201)
        payload = r_ok.get_json()
        self.assertAlmostEqual(payload["vwc_fraction"], 0.24, places=4)
        self.assertTrue(payload["pumpState"])

    def test_04_mobile_scanner_bridge_routes(self):
        net = self.client.get("/api/network-info")
        self.assertEqual(net.status_code, 200)
        self.assertIn("baseUrl", net.get_json())

        n_res = self.client.post(
            "/api/notify-status",
            json={"session": "AGRI-9999", "type": "DEVICE_CONNECTED"},
            headers=self.headers,
        )
        self.assertEqual(n_res.status_code, 200)

        u_res = self.client.post(
            "/api/upload-photo",
            json={"session": "AGRI-9999", "dataUrl": "data:image/png;base64,TEST", "source": "Phone"},
            headers=self.headers,
        )
        self.assertEqual(u_res.status_code, 200)

        poll = self.client.get("/api/poll-session?session=AGRI-9999").get_json()
        self.assertTrue(poll["connected"])
        self.assertTrue(poll["permission"])
        self.assertEqual(poll["photo"]["source"], "Phone")

    def test_05_disease_ai_validation_and_classification(self):
        import io
        import json as _json
        from unittest.mock import patch

        sample_img = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="

        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            st = self.client.get("/api/disease/ai-status")
            self.assertEqual(st.status_code, 200)
            self.assertFalse(st.get_json()["gemini_configured"])

            bad = self.client.post("/api/disease/analyze", json={"image": "not-base64!!!"})
            self.assertEqual(bad.status_code, 400)

            unconf = self.client.post("/api/disease/analyze", json={"image": sample_img})
            self.assertEqual(unconf.status_code, 200)
            self.assertEqual(unconf.get_json()["status"], "unconfigured")

        class _FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        # Non-crop (human face) response from Gemini should NOT produce crop disease results
        face_json = {
            "candidates": [{
                "content": {
                    "parts": [{
                        "text": _json.dumps({
                            "is_plant_or_leaf": False,
                            "category": "human_face",
                            "detected_subject": "Human face portrait",
                            "confidence": 97,
                            "crop": "Tomato",
                            "disease": "Should be normalized away",
                            "severity": "High (Level 5/5)",
                            "summary": "This photo shows a human face rather than a plant leaf.",
                            "prevention": "Upload a single leaf photo in natural daylight."
                        })
                    }]
                }
            }]
        }
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-gemini-key"}, clear=False), \
             patch("backend.routes.disease.urllib.request.urlopen", return_value=_FakeResp(_json.dumps(face_json).encode("utf-8"))):
            res_face = self.client.post("/api/disease/analyze", json={"image": sample_img})
            self.assertEqual(res_face.status_code, 200)
            body_face = res_face.get_json()
            self.assertEqual(body_face["status"], "ok")
            self.assertFalse(body_face["analysis"]["is_plant_or_leaf"])
            self.assertEqual(body_face["analysis"]["category"], "human_face")
            self.assertEqual(body_face["analysis"]["crop"], "Not a Crop / Plant")
            self.assertEqual(body_face["analysis"]["severity"], "Not Applicable")

        # Real crop leaf response from Gemini
        leaf_json = {
            "candidates": [{
                "content": {
                    "parts": [{
                        "text": _json.dumps({
                            "is_plant_or_leaf": True,
                            "category": "crop_leaf",
                            "detected_subject": "Tomato leaf with concentric brown spots",
                            "confidence": 93,
                            "crop": "Tomato (Solanum lycopersicum)",
                            "disease": "Early Blight",
                            "pathogen": "Alternaria solani",
                            "severity": "Moderate (Level 3/5)",
                            "summary": "Concentric brown target-spot lesions with yellow halo.",
                            "organic_care": "Prune affected lower leaves and apply copper/neem bio-spray.",
                            "agronomist_advice": "Confirm before applying synthetic fungicide.",
                            "prevention": "Mulch soil and avoid overhead irrigation."
                        })
                    }]
                }
            }]
        }
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake-gemini-key"}, clear=False), \
             patch("backend.routes.disease.urllib.request.urlopen", return_value=_FakeResp(_json.dumps(leaf_json).encode("utf-8"))):
            res_leaf = self.client.post("/api/disease/analyze", json={"image": sample_img})
            self.assertEqual(res_leaf.status_code, 200)
            body_leaf = res_leaf.get_json()
            self.assertTrue(body_leaf["analysis"]["is_plant_or_leaf"])
            self.assertEqual(body_leaf["analysis"]["crop"], "Tomato (Solanum lycopersicum)")
            self.assertEqual(body_leaf["analysis"]["disease"], "Early Blight")


if __name__ == "__main__":
    unittest.main()
