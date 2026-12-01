// In-app camera for damage photos. There is deliberately no gallery or file option: a photo can only
// be taken here, live, and it leaves with its GPS fix and time stamped on it and signed on the phone.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Camera, Check, MapPin, RotateCcw, X, Clock, AlertTriangle } from 'lucide-react';
import { getPhotoNonce } from '../api/client';
import { chooseLocation, signCapture } from '../utils/captureProof';
import { latestSatelliteFix, startSatelliteTime, stopSatelliteTime } from '../utils/satelliteTime';
import { SensorRecorder } from '../utils/captureSensors';
import type { CaptureMeta } from '../types/api';

const MAX_PX = 1600; // same size the mesh relay sends, so the signed photo travels unchanged
const QUALITY = 0.8;
const GPS_WAIT_MS = 20000; // after this the photo may be taken without a location (it is marked so)

export interface CapturedPhoto {
  file: File;
  capture: CaptureMeta;
  previewUrl: string;
}

interface Props {
  open: boolean;
  /** what the photo is for: the claim id, or the family vault id for the "before" photo */
  claimId: string;
  onClose: () => void;
  onCaptured: (photo: CapturedPhoto) => void;
  /** where the one-time server code comes from (default: the claim's) */
  getNonce?: () => Promise<string | null>;
  title?: string;
}

function stampText(at: Date, loc: { lat: number | null; lon: number | null; accuracy: number | null }, noGps: string): [string, string] {
  const time = at.toLocaleString('en-IN', {
    day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit',
    hour12: false, timeZoneName: 'short',
  });
  const where = loc.lat != null && loc.lon != null
    ? `${loc.lat.toFixed(6)}, ${loc.lon.toFixed(6)}  ±${Math.round(loc.accuracy ?? 0)} m`
    : noGps;
  return [`Aapke Liye camera · ${time}`, where];
}

export const InAppCamera: React.FC<Props> = ({ open, claimId, onClose, onCaptured, getNonce, title }) => {
  const nonceFor = useCallback(() => (getNonce ? getNonce() : getPhotoNonce(claimId)), [getNonce, claimId]);
  const { t } = useTranslation();
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const fixRef = useRef<GeolocationPosition | null>(null);
  const nonceRef = useRef<string | null>(null);
  const sensorsRef = useRef<SensorRecorder | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fix, setFix] = useState<GeolocationPosition | null>(null);
  const [gpsError, setGpsError] = useState(false);
  const [waitedLong, setWaitedLong] = useState(false);
  const [now, setNow] = useState(new Date());
  const [busy, setBusy] = useState(false);
  const [shot, setShot] = useState<CapturedPhoto | null>(null);

  const stop = useCallback(() => {
    streamRef.current?.getTracks().forEach((tr) => tr.stop());
    streamRef.current = null;
  }, []);

  // Camera + live GPS + server code while the camera is open.
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    let watchId: number | null = null;
    setReady(false);
    setError(null);
    setShot(null);
    setFix(null);
    fixRef.current = null;
    setGpsError(false);
    setWaitedLong(false);

    (async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        setError(t('camera.unsupported', 'This browser cannot open the camera. Please use the Aapke Liye app or a phone browser.'));
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
          audio: false,
        });
        if (cancelled) {
          stream.getTracks().forEach((tr) => tr.stop());
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          await videoRef.current.play().catch(() => undefined);
        }
        setReady(true);
      } catch {
        setError(
          t(
            'camera.denied',
            'Camera access is needed. Allow the camera for Aapke Liye in your phone settings, then try again. Photos can only be taken with the app camera.'
          )
        );
      }
    })();

    if ('geolocation' in navigator) {
      watchId = navigator.geolocation.watchPosition(
        (pos) => {
          fixRef.current = pos;
          setFix(pos);
          setGpsError(false);
        },
        () => setGpsError(true),
        { enableHighAccuracy: true, maximumAge: 0, timeout: 30000 }
      );
    } else {
      setGpsError(true);
    }

    nonceFor().then((n) => {
      nonceRef.current = n;
    });
    // Android app: listen to the GPS chip for satellite time (works offline, ignores the date setting)
    startSatelliteTime();
    // phone sensors (shake, tilt, compass) for the photo proof
    sensorsRef.current = new SensorRecorder();
    sensorsRef.current.start();

    const tick = setInterval(() => setNow(new Date()), 1000);
    const waitTimer = setTimeout(() => setWaitedLong(true), GPS_WAIT_MS);
    return () => {
      cancelled = true;
      clearInterval(tick);
      clearTimeout(waitTimer);
      if (watchId != null) navigator.geolocation.clearWatch(watchId);
      stopSatelliteTime();
      sensorsRef.current?.stop();
      stop();
    };
  }, [open, claimId, stop, t, nonceFor]);

  if (!open) return null;

  const canShoot = ready && !busy && (fix != null || waitedLong || gpsError);

  const takePhoto = async () => {
    const video = videoRef.current;
    if (!video || !video.videoWidth) return;
    setBusy(true);
    try {
      const capturedAt = new Date();
      const sensors = sensorsRef.current?.read(streamRef.current?.getVideoTracks()[0] || null) || null;
      const sat = await latestSatelliteFix();
      const at = fixRef.current;
      const scale = Math.min(1, MAX_PX / Math.max(video.videoWidth, video.videoHeight));
      const w = Math.round(video.videoWidth * scale);
      const h = Math.round(video.videoHeight * scale);
      const canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext('2d')!;
      ctx.drawImage(video, 0, 0, w, h);

      // Visible stamp: time and place, burnt into the picture.
      // printed time: the satellite time when the app has it (true even if the phone's date was changed)
      const stampAt = sat?.fix && sat.satTimeMs && !sat.mock ? new Date(sat.satTimeMs) : capturedAt;
      const [line1, line2] = stampText(stampAt, chooseLocation(at, sat), t('camera.stampNoGps', 'Location not available'));
      const fs = Math.max(14, Math.round(h * 0.028));
      const band = Math.round(fs * 3.1);
      ctx.fillStyle = 'rgba(0,0,0,0.62)';
      ctx.fillRect(0, h - band, w, band);
      ctx.fillStyle = '#FFFFFF';
      ctx.font = `700 ${fs}px system-ui, sans-serif`;
      ctx.textBaseline = 'middle';
      ctx.fillText(line1, Math.round(fs * 0.6), h - band + Math.round(band * 0.3));
      ctx.font = `600 ${fs}px system-ui, sans-serif`;
      ctx.fillText(line2, Math.round(fs * 0.6), h - band + Math.round(band * 0.72));

      const blob: Blob = await new Promise((res, rej) =>
        canvas.toBlob((b) => (b ? res(b) : rej(new Error('capture failed'))), 'image/jpeg', QUALITY)
      );
      const capture = await signCapture({ blob, claimId, nonce: nonceRef.current, capturedAt, fix: at, width: w, height: h, sat, sensors });
      const file = new File([blob], `damage_${capturedAt.getTime()}.jpg`, { type: 'image/jpeg' });
      setShot({ file, capture, previewUrl: URL.createObjectURL(blob) });
    } catch {
      setError(t('camera.failed', 'Could not take the photo. Please try again.'));
    } finally {
      setBusy(false);
    }
  };

  const usePhoto = () => {
    if (!shot) return;
    // the next photo needs a fresh one-time code
    nonceRef.current = null;
    nonceFor().then((n) => (nonceRef.current = n));
    onCaptured(shot);
    setShot(null);
  };

  const close = () => {
    stop();
    onClose();
  };

  const gpsLabel = fix
    ? t('camera.gpsFix', {
        lat: fix.coords.latitude.toFixed(5),
        lon: fix.coords.longitude.toFixed(5),
        acc: Math.round(fix.coords.accuracy),
        defaultValue: `${fix.coords.latitude.toFixed(5)}, ${fix.coords.longitude.toFixed(5)} ±${Math.round(fix.coords.accuracy)} m`,
      })
    : gpsError
    ? t('camera.gpsOff', 'Location is off. Turn on location for an accepted photo.')
    : t('camera.gpsWaiting', 'Finding your location…');

  const pill: React.CSSProperties = {
    display: 'inline-flex', alignItems: 'center', gap: '6px', padding: '6px 12px', borderRadius: '999px',
    backgroundColor: 'rgba(0,0,0,0.6)', color: '#FFF', fontSize: '0.9rem', fontWeight: 700,
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={title || t('camera.title', 'Take damage photo')}
      style={{ position: 'fixed', inset: 0, zIndex: 3000, backgroundColor: '#000', display: 'flex', flexDirection: 'column' }}
    >
      <div style={{ position: 'relative', flex: 1, overflow: 'hidden' }}>
        {/* the live view stays mounted (hidden during preview) so "Retake" continues instantly */}
        <video
          ref={videoRef}
          playsInline
          muted
          style={{ width: '100%', height: '100%', objectFit: 'cover', display: shot ? 'none' : 'block' }}
        />
        {shot && <img src={shot.previewUrl} alt="" style={{ width: '100%', height: '100%', objectFit: 'contain' }} />}

        <button
          onClick={close}
          aria-label={t('camera.close', 'Close camera')}
          style={{ position: 'absolute', top: 14, right: 14, ...pill, padding: '10px', border: 'none', cursor: 'pointer' }}
        >
          <X size={22} />
        </button>

        {!shot && (
          <div style={{ position: 'absolute', top: 14, left: 14, right: 70, display: 'flex', flexDirection: 'column', gap: '8px', alignItems: 'flex-start' }}>
            <span style={pill}>
              <Clock size={15} /> {now.toLocaleString('en-IN', { hour12: false })}
            </span>
            <span style={{ ...pill, backgroundColor: fix ? 'rgba(42,123,76,0.85)' : 'rgba(0,0,0,0.6)' }}>
              <MapPin size={15} /> {gpsLabel}
            </span>
          </div>
        )}

        {error && (
          <div style={{ position: 'absolute', left: 16, right: 16, top: '40%', backgroundColor: '#FFF', color: 'var(--text)', borderRadius: 14, padding: 18, fontWeight: 700, display: 'flex', gap: 10 }}>
            <AlertTriangle size={22} style={{ color: 'var(--accent)', flexShrink: 0 }} />
            <span>{error}</span>
          </div>
        )}
      </div>

      <div style={{ padding: '16px 18px 22px', backgroundColor: '#111', color: '#EEE', textAlign: 'center' }}>
        {shot ? (
          <div style={{ display: 'flex', gap: 12, justifyContent: 'center' }}>
            <button className="btn-pill" onClick={() => setShot(null)} style={{ gap: 8, minHeight: 48, backgroundColor: '#333', color: '#FFF' }}>
              <RotateCcw size={18} /> {t('camera.retake', 'Retake')}
            </button>
            <button className="btn-pill btn-orange-pill" onClick={usePhoto} style={{ gap: 8, minHeight: 48 }}>
              <Check size={18} /> {t('camera.use', 'Use this photo')}
            </button>
          </div>
        ) : (
          <>
            <div style={{ fontSize: '0.88rem', marginBottom: 12, color: '#BBB', fontWeight: 600 }}>
              {!fix && !waitedLong && !gpsError
                ? t('camera.waitHint', 'Wait a moment for the location, so officers can verify the photo.')
                : t('camera.hint', 'Time and location are stamped on the photo and signed on this phone.')}
            </div>
            <button
              onClick={takePhoto}
              disabled={!canShoot}
              aria-label={t('camera.shoot', 'Take photo')}
              style={{
                width: 74, height: 74, borderRadius: '50%', border: '5px solid #FFF', cursor: canShoot ? 'pointer' : 'not-allowed',
                backgroundColor: canShoot ? 'var(--accent)' : '#555', display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
              }}
            >
              <Camera size={30} color="#FFF" />
            </button>
          </>
        )}
      </div>
    </div>
  );
};

export default InAppCamera;
