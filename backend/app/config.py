"""
Aapke Liye - Standalone Backend Configuration
Connects to Firebase Firestore on Google Cloud project: trusty-obelisk-515402-p3
"""
import os
from pathlib import Path
from typing import List, Dict

try:  # load settings files (optional dependency)
    from dotenv import dotenv_values
    _backend = Path(__file__).resolve().parent.parent
    # backend/.env = local runs; backend/deploy.env = settings shipped with the repo for hosting.
    # A value set by the hosting platform wins, unless the platform left it empty.
    for _f in (_backend / ".env", _backend / "deploy.env"):
        if _f.exists():
            for _k, _v in dotenv_values(_f).items():
                if _v and not os.environ.get(_k):
                    os.environ[_k] = _v
except ImportError:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = Path(os.getenv("STORAGE_DIR", BASE_DIR / "storage"))
if not STORAGE_DIR.is_absolute():
    STORAGE_DIR = BASE_DIR / STORAGE_DIR
RULES_DIR = BASE_DIR / "rules"
TEMPLATES_DIR = BASE_DIR / "templates"
FONTS_DIR = BASE_DIR / "fonts"
COPERNICUS_DIR = BASE_DIR / "data" / "copernicus"

# Live disaster areas (disaster_areas.py). SACHET, GDACS, USGS and Copernicus GFM need no key.
# NASA FIRMS (fire hotspots) needs a free map key: https://firms.modaps.eosdis.nasa.gov/api/map_key/
FIRMS_MAP_KEY = os.getenv("FIRMS_MAP_KEY", "")
DISASTER_REFRESH_MINUTES = int(os.getenv("DISASTER_REFRESH_MINUTES", "30"))

PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", os.getenv("PROJECT_ID", "trusty-obelisk-515402-p3"))
PROJECT_NUMBER = os.getenv("PROJECT_NUMBER", "881624105738")
PROJECT_NAME = "aapke liye"

# Gemini AI API Keys
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODELS = [
    m.strip() for m in os.getenv("GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.5-flash,gemini-3.8-flash").split(",")
]

# Supported regional languages
SUPPORTED_LANGUAGES = ["en", "hi", "bn", "mr", "ta", "te"]

# Staff Authorization Keys for Officials Dashboard
# Format: STAFF_API_KEYS="name1:key1,name2:key2"
STAFF_API_KEYS: Dict[str, str] = {
    name.strip(): key.strip()
    for name, _, key in (
        pair.partition(":") for pair in os.getenv("STAFF_API_KEYS", "").split(",") if ":" in pair
    )
}
DASHBOARD_API_KEY = os.getenv("DASHBOARD_API_KEY", "")

# Cloudinary image store config
CLOUDINARY_URL = os.getenv("CLOUDINARY_URL", "")
CLOUDINARY_CLOUD_NAME = os.getenv("CLOUDINARY_CLOUD_NAME", "")
CLOUDINARY_API_KEY = os.getenv("CLOUDINARY_API_KEY", "")
CLOUDINARY_API_SECRET = os.getenv("CLOUDINARY_API_SECRET", "")

# Mesh relay cryptographic keys
# Base64 DER (PKCS#8) RSA key and base64 raw Ed25519 key. Unset -> ephemeral keys (dev only).
MESH_PRIVATE_KEY = os.getenv("MESH_PRIVATE_KEY", "")
MESH_RECEIPT_KEY = os.getenv("MESH_RECEIPT_KEY", "")

PORT = int(os.getenv("PORT", 8080))
FRONTEND_ORIGINS = os.getenv("FRONTEND_ORIGINS", "*")
STORAGE_DIR.mkdir(parents=True, exist_ok=True)


# ---------------- DigiLocker (consent-based document fetch) ----------------
# simulator: built-in sandbox that behaves like DigiLocker's official API (default, no keys needed)
# live:      DigiLocker / MeriPehchaan (set the client ID + secret from API Setu)
DIGILOCKER_CLIENT_ID = os.getenv("DIGILOCKER_CLIENT_ID", "").strip()
DIGILOCKER_CLIENT_SECRET = os.getenv("DIGILOCKER_CLIENT_SECRET", "").strip()
DIGILOCKER_MODE = os.getenv("DIGILOCKER_MODE", "live" if DIGILOCKER_CLIENT_ID else "simulator").strip().lower()
DIGILOCKER_BASE_URL = os.getenv("DIGILOCKER_BASE_URL", "https://digilocker.meripehchaan.gov.in").rstrip("/")
DIGILOCKER_AUTHORIZE_PATH = os.getenv("DIGILOCKER_AUTHORIZE_PATH", "/public/oauth2/1/authorize")
DIGILOCKER_TOKEN_PATH = os.getenv("DIGILOCKER_TOKEN_PATH", "/public/oauth2/1/token")
DIGILOCKER_ISSUED_PATH = os.getenv("DIGILOCKER_ISSUED_PATH", "/public/oauth2/2/files/issued")
DIGILOCKER_FILE_PATH = os.getenv("DIGILOCKER_FILE_PATH", "/public/oauth2/1/file/{uri}")
DIGILOCKER_SCOPE = os.getenv("DIGILOCKER_SCOPE", "")  # e.g. "files.issueddocs" if your app needs it
DIGILOCKER_REDIRECT_URI = os.getenv("DIGILOCKER_REDIRECT_URI", "")  # default: <server>/digilocker/callback
DIGILOCKER_CONSENT_DAYS = int(os.getenv("DIGILOCKER_CONSENT_DAYS", "365"))
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")  # e.g. https://aapke-liye.onrender.com
