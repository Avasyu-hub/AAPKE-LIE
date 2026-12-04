// src/components/ReportRelief.tsx
// "Tell us about a relief": a family or volunteer reports relief they heard about (panchayat, block
// office, notice board, NGO camp) by voice, text or a photo of the notice. It goes to the officers'
// review queue and is shown to nobody until it is checked against an official source.
import React, { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Camera, CheckCircle2, Mic, Send, Square, X } from 'lucide-react';
import { reportRelief } from '../api/client';

interface Props {
  place?: { state?: string | null; district?: string | null };
  onClose?: () => void;
}

export const ReportRelief: React.FC<Props> = ({ place, onClose }) => {
  const { t, i18n } = useTranslation();
  const [text, setText] = useState('');
  const [audio, setAudio] = useState<Blob | null>(null);
  const [photo, setPhoto] = useState<File | null>(null);
  const [recording, setRecording] = useState(false);
  const [state, setState] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle');
  const rec = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);

  const startRec = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const r = new MediaRecorder(stream);
      chunks.current = [];
      r.ondataavailable = (e) => e.data.size && chunks.current.push(e.data);
      r.onstop = () => {
        setAudio(new Blob(chunks.current, { type: r.mimeType || 'audio/webm' }));
        stream.getTracks().forEach((tr) => tr.stop());
      };
      r.start();
      rec.current = r;
      setRecording(true);
    } catch {
      setState('error');
    }
  };
  const stopRec = () => {
    rec.current?.stop();
    setRecording(false);
  };

  const send = async () => {
    setState('sending');
    try {
      await reportRelief({ text, audio, photo, language: i18n.language, state: place?.state || '', district: place?.district || '' });
      setState('sent');
    } catch {
      setState('error');
    }
  };

  const btn: React.CSSProperties = { minHeight: '42px', padding: '8px 14px', fontWeight: 800 };

  if (state === 'sent') {
    return (
      <div className="card-soft" style={{ padding: 16, display: 'flex', gap: 10, alignItems: 'flex-start' }}>
        <CheckCircle2 size={20} color="#2A7B4C" style={{ flexShrink: 0, marginTop: 2 }} />
        <div style={{ flex: 1, fontWeight: 700 }}>{t('schemes.report_sent', 'Thank you. A person will check this before anyone is told about it.')}</div>
        {onClose && (
          <button type="button" onClick={onClose} aria-label={t('schemes.cancel', 'Close')} style={{ background: 'none', border: 0, cursor: 'pointer' }}>
            <X size={18} />
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="card-soft" style={{ padding: 16, textAlign: 'left' }}>
      <h4 style={{ margin: '0 0 4px 0', fontWeight: 800 }}>{t('schemes.report_title', 'Tell us about a relief')}</h4>
      <p style={{ margin: '0 0 10px 0', fontSize: '0.86rem', color: 'var(--text-muted)', fontWeight: 600 }}>
        {t('schemes.report_help', 'For example from the panchayat, block office, a notice board or an NGO camp. We check it before telling anyone.')}
      </p>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={3}
        placeholder={t('schemes.report_placeholder', 'What did you hear? Who gives it, how much, and for whom?')}
        style={{ width: '100%', borderRadius: 10, border: '1.5px solid var(--border)', padding: 10, fontSize: '1rem', fontFamily: 'inherit' }}
      />
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 10, alignItems: 'center' }}>
        {recording ? (
          <button type="button" className="btn-pill btn-orange-pill" style={btn} onClick={stopRec}>
            <Square size={15} /> {t('schemes.report_stop', 'Stop recording')}
          </button>
        ) : (
          <button type="button" className="btn-pill btn-outline-pill" style={btn} onClick={startRec}>
            <Mic size={15} /> {audio ? t('schemes.report_recorded', 'Voice recorded (record again)') : t('schemes.report_record', 'Speak instead')}
          </button>
        )}
        <label className="btn-pill btn-outline-pill" style={{ ...btn, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <Camera size={15} /> {photo ? photo.name.slice(0, 24) : t('schemes.report_photo', 'Add photo of the notice')}
          <input type="file" accept="image/*" capture="environment" style={{ display: 'none' }} onChange={(e) => setPhoto(e.target.files?.[0] || null)} />
        </label>
      </div>
      {state === 'error' && (
        <p style={{ color: '#C0392B', fontWeight: 700, margin: '8px 0 0 0' }}>{t('schemes.report_error', 'Could not send. Please try again.')}</p>
      )}
      <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
        <button type="button" className="btn-pill btn-orange-pill" style={btn}
          disabled={state === 'sending' || recording || (!text.trim() && !audio && !photo)} onClick={send}>
          <Send size={15} /> {state === 'sending' ? '…' : t('schemes.report_send', 'Send')}
        </button>
        {onClose && (
          <button type="button" className="btn-pill btn-outline-pill" style={btn} onClick={onClose}>
            {t('schemes.cancel', 'Close')}
          </button>
        )}
      </div>
    </div>
  );
};

export default ReportRelief;
