// src/utils/appUpdate.ts
// Keeps the Android app up to date without the family reinstalling it.
//
// Every GitHub build publishes three files on the "app-latest" release: the APK, the app's screens
// as a zip ("bundle") and a small manifest. The server passes the manifest on at GET /app/latest.
//
// - Same native part (camera, mesh, Bluetooth code unchanged): the new screens are downloaded
//   quietly and used from the next time the app opens. No reinstall. They keep working offline.
// - Native part changed: the app shows "New version available" with a download button for the APK.
//
// Safety: a new bundle must report "ready" within 10 s of starting, otherwise the plugin goes back to
// the screens that came with the APK. Bundles are checked against the SHA-256 in the manifest.
import { Capacitor } from '@capacitor/core';
import { LiveUpdate } from '@capawesome/capacitor-live-update';

const API_URL = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '');
/** Fingerprint of the native part this bundle was built for (set by the GitHub build). */
export const NATIVE_FP = import.meta.env.VITE_NATIVE_FP || '';
/** Id of the screens bundle that is running now (set by the GitHub build). */
export const BUNDLE_ID = import.meta.env.VITE_BUNDLE_ID || '';

export interface AppManifest {
  versionCode: number;
  nativeFp: string;
  bundleId: string;
  bundleUrl: string;
  checksum: string;
  apkUrl: string;
  notes?: string;
  builtAt?: string;
}

export type UpdateState =
  | { kind: 'none' }
  | { kind: 'apk'; apkUrl: string; notes?: string } // reinstall needed (native part changed)
  | { kind: 'ready'; notes?: string }; // new screens downloaded, used from next start

const usesLiveUpdate = () => Capacitor.isNativePlatform() && Capacitor.isPluginAvailable('LiveUpdate');

/** Tells the plugin the screens started fine. Must run early on every start (else roll back). */
export async function markAppReady(): Promise<void> {
  if (!usesLiveUpdate()) return;
  try {
    await LiveUpdate.ready();
  } catch {
    // not fatal
  }
}

async function fetchManifest(): Promise<AppManifest | null> {
  if (!API_URL) return null;
  try {
    const r = await fetch(`${API_URL}/app/latest`, { cache: 'no-store' });
    if (!r.ok) return null;
    const m = await r.json();
    return m && m.available && m.bundleId ? (m as AppManifest) : null;
  } catch {
    return null;
  }
}

/** Decides what to do from the published manifest. Exported for tests. */
export function decide(
  m: AppManifest | null,
  here: { nativeFp: string; bundleId: string; versionCode: number },
): 'none' | 'apk' | 'bundle' {
  if (!m || !here.nativeFp) return 'none'; // builds without a fingerprint (local/dev) never update
  if (m.nativeFp !== here.nativeFp) return m.versionCode > here.versionCode ? 'apk' : 'none';
  return m.bundleId !== here.bundleId ? 'bundle' : 'none';
}

let running: Promise<UpdateState> | null = null;

/** Checks for an update once per app start (safe to call many times). */
export function checkForUpdate(): Promise<UpdateState> {
  if (!running) running = doCheck();
  return running;
}

async function doCheck(): Promise<UpdateState> {
  if (!usesLiveUpdate() || !navigator.onLine) return { kind: 'none' };
  const m = await fetchManifest();
  let versionCode = 0;
  try {
    versionCode = Number((await LiveUpdate.getVersionCode()).versionCode) || 0;
  } catch {
    // keep 0
  }
  const action = decide(m, { nativeFp: NATIVE_FP, bundleId: BUNDLE_ID, versionCode });
  if (!m || action === 'none') return { kind: 'none' };
  if (action === 'apk') return { kind: 'apk', apkUrl: m.apkUrl, notes: m.notes };
  try {
    const next = await LiveUpdate.getNextBundle().catch(() => ({ bundleId: null as string | null }));
    if (next.bundleId !== m.bundleId) {
      try {
        await LiveUpdate.downloadBundle({ url: m.bundleUrl, bundleId: m.bundleId, checksum: m.checksum });
      } catch (e: unknown) {
        const code = (e as { code?: string })?.code;
        if (code !== 'BUNDLE_ALREADY_EXISTS') throw e;
      }
      await LiveUpdate.setNextBundle({ bundleId: m.bundleId });
    }
    return { kind: 'ready', notes: m.notes };
  } catch {
    return { kind: 'none' }; // try again next start
  }
}

/** Starts the new screens now (only offered on the home screen, never in the middle of a claim). */
export async function applyNow(): Promise<void> {
  if (usesLiveUpdate()) await LiveUpdate.reload();
}
