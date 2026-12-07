"""Authentication helpers: Firebase RS256 ID Token verification + IoT X-API-Key auth."""

import base64
import hmac
import json
import os
import re
import time
import urllib.error
import urllib.request
from functools import wraps

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from flask import current_app, g, jsonify, request

from backend.config import API_KEY, FIREBASE_PROJECT_ID
from backend.database import upsert_user

GOOGLE_CERTS_URL = (
    "https://www.googleapis.com/robot/v1/metadata/x509/"
    "securetoken@system.gserviceaccount.com"
)
_CERT_CACHE = {"certs": {}, "expires_at": 0.0}


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _fetch_firebase_certs(force_refresh: bool = False) -> dict:
    now = time.time()
    if not force_refresh and _CERT_CACHE["certs"] and now < _CERT_CACHE["expires_at"]:
        return _CERT_CACHE["certs"]

    req = urllib.request.Request(GOOGLE_CERTS_URL, method="GET")
    with urllib.request.urlopen(req, timeout=8) as resp:
        raw = resp.read().decode("utf-8")
        certs = json.loads(raw)
        cc = resp.headers.get("Cache-Control", "")
        match = re.search(r"max-age=(\d+)", cc)
        ttl = int(match.group(1)) if match else 3600

    _CERT_CACHE["certs"] = certs
    _CERT_CACHE["expires_at"] = now + max(60, ttl)
    return certs


def verify_firebase_id_token(token: str, project_id: str | None = None) -> dict:
    """Verify a Firebase Auth ID token using Google's public RS256 X.509 certificates."""
    parts = (token or "").split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT")

    header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
    payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    signature = _b64url_decode(parts[2])

    if header.get("alg") != "RS256":
        raise ValueError("Unsupported JWT algorithm")
    kid = header.get("kid")
    if not kid:
        raise ValueError("Missing key id")

    certs = _fetch_firebase_certs(force_refresh=False)
    pem = certs.get(kid)
    if not pem:
        certs = _fetch_firebase_certs(force_refresh=True)
        pem = certs.get(kid)
    if not pem:
        raise ValueError("Unknown signing certificate")

    cert = x509.load_pem_x509_certificate(pem.encode("utf-8"))
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    try:
        cert.public_key().verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise ValueError("Invalid token signature") from exc

    pid = (project_id or os.environ.get("FIREBASE_PROJECT_ID") or FIREBASE_PROJECT_ID).strip()
    now = time.time()
    exp = float(payload.get("exp", 0))
    iat = float(payload.get("iat", 0))
    sub = str(payload.get("sub") or "").strip()

    if payload.get("aud") != pid:
        raise ValueError("Token audience mismatch")
    if payload.get("iss") != f"https://securetoken.google.com/{pid}":
        raise ValueError("Token issuer mismatch")
    if not sub:
        raise ValueError("Token missing subject")
    if exp <= now:
        raise ValueError("Token expired")
    if iat > now + 300:
        raise ValueError("Token issued in the future")

    return {
        "uid": sub,
        "email": str(payload.get("email") or ""),
        "name": str(payload.get("name") or ""),
        "email_verified": bool(payload.get("email_verified", False)),
        "auth_type": "firebase",
    }


def _extract_credentials():
    header_key = request.headers.get("X-API-Key", "").strip()
    auth_header = request.headers.get("Authorization", "").strip()
    bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
    return header_key, bearer


def get_optional_auth_user():
    """Return authenticated user metadata if valid Firebase Bearer or X-API-Key was supplied, else None."""
    expected = current_app.config.get("SMART_AGRI_API_KEY") or API_KEY
    header_key, bearer = _extract_credentials()

    candidate_key = header_key or (bearer if bearer and bearer.count(".") != 2 else "")
    if expected and candidate_key and hmac.compare_digest(candidate_key, expected):
        return {"uid": "api-key-client", "email": "", "name": "IoT / API Key Client", "auth_type": "api_key"}

    if bearer and bearer.count(".") == 2:
        user = verify_firebase_id_token(bearer)
        upsert_user(user["uid"], user.get("email", ""), user.get("name", ""))
        return user

    return None


def require_api_key(fn):
    """Require either a valid Firebase RS256 Bearer token or a valid X-API-Key header."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            user = get_optional_auth_user()
        except (ValueError, urllib.error.URLError, TimeoutError, KeyError) as exc:
            return jsonify({
                "status": "error",
                "message": f"Unauthorized: invalid Bearer token ({exc})",
            }), 401

        if not user:
            return jsonify({
                "status": "error",
                "message": "Unauthorized: valid Firebase Bearer token or X-API-Key required.",
            }), 401

        g.auth_user = user
        return fn(*args, **kwargs)

    return wrapper
