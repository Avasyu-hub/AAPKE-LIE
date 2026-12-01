// Track page: the family asks a neighbour or panchayat member to confirm their claim, by sharing a
// link (WhatsApp, SMS...). Each confirmation helps the officer trust the claim.
import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Share2, Users } from 'lucide-react';
import { getAttestLink, errorText } from '../api/client';

export const AttestShare: React.FC<{ claimId: string }> = ({ claimId }) => {
  const { t } = useTranslation();
  const [url, setUrl] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const share = async () => {
    setMsg(null);
    try {
      const res = await getAttestLink(claimId);
      setUrl(res.url);
      const text = t('attest.shareText', {
        url: res.url,
        defaultValue: `Please confirm my disaster relief claim on Aapke Liye (takes 1 minute): ${res.url}`,
      });
      if (navigator.share) {
        await navigator.share({ title: 'Aapke Liye', text, url: res.url }).catch(() => undefined);
      } else {
        await navigator.clipboard?.writeText(res.url).catch(() => undefined);
        setMsg(t('attest.copied', 'Link copied. Send it to a neighbour or panchayat member.'));
      }
    } catch (e) {
      setMsg(errorText(e));
    }
  };

  return (
    <div style={{ border: '1px solid var(--border)', borderRadius: 16, padding: 18, marginTop: 16, backgroundColor: '#FFF' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 800, fontSize: '1.05rem' }}>
        <Users size={20} color="var(--primary)" /> {t('attest.title', 'Ask a neighbour or panchayat member to confirm')}
      </div>
      <p style={{ margin: '6px 0 12px', color: 'var(--text-muted)', fontWeight: 600 }}>
        {t('attest.body', 'They open a link on their own phone and confirm your house was fine before and damaged by the disaster. This helps the officer approve faster.')}
      </p>
      <button className="btn-pill btn-orange-pill" onClick={share} style={{ gap: 8, minHeight: 46 }}>
        <Share2 size={18} /> {t('attest.share', 'Share confirmation link')}
      </button>
      {url && (
        <div style={{ marginTop: 10, fontSize: '0.85rem', wordBreak: 'break-all' }}>
          <a href={url} target="_blank" rel="noreferrer">{url}</a>
        </div>
      )}
      {msg && <div style={{ marginTop: 8, fontSize: '0.88rem', fontWeight: 600 }}>{msg}</div>}
    </div>
  );
};

export default AttestShare;
