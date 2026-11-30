/**
 * Builds ONE sealed package for a claim made with no signal: form fields, every photo
 * (compressed, with its GPS + time), the voice note or typed text, and the family's vault /
 * DigiLocker documents kept on this phone. The package is signed by this phone and can only
 * be opened by the relief server. See utils/mesh.js (sealClaimPackage) for the format.
 */
import * as mesh from './mesh.js';
import { getKeyVal, getOfflineClaim, getOfflineQueue, getVaultFile, setKeyVal, getLocalHousehold } from './indexedDB';
import type { ClaimOut } from '../types/api';

const DEVICE_KEY = 'mesh_device_key_v1';
const PHOTO_MAX_PX = 1600;
const PHOTO_QUALITY = 0.72;
const DOC_IMAGE_MAX_PX = 2000;
const DOC_IMAGE_QUALITY = 0.8;
const MAX_PDF_BYTES = 2.5 * 1024 * 1024;

const FIELDS = ['name', 'phone', 'village', 'district', 'state', 'disaster_type', 'date_of_incident', 'losses',
  'documents_lost', 'bank_account_available', 'vulnerability', 'crop_insured', 'is_hilly'];

/** This phone's signing key (made once, kept on the phone; the private part cannot be exported). */
export async function getDeviceKey(): Promise<{ privateKey: CryptoKey; publicKey: CryptoKey; spki: string }> {
  const saved = await getKeyVal<{ privateKey: CryptoKey; publicKey: CryptoKey; spki: string }>(DEVICE_KEY).catch(() => undefined);
  if (saved?.privateKey && saved?.spki) return saved;
  const key = await mesh.createDeviceKey();
  await setKeyVal(DEVICE_KEY, key);
  return key;
}

/** Shrinks a photo to at most `maxPx` on its long side as JPEG. Falls back to the original. */
export async function compressImage(blob: Blob, maxPx = PHOTO_MAX_PX, quality = PHOTO_QUALITY): Promise<Blob> {
  if (!blob.type.startsWith('image/') || typeof createImageBitmap !== 'function') return blob;
  try {
    const bmp = await createImageBitmap(blob);
    const scale = Math.min(1, maxPx / Math.max(bmp.width, bmp.height));
    const w = Math.max(1, Math.round(bmp.width * scale));
    const h = Math.max(1, Math.round(bmp.height * scale));
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    canvas.getContext('2d')!.drawImage(bmp, 0, 0, w, h);
    bmp.close?.();
    const out = await new Promise<Blob | null>((r) => canvas.toBlob(r, 'image/jpeg', quality));
    return out && out.size < blob.size ? out : blob;
  } catch {
    return blob;
  }
}

const bytesOf = async (b: Blob) => new Uint8Array(await b.arrayBuffer());

export interface BuiltPackage {
  envelope: any;              // sealed JSON, safe to hand to any phone
  claimToken: string;         // keep secret: lets this phone track the claim later
  claimId: string;            // ID the claim will have on the server
  sizeKb: number;
  photos: number;
  documents: number;
  skipped: string[];          // anything left out, in plain words
}

/** Same package ID every time one claim is sealed, so it is filed once however many phones carry it. */
function packageIdFor(localId: string): { id: string; createdAt: string; token: string } {
  const KEY = 'aapke_liye_mesh_ids_v2';
  let ids: Record<string, { id: string; createdAt: string; token: string }> = {};
  try {
    ids = JSON.parse(localStorage.getItem(KEY) || '{}');
  } catch {
    ids = {};
  }
  if (!ids[localId]) {
    const t = crypto.getRandomValues(new Uint8Array(24));
    const token = btoa(String.fromCharCode(...t)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    ids[localId] = { id: crypto.randomUUID(), createdAt: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'), token };
    try {
      localStorage.setItem(KEY, JSON.stringify(ids));
    } catch {
      // ignore
    }
  }
  return ids[localId];
}

export async function buildClaimPackage(
  localClaimId: string,
  serverKey: any,
  opts: { household?: { id: string; token: string; digilockerDocs: string[] } | null } = {}
): Promise<BuiltPackage> {
  const claim = (await getOfflineClaim(localClaimId)) as ClaimOut | null;
  if (!claim) throw new Error('This claim is not saved on this phone.');
  const queue = (await getOfflineQueue()).filter((q) => q.claimId === localClaimId);
  const skipped: string[] = [];

  const fields: Record<string, any> = {};
  for (const k of FIELDS) {
    const v = (claim.fields as any)?.[k];
    if (v !== undefined && v !== null && v !== '') fields[k] = v;
  }

  const photos: any[] = [];
  for (const q of queue.filter((x) => x.type === 'photo' && x.blob)) {
    const m = q.metadata || {};
    // Only in-app camera photos travel: the server refuses any photo without the signed proof.
    // The photo is sent exactly as signed (the camera already made it small); re-compressing it
    // would change its fingerprint and break the proof.
    if (!m.capture_proof || !m.capture_sig) continue;
    photos.push({
      bytes: await bytesOf(q.blob!),
      content_type: q.blob!.type || 'image/jpeg',
      filename: m.name || 'photo.jpg',
      lat: typeof m.lat === 'number' ? m.lat : null,
      lon: typeof m.lon === 'number' ? m.lon : null,
      accuracy_m: typeof m.accuracy_m === 'number' ? m.accuracy_m : null,
      taken_at: m.taken_at || null,
      captured_in_app: true,
      capture_proof: m.capture_proof,
      capture_sig: m.capture_sig,
    });
  }

  const audioItems = queue.filter((x) => x.type === 'audio' && x.blob);
  const audioItem = audioItems[audioItems.length - 1];
  const audio = audioItem
    ? { bytes: await bytesOf(audioItem.blob!), content_type: (audioItem.blob!.type || 'audio/webm').split(';')[0] }
    : undefined;
  const text = queue.filter((x) => x.type === 'text' && x.text).map((x) => x.text).join('\n').trim();

  // Documents:
  //  - DigiLocker ones do NOT travel: the package only names them, and the server fetches them from
  //    the family's DigiLocker when the claim arrives (with the consent they gave once, online).
  //  - Documents the family uploaded themselves (photo of a passbook...) travel as files.
  const documents: any[] = [];
  const hhRef = opts.household || null;
  const hhId = hhRef?.id || (claim as any).household_id || null;
  if (hhId) {
    const hh = await getLocalHousehold(hhId);
    for (const d of hh?.documents || []) {
      if (String(d.source || '').startsWith('digilocker')) continue;
      const f = await getVaultFile(hhId, String(d.id)).catch(() => undefined);
      if (!f) {
        skipped.push(`${d.doc_type.replace(/_/g, ' ')} (not saved on this phone yet)`);
        continue;
      }
      let blob = f.blob;
      if (blob.type.startsWith('image/')) blob = await compressImage(blob, DOC_IMAGE_MAX_PX, DOC_IMAGE_QUALITY);
      else if (blob.size > MAX_PDF_BYTES) {
        skipped.push(`${d.doc_type.replace(/_/g, ' ')} (file too large to carry)`);
        continue;
      }
      documents.push({
        bytes: await bytesOf(blob),
        content_type: (blob.type || f.content_type || 'application/pdf').split(';')[0],
        filename: f.filename,
        doc_type: d.doc_type,
        source: 'vault',
      });
    }
  }

  const { id, createdAt, token } = packageIdFor(localClaimId);
  const priority = (claim.fields?.vulnerability || []).length > 0 ? 'urgent' : 'normal';
  const payload: any = {
    consent: true,
    consent_text_version: claim.consent_text_version || 'v1',
    language: claim.language,
    disaster_type: claim.disaster_type || fields.disaster_type || 'disaster',
    fields,
    photos,
    documents,
    ...(audio ? { audio } : {}),
    ...(text ? { text } : {}),
    ...(hhRef?.token ? { household: { id: hhRef.id, token: hhRef.token, digilocker_docs: hhRef.digilockerDocs } } : {}),
    submit: true,
  };

  const device = await getDeviceKey();
  let sealed;
  try {
    sealed = await mesh.sealClaimPackage(payload, serverKey, device, { priority, claimId: id, createdAt, claimToken: token });
  } catch (e: any) {
    // Too big: drop documents first, then keep only the first photos, so the core claim still travels.
    if (!/limit/.test(String(e?.message))) throw e;
    if (payload.documents.length) skipped.push(`${payload.documents.length} document(s) (claim too large)`);
    payload.documents = [];
    while (true) {
      try {
        sealed = await mesh.sealClaimPackage(payload, serverKey, device, { priority, claimId: id, createdAt, claimToken: token });
        break;
      } catch (e2: any) {
        if (!/limit/.test(String(e2?.message)) || payload.photos.length <= 1) throw e2;
        payload.photos.pop();
        skipped.push('1 photo (claim too large)');
      }
    }
  }
  const json = JSON.stringify(sealed.envelope);
  return {
    envelope: sealed.envelope,
    claimToken: sealed.claim_token,
    claimId: sealed.envelope.claim_id,
    sizeKb: Math.round(json.length / 1024),
    photos: payload.photos.length,
    documents: payload.documents.length,
    skipped,
  };
}
