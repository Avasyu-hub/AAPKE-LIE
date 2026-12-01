"""Proof that a damage photo was taken with the Aapke Liye camera, at a real place and time.

The app opens the camera itself (there is no gallery or file picker). At the moment of the click it
records the live GPS fix and the time, then signs a small JSON "proof" with this phone's own key
(ECDSA P-256, the same key the mesh relay uses):

    {"v":1,"kind":"aapke-liye-photo","claim_id":...,"sha256":<hex of the JPEG>,
     "captured_at":<ISO time>,"lat":..,"lon":..,"accuracy_m":..,"location_at":<ISO time of the fix>,
     "sat_time":<GPS satellite time at the click, or null>,"sat_fix_age_ms":..,
     "mock_location":<fix came from a fake-GPS app>,"auto_time":<"Automatic date & time" on>,
     "nonce":<one-time code from the server, or null offline>,"device_key":<SPKI base64>,"w":..,"h":..}

The server checks that:
  * the signature is valid for exactly these bytes of JSON, and the photo's SHA-256 matches, so
    neither the picture nor its GPS/time can be changed afterwards;
  * when the phone was online, the proof carries a one-time code the server issued a few minutes
    earlier for this claim, which proves the photo was taken *after* that moment (an old photo
    cannot carry a code that did not exist yet). The time is then "server-verified";
  * in the Android app the proof also carries the time from the GPS satellites (read from the
    phone's GPS chip at the click). Changing the date in the phone's Settings does not change it and
    it works offline, so it is used as the true time; if the phone's clock disagrees by more than a
    couple of minutes, the photo is flagged "phone clock was changed";
  * without either (website, no GPS fix), only the phone's own clock is available: the time is kept
    but marked "from the phone", for the officer to weigh.

Everything found is stored on the photo as `capture` so the officer sees where and when it was taken
and any warnings (weak GPS, a different phone, far from the claim's other photos...).
"""
import base64
import hashlib
import hmac
import json
import math
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from . import mesh_crypto

KIND = "aapke-liye-photo"
NONCE_VALID = timedelta(minutes=30)    # code must be used within this time (server-verified window)
CLOCK_SKEW = timedelta(minutes=2)      # allowed difference between phone and server clocks
MAX_PROOF_BYTES = 4096
WEAK_GPS_M = 100.0                     # fixes less accurate than this are flagged
STALE_FIX = timedelta(minutes=2)       # GPS fix older than this at the click is flagged
FAR_KM = 2.0                           # photos of one claim further apart than this are flagged
OLD_PHOTO = timedelta(days=7)          # offline photos older than this when they arrive are flagged

FLAG_TEXT = {
    "no_location": "No GPS fix when the photo was taken",
    "weak_gps": "GPS was weak (low accuracy)",
    "stale_location": "GPS fix was not fresh at the click",
    "phone_time": "Time comes from the phone's clock only (no server code and no GPS satellite time)",
    "phone_clock_off": "The phone's clock differs from the server's",
    "late_upload": "Uploaded long after the server code was issued",
    "old_photo": "Taken more than 7 days before it reached the server",
    "different_phone": "Taken on a different phone from the claim's other photos",
    "far_from_other_photos": "Taken far (over 2 km) from the claim's other photos",
    "not_package_phone": "Taken on a different phone from the one that sent the offline package",
    "phone_clock_changed": "The phone's date/time was different from the GPS satellite time (the satellite time is used)",
    "fake_gps_app": "Location came from a fake-GPS app: location and satellite time cannot be trusted",
    "auto_time_off": "\"Automatic date & time\" was turned off on the phone",
    "close_focus": "Camera was focused very close (under 35 cm): fine for a close-up of a crack, but check it is not a photo of a screen or printout",
    "perfectly_still": "The phone was perfectly still at the click (mounted, or not a real handheld phone)",
    "no_motion_sensors": "Taken on a device without motion sensors (a computer or an emulator, not a phone)",
    "pointing_down": "Camera pointed straight down at the click (as when photographing a screen or paper on a table)",
    "satellite_time_mismatch": "GPS satellite time does not fit the server's record",
}
SAT_CLOCK_DIFF = timedelta(minutes=2)
CLOSE_FOCUS_M = 0.35      # nearer than this the lens was focused on something within arm's reach
STILL_ACCEL = 0.012       # m/s^2 spread: a hand-held phone always shakes more than this
STILL_GYRO = 0.05         # deg/s
MIN_MOTION_SAMPLES = 15


def analyse_sensors(sensors: Any) -> Tuple[Dict[str, Any], List[str]]:
    """What the phone's own sensors said at the click (camera focus, shake, tilt, compass).
    A photo of a screen or printout is usually focused within arm's reach, often with the phone
    pointing down at a table; an emulator or computer has no motion sensors at all."""
    if not isinstance(sensors, dict):
        return {}, []
    flags: List[str] = []
    focus = _num(sensors.get("focus_m"))
    motion = sensors.get("motion") if isinstance(sensors.get("motion"), dict) else {}
    samples = int(_num(motion.get("samples")) or 0)
    accel = _num(motion.get("accel_std"))
    gyro = _num(motion.get("gyro_mean"))
    tilt = sensors.get("tilt") if isinstance(sensors.get("tilt"), dict) else {}
    pitch = _num(tilt.get("pitch"))
    if focus is not None and 0 < focus < CLOSE_FOCUS_M:
        flags.append("close_focus")
    if samples >= MIN_MOTION_SAMPLES and accel is not None and gyro is not None and accel < STILL_ACCEL and gyro < STILL_GYRO:
        flags.append("perfectly_still")
    if samples == 0 and sensors.get("mobile") is False:
        flags.append("no_motion_sensors")
    if pitch is not None and abs(pitch) < 15:  # 0 = flat, screen facing up; 90 = upright
        flags.append("pointing_down")
    summary = {
        "focus_m": focus, "focus_mode": sensors.get("focus_mode"), "zoom": _num(sensors.get("zoom")),
        "motion_samples": samples, "accel_std": accel, "gyro_mean": gyro, "pitch": pitch,
        "heading": _num(sensors.get("heading")), "mobile": sensors.get("mobile"),
    }
    return summary, flags  # phone clock vs satellite time difference that counts as "changed"


class ProofError(ValueError):
    """The photo cannot be accepted as an in-app photo (message is shown to the user)."""


def _secret() -> bytes:
    return mesh_crypto.mesh_engine.derive_secret("photo-nonce-v1")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _mac(claim_id: str, ts: int, rand: str) -> str:
    return hmac.new(_secret(), f"{claim_id}|{ts}|{rand}".encode(), hashlib.sha256).hexdigest()[:24]


def issue_nonce(claim_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    """A one-time code for the next photo of this claim. Stateless: it carries its own signature."""
    now = now or _now()
    ts = int(now.timestamp())
    rand = secrets.token_hex(8)
    return {
        "nonce": f"{ts}.{rand}.{_mac(claim_id, ts, rand)}",
        "server_time": _iso(now),
        "valid_seconds": int(NONCE_VALID.total_seconds()),
    }


def _read_nonce(nonce: str, claim_id: str) -> datetime:
    try:
        ts_s, rand, mac = nonce.split(".")
        ts = int(ts_s)
    except (ValueError, AttributeError):
        raise ProofError("The photo's server code is damaged. Please take the photo again.")
    if not hmac.compare_digest(mac, _mac(claim_id, ts, rand)):
        raise ProofError("The photo's server code is not for this claim. Please take the photo again.")
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _km(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def device_id(device_key_b64: str) -> str:
    """Short, stable name for a phone's key (shown to officers to compare photos)."""
    return hashlib.sha256(device_key_b64.encode()).hexdigest()[:12]


def check(
    photo_bytes: bytes,
    proof_text: Optional[str],
    sig_b64: Optional[str],
    claim: Dict[str, Any],
    now: Optional[datetime] = None,
    package_device_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Verifies the proof for one photo. Returns the `capture` record to store on the photo.
    Raises ProofError when the photo was not taken with the app camera or was changed afterwards."""
    now = now or _now()
    if not proof_text or not sig_b64:
        raise ProofError("Photos must be taken with the Aapke Liye camera. Gallery and old photos are not accepted.")
    if len(proof_text) > MAX_PROOF_BYTES:
        raise ProofError("The photo's proof is too large.")
    try:
        proof = json.loads(proof_text)
    except ValueError:
        raise ProofError("The photo's proof is damaged. Please take the photo again.")
    if not isinstance(proof, dict) or proof.get("v") != 1 or proof.get("kind") != KIND:
        raise ProofError("The photo's proof is not from the Aapke Liye camera.")

    # 1. The picture is exactly the one that was signed.
    if proof.get("sha256") != hashlib.sha256(photo_bytes).hexdigest():
        raise ProofError("This photo was changed after it was taken. Please take it again with the app camera.")

    # 2. The signature is valid for this phone's key.
    device_key = proof.get("device_key")
    if not isinstance(device_key, str) or not device_key:
        raise ProofError("The photo's proof has no phone key.")
    try:
        pub = serialization.load_der_public_key(base64.b64decode(device_key))
        if not isinstance(pub, ec.EllipticCurvePublicKey) or pub.curve.name != "secp256r1":
            raise ValueError("not P-256")
        sig = base64.b64decode(sig_b64)
        pub.verify(mesh_crypto.raw_to_der(sig) if len(sig) == 64 else sig, proof_text.encode(), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError, TypeError):
        raise ProofError("The photo's signature does not match. Please take the photo again with the app camera.")

    flags: List[str] = []
    phone_time = _parse_time(proof.get("captured_at"))  # the phone's own clock at the click
    if phone_time is None:
        raise ProofError("The photo has no time of capture.")
    mock = proof.get("mock_location") is True
    if mock:
        flags.append("fake_gps_app")
    if proof.get("auto_time") is False:
        flags.append("auto_time_off")

    # Satellite time (Android app): the true time, even if the phone's date was changed. Ignored when
    # the fix came from a fake-GPS app, because such apps also invent the time.
    sat_time = None if mock else _parse_time(proof.get("sat_time"))
    if sat_time is not None:
        if sat_time > now + CLOCK_SKEW:
            raise ProofError("The photo's satellite time is in the future.")
        if abs(phone_time - sat_time) > SAT_CLOCK_DIFF:
            flags.append("phone_clock_changed")
        captured_at = sat_time
    else:
        if phone_time > now + CLOCK_SKEW:
            raise ProofError("The photo's time is in the future. Please check the phone's date and time.")
        captured_at = phone_time

    # 3. When. A valid server code proves the photo is newer than the code.
    time_source = "satellite" if sat_time is not None else "phone"
    window: Optional[Dict[str, str]] = None
    nonce = proof.get("nonce")
    if nonce:
        if proof.get("claim_id") != claim.get("id"):
            raise ProofError("This photo was taken for a different claim.")
        issued = _read_nonce(nonce, claim["id"])
        if captured_at < issued - CLOCK_SKEW:
            flags.append("satellite_time_mismatch" if sat_time is not None else "phone_clock_off")
        if now - issued <= NONCE_VALID:
            time_source = "server"
            window = {"from": _iso(issued), "to": _iso(now)}  # the photo was certainly taken in this window
            if sat_time is None and abs(now - captured_at) > NONCE_VALID + CLOCK_SKEW:
                flags.append("phone_clock_off")
        else:
            flags.append("late_upload")
    if time_source == "phone":
        flags.append("phone_time")
    if time_source != "server" and now - captured_at > OLD_PHOTO:
        flags.append("old_photo")

    # 4. Where.
    lat, lon, acc = _num(proof.get("lat")), _num(proof.get("lon")), _num(proof.get("accuracy_m"))
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        lat = lon = acc = None
        flags.append("no_location")
    else:
        if acc is None or acc > WEAK_GPS_M:
            flags.append("weak_gps")
        fix_at = _parse_time(proof.get("location_at"))
        # the fix time is in satellite time (GPS chip) or the phone's clock (browser): fresh if it is
        # close to the click on either clock
        if fix_at is None or min(abs(captured_at - fix_at), abs(phone_time - fix_at)) > STALE_FIX:
            flags.append("stale_location")
        others = [
            (p["lat"], p["lon"]) for p in claim.get("photos", [])
            if isinstance(p.get("lat"), (int, float)) and isinstance(p.get("lon"), (int, float))
        ]
        if others and max(_km((lat, lon), o) for o in others) > FAR_KM:
            flags.append("far_from_other_photos")

    # 5. What the phone's sensors said (focus distance, shake, tilt, compass)
    sensors, sensor_flags = analyse_sensors(proof.get("sensors"))
    flags.extend(sensor_flags)

    # 6. Which phone.
    dev = device_id(device_key)
    known = {(p.get("capture") or {}).get("device") for p in claim.get("photos", [])} - {None}
    if known and dev not in known:
        flags.append("different_phone")
    if package_device_key and package_device_key != device_key:
        flags.append("not_package_phone")

    return {
        "in_app": True,
        "signature_ok": True,
        "captured_at": _iso(captured_at),
        # "server" = proven by the server's code; "satellite" = GPS satellite time; "phone" = phone clock
        "time_source": time_source,
        "phone_time": _iso(phone_time),
        "satellite_time": _iso(sat_time) if sat_time else None,
        "mock_location": mock,
        "server_window": window,
        "lat": lat,
        "lon": lon,
        "accuracy_m": acc,
        "location_at": proof.get("location_at"),
        "device": dev,
        "sensors": sensors or None,
        "width": proof.get("w"),
        "height": proof.get("h"),
        "flags": flags,
        "flag_text": [FLAG_TEXT[f] for f in flags],
        "checked_at": _iso(now),
    }


def apply(record: Dict[str, Any], capture: Dict[str, Any]) -> None:
    """Puts the proven place and time on a photo record and sets its GPS/time checks."""
    flags = set(capture["flags"])
    record["lat"] = capture["lat"]
    record["lon"] = capture["lon"]
    record["accuracy_m"] = capture["accuracy_m"]
    record["taken_at"] = capture["captured_at"]
    record["capture"] = capture
    v = record.setdefault("verification", {})
    v["captured_in_app"] = True
    v["gps_ok"] = capture["lat"] is not None and not flags & {"weak_gps", "stale_location", "fake_gps_app"}
    v["timestamp_ok"] = capture["time_source"] in ("server", "satellite") and not flags & {
        "phone_clock_off", "satellite_time_mismatch"
    }
    v["time_source"] = capture["time_source"]
    v["capture_flags"] = capture["flag_text"]
