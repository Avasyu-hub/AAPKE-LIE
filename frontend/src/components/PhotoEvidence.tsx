// Officer: the damage photo next to the family's own "before" photo, with what the automatic checks
// found: is the picture genuine (not edited / AI / a photo of a screen), does the damage look like the
// reported disaster, any signs of deliberate damage, and the before/after comparison.
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { PhotoOut } from '../types/api';

const tag = (ok: boolean | null | undefined): React.CSSProperties => ({
  display: 'inline-flex', alignItems: 'center', gap: 4, padding: '4px 10px', borderRadius: 999, fontSize: '0.8rem', fontWeight: 800,
  backgroundColor: ok === true ? 'rgba(42,123,76,0.12)' : ok === false ? 'rgba(192,57,43,0.12)' : 'rgba(120,120,120,0.12)',
  color: ok === true ? 'var(--leaf)' : ok === false ? '#A93226' : 'var(--text-muted)',
});
const imgBox: React.CSSProperties = { flex: '1 1 220px', minWidth: 0 };
const img: React.CSSProperties = { width: '100%', maxHeight: 260, objectFit: 'cover', borderRadius: 12, border: '1px solid #E3E0DA', backgroundColor: '#F4F2EE' };
const cap: React.CSSProperties = { fontSize: '0.8rem', fontWeight: 800, color: 'var(--text-muted)', marginBottom: 4 };
const fmt = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '';

export const PhotoEvidence: React.FC<{ photo: PhotoOut }> = ({ photo }) => {
  const { t } = useTranslation();
  const v = photo.verification || ({} as any);
  const ba = v.before_after;
  const auth = v.authenticity;
  const aiDone = v.status === 'complete' && auth;

  return (
    <div style={{ marginBottom: 12 }}>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 10 }}>
        {ba?.baseline_url && (
          <div style={imgBox}>
            <div style={cap}>
              {t('evidence.before', 'BEFORE')} · {fmt(ba.baseline_taken_at)}
              {ba.baseline_in_app ? ` · ${t('evidence.inApp', 'app camera')}` : ''}
            </div>
            <img src={ba.baseline_url} alt={t('evidence.beforeAlt', 'Family photo of the property before the disaster')} style={img} loading="lazy" />
          </div>
        )}
        {photo.url && (
          <div style={imgBox}>
            <div style={cap}>{t('evidence.after', 'AFTER')} · {fmt(photo.capture?.captured_at || photo.taken_at)}</div>
            <img src={photo.url} alt={t('evidence.afterAlt', 'Damage photo')} style={img} loading="lazy" />
          </div>
        )}
      </div>

      {aiDone ? (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          <span style={tag(auth.verdict === 'genuine')}>
            {auth.verdict === 'genuine'
              ? t('evidence.genuine', 'Picture looks genuine')
              : t('evidence.suspicious', { what: (auth.flags || []).join(', ').replace(/_/g, ' '), defaultValue: `Suspicious: ${(auth.flags || []).join(', ').replace(/_/g, ' ')}` })}
          </span>
          {v.matches_disaster !== null && v.matches_disaster !== undefined && (
            <span style={tag(v.matches_disaster)} title={v.match_reason || ''}>
              {v.matches_disaster ? t('evidence.fits', 'Damage fits the disaster') : t('evidence.notFits', 'Damage does not fit the disaster')}
            </span>
          )}
          {v.deliberate_damage_signs !== null && v.deliberate_damage_signs !== undefined && (
            <span style={tag(!v.deliberate_damage_signs)} title={v.deliberate_reason || ''}>
              {v.deliberate_damage_signs ? t('evidence.deliberate', 'Signs of deliberate damage') : t('evidence.noDeliberate', 'No signs of deliberate damage')}
            </span>
          )}
        </div>
      ) : (
        <span style={tag(null)}>{t('evidence.aiUnavailable', 'AI photo check not available: please assess the photo yourself')}</span>
      )}
      {(auth?.reasons?.length || 0) > 0 && (
        <div style={{ fontSize: '0.82rem', color: '#A93226', fontWeight: 600, marginTop: 4 }}>{auth.reasons.join(' · ')}</div>
      )}

      {ba && (
        <div style={{ marginTop: 8, fontSize: '0.88rem', fontWeight: 600, lineHeight: 1.5 }}>
          <strong>{t('evidence.beforeAfter', 'Before vs after:')}</strong>{' '}
          {ba.status === 'complete' ? (
            <>
              {ba.same_property === false
                ? t('evidence.differentProperty', 'NOT the same property as the before photo.')
                : ba.before_already_damaged
                ? t('evidence.alreadyDamaged', 'The damage was already there in the before photo.')
                : ba.reason}
              {typeof ba.damage_score === 'number' && ` (${ba.damage_score}% ${t('evidence.newDamage', 'new damage')})`}
              {typeof ba.distance_m === 'number' && (
                <span style={{ color: ba.same_spot ? 'var(--leaf)' : '#A93226' }}>
                  {' · '}
                  {ba.same_spot
                    ? t('evidence.sameSpot', { m: ba.distance_m, defaultValue: `taken at the same spot (${ba.distance_m} m apart)` })
                    : t('evidence.farSpot', { m: ba.distance_m, defaultValue: `taken ${ba.distance_m} m from the before photo` })}
                </span>
              )}
              {ba.baseline_after_event && (
                <span style={{ color: '#8A5A00' }}> · {t('evidence.lateBaseline', 'the before photo was taken after the disaster, so it does not count')}</span>
              )}
            </>
          ) : (
            <span style={{ color: 'var(--text-muted)' }}>{ba.reason || t('evidence.notDone', 'Comparison not done')}</span>
          )}
        </div>
      )}
    </div>
  );
};

export default PhotoEvidence;
