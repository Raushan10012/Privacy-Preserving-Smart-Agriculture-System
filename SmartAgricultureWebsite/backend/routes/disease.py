import base64
import binascii
import json
import os
import re
import urllib.error
import urllib.request

from flask import Blueprint, jsonify, request

from backend.auth import require_api_key
from backend.config import GEMINI_API_KEY, GEMINI_MODEL
from backend.database import get_db

disease_bp = Blueprint("disease", __name__)

ALLOWED_IMAGE_MIMES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/gif",
}
MAX_IMAGE_BYTES = 12 * 1024 * 1024
FALLBACK_GEMINI_MODELS = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-flash-latest",
    "gemini-flash-lite-latest",
    "gemini-3-flash-preview",
)

GEMINI_VISION_PROMPT = """You are an agricultural vision classifier and plant pathology assistant.
Inspect this image carefully in two strict steps:

STEP 1 — SUBJECT VALIDATION:
Determine whether the primary subject of this image is a real plant, crop, tree, vegetable, fruit, or leaf foliage (`is_plant_or_leaf: true`) OR something else (`is_plant_or_leaf: false`), such as a human face, person, hand, animal, household/electronic object, furniture, building, vehicle, text screenshot, abstract graphic, or blank frame.
Be very strict: NEVER pretend a human face, person, skin, or everyday object is a plant or crop leaf.

STEP 2 — OUTPUT VALID JSON ONLY (no markdown, no extra text) with this exact structure:
{
  "is_plant_or_leaf": boolean,
  "category": "crop_leaf" | "plant_foliage" | "human_face" | "person" | "animal" | "object" | "scene" | "text_or_screen" | "unclear",
  "detected_subject": "Short plain description of what is actually visible (e.g., 'Human face portrait', 'Ceramic coffee mug', 'Tomato leaf with dark spots', 'Healthy rice leaf')",
  "confidence": number between 0 and 100,
  "crop": "Crop/plant species name if is_plant_or_leaf is true; otherwise 'Not a Crop / Plant'",
  "disease": "Specific plant disease/pest/stress or 'Healthy Foliage' if is_plant_or_leaf is true; otherwise 'Non-Crop Image Detected (<what it actually is>)'",
  "pathogen": "Suspected pathogen/pest/abiotic cause if plant has a condition, 'None detected (healthy tissue)' if healthy plant, or 'N/A — Non-botanical subject' if not a plant",
  "severity": "One of: 'Healthy (Level 0)', 'Low (Level 1/5)', 'Moderate (Level 3/5)', 'High (Level 5/5)', or 'Not Applicable'",
  "summary": "2-3 sentences describing what is actually visible in the image. If non-crop, clearly state what object/person is shown and explain that leaf disease scanning was skipped.",
  "organic_care": "If plant: practical organic/cultural management steps. If non-crop: instructions to capture or upload a close-up leaf photo.",
  "agronomist_advice": "If plant: safe verification reminder and treatment caution. If non-crop: why no agricultural treatment applies.",
  "prevention": "If plant: preventive field care practices. If non-crop: photography tips (natural daylight, single leaf centered, plain background)."
}"""


def _resolve_gemini_key(payload=None) -> str:
    header_key = (request.headers.get("X-Gemini-Key") or "").strip()
    if header_key:
        return header_key
    if isinstance(payload, dict):
        body_key = str(payload.get("gemini_api_key") or "").strip()
        if body_key:
            return body_key
    if "GEMINI_API_KEY" in os.environ:
        return os.environ["GEMINI_API_KEY"].strip()
    return GEMINI_API_KEY


def _resolve_gemini_models() -> list:
    preferred = os.environ.get("GEMINI_MODEL", "").strip() or GEMINI_MODEL
    ordered = [preferred, *FALLBACK_GEMINI_MODELS]
    deduped = []
    for m in ordered:
        if m and m not in deduped:
            deduped.append(m)
    return deduped


def _parse_image_payload(raw_image: str, declared_mime: str = ""):
    if not isinstance(raw_image, str) or not raw_image.strip():
        raise ValueError("image is required")
    text = raw_image.strip()
    mime = (declared_mime or "").strip().lower()
    if text.startswith("data:"):
        header, _, b64_part = text.partition(",")
        if ";base64" not in header.lower() or not b64_part:
            raise ValueError("invalid data URL image encoding")
        mime = header[5:].split(";", 1)[0].strip().lower()
    else:
        b64_part = text
        if not mime:
            mime = "image/jpeg"

    if mime == "image/jpg":
        mime = "image/jpeg"
    if mime not in ALLOWED_IMAGE_MIMES:
        raise ValueError(f"unsupported image type: {mime or 'unknown'}")

    cleaned_b64 = re.sub(r"\s+", "", b64_part)
    try:
        decoded = base64.b64decode(cleaned_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("invalid base64 image data") from exc
    if not decoded:
        raise ValueError("image payload is empty")
    if len(decoded) > MAX_IMAGE_BYTES:
        raise ValueError("image exceeds 12 MB limit")
    return cleaned_b64, mime


def _extract_json_object(text: str) -> dict:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        obj = json.loads(match.group(0))
        if isinstance(obj, dict):
            return obj
    raise ValueError("Gemini response did not contain valid JSON")


def _normalize_ai_report(raw: dict, model_name: str) -> dict:
    is_plant = bool(raw.get("is_plant_or_leaf"))
    category = str(raw.get("category") or ("crop_leaf" if is_plant else "object")).strip()
    detected_subject = str(
        raw.get("detected_subject")
        or ("Plant foliage" if is_plant else "Non-crop object or person")
    ).strip()
    try:
        confidence = max(0.0, min(100.0, float(raw.get("confidence", 85.0))))
    except (TypeError, ValueError):
        confidence = 85.0

    if not is_plant:
        crop = "Not a Crop / Plant"
        disease = str(raw.get("disease") or f"Non-Crop Image Detected ({detected_subject})").strip()
        pathogen = str(raw.get("pathogen") or "N/A — Non-botanical subject").strip()
        severity = "Not Applicable"
    else:
        crop = str(raw.get("crop") or "Crop Foliage").strip()
        disease = str(raw.get("disease") or "Healthy Foliage").strip()
        pathogen = str(raw.get("pathogen") or "None detected").strip()
        severity = str(raw.get("severity") or "Moderate (Level 3/5)").strip()

    return {
        "is_plant_or_leaf": is_plant,
        "category": category,
        "detected_subject": detected_subject,
        "confidence": round(confidence, 1),
        "crop": crop,
        "disease": disease,
        "pathogen": pathogen,
        "severity": severity,
        "summary": str(raw.get("summary") or "").strip(),
        "organic_care": str(raw.get("organic_care") or "").strip(),
        "agronomist_advice": str(raw.get("agronomist_advice") or "").strip(),
        "prevention": str(raw.get("prevention") or "").strip(),
        "model_used": model_name,
    }


def _call_gemini_vision(image_b64: str, mime_type: str, api_key: str) -> tuple[int, dict]:
    payload = {
        "contents": [
            {
                "parts": [
                    {"inline_data": {"mime_type": mime_type, "data": image_b64}},
                    {"text": GEMINI_VISION_PROMPT},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    body_bytes = json.dumps(payload).encode("utf-8")
    last_error = (502, {"status": "error", "message": "Unable to reach Gemini API"})

    for model_name in _resolve_gemini_models():
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        req = urllib.request.Request(
            url,
            data=body_bytes,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                resp_json = json.loads(resp.read().decode("utf-8"))
            candidates = resp_json.get("candidates") or []
            if not candidates:
                return 502, {"status": "error", "message": "Gemini returned no candidates for this image"}
            parts = (candidates[0].get("content") or {}).get("parts") or []
            text_out = "".join(str(p.get("text") or "") for p in parts)
            parsed = _extract_json_object(text_out)
            return 200, {
                "status": "ok",
                "gemini_configured": True,
                "analysis": _normalize_ai_report(parsed, model_name),
            }
        except urllib.error.HTTPError as exc:
            err_raw = exc.read().decode("utf-8", errors="replace")
            try:
                err_msg = (json.loads(err_raw).get("error") or {}).get("message") or err_raw
            except ValueError:
                err_msg = err_raw
            if exc.code in (400, 401, 403) and "API key" in err_msg:
                return 401, {
                    "status": "error",
                    "code": "INVALID_GEMINI_KEY",
                    "message": "Invalid or unauthorized Gemini API key. Check your free key at aistudio.google.com.",
                }
            if exc.code in (404, 429, 500, 502, 503, 504):
                status_code = 429 if exc.code == 429 else 502
                extra = {"code": "RATE_LIMIT"} if exc.code == 429 else {}
                last_error = (status_code, {
                    "status": "error",
                    **extra,
                    "message": f"Gemini ({model_name}) error ({exc.code}): {err_msg[:220]}",
                })
                continue
            return 502, {"status": "error", "message": f"Gemini API error ({exc.code}): {err_msg[:220]}"}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = (502, {"status": "error", "message": f"Gemini ({model_name}) request failed: {exc}"})
            continue
        except (ValueError, KeyError) as exc:
            last_error = (502, {"status": "error", "message": f"Gemini analysis failed: {exc}"})
            break

    return last_error


@disease_bp.route("/ai-status", methods=["GET"])
def get_ai_status():
    from backend.ml.leaf_classifier import cnn_status

    key = _resolve_gemini_key()
    return jsonify({
        "status": "ok",
        "gemini_configured": bool(key),
        "model": _resolve_gemini_models()[0],
        "local_cnn": cnn_status(),
    })


@disease_bp.route("/analyze", methods=["POST"])
def analyze_disease_image():
    """Classify an uploaded photo via Gemini Vision (real crop/leaf vs face/object) or local spatial ML classifier."""
    data = request.get_json(silent=True) or {}
    try:
        image_b64, mime_type = _parse_image_payload(
            data.get("image") or data.get("dataUrl") or "",
            str(data.get("mime_type") or ""),
        )
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    api_key = _resolve_gemini_key(data)
    if not api_key:
        from backend.ml.leaf_classifier import classify_leaf_image_locally

        raw_bytes = base64.b64decode(image_b64)
        local_analysis = classify_leaf_image_locally(raw_bytes)
        return jsonify({
            "status": "unconfigured",
            "gemini_configured": False,
            "local_analysis": local_analysis,
            "message": "GEMINI_API_KEY is not configured; returning local spatial/YCbCr ML inspection.",
        }), 200

    code, result = _call_gemini_vision(image_b64, mime_type, api_key)
    if code != 200 and result.get("code") != "INVALID_GEMINI_KEY":
        from backend.ml.leaf_classifier import classify_leaf_image_locally

        raw_bytes = base64.b64decode(image_b64)
        result["local_analysis"] = classify_leaf_image_locally(raw_bytes)
    return jsonify(result), code


@disease_bp.route("", methods=["GET"])
@disease_bp.route("/", methods=["GET"])
@disease_bp.route("/history", methods=["GET"])
def list_disease_scans():
    try:
        limit = min(100, max(1, int(request.args.get("limit", 25))))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "limit must be an integer"}), 400
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, user_uid, device_id, is_plant, detected_subject, crop, disease, pathogen, severity, confidence, source, created_at
            FROM disease_scans
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return jsonify({"status": "ok", "scans": [dict(r) for r in rows]})


@disease_bp.route("", methods=["POST"])
@disease_bp.route("/", methods=["POST"])
@disease_bp.route("/scan", methods=["POST"])
@require_api_key
def log_disease_scan():
    from flask import g

    data = request.get_json(silent=True) or {}
    disease = str(data.get("disease", "")).strip()
    crop = str(data.get("crop", "General Crop Foliage")).strip()
    if not disease:
        return jsonify({"status": "error", "message": "disease is required"}), 400

    pathogen = str(data.get("pathogen", ""))
    severity = str(data.get("severity", ""))
    try:
        confidence = float(data.get("confidence", data.get("lesion_pct", 0.0)))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "confidence must be numeric"}), 400
    source = str(data.get("source", "Vision Upload"))
    is_plant = 1 if bool(data.get("is_plant_or_leaf", data.get("is_plant", True))) else 0
    detected_subject = str(data.get("detected_subject", ""))
    device_id = str(data.get("device_id", "")).strip() or None
    auth_user = getattr(g, "auth_user", None)
    user_uid = auth_user["uid"] if auth_user and auth_user.get("auth_type") == "firebase" else None

    with get_db() as conn:
        if device_id:
            dev_exists = conn.execute("SELECT id FROM devices WHERE id = ?", (device_id,)).fetchone()
            if dev_exists is None:
                device_id = None
        cursor = conn.execute(
            """
            INSERT INTO disease_scans (user_uid, device_id, is_plant, detected_subject, crop, disease, pathogen, severity, confidence, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_uid, device_id, is_plant, detected_subject, crop, disease, pathogen, severity, confidence, source),
        )
        scan_id = cursor.lastrowid
        row = conn.execute(
            "SELECT id, user_uid, device_id, is_plant, detected_subject, crop, disease, pathogen, severity, confidence, source, created_at FROM disease_scans WHERE id = ?",
            (scan_id,),
        ).fetchone()

    return jsonify({"status": "ok", "scan": dict(row)}), 201
