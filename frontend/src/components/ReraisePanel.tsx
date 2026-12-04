// src/components/ReraisePanel.tsx
// Family side of "re-raise": after 14 days without a decision (or payment), ask the officer why the
// claim is stuck. It goes back to the top of the officer's queue; their reply shows here.
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { BellRing, Clock, MessageSquareReply, Send } from 'lucide-react';
import { Escalation, errorText, reraiseClaim } from '../api/client';

interface Props {
  claimId: string;
  escalation: Escalation;
  onChange: (e: Escalation) => void;
}

const fmt = (iso: string, lang: string) => {
  try {
    return new Date(iso).toLocaleDateString(lang, { day: 'numeric', month: 'short', year: 'numeric' });
  } catch {
    return iso.slice(0, 10);
  }
};

export const ReraisePanel: React.FC<Props> = ({ claimId, escalation: e, onChange }) => {
  const { t, i18n } = useTranslation();
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const past = e.reraises || [];
  const last = past[past.length - 1];
  if (!e.can_reraise && !e.open_reraise && !past.length && !e.reraise_in_days) return null;

  const send = async () => {
    setBusy(true);
    setErr(null);
    try {
      onChange(await reraiseClaim(claimId, message.trim()));
      setMessage('');
    } catch (x) {
      setErr(errorText(x));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card-soft" style={{ padding: 22, marginTop: 28, textAlign: 'left' }}>
      <h3 style={{ margin: '0 0 6px 0', display: 'flex', alignItems: 'center', gap: 8, fontSize: '1.15rem' }}>
        <BellRing size={20} color="var(--accent)" /> {t('reraise.title', 'Is your claim stuck?')}
      </h3>

      {last?.reply && (
        <div style={{ backgroundColor: '#E8F5EE', borderRadius: 12, padding: '12px 14px', margin: '8px 0' }}>
          <div style={{ fontWeight: 800, display: 'flex', alignItems: 'center', gap: 6 }}>
            <MessageSquareReply size={16} /> {t('reraise.reply', { date: fmt(last.reply.at, i18n.language), defaultValue: `Officer's reply (${fmt(last.reply.at, i18n.language)})` })}
          </div>
          <div style={{ fontWeight: 600, marginTop: 4 }}>{last.reply.note}</div>
        </div>
      )}

      {e.open_reraise && last && (
        <p style={{ fontWeight: 700, display: 'flex', alignItems: 'center', gap: 6, margin: '8px 0' }}>
          <Clock size={16} /> {t('reraise.waiting', { date: fmt(last.at, i18n.language), defaultValue: `You asked the officer on ${fmt(last.at, i18n.language)}. Waiting for their reply.` })}
        </p>
      )}

      {e.can_reraise && (
        <>
          <p style={{ fontWeight: 600, margin: '0 0 10px 0', color: 'var(--text-muted)' }}>
            {t('reraise.help', { days: e.days_pending, defaultValue: `Your claim has waited ${e.days_pending} days. You can ask the officer why it is stuck. Your claim goes back to the top of their list.` })}
          </p>
          <textarea
            rows={2}
            value={message}
            onChange={(ev) => setMessage(ev.target.value)}
            maxLength={500}
            placeholder={t('reraise.placeholder', 'Anything to add? (optional) e.g. nobody came to see the house')}
            style={{ width: '100%', borderRadius: 10, border: '1.5px solid var(--border)', padding: 10, fontSize: '1rem', fontFamily: 'inherit' }}
          />
          <button type="button" className="btn-pill btn-orange-pill" disabled={busy} onClick={send}
            style={{ minHeight: 46, padding: '10px 20px', fontWeight: 800, marginTop: 10 }}>
            <Send size={16} /> {busy ? '…' : t('reraise.button', 'Ask the officer why it is stuck')}
          </button>
        </>
      )}

      {!e.can_reraise && !e.open_reraise && !!e.reraise_in_days && (
        <p style={{ fontWeight: 600, margin: '6px 0 0 0', color: 'var(--text-muted)' }}>
          {t('reraise.later', { n: e.reraise_in_days, defaultValue: `If nothing happens, you can ask the officer in ${e.reraise_in_days} day(s).` })}
        </p>
      )}
      {err && <p style={{ color: '#C0392B', fontWeight: 700 }}>{err}</p>}
    </div>
  );
};

export default ReraisePanel;
