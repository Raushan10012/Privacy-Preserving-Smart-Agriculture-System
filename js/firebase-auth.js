import { initializeApp } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-app.js";
import {
  getAuth, onAuthStateChanged, signInWithEmailAndPassword,
  createUserWithEmailAndPassword, signInWithPopup, GoogleAuthProvider,
  signOut, updateProfile, sendPasswordResetEmail
} from "https://www.gstatic.com/firebasejs/10.14.1/firebase-auth.js";

const firebaseConfig = {
  apiKey: "AIzaSyAfgJhxnNeTy5KmSvv9GztiWGQRNmxGra8",
  authDomain: "smart-agri-a0b4b.firebaseapp.com",
  projectId: "smart-agri-a0b4b",
  storageBucket: "smart-agri-a0b4b.firebasestorage.app",
  messagingSenderId: "899120079667",
  appId: "1:899120079667:web:edf78e75b9cc06f1b7d446"
};

const LOCAL_DEMO_KEY = "agri_local_demo_auth";
const PROTECTED_PAGES = [
  "dashboard.html",
  "device-manager.html",
  "disease-detection.html",
  "telemetry.html",
  "federated-learning.html"
];

window.__agriAuthLoaded = true;

const app = initializeApp(firebaseConfig);
const auth = getAuth(app);

function currentPageName() {
  const path = (location.pathname || "").replace(/\\/g, "/");
  const seg = path.split("/").filter(Boolean).pop() || "index.html";
  return seg;
}

function isLoginPage() {
  return currentPageName() === "login.html";
}

function isProtectedPage() {
  return PROTECTED_PAGES.includes(currentPageName());
}

function showPage(user) {
  window.__agriAuthResolved = true;
  document.documentElement.classList.remove("auth-pending");
  window.dispatchEvent(new CustomEvent("agri-auth-ready", { detail: user || null }));
}

window.agriAuth = {
  auth,
  user: null,
  authInitialized: false,
  isDemoMode: () => localStorage.getItem(LOCAL_DEMO_KEY) === "1",
  login: async (email, pw) => {
    localStorage.removeItem(LOCAL_DEMO_KEY);
    return signInWithEmailAndPassword(auth, email, pw);
  },
  signup: async (name, email, pw) => {
    localStorage.removeItem(LOCAL_DEMO_KEY);
    const cred = await createUserWithEmailAndPassword(auth, email, pw);
    if (name) await updateProfile(cred.user, { displayName: name });
    return cred;
  },
  google: async () => {
    localStorage.removeItem(LOCAL_DEMO_KEY);
    return signInWithPopup(auth, new GoogleAuthProvider());
  },
  demoLogin: () => {
    localStorage.setItem(LOCAL_DEMO_KEY, "1");
    window.location.replace("dashboard.html");
  },
  reset: (email) => sendPasswordResetEmail(auth, email),
  logout: async () => {
    localStorage.removeItem(LOCAL_DEMO_KEY);
    try { await signOut(auth); } catch (e) {}
    window.agriAuth.user = null;
    // Clear auth history trace & replace so Browser Back cannot restore dashboard state
    window.location.replace("login.html");
  },
  getToken: () => (auth.currentUser ? auth.currentUser.getIdToken() : Promise.resolve(null))
};

function enforceAuthState(user) {
  window.agriAuth.user = user;
  window.agriAuth.authInitialized = true;
  const hasDemo = localStorage.getItem(LOCAL_DEMO_KEY) === "1";

  if (isProtectedPage() && !user && !hasDemo) {
    document.documentElement.classList.add("auth-pending");
    window.location.replace("login.html");
    return;
  }

  if (isLoginPage() && (user || hasDemo)) {
    window.location.replace("dashboard.html");
    return;
  }

  showPage(user);
}

onAuthStateChanged(auth, (user) => {
  enforceAuthState(user);
});

// Prevent Browser Back (bfcache) from restoring a protected page after sign out
window.addEventListener("pageshow", (event) => {
  const hasDemo = localStorage.getItem(LOCAL_DEMO_KEY) === "1";
  const currentUser = auth.currentUser;
  if (isProtectedPage() && !currentUser && !hasDemo) {
    document.documentElement.classList.add("auth-pending");
    if (event.persisted || window.agriAuth.authInitialized) {
      window.location.replace("login.html");
    }
  } else if (isLoginPage() && !currentUser && !hasDemo) {
    window.agriAuth.user = null;
  }
});