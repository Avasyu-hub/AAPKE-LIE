// src/components/SchemeReview.tsx
// Officer screen: relief schemes found by the daily search, posted by providers or reported by the
// community. Nothing reaches families until an officer approves it here. Every approval, rejection
// and closure is written to the tamper-proof log. (Officer-facing, in English.)
import React, { useEffect, useState } from 'react';
import {
  AlertTriangle, BadgeCheck, Check, ExternalLink, Globe, Pencil, Play, Plus, RefreshCw, Users, X, XCircle,
} from 'lucide-react';
import {
  approveScheme, closeLiveScheme, getLiveSchemes, getSchemeQueue, getSchemeSources, rejectScheme, runSchemeSearch,
  saveSchemeSource,
} from '../api/client';
import type { LiveScheme, SchemeCandidate, SchemeDraft, SchemeSource } from '../types/api';

type Tab = 'pending' | 'live' | 'sources';

const TRUST: Record<string, { label: string; bg: string; fg: string }> = {
  official: { label: 'Official source (.gov.in / .nic.in)', bg: '#E3F2E8', fg: '#1E6B3A' },
  provider: { label: 'Posted by provider', bg: '#E6EEFB', fg: '#0B4EA2' },
  unverified: { label: 'Needs checking (not a government site)', bg: '#FFF4E0', fg: '#8A5A00' },
  news: { label: 'News report: confirm with the official notice before approving', bg: '#EEF0FF', fg: '#33408A' },
  community: { label: 'Reported by community', bg: '#F3E8FB', fg: '#6B3FA0' },
};

const pill = (bg: string, fg: string): React.CSSProperties => ({
  display: 'inline-flex', alignItems: 'center', gap: 4, padding: '2px 9px', borderRadius: 999, fontSize: '0.76rem',
  fontWeight: 800, backgroundColor: bg, color: fg,
});
const btn: React.CSSProperties = { minHeight: 38, padding: '6px 14px', fontWeight: 800 };
const input: React.CSSProperties = { width: '100%', borderRadius: 8, border: '1.5px solid var(--border)', padding: '6px 8px', fontFamily: 'inherit', fontSize: '0.92rem' };

const rupees = (n?: number | null) => (n ? `Rs ${n.toLocaleString('en-IN')}` : '');
const list = (v?: string[]) => (v && v.length ? v.join(', ') : '');
const show = (v: unknown, key = '') =>
  Array.isArray(v) ? v.join(', ') || '(none)'
    : v === null || v === undefined || v === '' ? '(none)'
      : typeof v === 'number' && key.startsWith('amount') ? rupees(v) : String(v);

const EDITABLE: { key: keyof SchemeDraft; label: string; kind?: 'list' | 'number' | 'long' | 'date' }[] = [
  { key: 'name', label: 'Scheme name' },
  { key: 'run_by', label: 'Run by' },
  { key: 'amount_max', label: 'Amount up to (Rs)', kind: 'number' },
  { key: 'amount_text', label: 'Amount in words' },
  { key: 'states', label: 'States (comma separated, empty = all India)', kind: 'list' },
  { key: 'districts', label: 'Districts (comma separated, empty = whole state)', kind: 'list' },
  { key: 'deadline', label: 'Last date', kind: 'date' },
  { key: 'who_qualifies', label: 'Who qualifies', kind: 'long' },
  { key: 'how_to_apply', label: 'How to apply', kind: 'long' },
  { key: 'helpline', label: 'Helpline' },
  { key: 'apply_url', label: 'Apply / official link' },
];

const Candidate: React.FC<{ c: SchemeCandidate; onDone: () => void }> = ({ c, onDone }) => {
  const s = c.scheme;
  const [editing, setEditing] = useState(false);
  const [edits, setEdits] = useState<Record<string, unknown>>({});
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const t = TRUST[c.trust] || TRUST.unverified;

  const val = (k: keyof SchemeDraft) => (k in edits ? edits[k] : s[k]);
  const setVal = (k: keyof SchemeDraft, kind: string | undefined, raw: string) =>
    setEdits({ ...edits, [k]: kind === 'list' ? raw.split(',').map((x) => x.trim()).filter(Boolean) : kind === 'number' ? (raw ? Number(raw) : null) : raw || null });

  const act = async (f: () => Promise<unknown>) => {
    setBusy(true);
    setErr('');
    try {
      await f();
      onDone();
    } catch (e: any) {
      setErr(e?.message || 'Failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ border: c.flags.length ? '2px solid #C0392B' : '1.5px solid var(--border)', borderRadius: 14, padding: 16, backgroundColor: '#FFF', textAlign: 'left' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
        <strong style={{ fontSize: '1.02rem' }}>
          {c.kind === 'update' ? 'Change to: ' : ''}{s.name || '(no name)'}
        </strong>
        <strong style={{ color: 'var(--primary)' }}>{rupees(s.amount_max) || s.amount_text || ''}</strong>
      </div>
      <div style={{ fontSize: '0.82rem', fontWeight: 700, color: 'var(--text-muted)' }}>
        {s.run_by || ''}{c.organisation ? ` · posted by ${c.organisation}` : ''}
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, margin: '8px 0' }}>
        <span style={pill(t.bg, t.fg)}><BadgeCheck size={13} /> {t.label}</span>
        {c.reports > 1 && <span style={pill('#F3E8FB', '#6B3FA0')}><Users size={13} /> Reported {c.reports} times</span>}
        {c.sources.length > 1 && <span style={pill('#F1F3F5', 'var(--text-main)')}>Found on {c.sources.length} pages</span>}
        {c.kind === 'update' && <span style={pill('#FFF4E0', '#8A5A00')}>Updated</span>}
      </div>
      {c.flags.length > 0 && (
        <div style={{ backgroundColor: '#FDECEA', borderRadius: 10, padding: '8px 10px', margin: '6px 0', color: '#8B1E14', fontWeight: 700, fontSize: '0.86rem' }}>
          <AlertTriangle size={14} style={{ verticalAlign: '-2px' }} /> Scam warning signs: {c.flags.join('; ')}
        </div>
      )}
      {c.kind === 'update' && c.diff && (
        <table style={{ width: '100%', fontSize: '0.85rem', margin: '6px 0', borderCollapse: 'collapse' }}>
          <thead><tr><th style={{ textAlign: 'left' }}>What changed</th><th style={{ textAlign: 'left' }}>Now (families see)</th><th style={{ textAlign: 'left' }}>New</th></tr></thead>
          <tbody>
            {Object.entries(c.diff).map(([k, [o, n]]) => (
              <tr key={k}><td style={{ fontWeight: 700 }}>{k.replace(/_/g, ' ')}</td><td>{show(o, k)}</td><td style={{ fontWeight: 800 }}>{show(n, k)}</td></tr>
            ))}
          </tbody>
        </table>
      )}

      {editing ? (
        <div style={{ display: 'grid', gap: 8, margin: '8px 0' }}>
          {EDITABLE.map(({ key, label, kind }) => {
            const v = val(key);
            const text = Array.isArray(v) ? v.join(', ') : v === null || v === undefined ? '' : String(v);
            return (
              <label key={key} style={{ fontSize: '0.82rem', fontWeight: 700 }}>
                {label}
                {kind === 'long' ? (
                  <textarea rows={2} style={input} value={text} onChange={(e) => setVal(key, kind, e.target.value)} />
                ) : (
                  <input style={input} type={kind === 'number' ? 'number' : kind === 'date' ? 'date' : 'text'} value={text}
                    onChange={(e) => setVal(key, kind, e.target.value)} />
                )}
              </label>
            );
          })}
        </div>
      ) : c.kind === 'update' ? null : (
        <div style={{ fontSize: '0.88rem', fontWeight: 600, display: 'grid', gap: 4 }}>
          {s.summary?.en && <div>{s.summary.en}</div>}
          {s.who_qualifies && <div><b>Who:</b> {s.who_qualifies}</div>}
          {s.how_to_apply && <div><b>How to apply:</b> {s.how_to_apply}</div>}
          <div><b>Area:</b> {list(s.states) || 'All India'}{s.districts?.length ? ` · districts: ${list(s.districts)}` : ''}</div>
          <div><b>Disasters:</b> {list(s.disaster_types) || 'any'} · <b>Losses:</b> {list(s.loss_categories) || 'any'}</div>
          {s.documents?.length ? <div><b>Papers:</b> {list(s.documents)}</div> : null}
          {s.deadline && <div><b>Last date:</b> {s.deadline}</div>}
          {s.helpline && <div><b>Helpline:</b> {s.helpline}</div>}
        </div>
      )}

      {c.report && (
        <div style={{ backgroundColor: '#F8F5FC', borderRadius: 10, padding: '8px 10px', marginTop: 8, fontSize: '0.86rem' }}>
          <b>What the villager said</b> ({c.report.language}, {c.report.district || '?'}, {c.report.state || '?'}): {c.report.transcript || '(voice only)'}
          {c.report.photo && <> · <a href={c.report.photo} target="_blank" rel="noopener noreferrer">photo of the notice</a></>}
          <div style={{ color: '#6B3FA0', fontWeight: 700, marginTop: 4 }}>Approve only after confirming it with the block office or an official notice.</div>
        </div>
      )}
      {c.contact && (
        <div style={{ fontSize: '0.84rem', marginTop: 6 }}>
          <b>Contact:</b> {[c.contact.contact_name, c.contact.designation, c.contact.contact_phone, c.contact.contact_email].filter(Boolean).join(' · ')}
          {c.proof?.url && <> · <a href={c.proof.url} target="_blank" rel="noopener noreferrer">official order ({c.proof.name})</a></>}
        </div>
      )}
      <div style={{ fontSize: '0.8rem', marginTop: 8, display: 'grid', gap: 2 }}>
        {c.sources.filter((x) => x.url).slice(0, 5).map((x) => (
          <a key={x.url} href={x.url} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--text-muted)', fontWeight: 700 }}>
            <ExternalLink size={12} /> {x.title || x.url} {x.trusted ? '(official site)' : ''}
          </a>
        ))}
      </div>

      {rejecting ? (
        <div style={{ display: 'flex', gap: 8, marginTop: 10, flexWrap: 'wrap' }}>
          <input style={{ ...input, flex: 1, minWidth: 200 }} placeholder="Reason (e.g. expired, not a real scheme, scam)" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button className="btn-pill btn-orange-pill" style={btn} disabled={busy || !reason.trim()} onClick={() => act(() => rejectScheme(c.id, reason))}>Reject</button>
          <button className="btn-pill btn-outline-pill" style={btn} onClick={() => setRejecting(false)}>Cancel</button>
        </div>
      ) : (
        <div style={{ display: 'flex', gap: 8, marginTop: 10, flexWrap: 'wrap' }}>
          <button className="btn-pill btn-orange-pill" style={btn} disabled={busy}
            onClick={() => {
              if (c.flags.length && !window.confirm(`This has scam warning signs (${c.flags.join('; ')}). Approve anyway?`)) return;
              act(() => approveScheme(c.id, editing && Object.keys(edits).length ? edits : undefined));
            }}>
            <Check size={15} /> {editing ? 'Save and approve' : 'Approve'}
          </button>
          {!editing && <button className="btn-pill btn-outline-pill" style={btn} onClick={() => setEditing(true)}><Pencil size={15} /> Edit then approve</button>}
          <button className="btn-pill btn-outline-pill" style={btn} onClick={() => setRejecting(true)}><X size={15} /> Reject</button>
        </div>
      )}
      {err && <div style={{ color: '#C0392B', fontWeight: 700, marginTop: 6 }}>{err}</div>}
    </div>
  );
};

export const SchemeReview: React.FC = () => {
  const [tab, setTab] = useState<Tab>('pending');
  const [items, setItems] = useState<SchemeCandidate[] | null>(null);
  const [live, setLive] = useState<LiveScheme[] | null>(null);
  const [sources, setSources] = useState<{ sources: SchemeSource[]; run: Record<string, any>; running: boolean } | null>(null);
  const [newUrl, setNewUrl] = useState('');
  const [newName, setNewName] = useState('');
  const [msg, setMsg] = useState('');

  const load = () => {
    if (tab === 'pending') getSchemeQueue().then((r) => setItems(r.items)).catch(() => setItems([]));
    if (tab === 'live') getLiveSchemes().then((r) => setLive(r.items)).catch(() => setLive([]));
    if (tab === 'sources') getSchemeSources().then(setSources).catch(() => setSources(null));
  };
  useEffect(load, [tab]); // eslint-disable-line react-hooks/exhaustive-deps

  const tabBtn = (k: Tab, label: string) => (
    <button key={k} className={tab === k ? 'btn-pill btn-orange-pill' : 'btn-pill btn-outline-pill'} style={btn} onClick={() => setTab(k)}>{label}</button>
  );

  return (
    <div className="glass-card" style={{ padding: 22, marginTop: 20 }}>
      <h3 style={{ margin: '0 0 4px 0', fontSize: '1.15rem', display: 'flex', alignItems: 'center', gap: 8 }}>
        <Globe size={19} /> Relief schemes: review before families see them
      </h3>
      <p style={{ margin: '0 0 12px 0', fontSize: '0.85rem', color: 'var(--text-muted)', fontWeight: 600 }}>
        Found by the daily search, posted by providers, or reported by villagers. Approve only what you can confirm from the source. Every decision is logged.
      </p>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 14 }}>
        {tabBtn('pending', `Newly found${items ? ` (${items.length})` : ''}`)}
        {tabBtn('live', 'Approved (families see these)')}
        {tabBtn('sources', 'Sources and daily search')}
        <button className="btn-pill btn-outline-pill" style={btn} onClick={load} aria-label="Refresh"><RefreshCw size={15} /></button>
      </div>

      {tab === 'pending' && (
        <div style={{ display: 'grid', gap: 12 }}>
          {items === null ? 'Loading…' : items.length === 0 ? <div style={{ fontWeight: 700 }}>Nothing waiting for review.</div> :
            items.map((c) => <Candidate key={c.id} c={c} onDone={load} />)}
        </div>
      )}

      {tab === 'live' && (
        <div style={{ display: 'grid', gap: 10 }}>
          {live === null ? 'Loading…' : live.length === 0 ? <div style={{ fontWeight: 700 }}>No approved schemes yet (the hand-made list of 16 is always shown to families).</div> :
            live.map((s) => (
              <div key={s.code} style={{ border: '1.5px solid var(--border)', borderRadius: 12, padding: 12, backgroundColor: s.status === 'closed' ? '#F5F5F5' : '#FFF', textAlign: 'left' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <strong>{s.name}</strong>
                  <span style={pill(s.status === 'closed' ? '#EEE' : '#E3F2E8', s.status === 'closed' ? '#666' : '#1E6B3A')}>{s.status === 'closed' ? 'Closed' : 'Live'} · {s.badge}</span>
                </div>
                <div style={{ fontSize: '0.84rem', fontWeight: 600, color: 'var(--text-muted)' }}>
                  {s.run_by} · {list(s.states) || 'All India'}{s.districts?.length ? ` (${list(s.districts)})` : ''} · {rupees(s.amount_max) || s.amount_text || ''}
                  {s.deadline ? ` · until ${s.deadline}` : ''} · approved by {s.approved_by} · last checked {s.last_checked?.slice(0, 10)}
                </div>
                {s.status !== 'closed' && (
                  <button className="btn-pill btn-outline-pill" style={{ ...btn, marginTop: 8 }}
                    onClick={async () => { const r = window.prompt('Why close this scheme? (e.g. ended, funds used up)'); if (r) { await closeLiveScheme(s.code, r); load(); } }}>
                    <XCircle size={15} /> Close
                  </button>
                )}
              </div>
            ))}
        </div>
      )}

      {tab === 'sources' && (
        <div style={{ display: 'grid', gap: 10 }}>
          {sources?.run?.last_run && (
            <div style={{ fontSize: '0.86rem', fontWeight: 700 }}>
              Last search: {String(sources.run.last_run).slice(0, 16).replace('T', ' ')} UTC · pages read {sources.run.stats?.pages ?? 0} · changed {sources.run.stats?.changed ?? 0} · new for review {sources.run.stats?.queued ?? 0} · errors {sources.run.stats?.errors ?? 0}
              {sources.run.ai === false && <span style={{ color: '#C0392B' }}> · AI is off, so pages could not be read</span>}
            </div>
          )}
          {Array.isArray(sources?.run?.searches) && sources!.run.searches.length > 0 && (
            <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: '8px 10px', backgroundColor: '#FFF', fontSize: '0.84rem', textAlign: 'left' }}>
              <b>Google searches in the last run</b>
              {sources!.run.searches.map((q: any, i: number) => (
                <div key={i} style={{ color: q.ok || q.skipped ? 'var(--text-muted)' : '#8A5A00', fontWeight: 600, marginTop: 3 }}>
                  {q.skipped ? '–' : q.ok ? '✓' : '✗'} {String(q.query).slice(0, 90)}{String(q.query).length > 90 ? '…' : ''}: {q.ok
                    ? `${q.google_results} Google result(s), ${q.found} scheme(s)`
                    : q.skipped ? q.error : `did not work (${q.error || 'no answer'})`}
                </div>
              ))}
            </div>
          )}
          <div>
            <button className="btn-pill btn-orange-pill" style={btn} disabled={sources?.running}
              onClick={async () => { await runSchemeSearch(); setMsg('Search started. It takes a few minutes; refresh to see results.'); load(); }}>
              <Play size={15} /> {sources?.running ? 'Search running…' : 'Run the search now'}
            </button>
            {msg && <span style={{ marginLeft: 10, fontWeight: 700 }}>{msg}</span>}
          </div>
          {(sources?.sources || []).map((s) => (
            <div key={s.url} style={{ border: '1px solid var(--border)', borderRadius: 10, padding: '8px 10px', backgroundColor: '#FFF', textAlign: 'left', fontSize: '0.86rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                <b>{s.name}</b>
                <span style={pill(s.official ? '#E3F2E8' : '#FFF4E0', s.official ? '#1E6B3A' : '#8A5A00')}>{s.official ? 'Official site' : (s as any).kind === 'news' ? 'News site' : 'Not a government site'}</span>
              </div>
              <a href={s.url} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--text-muted)' }}>{s.url}</a>
              <div style={{ fontWeight: 600, color: s.status === 'error' ? '#C0392B' : 'var(--text-muted)' }}>
                {s.status === 'ok' ? `Read ${s.last_try?.slice(0, 10)}${s.changed_at ? ` · last change ${s.changed_at.slice(0, 10)}` : ''}${s.schemes_found != null ? ` · ${s.schemes_found} scheme(s) on this page` : ''}`
                  : s.status === 'error' ? `Could not read: ${s.error}` : 'Not read yet'}
              </div>
              {s.via_search && (
                <div style={{ fontWeight: 700, marginTop: 4, color: s.via_search.ok ? '#1E6B3A' : '#8A5A00' }}>
                  {s.via_search.ok
                    ? `Checked through Google search instead: ${s.via_search.google_results} result(s), ${s.via_search.found} scheme(s) found`
                    : `Google search route did not work: ${s.via_search.error || 'no answer'}`}
                </div>
              )}
              <button className="btn-pill btn-outline-pill" style={{ ...btn, minHeight: 32, marginTop: 6 }}
                onClick={async () => { await saveSchemeSource(s.url, s.name, true); load(); }}>Switch off</button>
            </div>
          ))}
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
            <input style={{ ...input, flex: 2, minWidth: 220 }} placeholder="https://... (a relief / notices page)" value={newUrl} onChange={(e) => setNewUrl(e.target.value)} />
            <input style={{ ...input, flex: 1, minWidth: 160 }} placeholder="Name" value={newName} onChange={(e) => setNewName(e.target.value)} />
            <button className="btn-pill btn-outline-pill" style={btn} disabled={!newUrl.startsWith('http')}
              onClick={async () => { await saveSchemeSource(newUrl, newName); setNewUrl(''); setNewName(''); load(); }}>
              <Plus size={15} /> Add source
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

export default SchemeReview;
