// Officer dashboard: villages with their claims, and patterns that point to organised fraud
// (amounts far above the village, one phone filing many claims, bursts, odd-one-out locations,
// the same witness on many claims). A reason to look, never proof on its own.
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, Home } from 'lucide-react';
import { getDashboard } from '../api/client';

interface Village {
  village: string;
  district: string;
  claims: number;
  median_relief: number;
  total_relief: number;
  inside_area: number;
  trust: Record<string, number>;
  alerts: { type: string; detail: string; claim_id: string; name?: string }[];
}

export const PatternAlerts: React.FC<{ onOpenClaim?: (id: string) => void }> = ({ onOpenClaim }) => {
  const { t } = useTranslation();
  const [data, setData] = useState<{ villages: Village[]; alerts: number } | null>(null);

  useEffect(() => {
    getDashboard('patterns').then(setData).catch(() => setData(null));
  }, []);
  if (!data || !data.villages.length) return null;

  return (
    <div className="glass-card" style={{ padding: 22, marginTop: 20 }}>
      <h3 style={{ margin: '0 0 4px 0', fontSize: '1.15rem', display: 'flex', alignItems: 'center', gap: 8 }}>
        <AlertTriangle size={19} color={data.alerts ? '#C0392B' : 'var(--leaf)'} />
        {t('patterns.title', 'Village pattern alerts')}
      </h3>
      <p style={{ margin: '0 0 12px 0', fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 600 }}>
        {data.alerts
          ? t('patterns.found', { n: data.alerts, defaultValue: `${data.alerts} pattern(s) worth a look` })
          : t('patterns.none', 'No unusual patterns across claims.')}
      </p>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        {data.villages.slice(0, 8).map((v) => (
          <div key={`${v.district}|${v.village}`} style={{ border: '1px solid var(--border)', borderRadius: 12, padding: '10px 12px', backgroundColor: '#FFF' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap', fontWeight: 800, fontSize: '0.92rem' }}>
              <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}><Home size={15} /> {v.village}, {v.district}</span>
              <span style={{ color: 'var(--text-muted)', fontWeight: 700, fontSize: '0.82rem' }}>
                {t('patterns.summary', {
                  n: v.claims, median: v.median_relief.toLocaleString('en-IN'), inside: v.inside_area,
                  defaultValue: `${v.claims} claims · median Rs. ${v.median_relief.toLocaleString('en-IN')} · ${v.inside_area} inside disaster area`,
                })}
              </span>
            </div>
            {v.alerts.length > 0 && (
              <ul style={{ margin: '6px 0 0 0', paddingLeft: 18 }}>
                {v.alerts.slice(0, 5).map((a, i) => (
                  <li key={i} style={{ fontSize: '0.86rem', fontWeight: 600, color: '#8A5A00' }}>
                    {onOpenClaim ? (
                      <button onClick={() => onOpenClaim(a.claim_id)} style={{ background: 'none', border: 0, padding: 0, color: 'var(--primary)', fontWeight: 800, cursor: 'pointer' }}>
                        {a.name || a.claim_id}
                      </button>
                    ) : (a.name || a.claim_id)}
                    : {a.detail}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>
    </div>
  );
};

export default PatternAlerts;
