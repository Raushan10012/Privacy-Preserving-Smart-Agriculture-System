"""
Offline Local Leaf & Subject Classifier (NumPy + Pillow, zero paid APIs).

Stage 1: Botanical & YCbCr-skin spatial feature gate that rejects human faces,
         indoor objects, and blank screens instead of misclassifying them as crops.
Stage 2: Loads trained PyTorch CNN (`ml/models/plant_cnn.pt`) when available,
         otherwise runs the calibrated ExG / NGRDI / spatial-texture foliar classifier.
"""

from __future__ import annotations

import io
import json
import os

import numpy as np
from PIL import Image

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TORCH_MODEL_PATH = os.path.join(PROJECT_ROOT, "ml", "models", "plant_cnn.pt")
TORCH_LABELS_PATH = os.path.join(PROJECT_ROOT, "ml", "models", "plant_cnn_labels.json")


def _extract_spatial_features(img: Image.Image) -> dict:
    rgb_img = img.convert("RGB").resize((128, 128), Image.Resampling.BILINEAR)
    arr = np.asarray(rgb_img, dtype=np.float32)  # (128, 128, 3)
    norm = arr / 255.0
    r, g, b = norm[:, :, 0], norm[:, :, 1], norm[:, :, 2]

    # Excess Green Index (Woebbecke agronomic vegetation index) & NGRDI
    exg = 2.0 * g - r - b
    ngrdi = (g - r) / np.maximum(1e-5, g + r)
    gray = 0.299 * r + 0.587 * g + 0.114 * b

    # 3x3 Sobel convolutional gradient energy
    gx = np.abs(gray[:, 2:] - gray[:, :-2])
    gy = np.abs(gray[2:, :] - gray[:-2, :])
    edge_energy = float(0.5 * (np.mean(gx) + np.mean(gy)))

    # ITU-R BT.601 YCbCr human skin-chrominance filter (0..255 scale)
    R255, G255, B255 = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    cb = 128.0 - 0.168736 * R255 - 0.331264 * G255 + 0.5 * B255
    cr = 128.0 + 0.5 * R255 - 0.418688 * G255 - 0.081312 * B255
    skin_mask = (
        (cb >= 77.0) & (cb <= 127.0)
        & (cr >= 133.0) & (cr <= 173.0)
        & (R255 > 90.0) & (G255 > 40.0) & (B255 > 20.0)
        & (R255 > G255) & (R255 > B255)
        & ((R255 - G255) > 12.0)
    )

    green_mask = (exg > 0.06) & (g > r * 1.06) & (g > b * 1.08)
    warm_lesion_mask = (
        ~skin_mask
        & ~green_mask
        & (((r > 0.38) & (g > 0.25) & (b < 0.32) & (r >= g)) | ((r > g * 1.18) & (r > b * 1.35) & (r > 0.22)))
    )
    dark_necrotic_mask = (
        ~green_mask
        & (gray >= 0.08) & (gray <= 0.42)
        & (np.abs(r - b) <= 0.08)
        & (r >= b * 0.95)
    )
    cool_mask = (b > r * 1.15) & (b > g * 1.08)

    total = float(arr.shape[0] * arr.shape[1])
    green_ratio = float(np.sum(green_mask)) / total
    skin_ratio = float(np.sum(skin_mask)) / total
    cool_ratio = float(np.sum(cool_mask)) / total
    warm_ratio = float(np.sum(warm_lesion_mask)) / total
    dark_ratio = float(np.sum(dark_necrotic_mask)) / total
    foliage_total = max(1e-5, green_ratio + warm_ratio + dark_ratio)

    return {
        "green_ratio": green_ratio,
        "skin_ratio": skin_ratio,
        "cool_ratio": cool_ratio,
        "warm_lesion_rel": warm_ratio / foliage_total if green_ratio >= 0.05 else warm_ratio,
        "dark_necrotic_rel": dark_ratio / foliage_total if green_ratio >= 0.05 else dark_ratio,
        "mean_exg": float(np.mean(exg)),
        "mean_ngrdi": float(np.mean(ngrdi)),
        "edge_energy": edge_energy,
        "gray_std": float(np.std(gray)),
    }


_CNN_CACHE = {"mtime": None, "model": None, "labels": None, "error_logged": False}


def _load_cnn():
    """Load the TorchScript model once and reuse it (reloads if the file changes)."""
    import torch

    mtime = os.path.getmtime(TORCH_MODEL_PATH)
    if _CNN_CACHE["model"] is None or _CNN_CACHE["mtime"] != mtime:
        with open(TORCH_LABELS_PATH, "r", encoding="utf-8") as f:
            labels = json.load(f)
        model = torch.jit.load(TORCH_MODEL_PATH, map_location="cpu")
        model.eval()
        _CNN_CACHE.update(mtime=mtime, model=model, labels=labels)
    return _CNN_CACHE["model"], _CNN_CACHE["labels"]


def cnn_status() -> dict:
    """Report whether the trained CNN is installed and loadable (used by /api/disease/ai-status)."""
    files_present = os.path.exists(TORCH_MODEL_PATH) and os.path.exists(TORCH_LABELS_PATH)
    status = {"model_file_present": files_present, "torch_installed": False, "loaded": False, "classes": 0}
    try:
        import torch  # noqa: F401
        status["torch_installed"] = True
    except ImportError:
        return status
    if files_present:
        try:
            _, labels = _load_cnn()
            status.update(loaded=True, classes=len(labels))
        except Exception as exc:  # corrupt / incompatible model file
            status["error"] = str(exc)
    return status


def _try_pytorch_cnn(img: Image.Image) -> dict | None:
    """Run trained PyTorch MobileNetV2 CNN if torch & weights exist."""
    if not (os.path.exists(TORCH_MODEL_PATH) and os.path.exists(TORCH_LABELS_PATH)):
        return None
    try:
        import torch
        from torchvision import transforms

        model, labels = _load_cnn()
        tf = transforms.Compose([
            transforms.Resize((224, 224)),
            transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ])
        tensor = tf(img.convert("RGB")).unsqueeze(0)
        with torch.no_grad():
            probs = torch.softmax(model(tensor), dim=1)[0].numpy()
        idx = int(np.argmax(probs))
        label = str(labels[idx])
        conf = round(float(probs[idx]) * 100.0, 1)
        return {"label": label, "confidence": conf, "model_used": "pytorch-mobilenetv2-cnn"}
    except Exception as exc:
        if not _CNN_CACHE["error_logged"]:  # log once, then fall back to the colour heuristic
            print(f"[leaf_classifier] CNN unavailable, using heuristic fallback: {exc}")
            _CNN_CACHE["error_logged"] = True
        return None


def classify_leaf_image_locally(image_bytes: bytes) -> dict:
    """Classify an image locally (no external API) with strict face/object vs plant rejection."""
    img = Image.open(io.BytesIO(image_bytes))
    feats = _extract_spatial_features(img)

    # 1. Non-botanical rejection gate (human faces, skin, screens, indoor objects, blank frames)
    if feats["skin_ratio"] >= 0.10 and feats["green_ratio"] < 0.08:
        conf = min(98.0, 68.0 + feats["skin_ratio"] * 90.0)
        return {
            "is_plant_or_leaf": False,
            "category": "human_face",
            "detected_subject": "Human face / skin tones (Local YCbCr Vision Guard)",
            "confidence": round(conf, 1),
            "crop": "Not a Crop / Plant",
            "disease": "Non-Crop Image Detected (Human / Skin Region)",
            "pathogen": "N/A — Non-botanical subject",
            "severity": "Not Applicable",
            "summary": (
                f"Local YCbCr + Excess-Green analysis detected {feats['skin_ratio']*100:.1f}% skin-chrominance pixels "
                f"and only {feats['green_ratio']*100:.1f}% plant chlorophyll pixels. Crop diagnosis was skipped."
            ),
            "organic_care": "Hold or place a single plant leaf in frame and capture again.",
            "agronomist_advice": "No plant treatment applies to non-botanical subjects.",
            "prevention": "Upload a clear close-up photo of crop foliage in daylight, or add a free Gemini API key for detailed object naming.",
            "model_used": "local-ycbcr-exg-guard",
        }

    if feats["green_ratio"] < 0.055 and (feats["cool_ratio"] > 0.12 or feats["gray_std"] < 0.06 or feats["mean_exg"] <= 0.0):
        conf = min(96.0, 62.0 + max(0.0, 0.08 - feats["green_ratio"]) * 350.0)
        return {
            "is_plant_or_leaf": False,
            "category": "object" if feats["edge_energy"] >= 0.025 else "scene",
            "detected_subject": "Non-plant object, background, or low-chlorophyll surface",
            "confidence": round(conf, 1),
            "crop": "Not a Crop / Plant",
            "disease": "Non-Crop Image Detected (Object / Background)",
            "pathogen": "N/A — Non-botanical subject",
            "severity": "Not Applicable",
            "summary": (
                f"Botanical Excess-Green index ({feats['mean_exg']:.3f}) and green foliage ratio ({feats['green_ratio']*100:.1f}%) "
                "are below plant thresholds, indicating an everyday object, screen, or background scene."
            ),
            "organic_care": "Center a real crop leaf filling most of the photo frame.",
            "agronomist_advice": "No crop treatment applies to non-plant objects.",
            "prevention": "Photograph the leaf against a plain background in natural light, or add a free Gemini API key.",
            "model_used": "local-ycbcr-exg-guard",
        }

    # 2. Optional full PyTorch MobileNetV2 CNN if user trained ml/train_leaf_cnn.py
    cnn_out = _try_pytorch_cnn(img)
    if cnn_out:
        label = cnn_out["label"]
        healthy = "healthy" in label.lower()
        return {
            "is_plant_or_leaf": True,
            "category": "crop_leaf",
            "detected_subject": f"Plant foliage — {label}",
            "confidence": cnn_out["confidence"],
            "crop": label.split("___")[0].replace("_", " ") if "___" in label else "Crop Foliage",
            "disease": "Healthy Foliage" if healthy else label.replace("___", " — ").replace("_", " "),
            "pathogen": "None detected" if healthy else "Trained CNN visual match (verify in field)",
            "severity": "Healthy (Level 0)" if healthy else "Moderate (Level 3/5)",
            "summary": f"Local PyTorch MobileNetV2 CNN classified this foliage as '{label}' with {cnn_out['confidence']}% probability.",
            "organic_care": "Continue routine field monitoring." if healthy else "Prune visibly infected lower leaves and avoid overhead irrigation.",
            "agronomist_advice": "Confirm severe infections with a certified local agronomist before applying fungicides.",
            "prevention": "Maintain airflow between rows and sanitize pruning tools.",
            "model_used": cnn_out["model_used"],
        }

    # 3. Calibrated local agronomic ExG / spatial-lesion classifier (no external dependencies)
    warm = feats["warm_lesion_rel"]
    dark = feats["dark_necrotic_rel"]
    stressed = min(1.0, warm + dark)

    if dark > 0.14 or stressed > 0.36:
        crop = "Tomato / Potato Foliage"
        disease = "Suspected Late Blight / Dark Necrosis"
        pathogen = "Dark necrotic lesion signature (unconfirmed; confirm via lab/Gemini)"
        severity = "High (Level 5/5)"
        conf = min(92.0, 68.0 + dark * 80.0)
        summary = f"Botanical ExG verified ({feats['green_ratio']*100:.1f}% green foliage) with elevated dark necrotic ratio ({dark*100:.1f}%)."
        organic = "Promptly separate severely blighted leaves and inspect leaf undersides for moisture damage."
        advice = "Do not apply systemic fungicides without agronomist verification."
    elif stressed > 0.11:
        crop = "Tomato / Broadleaf Crop"
        disease = "Suspected Early Blight / Chlorotic Stress"
        pathogen = "Warm chlorotic/brown lesion signature (Alternaria-like pattern)"
        severity = "Moderate (Level 3/5)"
        conf = min(89.0, 64.0 + stressed * 60.0)
        summary = f"Verified foliage ({feats['green_ratio']*100:.1f}% chlorophyll) showing {stressed*100:.1f}% warm chlorotic/brown lesions."
        organic = "Prune lower leaves contacting wet soil, mulch around base, and water at root zone."
        advice = "Consult a certified agronomist before selecting copper or bio-fungicides."
    elif stressed > 0.045:
        crop = "Field / Garden Crop"
        disease = "Mild Localized Leaf Spotting"
        pathogen = "Minor localized foliar spotting or nutrient stress"
        severity = "Low (Level 1/5)"
        conf = 74.0
        summary = f"Mostly green foliage ({feats['green_ratio']*100:.1f}%) with mild localized spotting ({stressed*100:.1f}%)."
        organic = "Inspect spots closely with a hand lens and avoid handling foliage when wet."
        advice = "Monitor plant over 3-5 days; consult crop extension office if lesions expand."
    else:
        crop = "Healthy Crop Foliage"
        disease = "Healthy Foliage"
        pathogen = "None detected (strong chlorophyll ExG index)"
        severity = "Healthy (Level 0)"
        conf = min(95.0, 75.0 + feats["green_ratio"] * 25.0)
        summary = f"Strong botanical chlorophyll signature ({feats['green_ratio']*100:.1f}% green, ExG={feats['mean_exg']:.3f}) with minimal lesion area."
        organic = "Continue normal watering, balanced NPK nutrition, and periodic field scouting."
        advice = "No chemical treatment needed."

    return {
        "is_plant_or_leaf": True,
        "category": "crop_leaf",
        "detected_subject": f"Plant leaf ({feats['green_ratio']*100:.1f}% chlorophyll pixels)",
        "confidence": round(conf, 1),
        "crop": crop,
        "disease": disease,
        "pathogen": pathogen,
        "severity": severity,
        "summary": summary,
        "organic_care": organic,
        "agronomist_advice": advice,
        "prevention": "Maintain spacing for canopy ventilation and avoid late-evening overhead watering.",
        "model_used": "local-exg-spatial-classifier",
    }
