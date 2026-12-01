// Is a photo's (or claim's) location inside a live disaster area? Shown to the officer with the
// source and date of the live map it matched, so they can judge it and open the source.
import React from 'react';
import { useTranslation } from 'react-i18next';
import { Satellite } from 'lucide-react';
import type { AreaCheck } from '../types/api';

const STYLE: Record<AreaCheck['status'], { bg: string; fg: string }> = {
  inside: { bg: 'rgba(42, 123, 76, 0.14)', fg: 'var(--leaf)' },
  near: { bg: 'rgba(227, 167, 47, 0.18)', fg: '#8A5A00' },
  outside: { bg: 'rgba(192, 57, 43, 0.12)', fg: '#A93226' },
  pending: { bg: 'rgba(120, 120, 120, 0.14)', fg: 'var(--text-muted)' },
  no_live_data: { bg: 'rgba(120, 120, 120, 0.14)', fg: 'var(--text-muted)' },
};

const fmt = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '';

export const AreaCheckBadge: React.FC<{ check?: AreaCheck | null; detail?: boolean }> = ({ check, detail = true }) => {
  const { t } = useTranslation();
  if (!check) return null;
  const s = STYLE[check.status] || STYLE.pending;
  const m = check.matches?.[0];
  const label = {
    inside: t('area.inside', 'Inside live disaster area'),
    near: t('area.near', { km: m?.distance_km ?? '', defaultValue: `Near a live disaster area (${m?.distance_km ?? ''} km)` }),
    outside: t('area.outside', 'Outside every live disaster area: please review'),
    pending: t('area.pending', 'Waiting for a live map (checked again automatically)'),
    no_live_data: t('area.noData', 'No live map covers this kind of event'),
  }[check.status];

  return (
    <div style={{ marginBottom: '10px' }}>
      <span
        style={{
          display: 'inline-flex', alignItems: 'center', gap: '6px', backgroundColor: s.bg, color: s.fg,
          padding: '5px 12px', borderRadius: '999px', fontSize: '0.84rem', fontWeight: 800,
        }}
      >
        <Satellite size={14} /> {label}
      </span>
      {detail && m && (
        <div style={{ marginTop: '6px', fontSize: '0.84rem', color: 'var(--text-muted)', fontWeight: 600, lineHeight: 1.5 }}>
          {m.source} · {m.title}
          {m.start ? ` · ${fmt(m.start)}` : ''}
          {m.kind_text ? ` · ${m.kind_text}` : ''}
          {m.url && (
            <>
              {' · '}
              <a href={m.url} target="_blank" rel="noreferrer" style={{ color: 'var(--primary)', fontWeight: 800 }}>
                {t('area.source', 'Source')}
              </a>
            </>
          )}
        </div>
      )}
      {detail && (
        <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: '2px' }}>
          {t('area.checked', { when: fmt(check.checked_at), defaultValue: `Checked ${fmt(check.checked_at)}` })}
        </div>
      )}
    </div>
  );
};

export default AreaCheckBadge;
