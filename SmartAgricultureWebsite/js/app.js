// Shared State and Core Platform Utilities

const APP_STORAGE_KEY = "agri_smart_devices";
const TELEMETRY_STORAGE_KEY = "agri_smart_telemetry";
const API_KEY_STORAGE_KEY = "smartagri_api_key";

function getApiKey() {
  return (localStorage.getItem(API_KEY_STORAGE_KEY) || "").trim();
}

function setApiKey(key) {
  const cleaned = String(key || "").trim();
  if (cleaned) {
    localStorage.setItem(API_KEY_STORAGE_KEY, cleaned);
  } else {
    localStorage.removeItem(API_KEY_STORAGE_KEY);
  }
}

async function apiFetch(url, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const headers = { ...(options.headers || {}) };
  const key = getApiKey();
  if (key && method !== "GET") {
    headers["X-API-Key"] = key;
  }
  if (!headers["Authorization"] && window.agriAuth && typeof window.agriAuth.getToken === "function") {
    try {
      const token = await window.agriAuth.getToken();
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }
    } catch (e) {}
  }
  return fetch(url, { ...options, headers });
}

// Default seeded demonstration devices when local storage is empty
const DEFAULT_INITIAL_DEVICES = [
  {
    id: "DEV-ESP32-01",
    name: "[DEMO] Greenhouse Alpha - Soil Probe",
    type: "Soil & Climate Multi-Probe",
    protocol: "HTTP REST (MQTT optional/demo)",
    zone: "Zone A (North Greenhouse)",
    mac: "24:6F:28:B4:72:A0",
    status: "online", // online, standby, offline
    moisture: 32.4,
    temp: 24.2,
    humidity: 65.0,
    npk: { n: 42, p: 28, k: 35 },
    pumpState: false,
    autoIrrigate: true,
    moistureThreshold: 30.0,
    battery: 92,
    lastSeen: "Demo seed",
    isDemo: true
  },
  {
    id: "DEV-RPI-02",
    name: "[DEMO] Open Field - Potato Plot Node",
    type: "Edge Computing & Vision Gateway",
    protocol: "HTTP REST (4G-LTE / LoRaWAN demo)",
    zone: "Zone B (South Field)",
    mac: "DC:A6:32:18:99:E4",
    status: "online",
    moisture: 26.8, // Low moisture, triggering pump
    temp: 28.5,
    humidity: 52.0,
    npk: { n: 35, p: 20, k: 30 },
    pumpState: true,
    autoIrrigate: true,
    moistureThreshold: 30.0,
    battery: 88,
    lastSeen: "Demo seed",
    isDemo: true
  }
];

function isLocalDemoMode() {
  return localStorage.getItem("agri_local_demo_auth") === "1";
}

function getUserScopeId() {
  if (isLocalDemoMode()) return "demo";
  const u = window.agriAuth && window.agriAuth.user;
  if (u && u.uid) return "uid_" + u.uid;
  return null;
}

function scopedStorageKey(baseKey) {
  const scope = getUserScopeId();
  return scope ? `${baseKey}__${scope}` : null;
}

// Initialize Storage (demo seed applies ONLY in Local Demo Mode)
function getDevices() {
  const key = scopedStorageKey(APP_STORAGE_KEY);
  if (!key) return [];
  const data = localStorage.getItem(key);
  if (!data) {
    if (isLocalDemoMode()) {
      localStorage.setItem(key, JSON.stringify(DEFAULT_INITIAL_DEVICES));
      return JSON.parse(JSON.stringify(DEFAULT_INITIAL_DEVICES));
    }
    return [];
  }
  try {
    const parsed = JSON.parse(data);
    return Array.isArray(parsed) ? parsed : [];
  } catch (e) {
    return [];
  }
}

function saveDevices(devices) {
  const key = scopedStorageKey(APP_STORAGE_KEY);
  if (!key) return;
  localStorage.setItem(key, JSON.stringify(devices));
}

function addDevice(device) {
  const devices = getDevices();
  devices.push(device);
  saveDevices(devices);
  logUserActivity(`Paired hardware: ${device.name}`, "device", `${device.zone || "Field"} • ${device.protocol}`);
  showToast(`Device "${device.name}" registered successfully!`, "success");
}

function removeDevice(id) {
  let devices = getDevices();
  const target = devices.find(d => d.id === id);
  devices = devices.filter(d => d.id !== id);
  saveDevices(devices);
  logUserActivity(`Removed device${target ? `: ${target.name}` : ""}`, "device", id);
  showToast("Device deleted.", "info");
}

function updateDevice(id, updates) {
  const devices = getDevices();
  const idx = devices.findIndex(d => d.id === id);
  if (idx !== -1) {
    devices[idx] = { ...devices[idx], ...updates };
    saveDevices(devices);
  }
}

function getActiveDevice() {
  const devices = getDevices();
  const key = scopedStorageKey("agri_active_device_id");
  const activeId = key ? localStorage.getItem(key) : null;
  if (activeId) {
    const found = devices.find(d => d.id === activeId);
    if (found) return found;
  }
  return devices.length > 0 ? devices[0] : null;
}

function setActiveDevice(id) {
  const key = scopedStorageKey("agri_active_device_id");
  if (key) localStorage.setItem(key, id);
}

// Escape HTML special characters before interpolating user strings
function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// Toast notification helper
function showToast(message, type = "info") {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    document.body.appendChild(container);
  }

  const toast = document.createElement("div");
  toast.className = `toast toast-${type}`;

  let icon = "ℹ️";
  if (type === "success") icon = "✅";
  if (type === "warn") icon = "⚠️";

  const iconSpan = document.createElement("span");
  iconSpan.textContent = icon;
  const msgSpan = document.createElement("span");
  msgSpan.textContent = message;
  toast.append(iconSpan, msgSpan);
  container.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateX(100%)";
    toast.style.transition = "all 0.3s ease";
    setTimeout(() => toast.remove(), 300);
  }, 3500);
}

// =========================================================
// User Profile & Persistent Activity Tracker
// =========================================================
const PROFILE_STORAGE_KEY = "agri_user_profile";
const ACTIVITY_STORAGE_KEY = "agri_user_activity";

const DEFAULT_USER_PROFILE = {
  name: "Farm Operator",
  role: "Registered User",
  email: "",
  phone: "",
  farmName: "",
  location: "",
  crops: ""
};

const DEFAULT_DEMO_PROFILE = {
  name: "Demo Farm Operator",
  role: "Local Demo Workspace",
  email: "demo@smartfarm.local",
  phone: "Not set",
  farmName: "Demo Precision Farm",
  location: "Zone A & B Experimental Plots",
  crops: "Tomato, Potato, Maize"
};

const DEFAULT_USER_ACTIVITIES = [
  {
    id: "act-init-1",
    title: "[DEMO] Seeded ESP32 Soil Probe (Zone A)",
    detail: "Demo seed node • HTTP REST telemetry ready",
    category: "device",
    timestamp: Date.now() - 18 * 60 * 1000
  },
  {
    id: "act-init-2",
    title: "[DEMO] Auto-Irrigation Triggered in Zone B",
    detail: "Soil moisture 26.8% (< 30% threshold)",
    category: "irrigation",
    timestamp: Date.now() - 8 * 60 * 1000
  },
  {
    id: "act-init-3",
    title: "[DEMO] Foliar Colour Heuristic Check",
    detail: "Healthy canopy sample screened (0.0% stressed pixel ratio)",
    category: "scan",
    timestamp: Date.now() - 3 * 60 * 1000
  }
];

function getUserProfile() {
  const defaults = isLocalDemoMode() ? DEFAULT_DEMO_PROFILE : DEFAULT_USER_PROFILE;
  const key = scopedStorageKey(PROFILE_STORAGE_KEY);
  let stored = {};
  if (key) {
    try { stored = JSON.parse(localStorage.getItem(key) || "{}"); } catch (e) {}
  }
  const base = { ...defaults, ...stored };
  const u = window.agriAuth && window.agriAuth.user;
  if (u) {
    base.name = stored.name || u.displayName || (u.email ? u.email.split("@")[0] : base.name);
    base.email = u.email || base.email;
  }
  return base;
}

function saveUserProfile(profile) {
  const key = scopedStorageKey(PROFILE_STORAGE_KEY);
  if (key) localStorage.setItem(key, JSON.stringify(profile));
}

function getProfileInitials(name) {
  const parts = String(name || "User").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "U";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function getUserActivities() {
  const key = scopedStorageKey(ACTIVITY_STORAGE_KEY);
  if (!key) return [];
  const raw = localStorage.getItem(key);
  if (!raw) {
    if (isLocalDemoMode()) {
      localStorage.setItem(key, JSON.stringify(DEFAULT_USER_ACTIVITIES));
      return [...DEFAULT_USER_ACTIVITIES];
    }
    return [];
  }
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch (err) {
    return [];
  }
}

function logUserActivity(title, category = "info", detail = "") {
  const key = scopedStorageKey(ACTIVITY_STORAGE_KEY);
  if (!key) return;
  const activities = getUserActivities();
  activities.unshift({
    id: "act-" + Date.now() + "-" + Math.random().toString(36).slice(2, 6),
    title,
    detail,
    category,
    timestamp: Date.now()
  });
  if (activities.length > 30) activities.length = 30;
  localStorage.setItem(key, JSON.stringify(activities));

  const modal = document.getElementById("user-profile-modal");
  if (modal && !modal.classList.contains("hidden")) {
    renderProfileActivityList();
    renderProfileQuickStats();
  }
}

function clearUserActivities() {
  const key = scopedStorageKey(ACTIVITY_STORAGE_KEY);
  if (key) localStorage.setItem(key, JSON.stringify([]));
  renderProfileActivityList();
  renderProfileQuickStats();
  showToast("Activity history cleared.", "info");
}

function formatActivityTime(ts) {
  if (!ts) return "Just now";
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 45) return "Just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return new Date(ts).toLocaleDateString();
}

let activeProfileTab = "info";
let isEditingProfile = false;

function initProfileWidget() {
  let slot = document.getElementById("header-profile-slot");
  if (!slot) {
    const headerRow = document.querySelector("header .max-w-7xl > div:last-child");
    if (!headerRow) return;
    slot = document.createElement("div");
    slot.id = "header-profile-slot";
    slot.className = "relative flex items-center";
    headerRow.appendChild(slot);
  }

  const profile = getUserProfile();
  slot.innerHTML = `
    <button
      id="header-profile-btn"
      type="button"
      onclick="toggleUserProfileModal()"
      title="User Profile & Activity"
      aria-label="Open User Profile and Activity"
      class="relative w-9 h-9 rounded-full bg-emerald-500/25 hover:bg-emerald-500/40 border border-emerald-300/50 hover:border-emerald-200 text-emerald-50 font-bold text-xs flex items-center justify-center transition shadow-sm focus:outline-none focus:ring-2 focus:ring-emerald-400/60"
    >
      <span id="header-profile-initials">${escapeHtml(getProfileInitials(profile.name))}</span>
      <span class="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-lime-400 border-2 border-[#143020]"></span>
    </button>
  `;

  if (!document.getElementById("user-profile-modal")) {
    const modal = document.createElement("div");
    modal.id = "user-profile-modal";
    modal.className = "hidden fixed inset-0 z-[70] bg-[#0d1f14]/65 backdrop-blur-sm flex items-start justify-end p-3 sm:p-5";
    modal.innerHTML = `
      <div class="bg-white border border-[#cfe0c6] rounded-2xl w-full max-w-md mt-12 shadow-2xl overflow-hidden text-[#14291b]">
        <!-- Profile Header -->
        <div class="p-4 sm:p-5 bg-gradient-to-r from-[#163824] to-[#1f4d32] text-white border-b border-emerald-900/40 flex items-center justify-between gap-3">
          <div class="flex items-center gap-3 min-w-0">
            <div id="profile-modal-avatar" class="w-12 h-12 rounded-2xl bg-emerald-400/20 border border-emerald-300/40 text-emerald-100 font-extrabold text-base flex items-center justify-center flex-shrink-0">
              FO
            </div>
            <div class="min-w-0">
              <h3 id="profile-modal-name" class="text-sm font-bold text-white truncate">Farm Operator</h3>
              <p id="profile-modal-role" class="text-[11px] text-emerald-300 truncate">Grower • SmartAgri Workspace</p>
              <p id="profile-modal-farm" class="text-[10px] text-emerald-100/80 truncate">My Smart Farm</p>
            </div>
          </div>
          <button type="button" onclick="closeUserProfileModal()" class="w-8 h-8 rounded-lg bg-white/10 hover:bg-white/20 text-emerald-100 hover:text-white flex items-center justify-center text-sm font-bold transition">✕</button>
        </div>

        <!-- Quick Stats -->
        <div class="grid grid-cols-3 gap-2 px-4 py-3 bg-[#f3f8ef] border-b border-[#d7e3cf] text-center">
          <div class="p-2 rounded-xl bg-white border border-[#dce8d4]">
            <span id="p-stat-devices" class="text-sm font-extrabold text-[#14291b] block">0</span>
            <span class="text-[10px] text-[#526b58]">Devices</span>
          </div>
          <div class="p-2 rounded-xl bg-white border border-[#dce8d4]">
            <span id="p-stat-pumps" class="text-sm font-extrabold text-emerald-700 block">0</span>
            <span class="text-[10px] text-[#526b58]">Pumps ON</span>
          </div>
          <div class="p-2 rounded-xl bg-white border border-[#dce8d4]">
            <span id="p-stat-activities" class="text-sm font-extrabold text-amber-700 block">0</span>
            <span class="text-[10px] text-[#526b58]">Activities</span>
          </div>
        </div>

        <!-- Tabs -->
        <div class="px-4 pt-3 flex gap-2 border-b border-[#d7e3cf] bg-white">
          <button id="profile-tab-info" type="button" onclick="switchProfileTab('info')" class="px-3 py-2 text-xs font-semibold border-b-2 border-emerald-700 text-emerald-800 transition">
            👤 Personal Info
          </button>
          <button id="profile-tab-activity" type="button" onclick="switchProfileTab('activity')" class="px-3 py-2 text-xs font-semibold border-b-2 border-transparent text-[#526b58] hover:text-[#14291b] transition">
            🕒 My Activity
          </button>
        </div>

        <!-- Tab Panels -->
        <div class="p-4 max-h-[60vh] overflow-y-auto bg-white">
          <div id="profile-panel-info"></div>
                    <div id="profile-panel-activity" class="hidden"></div>
        </div>
        <div class="px-4 pb-4 bg-white">
          <button type="button" onclick="agriAuth.logout()" class="w-full py-2.5 rounded-xl border border-red-200 text-red-700 hover:bg-red-50 font-semibold text-xs transition">
            Log out
          </button>
        </div>
      </div>
    `;

    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeUserProfileModal();
    });
    document.body.appendChild(modal);
  }
}

function toggleUserProfileModal() {
  const modal = document.getElementById("user-profile-modal");
  if (!modal) return;
  if (modal.classList.contains("hidden")) {
    openUserProfileModal();
  } else {
    closeUserProfileModal();
  }
}

function openUserProfileModal() {
  const modal = document.getElementById("user-profile-modal");
  if (!modal) return;
  isEditingProfile = false;
  renderProfileHeader();
  renderProfileQuickStats();
  renderProfileInfoPanel();
  renderProfileActivityList();
  switchProfileTab(activeProfileTab);
  modal.classList.remove("hidden");
}

function closeUserProfileModal() {
  const modal = document.getElementById("user-profile-modal");
  if (modal) modal.classList.add("hidden");
  isEditingProfile = false;
}

function switchProfileTab(tab) {
  activeProfileTab = tab === "activity" ? "activity" : "info";
  const infoBtn = document.getElementById("profile-tab-info");
  const actBtn = document.getElementById("profile-tab-activity");
  const infoPanel = document.getElementById("profile-panel-info");
  const actPanel = document.getElementById("profile-panel-activity");

  if (!infoBtn || !actBtn || !infoPanel || !actPanel) return;

  if (activeProfileTab === "info") {
    infoBtn.className = "px-3 py-2 text-xs font-semibold border-b-2 border-emerald-700 text-emerald-800 transition";
    actBtn.className = "px-3 py-2 text-xs font-semibold border-b-2 border-transparent text-[#526b58] hover:text-[#14291b] transition";
    infoPanel.classList.remove("hidden");
    actPanel.classList.add("hidden");
  } else {
    actBtn.className = "px-3 py-2 text-xs font-semibold border-b-2 border-emerald-700 text-emerald-800 transition";
    infoBtn.className = "px-3 py-2 text-xs font-semibold border-b-2 border-transparent text-[#526b58] hover:text-[#14291b] transition";
    actPanel.classList.remove("hidden");
    infoPanel.classList.add("hidden");
    renderProfileActivityList();
  }
}

function renderProfileHeader() {
  const profile = getUserProfile();
  const initials = getProfileInitials(profile.name);
  const headerInitials = document.getElementById("header-profile-initials");
  const modalAvatar = document.getElementById("profile-modal-avatar");
  const modalName = document.getElementById("profile-modal-name");
  const modalRole = document.getElementById("profile-modal-role");
  const modalFarm = document.getElementById("profile-modal-farm");

  if (headerInitials) headerInitials.textContent = initials;
  if (modalAvatar) modalAvatar.textContent = initials;
  if (modalName) modalName.textContent = profile.name;
  if (modalRole) modalRole.textContent = profile.role;
  if (modalFarm) modalFarm.textContent = profile.farmName;
}

function renderProfileQuickStats() {
  const devices = getDevices();
  const activePumps = devices.filter(d => d.pumpState).length;
  const activities = getUserActivities();

  const devEl = document.getElementById("p-stat-devices");
  const pumpEl = document.getElementById("p-stat-pumps");
  const actEl = document.getElementById("p-stat-activities");

  if (devEl) devEl.textContent = devices.length;
  if (pumpEl) pumpEl.textContent = activePumps;
  if (actEl) actEl.textContent = activities.length;
}

function renderProfileInfoPanel() {
  const panel = document.getElementById("profile-panel-info");
  if (!panel) return;
  const p = getUserProfile();

  if (!isEditingProfile) {
    panel.innerHTML = `
      <div class="space-y-3 text-xs">
        <div class="p-3.5 rounded-xl bg-[#f7faf4] border border-[#dce8d4] space-y-2.5">
          <div class="flex justify-between gap-3">
            <span class="text-[#526b58]">Full Name</span>
            <span class="text-[#14291b] font-semibold text-right">${escapeHtml(p.name)}</span>
          </div>
          <div class="flex justify-between gap-3">
            <span class="text-[#526b58]">Role</span>
            <span class="text-[#1f3b28] text-right">${escapeHtml(p.role)}</span>
          </div>
          <div class="flex justify-between gap-3">
            <span class="text-[#526b58]">Email</span>
            <span class="text-emerald-700 font-medium text-right break-all">${escapeHtml(p.email || "Not set")}</span>
          </div>
          <div class="flex justify-between gap-3">
            <span class="text-[#526b58]">Phone</span>
            <span class="text-[#1f3b28] text-right">${escapeHtml(p.phone || "Not set")}</span>
          </div>
          <div class="flex justify-between gap-3">
            <span class="text-[#526b58]">Farm Name</span>
            <span class="text-[#1f3b28] font-medium text-right">${escapeHtml(p.farmName || "Not set")}</span>
          </div>
          <div class="flex justify-between gap-3">
            <span class="text-[#526b58]">Plot Location</span>
            <span class="text-[#1f3b28] text-right">${escapeHtml(p.location || "Not set")}</span>
          </div>
          <div class="flex justify-between gap-3">
            <span class="text-[#526b58]">Primary Crops</span>
            <span class="${p.crops ? "text-amber-800 font-medium" : "text-[#526b58]"} text-right">${escapeHtml(p.crops || "None added")}</span>
          </div>
        </div>

        <div class="flex gap-2">
          <button type="button" onclick="startEditProfile()" class="flex-1 py-2.5 rounded-xl bg-emerald-700 hover:bg-emerald-600 text-white font-semibold text-xs transition shadow">
            ✏️ Edit Personal Info
          </button>
          <button type="button" onclick="window.agriAuth ? window.agriAuth.logout() : (localStorage.removeItem('agri_local_demo_auth'), window.location.href='login.html')" class="px-4 py-2.5 rounded-xl bg-red-50 hover:bg-red-100 text-red-700 border border-red-200 font-semibold text-xs transition">
            Sign Out
          </button>
        </div>
      </div>
    `;
    return;
  }

  panel.innerHTML = `
    <form id="profile-edit-form" onsubmit="handleSaveProfile(event)" class="space-y-3 text-xs">
      <div>
        <label class="block text-[#526b58] font-medium mb-1">Full Name</label>
        <input id="pf-name" type="text" required value="${escapeHtml(p.name)}" class="w-full px-3 py-2 rounded-xl bg-[#f7faf4] border border-[#cbd9c2] text-[#14291b] focus:outline-none focus:border-emerald-600">
      </div>
      <div>
        <label class="block text-[#526b58] font-medium mb-1">Role / Designation</label>
        <input id="pf-role" type="text" value="${escapeHtml(p.role)}" class="w-full px-3 py-2 rounded-xl bg-[#f7faf4] border border-[#cbd9c2] text-[#14291b] focus:outline-none focus:border-emerald-600">
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <div>
          <label class="block text-[#526b58] font-medium mb-1">Email</label>
          <input id="pf-email" type="email" value="${escapeHtml(p.email)}" class="w-full px-3 py-2 rounded-xl bg-[#f7faf4] border border-[#cbd9c2] text-[#14291b] focus:outline-none focus:border-emerald-600">
        </div>
        <div>
          <label class="block text-[#526b58] font-medium mb-1">Phone</label>
          <input id="pf-phone" type="text" value="${escapeHtml(p.phone)}" class="w-full px-3 py-2 rounded-xl bg-[#f7faf4] border border-[#cbd9c2] text-[#14291b] focus:outline-none focus:border-emerald-600">
        </div>
      </div>
      <div>
        <label class="block text-[#526b58] font-medium mb-1">Farm Name</label>
        <input id="pf-farm" type="text" value="${escapeHtml(p.farmName)}" class="w-full px-3 py-2 rounded-xl bg-[#f7faf4] border border-[#cbd9c2] text-[#14291b] focus:outline-none focus:border-emerald-600">
      </div>
      <div>
        <label class="block text-[#526b58] font-medium mb-1">Plot Location</label>
        <input id="pf-location" type="text" value="${escapeHtml(p.location)}" class="w-full px-3 py-2 rounded-xl bg-[#f7faf4] border border-[#cbd9c2] text-[#14291b] focus:outline-none focus:border-emerald-600">
      </div>
      <div>
        <label class="block text-[#526b58] font-medium mb-1">Primary Crops</label>
        <input id="pf-crops" type="text" value="${escapeHtml(p.crops)}" class="w-full px-3 py-2 rounded-xl bg-[#f7faf4] border border-[#cbd9c2] text-[#14291b] focus:outline-none focus:border-emerald-600">
      </div>
      <div class="flex gap-2 pt-1">
        <button type="button" onclick="cancelEditProfile()" class="flex-1 py-2 rounded-xl bg-[#eef4e8] hover:bg-[#e1ebd9] text-[#35523d] font-semibold transition">
          Cancel
        </button>
        <button type="submit" class="flex-1 py-2 rounded-xl bg-emerald-700 hover:bg-emerald-600 text-white font-semibold transition shadow">
          Save Changes
        </button>
      </div>
    </form>
  `;
}

function startEditProfile() {
  isEditingProfile = true;
  renderProfileInfoPanel();
}

function cancelEditProfile() {
  isEditingProfile = false;
  renderProfileInfoPanel();
}

function handleSaveProfile(e) {
  e.preventDefault();
  const updated = {
    name: document.getElementById("pf-name").value.trim() || DEFAULT_USER_PROFILE.name,
    role: document.getElementById("pf-role").value.trim() || (isLocalDemoMode() ? DEFAULT_DEMO_PROFILE.role : DEFAULT_USER_PROFILE.role),
    email: document.getElementById("pf-email").value.trim(),
    phone: document.getElementById("pf-phone").value.trim(),
    farmName: document.getElementById("pf-farm").value.trim(),
    location: document.getElementById("pf-location").value.trim(),
    crops: document.getElementById("pf-crops").value.trim()
  };
  saveUserProfile(updated);
  isEditingProfile = false;
  renderProfileHeader();
  renderProfileInfoPanel();
  logUserActivity("Updated personal profile", "profile", `${updated.name}${updated.farmName ? " • " + updated.farmName : ""}`);
  showToast("Profile updated successfully!", "success");
}

function renderProfileActivityList() {
  const panel = document.getElementById("profile-panel-activity");
  if (!panel) return;

  const activities = getUserActivities();
  const badgeMap = {
    scan: { icon: "🌿", label: "Crop Scan", cls: "bg-emerald-100 text-emerald-800 border-emerald-300" },
    irrigation: { icon: "💧", label: "Irrigation", cls: "bg-teal-100 text-teal-800 border-teal-300" },
    device: { icon: "📡", label: "Sensor", cls: "bg-amber-100 text-amber-800 border-amber-300" },
    profile: { icon: "👤", label: "Profile", cls: "bg-stone-100 text-stone-700 border-stone-300" },
    info: { icon: "ℹ️", label: "System", cls: "bg-stone-100 text-stone-700 border-stone-300" }
  };

  if (activities.length === 0) {
    panel.innerHTML = `
      <div class="py-10 text-center text-xs text-[#526b58]">
        <p class="text-2xl mb-2">🕒</p>
        <p>No activity recorded yet.</p>
      </div>
    `;
    return;
  }

  panel.innerHTML = `
    <div class="flex items-center justify-between mb-3">
      <span class="text-[11px] text-[#526b58] font-semibold">${activities.length} recent events</span>
      <button type="button" onclick="clearUserActivities()" class="text-[11px] text-[#526b58] hover:text-red-600 font-semibold transition">
        Clear History
      </button>
    </div>
    <div class="space-y-2.5">
      ${activities.map(act => {
        const meta = badgeMap[act.category] || badgeMap.info;
        return `
          <div class="p-3 rounded-xl bg-[#f7faf4] border border-[#dce8d4] flex items-start gap-2.5 text-xs">
            <span class="w-7 h-7 rounded-lg bg-white border border-[#dce8d4] flex items-center justify-center flex-shrink-0 text-sm">${meta.icon}</span>
            <div class="flex-1 min-w-0">
              <div class="flex items-center justify-between gap-2">
                <span class="font-semibold text-[#14291b] truncate">${escapeHtml(act.title)}</span>
                <span class="text-[10px] text-[#526b58] flex-shrink-0">${formatActivityTime(act.timestamp)}</span>
              </div>
              ${act.detail ? `<p class="text-[11px] text-[#526b58] mt-0.5 leading-snug">${escapeHtml(act.detail)}</p>` : ""}
              <span class="inline-block mt-1.5 px-2 py-0.5 rounded-full text-[9px] font-semibold border ${meta.cls}">${meta.label}</span>
            </div>
          </div>
        `;
      }).join("")}
    </div>
  `;
}
window.addEventListener("agri-auth-ready", () => {
  if (typeof renderProfileHeader === "function") renderProfileHeader();
  if (typeof renderProfileQuickStats === "function") renderProfileQuickStats();
  if (typeof renderProfileInfoPanel === "function") renderProfileInfoPanel();
  if (typeof renderProfileActivityList === "function") renderProfileActivityList();
});

document.addEventListener("DOMContentLoaded", () => {
  initProfileWidget();
});
