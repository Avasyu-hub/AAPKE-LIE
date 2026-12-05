"""
Aapke Liye — Standalone Unified Backend
Connects directly to Firebase Firestore, Gemini 3.5 Flash Multilingual AI,
and Cloudinary / Local Storage on Google Cloud Project trusty-obelisk-515402-p3.
"""
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, digilocker
from .routers import attest, claims, disasters, downloads, mesh, meta, scheme_routes, speech, staff, status, vault

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("aapke_liye")

app = FastAPI(
    title="Aapke Liye (आपके लिए) — Standalone Disaster Relief Infrastructure",
    description="Aapke Liye backend: disaster relief claims, family vault, AI voice and photo checks.",
    version="2.0.0",
)

# Which websites may call this API (comma-separated). Default "*" = any, fine for local use.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in config.FRONTEND_ORIGINS.split(",") if o.strip()] or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
    max_age=86400,  # browser remembers the CORS check for a day (fewer extra requests)
)
# Compress JS/CSS/JSON responses (the website bundle is ~750 KB raw, ~250 KB gzipped)
app.add_middleware(GZipMiddleware, minimum_size=1024)

# Include core routers
app.include_router(claims.router)
app.include_router(vault.router)
app.include_router(status.router)
app.include_router(staff.router)
app.include_router(mesh.router)
app.include_router(speech.router)
app.include_router(meta.router)
app.include_router(disasters.router)
app.include_router(attest.router)
app.include_router(scheme_routes.router)
app.include_router(downloads.router)
app.include_router(digilocker.sim)  # DigiLocker sandbox simulator (same API as DigiLocker)

# Mount local storage directory
config.STORAGE_DIR.mkdir(parents=True, exist_ok=True)


@app.on_event("startup")
def _connect_database_early():
    """Connect to Firestore in the background so the first save is not slow."""
    import threading
    from .db import db
    threading.Thread(target=db.get_client, daemon=True).start()
app.mount("/storage", StaticFiles(directory=str(config.STORAGE_DIR)), name="storage")

# Serve Frontend SPA static build if present
DIST_DIR = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if not DIST_DIR.exists():
    # In container deployment, static files might be at /var/www/html or /app/frontend/dist
    container_dist = Path("/var/www/html")
    if container_dist.exists() and (container_dist / "index.html").exists():
        DIST_DIR = container_dist

if DIST_DIR.exists() and (DIST_DIR / "index.html").exists():
    class _ImmutableStatic(StaticFiles):
        """Vite file names contain a content hash, so browsers may cache them for a year."""
        async def get_response(self, path, scope):
            resp = await super().get_response(path, scope)
            if resp.status_code == 200:
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return resp

    assets_dir = DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", _ImmutableStatic(directory=str(assets_dir)), name="assets")

    _NO_CACHE = {"Cache-Control": "no-cache"}
    _DIST_ROOT = DIST_DIR.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        # Allow API routes to be handled by routers
        file_path = (DIST_DIR / full_path).resolve()
        if file_path.is_file() and _DIST_ROOT in file_path.parents:
            # index.html / sw.js must always be re-checked so new deploys show up
            headers = _NO_CACHE if file_path.name in ("index.html", "sw.js", "registerSW.js", "manifest.webmanifest") else {"Cache-Control": "public, max-age=86400"}
            return FileResponse(file_path, headers=headers)
        return FileResponse(DIST_DIR / "index.html", headers=_NO_CACHE)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=config.PORT, reload=True)
