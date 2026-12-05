// A neighbour or panchayat member confirms a family's claim from their own phone (link shared by the
// family). They see only a short summary, and confirm only what they know.
import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { CheckCircle2, Users } from 'lucide-react';
import { getAttestSummary, sendAttestation, errorText, AttestSummary } from '../api/client';

const ROLES = ['neighbour', 'panchayat_member', 'ward_member', 'volunteer', 'relative', 'other'] as const;

const Confirm: React.FC = () => {
  const { t } = useTranslation();
  const { token = '' } = useParams();
  const [info, setInfo] = useState<AttestSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({
    name: '', phone: '', role: 'neighbour', relation: '', note: '',
    knows_family: false, lives_there: false, intact_before: false, damaged_by_disaster: false,
  });

  useEffect(() => {
    getAttestSummary(token).then(setInfo).catch((e) => setError(errorText(e)));
  }, [token]);

  const set = (k: string, v: any) => setForm((f) => ({ ...f, [k]: v }));
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      // where the witness is (optional): a confirmation from far away counts for less
      const where = await new Promise<GeolocationPosition | null>((res) => {
        if (!('geolocation' in navigator)) return res(null);
        navigator.geolocation.getCurrentPosition(res, () => res(null), { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 });
      });
      await sendAttestation(token, {
        ...form,
        ...(where ? { lat: where.coords.latitude, lon: where.coords.longitude, accuracy_m: Math.round(where.coords.accuracy) } : {}),
      });
      setDone(true);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const box: React.CSSProperties = { maxWidth: 560, margin: '0 auto', padding: '24px 16px' };
  const field: React.CSSProperties = { width: '100%', boxSizing: 'border-box', padding: '10px 12px', borderRadius: 10, border: '1px solid #D8D4CC', fontSize: '1rem', marginTop: 4 };
  const label: React.CSSProperties = { display: 'block', fontWeight: 700, marginTop: 12, fontSize: '0.95rem' };
  const tick: React.CSSProperties = { display: 'flex', gap: 10, alignItems: 'flex-start', marginTop: 10, fontWeight: 600, lineHeight: 1.4 };

  if (done) {
    return (
      <div style={{ ...box, textAlign: 'center' }}>
        <CheckCircle2 size={56} color="var(--leaf)" />
        <h1 style={{ fontSize: '1.5rem' }}>{t('confirm.thanks', 'Thank you')}</h1>
        <p>{t('confirm.thanksBody', 'Your confirmation was added to the claim. The relief officer will see it.')}</p>
      </div>
    );
  }

  return (
    <div style={box}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <Users size={26} color="var(--primary)" />
        <h1 style={{ fontSize: '1.45rem', margin: 0 }}>{t('confirm.title', 'Confirm a neighbour’s relief claim')}</h1>
      </div>
      {error && !info && <p style={{ color: '#A93226', fontWeight: 700 }}>{error}</p>}
      {info && (
        <>
          <div style={{ backgroundColor: 'var(--bg-alt)', borderRadius: 14, padding: 14, marginTop: 14, lineHeight: 1.6 }}>
            <div><strong>{info.name || '—'}</strong></div>
            <div>{[info.village, info.district].filter(Boolean).join(', ')}</div>
            <div>
              {t('confirm.disaster', { type: info.disaster_type || '—', defaultValue: `Disaster: ${info.disaster_type || '—'}` })}
              {(info as any).date_of_incident
                ? ` · ${new Date((info as any).date_of_incident).toLocaleDateString('en-IN')}`
                : info.submitted_at ? ` · ${new Date(info.submitted_at).toLocaleDateString('en-IN')}` : ''}
            </div>
          </div>
          <p style={{ fontWeight: 600, color: 'var(--text-muted)', marginTop: 12 }}>
            {t('confirm.honest', 'Only confirm what you know yourself. A false statement can be checked by the officer.')}{' '}
            {t('confirm.location', 'Your phone may ask to share your location: confirming from near the property counts more.')}
          </p>
          <form onSubmit={submit}>
            <label style={label}>
              {t('confirm.name', 'Your name')}
              <input style={field} value={form.name} onChange={(e) => set('name', e.target.value)} required minLength={2} maxLength={80} />
            </label>
            <label style={label}>
              {t('confirm.phone', 'Your mobile number')}
              <input style={field} value={form.phone} onChange={(e) => set('phone', e.target.value)} required inputMode="tel" maxLength={15} />
            </label>
            <label style={label}>
              {t('confirm.role', 'Who are you?')}
              <select style={field} value={form.role} onChange={(e) => set('role', e.target.value)}>
                {ROLES.map((r) => (
                  <option key={r} value={r}>
                    {t(`confirm.roles.${r}`, { neighbour: 'Neighbour', panchayat_member: 'Panchayat member', ward_member: 'Ward member',
                      volunteer: 'Relief volunteer', relative: 'Relative', other: 'Other' }[r])}
                  </option>
                ))}
              </select>
            </label>
            <label style={label}>
              {t('confirm.relation', 'How do you know the family? (optional)')}
              <input style={field} value={form.relation} onChange={(e) => set('relation', e.target.value)} maxLength={80} />
            </label>
            <div style={{ marginTop: 14, fontWeight: 800 }}>{t('confirm.iConfirm', 'I confirm that:')}</div>
            {([
              ['knows_family', t('confirm.knows', 'I know this family personally')],
              ['lives_there', t('confirm.lives', 'They live in this house / farm this land')],
              ['intact_before', t('confirm.intact', 'Their house / land was fine before the disaster')],
              ['damaged_by_disaster', t('confirm.damaged', 'It was damaged by this disaster')],
            ] as const).map(([k, text]) => (
              <label key={k} style={tick}>
                <input type="checkbox" checked={(form as any)[k]} onChange={(e) => set(k, e.target.checked)} style={{ width: 22, height: 22, flexShrink: 0 }} />
                <span>{text}</span>
              </label>
            ))}
            <label style={label}>
              {t('confirm.note', 'Anything the officer should know (optional)')}
              <textarea style={field} rows={2} value={form.note} onChange={(e) => set('note', e.target.value)} maxLength={400} />
            </label>
            {error && <p style={{ color: '#A93226', fontWeight: 700 }}>{error}</p>}
            <button type="submit" className="btn-pill btn-orange-pill" disabled={busy || !form.knows_family} style={{ marginTop: 16, width: '100%', minHeight: 50 }}>
              {t('confirm.send', 'Send confirmation')}
            </button>
          </form>
        </>
      )}
    </div>
  );
};

export default Confirm;
