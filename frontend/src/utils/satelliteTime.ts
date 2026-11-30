// Time from the GPS satellites (Android app only; see SatelliteTimePlugin.java). Changing the date in
// the phone's Settings does not change it, and it works with no internet. On the website it is not
// available and every function returns null / does nothing.
import { Capacitor, registerPlugin } from '@capacitor/core';

export interface SatelliteFix {
  fix: boolean;
  satTimeMs?: number; // satellite time at this moment (fix time + time since the fix)
  fixSatTimeMs?: number;
  fixAgeMs?: number;
  phoneTimeMs: number; // the phone's own clock, for comparison
  lat?: number;
  lon?: number;
  accuracy?: number; // metres, -1 if unknown
  mock?: boolean; // the fix came from a fake-GPS app
  autoTime: boolean; // "Automatic date & time" is on
}

interface SatelliteTimePlugin {
  start(): Promise<{ available: boolean; reason?: string }>;
  latest(): Promise<SatelliteFix>;
  stop(): Promise<void>;
}

const SatelliteTime = registerPlugin<SatelliteTimePlugin>('SatelliteTime');

export function satelliteTimeAvailable(): boolean {
  return Capacitor.isNativePlatform() && Capacitor.isPluginAvailable('SatelliteTime');
}

export async function startSatelliteTime(): Promise<boolean> {
  if (!satelliteTimeAvailable()) return false;
  try {
    return (await SatelliteTime.start()).available;
  } catch {
    return false;
  }
}

export async function latestSatelliteFix(): Promise<SatelliteFix | null> {
  if (!satelliteTimeAvailable()) return null;
  try {
    return await SatelliteTime.latest();
  } catch {
    return null;
  }
}

export async function stopSatelliteTime(): Promise<void> {
  if (!satelliteTimeAvailable()) return;
  try {
    await SatelliteTime.stop();
  } catch {
    /* already stopped */
  }
}
