/**
 * Automatic phone-to-phone relay (Android app only).
 *
 * In the installed app, a claim made with no signal is sealed into one package and handed to
 * the native relay service. Nearby phones with the app pick it up and pass it on by themselves
 * (Bluetooth + Wi-Fi, no internet) until one of them gets internet and delivers it. The server's
 * signed receipt travels back the same way. In a normal browser this is unavailable and the
 * manual QR / file hand-off on the Mesh page is used instead.
 */
import { Capacitor, registerPlugin, type PluginListenerHandle } from '@capacitor/core';
import * as mesh from './mesh.js';
import { buildClaimPackage, type BuiltPackage } from './meshPackage';
import { getOfflineClaim, getOfflineQueue, removeQueueItem, saveOfflineClaim } from './indexedDB';

export interface RelayStatus {
  carrying: number;
  own: number;
  receipts: number;
  bytes: number;
  relayAllowed: boolean;
  ownWaiting: string[];
  ownDelivered: string[];
  running: boolean;
  enabled: boolean;
  configured: boolean;
  peers: number;
  bluetoothOn: boolean;
  wifiOn: boolean;
  missingPermissions: string[];
  battery: number;
  charging: boolean;
  lastEvent: string;
  nodeId: string;
}

interface MeshRelayPlugin {
  configure(o: { serverUrl: string; keyInfo: string }): Promise<void>;
  requestPermissions(): Promise<{ requested: boolean; missingBefore: string[] }>;
  start(): Promise<RelayStatus>;
  stop(): Promise<void>;
  enqueue(o: { envelope: string }): Promise<RelayStatus & { claimId: string }>;
  status(): Promise<RelayStatus>;
  receipt(o: { claimId: string }): Promise<{ receipt: string | null }>;
  openSettings(o: { which: 'bluetooth' | 'wifi' | 'app' }): Promise<void>;
  addListener(event: 'receipt', cb: (e: { claimId: string; own: boolean; receipt: string }) => void): Promise<PluginListenerHandle>;
  addListener(event: 'change', cb: () => void): Promise<PluginListenerHandle>;
}

const MeshRelay = registerPlugin<MeshRelayPlugin>('MeshRelay');
const LINKS_KEY = 'aapke_liye_relay_links';  // local offline claim id -> server claim id

export function nativeRelayAvailable(): boolean {
  return Capacitor.isNativePlatform() && Capacitor.isPluginAvailable('MeshRelay');
}

/** Give the relay the server address and key (call whenever we are online). */
export async function configureRelay(serverUrl: string, keyInfo: any): Promise<void> {
  if (!nativeRelayAvailable()) return;
  if (!/^https?:\/\//.test(serverUrl)) throw new Error('The app needs the full server address (VITE_API_URL) to relay claims.');
  await MeshRelay.configure({ serverUrl, keyInfo: JSON.stringify(keyInfo) });
}

export async function relayStatus(): Promise<RelayStatus | null> {
  if (!nativeRelayAvailable()) return null;
  return MeshRelay.status();
}

/** Ask for "Nearby devices" permission, then turn the relay on. Returns the status afterwards. */
export async function enableRelay(): Promise<RelayStatus> {
  let s = await MeshRelay.status();
  if (s.missingPermissions.length) {
    await MeshRelay.requestPermissions();
    // The permission dialog is asynchronous: wait for the answer (up to ~60 s).
    for (let i = 0; i < 60; i++) {
      await new Promise((r) => setTimeout(r, 1000));
      s = await MeshRelay.status();
      if (!s.missingPermissions.length) break;
    }
    if (s.missingPermissions.length) {
      throw new Error('Please allow "Nearby devices" for Aapke Liye (in Settings > Apps > Aapke Liye > Permissions).');
    }
  }
  return MeshRelay.start();
}

export const disableRelay = () => MeshRelay.stop();
export const openRelaySettings = (which: 'bluetooth' | 'wifi' | 'app') => MeshRelay.openSettings({ which });

function readLinks(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(LINKS_KEY) || '{}');
  } catch {
    return {};
  }
}

export function relayedServerId(localClaimId: string): string | null {
  return readLinks()[localClaimId] || null;
}

/**
 * Seal an offline claim (fields + photos + voice/text + vault documents) and hand it to the
 * relay. The normal "send when signal returns" queue for this claim is cleared, because the
 * package already contains everything and this phone also uploads it itself when online.
 */
export async function sendClaimViaRelay(
  localClaimId: string,
  serverKey: any,
  saveToken: (claimId: string, token: string) => void,
  household?: { id: string; token: string; digilockerDocs: string[] } | null
): Promise<BuiltPackage> {
  const pkg = await buildClaimPackage(localClaimId, serverKey, { household });
  if (!(await mesh.verifyPackage(pkg.envelope))) throw new Error('Could not seal the claim correctly. Please try again.');
  await MeshRelay.enqueue({ envelope: JSON.stringify(pkg.envelope) });

  saveToken(pkg.claimId, pkg.claimToken);  // lets this phone track the claim on the server later
  const links = readLinks();
  links[localClaimId] = pkg.claimId;
  try {
    localStorage.setItem(LINKS_KEY, JSON.stringify(links));
  } catch {
    // ignore
  }
  for (const q of await getOfflineQueue()) if (q.claimId === localClaimId) await removeQueueItem(q.id);

  const local = await getOfflineClaim(localClaimId);
  if (local) {
    (local as any).relay_claim_id = pkg.claimId;
    (local as any).submit_pending = false;
    local.history = [
      ...local.history,
      { status: 'Draft', note: 'Sealed and handed to nearby phones: it travels by itself until it reaches the office', at: new Date().toISOString() },
    ];
    await saveOfflineClaim(local);
  }
  return pkg;
}

/** Called when a receipt for one of our claims comes back (through the mesh or our own upload). */
export function onRelayReceipt(
  serverKey: () => Promise<any>,
  cb: (e: { claimId: string; verified: boolean; localClaimId: string | null }) => void
): () => void {
  if (!nativeRelayAvailable()) return () => {};
  let handle: PluginListenerHandle | null = null;
  MeshRelay.addListener('receipt', async (e) => {
    if (!e.own) return;
    let verified = false;
    try {
      verified = await mesh.verifyReceipt(JSON.parse(e.receipt), await serverKey());
    } catch {
      verified = false;
    }
    const local = Object.entries(readLinks()).find(([, server]) => server === e.claimId)?.[0] || null;
    if (local && verified) {
      const c = await getOfflineClaim(local);
      if (c) {
        (c as any).relay_delivered_at = new Date().toISOString();
        c.history = [...c.history, { status: 'Submitted', note: 'Your claim reached the relief office', at: new Date().toISOString() }];
        await saveOfflineClaim(c);
      }
    }
    cb({ claimId: e.claimId, verified, localClaimId: local });
  }).then((h) => (handle = h));
  return () => {
    void handle?.remove();
  };
}

export function onRelayChange(cb: () => void): () => void {
  if (!nativeRelayAvailable()) return () => {};
  let handle: PluginListenerHandle | null = null;
  MeshRelay.addListener('change', cb).then((h) => (handle = h));
  return () => {
    void handle?.remove();
  };
}
