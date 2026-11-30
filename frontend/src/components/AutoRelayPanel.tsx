// Automatic phone-to-phone relay controls (shown only in the installed Android app).
import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Bluetooth, CheckCircle2, Radio, Send, Wifi, BatteryLow, AlertCircle } from 'lucide-react';
import {
  nativeRelayAvailable,
  relayStatus,
  enableRelay,
  disableRelay,
  openRelaySettings,
  onRelayReceipt,
  onRelayChange,
  relayedServerId,
  type RelayStatus,
} from '../utils/meshNative';
import { getMeshKey, relayOfflineClaim } from '../api/client';

interface Props {
  /** Offline claim chosen on the Mesh page (id starting with "offline-"), if any. */
  selectedClaimId?: string;
  onDelivered?: (message: string) => void;
}

const box: React.CSSProperties = {
  border: '2px solid var(--primary)',
  borderRadius: '12px',
  padding: '18px',
  marginBottom: '24px',
  background: 'var(--surface, #fff)',
};
const btn: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: '8px',
  minHeight: '44px',
  padding: '10px 16px',
  borderRadius: '8px',
  border: 'none',
  fontWeight: 700,
  cursor: 'pointer',
};

export const AutoRelayPanel: React.FC<Props> = ({ selectedClaimId, onDelivered }) => {
  const { t } = useTranslation();
  const [status, setStatus] = useState<RelayStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setStatus(await relayStatus());
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    if (!nativeRelayAvailable()) return;
    void refresh();
    const timer = setInterval(refresh, 5000);
    const offChange = onRelayChange(() => void refresh());
    const offReceipt = onRelayReceipt(getMeshKey, (e) => {
      if (e.verified) onDelivered?.(t('mesh.auto.receiptToast', 'Your claim reached the relief office'));
      void refresh();
    });
    return () => {
      clearInterval(timer);
      offChange();
      offReceipt();
    };
  }, [refresh, onDelivered, t]);

  if (!nativeRelayAvailable()) return null;

  const toggle = async () => {
    setBusy(true);
    setError(null);
    try {
      if (status?.enabled) await disableRelay();
      else await enableRelay();
      await refresh();
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy(false);
    }
  };

  const sendSelected = async () => {
    if (!selectedClaimId) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      if (!status?.enabled) await enableRelay();
      const pkg = await relayOfflineClaim(selectedClaimId);
      let msg = t('mesh.auto.sentOk', {
        photos: pkg.photos,
        docs: pkg.documents,
        kb: pkg.sizeKb,
        defaultValue: 'Sealed with {{photos}} photo(s) and {{docs}} document(s) ({{kb}} KB). Nearby phones will carry it.',
      });
      if (pkg.skipped.length) msg += ' ' + t('mesh.auto.skipped', { list: pkg.skipped.join(', '), defaultValue: 'Left out: {{list}}' });
      setMessage(msg);
      await refresh();
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy(false);
    }
  };

  const alreadyRelayed = selectedClaimId ? relayedServerId(selectedClaimId) : null;
  const radiosOff = status && !status.bluetoothOn && !status.wifiOn;

  return (
    <section style={box} aria-labelledby="auto-relay-title">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px', flexWrap: 'wrap' }}>
        <h2 id="auto-relay-title" style={{ margin: 0, fontSize: '1.15rem', display: 'flex', alignItems: 'center', gap: '8px' }}>
          <Radio size={20} /> {t('mesh.auto.title', 'Automatic relay')}
          <span
            style={{
              fontSize: '0.8rem',
              padding: '2px 10px',
              borderRadius: '999px',
              background: status?.running ? 'var(--primary)' : 'var(--border)',
              color: status?.running ? '#fff' : 'var(--text)',
            }}
          >
            {status?.running ? t('mesh.auto.on', 'On') : t('mesh.auto.off', 'Off')}
          </span>
        </h2>
        <button type="button" onClick={toggle} disabled={busy} style={{ ...btn, background: status?.enabled ? 'var(--border)' : 'var(--primary)', color: status?.enabled ? 'var(--text)' : '#fff' }}>
          {status?.enabled ? t('mesh.auto.turnOff', 'Turn off') : t('mesh.auto.turnOn', 'Turn on relay')}
        </button>
      </div>
      <p style={{ margin: '10px 0', color: 'var(--muted)', lineHeight: 1.5 }}>
        {t(
          'mesh.auto.subtitle',
          'With no network, your claim (photos, location, documents) passes by itself from phone to phone until one reaches the internet. Other people cannot read it.'
        )}
      </p>

      {status && !status.configured && (
        <p style={{ color: '#B26A00', display: 'flex', gap: '8px', alignItems: 'center' }}>
          <AlertCircle size={18} /> {t('mesh.auto.notConfigured', 'Open the app once with internet to set up the relay.')}
        </p>
      )}
      {status && status.missingPermissions.length > 0 && status.enabled && (
        <p style={{ color: '#B26A00' }}>{t('mesh.auto.needPermission', 'Allow "Nearby devices" so the relay can find other phones.')}</p>
      )}
      {radiosOff && (
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center', margin: '8px 0' }}>
          <span style={{ color: '#B26A00' }}>{t('mesh.auto.needRadios', 'Turn on Bluetooth (and Wi-Fi for faster transfers).')}</span>
          <button type="button" style={{ ...btn, background: 'var(--border)' }} onClick={() => openRelaySettings('bluetooth')}>
            <Bluetooth size={18} /> {t('mesh.auto.openBluetooth', 'Bluetooth settings')}
          </button>
          <button type="button" style={{ ...btn, background: 'var(--border)' }} onClick={() => openRelaySettings('wifi')}>
            <Wifi size={18} /> {t('mesh.auto.openWifi', 'Wi-Fi settings')}
          </button>
        </div>
      )}
      {status && !status.relayAllowed && (
        <p style={{ display: 'flex', gap: '8px', alignItems: 'center', color: 'var(--muted)' }}>
          <BatteryLow size={18} /> {t('mesh.auto.batteryPaused', 'Battery low: only your own claims are sent until you charge.')}
        </p>
      )}

      {status && (
        <ul style={{ margin: '8px 0', paddingLeft: '20px', lineHeight: 1.7 }}>
          <li>{t('mesh.auto.yours', { count: status.own, defaultValue: '{{count}} of your claims waiting to be delivered' })}</li>
          <li>{t('mesh.auto.delivered', { count: status.ownDelivered.length, defaultValue: '{{count}} of your claims reached the office' })}</li>
          <li>{t('mesh.auto.carrying', { count: Math.max(0, status.carrying - status.own), defaultValue: 'Carrying {{count}} claim(s) for people nearby' })}</li>
          <li>{t('mesh.auto.nearby', { count: status.peers, defaultValue: '{{count}} phone(s) connected now' })}</li>
        </ul>
      )}
      {status?.lastEvent && <p style={{ fontSize: '0.9rem', color: 'var(--muted)' }}>{status.lastEvent}</p>}

      {selectedClaimId?.startsWith('offline-') && (
        <button
          type="button"
          onClick={sendSelected}
          disabled={busy || !!alreadyRelayed}
          style={{ ...btn, background: 'var(--accent)', color: '#fff', marginTop: '8px' }}
        >
          {alreadyRelayed ? <CheckCircle2 size={18} /> : <Send size={18} />}
          {alreadyRelayed
            ? t('mesh.auto.alreadySent', 'This claim is already travelling')
            : busy
              ? t('mesh.auto.sending', 'Sealing...')
              : t('mesh.auto.sendThisClaim', 'Send this claim through nearby phones')}
        </button>
      )}
      {message && (
        <p role="status" style={{ color: 'var(--primary)', fontWeight: 600 }}>
          {message}
        </p>
      )}
      {error && (
        <p role="alert" style={{ color: '#C62828' }}>
          {error}
        </p>
      )}
    </section>
  );
};

export default AutoRelayPanel;
