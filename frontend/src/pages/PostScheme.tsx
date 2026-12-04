// src/pages/PostScheme.tsx
// For government offices, insurers, NGOs and companies: post a relief scheme so disaster-hit families
// can find it, and later change, extend or close it with the private edit code. Every scheme is
// checked by an officer before families see it; after approval it shows "Verified by provider".
// (Provider-facing, in English.)
import React, { useState } from 'react';
import { CheckCircle2, ClipboardCopy, Megaphone, Search, Upload } from 'lucide-react';
import { closeProviderScheme, getProviderScheme, postProviderScheme, updateProviderScheme } from '../api/client';
import type { LiveScheme } from '../types/api';

const DISASTERS = ['flood', 'cyclone', 'earthquake', 'fire', 'landslide', 'drought', 'hail'];
const LOSSES: [string, string][] = [['house', 'House damage'], ['crop', 'Crop loss'], ['livestock', 'Livestock'], ['household', 'Household goods'], ['ex_gratia', 'Death / injury (ex-gratia)']];
const DOCS: [string, string][] = [['aadhaar', 'Aadhaar'], ['ration_card', 'Ration card'], ['land_record', 'Land record'], ['bank_passbook', 'Bank passbook'], ['voter_id', 'Voter ID'], ['death_certificate', 'Death certificate'], ['damage_photo', 'Damage photo'], ['fir_or_report', 'Police / official report'], ['crop_insurance_policy', 'Crop insurance policy']];
const TYPES: [string, string][] = [['govt_district', 'District administration'], ['govt_state', 'State government'], ['govt_central', 'Central government'], ['insurer', 'Insurance company'], ['ngo', 'NGO'], ['csr', 'Company (CSR)']];

const box: React.CSSProperties = { width: '100%', borderRadius: 10, border: '1.5px solid var(--border)', padding: '9px 10px', fontFamily: 'inherit', fontSize: '0.98rem' };
const lbl: React.CSSProperties = { display: 'grid', gap: 4, fontWeight: 700, fontSize: '0.9rem' };
const btn: React.CSSProperties = { minHeight: 44, padding: '10px 20px', fontWeight: 800 };
const split = (v: string) => v.split(',').map((x) => x.trim()).filter(Boolean);

const Checks: React.FC<{ items: [string, string][]; value: string[]; onChange: (v: string[]) => void }> = ({ items, value, onChange }) => (
  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
    {items.map(([k, l]) => (
      <label key={k} style={{ display: 'inline-flex', gap: 6, alignItems: 'center', fontWeight: 600, border: '1px solid var(--border)', borderRadius: 999, padding: '4px 12px', backgroundColor: value.includes(k) ? '#E3F2E8' : '#FFF' }}>
        <input type="checkbox" checked={value.includes(k)} onChange={(e) => onChange(e.target.checked ? [...value, k] : value.filter((x) => x !== k))} />
        {l}
      </label>
    ))}
  </div>
);

export const PostScheme: React.FC = () => {
  const [f, setF] = useState({
    organisation: '', contact_name: '', designation: '', contact_phone: '', contact_email: '',
    name: '', provider: 'govt_district', states: '', districts: '', amount_max: '', amount_text: '',
    who_qualifies: '', how_to_apply: '', deadline: '', helpline: '', apply_url: '', official_url: '',
  });
  const [disasters, setDisasters] = useState<string[]>([]);
  const [losses, setLosses] = useState<string[]>([]);
  const [docs, setDocs] = useState<string[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [done, setDone] = useState<{ provider_id: string; edit_code: string } | null>(null);
  // manage an existing posting
  const [pid, setPid] = useState('');
  const [code, setCode] = useState('');
  const [mine, setMine] = useState<{ organisation: string; review_status?: string; reason?: string; live: LiveScheme | null } | null>(null);
  const [newDeadline, setNewDeadline] = useState('');
  const [manageMsg, setManageMsg] = useState('');

  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr('');
    try {
      const r = await postProviderScheme({
        ...f, states: split(f.states), districts: split(f.districts), amount_max: f.amount_max ? Number(f.amount_max) : null,
        deadline: f.deadline || null, disaster_types: disasters, loss_categories: losses, documents: docs,
        summary: { en: f.who_qualifies.slice(0, 300) },
      }, file);
      setDone(r);
    } catch (e2: any) {
      setErr(e2?.message || 'Could not send. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  const lookUp = async () => {
    setManageMsg('');
    try {
      setMine(await getProviderScheme(pid.trim(), code.trim()));
    } catch (e: any) {
      setMine(null);
      setManageMsg(e?.message || 'Not found');
    }
  };

  return (
    <div style={{ maxWidth: 860, margin: '0 auto', padding: '28px 18px 60px', textAlign: 'left' }}>
      <h1 style={{ fontSize: '1.7rem', margin: '0 0 6px 0', display: 'flex', gap: 10, alignItems: 'center' }}><Megaphone /> Post a relief scheme</h1>
      <p style={{ fontWeight: 600, color: 'var(--text-muted)', marginTop: 0 }}>
        For government offices, insurers, NGOs and companies running disaster relief. Families using Aapke Liye are matched to your scheme by district, disaster and loss, and hear it read out in their language.
        An officer checks every scheme before families see it. After approval it shows <b>"Verified by provider"</b>.
      </p>

      {done ? (
        <div className="card-soft" style={{ padding: 20 }}>
          <h3 style={{ marginTop: 0, display: 'flex', gap: 8, alignItems: 'center' }}><CheckCircle2 color="#2A7B4C" /> Received: waiting for review</h3>
          <p style={{ fontWeight: 600 }}>Save these two codes. You need them to check the status, change, extend or close your scheme. We cannot show the edit code again.</p>
          <div style={{ fontFamily: 'monospace', fontSize: '1.05rem', backgroundColor: '#F5F5F5', borderRadius: 10, padding: 12 }}>
            Provider ID: <b>{done.provider_id}</b><br />Edit code: <b>{done.edit_code}</b>
          </div>
          <button className="btn-pill btn-outline-pill" style={{ ...btn, marginTop: 10 }}
            onClick={() => navigator.clipboard?.writeText(`Provider ID: ${done.provider_id}\nEdit code: ${done.edit_code}`)}>
            <ClipboardCopy size={16} /> Copy both
          </button>
        </div>
      ) : (
        <form onSubmit={submit} className="card-soft" style={{ padding: 20, display: 'grid', gap: 14 }}>
          <h3 style={{ margin: 0 }}>Who is posting</h3>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))', gap: 12 }}>
            <label style={lbl}>Organisation / office *<input style={box} required value={f.organisation} onChange={set('organisation')} /></label>
            <label style={lbl}>Contact person<input style={box} value={f.contact_name} onChange={set('contact_name')} /></label>
            <label style={lbl}>Designation<input style={box} value={f.designation} onChange={set('designation')} /></label>
            <label style={lbl}>Office phone<input style={box} value={f.contact_phone} onChange={set('contact_phone')} /></label>
            <label style={lbl}>Office email<input style={box} type="email" value={f.contact_email} onChange={set('contact_email')} /></label>
          </div>
          <p style={{ margin: 0, fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 600 }}>A phone or email is needed so the reviewing officer can confirm the scheme with you. It is not shown to families.</p>

          <h3 style={{ margin: '8px 0 0 0' }}>The scheme</h3>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))', gap: 12 }}>
            <label style={lbl}>Scheme name *<input style={box} required value={f.name} onChange={set('name')} /></label>
            <label style={lbl}>Type
              <select style={box} value={f.provider} onChange={set('provider')}>{TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
            </label>
            <label style={lbl}>States (comma separated; empty = all India)<input style={box} value={f.states} onChange={set('states')} placeholder="West Bengal" /></label>
            <label style={lbl}>Districts (comma separated; empty = whole state)<input style={box} value={f.districts} onChange={set('districts')} placeholder="Paschim Medinipur, Hooghly" /></label>
            <label style={lbl}>Amount up to (Rs)<input style={box} type="number" min="0" value={f.amount_max} onChange={set('amount_max')} /></label>
            <label style={lbl}>Amount in words<input style={box} value={f.amount_text} onChange={set('amount_text')} placeholder="Rs 1,20,000 fully damaged house; Rs 6,500 partly" /></label>
            <label style={lbl}>Last date to apply<input style={box} type="date" value={f.deadline} onChange={set('deadline')} /></label>
            <label style={lbl}>Helpline<input style={box} value={f.helpline} onChange={set('helpline')} /></label>
            <label style={lbl}>Where to apply (web link)<input style={box} value={f.apply_url} onChange={set('apply_url')} placeholder="https://" /></label>
            <label style={lbl}>Official notice (web link)<input style={box} value={f.official_url} onChange={set('official_url')} placeholder="https://...gov.in/..." /></label>
          </div>
          <div style={lbl}>For which disasters<Checks items={DISASTERS.map((d) => [d, d[0].toUpperCase() + d.slice(1)])} value={disasters} onChange={setDisasters} /></div>
          <div style={lbl}>For which losses<Checks items={LOSSES} value={losses} onChange={setLosses} /></div>
          <label style={lbl}>Who qualifies *<textarea style={box} rows={3} required value={f.who_qualifies} onChange={set('who_qualifies')} placeholder="In plain words, e.g. families whose house was damaged in the October 2026 floods." /></label>
          <label style={lbl}>How to apply<textarea style={box} rows={2} value={f.how_to_apply} onChange={set('how_to_apply')} /></label>
          <div style={lbl}>Papers needed<Checks items={DOCS} value={docs} onChange={setDocs} /></div>
          <label style={{ ...lbl, cursor: 'pointer' }}>
            Official order / notice (PDF or photo, under 10 MB). Strongly recommended: it speeds up review.
            <span className="btn-pill btn-outline-pill" style={{ ...btn, display: 'inline-flex', gap: 8, alignItems: 'center', width: 'fit-content' }}>
              <Upload size={16} /> {file ? file.name : 'Choose file'}
            </span>
            <input type="file" accept="application/pdf,image/*" style={{ display: 'none' }} onChange={(e) => setFile(e.target.files?.[0] || null)} />
          </label>
          {err && <div style={{ color: '#C0392B', fontWeight: 700 }}>{err}</div>}
          <button type="submit" className="btn-pill btn-orange-pill" style={btn}
            disabled={busy || !f.organisation || !f.name || !f.who_qualifies || !(f.contact_phone || f.contact_email)}>
            {busy ? 'Sending…' : 'Send for review'}
          </button>
        </form>
      )}

      <div className="card-soft" style={{ padding: 20, marginTop: 24, display: 'grid', gap: 10 }}>
        <h3 style={{ margin: 0, display: 'flex', gap: 8, alignItems: 'center' }}><Search size={18} /> Already posted? Check, extend or close</h3>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <input style={{ ...box, flex: 1, minWidth: 160 }} placeholder="Provider ID (PRV-…)" value={pid} onChange={(e) => setPid(e.target.value)} />
          <input style={{ ...box, flex: 2, minWidth: 200 }} placeholder="Edit code" value={code} onChange={(e) => setCode(e.target.value)} />
          <button className="btn-pill btn-outline-pill" style={btn} disabled={!pid || !code} onClick={lookUp}>Check</button>
        </div>
        {manageMsg && <div style={{ fontWeight: 700 }}>{manageMsg}</div>}
        {mine && (
          <div style={{ fontWeight: 600, display: 'grid', gap: 8 }}>
            <div>
              {mine.organisation}: {mine.live ? (mine.live.status === 'closed' ? 'closed' : 'live (families can see it)') : mine.review_status === 'rejected' ? `not approved: ${mine.reason || ''}` : 'waiting for review'}
            </div>
            {mine.live && mine.live.status !== 'closed' && (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <label style={{ ...lbl, flexDirection: 'row' }}>New last date <input style={box} type="date" value={newDeadline} onChange={(e) => setNewDeadline(e.target.value)} /></label>
                <button className="btn-pill btn-outline-pill" style={btn} disabled={!newDeadline}
                  onClick={async () => { const r = await updateProviderScheme(pid.trim(), code.trim(), { deadline: newDeadline }); setManageMsg(r.status === 'pending_review' ? 'Sent for review.' : r.status); }}>
                  Extend (reviewed first)
                </button>
                <button className="btn-pill btn-orange-pill" style={btn}
                  onClick={async () => { if (window.confirm('Close this scheme now? Families will stop seeing it immediately.')) { await closeProviderScheme(pid.trim(), code.trim()); await lookUp(); } }}>
                  Close now
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default PostScheme;
