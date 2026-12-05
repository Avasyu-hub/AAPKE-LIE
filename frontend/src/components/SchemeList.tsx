// src/components/SchemeList.tsx
// "Schemes you may get": government, insurer and NGO schemes matched by the backend
// (backend/app/schemes.py): the hand-made catalogue plus schemes found every day or posted by
// providers, which an officer approved first. Own district first, then state, then all-India.
// The list is read aloud automatically once (repeat / pause / next), for families who can't read well.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  BadgeCheck, CalendarClock, CheckCircle2, Circle, Download, ExternalLink, MapPin, Megaphone, Pause, Phone, Play,
  RotateCcw, SkipForward, Volume2,
} from 'lucide-react';
import { OtherScheme } from '../types/api';
import { speakText, stopSpeaking } from '../utils/tts';
import { ReportRelief } from './ReportRelief';

interface Props {
  schemes: OtherScheme[];
  /** Shows the "Download pre-filled form" button (the claim PDF lists these schemes). */
  onDownloadForm?: () => void;
  compact?: boolean; // officials dashboard: no buttons, smaller, no read-aloud
  /** Read the list aloud once when it first appears (family's claim screen). */
  autoRead?: boolean;
  /** Where the family is, for "Tell us about a relief". */
  place?: { state?: string | null; district?: string | null };
}

const PROVIDER_COLORS: Record<string, string> = {
  govt_central: '#0B4EA2',
  govt_state: '#2A7B4C',
  govt_district: '#2A7B4C',
  insurer: '#6B3FA0',
  ngo: '#C0582F',
  csr: '#C0582F',
};

const BADGE_STYLE: Record<string, { bg: string; fg: string }> = {
  official: { bg: '#E3F2E8', fg: '#1E6B3A' },
  provider: { bg: '#E6EEFB', fg: '#0B4EA2' },
  checked: { bg: '#FFF4E0', fg: '#8A5A00' },
  community: { bg: '#F3E8FB', fg: '#6B3FA0' },
};

const readOnce = new Set<string>(); // auto-read each set of schemes only once per app session

function daysAgo(iso?: string | null): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : Math.max(0, Math.floor((Date.now() - t) / 86_400_000));
}

export const SchemeList: React.FC<Props> = ({ schemes, onDownloadForm, compact, autoRead, place }) => {
  const { t, i18n } = useTranslation();
  const [playing, setPlaying] = useState<number | null>(null); // index being read, -1 = intro
  const [paused, setPaused] = useState<number | null>(null);
  const [showReport, setShowReport] = useState(false);
  const stopRef = useRef(false);

  const providerLabel = (p?: string) =>
    p === 'ngo'
      ? t('schemes.ngo', 'Helping organisation (NGO)')
      : p === 'csr'
        ? t('schemes.csr', 'Company relief (CSR)')
        : p === 'insurer'
          ? t('schemes.insurer', 'Insurance company')
          : p === 'govt_district'
            ? t('schemes.district', 'District administration')
            : p === 'govt_state'
              ? t('schemes.state', 'State government')
              : t('schemes.central', 'Central government');

  const areaLabel = (a?: string) =>
    a === 'district'
      ? t('schemes.area_district', 'For your district')
      : a === 'state'
        ? t('schemes.area_state', 'For your state')
        : a === 'nearby'
          ? t('schemes.area_nearby', 'For another district in your state: check if your village is included')
          : a === 'national'
            ? t('schemes.area_national', 'All India')
            : '';

  const badgeLabel = (b?: string) =>
    b === 'official'
      ? t('schemes.badge_official', 'Official source')
      : b === 'provider'
        ? t('schemes.badge_provider', 'Verified by provider')
        : b === 'community'
          ? t('schemes.badge_community', 'Reported by villagers, confirmed by the relief office')
          : b === 'checked'
            ? t('schemes.badge_checked', 'Checked by Aapke Liye')
            : '';

  // What is read aloud for each scheme, in the family's language
  const sentences = useMemo(
    () =>
      schemes.map((s, i) => {
        const parts = [
          t('schemes.speak_item', {
            i: i + 1, name: s.scheme_name || s.scheme_code, by: s.run_by || providerLabel(s.provider),
            defaultValue: `${i + 1}. ${s.scheme_name || s.scheme_code}, from ${s.run_by || providerLabel(s.provider)}.`,
          }),
          s.description || '',
          s.estimated_amount
            ? t('schemes.speak_amount', { amount: s.estimated_amount.toLocaleString('en-IN'), defaultValue: `Up to ${s.estimated_amount} rupees.` })
            : s.amount_text || '',
          (s.documents_ready || []).length
            ? t('schemes.speak_ready', { n: (s.documents_ready || []).length, defaultValue: `You already have ${(s.documents_ready || []).length} of the papers needed.` })
            : '',
          s.area_match === 'nearby' ? t('schemes.speak_nearby', 'This is for another district in your state; check whether your village is included.') : '',
        ];
        return parts.filter(Boolean).join(' ');
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [schemes, i18n.language],
  );

  const readFrom = (idx: number) => {
    stopRef.current = false;
    setPaused(null);
    setPlaying(idx);
    const text = idx === -1
      ? t('schemes.speak_intro', { n: schemes.length, defaultValue: `You may get ${schemes.length} more schemes.` })
      : sentences[idx];
    speakText(text, i18n.language, () => {
      if (stopRef.current) return;
      const next = idx + 1;
      if (next < schemes.length) readFrom(next);
      else setPlaying(null);
    });
  };

  const pause = () => {
    stopRef.current = true;
    stopSpeaking();
    setPaused(playing);
    setPlaying(null);
  };

  useEffect(() => {
    if (!autoRead || compact || !schemes.length) return;
    const key = schemes.map((s) => s.scheme_code).join('|') + i18n.language;
    if (readOnce.has(key)) return;
    readOnce.add(key);
    const timer = window.setTimeout(() => readFrom(-1), 600);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRead, compact, schemes, i18n.language]);

  useEffect(() => () => { stopRef.current = true; stopSpeaking(); }, []);

  if (!schemes.length && compact) return null;

  const btn: React.CSSProperties = { minHeight: '40px', padding: '8px 14px', fontWeight: 800 };

  if (!schemes.length) {
    // nothing matched: still let the family tell us about relief they heard of
    return (
      <div style={{ marginTop: 18 }}>
        {showReport ? (
          <ReportRelief place={place} onClose={() => setShowReport(false)} />
        ) : (
          <button type="button" className="btn-pill btn-outline-pill" style={{ minHeight: '40px', padding: '8px 14px', fontWeight: 800 }} onClick={() => setShowReport(true)}>
            <Megaphone size={15} /> {t('schemes.report_open', 'Heard about other relief? Tell us')}
          </button>
        )}
      </div>
    );
  }

  return (
    <div style={{ marginTop: '18px' }}>
      <h4 style={{ margin: '0 0 4px 0', fontSize: '1.08rem', fontWeight: 800 }}>
        {t('schemes.title', 'Other schemes you may get')}
      </h4>
      <p style={{ margin: '0 0 12px 0', fontSize: '0.88rem', color: 'var(--text-muted)', fontWeight: 600 }}>
        {t('schemes.note', 'Each one is a separate application. Amounts are a guide; the official office decides.')}
      </p>

      {!compact && schemes.length > 0 && (
        <div role="group" aria-label={t('schemes.listen', 'Listen')} style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 12 }}>
          {playing === null ? (
            <button type="button" className="btn-pill btn-outline-pill" style={btn}
              onClick={() => readFrom(paused !== null && paused >= 0 ? paused : -1)}>
              {paused !== null ? <Play size={15} /> : <Volume2 size={15} />}{' '}
              {paused !== null ? t('schemes.resume', 'Continue') : t('schemes.listen', 'Listen')}
            </button>
          ) : (
            <button type="button" className="btn-pill btn-outline-pill" style={btn} onClick={pause}>
              <Pause size={15} /> {t('schemes.pause', 'Pause')}
            </button>
          )}
          <button type="button" className="btn-pill btn-outline-pill" style={btn}
            onClick={() => readFrom(playing !== null ? Math.max(playing, 0) : Math.max(paused ?? 0, 0))}>
            <RotateCcw size={15} /> {t('schemes.repeat', 'Repeat')}
          </button>
          <button type="button" className="btn-pill btn-outline-pill" style={btn}
            disabled={(playing ?? paused ?? -1) + 1 >= schemes.length}
            onClick={() => { stopRef.current = true; stopSpeaking(); readFrom((playing ?? paused ?? -1) + 1); }}>
            <SkipForward size={15} /> {t('schemes.next', 'Next')}
          </button>
        </div>
      )}

      <div style={{ display: 'grid', gap: '12px' }}>
        {schemes.map((s, i) => {
          const color = PROVIDER_COLORS[s.provider || 'govt_central'] || '#0B4EA2';
          const ago = daysAgo(s.last_checked);
          const badge = badgeLabel(s.badge);
          return (
            <div
              key={s.scheme_code}
              style={{
                border: playing === i ? '2.5px solid var(--primary)' : '1.5px solid var(--border)',
                borderLeft: `5px solid ${color}`,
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
              <div style={{ fontSize: '0.8rem', fontWeight: 700, color }}>
                {providerLabel(s.provider)}
                {s.run_by ? ` · ${s.run_by}` : ''}
              </div>
              {(badge || areaLabel(s.area_match)) && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6 }}>
                  {badge && (
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, padding: '2px 9px', borderRadius: 999, fontSize: '0.76rem', fontWeight: 800, backgroundColor: BADGE_STYLE[s.badge || 'checked']?.bg, color: BADGE_STYLE[s.badge || 'checked']?.fg }}>
                      <BadgeCheck size={13} /> {badge}
                    </span>
                  )}
                  {areaLabel(s.area_match) && s.badge !== 'catalogue' && (
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, padding: '2px 9px', borderRadius: 999, fontSize: '0.76rem', fontWeight: 800, backgroundColor: s.area_match === 'nearby' ? '#FFF4E0' : '#F1F3F5', color: s.area_match === 'nearby' ? '#8A5A00' : 'var(--text-main)' }}>
                      <MapPin size={13} /> {areaLabel(s.area_match)}
                    </span>
                  )}
                </div>
              )}
              {s.description && <p style={{ margin: '6px 0', fontWeight: 600 }}>{s.description}</p>}
              {!s.estimated_amount && s.amount_text && (
                <p style={{ margin: '4px 0', fontWeight: 700, color: 'var(--primary)' }}>{s.amount_text}</p>
              )}
              {s.deadline && (
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: '0.85rem', fontWeight: 700, margin: '4px 0' }}>
                  <CalendarClock size={14} /> {t('schemes.deadline', { date: new Date(s.deadline).toLocaleDateString(i18n.language), defaultValue: `Apply by ${s.deadline}` })}
                </div>
              )}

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
                          display: 'inline-flex', alignItems: 'center', gap: '4px', padding: '2px 10px', borderRadius: '999px',
                          border: '1px solid var(--border)', backgroundColor: ready ? '#E8F5E9' : '#FFFFFF', fontWeight: 600,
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
                    <a href={s.url} target="_blank" rel="noopener noreferrer" className="btn-pill btn-outline-pill"
                      style={{ minHeight: '40px', padding: '8px 16px', fontWeight: 800, textDecoration: 'none' }}>
                      <ExternalLink size={15} /> {t('schemes.openSite', 'Open official site')}
                    </a>
                  )}
                  {s.helpline && (
                    <a href={`tel:${s.helpline.replace(/[^0-9]/g, '')}`} className="btn-pill btn-outline-pill"
                      style={{ minHeight: '40px', padding: '8px 16px', fontWeight: 800, textDecoration: 'none' }}>
                      <Phone size={15} /> {t('schemes.call', 'Call')} {s.helpline}
                    </a>
                  )}
                </div>
              )}
              {(s.source_url || ago !== null) && (
                <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)', fontWeight: 600, marginTop: 8 }}>
                  {s.source_url && (
                    <a href={s.source_url} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--text-muted)' }}>
                      {t('schemes.source', 'Source')}: {(() => { try { return new URL(s.source_url).hostname; } catch { return s.source_url; } })()}
                    </a>
                  )}
                  {s.source_url && ago !== null ? ' · ' : ''}
                  {ago !== null && (ago === 0
                    ? t('schemes.checked_today', 'Last checked today')
                    : t('schemes.checked_days', { n: ago, defaultValue: `Last checked ${ago} days ago` }))}
                </div>
              )}
              {compact && s.url && (
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                  {s.url}
                  {s.helpline ? ` · ${s.helpline}` : ''}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {!compact && (
        <div style={{ marginTop: 14 }}>
          {showReport ? (
            <ReportRelief place={place} onClose={() => setShowReport(false)} />
          ) : (
            <button type="button" className="btn-pill btn-outline-pill" style={btn} onClick={() => setShowReport(true)}>
              <Megaphone size={15} /> {t('schemes.report_open', 'Heard about other relief? Tell us')}
            </button>
          )}
        </div>
      )}

      {onDownloadForm && (
        <button type="button" onClick={onDownloadForm} className="btn-pill btn-orange-pill"
          style={{ marginTop: '14px', minHeight: '46px', padding: '10px 22px', fontWeight: 800 }}>
          <Download size={16} /> {t('schemes.downloadForm', 'Download pre-filled form (PDF)')}
        </button>
      )}
    </div>
  );
};

export default SchemeList;
