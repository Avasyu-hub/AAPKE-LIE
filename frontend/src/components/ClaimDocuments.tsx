// Claimant's view (Track page): documents fetched from DigiLocker for this claim, and any document
// the officer asked for, with a button to allow it on DigiLocker.
import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { FileText, ShieldCheck, AlertCircle } from 'lucide-react';
import {
  approveDocumentRequest,
  claimsOnThisDevice,
  getClaimDocuments,
  openClaimDocument,
  type ClaimDocumentsView,
} from '../api/client';

export const ClaimDocuments: React.FC<{ claimId: string }> = ({ claimId }) => {
  const { t } = useTranslation();
  const [view, setView] = useState<ClaimDocumentsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const mine = claimsOnThisDevice().includes(claimId);

  const load = useCallback(async () => {
    if (!mine) return;
    try {
      setView(await getClaimDocuments(claimId));
    } catch {
      setView(null);
    }
  }, [claimId, mine]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!mine || !view) return null;
  const dl = view.digilocker;
  const fromDl = view.documents.filter((d) => d.source === 'digilocker');
  const waiting = view.document_requests.filter((r) => r.status !== 'received');
  const docLabel = (dt: string, fallback?: string) => t(`digilocker.doc.${dt}`, fallback || dt.replace(/_/g, ' '));

  const statusText: Record<string, string> = {
    fetched: t('digilocker.claim.fetched', 'Your documents were fetched from DigiLocker.'),
    partial: t('digilocker.claim.partial', 'Some documents were fetched. Others are not in your DigiLocker.'),
    missing: t('digilocker.claim.missing', 'The documents you allowed are not in your DigiLocker yet.'),
    pending_link: t('digilocker.claim.pendingLink', 'Documents pending: connect DigiLocker on the Prepare page so the office can fetch them.'),
    expired: t('digilocker.claim.expired', 'Your DigiLocker permission ended. Connect again on the Prepare page.'),
    unreachable: t('digilocker.claim.unreachable', 'DigiLocker could not be reached. The office will try again.'),
  };

  const allow = async (reqId: string) => {
    if (!view.household_id) {
      setError(t('digilocker.claim.needVault', 'Link your family vault to this claim first (Prepare page).'));
      return;
    }
    setBusy(reqId);
    setError(null);
    try {
      const r = await approveDocumentRequest(claimId, reqId, view.household_id);
      if (r.status === 'received') await load();
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="card-soft" style={{ padding: '18px', marginTop: '20px' }} aria-labelledby="claim-docs-title">
      <h3 id="claim-docs-title" style={{ marginTop: 0, display: 'flex', alignItems: 'center', gap: '8px' }}>
        <ShieldCheck size={20} /> {t('digilocker.claim.title', 'Official documents')}
      </h3>
      {dl?.status && <p style={{ color: dl.status === 'fetched' ? 'var(--leaf, #2A7B4C)' : '#B26A00' }}>{statusText[dl.status] || dl.status}</p>}

      {waiting.length > 0 && (
        <div style={{ background: '#FFF7E6', border: '1px solid #F5C26B', borderRadius: '8px', padding: '12px', marginBottom: '12px' }}>
          <p style={{ margin: '0 0 8px', fontWeight: 700, display: 'flex', gap: '8px', alignItems: 'center' }}>
            <AlertCircle size={18} /> {t('digilocker.claim.officerAsks', 'The relief office needs:')}
          </p>
          {waiting.map((r) => (
            <div key={r.id} style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap', marginBottom: '6px' }}>
              <span>
                {docLabel(r.doc_type, r.label)}
                {r.note ? ` — ${r.note}` : ''}
              </span>
              <button
                type="button"
                onClick={() => allow(r.id)}
                disabled={busy === r.id}
                style={{ minHeight: '40px', padding: '6px 14px', borderRadius: '8px', border: 'none', background: '#0B4EA2', color: '#fff', fontWeight: 700, cursor: 'pointer' }}
              >
                {t('digilocker.claim.allow', 'Allow on DigiLocker')}
              </button>
            </div>
          ))}
        </div>
      )}

      {fromDl.length > 0 && (
        <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
          {fromDl.map((d) => (
            <li key={d.id} style={{ display: 'flex', alignItems: 'center', gap: '10px', padding: '6px 0' }}>
              <FileText size={18} />
              <span style={{ flex: 1 }}>
                {docLabel(d.doc_type, d.filename)} {d.issuer ? <small style={{ color: 'var(--muted)' }}>({d.issuer})</small> : null}
              </span>
              {d.purged_at ? (
                <small style={{ color: 'var(--muted)' }}>{t('digilocker.claim.deleted', 'Copy deleted (claim closed)')}</small>
              ) : (
                <button type="button" onClick={() => openClaimDocument(claimId, d.id)} style={{ minHeight: '40px', padding: '6px 12px', borderRadius: '8px', border: '1px solid var(--border)', background: 'transparent', cursor: 'pointer' }}>
                  {t('digilocker.claim.open', 'Open')}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && (
        <p role="alert" style={{ color: '#C62828' }}>
          {error}
        </p>
      )}
    </section>
  );
};

export default ClaimDocuments;
