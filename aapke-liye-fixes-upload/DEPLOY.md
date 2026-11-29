# Deploying Aapke Liye for free

One container serves the website **and** the API from the same address (no CORS round-trips).
Two free options, best first:

| | **A. Google Cloud Run (Mumbai)** — recommended | **B. Render free (Singapore)** — no card needed |
|---|---|---|
| Region | `asia-south1` Mumbai (closest to Kolkata) | Singapore |
| Wake-up after idle | ~2–5 s (or none with a keep-warm ping) | ~1 minute (keep-warm ping helps) |
| CPU | 1 vCPU | 0.1 vCPU (PDFs/photos are slow) |
| Firestore + Gemini | same Google network, **no key file needed** | needs `GOOGLE_CREDENTIALS_JSON` |
| Local files | wiped on restart → use Cloudinary | wiped on restart → use Cloudinary |
| Card | billing account required (free tier: 2M requests, 180k vCPU-s, 360k GiB-s / month) | not required |

---

## Before either option

1. **Cloudinary (free)** — sign up at cloudinary.com, copy the `CLOUDINARY_URL`
   (`cloudinary://KEY:SECRET@CLOUD_NAME`). Without it, uploaded photos and vault files
   disappear whenever the server restarts.
2. **Mesh keys must be fixed values.** If `MESH_PRIVATE_KEY` / `MESH_RECEIPT_KEY` are empty,
   a new key is made on every restart and envelopes sealed earlier can no longer be opened.
   If your `backend/.env` doesn't have them yet:
   ```bash
   python -c "import base64;from cryptography.hazmat.primitives.asymmetric import rsa,ed25519;from cryptography.hazmat.primitives import serialization as s;k=rsa.generate_private_key(public_exponent=65537,key_size=4096);print('MESH_PRIVATE_KEY='+base64.b64encode(k.private_bytes(s.Encoding.DER,s.PrivateFormat.PKCS8,s.NoEncryption())).decode());e=ed25519.Ed25519PrivateKey.generate();print('MESH_RECEIPT_KEY='+base64.b64encode(e.private_bytes(s.Encoding.Raw,s.PrivateFormat.Raw,s.NoEncryption())).decode())"
   ```
3. **Check where Firestore lives** (Firebase console → Firestore → the location shown at the top,
   or `gcloud firestore databases describe --database="(default)" --format="value(locationId)"`).
   `asia-south1` is ideal. If it is `nam5`/US, every database call crosses the ocean (~200 ms each);
   it still works, but that is the main source of lag.

---

## A. Google Cloud Run (Mumbai)

1. Install the gcloud CLI and log in:
   ```bash
   gcloud auth login
   gcloud config set project trusty-obelisk-515402-p3
   ```
2. Link a billing account (Console → Billing). Then set a **budget alert of ₹100** so nothing surprises you.
3. Turn on the services:
   ```bash
   gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com firestore.googleapis.com
   ```
4. Make the settings file from your `backend/.env` (values are never printed):
   ```bash
   python scripts/env_to_cloudrun.py
   ```
   It writes `cloudrun.env.yaml` (git-ignored) and warns about anything still empty.
   (Or copy `cloudrun.env.example.yaml` to `cloudrun.env.yaml` and fill it in by hand.) Do **not** add `GOOGLE_CREDENTIALS_JSON` — Cloud Run logs in to
   Firestore by itself.
5. From the repo root, deploy (the `Dockerfile` builds the website and the backend; `.gcloudignore` keeps `.env` out):
   ```bash
   gcloud run deploy aapke-liye --source . --region asia-south1 \
     --allow-unauthenticated --port 8080 \
     --cpu 1 --memory 1Gi --cpu-boost \
     --min-instances 0 --max-instances 1 --concurrency 80 --timeout 120 \
     --env-vars-file cloudrun.env.yaml
   ```
   (`--max-instances 1` keeps the DigiLocker demo codes on one server and caps cost.)
6. Open the URL it prints and check `https://<url>/health` → `"database": "firebase-firestore"`,
   `"file_storage": "cloudinary"` and `"mesh_keys": "persistent"`.
   If it says `memory-cache`, give the service account Firestore access:
   ```bash
   gcloud projects add-iam-policy-binding trusty-obelisk-515402-p3 \
     --member="serviceAccount:881624105738-compute@developer.gserviceaccount.com" --role="roles/datastore.user"
   ```
7. Optional, no cold starts: cron-job.org (free) → GET `https://<url>/health` every 10 minutes.
8. Redeploy after code changes: run the same `gcloud run deploy` command. Delete old images in Artifact Registry now and then.

## B. Render free (Singapore)

1. render.com → **New → Blueprint** → pick the repo. `render.yaml` is set to the **free** plan.
2. Fill in the secrets it asks for (copy from `backend/.env`): `GEMINI_API_KEY`, `STAFF_API_KEYS`,
   `DASHBOARD_API_KEY`, `MESH_PRIVATE_KEY`, `MESH_RECEIPT_KEY`, `CLOUDINARY_URL`, and
   `GOOGLE_CREDENTIALS_JSON` (Google Cloud Console → IAM → Service accounts → create one with role
   **Cloud Datastore User** → Keys → Add key → JSON → paste the whole file).
3. `FRONTEND_ORIGINS`: your Render URL, e.g. `https://aapke-liye.onrender.com`.
4. Keep it awake for demos: cron-job.org → GET `https://<url>/health` every 10 minutes.

---

## Smoke test after deploying
- `/health` shows `firebase-firestore`
- File a claim by voice (Gemini) → add a photo (photo check) → Submit → download the PDF
- Tap a "Listen" button (text-to-speech)
- `/official` with a key from `STAFF_API_KEYS` → claims appear on the map
- Prepare → create a vault → upload a baseline photo → link DigiLocker (demo)
