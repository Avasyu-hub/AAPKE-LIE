// Where and when a damage photo was taken, as proven by the in-app camera, for the claimant and
// (with full detail) for the officer who cross-checks it.
import React from 'react';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, Camera, Clock, MapPin, Smartphone } from 'lucide-react';
import type { PhotoOut } from '../types/api';

const chip = (bg: string, fg: string): React.CSSProperties => ({
  display: 'inline-flex', alignItems: 'center', gap: '4px', backgroundColor: bg, color: fg,
  padding: '5px 12px', borderRadius: '999px', fontSize: '0.84rem', fontWeight: 800,
});
const GOOD = chip('rgba(42, 123, 76, 0.12)', 'var(--leaf)');
const INFO = chip('rgba(26, 75, 117, 0.1)', 'var(--primary)');
const WARN = chip('rgba(214, 96, 30, 0.12)', 'var(--accent)');

const fmt = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) : '';

export const PhotoCaptureInfo: React.FC<{ photo: PhotoOut; officer?: boolean }> = ({ photo, officer = false }) => {
  const { t } = useTranslation();
  const v = photo.verification || ({} as PhotoOut['verification']);
  const c = photo.capture;
  const inApp = !!(c?.in_app || v.captured_in_app);
  const lat = c?.lat ?? photo.lat;
  const lon = c?.lon ?? photo.lon;
  const acc = c?.accuracy_m ?? photo.accuracy_m;
  const takenAt = c?.captured_at ?? photo.taken_at;
  const pending = !c && v.status === 'pending';
  const mapsUrl = lat != null && lon != null ? `https://www.google.com/maps?q=${lat},${lon}` : null;

  return (
    <div style={{ marginBottom: '12px' }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
        <span style={inApp ? GOOD : WARN}>
          <Camera size={14} /> {inApp ? t('capture.inApp', 'Taken with app camera') : t('capture.notInApp', 'Not taken with app camera')}
        </span>

        {lat != null && lon != null ? (
          <span style={v.gps_valid === false ? WARN : GOOD}>
            <MapPin size={14} />{' '}
            {t('capture.gps', {
              lat: lat.toFixed(5), lon: lon.toFixed(5), acc: acc != null ? Math.round(acc) : '?',
              defaultValue: `${lat.toFixed(5)}, ${lon.toFixed(5)} (±${acc != null ? Math.round(acc) : '?'} m)`,
            })}
          </span>
        ) : (
          <span style={WARN}>
            <MapPin size={14} /> {t('capture.noGps', 'No location')}
          </span>
        )}

        {takenAt && (
          <span style={c?.time_source === 'server' || c?.time_source === 'satellite' ? GOOD : INFO}>
            <Clock size={14} /> {fmt(takenAt)}{' · '}
            {pending
              ? t('capture.timePending', 'checked when online')
              : c?.time_source === 'server'
              ? t('capture.timeServer', 'time verified by server')
              : c?.time_source === 'satellite'
              ? t('capture.timeSatellite', 'time from GPS satellites')
              : t('capture.timePhone', 'time from phone')}
          </span>
        )}
      </div>

      {officer && c && (
        <div style={{ marginTop: '10px', fontSize: '0.86rem', color: 'var(--text-muted)', fontWeight: 600, lineHeight: 1.6 }}>
          {c.server_window && (
            <div>
              {t('capture.window', {
                from: fmt(c.server_window.from), to: fmt(c.server_window.to),
                defaultValue: `Certainly taken between ${fmt(c.server_window.from)} and ${fmt(c.server_window.to)}`,
              })}
            </div>
          )}
          {c.phone_time && c.flags?.includes('phone_clock_changed') && (
            <div>
              {t('capture.phoneClock', {
                time: fmt(c.phone_time),
                defaultValue: `The phone's clock said ${fmt(c.phone_time)}`,
              })}
            </div>
          )}
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <Smartphone size={14} /> {t('capture.device', { id: c.device, defaultValue: `Phone ID ${c.device}` })}
            {mapsUrl && (
              <>
                {' · '}
                <a href={mapsUrl} target="_blank" rel="noreferrer" style={{ color: 'var(--primary)', fontWeight: 800 }}>
                  {t('capture.openMap', 'Open location on map')}
                </a>
              </>
            )}
          </div>
          {c.sensors && (
            <div>
              {t('capture.sensors', {
                focus: c.sensors.focus_m != null ? `${c.sensors.focus_m} m` : '—',
                tilt: c.sensors.pitch != null ? `${Math.round(c.sensors.pitch)}°` : '—',
                heading: c.sensors.heading != null ? `${Math.round(c.sensors.heading)}°` : '—',
                shake: c.sensors.motion_samples ? (c.sensors.accel_std ?? 0).toFixed(3) : '—',
                defaultValue: `Phone sensors: focus ${c.sensors.focus_m != null ? `${c.sensors.focus_m} m` : '—'} · tilt ${c.sensors.pitch != null ? `${Math.round(c.sensors.pitch)}°` : '—'} · compass ${c.sensors.heading != null ? `${Math.round(c.sensors.heading)}°` : '—'} · hand shake ${c.sensors.motion_samples ? (c.sensors.accel_std ?? 0).toFixed(3) : '—'}`,
              })}
            </div>
          )}
          {c.flag_text?.length > 0 && (
            <ul style={{ margin: '8px 0 0', paddingLeft: '18px', color: 'var(--accent)' }}>
              {c.flag_text.map((f) => (
                <li key={f}>
                  <AlertTriangle size={13} style={{ verticalAlign: '-2px', marginRight: 4 }} />
                  {f}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
};

export default PhotoCaptureInfo;
