"""
Turns backend/.env into cloudrun.env.yaml for `gcloud run deploy --env-vars-file`.

Usage (from the repo root):
    python scripts/env_to_cloudrun.py            # reads backend/.env
    python scripts/env_to_cloudrun.py path/to/.env

Values are never printed, only key names and warnings.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backend" / ".env"
OUT = ROOT / "cloudrun.env.yaml"

# Cloud Run logs in to Firestore by itself and sets PORT itself.
SKIP = {"GOOGLE_CREDENTIALS_JSON", "GOOGLE_APPLICATION_CREDENTIALS", "PORT", "RENDER"}
FORCE = {"STORAGE_DIR": "/tmp/storage"}
REQUIRED = ["GEMINI_API_KEY", "STAFF_API_KEYS", "MESH_PRIVATE_KEY", "MESH_RECEIPT_KEY"]


def parse_env(text: str) -> dict:
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].rstrip()
        values[key] = val
    return values


def main() -> int:
    if not SRC.exists():
        print(f"Could not find {SRC}. Put your backend .env there or pass its path.")
        return 1
    env = parse_env(SRC.read_text(encoding="utf-8-sig"))
    out = {k: v for k, v in env.items() if k not in SKIP}
    out.update(FORCE)
    out.setdefault("FRONTEND_ORIGINS", "*")
    if not out.get("FRONTEND_ORIGINS"):
        out["FRONTEND_ORIGINS"] = "*"

    has_cloudinary = bool(out.get("CLOUDINARY_URL")) or all(
        out.get(k) for k in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"))
    missing = [k for k in REQUIRED if not out.get(k)]
    if not has_cloudinary:
        missing.append("CLOUDINARY_URL (or CLOUDINARY_CLOUD_NAME + _API_KEY + _API_SECRET)")
    if not (out.get("GOOGLE_CLOUD_PROJECT") or out.get("PROJECT_ID")):
        missing.append("GOOGLE_CLOUD_PROJECT")

    # JSON strings are valid YAML double-quoted strings, so commas/colons are safe.
    lines = ["# Generated from backend/.env by scripts/env_to_cloudrun.py - do not commit"]
    lines += [f"{k}: {json.dumps(v)}" for k, v in out.items() if v != ""]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Wrote {OUT.name} with {len(lines) - 1} settings: {', '.join(k for k, v in out.items() if v != '')}")
    skipped = sorted(k for k in env if k in SKIP)
    if skipped:
        print(f"Left out (not needed on Cloud Run): {', '.join(skipped)}")
    if missing:
        print("WARNING - still empty, fill these in before deploying: " + "; ".join(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
