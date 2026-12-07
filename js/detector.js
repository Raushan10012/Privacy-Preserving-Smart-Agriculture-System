// Crop Disease Detection Engine with Remote Mobile Camera Synchronization

let videoStream = null;
let currentImageData = null;
let currentMobileSession = "AGRI-" + Math.floor(1000 + Math.random() * 9000);
let qrCodeInstance = null;

// Cross-device synchronization via BroadcastChannel & LocalStorage
const SYNC_CHANNEL_NAME = "agri_mobile_scanner_sync";
const syncChannel = new BroadcastChannel(SYNC_CHANNEL_NAME);

// Foliar Colour-Ratio Screening Profiles (unvalidated RGB heuristic — not a trained classifier)
const DISEASE_DATABASE = [
  {
    keywords: ["tomato", "early", "blight"],
    crop: "Tomato (Solanum lycopersicum)",
    disease: "Possible Early-Blight-Like Leaf Stress (Colour Heuristic)",
    pathogen: "Suspected Alternaria-like chlorotic/necrotic pattern (unconfirmed)",
    severity: "Moderate Stressed Pigmentation (Level 3/5)",
    symptoms: "Warm yellow/brown pigmented regions consistent with possible early-blight-like lesions or nutrient stress.",
    organicTreatment: "Isolate affected foliage where practical, prune lower leaves touching wet soil, and avoid overhead splashing.",
    chemicalTreatment: "Consult a certified local agronomist before selecting or applying any fungicide; this RGB colour heuristic cannot confirm fungal species.",
    prevention: "Improve canopy airflow, avoid overhead irrigation late in the day, and monitor neighbouring plants."
  },
  {
    keywords: ["tomato", "late", "blight"],
    crop: "Tomato / Potato",
    disease: "High Dark-Necrosis Foliar Stress (Colour Heuristic)",
    pathogen: "Unverified dark necrotic / blight-like pigmentation (requires lab/expert check)",
    severity: "High Stressed Pigmentation (Level 5/5)",
    symptoms: "Elevated proportion of dark necrotic or water-soaked-toned pixels across sampled leaf area.",
    organicTreatment: "Promptly separate severely blighted leaves and inspect leaf undersides for active sporulation or moisture damage.",
    chemicalTreatment: "Do not apply systemic fungicides from colour screening alone. Verify symptoms in person with a qualified agronomist or extension officer.",
    prevention: "Increase plant spacing for ventilation and reduce prolonged leaf wetness."
  },
  {
    keywords: ["bacterial", "spot", "tomato"],
    crop: "Tomato / Bell Pepper",
    disease: "Mild Localized Leaf Spotting (Colour Heuristic)",
    pathogen: "Unverified localized spotting or abiotic stress",
    severity: "Low-Moderate Pigmentation Shift (Level 2/5)",
    symptoms: "Small fraction of warm/dark discoloured pixels relative to dominant green chlorophyll tones.",
    organicTreatment: "Inspect affected spots closely with a hand lens and avoid handling plants while foliage is wet.",
    chemicalTreatment: "Consult an agronomist or crop clinic if spotting spreads rapidly across new growth.",
    prevention: "Sanitize pruning tools between plants and verify seed/transplant health."
  },
  {
    keywords: ["healthy", "normal", "green"],
    crop: "General Crop Foliage",
    disease: "Predominantly Green Foliage (Colour Heuristic)",
    pathogen: "No elevated warm/dark lesion ratio detected in RGB sample",
    severity: "Low Stress Signal (Level 0)",
    symptoms: "Sampled pixels are predominantly green chlorophyll tones with minimal warm chlorotic or dark necrotic ratio.",
    organicTreatment: "Continue routine field scouting and soil moisture monitoring.",
    chemicalTreatment: "No chemical intervention indicated by this visual screening check. Always confirm any persistent field issue with an agronomist.",
    prevention: "Maintain balanced soil moisture and periodic visual inspection under natural daylight."
  }
];

// Initialize Detector Handlers & Remote Mobile Sync
document.addEventListener("DOMContentLoaded", () => {
  const fileInput = document.getElementById("leaf-file-input");
  const cameraInput = document.getElementById("camera-capture-input");
  const dropZone = document.getElementById("drop-zone");

  if (fileInput) {
    fileInput.addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) {
        handleImageFile(e.target.files[0]);
      }
      e.target.value = "";
    });
  }

  if (cameraInput) {
    cameraInput.addEventListener("change", (e) => {
      if (e.target.files && e.target.files[0]) {
        handleImageFile(e.target.files[0]);
      }
      e.target.value = "";
    });
  }

  if (dropZone) {
    dropZone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropZone.classList.add("border-blue-500", "bg-slate-950/20");
    });

    dropZone.addEventListener("dragleave", () => {
      dropZone.classList.remove("border-blue-500", "bg-slate-950/20");
    });

    dropZone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropZone.classList.remove("border-blue-500", "bg-slate-950/20");
      if (e.dataTransfer.files && e.dataTransfer.files[0]) {
        handleImageFile(e.dataTransfer.files[0]);
      }
    });
  }

  // Set up listeners for remote mobile scanner messages
  initMobileSyncReceiver();
  fetchNetworkInfo();
  refreshGeminiAIStatus();
});

const GEMINI_KEY_STORAGE = "agri_gemini_api_key";
let backendHasGeminiKey = false;

function getSavedGeminiKey() {
  return (localStorage.getItem(GEMINI_KEY_STORAGE) || "").trim();
}

function toggleGeminiKeyPanel(forceShow) {
  const drawer = document.getElementById("gemini-key-drawer");
  if (!drawer) return;
  const shouldShow = typeof forceShow === "boolean" ? forceShow : drawer.classList.contains("hidden");
  drawer.classList.toggle("hidden", !shouldShow);
  if (shouldShow) {
    const inp = document.getElementById("gemini-key-input");
    if (inp && !inp.value) inp.value = getSavedGeminiKey();
  }
}

function toggleGeminiKeyVisibility() {
  const inp = document.getElementById("gemini-key-input");
  const btn = document.getElementById("toggle-gemini-key-vis");
  if (!inp) return;
  const show = inp.type === "password";
  inp.type = show ? "text" : "password";
  if (btn) btn.setAttribute("aria-label", show ? "Hide Gemini API key" : "Show Gemini API key");
}

function saveGeminiKeyFromUI() {
  const inp = document.getElementById("gemini-key-input");
  const key = (inp ? inp.value : "").trim();
  if (!key) {
    showToast("Paste a Gemini API key first, or click Clear.", "warn");
    return;
  }
  localStorage.setItem(GEMINI_KEY_STORAGE, key);
  updateGeminiStatusBadge();
  toggleGeminiKeyPanel(false);
  showToast("Free Gemini Vision API key saved for Disease Scanner!", "success");
}

function clearGeminiKeyFromUI() {
  localStorage.removeItem(GEMINI_KEY_STORAGE);
  const inp = document.getElementById("gemini-key-input");
  if (inp) inp.value = "";
  updateGeminiStatusBadge();
  showToast("Saved browser Gemini key cleared.", "info");
}

function updateGeminiStatusBadge() {
  const pill = document.getElementById("gemini-status-pill");
  if (!pill) return;
  const hasBrowserKey = Boolean(getSavedGeminiKey());
  if (backendHasGeminiKey || hasBrowserKey) {
    const srcLabel = backendHasGeminiKey ? "Backend Active" : "Key Connected";
    pill.className = "inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800 border border-emerald-300 hover:border-emerald-500 transition";
    pill.textContent = `✨ Gemini Vision AI: ${srcLabel}`;
  } else {
    pill.className = "inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold bg-amber-100 text-amber-800 border border-amber-300 hover:border-amber-500 transition";
    pill.textContent = "⚡ Connect Free Gemini AI (Faces/Objects Check)";
  }
}

async function refreshGeminiAIStatus() {
  if (window.location.protocol.startsWith("http")) {
    try {
      const res = await fetch("/api/disease/ai-status");
      if (res.ok) {
        const info = await res.json();
        backendHasGeminiKey = Boolean(info && info.gemini_configured);
      }
    } catch (err) {}
  }
  updateGeminiStatusBadge();
}

// Setup Cross-Window / Cross-Device Mobile Sync Receiver
function initMobileSyncReceiver() {
  syncChannel.onmessage = (event) => {
    handleRemoteMobileEvent(event.data);
  };

  // LocalStorage event listener as secondary channel
  window.addEventListener("storage", (e) => {
    if (e.key === "agri_mobile_scan_transfer" && e.newValue) {
      try {
        const payload = JSON.parse(e.newValue);
        handleRemoteMobileEvent(payload);
      } catch (err) {}
    }
  });
}

function handleRemoteMobileEvent(payload) {
  if (!payload || !payload.type) return;
  if (payload.session && payload.session !== currentMobileSession) return;

  if (payload.type === "DEVICE_CONNECTED") {
    updateMobilePairingUI("connected", "Mobile device paired! Awaiting camera permission...");
    showToast("Mobile phone linked to scanner!", "info");
  } else if (payload.type === "PERMISSION_GRANTED") {
    updateMobilePairingUI("ready", "Mobile camera active! Ready to click leaf photo.");
    showToast("Mobile camera active! Take photo on your phone.", "success");
  } else if (payload.type === "PHOTO_CAPTURED" && payload.dataUrl) {
    updateMobilePairingUI("received", "Photo received from mobile phone! Diagnosing...");

    setTimeout(() => {
      closeMobilePairingModal();
    }, 600);

    // Display image on preview and run diagnosis
    currentImageData = payload.dataUrl;
    displayImagePreview(payload.dataUrl);
    showMobileSourceBadge(payload.source || "Wireless Mobile Camera");
    runAnalysisPipeline(payload.dataUrl);
    showToast("Photo received from mobile phone! Diagnosing...", "success");
  }
}

// Local Wi-Fi Network Host (auto-detected from Flask server)
let detectedLocalHost = window.location.protocol.startsWith("http")
  ? window.location.host
  : "127.0.0.1:5000";
let sessionPollTimer = null;

async function fetchNetworkInfo() {
  const endpoint = window.location.protocol.startsWith("http")
    ? "/api/network-info"
    : "http://127.0.0.1:5000/api/network-info";

  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1500);
    const res = await fetch(endpoint, { signal: controller.signal });
    clearTimeout(timer);
    if (!res.ok) return;
    const info = await res.json();
    if (info && info.ip && info.port) {
      detectedLocalHost = `${info.ip}:${info.port}`;
    }
  } catch (err) {}
}

// Mobile Pairing Modal Controls
async function openMobilePairingModal() {
  const modal = document.getElementById("mobile-pairing-modal");
  if (!modal) return;

  currentMobileSession = "AGRI-" + Math.floor(1000 + Math.random() * 9000);
  modal.classList.remove("hidden");

  await fetchNetworkInfo();

  // Construct Mobile Wi-Fi URL (NEVER file:///)
  const savedKey = typeof getApiKey === "function" ? getApiKey() : "";
  const keyQuery = savedKey ? `&apiKey=${encodeURIComponent(savedKey)}` : "";
  let mobileUrl;
  if (window.location.protocol.startsWith("http")) {
    const origin = window.location.origin;
    const effectiveOrigin = (origin.includes("localhost") || origin.includes("127.0.0.1"))
      ? `http://${detectedLocalHost}`
      : origin;
    mobileUrl = `${effectiveOrigin}/scanner-mobile.html?session=${currentMobileSession}${keyQuery}`;
  } else {
    // If page opened via file:///, use the local HTTP address so phone connects over Wi-Fi
    mobileUrl = `http://${detectedLocalHost}/scanner-mobile.html?session=${currentMobileSession}${keyQuery}`;
  }

  const linkInput = document.getElementById("mobile-link-input");
  if (linkInput) linkInput.value = mobileUrl;

  const qrContainer = document.getElementById("mobile-qr-container");
  if (qrContainer) {
    qrContainer.innerHTML = "";
    if (typeof QRCode !== "undefined") {
      qrCodeInstance = new QRCode(qrContainer, {
        text: mobileUrl,
        width: 160,
        height: 160,
        colorDark: "#14532d",
        colorLight: "#ffffff",
        correctLevel: QRCode.CorrectLevel.M
      });
    } else {
      qrContainer.innerHTML = `
        <div class="text-emerald-950 text-center p-2">
          <svg class="w-28 h-28 mx-auto" viewBox="0 0 24 24" fill="currentColor">
            <path d="M2 2h8v8H2V2zm2 2v4h4V4H4zm8-2h8v8h-8V2zm2 2v4h4V4h-4zM2 14h8v8H2v-8zm2 2v4h4v-4H4zm11-2h2v2h-2v-2zm-3 3h2v2h-2v-2zm3 3h2v2h-2v-2zm3-3h2v2h-2v-2zm0-3h2v2h-2v-2z"/>
          </svg>
          <span class="text-[10px] font-bold block mt-1">Scan or Open Link</span>
        </div>
      `;
    }
  }

  updateMobilePairingUI("waiting", "Waiting for phone to scan QR code...");

  // Start polling server for real phone connection & photo capture
  startSessionPolling();
}

function startSessionPolling() {
  if (sessionPollTimer) clearInterval(sessionPollTimer);

  sessionPollTimer = setInterval(async () => {
    const serverOrigin = window.location.protocol.startsWith("http")
      ? window.location.origin
      : `http://${detectedLocalHost}`;

    try {
      const res = await fetch(`${serverOrigin}/api/poll-session?session=${currentMobileSession}`);
      if (!res.ok) return;
      const data = await res.json();

      if (data.permission) {
        updateMobilePairingUI("ready", "Mobile camera active! Ready to click leaf photo.");
      } else if (data.connected) {
        updateMobilePairingUI("connected", "Mobile phone linked! Awaiting camera permission...");
      }

      if (data.photo && data.photo.dataUrl) {
        clearInterval(sessionPollTimer);
        sessionPollTimer = null;
        handleRemoteMobileEvent({
          type: "PHOTO_CAPTURED",
          session: currentMobileSession,
          dataUrl: data.photo.dataUrl,
          source: data.photo.source || "Wireless Phone Camera"
        });
      }
    } catch (err) {}
  }, 850);
}

function closeMobilePairingModal() {
  if (sessionPollTimer) {
    clearInterval(sessionPollTimer);
    sessionPollTimer = null;
  }
  const modal = document.getElementById("mobile-pairing-modal");
  if (modal) modal.classList.add("hidden");
}

function updateMobilePairingUI(state, text) {
  const statusPill = document.getElementById("mobile-pair-status-pill");
  const statusText = document.getElementById("mobile-pair-status-text");

  if (statusText) statusText.textContent = text;
  if (!statusPill) return;

  if (state === "waiting") {
    statusPill.className = "inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-800 border border-amber-300";
  } else if (state === "connected" || state === "ready") {
    statusPill.className = "inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800 border border-emerald-300";
  } else if (state === "received") {
    statusPill.className = "inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs font-semibold bg-teal-100 text-teal-800 border border-teal-300";
  }
}

// Open companion mobile viewfinder in a phone-sized window for testing
function openMobilePopup() {
  const url = "scanner-mobile.html?session=" + currentMobileSession;
  window.open(url, "MobileCameraCompanion", "width=390,height=720,left=80,top=80,menubar=no,status=no,toolbar=no");
}

function copyMobileLink() {
  const linkInput = document.getElementById("mobile-link-input");
  if (!linkInput) return;
  linkInput.select();
  navigator.clipboard.writeText(linkInput.value).then(() => {
    showToast("Mobile companion link copied!", "info");
  }).catch(() => {
    document.execCommand("copy");
    showToast("Link copied to clipboard!", "info");
  });
}

function showMobileSourceBadge(sourceName) {
  let badge = document.getElementById("mobile-source-badge");
  if (!badge) {
    const previewContainer = document.getElementById("preview-container");
    if (!previewContainer) return;
    badge = document.createElement("div");
    badge.id = "mobile-source-badge";
    badge.className = "absolute top-3 left-3 bg-emerald-700/95 text-white text-[10px] font-bold px-2.5 py-1 rounded-full shadow backdrop-blur-sm z-10 flex items-center gap-1.5";
    previewContainer.appendChild(badge);
  }
  badge.innerHTML = `<span class="w-1.5 h-1.5 rounded-full bg-white animate-pulse"></span><span>${sourceName}</span>`;
  badge.classList.remove("hidden");
}

// Process Selected Image File
function handleImageFile(file) {
  if (!file.type.startsWith("image/")) {
    showToast("Please select a valid image file (JPG, PNG, WebP).", "warn");
    return;
  }

  const reader = new FileReader();
  reader.onload = (e) => {
    currentImageData = e.target.result;
    displayImagePreview(currentImageData);
    
    const badge = document.getElementById("mobile-source-badge");
    if (badge) badge.classList.add("hidden");

    runAnalysisPipeline(currentImageData);
  };
  reader.readAsDataURL(file);
}

function displayImagePreview(imageSrc) {
  const previewContainer = document.getElementById("preview-container");
  const emptyState = document.getElementById("preview-empty");
  const previewImg = document.getElementById("preview-img");
  const scanLaser = document.getElementById("scan-laser");

  if (emptyState) emptyState.classList.add("hidden");
  if (previewContainer) previewContainer.classList.remove("hidden");
  if (previewImg) previewImg.src = imageSrc;
  if (scanLaser) scanLaser.classList.remove("hidden");
}

// Live Camera Stream Modal (Desktop Webcam)
async function startLiveCamera() {
  const modal = document.getElementById("camera-modal");
  const video = document.getElementById("camera-video");

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    const fallbackInput = document.getElementById("camera-capture-input");
    if (fallbackInput) {
      fallbackInput.click();
    } else {
      showToast("Live camera requires HTTPS or localhost. Please upload a photo instead.", "warn");
    }
    return;
  }

  try {
    modal.classList.remove("hidden");
    const constraints = {
      video: {
        facingMode: { ideal: "environment" },
        width: { ideal: 1280 },
        height: { ideal: 720 }
      }
    };
    videoStream = await navigator.mediaDevices.getUserMedia(constraints);
    video.srcObject = videoStream;
    showToast("Camera stream connected.", "info");
  } catch (err) {
    console.error("Camera access error:", err);
    closeCameraModal();
    const fallbackInput = document.getElementById("camera-capture-input");
    if (fallbackInput) {
      fallbackInput.click();
    } else {
      showToast("Camera access unavailable. Try connecting mobile camera or upload.", "warn");
    }
  }
}

function captureFromLiveStream() {
  const video = document.getElementById("camera-video");
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth || 640;
  canvas.height = video.videoHeight || 480;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

  const capturedDataUrl = canvas.toDataURL("image/jpeg", 0.9);
  closeCameraModal();
  handleImageFile(dataURLtoFile(capturedDataUrl, "camera-capture.jpg"));
}

function closeCameraModal() {
  const modal = document.getElementById("camera-modal");
  if (videoStream) {
    videoStream.getTracks().forEach(track => track.stop());
    videoStream = null;
  }
  if (modal) modal.classList.add("hidden");
}

function dataURLtoFile(dataurl, filename) {
  const arr = dataurl.split(',');
  const mime = arr[0].match(/:(.*?);/)[1];
  const bstr = atob(arr[1]);
  let n = bstr.length;
  const u8arr = new Uint8Array(n);
  while (n--) {
    u8arr[n] = bstr.charCodeAt(n);
  }
  return new File([u8arr], filename, { type: mime });
}

// Vision Classification Pipeline: Gemini Vision API first (distinguishes crops vs faces/objects) + local fallback
const DIRECT_GEMINI_PROMPT = `You are an agricultural vision classifier and plant pathology assistant.
Determine strictly whether the primary subject is a real plant/crop/leaf ("is_plant_or_leaf": true) OR a human face, person, animal, object, scene, or screenshot ("is_plant_or_leaf": false).
Return valid JSON ONLY with keys:
is_plant_or_leaf (boolean), category (crop_leaf|plant_foliage|human_face|person|animal|object|scene|text_or_screen|unclear), detected_subject (string), confidence (0-100 number), crop (string), disease (string), pathogen (string), severity ('Healthy (Level 0)'|'Low (Level 1/5)'|'Moderate (Level 3/5)'|'High (Level 5/5)'|'Not Applicable'), summary (string), organic_care (string), agronomist_advice (string), prevention (string).`;

async function analyzeWithGeminiBackend(imgDataUrl) {
  const endpoint = window.location.protocol.startsWith("http")
    ? "/api/disease/analyze"
    : `http://${detectedLocalHost}/api/disease/analyze`;
  const savedKey = getSavedGeminiKey();
  const payload = { image: imgDataUrl };
  if (savedKey) payload.gemini_api_key = savedKey;

  const res = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  const data = await res.json().catch(() => ({}));
  return { httpStatus: res.status, data };
}

async function analyzeWithGeminiDirect(imgDataUrl, apiKey) {
  const match = /^data:(image\/[a-zA-Z0-9.+-]+);base64,(.+)$/s.exec(imgDataUrl || "");
  if (!match) throw new Error("Unsupported image data URL");
  const mimeType = match[1] === "image/jpg" ? "image/jpeg" : match[1];
  const b64 = match[2].replace(/\s+/g, "");

  const models = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3-flash-preview"];
  for (const model of models) {
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${encodeURIComponent(apiKey)}`;
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        contents: [{ parts: [{ inline_data: { mime_type: mimeType, data: b64 } }, { text: DIRECT_GEMINI_PROMPT }] }],
        generationConfig: { temperature: 0.2, responseMimeType: "application/json" }
      })
    });
    if ([404, 429, 500, 502, 503, 504].includes(res.status)) continue;
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = body?.error?.message || `Gemini API error (${res.status})`;
      throw new Error(msg);
    }
    const text = (body?.candidates?.[0]?.content?.parts || []).map(p => p.text || "").join("");
    const cleaned = text.trim().replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/, "");
    const parsed = JSON.parse(cleaned);
    parsed.model_used = model;
    return parsed;
  }
  throw new Error("No Gemini Vision model endpoint responded.");
}

async function runAnalysisPipeline(imgDataUrl, options = {}) {
  const statusEl = document.getElementById("scan-status-text");
  const scanLaser = document.getElementById("scan-laser");
  const savedKey = getSavedGeminiKey();
  const canTryGemini = !options.isBuiltInSample && (window.location.protocol.startsWith("http") || Boolean(savedKey));

  if (canTryGemini) {
    if (statusEl) statusEl.textContent = "Inspecting image subject with Gemini Vision AI...";
    try {
      if (window.location.protocol.startsWith("http")) {
        const { httpStatus, data } = await analyzeWithGeminiBackend(imgDataUrl);
        if (httpStatus === 200 && data.status === "ok" && data.analysis) {
          finishGeminiAnalysis(data.analysis, true);
          return;
        }
        if (httpStatus === 200 && data.status === "unconfigured" && data.local_analysis) {
          finishGeminiAnalysis(data.local_analysis, false);
          return;
        }
        if (httpStatus === 200 && data.status === "error" || (httpStatus >= 400 && httpStatus !== 404 && httpStatus !== 405 && data && data.message)) {
          showToast(data.message || "Gemini Vision busy; using local ML guard.", "warn");
          if (data.code === "INVALID_GEMINI_KEY") {
            toggleGeminiKeyPanel(true);
          }
          if (data.local_analysis) {
            finishGeminiAnalysis(data.local_analysis, false);
            return;
          }
        }
      }
      if (savedKey) {
        const analysis = await analyzeWithGeminiDirect(imgDataUrl, savedKey);
        finishGeminiAnalysis(analysis, true);
        return;
      }
    } catch (err) {
      if (savedKey) {
        try {
          const analysis = await analyzeWithGeminiDirect(imgDataUrl, savedKey);
          finishGeminiAnalysis(analysis, true);
          return;
        } catch (err2) {
          showToast(err2.message || "Gemini AI unreachable; using offline pixel check.", "warn");
        }
      }
    }
  }

  runLocalHeuristicFallback(imgDataUrl, options);
}

function finishGeminiAnalysis(analysis, fromGemini = true) {
  const statusEl = document.getElementById("scan-status-text");
  const scanLaser = document.getElementById("scan-laser");
  if (scanLaser) scanLaser.classList.add("hidden");

  if (!analysis.is_plant_or_leaf) {
    renderNonCropReport(analysis, fromGemini);
    if (statusEl) {
      statusEl.textContent = fromGemini
        ? `Non-crop subject detected: ${analysis.detected_subject}`
        : `Local ML guard flagged non-crop image: ${analysis.detected_subject}`;
    }
    if (typeof logUserActivity === "function") {
      logUserActivity(
        `Non-crop upload detected: ${analysis.detected_subject}`,
        "scan",
        `${analysis.category} (${Number(analysis.confidence || 0).toFixed(0)}% confidence)`
      );
    }
    showToast(`Not a crop leaf: detected ${analysis.detected_subject}`, "warn");
    return;
  }

  renderGeminiPlantReport(analysis, fromGemini);
  if (statusEl) {
    statusEl.textContent = fromGemini
      ? `Gemini Vision diagnosis complete (${analysis.model_used || "gemini"}).`
      : `Local ML diagnosis complete (${analysis.model_used || "local-ml"}).`;
  }
  if (typeof logUserActivity === "function") {
    logUserActivity(
      `AI crop scan: ${analysis.crop} — ${analysis.disease}`,
      "scan",
      `${Number(analysis.confidence || 0).toFixed(0)}% confidence (${analysis.severity})`
    );
  }
  showToast(`Report Ready: ${analysis.disease}`, "success");
}

function runLocalHeuristicFallback(imgDataUrl, options = {}, reasonNote = "") {
  const statusEl = document.getElementById("scan-status-text");
  if (statusEl) statusEl.textContent = "Scanning foliage pigmentation (offline check)...";

  const img = new Image();
  img.src = imgDataUrl;
  img.onload = () => {
    const canvas = document.createElement("canvas");
    canvas.width = 224;
    canvas.height = 224;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(img, 0, 0, 224, 224);

    const frame = ctx.getImageData(0, 0, 224, 224);
    const data = frame.data;

    let greenPixels = 0;
    let warmLesionPixels = 0;
    let darkLesionPixels = 0;
    let totalSampled = 0;

    for (let i = 0; i < data.length; i += 16) {
      const r = data[i];
      const g = data[i + 1];
      const b = data[i + 2];
      totalSampled++;

      if (g > r * 1.15 && g > b * 1.15) {
        greenPixels++;
      } else if ((r > 100 && g > 70 && b < 80) || (r > g * 1.15 && r > b * 1.3 && r > 55)) {
        warmLesionPixels++;
      } else if (r >= 45 && r <= 125 && g >= 40 && g <= 120 && Math.abs(r - b) <= 15 && (r + g + b) >= 120) {
        darkLesionPixels++;
      }
    }

    const greenRatio = greenPixels / Math.max(1, totalSampled);
    const leafPixels = greenPixels + warmLesionPixels + darkLesionPixels;
    const denominator = leafPixels >= totalSampled * 0.05 ? leafPixels : totalSampled;
    const darkRatio = darkLesionPixels / Math.max(1, denominator);
    const necrosisRatio = (warmLesionPixels + darkLesionPixels) / Math.max(1, denominator);

    setTimeout(() => {
      const scanLaser = document.getElementById("scan-laser");
      if (scanLaser) scanLaser.classList.add("hidden");

      // Prevent false crop diagnoses on human faces, indoor scenes, or objects when Gemini is offline
      if (!options.isBuiltInSample && greenRatio < 0.06) {
        const greenPct = (greenRatio * 100).toFixed(1);
        renderNonCropReport({
          is_plant_or_leaf: false,
          category: "unverified_subject",
          detected_subject: "Low Foliage Green — Unverified Subject (Likely Face / Object)",
          confidence: Math.min(99, Math.round((1 - greenRatio) * 100)),
          summary: reasonNote
            ? `${reasonNote} Only ${greenPct}% green chlorophyll pixels were found in this photo, so it cannot be verified as a plant leaf.`
            : `Only ${greenPct}% green foliage pixels were detected. Without a free Gemini Vision API key, human faces, walls, or objects cannot be distinguished accurately and are blocked from false crop diagnosis.`,
          prevention: "Click 'Connect Free Gemini AI' at the top to add a free Google AI Studio key (or set GEMINI_API_KEY in .env) so the scanner can name exact faces/objects and diagnose real leaves."
        }, false);
        if (statusEl) statusEl.textContent = "Subject unverified (low green foliage; add Gemini AI key).";
        showToast("No leaf green detected. Connect free Gemini AI key for subject identification.", "warn");
        return;
      }

      let profile;
      if (darkRatio > 0.14 || necrosisRatio > 0.38) {
        profile = DISEASE_DATABASE[1]; // High dark-necrosis stress
      } else if (necrosisRatio > 0.10) {
        profile = DISEASE_DATABASE[0]; // Moderate early-blight-like pigmentation
      } else if (necrosisRatio > 0.04) {
        profile = DISEASE_DATABASE[2]; // Mild localized spotting
      } else {
        profile = DISEASE_DATABASE[3]; // Predominantly green foliage
      }

      const stressedPct = Math.min(100.0, necrosisRatio * 100.0);
      renderDiagnosticAssessment(profile, stressedPct, darkRatio * 100.0);

      if (statusEl) statusEl.textContent = "Colour-ratio screening completed (offline fallback heuristic).";
      if (typeof logUserActivity === "function") {
        logUserActivity(
          `Leaf screening: ${profile.disease}`,
          "scan",
          `${stressedPct.toFixed(1)}% stressed pixels (dark: ${(darkRatio * 100.0).toFixed(1)}%)`
        );
      }
      showToast(`Screening complete: ${stressedPct.toFixed(1)}% stressed pixels`, "info");
    }, 450);
  };
}

function formatCategoryBadge(cat) {
  const labels = {
    human_face: "Human Face",
    person: "Person / Body",
    animal: "Animal",
    object: "Physical Object",
    scene: "Background / Scene",
    text_or_screen: "Text / Screen",
    unverified_subject: "Unverified Subject",
    unclear: "Unclear Image"
  };
  return labels[cat] || String(cat || "Non-Crop Subject").replace(/_/g, " ");
}

function renderNonCropReport(analysis, fromGemini) {
  const emptyPlaceholder = document.getElementById("diagnosis-empty-placeholder");
  const resultsContainer = document.getElementById("diagnosis-results");
  const nonCropBox = document.getElementById("non-crop-notice");
  if (emptyPlaceholder) emptyPlaceholder.classList.add("hidden");
  if (resultsContainer) resultsContainer.classList.add("hidden");
  if (nonCropBox) nonCropBox.classList.remove("hidden");

  const engineBadge = document.getElementById("res-engine-badge");
  if (engineBadge) {
    engineBadge.textContent = fromGemini ? `Gemini Vision (${analysis.model_used || "AI"})` : "Offline Foliage Guard";
    engineBadge.className = fromGemini
      ? "px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-100 text-indigo-800 border border-indigo-300"
      : "px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-300";
    engineBadge.classList.remove("hidden");
  }

  const sevBadge = document.getElementById("res-severity-badge");
  if (sevBadge) {
    sevBadge.textContent = "Not a Crop Leaf";
    sevBadge.className = "px-2.5 py-1 rounded-full text-xs font-semibold bg-rose-100 text-rose-800 border border-rose-300";
  }

  const titleEl = document.getElementById("non-crop-title");
  if (titleEl) {
    titleEl.textContent = fromGemini
      ? "🚫 Non-Crop Image Detected by Gemini AI"
      : "🚫 Non-Crop Image Detected by Local Vision Guard";
  }
  const catEl = document.getElementById("non-crop-category");
  if (catEl) catEl.textContent = formatCategoryBadge(analysis.category);
  const subjEl = document.getElementById("non-crop-subject");
  if (subjEl) subjEl.textContent = analysis.detected_subject || "Non-plant subject";
  const confEl = document.getElementById("non-crop-conf");
  if (confEl) {
    confEl.textContent = fromGemini
      ? `AI Subject Confidence: ${Number(analysis.confidence || 0).toFixed(0)}% • Crop disease report skipped`
      : `Local Spatial/YCbCr ML (${analysis.model_used || "local-ml"}): ${Number(analysis.confidence || 0).toFixed(0)}% • Add free Gemini key for full object naming`;
  }
  const sumEl = document.getElementById("non-crop-summary");
  if (sumEl) sumEl.textContent = analysis.summary || "This image does not appear to show a plant or crop leaf.";
  const tipsEl = document.getElementById("non-crop-tips");
  if (tipsEl) tipsEl.textContent = analysis.prevention || analysis.organic_care || "Upload a close-up photo of a single plant leaf in natural daylight.";
}

function renderGeminiPlantReport(analysis, fromGemini = true) {
  const resultsContainer = document.getElementById("diagnosis-results");
  const nonCropBox = document.getElementById("non-crop-notice");
  const emptyPlaceholder = document.getElementById("diagnosis-empty-placeholder");
  if (emptyPlaceholder) emptyPlaceholder.classList.add("hidden");
  if (nonCropBox) nonCropBox.classList.add("hidden");
  if (!resultsContainer) return;
  resultsContainer.classList.remove("hidden");

  const engineBadge = document.getElementById("res-engine-badge");
  if (engineBadge) {
    engineBadge.textContent = fromGemini
      ? `Gemini Vision (${analysis.model_used || "AI"})`
      : `Local ML (${analysis.model_used || "local-ml"})`;
    engineBadge.className = "px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-800 border border-emerald-300";
    engineBadge.classList.remove("hidden");
  }

  const detectedWrap = document.getElementById("res-detected-wrap");
  const detectedSubjectEl = document.getElementById("res-detected-subject");
  if (detectedWrap && detectedSubjectEl) {
    detectedSubjectEl.textContent = analysis.detected_subject || analysis.crop || "Plant foliage";
    detectedWrap.classList.remove("hidden");
  }

  const conf = Math.max(0, Math.min(100, Number(analysis.confidence || 85)));
  document.getElementById("res-crop-name").textContent = analysis.crop || "Crop Foliage";
  document.getElementById("res-disease-name").textContent = analysis.disease || "Healthy Foliage";
  document.getElementById("res-pathogen").textContent = analysis.pathogen || "None detected";
  document.getElementById("res-severity").textContent = analysis.severity || "Healthy (Level 0)";
  document.getElementById("res-metric-label").textContent = fromGemini
    ? "Gemini Vision Diagnostic Confidence:"
    : "Local ML Classification Confidence:";
  document.getElementById("res-conf-val").textContent = `${conf.toFixed(1)}%`;
  document.getElementById("res-conf-bar").style.width = `${Math.max(4, conf).toFixed(1)}%`;
  document.getElementById("res-engine-footnote").textContent = fromGemini
    ? `Verified botanical image via Google Gemini Vision (${analysis.model_used || "gemini"}). Always confirm critical field treatments with an agronomist.`
    : `Classified offline via ${analysis.model_used || "local-exg-spatial-classifier"} (no external API used). Connect free Gemini key above for species-level confirmation.`;

  document.getElementById("res-symptoms").textContent = analysis.summary || "Visual plant inspection completed.";
  document.getElementById("res-organic").textContent = analysis.organic_care || "Continue balanced scouting and clean canopy management.";
  document.getElementById("res-chemical").textContent = analysis.agronomist_advice || "Confirm diagnosis with a local agronomist before applying pesticides or fungicides.";
  document.getElementById("res-prevention").textContent = analysis.prevention || "Inspect leaf undersides regularly and avoid overhead evening watering.";

  const sevBadge = document.getElementById("res-severity-badge");
  if (sevBadge) {
    const sevText = String(analysis.severity || "");
    sevBadge.textContent = sevText || "AI Verified";
    if (sevText.includes("High")) {
      sevBadge.className = "px-2.5 py-1 rounded-full text-xs font-semibold bg-red-100 text-red-800 border border-red-300";
    } else if (sevText.includes("Moderate") || sevText.includes("Low (Level 1") || sevText.includes("Level 2")) {
      sevBadge.className = "px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-100 text-amber-800 border border-amber-300";
    } else {
      sevBadge.className = "px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800 border border-emerald-300";
    }
  }
}

function renderDiagnosticAssessment(profile, stressedPct, darkPct) {
  const resultsContainer = document.getElementById("diagnosis-results");
  const nonCropBox = document.getElementById("non-crop-notice");
  if (nonCropBox) nonCropBox.classList.add("hidden");
  if (!resultsContainer) return;

  const emptyPlaceholder = document.getElementById("diagnosis-empty-placeholder");
  if (emptyPlaceholder) emptyPlaceholder.classList.add("hidden");

  resultsContainer.classList.remove("hidden");

  const engineBadge = document.getElementById("res-engine-badge");
  if (engineBadge) {
    engineBadge.textContent = "Offline RGB Heuristic";
    engineBadge.className = "px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-300";
    engineBadge.classList.remove("hidden");
  }
  const detectedWrap = document.getElementById("res-detected-wrap");
  if (detectedWrap) detectedWrap.classList.add("hidden");

  document.getElementById("res-crop-name").textContent = profile.crop;
  document.getElementById("res-disease-name").textContent = profile.disease;
  document.getElementById("res-pathogen").textContent = profile.pathogen;
  document.getElementById("res-severity").textContent = profile.severity;
  document.getElementById("res-metric-label").textContent = "Measured Stressed Pixel Ratio (RGB Heuristic):";
  document.getElementById("res-conf-val").textContent = `${stressedPct.toFixed(1)}% (dark: ${Number(darkPct || 0).toFixed(1)}%)`;
  document.getElementById("res-conf-bar").style.width = `${Math.max(4, stressedPct).toFixed(1)}%`;
  document.getElementById("res-engine-footnote").textContent =
    "Unvalidated RGB colour-threshold screening heuristic (offline fallback). Connect Gemini AI above for real leaf/species identification.";

  document.getElementById("res-symptoms").textContent = profile.symptoms;
  document.getElementById("res-organic").textContent = profile.organicTreatment;
  document.getElementById("res-chemical").textContent = profile.chemicalTreatment;
  document.getElementById("res-prevention").textContent = profile.prevention;

  const sevBadge = document.getElementById("res-severity-badge");
  if (sevBadge) {
    sevBadge.textContent = profile.severity.includes("High")
      ? "High Stress"
      : (profile.severity.includes("Moderate") || profile.severity.includes("Level 2") ? "Moderate Stress" : "Low Stress");
    if (profile.severity.includes("High")) {
      sevBadge.className = "px-2.5 py-1 rounded-full text-xs font-semibold bg-red-100 text-red-800 border border-red-300";
    } else if (profile.severity.includes("Moderate") || profile.severity.includes("Level 2")) {
      sevBadge.className = "px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-100 text-amber-800 border border-amber-300";
    } else {
      sevBadge.className = "px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800 border border-emerald-300";
    }
  }
}

// Quick Local Canvas Samples (100% Offline Compatible)
function loadPredefinedSample(index) {
  const canvas = document.createElement("canvas");
  canvas.width = 400;
  canvas.height = 400;
  const ctx = canvas.getContext("2d");

  ctx.fillStyle = "#030712";
  ctx.fillRect(0, 0, 400, 400);

  ctx.beginPath();
  ctx.ellipse(200, 200, 150, 95, Math.PI / 4, 0, 2 * Math.PI);
  ctx.fillStyle = (index === 0) ? "#65a30d" : (index === 1 ? "#4d7c0f" : "#22c55e");
  ctx.fill();

  ctx.strokeStyle = "#14532d";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(90, 310);
  ctx.lineTo(310, 90);
  ctx.stroke();

  if (index === 0) { // Early blight concentric target lesions
    const lesions = [
      { x: 165, y: 165, r: 34 },
      { x: 240, y: 215, r: 26 },
      { x: 185, y: 245, r: 20 }
    ];
    lesions.forEach(({ x, y, r }) => {
      ctx.fillStyle = "#eab308";
      ctx.beginPath();
      ctx.arc(x, y, r, 0, 2 * Math.PI);
      ctx.fill();

      ctx.fillStyle = "#78350f";
      ctx.beginPath();
      ctx.arc(x, y, r * 0.72, 0, 2 * Math.PI);
      ctx.fill();

      ctx.fillStyle = "#451a03";
      ctx.beginPath();
      ctx.arc(x, y, r * 0.38, 0, 2 * Math.PI);
      ctx.fill();
    });
  } else if (index === 1) { // Late blight irregular dark water-soaked lesions
    ctx.fillStyle = "#3f3f46";
    ctx.beginPath();
    ctx.ellipse(180, 175, 65, 45, Math.PI / 6, 0, 2 * Math.PI);
    ctx.fill();

    ctx.fillStyle = "#44403c";
    ctx.beginPath();
    ctx.ellipse(245, 225, 48, 34, -Math.PI / 5, 0, 2 * Math.PI);
    ctx.fill();
  }

  const sampleUrl = canvas.toDataURL("image/jpeg", 0.9);
  displayImagePreview(sampleUrl);

  const badge = document.getElementById("mobile-source-badge");
  if (badge) badge.classList.add("hidden");

  runAnalysisPipeline(sampleUrl, { isBuiltInSample: true });
}
