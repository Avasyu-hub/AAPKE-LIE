"""
Image and Document Storage Service
Supports Cloudinary CDN with seamless fallback to secure local storage.
"""
import asyncio
import io
import logging
import os
import uuid
from pathlib import Path
from typing import Optional, Tuple

from . import config

log = logging.getLogger(__name__)

# Initialize Cloudinary if credentials exist
CLOUDINARY_AVAILABLE = False
LAST_UPLOAD_ERROR = {"error": None, "at": None}  # shown (without secrets) on /health/services
try:
    import cloudinary
    import cloudinary.uploader
    if config.CLOUDINARY_URL or (config.CLOUDINARY_CLOUD_NAME and config.CLOUDINARY_API_KEY):
        if config.CLOUDINARY_URL:
            # The SDK only parses the URL from the environment variable, not as an argument.
            os.environ["CLOUDINARY_URL"] = config.CLOUDINARY_URL.strip()
            cloudinary.reset_config()
            cloudinary.config(secure=True)
        else:
            cloudinary.config(
                cloud_name=config.CLOUDINARY_CLOUD_NAME,
                api_key=config.CLOUDINARY_API_KEY,
                api_secret=config.CLOUDINARY_API_SECRET,
                secure=True,
            )
        _c = cloudinary.config()
        if _c.cloud_name and _c.api_key and _c.api_secret:
            CLOUDINARY_AVAILABLE = True
            log.info("Cloudinary storage enabled (cloud: %s).", _c.cloud_name)
        else:
            log.warning("Cloudinary settings incomplete (need cloud name, API key and secret) - using local disk.")
except Exception as e:
    log.warning("Cloudinary initialization skipped: %s", e)


class ImageStorage:
    def __init__(self, storage_dir: Path = config.STORAGE_DIR):
        self.storage_dir = storage_dir
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    async def save_image(self, data: bytes, filename: str, content_type: str = "image/jpeg", folder: str = "photos") -> Tuple[str, str]:
        """
        Saves image to Cloudinary if available, otherwise saves locally.
        Returns: (relative_or_remote_url, storage_path)
        """
        file_ext = Path(filename).suffix or ".jpg"
        unique_name = f"{uuid.uuid4().hex}{file_ext}"

        if CLOUDINARY_AVAILABLE:
            try:
                res = await asyncio.to_thread(
                    cloudinary.uploader.upload,
                    data,
                    folder=f"aapke-liye/{folder}",
                    public_id=Path(unique_name).stem,
                    resource_type="auto"
                )
                secure_url = res.get("secure_url")
                if secure_url:
                    log.info("Uploaded to Cloudinary: %s", secure_url)
                    # Also save a local backup
                    local_path = self.storage_dir / unique_name
                    local_path.write_bytes(data)
                    return secure_url, str(local_path)
            except Exception as e:
                log.error("Cloudinary upload failed: %s, falling back to local storage", e)
                from datetime import datetime, timezone
                LAST_UPLOAD_ERROR.update(error=f"{type(e).__name__}: {e}", at=datetime.now(timezone.utc).isoformat())

        # Local storage fallback
        local_path = self.storage_dir / unique_name
        local_path.write_bytes(data)
        url = f"/storage/{unique_name}"
        return url, str(local_path)

    async def delete_file(self, path_or_name: Optional[str], url: Optional[str] = None) -> None:
        """Best-effort delete of a saved file: the local copy and, if it is on Cloudinary, the upload."""
        if path_or_name and not str(path_or_name).startswith(("http://", "https://")):
            p = Path(path_or_name)
            if not p.is_absolute():
                p = self.storage_dir / p.name
            if p.exists() and self.storage_dir.resolve() in p.resolve().parents:
                p.unlink()
        if url and CLOUDINARY_AVAILABLE and "res.cloudinary.com" in url:
            import re
            m = re.search(r"/(image|video|raw)/upload/(?:v\d+/)?(.+?)(?:\.[a-zA-Z0-9]+)?$", url)
            if m:
                await asyncio.to_thread(cloudinary.uploader.destroy, m.group(2), resource_type=m.group(1), invalidate=True)

    async def read_file(self, path_or_name: Optional[str], url: Optional[str] = None) -> bytes:
        """Reads a saved file from local disk; if it is gone (free hosts wipe the disk on
        restart) and a Cloudinary/remote URL is known, downloads it from there instead."""
        for candidate in (path_or_name, url):
            if not candidate or str(candidate).startswith(("http://", "https://")):
                continue
            p = Path(candidate)
            if not p.is_absolute():
                p = self.storage_dir / p.name
            if p.exists():
                return p.read_bytes()
        for candidate in (url, path_or_name):
            if candidate and str(candidate).startswith(("http://", "https://")):
                import httpx
                async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
                    r = await client.get(str(candidate))
                    r.raise_for_status()
                    return r.content
        raise FileNotFoundError(f"File not found: {path_or_name or url}")

storage_service = ImageStorage()
