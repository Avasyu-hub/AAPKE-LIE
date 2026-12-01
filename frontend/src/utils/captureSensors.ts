// Phone sensors around the moment of a photo, signed into its proof. A real hand-held photo of a
// house shows a little hand shake and a camera focused metres away; a photo of a screen or printout
// is focused within arm's reach (often with the phone pointing down at a table), and a computer or
// emulator has no motion sensors at all. Values are only what the phone/browser exposes: anything
// missing is sent as null and simply not used.
import type { CaptureSensors } from './captureProof';

type Sample = { t: number; ax: number; ay: number; az: number; g: number };

export class SensorRecorder {
  private samples: Sample[] = [];
  private heading: number | null = null;
  private onMotion = (e: DeviceMotionEvent) => {
    const a = e.accelerationIncludingGravity;
    if (!a || a.x == null || a.y == null || a.z == null) return;
    const r = e.rotationRate;
    const g = r ? (Math.abs(r.alpha || 0) + Math.abs(r.beta || 0) + Math.abs(r.gamma || 0)) / 3 : 0;
    const now = performance.now();
    this.samples.push({ t: now, ax: a.x, ay: a.y, az: a.z, g });
    while (this.samples.length && now - this.samples[0].t > 2000) this.samples.shift();
  };
  private onOrient = (e: DeviceOrientationEvent & { webkitCompassHeading?: number }) => {
    if (typeof e.webkitCompassHeading === 'number') this.heading = e.webkitCompassHeading;
    else if (e.absolute && typeof e.alpha === 'number') this.heading = (360 - e.alpha) % 360;
  };

  async start() {
    try {
      const DM = (window as any).DeviceMotionEvent;
      if (DM && typeof DM.requestPermission === 'function') await DM.requestPermission().catch(() => undefined); // iPhone
    } catch {
      /* sensors stay off: the proof just has no motion values */
    }
    window.addEventListener('devicemotion', this.onMotion);
    window.addEventListener('deviceorientationabsolute' as any, this.onOrient as any);
    window.addEventListener('deviceorientation', this.onOrient as any);
  }

  stop() {
    window.removeEventListener('devicemotion', this.onMotion);
    window.removeEventListener('deviceorientationabsolute' as any, this.onOrient as any);
    window.removeEventListener('deviceorientation', this.onOrient as any);
    this.samples = [];
  }

  /** Snapshot at the click: the last 1.5 s of motion, the camera's settings, tilt and compass. */
  read(track: MediaStreamTrack | null): CaptureSensors {
    const now = performance.now();
    const recent = this.samples.filter((s) => now - s.t <= 1500);
    let accelStd: number | null = null;
    let gyroMean: number | null = null;
    if (recent.length >= 3) {
      const mags = recent.map((s) => Math.hypot(s.ax, s.ay, s.az));
      const mean = mags.reduce((x, y) => x + y, 0) / mags.length;
      accelStd = Math.sqrt(mags.reduce((x, y) => x + (y - mean) ** 2, 0) / mags.length);
      gyroMean = recent.reduce((x, s) => x + s.g, 0) / recent.length;
    }
    const last = recent[recent.length - 1];
    // pitch: 90 = phone upright (camera looking ahead), 0 = flat (camera looking straight down)
    const pitch = last ? (Math.atan2(Math.hypot(last.ax, last.ay), Math.abs(last.az)) * 180) / Math.PI : null;
    const roll = last ? (Math.atan2(last.ax, last.ay) * 180) / Math.PI : null;
    const st: any = track && typeof track.getSettings === 'function' ? track.getSettings() : {};
    const round = (v: any, d = 3) => (typeof v === 'number' && isFinite(v) ? Math.round(v * 10 ** d) / 10 ** d : null);
    const ua = navigator.userAgent || '';
    const mobile = (navigator as any).userAgentData?.mobile ?? /Android|iPhone|iPad|Mobile/i.test(ua);
    return {
      focus_m: round(st.focusDistance),
      focus_mode: typeof st.focusMode === 'string' ? st.focusMode : null,
      zoom: round(st.zoom, 2),
      motion: { samples: recent.length, accel_std: round(accelStd, 4), gyro_mean: round(gyroMean, 3) },
      tilt: { pitch: round(pitch, 1), roll: round(roll, 1) },
      heading: round(this.heading, 1),
      mobile: !!mobile,
    };
  }
}
