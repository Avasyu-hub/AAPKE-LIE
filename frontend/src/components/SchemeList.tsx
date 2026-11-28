// src/components/SchemeList.tsx
// "Schemes you may get": government and NGO schemes matched by the backend
// (backend/app/schemes.py + backend/rules/scheme_catalogue.json).
import React from 'react';
import { useTranslation } from 'react-i18next';
import { CheckCircle2, Circle, Download, ExternalLink, Phone } from 'lucide-react';
import { OtherScheme } from '../types/api';

interface Props {
  schemes: OtherScheme[];
  /** Shows the "Download pre-filled form" button (the claim PDF lists these schemes). */
  onDownloadForm?: () => void;
  compact?: boolean; // officials dashboard: no buttons, smaller
}

const PROVIDER_COLORS: Record<string, string> = {
  govt_central: '#0B4EA2',
  govt_state: '#2A7B4C',
  ngo: '#C0582F',
};

export const SchemeList: React.FC<Props> = ({ schemes, onDownloadForm, compact }) => {
  const { t } = useTranslation();
  if (!schemes.length) return null;

  const providerLabel = (p?: string) =>
    p === 'ngo'
      ? t('schemes.ngo', 'Helping organisation (NGO)')
      : p === 'govt_state'
        ? t('schemes.state', 'State government')
        : t('schemes.central', 'Central government');

  return (
    <div style={{ marginTop: '18px' }}>
      <h4 style={{ margin: '0 0 4px 0', fontSize: '1.08rem', fontWeight: 800 }}>
        {t('schemes.title', 'Other schemes you may get')}
      </h4>
      <p style={{ margin: '0 0 12px 0', fontSize: '0.88rem', color: 'var(--text-muted)', fontWeight: 600 }}>
        {t('schemes.note', 'Each one is a separate application. Amounts are a guide; the official office decides.')}
      </p>

      <div style={{ display: 'grid', gap: '12px' }}>
        {schemes.map((s) => (
          <div
            key={s.scheme_code}
            style={{
              border: '1.5px solid var(--border)',
              borderLeft: `5px solid ${PROVIDER_COLORS[s.provider || 'govt_central'] || '#0B4EA2'}`,
              borderRadius: '14px',
              padding: compact ? '10px 14px' : '14px 18px',
              backgroundColor: '#FFFFFF',
              textAlign: 'left',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: '10px', flexWrap: 'wrap' }}>
              <strong style={{ fontSize: compact ? '0.95rem' : '1.02rem' }}>{s.scheme_name || s.scheme_code}</strong>
              {s.estimated_amount ? (
                <strong style={{ color: 'var(--primary)' }}>
                  {t('schemes.about', 'about')} ₹{s.estimated_amount.toLocaleString('en-IN')}
                </strong>
              ) : null}
            </div>
            <div style={{ fontSize: '0.8rem', fontWeight: 700, color: PROVIDER_COLORS[s.provider || 'govt_central'] }}>
              {providerLabel(s.provider)}
              {s.run_by ? ` · ${s.run_by}` : ''}
            </div>
            {s.description && <p style={{ margin: '6px 0', fontWeight: 600 }}>{s.description}</p>}

            {(s.documents || []).length > 0 && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', alignItems: 'center', fontSize: '0.85rem' }}>
                <span style={{ fontWeight: 700 }}>{t('schemes.papers', 'Papers needed:')}</span>
                {(s.documents || []).map((d) => {
                  const ready = (s.documents_ready || []).includes(d);
                  return (
                    <span
                      key={d}
                      title={ready ? t('schemes.ready', 'Already saved in your vault') : undefined}
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '4px',
                        padding: '2px 10px',
                        borderRadius: '999px',
                        border: '1px solid var(--border)',
                        backgroundColor: ready ? '#E8F5E9' : '#FFFFFF',
                        fontWeight: 600,
                      }}
                    >
                      {ready ? <CheckCircle2 size={13} color="#2A7B4C" /> : <Circle size={13} color="#999" />}
                      {t(`docs.${d}`, d.replace(/_/g, ' '))}
                    </span>
                  );
                })}
              </div>
            )}

            {!compact && (s.url || s.helpline) && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px', marginTop: '10px' }}>
                {s.url && (
                  <a
                    href={s.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="btn-pill btn-outline-pill"
                    style={{ minHeight: '40px', padding: '8px 16px', fontWeight: 800, textDecoration: 'none' }}
                  >
                    <ExternalLink size={15} /> {t('schemes.openSite', 'Open official site')}
                  </a>
                )}
                {s.helpline && (
                  <a
                    href={`tel:${s.helpline.replace(/[^0-9]/g, '')}`}
                    className="btn-pill btn-outline-pill"
                    style={{ minHeight: '40px', padding: '8px 16px', fontWeight: 800, textDecoration: 'none' }}
                  >
                    <Phone size={15} /> {t('schemes.call', 'Call')} {s.helpline}
                  </a>
                )}
              </div>
            )}
            {compact && s.url && (
              <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                {s.url}
                {s.helpline ? ` · ${s.helpline}` : ''}
              </div>
            )}
          </div>
        ))}
      </div>

      {onDownloadForm && (
        <button
          type="button"
          onClick={onDownloadForm}
          className="btn-pill btn-orange-pill"
          style={{ marginTop: '14px', minHeight: '46px', padding: '10px 22px', fontWeight: 800 }}
        >
          <Download size={16} /> {t('schemes.downloadForm', 'Download pre-filled form (PDF)')}
        </button>
      )}
    </div>
  );
};

export default SchemeList;
