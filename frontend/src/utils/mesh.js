/**
 * Mesh "lite" helper for Member 4's app: seal a claim on a phone with no network, so a
 * neighbour's phone can carry it (QR code or file) and deliver it when it has signal.
 * Only Member 3's server can open it; any change on the way makes delivery fail.
 *
 *   // while online, once: keep the server's key for offline use
 *   const key = await fetchMeshKey("http://localhost:8002");   // store it (IndexedDB/localStorage)
 *
 *   // phone A, offline
 *   const envelope = await sealClaim({ consent: true, consent_text_version: "v1", language: "bn",
 *                                      fields: { name: "...", village: "..." }, submit: true }, key);
 *   const { text, fitsInQr } = envelopeText(envelope);  // QR code if it fits, else share as a file
 *
 *   // phone B, back online
 *   const { receipt } = await deliverEnvelope("http://localhost:8002", envelope);
 *   // carry receipt back to phone A (or phone A asks later): await fetchReceipt(base, envelope.claim_id)
 *   await verifyReceipt(receipt, key)   // true -> show "Your claim reached the relief office"
 *
 * Payload fields: consent (required, true), consent_text_version, language, fields (Member 2's
 * claim fields), audio {data: base64, content_type}, photos [{data: base64, content_type, lat,
 * lon, taken_at}], submit. Works in browsers and Node 18+ (WebCrypto).
 */

const ALG = "RSA-OAEP-256+A256GCM";
// A QR code holds at most ~2,950 bytes; keep a margin. Photos and voice notes need the file route.
export const QR_MAX_CHARS = 2800;

const subtle = globalThis.crypto.subtle;
const enc = new TextEncoder();

function toB64(bytes) {
  let s = "";
  const b = new Uint8Array(bytes);
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000));
  return btoa(s);
}

function fromB64(text) {
  return Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
}

/** The header is bound to the ciphertext (AES-GCM additional data): it cannot be altered. */
export function headerBytes(env) {
  return enc.encode(`${env.v}|${env.claim_id}|${env.created_at}|${env.priority}`);
}

/** Server key and limits. Fetch while online and keep it: phone A needs it with no network. */
export async function fetchMeshKey(base, fetchImpl = fetch) {
  const r = await fetchImpl(`${base}/mesh/public-key`);
  if (!r.ok) throw new Error(`mesh key: HTTP ${r.status}`);
  return r.json();
}

/** Seal a claim payload with the server's public key. Returns the envelope (plain JSON). */
export async function sealClaim(payload, key, { priority = "normal", claimId, createdAt } = {}) {
  if (payload?.consent !== true) throw new Error("payload.consent must be true (the claimant agreed)");
  if (!(key.priorities || ["urgent", "normal"]).includes(priority)) throw new Error(`bad priority ${priority}`);
  const env = {
    v: 1,
    claim_id: claimId || globalThis.crypto.randomUUID(),
    created_at: createdAt || new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    priority,
    alg: ALG,
  };
  const plain = enc.encode(JSON.stringify(payload));
  if (key.max_payload_bytes && plain.length > key.max_payload_bytes) {
    throw new Error(`claim is ${plain.length} bytes; the limit is ${key.max_payload_bytes}. Use a smaller photo.`);
  }
  const rsa = await subtle.importKey("spki", fromB64(key.public_key_spki), { name: "RSA-OAEP", hash: "SHA-256" },
                                     false, ["encrypt"]);
  const aes = await subtle.generateKey({ name: "AES-GCM", length: 256 }, true, ["encrypt"]);
  const iv = globalThis.crypto.getRandomValues(new Uint8Array(12));
  const ct = await subtle.encrypt({ name: "AES-GCM", iv, additionalData: headerBytes(env) }, aes, plain);
  const wrapped = await subtle.encrypt({ name: "RSA-OAEP" }, rsa, await subtle.exportKey("raw", aes));
  return { ...env, key: toB64(wrapped), iv: toB64(iv), ct: toB64(ct) };
}

/** Text to put in a QR code or a .claim.json file, and whether it fits in one QR code. */
export function envelopeText(envelope) {
  const text = JSON.stringify(envelope);
  return { text, fitsInQr: text.length <= QR_MAX_CHARS };
}

/** Phone B: read an envelope from a scanned QR code or an opened file. */
export function parseEnvelope(text) {
  const env = JSON.parse(text);
  if (![1, 2].includes(env?.v) || env?.alg !== ALG || !env.claim_id || !env.ct) throw new Error("not an Aapke Liye claim envelope");
  return env;
}

/** Phone B, online: deliver. 503 = keep the envelope and retry later. */
export async function deliverEnvelope(base, envelope, fetchImpl = fetch) {
  const r = await fetchImpl(`${base}/mesh/envelopes`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(envelope),
  });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const err = new Error(body.detail || `HTTP ${r.status}`);
    err.status = r.status;
    err.retry = r.status === 503 || r.status === 409;   // try again later; others will never work
    throw err;
  }
  return body;            // {status, receipt}
}

/** Anyone online: has this claim arrived? null if not yet. */
export async function fetchReceipt(base, claimId, fetchImpl = fetch) {
  const r = await fetchImpl(`${base}/mesh/receipts/${encodeURIComponent(claimId)}`);
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`receipt: HTTP ${r.status}`);
  return r.json();
}

/** The exact text the server signs in a receipt. */
export function receiptCanonical(receipt) {
  return enc.encode(`${receipt.claim_id}|${receipt.created_at}|${receipt.message}`);
}

/** Check the receipt really came from the server. Prefers the P-256 signature (works in every
 *  browser and Android WebView); falls back to Ed25519 where the browser supports it. */
export async function verifyReceipt(receipt, key) {
  if (!receipt || !key) return false;
  try {
    if (receipt.signature_p256 && key.receipt_public_key_p256) {
      const pub = await subtle.importKey("spki", fromB64(key.receipt_public_key_p256),
                                         { name: "ECDSA", namedCurve: "P-256" }, false, ["verify"]);
      return await subtle.verify({ name: "ECDSA", hash: "SHA-256" }, pub, fromB64(receipt.signature_p256),
                                 receiptCanonical(receipt));
    }
    const pub = await subtle.importKey("raw", fromB64(key.receipt_public_key), { name: "Ed25519" }, false, ["verify"]);
    return await subtle.verify({ name: "Ed25519" }, pub, fromB64(receipt.signature), receiptCanonical(receipt));
  } catch {
    return false;          // unsupported algorithm or bad data: treat as not verified
  }
}

/* ------------------------------------------------------------------------------------------
 * Version 2: one sealed package with EVERYTHING the claim needs, for automatic phone-to-phone
 * relay (Android app) or any other route (file, upload, QR for small claims).
 *
 *   payload = { consent: true, consent_text_version, language, disaster_type, fields,
 *               photos:    [{ data|bytes, content_type, lat, lon, accuracy_m, taken_at, captured_in_app }],
 *               documents: [{ data|bytes, content_type, filename, doc_type, source }],
 *               audio: { data|bytes, content_type } (optional), submit: true }
 *
 * The phone's own key (ECDSA P-256) signs the header + a fingerprint of the sealed bytes, so:
 *   - relay phones can reject a corrupted or altered copy without being able to read it,
 *   - the server can prove the GPS/time/photo fingerprints were not changed after sealing,
 *   - nobody can replace someone else's claim (the server ties a claim ID to the first key).
 * The claimant keeps `claim_token` (returned by sealClaimPackage) to track the claim later.
 * ------------------------------------------------------------------------------------------ */

export const PACKAGE_VERSION = 2;
export const DEFAULT_TTL_SECONDS = 7 * 24 * 3600;

const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
export async function sha256Hex(bytes) { return hex(await subtle.digest("SHA-256", bytes)); }

function randomToken(n = 24) {
  const b = globalThis.crypto.getRandomValues(new Uint8Array(n));
  return toB64(b).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** A new signing key for this phone. Keep the returned CryptoKeyPair (IndexedDB can store it). */
export async function createDeviceKey() {
  const pair = await subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, false, ["sign", "verify"]);
  const spki = toB64(await subtle.exportKey("spki", pair.publicKey));
  return { privateKey: pair.privateKey, publicKey: pair.publicKey, spki };
}

/** Header v2 = additional data of the AES-GCM seal, and part of the signed text. */
export function headerBytesV2(env) {
  return enc.encode(`${env.v}|${env.claim_id}|${env.created_at}|${env.priority}|${env.expires_at}|${env.device_key}`);
}

/** The text the phone signs: header + "|" + SHA-256 (hex) of the ciphertext bytes. */
export async function signedTextV2(env) {
  const head = `${env.v}|${env.claim_id}|${env.created_at}|${env.priority}|${env.expires_at}|${env.device_key}`;
  return enc.encode(`${head}|${await sha256Hex(fromB64(env.ct))}`);
}

async function fileEntry(item, extra) {
  const bytes = item.bytes ? new Uint8Array(item.bytes) : fromB64(item.data);
  const { bytes: _b, data: _d, ...meta } = item;
  return { ...meta, ...extra, size: bytes.length, sha256: await sha256Hex(bytes), data: toB64(bytes) };
}

/** Seal a full claim (fields + photos + documents) into one package. Returns
 *  { envelope, claim_token }. envelope is plain JSON, safe to hand to any relay.
 * @param {any} payload
 * @param {any} key  server key info from fetchMeshKey()
 * @param {{privateKey: CryptoKey, spki: string}} deviceKey  from createDeviceKey()
 * @param {{priority?: string, claimId?: string, createdAt?: string, ttlSeconds?: number, claimToken?: string}} [options]
 * @returns {Promise<{envelope: any, claim_token: string}>}
 */
export async function sealClaimPackage(payload, key, deviceKey, {
  priority = "normal", claimId, createdAt, ttlSeconds = DEFAULT_TTL_SECONDS, claimToken,
} = {}) {
  if (payload?.consent !== true) throw new Error("payload.consent must be true (the claimant agreed)");
  if (!deviceKey?.privateKey || !deviceKey?.spki) throw new Error("deviceKey from createDeviceKey() is required");
  if (!(key.priorities || ["urgent", "normal"]).includes(priority)) throw new Error(`bad priority ${priority}`);

  const created = createdAt || new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  const expires = new Date(Date.parse(created) + ttlSeconds * 1000).toISOString().replace(/\.\d{3}Z$/, "Z");
  const claim_token = claimToken || randomToken();
  const photos = await Promise.all((payload.photos || []).map((p) => fileEntry(p, {})));
  const documents = await Promise.all((payload.documents || []).map((d) => fileEntry(d, {})));
  const audio = payload.audio ? await fileEntry(payload.audio, {}) : undefined;

  const inner = {
    ...payload, photos, documents, ...(audio ? { audio } : {}),
    claim_token,
    device_key_sha256: await sha256Hex(fromB64(deviceKey.spki)),
    sealed_at: created,
  };
  const plain = enc.encode(JSON.stringify(inner));
  const limit = key.max_package_bytes || key.max_payload_bytes;
  if (limit && plain.length > limit) {
    throw new Error(`claim package is ${Math.round(plain.length / 1024)} KB; the limit is ${Math.round(limit / 1024)} KB. Use fewer or smaller files.`);
  }

  const env = {
    v: PACKAGE_VERSION,
    claim_id: claimId || globalThis.crypto.randomUUID(),
    created_at: created,
    priority,
    expires_at: expires,
    device_key: deviceKey.spki,
    alg: ALG,
  };
  const rsa = await subtle.importKey("spki", fromB64(key.public_key_spki), { name: "RSA-OAEP", hash: "SHA-256" },
                                     false, ["encrypt"]);
  const aes = await subtle.generateKey({ name: "AES-GCM", length: 256 }, true, ["encrypt"]);
  const iv = globalThis.crypto.getRandomValues(new Uint8Array(12));
  const ct = await subtle.encrypt({ name: "AES-GCM", iv, additionalData: headerBytesV2(env) }, aes, plain);
  const wrapped = await subtle.encrypt({ name: "RSA-OAEP" }, rsa, await subtle.exportKey("raw", aes));
  const sealed = { ...env, key: toB64(wrapped), iv: toB64(iv), ct: toB64(ct) };
  const sig = await subtle.sign({ name: "ECDSA", hash: "SHA-256" }, deviceKey.privateKey, await signedTextV2(sealed));
  sealed.sig = toB64(sig);                       // raw r||s (64 bytes)
  return { envelope: sealed, claim_token };
}

/** Any phone: is this package intact and signed by the phone that made it? (Cannot read it.) */
export async function verifyPackage(envelope) {
  try {
    if (envelope?.v !== 2) return false;
    if (Date.parse(envelope.expires_at) < Date.now()) return false;
    const pub = await subtle.importKey("spki", fromB64(envelope.device_key),
                                       { name: "ECDSA", namedCurve: "P-256" }, false, ["verify"]);
    return await subtle.verify({ name: "ECDSA", hash: "SHA-256" }, pub, fromB64(envelope.sig),
                               await signedTextV2(envelope));
  } catch {
    return false;
  }
}
