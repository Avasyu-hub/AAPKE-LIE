// "Connect DigiLocker" (Prepare page): the family allows Aapke Liye once, on DigiLocker's own page,
// to read chosen documents for relief claims. The server fetches them later when a claim arrives.
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CheckCircle2, ExternalLink, ShieldCheck, Unlink } from 'lucide-react';
import {
  connectDigiLocker,
  disconnectDigiLocker,
  getDigiLockerInfo,
  getDigiLockerStatus,
  type DigiLockerInfo,
  type DigiLockerStatus,
} from '../api/client';

const btn: React.CSSProperties = {
  minHeight: '48px',
  display: 'inline-flex',
  alignItems: 'center',
  gap: '8px',
  padding: '10px 18px',
  borderRadius: '8px',
  fontWeight: 700,
  border: 'none',
  cursor: 'pointer',
};

export const DigiLockerConnect: React.FC<{ householdId: string }> = ({ householdId }) => {
  const { t, i18n } = useTranslation();
  const [info, setInfo] = useState<DigiLockerInfo | null>(null);
  const [status, setStatus] = useState<DigiLockerStatus | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [inf, st] = await Promise.all([getDigiLockerInfo(), getDigiLockerStatus(householdId)]);
        if (!alive) return;
        setInfo(inf);
        setStatus(st);
        setChosen(st.consented_docs.length ? st.consented_docs : inf.default_docs);
      } catch (e: any) {
        if (alive) setError(e?.message || String(e));
      }
    })();
    return () => {
      alive = false;
    };
  }, [householdId]);

  const label = (dt: string) => t(`digilocker.doc.${dt}`, info?.documents.find((d) => d.doc_type === dt)?.label || dt);
  const date = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString(i18n.language) : '');

  const connect = async () => {
    setBusy(true);
    setError(null);
    try {
      await connectDigiLocker(householdId, chosen, '/prepare');
    } catch (e: any) {
      setError(e?.message || String(e));
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true);
    try {
      setStatus(await disconnectDigiLocker(householdId));
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy(false);
    }
  };

  if (!info || !status) {
    return error ? <p role="alert" style={{ color: '#C62828' }}>{error}</p> : null;
  }

  return (
    <section
      aria-labelledby="dl-title"
      style={{ border: '2px solid #0B4EA2', borderRadius: '12px', padding: '18px', marginBottom: '18px', background: '#F5F9FF' }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap', justifyContent: 'space-between' }}>
        <h3 id="dl-title" style={{ margin: 0, color: '#0B4EA2', display: 'flex', alignItems: 'center', gap: '8px' }}>
          <ShieldCheck size={20} /> {t('digilocker.title', 'DigiLocker')}
        </h3>
        {info.mode === 'simulator' && (
          <span style={{ background: '#FEF3C7', color: '#92400E', padding: '3px 10px', borderRadius: '999px', fontSize: '0.8rem', fontWeight: 700 }}>
            {t('digilocker.sandbox', 'Sandbox')}
          </span>
        )}
      </div>

      {status.linked ? (
        <>
          <p style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--leaf, #2A7B4C)', fontWeight: 700 }}>
            <CheckCircle2 size={18} />
            {t('digilocker.linked', { date: date(status.expires_at), defaultValue: 'Connected. Valid until {{date}}.' })}
          </p>
          <p style={{ margin: '0 0 6px', color: 'var(--muted)' }}>{t('digilocker.linkedHelp', 'When you file a claim, even with no network, the relief office fetches these straight from DigiLocker:')}</p>
          <ul style={{ margin: '0 0 12px', paddingLeft: '20px' }}>
            {status.consented_docs.map((dt) => {
              const found = status.available.find((a) => a.doc_type === dt);
              return (
                <li key={dt}>
                  {label(dt)}{' '}
                  <span style={{ color: found ? 'var(--leaf, #2A7B4C)' : '#B26A00' }}>
                    {found ? t('digilocker.found', '✓ found in your DigiLocker') : t('digilocker.notFound', '(not in your DigiLocker yet)')}
                  </span>
                </li>
              );
            })}
          </ul>
          <button type="button" onClick={disconnect} disabled={busy} style={{ ...btn, background: '#E2E8F0', color: '#0F172A' }}>
            <Unlink size={18} /> {t('digilocker.disconnect', 'Disconnect DigiLocker')}
          </button>
        </>
      ) : (
        <>
          <p style={{ color: 'var(--muted)', lineHeight: 1.5 }}>
            {status.expired
              ? t('digilocker.expired', 'Your DigiLocker permission has ended. Connect again so the relief office can fetch your documents.')
              : t(
                  'digilocker.intro',
                  'Connect once while you have internet. Later, even if your phone has no network, the relief office can fetch these documents straight from DigiLocker. You choose which ones, and you can disconnect any time.'
                )}
          </p>
          <fieldset style={{ border: 'none', padding: 0, margin: '0 0 12px', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: '6px' }}>
            <legend style={{ fontWeight: 700, marginBottom: '6px' }}>{t('digilocker.choose', 'Documents to share for relief claims')}</legend>
            {info.documents.map((d) => (
              <label key={d.doc_type} style={{ display: 'flex', alignItems: 'center', gap: '8px', minHeight: '36px' }}>
                <input
                  type="checkbox"
                  checked={chosen.includes(d.doc_type)}
                  onChange={(e) =>
                    setChosen((c) => (e.target.checked ? [...c, d.doc_type] : c.filter((x) => x !== d.doc_type)))
                  }
                />
                {label(d.doc_type)}
              </label>
            ))}
          </fieldset>
          <button type="button" onClick={connect} disabled={busy || chosen.length === 0} style={{ ...btn, background: '#0B4EA2', color: '#fff' }}>
            <ExternalLink size={18} /> {busy ? t('digilocker.opening', 'Opening DigiLocker…') : t('digilocker.connect', 'Connect DigiLocker')}
          </button>
          <p style={{ fontSize: '0.85rem', color: 'var(--muted)', marginTop: '10px' }}>
            {t('digilocker.privacy', {
              days: info.consent_days,
              defaultValue:
                'You sign in on DigiLocker, not in this app. We never see your password or OTP. Permission lasts {{days}} days and copies are deleted when your claim is closed.',
            })}
          </p>
        </>
      )}
      {error && (
        <p role="alert" style={{ color: '#C62828' }}>
          {error}
        </p>
      )}
    </section>
  );
};

export default DigiLockerConnect;
