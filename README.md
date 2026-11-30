# 🤝 Aapke Liye (आपके लिए) — Final Local Version.

This folder is the complete Aapke Liye app: a **FastAPI backend** (Firebase Firestore + Google Gemini) and a **React frontend**, connected through environment variables. It runs on your own computer, and can be put online on **Render** (see *Deploy on Render* below).

---

## Deploy in one click

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Avasyu-hub/AAPKE-LIE)

Render reads `render.yaml`, builds the `Dockerfile` and takes all settings from `backend/deploy.env`.
It asks for one value, `GOOGLE_CREDENTIALS_JSON` (a Google service-account key), so claims are saved in Firestore.
Cloud Run (Mumbai, faster) does not need it: see [DEPLOY.md](DEPLOY.md).


## 🚀 Key Improvements & Real Implementations

### 1. Database: Firebase Firestore Native
- **Claims Collection (`claims`)**: Stores authentic claim records, claimant identity, normalized phone numbers, multi-category losses (house, crop, livestock, utensils, death ex-gratia), SDRF calculation breakdowns, geo-tagged photo metadata, status transition histories, and audit events.
- **Household Vault Collection (`households`)**: Stores pre-disaster document vaults, Aadhaar/ration card documents, and peace-time baseline property photos.
- **Mesh Envelopes (`mesh_envelopes`)**: Stores carried cryptographic sealed claim envelopes.
- **Mesh Receipts (`mesh_receipts`)**: Stores Ed25519 digitally signed receipts.
- **Audit Logs (`audit_logs`)**: Immutable event logs for DPDP Act compliance.

### 2. Proper ID Generation & Security
- **Official Disaster Claim ID**: `AL-2026-{STATE}-{CODE}` (e.g. `AL-2026-WB-8492`, `AL-2026-OD-3749`).
- **Household Vault ID**: `HH-2026-{CODE}`.
- **Cryptographic Tokens**: 256-bit URL-safe tokens stored as SHA-256 hashes (`X-Claim-Token`, `X-Household-Token`).
- **Staff Access Key**: set via the `STAFF_API_KEYS` env var (`name:key,name:key`) for officials access.

### 3. Real AI Voice-to-Text & Claim Intelligence (Gemini 3.5 Flash)
- **Multilingual Speech Recognition (STT)**: Direct audio note ingestion (WebM, WAV, MP3, OGG, M4A) in 6 Indian languages (**Hindi, Bengali, Marathi, Tamil, Telugu, English**).
- **Automated Field Extraction**: Extracts applicant name, phone, village, district, state, calamity date, disaster type, detailed damage schedule, and vulnerability flags.
- **Dynamic Contextual Questioning**: Intelligently identifies missing fields and formulates polite, compassionate follow-up questions in the applicant's chosen language.
- **Text-to-Speech (TTS)**: Regional language voice synthesis (MP3) for "Listen" buttons across all 6 languages.

### 4. Real Damage Vision & Before/After Comparison
- **Visual Damage Detection**: Gemini Vision inspects damage photos, assesses damage severity (`none`, `partial`, `severe`, `total`), computes a confidence score (0.0 to 1.0), and notes specific physical damage evidence (collapsed masonry, submerged fields, missing roofs).
- **EXIF Metadata Extraction**: Automatically parses camera GPS coordinates (latitude/longitude) and timestamps.
- **Duplicate Detection**: Computes SHA-256 digests and perceptual hashes to prevent identical photo re-use across claims.
- **Before / After Baseline Comparison**: Compares peace-time baseline vault photos against post-disaster damage photos using Gemini Vision.

### 5. Entitlement Engine & Statutory Proof Substitution
- **SDRF 2022-26 Norms**: Exact compensation norms for housing (plain ₹1.2L / hilly ₹1.3L; pucca partial ₹6.5K; kutcha partial ₹4K; hut ₹8K; cattle shed ₹3K), crops (rainfed ₹8.5K/ha; irrigated ₹17K/ha; perennial ₹22.5K/ha), livestock (milch large ₹37.5K; small ₹4K; draught large ₹32K; poultry ₹100), household goods (clothing ₹2.5K, utensils ₹2.5K), and loss of life (₹4L).
- **Multi-Scheme Qualification**: Matches eligibility for PMAY-G Disaster Reconstruction, PMFBY crop insurance, and PM-KISAN.
- **Section 12 DM Act Proof Substitution**: Official alternative proof recommendations for lost Aadhaar, ration cards, land records, and bank passbooks.

### 6. Image & Document Storage
- **Cloudinary CDN Support**: Directly uploads to Cloudinary when `CLOUDINARY_URL` or credentials are set.
- **Resilient Fallback**: Stores securely in server storage / Firebase Storage with public URL generation.

### 7. DigiLocker Integration (Easy Version)
- Seamless mock consent flow: claimants tap "Link DigiLocker", review consent, and instantly import verified digital Aadhaar and Ration Card documents with clear `digilocker_mock` verification badges.

### 8. Store-and-Forward Mesh Relay
- **Cryptographic Sealing**: RSA-OAEP-256 key encapsulation + AES-256-GCM authenticated encryption.
- **Relay Ingestion**: Delivers carried QR code or file envelopes directly to the relief office when online.
- **Digital Receipts**: Signs tamper-proof delivery receipts using Ed25519.

### 9. Officials & GIS Dashboard
- **Interactive Leaflet Map**: Renders submitted claims with status pills, vulnerability highlights, and village clusters.
- **Heatmap Layer**: Live density visualizer across disaster districts.
- **Satellite Flood Extent**: Displays Copernicus satellite flood extent polygons (`EMSR357 Puri / EMSR104 Andhra`).
- **Fraud Risk Flags**: Flags duplicate photos, repeated phone numbers, and anomalous claims.
- **Official Status Transitions**: Draft → Submitted → Under Review → Verified → Approved → Disbursed.

### 10. Official Relief Form PDF Generation
- Generates downloadable, authentic Government of India Disaster Relief Claim Form PDF with claimant details, damage schedule, SDRF breakdown, embedded photos, and verification stamps.

---

## 📁 Folder Structure

```
```
aapke liye final/
├── backend/
│   ├── app/
│   │   ├── main.py              # Unified FastAPI application & SPA static server
│   │   ├── config.py            # Environment settings & credentials
│   │   ├── db.py                # Firebase Firestore Native Database client
│   │   ├── id_gen.py            # Official Claim ID & token generation
│   │   ├── ai_service.py        # Gemini 3.5 Flash Multilingual Audio STT & Extraction
│   │   ├── vision_service.py    # Gemini Vision damage analysis & Before/After comparison
│   │   ├── entitlement.py       # SDRF 2022-26 relief calculation engine
│   │   ├── proofs.py            # Section 12 DMA Statutory Proof Substitution
│   │   ├── pdf_generator.py     # Authentic Disaster Relief Claim PDF builder
│   │   ├── image_storage.py     # Cloudinary + local resilient storage
│   │   ├── mesh_crypto.py       # RSA-OAEP-256 + AES-GCM + Ed25519 engine
│   │   ├── legal_templates.py   # Auto-drafting RTI & grievance petitions
│   │   ├── tts_service.py       # Regional language text-to-speech
│   │   ├── schemas.py           # Pydantic data schemas
│   │   └── routers/             # Claims, Vault, Status, Staff, Mesh, Speech, Meta
│   ├── rules/                   # SDRF norms, labels, proof substitution JSONs
│   ├── templates/               # Legal letter templates (.txt)
│   ├── fonts/                   # NotoSans multi-script fonts
│   ├── data/copernicus/         # Satellite flood extent GeoJSON files
│   ├── requirements.txt         # Backend Python packages
│   └── .env                     # Local configuration
├── frontend/
│   ├── src/                     # React pages, API client (src/api/client.ts), translations (src/locales)
│   └── .env                     # Where the frontend finds the backend
└── start.ps1                    # One command to run everything
```

---

## 🔌 How the frontend and backend are connected

The frontend never has a hard-coded server address. It reads it from **`frontend/.env`**:

| Variable | Example | What it does |
|---|---|---|
| `VITE_API_URL` | `http://localhost:8080` | Address of the backend. Every API call goes here. Empty = use the same address the page was opened from. |
| `VITE_MESH_URL` | `http://localhost:8080` | Address for the offline mesh relay (same backend). |
| `VITE_DEMO_MODE` | `false` | `true` = fake sample data, no backend needed. |

The backend reads its settings from **`backend/.env`** (copy `backend/.env.example`):

| Variable | What it does |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_MODELS` | Gemini key and the models to try, in order (voice, claim reading, photo checks). |
| `GOOGLE_CLOUD_PROJECT`, `PROJECT_ID`, `PROJECT_NUMBER` | The Firebase/Google Cloud project that holds the Firestore database. |
| `GOOGLE_CREDENTIALS_JSON` | Optional service-account key. If empty, your `gcloud` login is used. |
| `STAFF_API_KEYS`, `DASHBOARD_API_KEY` | Keys for the officials dashboard (`name:key,name:key`). |
| `MESH_PRIVATE_KEY`, `MESH_RECEIPT_KEY` | Encryption keys for the offline mesh relay. |
| `FRONTEND_ORIGINS` | Which websites may call the API (`*` = any). |
| `PORT`, `STORAGE_DIR` | Backend port (8080) and where uploaded files are saved. |
| `CLOUDINARY_*` | Optional online image storage. |

> `.env` files hold secrets and are ignored by git. Only the `.env.example` files are shared.

## 🏃 Running it

**One command (Windows PowerShell), from this folder:**
```powershell
.\start.ps1
```
Builds the frontend and serves the whole app on **http://localhost:8080** (officials: `/official`, API docs: `/docs`).

**While editing the frontend (live reload):**
```powershell
.\start.ps1 -DevFrontend
```
Backend on :8080, frontend on **http://localhost:5173**.

**By hand, in two terminals:**
```powershell
cd backend; python -m pip install -r requirements.txt; python -m uvicorn app.main:app --port 8080
```
```powershell
cd frontend; npm install; npm run dev
```

**Database login:** Firestore needs Google credentials. Run this once, otherwise the backend quietly keeps data only in memory:
```powershell
gcloud auth application-default login
```

If the app shows *"Cannot reach the Aapke Liye server"*, the backend is not running or `VITE_API_URL` points to the wrong address.

## 🌐 Deploy on Render

One Render web service runs **both** the website and the API from the same address (faster: no extra browser CORS checks).
Files: `Dockerfile` (builds the website, then runs the backend), `render.yaml` (Render settings), `.dockerignore` (keeps `.env` secrets out).

1. Push this folder to a GitHub repository (the `.env` files are git-ignored and are **not** uploaded).
2. On render.com: **New → Blueprint**, pick the repository. Render reads `render.yaml`:
   region **Singapore** (closest to India), plan **Starter** (always awake), a 1 GB disk at `/var/data` for photos and vault files.
3. Type the secrets Render asks for (copy them from your `backend/.env`):
   `GEMINI_API_KEY`, `STAFF_API_KEYS`, `DASHBOARD_API_KEY`, `MESH_PRIVATE_KEY`, `MESH_RECEIPT_KEY`.
4. `GOOGLE_CREDENTIALS_JSON`: Render is not Google Cloud, so the database needs a key. In Google Cloud Console →
   IAM → Service accounts, create one with the **Cloud Datastore User** role, add a JSON key, and paste the whole JSON here.
5. After the first deploy, set `FRONTEND_ORIGINS` to your Render address (e.g. `https://aapke-liye.onrender.com`).

The website uses the same address for the API automatically (`VITE_API_URL` is empty in the build).
The free plan also works, but it sleeps after 15 minutes and takes 30–60 seconds to wake up, and uploaded files are lost on restart.

