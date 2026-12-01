/**
 * Signed proof for a photo taken with the in-app camera.
 *
 * At the click the app records the live GPS fix and the time, then signs this JSON with the
 * phone's own key (ECDSA P-256, the same key the mesh relay uses; its private part never leaves
 * the phone). The server checks the signature and the photo's SHA-256, so neither the picture nor
 * its GPS/time can be changed afterwards. When online, the proof also carries a one-time code from
 * the server, which proves the photo was taken after that code was issued (time "server-verified").
 */
import { getDeviceKey } from './meshPackage';
import type { CaptureMeta } from '../types/api';
import type { SatelliteFix } from './satelliteTime';

const enc = new TextEncoder();

function toB64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = '';
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

async function sha256Hex(blob: Blob): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer());
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

const round = (v: number, places: number) => Math.round(v * 10 ** places) / 10 ** places;

/** Location for the photo: the GPS chip's own fix when the app has a better one (satellites only),
 *  else the browser's. Used for both the printed stamp and the signed proof, so they always match. */
export function chooseLocation(fix: GeolocationPosition | null, satIn?: SatelliteFix | null) {
  const sat = satIn && satIn.fix && satIn.satTimeMs ? satIn : null;
  const satAcc = sat?.accuracy ?? -1;
  if (sat && sat.lat != null && sat.lon != null && satAcc >= 0 && (!fix || satAcc <= fix.coords.accuracy)) {
    return {
      lat: round(sat.lat, 7), lon: round(sat.lon, 7), accuracy: round(satAcc, 1),
      locationAt: new Date(sat.satTimeMs! - (sat.fixAgeMs ?? 0)).toISOString(),
    };
  }
  if (fix) {
    return {
      lat: round(fix.coords.latitude, 7), lon: round(fix.coords.longitude, 7), accuracy: round(fix.coords.accuracy, 1),
      locationAt: new Date(fix.timestamp).toISOString(),
    };
  }
  return { lat: null, lon: null, accuracy: null, locationAt: null };
}

export interface CaptureInput {
  blob: Blob;
  claimId: string;
  nonce: string | null;
  capturedAt: Date;
  fix: GeolocationPosition | null;
  width: number;
  height: number;
  /** Android app: GPS-chip reading taken at the click (satellite time, fake-GPS check). */
  sat?: SatelliteFix | null;
  /** phone sensors at the click: camera focus distance, shake, tilt, compass */
  sensors?: CaptureSensors | null;
}

export interface CaptureSensors {
  focus_m: number | null;
  focus_mode: string | null;
  zoom: number | null;
  motion: { samples: number; accel_std: number | null; gyro_mean: number | null };
  tilt: { pitch: number | null; roll: number | null };
  heading: number | null;
  mobile: boolean;
}

export async function signCapture(input: CaptureInput): Promise<CaptureMeta> {
  const key = await getDeviceKey();
  const sat = input.sat && input.sat.fix && input.sat.satTimeMs ? input.sat : null;
  const { lat, lon, accuracy, locationAt } = chooseLocation(input.fix, input.sat);
  const capturedAt = input.capturedAt.toISOString(); // the phone's clock
  const proof = JSON.stringify({
    v: 1,
    kind: 'aapke-liye-photo',
    claim_id: input.claimId,
    sha256: await sha256Hex(input.blob),
    captured_at: capturedAt,
    lat,
    lon,
    accuracy_m: accuracy,
    location_at: locationAt,
    // Satellite time at the click (Android app): not affected by changing the phone's date.
    sat_time: sat ? new Date(sat.satTimeMs!).toISOString() : null,
    sat_fix_age_ms: sat ? Math.round(sat.fixAgeMs ?? 0) : null,
    mock_location: input.sat?.fix ? !!input.sat.mock : null,
    auto_time: input.sat ? input.sat.autoTime : null,
    sensors: input.sensors || null,
    nonce: input.nonce,
    device_key: key.spki,
    w: input.width,
    h: input.height,
  });
  // WebCrypto gives the raw 64-byte r||s signature; the server accepts that form.
  const sig = await crypto.subtle.sign({ name: 'ECDSA', hash: 'SHA-256' }, key.privateKey, enc.encode(proof));
  const trueTime = sat && !sat.mock ? new Date(sat.satTimeMs!).toISOString() : capturedAt;
  return { proof, sig: toB64(sig), lat, lon, accuracy_m: accuracy, captured_at: trueTime };
}
