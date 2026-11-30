"""
Cryptographic Mesh Relay Engine for Aapke Liye
Implements RSA-OAEP-256 + AES-256-GCM envelope opening and Ed25519 receipt signing.
"""
import base64
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import config

log = logging.getLogger(__name__)

ALG = "RSA-OAEP-256+A256GCM"
RECEIPT_MESSAGE = "Your claim reached the relief office"
_P256_ORDER = int("FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551", 16)


def load_policy() -> Dict[str, Any]:
    try:
        return json.loads((Path(__file__).resolve().parent.parent / "rules" / "mesh_policy.json").read_text("utf-8"))
    except Exception as e:  # pragma: no cover - file ships with the app
        log.error("mesh_policy.json unreadable: %s", e)
        return {}


POLICY = load_policy()
MAX_PACKAGE_BYTES = int(POLICY.get("storage", {}).get("max_package_bytes", 8 * 1024 * 1024))
MAX_V1_PAYLOAD_BYTES = int(POLICY.get("storage", {}).get("max_payload_bytes", 1572864))
CLOCK_SKEW = timedelta(hours=12)  # phones in a disaster zone may have a wrong clock


class PackageError(ValueError):
    """A package that can never be accepted (bad signature, tampered, expired...)."""


def _b64d(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii") if isinstance(text, str) else text, validate=False)


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def raw_to_der(sig: bytes) -> bytes:
    """WebCrypto / Java P1363 signature (r||s, 64 bytes) -> DER."""
    if len(sig) != 64:
        raise PackageError("bad signature length")
    return encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))


def der_to_raw(sig: bytes) -> bytes:
    r, s = decode_dss_signature(sig)
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def header_v2(env: Dict[str, Any]) -> str:
    return f"{env['v']}|{env['claim_id']}|{env['created_at']}|{env['priority']}|{env['expires_at']}|{env['device_key']}"


def signed_text_v2(env: Dict[str, Any], ct: bytes) -> bytes:
    return f"{header_v2(env)}|{hashlib.sha256(ct).hexdigest()}".encode("utf-8")


class MeshCryptoEngine:
    def __init__(self):
        if config.MESH_PRIVATE_KEY.strip():
            self._rsa_private_key: rsa.RSAPrivateKey = serialization.load_der_private_key(
                base64.b64decode(config.MESH_PRIVATE_KEY.strip()), password=None
            )
        else:
            log.warning("MESH_PRIVATE_KEY not set; using an ephemeral RSA key (dev only)")
            self._rsa_private_key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
        if config.MESH_RECEIPT_KEY.strip():
            self._ed_private_key: ed25519.Ed25519PrivateKey = ed25519.Ed25519PrivateKey.from_private_bytes(
                base64.b64decode(config.MESH_RECEIPT_KEY.strip())
            )
        else:
            log.warning("MESH_RECEIPT_KEY not set; using an ephemeral Ed25519 key (dev only)")
            self._ed_private_key = ed25519.Ed25519PrivateKey.generate()
        # P-256 receipt key (verifiable in every browser, Android WebView and plain Java),
        # derived from the Ed25519 receipt seed so no extra secret is needed.
        seed = self._ed_private_key.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
        )
        okm = HKDF(algorithm=hashes.SHA256(), length=48, salt=b"aapke-liye-mesh",
                   info=b"receipt-p256-v1").derive(seed)
        scalar = int.from_bytes(okm, "big") % (_P256_ORDER - 1) + 1
        self._p256_private_key = ec.derive_private_key(scalar, ec.SECP256R1())

    def get_public_key_info(self) -> Dict[str, Any]:
        """Returns SPKI public key and relay limits for offline phones."""
        pub_der = self._rsa_private_key.public_key().public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        ed_pub_bytes = self._ed_private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        p256_spki = self._p256_private_key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        storage = POLICY.get("storage", {})
        return {
            "version": POLICY.get("version", "mesh-policy-v2.0"),
            "alg": ALG,
            "package_versions": [1, 2],
            "public_key_spki": base64.b64encode(pub_der).decode("utf-8"),
            "receipt_public_key": base64.b64encode(ed_pub_bytes).decode("utf-8"),
            "receipt_public_key_p256": base64.b64encode(p256_spki).decode("utf-8"),
            "max_payload_bytes": MAX_V1_PAYLOAD_BYTES,
            "max_package_bytes": MAX_PACKAGE_BYTES,
            "priorities": ["urgent", "normal"],
            "relay": {
                "max_relay_storage_mb": storage.get("max_relay_storage_mb", 120),
                "max_envelopes_per_device": storage.get("max_envelopes_per_device", 40),
                "ttl_seconds": storage.get("ttl_seconds", 604800),
                **POLICY.get("battery", {}),
                "per_device_rate_limit_per_hour": POLICY.get("security", {}).get("per_device_rate_limit_per_hour", 10),
            },
        }

    def derive_secret(self, purpose: str, length: int = 32) -> bytes:
        """A server-only key for another purpose (e.g. encrypting DigiLocker tokens), derived from the
        receipt seed so no extra secret has to be configured."""
        seed = self._ed_private_key.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
        )
        return HKDF(algorithm=hashes.SHA256(), length=length, salt=b"aapke-liye", info=purpose.encode()).derive(seed)

    def open_package_v2(self, env: Dict[str, Any], now: datetime = None) -> Dict[str, Any]:
        """Checks a v2 package (signature, expiry, header binding) and returns the decrypted payload.
        Raises PackageError for anything that can never be accepted."""
        now = now or datetime.now(timezone.utc)
        for k in ("claim_id", "created_at", "priority", "expires_at", "device_key", "key", "iv", "ct", "sig"):
            if not env.get(k):
                raise PackageError(f"package is missing '{k}'")
        if env.get("alg") != ALG:
            raise PackageError("unsupported algorithm")
        if env["priority"] not in ("urgent", "normal"):
            raise PackageError("bad priority")
        try:
            created, expires = _parse_time(env["created_at"]), _parse_time(env["expires_at"])
        except Exception:
            raise PackageError("bad dates")
        if expires + CLOCK_SKEW < now:
            raise PackageError("package expired")
        if created - CLOCK_SKEW > now:
            raise PackageError("package created in the future")
        if expires - created > timedelta(days=30):
            raise PackageError("package lifetime too long")

        ct = _b64d(env["ct"])
        if len(ct) > MAX_PACKAGE_BYTES + 1024:
            raise PackageError("package too large")
        # 1. The phone's signature: proves nothing was changed on the way.
        try:
            device_pub = serialization.load_der_public_key(_b64d(env["device_key"]))
            if not isinstance(device_pub, ec.EllipticCurvePublicKey) or device_pub.curve.name != "secp256r1":
                raise PackageError("device key must be P-256")
            device_pub.verify(raw_to_der(_b64d(env["sig"])), signed_text_v2(env, ct), ec.ECDSA(hashes.SHA256()))
        except InvalidSignature:
            raise PackageError("signature does not match: package was altered or damaged")
        except PackageError:
            raise
        except Exception as e:
            raise PackageError(f"bad device key or signature: {e}")
        # 2. Decrypt (the header is bound as additional data).
        try:
            aes_key = self._rsa_private_key.decrypt(
                _b64d(env["key"]),
                padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
            )
            plain = AESGCM(aes_key).decrypt(_b64d(env["iv"]), ct, header_v2(env).encode("utf-8"))
        except Exception:
            raise PackageError("cannot open package (not sealed for this server, or damaged)")
        payload = json.loads(plain.decode("utf-8"))
        # 3. The inside names the same phone key as the outside.
        if payload.get("device_key_sha256") != hashlib.sha256(_b64d(env["device_key"])).hexdigest():
            raise PackageError("device key mismatch")
        if payload.get("consent") is not True:
            raise PackageError("claimant consent missing")
        return payload

    def open_envelope(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """
        Decrypts a carried envelope from Phone B.
        Validates AES-GCM additional data (header) against tampering.
        """
        v = envelope.get("v", 1)
        claim_id = envelope.get("claim_id")
        created_at = envelope.get("created_at")
        priority = envelope.get("priority", "normal")
        wrapped_key_b64 = envelope.get("key")
        iv_b64 = envelope.get("iv")
        ct_b64 = envelope.get("ct")

        if not all([claim_id, created_at, wrapped_key_b64, iv_b64, ct_b64]):
            raise ValueError("Malformed mesh envelope: missing required fields")

        # Reconstruct header bytes (bound additional data)
        header_bytes = f"{v}|{claim_id}|{created_at}|{priority}".encode("utf-8")

        wrapped_key = base64.b64decode(wrapped_key_b64)
        iv = base64.b64decode(iv_b64)
        ciphertext = base64.b64decode(ct_b64)

        # 1. Decrypt AES key with RSA-OAEP SHA-256
        aes_key = self._rsa_private_key.decrypt(
            wrapped_key,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None,
            ),
        )

        # 2. Decrypt payload with AES-256-GCM
        aesgcm = AESGCM(aes_key)
        plaintext = aesgcm.decrypt(iv, ciphertext, header_bytes)

        payload = json.loads(plaintext.decode("utf-8"))
        return payload

    def sign_receipt(self, claim_id: str, message: str = RECEIPT_MESSAGE) -> Dict[str, Any]:
        """
        Signs an official receipt: Ed25519 (`signature`) and P-256 (`signature_p256`, raw r||s)
        over "claim_id|created_at|message".
        """
        now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        receipt_data = {
            "claim_id": claim_id,
            "created_at": now_iso,
            "message": message,
            "reference": claim_id,
        }
        canonical = f"{claim_id}|{now_iso}|{message}".encode("utf-8")
        receipt_data["signature"] = base64.b64encode(self._ed_private_key.sign(canonical)).decode("utf-8")
        p256 = self._p256_private_key.sign(canonical, ec.ECDSA(hashes.SHA256()))
        receipt_data["signature_p256"] = base64.b64encode(der_to_raw(p256)).decode("utf-8")
        return receipt_data


mesh_engine = MeshCryptoEngine()
