// Officer's view of a claim's official documents: what came from DigiLocker, what is pending,
// and a way to ask the family for one more document.
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { FileText, RefreshCw, Send, ShieldCheck } from 'lucide-react';
import { getDigiLockerInfo, staffOpenDocument, staffRefreshDigiLocker, staffRequestDocument, type DigiLockerInfo } from '../api/client';

interface Props {
  claim: any;
}

export const OfficerDocuments: React.FC<Props> = ({ claim }) => {
  const { t } = useTranslation();
  const [info, setInfo] = useState<DigiLockerInfo | null>(null);
  const [docs, setDocs] = useState<any[]>(claim.documents || []);
  const [dl, setDl] = useState<any>(claim.digilocker || null);
  const [reqs, setReqs] = useState<any[]>(claim.document_requests || []);
  const [want, setWant] = useState('land_record');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    getDigiLockerInfo().then(setInfo).catch(() => setInfo(null));
  }, []);
  useEffect(() => {
    setDocs(claim.documents || []);
    setDl(claim.digilocker || null);
    setReqs(claim.document_requests || []);
    setMsg(null);
  }, [claim.id, claim.documents, claim.digilocker, claim.document_requests]);

  const label = (dt: string) => t(`digilocker.doc.${dt}`, info?.documents.find((d) => d.doc_type === dt)?.label || dt.replace(/_/g, ' '));

  const ask = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await staffRequestDocument(claim.id, want, note);
      setDocs(r.documents || []);
      setDl(r.digilocker || dl);
      setReqs((old) => [...old.filter((x) => x.id !== r.request.id), r.request]);
      setMsg(
        r.request.status === 'received'
          ? t('digilocker.officer.fetchedNow', 'Fetched from DigiLocker (the family had already allowed it).')
          : t('digilocker.officer.asked', 'Asked the family. It appears in their app; they approve on DigiLocker.')
      );
      setNote('');
    } catch (e: any) {
      setMsg(e?.message || String(e));
    } finally {
      setBusy(false);
    }
  };

  const retry = async () => {
    setBusy(true);
    try {
      const r = await staffRefreshDigiLocker(claim.id);
      setDocs(r.documents || []);
      setDl(r.digilocker || null);
    } catch (e: any) {
      setMsg(e?.message || String(e));
    } finally {
      setBusy(false);
    }
  };

  const fromDl = docs.filter((d) => d.source === 'digilocker' || d.source === 'upload');
  const statusLabel: Record<string, string> = {
    fetched: t('digilocker.officer.fetched', 'Fetched from DigiLocker'),
    partial: t('digilocker.officer.partial', 'Partly fetched'),
    missing: t('digilocker.officer.missing', 'Not in the family’s DigiLocker'),
    pending_link: t('digilocker.officer.pendingLink', 'Documents pending: family has not connected DigiLocker'),
    expired: t('digilocker.officer.expired', 'Family’s DigiLocker permission ended'),
    unreachable: t('digilocker.officer.unreachable', 'DigiLocker unreachable: try again'),
  };

  return (
    <div className="card-soft" style={{ padding: '18px', marginBottom: '20px' }}>
      <h3 style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: '8px' }}>
        <ShieldCheck size={20} /> {t('digilocker.officer.title', 'Official documents (DigiLocker)')}
        {info?.mode === 'simulator' && (
          <span style={{ background: '#FEF3C7', color: '#92400E', padding: '2px 8px', borderRadius: '999px', fontSize: '0.75rem' }}>
            {t('digilocker.sandbox', 'Sandbox')}
          </span>
        )}
      </h3>
      <p style={{ fontWeight: 700, color: dl?.status === 'fetched' ? 'var(--leaf, #2A7B4C)' : '#B26A00' }}>
        {statusLabel[dl?.status] || t('digilocker.officer.none', 'No DigiLocker check yet')}
        {dl?.missing?.length ? ` · ${t('digilocker.officer.notFound', 'not found')}: ${dl.missing.map(label).join(', ')}` : ''}
      </p>

      <ul style={{ listStyle: 'none', padding: 0 }}>
        {fromDl.map((d) => (
          <li key={d.id} style={{ display: 'flex', alignItems: 'center', gap: '10px', padding: '6px 0', borderBottom: '1px solid var(--border)' }}>
            <FileText size={18} />
            <span style={{ flex: 1 }}>
              <b>{label(d.doc_type)}</b> {d.issuer ? <small style={{ color: 'var(--muted)' }}>· {d.issuer}</small> : null}
              {d.source === 'upload' && (
                <small style={{ marginLeft: 6, background: '#FFF4E0', color: '#8A5A00', padding: '1px 8px', borderRadius: 999, fontWeight: 700 }}>
                  {t('digilocker.officer.uploaded', 'Photo sent by the family: not from the issuing office, check the original')}
                </small>
              )}
            </span>
            {d.purged_at ? (
              <small>{t('digilocker.claim.deleted', 'Copy deleted (claim closed)')}</small>
            ) : (
              <button type="button" onClick={() => staffOpenDocument(claim.id, d.id)} style={{ minHeight: '36px', padding: '4px 12px', borderRadius: '6px', border: '1px solid var(--border)', background: 'transparent', cursor: 'pointer' }}>
                {t('digilocker.claim.open', 'Open')}
              </button>
            )}
          </li>
        ))}
      </ul>

      {reqs.length > 0 && (
        <p style={{ fontSize: '0.9rem' }}>
          {t('digilocker.officer.requests', 'Requests:')}{' '}
          {reqs.map((r) => `${label(r.doc_type)} (${r.status === 'received' ? t('digilocker.officer.received', 'received') : t('digilocker.officer.waiting', 'waiting for family')})`).join(', ')}
        </p>
      )}

      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
        <label htmlFor="dl-want" style={{ fontWeight: 700 }}>
          {t('digilocker.officer.ask', 'Ask for a document:')}
        </label>
        <select id="dl-want" value={want} onChange={(e) => setWant(e.target.value)} style={{ minHeight: '40px' }}>
          {(info?.documents || []).map((d) => (
            <option key={d.doc_type} value={d.doc_type}>
              {label(d.doc_type)}
            </option>
          ))}
        </select>
        <input
          aria-label={t('digilocker.officer.reason', 'Reason (shown to the family)')}
          placeholder={t('digilocker.officer.reason', 'Reason (shown to the family)')}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          style={{ minHeight: '40px', flex: '1 1 160px' }}
        />
        <button type="button" onClick={ask} disabled={busy} style={{ minHeight: '40px', padding: '6px 14px', borderRadius: '8px', border: 'none', background: 'var(--primary)', color: '#fff', fontWeight: 700, cursor: 'pointer', display: 'inline-flex', gap: '6px', alignItems: 'center' }}>
          <Send size={16} /> {t('digilocker.officer.send', 'Request')}
        </button>
        <button type="button" onClick={retry} disabled={busy} style={{ minHeight: '40px', padding: '6px 12px', borderRadius: '8px', border: '1px solid var(--border)', background: 'transparent', cursor: 'pointer', display: 'inline-flex', gap: '6px', alignItems: 'center' }}>
          <RefreshCw size={16} /> {t('digilocker.officer.retry', 'Check DigiLocker again')}
        </button>
      </div>
      {msg && <p role="status">{msg}</p>}
    </div>
  );
};

export default OfficerDocuments;
