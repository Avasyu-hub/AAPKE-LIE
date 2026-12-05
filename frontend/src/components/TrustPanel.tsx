// Officer: one trust score for the claim with every reason, and the evidence behind it: satellite
// before/after at the spot, ownership from documents, overlaps with other claims, neighbour /
// panchayat confirmations, and the officer's own field visit. All checks run automatically; the
// score is advice, never an automatic rejection.
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { CheckCircle2, AlertTriangle, MinusCircle, CircleDashed, RefreshCw, MapPinned, Satellite, FileCheck2, Users, Copy, History, Lock } from 'lucide-react';
import type { ClaimOut } from '../types/api';
import { recordFieldVisit, recheckClaim, getClaimHistory, getStaffClaim, errorText, AuditEntry, AuditChainCheck } from '../api/client';

const BAND = {
  high: { bg: '#E8F5E9', fg: '#1E7B3C', ring: '#2E9E50' },
  medium: { bg: '#FFF6E0', fg: '#8A5A00', ring: '#E3A72F' },
  low: { bg: '#FDECEA', fg: '#A93226', ring: '#C0392B' },
};
const fmt = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '';

const card: React.CSSProperties = {
  border: '1px solid var(--border, #E3E0DA)', borderRadius: '14px', padding: '14px 16px', marginTop: '12px', backgroundColor: '#FFF',
};
const h4: React.CSSProperties = { margin: '0 0 8px 0', fontSize: '0.98rem', fontWeight: 800, display: 'flex', alignItems: 'center', gap: '8px' };
const small: React.CSSProperties = { fontSize: '0.86rem', color: 'var(--text-muted)', fontWeight: 600, lineHeight: 1.5 };

function Icon({ effect }: { effect: string }) {
  if (effect === 'plus') return <CheckCircle2 size={16} color="#1E7B3C" />;
  if (effect === 'minus') return <AlertTriangle size={16} color="#C0392B" />;
  if (effect === 'neutral') return <MinusCircle size={16} color="#8A5A00" />;
  return <CircleDashed size={16} color="#999" />;
}

export const TrustPanel: React.FC<{ claim: ClaimOut; onChange: (c: ClaimOut) => void }> = ({ claim, onChange }) => {
  const { t } = useTranslation();
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [recheckMsg, setRecheckMsg] = useState<string | null>(null);
  const [history, setHistory] = useState<{ entries: AuditEntry[]; chain: AuditChainCheck } | null>(null);
  const tr = claim.trust;
  const wchecks = Object.fromEntries((claim.witness_checks?.items || []).map((w) => [w.index, w]));
  const pats = claim.patterns?.alerts || [];
  const loadHistory = async () => {
    try {
      setHistory(await getClaimHistory(claim.id));
    } catch (e) {
      setMsg(errorText(e));
    }
  };
  const own = claim.ownership;
  const sat = claim.satellite;
  const dups = claim.duplicates?.items || [];
  const atts = claim.attestations || [];
  const fv = claim.field_visit;

  const visit = async (result: 'confirmed' | 'partly' | 'not_confirmed') => {
    setBusy(true);
    setMsg(null);
    try {
      onChange(await recordFieldVisit(claim.id, result, note || undefined));
      setNote('');
    } catch (e) {
      setMsg(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  /** Runs every check again on the server, then keeps looking (every 3 s, up to 90 s) and shows the new
   *  score here as soon as it is ready, so the officer does not have to reopen the claim. */
  const recheck = async () => {
    const before = claim.trust?.computed_at || '';
    setBusy(true);
    setRecheckMsg(t('trust.rechecking', 'Checking again: satellite, documents, photos and confirmations…'));
    try {
      await recheckClaim(claim.id);
      for (let i = 0; i < 30; i++) {
        await new Promise((r) => setTimeout(r, 3000));
        const fresh = await getStaffClaim(claim.id);
        if ((fresh.trust?.computed_at || '') !== before) {
          onChange(fresh);
          setRecheckMsg(t('trust.recheckDone', { score: fresh.trust?.score ?? '–', defaultValue: 'Done: score is now {{score}} / 100.' }));
          return;
        }
      }
      setRecheckMsg(t('trust.recheckSlow', 'Still checking (satellite images can take longer). Open the claim again in a few minutes.'));
    } catch (e) {
      setRecheckMsg(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  if (!tr) {
    return (
      <div style={card}>
        <div style={small}>{t('trust.pending', 'Automatic checks are running for this claim. Reopen it in a minute.')}</div>
      </div>
    );
  }
  const b = BAND[tr.band];
  const done = tr.reasons.filter((r) => r.effect !== 'not_checked');
  const notDone = tr.reasons.filter((r) => r.effect === 'not_checked');

  return (
    <div style={{ marginBottom: '16px' }}>
      {/* score */}
      <div style={{ ...card, backgroundColor: b.bg, borderColor: b.ring, display: 'flex', gap: '16px', alignItems: 'center', flexWrap: 'wrap' }}>
        <div
          aria-label={t('trust.scoreLabel', { score: tr.score, defaultValue: `Trust score ${tr.score} out of 100` })}
          style={{
            width: 78, height: 78, borderRadius: '50%', border: `6px solid ${b.ring}`, display: 'flex', flexDirection: 'column',
            alignItems: 'center', justifyContent: 'center', backgroundColor: '#FFF', flexShrink: 0,
          }}
        >
          <span style={{ fontSize: '1.6rem', fontWeight: 900, color: b.fg, lineHeight: 1 }}>{tr.score}</span>
          <span style={{ fontSize: '0.66rem', fontWeight: 800, color: b.fg }}>/ 100</span>
        </div>
        <div style={{ flex: 1, minWidth: 200 }}>
          <div style={{ fontWeight: 900, color: b.fg, fontSize: '1.08rem' }}>
            {t(`trust.band.${tr.band}`, { high: 'Fast-track: evidence agrees', medium: 'Officer review', low: 'Field visit before approval' }[tr.band])}
          </div>
          <div style={{ ...small, color: b.fg }}>
            {t('trust.checksDone', { n: tr.checks_done, defaultValue: `${tr.checks_done} automatic checks done` })} ·{' '}
            {t('trust.advice', 'The score is advice: you decide.')}
          </div>
          {tr.hard_warnings.length > 0 && (
            <div style={{ marginTop: 6, fontWeight: 800, color: '#A93226', fontSize: '0.9rem' }}>⚠ {tr.hard_warnings.join(' · ')}</div>
          )}
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6 }}>
          <button className="btn-pill btn-outline-pill" onClick={recheck} disabled={busy} style={{ gap: 6, minHeight: 40 }}>
            <RefreshCw size={16} className={busy ? 'spin' : undefined} /> {t('trust.recheck', 'Check again')}
          </button>
          {recheckMsg && <div role="status" style={{ ...small, maxWidth: 260, textAlign: 'right', fontWeight: 700 }}>{recheckMsg}</div>}
        </div>
      </div>

      {/* reasons */}
      <div style={card}>
        <h4 style={h4}>{t('trust.reasons', 'Why this score')}</h4>
        <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
          {done.map((r) => (
            <li key={r.signal} style={{ display: 'flex', gap: 8, alignItems: 'flex-start', padding: '4px 0', fontSize: '0.92rem', fontWeight: 600 }}>
              <span style={{ marginTop: 2 }}><Icon effect={r.effect} /></span> {r.text}
            </li>
          ))}
        </ul>
        {notDone.length > 0 && (
          <details style={{ marginTop: 6 }}>
            <summary style={{ ...small, cursor: 'pointer' }}>
              {t('trust.notChecked', { n: notDone.length, defaultValue: `${notDone.length} checks not available for this claim` })}
            </summary>
            <ul style={{ listStyle: 'none', padding: 0, margin: '6px 0 0 0' }}>
              {notDone.map((r) => (
                <li key={r.signal} style={{ display: 'flex', gap: 8, ...small }}>
                  <Icon effect="not_checked" /> {r.text}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>

      {/* satellite before/after */}
      {sat && (
        <div style={card}>
          <h4 style={h4}><Satellite size={17} /> {t('trust.satellite', 'Satellite before / after at the photo spot')}</h4>
          <div style={{ fontWeight: 700, fontSize: '0.92rem' }}>{sat.summary}</div>
          {sat.before && sat.after && (
            <table style={{ marginTop: 8, fontSize: '0.84rem', borderCollapse: 'collapse', width: '100%' }}>
              <thead>
                <tr style={{ textAlign: 'left', color: 'var(--text-muted)' }}>
                  <th></th>
                  <th>{t('trust.before', 'Before')} · {fmt(sat.before.date)}</th>
                  <th>{t('trust.after', 'After')} · {fmt(sat.after.date)}</th>
                </tr>
              </thead>
              <tbody>
                <tr><td>{t('trust.vegetation', 'Vegetation (NDVI)')}</td><td>{sat.before.ndvi}</td><td>{sat.after.ndvi}</td></tr>
                <tr><td>{t('trust.water', 'Water (MNDWI)')}</td><td>{sat.before.mndwi}</td><td>{sat.after.mndwi}</td></tr>
                <tr><td>{t('trust.burn', 'Burn ratio (NBR)')}</td><td>{sat.before.nbr}</td><td>{sat.after.nbr}</td></tr>
              </tbody>
            </table>
          )}
          <div style={{ ...small, marginTop: 6 }}>
            {t('trust.satelliteNote', 'Free Sentinel images (10 m): they show whether this spot changed, not one house. Source: Copernicus Sentinel-2 / GFM.')}
          </div>
        </div>
      )}

      {/* ownership */}
      {own && (
        <div style={card}>
          <h4 style={h4}><FileCheck2 size={17} /> {t('trust.ownership', 'Ownership / residence from documents')}</h4>
          <div style={{ fontWeight: 700, fontSize: '0.92rem' }}>
            {own.summary}
            {own.sandbox ? ` · ${t('trust.sandbox', 'sandbox sample documents')}` : ''}
          </div>
          {own.checks?.length > 0 && (
            <ul style={{ listStyle: 'none', padding: 0, margin: '6px 0 0 0' }}>
              {own.checks.map((c) => (
                <li key={c.check} style={{ display: 'flex', gap: 8, fontSize: '0.88rem', fontWeight: 600, padding: '2px 0' }}>
                  <Icon effect={c.ok ? 'plus' : 'minus'} /> {c.check} — <span style={{ color: 'var(--text-muted)' }}>{c.detail}</span>
                </li>
              ))}
            </ul>
          )}
          {own.plot?.plot && (
            <div style={{ ...small, marginTop: 6 }}>
              {t('trust.plot', {
                plot: own.plot.plot, khata: own.plot.khata || '—', village: own.plot.village || '—',
                defaultValue: `Plot ${own.plot.plot} · Khatian/Khata ${own.plot.khata || '—'} · ${own.plot.village || '—'}`,
              })}{' '}
              ·{' '}
              <a href="https://banglarbhumi.gov.in/" target="_blank" rel="noreferrer" style={{ color: 'var(--primary)', fontWeight: 800 }}>
                {t('trust.landPortal', 'Check on the state land portal')}
              </a>
            </div>
          )}
        </div>
      )}

      {/* duplicates */}
      {dups.length > 0 && (
        <div style={{ ...card, borderColor: '#E3A72F' }}>
          <h4 style={h4}><Copy size={17} /> {t('trust.duplicates', 'Overlaps with other claims')}</h4>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {dups.map((d, i) => (
              <li key={i} style={{ fontSize: '0.9rem', fontWeight: 600, color: d.severity === 'high' ? '#A93226' : '#8A5A00' }}>
                {d.detail} ({d.claim_id})
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* village patterns */}
      {pats.length > 0 && (
        <div style={{ ...card, borderColor: '#E3A72F' }}>
          <h4 style={h4}><AlertTriangle size={17} color="#8A5A00" /> {t('trust.patterns', 'Patterns across claims in this village')}</h4>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {pats.map((p, i) => (
              <li key={i} style={{ fontSize: '0.9rem', fontWeight: 600, color: '#8A5A00' }}>
                {p.detail}
                {p.claims?.length ? ` (${p.claims.slice(0, 4).join(', ')}${p.claims.length > 4 ? '…' : ''})` : ''}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* attestations */}
      <div style={card}>
        <h4 style={h4}><Users size={17} /> {t('trust.attestations', 'Confirmations from neighbours / panchayat')}</h4>
        {atts.length === 0 ? (
          <div style={small}>{t('trust.noAttestations', 'None yet. The family can share a confirmation link from their Track page.')}</div>
        ) : (
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {atts.map((a, i) => (
              <li key={i} style={{ fontSize: '0.9rem', fontWeight: 600 }}>
                {a.name} ({a.role.replace('_', ' ')}{a.relation ? `, ${a.relation}` : ''}) · {a.phone_masked} · {fmt(a.at)}
                {typeof a.distance_km === 'number' && ` · ${t('trust.witnessDistance', { km: a.distance_km, defaultValue: `${a.distance_km} km from the property` })}`}
                {wchecks[i] && !wchecks[i].ok && (
                  <div style={{ color: '#A93226', fontSize: '0.84rem', fontWeight: 700 }}>
                    ⚠ {t('trust.witnessNotCounted', 'Not counted:')} {wchecks[i].flags.join(' · ')}
                  </div>
                )}
                <div style={small}>
                  {[a.confirms.lives_there && t('trust.livesThere', 'lives there'), a.confirms.intact_before && t('trust.intactBefore', 'was intact before'),
                    a.confirms.damaged_by_disaster && t('trust.damagedByDisaster', 'damaged by the disaster')].filter(Boolean).join(' · ')}
                  {a.note ? ` — “${a.note}”` : ''}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* field visit */}
      <div style={card}>
        <h4 style={h4}><MapPinned size={17} /> {t('trust.fieldVisit', 'Field visit')}</h4>
        {fv && (
          <div style={{ fontWeight: 700, fontSize: '0.9rem', marginBottom: 8 }}>
            {t(`trust.fv.${fv.result}`, { confirmed: 'Confirmed on the spot', partly: 'Partly confirmed', not_confirmed: 'Not confirmed on the spot' }[fv.result])}
            {fv.note ? ` — ${fv.note}` : ''} · {fv.by} · {fmt(fv.at)}
          </div>
        )}
        <textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder={t('trust.fieldNote', 'What you saw on the spot (optional)')}
          rows={2}
          style={{ width: '100%', boxSizing: 'border-box', borderRadius: 10, border: '1px solid #DDD', padding: 8, fontSize: '0.92rem' }}
        />
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
          <button className="btn-pill btn-orange-pill" disabled={busy} onClick={() => visit('confirmed')}>{t('trust.fvConfirm', 'Damage confirmed')}</button>
          <button className="btn-pill btn-outline-pill" disabled={busy} onClick={() => visit('partly')}>{t('trust.fvPartly', 'Partly')}</button>
          <button className="btn-pill btn-outline-pill" disabled={busy} onClick={() => visit('not_confirmed')} style={{ color: '#A93226' }}>
            {t('trust.fvNo', 'Not as claimed')}
          </button>
        </div>
        {msg && <div style={{ ...small, marginTop: 8 }}>{msg}</div>}
      </div>

      {/* tamper-proof history */}
      <div style={card}>
        <h4 style={h4}><History size={17} /> {t('trust.history', 'Claim history (tamper-proof log)')}</h4>
        {!history ? (
          <button className="btn-pill btn-outline-pill" onClick={loadHistory} style={{ minHeight: 40 }}>
            {t('trust.showHistory', 'Show who did what, and when')}
          </button>
        ) : (
          <>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 800, fontSize: '0.88rem',
              color: history.chain.ok ? '#1E7B3C' : '#A93226', marginBottom: 6 }}>
              <Lock size={15} />
              {history.chain.ok
                ? t('trust.chainOk', { n: history.chain.checked, defaultValue: `Log intact: ${history.chain.checked} recent entries checked, none changed or removed` })
                : t('trust.chainBroken', { n: history.chain.problems.length, defaultValue: `WARNING: the log was changed (${history.chain.problems.length} problems)` })}
            </div>
            <ul style={{ listStyle: 'none', padding: 0, margin: 0, maxHeight: 260, overflowY: 'auto' }}>
              {history.entries.map((e) => (
                <li key={e.seq} style={{ ...small, padding: '3px 0', borderBottom: '1px solid #F0EEE9' }}>
                  <strong style={{ color: 'var(--text)' }}>{new Date(e.timestamp).toLocaleString('en-IN', { hour12: false })}</strong>{' '}
                  · {e.event.replace(/_/g, ' ')} · {e.actor}
                  {e.extra?.new ? ` → ${e.extra.new}` : e.extra?.result ? ` → ${e.extra.result}` : ''}
                  <span style={{ color: '#AAA' }}> · #{e.seq}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
};

export default TrustPanel;
