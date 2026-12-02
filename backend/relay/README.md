# AI helper (relay)

A tiny server that passes Gemini requests from the main Aapke Liye server to Google.
Needed because Google refuses Gemini requests from Render's Singapore region.
Deploy it on Render in **Oregon** (free plan):

- Root Directory: `backend/relay`
- Build Command: `pip install -r requirements.txt`
- Start Command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
- Environment: `GEMINI_API_KEY`, `AI_RELAY_SECRET`, `PYTHON_VERSION=3.12.8`

Main server environment: `AI_RELAY_URL=https://<helper>.onrender.com`, `AI_RELAY_SECRET=<same value>`.
Check: `https://aapke-liye.onrender.com/health/services` shows `"via": "AI helper ..."` and `ok` per model.
