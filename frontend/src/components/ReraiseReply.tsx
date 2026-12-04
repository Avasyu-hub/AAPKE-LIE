// src/components/ReraiseReply.tsx
// Officer side of "re-raise": the family asked why their claim is stuck. Shows their message and how
// long they waited; the officer's reply goes back to the family's Track page. Changing the claim's
// status also counts as a reply.
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { BellRing, Send } from 'lucide-react';
import { errorText, replyReraise } from '../api/client';
import type { StaffClaimOut } from '../types/api';

export const ReraiseReply: React.FC<{ claim: StaffClaimOut; onReplied: () => void }> = ({ claim, onReplied }) => {
  const { t } = useTranslation();
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const all = claim.reraises || [];
  const last = all[all.length - 1];
  if (!last) return null;
  const open = !last.reply;

  return (
    <div style={{ border: open ? '2px solid var(--accent)' : '1px solid var(--border)', borderRadius: 14, padding: 16, marginBottom: 20, backgroundColor: open ? '#FFF6F2' : '#FFF', textAlign: 'left' }}>
      <div style={{ fontWeight: 900, display: 'flex', alignItems: 'center', gap: 8 }}>
        <BellRing size={18} color="var(--accent)" />
        {open
          ? t('reraise.officerOpen', { days: last.days_pending, n: all.length, defaultValue: `The family asked why this claim is stuck (waiting ${last.days_pending} days, request ${all.length})` })
          : t('reraise.officerDone', 'The family asked why this claim was stuck; answered')}
      </div>
      {last.message && <p style={{ margin: '6px 0', fontWeight: 600 }}>"{last.message}"</p>}
      {last.reply && (
        <p style={{ margin: '6px 0', fontWeight: 600, color: 'var(--text-muted)' }}>
          {t('reraise.officerReplied', { by: last.reply.by, defaultValue: `Reply by ${last.reply.by}` })}: {last.reply.note}
        </p>
      )}
      {open && (
        <>
          <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000}
            placeholder={t('reraise.officerPlaceholder', 'Reply to the family in simple words, e.g. "Field visit on 12 December."')}
            style={{ width: '100%', borderRadius: 10, border: '1.5px solid var(--border)', padding: 10, fontFamily: 'inherit', fontSize: '0.95rem', marginTop: 6 }} />
          <button className="btn-pill btn-orange-pill" disabled={busy || !note.trim()} style={{ minHeight: 42, padding: '8px 18px', fontWeight: 800, marginTop: 8 }}
            onClick={async () => {
              setBusy(true);
              setErr(null);
              try {
                await replyReraise(claim.id, note.trim());
                setNote('');
                onReplied();
              } catch (e) {
                setErr(errorText(e));
              } finally {
                setBusy(false);
              }
            }}>
            <Send size={15} /> {t('reraise.officerSend', 'Send reply to the family')}
          </button>
          <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontWeight: 600, marginTop: 6 }}>
            {t('reraise.officerHint', 'Changing the status below also answers the family.')}
          </div>
        </>
      )}
      {err && <div style={{ color: '#C0392B', fontWeight: 700 }}>{err}</div>}
    </div>
  );
};

export default ReraiseReply;
