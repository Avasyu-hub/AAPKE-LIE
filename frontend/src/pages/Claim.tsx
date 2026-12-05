// src/pages/Claim.tsx
import React, { useState, useRef, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import {
  Volume2,
  Mic,
  Square,
  RefreshCw,
  Camera,
  CheckCircle2,
  AlertTriangle,
  FileText,
  Download,
  Share2,
  Copy,
  ChevronRight,
  ChevronLeft,
  Edit2,
  Sparkles,
  ShieldCheck,
  Check,
  Radio,
} from 'lucide-react';
import { speakText, stopSpeaking } from '../utils/tts';
import {
  createClaim,
  uploadAudio,
  retryAudio,
  uploadPhoto,
  reverifyPhoto,
  updateFields,
  submitClaim,
  getClaim,
  getClaimPdf,
  sendText,
  DEMO_MODE,
  errorText,
  draftDocument,
  saveTextFile,
  getSavedHouseholdId,
  getHousehold,
  linkHouseholdToClaim,
  skipQuestion,
  getDigiLockerStatus,
} from '../api/client';
import { ClaimOut, Household } from '../types/api';
import { getLocalizedSampleClaim } from '../mocks/sampleData';
import { VoiceWaveform } from '../components/VoiceWaveform';
import { SchemeList } from '../components/SchemeList';
import { InAppCamera, CapturedPhoto } from '../components/InAppCamera';
import { PhotoCaptureInfo } from '../components/PhotoCaptureInfo';
import { queueOfflineItem } from '../utils/indexedDB';

const LANGUAGES = [
  { code: 'bn', label: 'বাংলা', sub: 'Bengali', sample: 'বাংলা ভাষায় কথা বলুন' },
  { code: 'hi', label: 'हिंदी', sub: 'Hindi', sample: 'हिंदी में बात करें' },
  { code: 'en', label: 'English', sub: 'Indian English', sample: 'Speak in English' },
  { code: 'mr', label: 'मराठी', sub: 'Marathi', sample: 'मराठीत बोला' },
  { code: 'te', label: 'తెలుగు', sub: 'Telugu', sample: 'తెలుగులో మాట్లాడండి' },
  { code: 'ta', label: 'தமிழ்', sub: 'Tamil', sample: 'தமிழில் பேசுங்கள்' },
];

function emptyClaim(): ClaimOut {
  const now = new Date().toISOString();
  return {
    id: '',
    language: 'en',
    disaster_type: null,
    transcript: null,
    fields: {},
    missing_fields: [],
    follow_up_questions: [],
    relief: null,
    proof_suggestions: [],
    status: 'Draft',
    photos: [],
    recordings: [],
    history: [],
    consent_text_version: 'v1',
    consent_given_at: now,
    submitted_at: null,
    created_at: now,
    updated_at: now,
  };
}

export const Claim: React.FC = () => {
  const { i18n, t } = useTranslation();
  const navigate = useNavigate();
  const [step, setStep] = useState<number>(1);
  const [selectedLang, setSelectedLang] = useState<string>((i18n.language || 'bn').split('-')[0]);
  const [claim, setClaim] = useState<ClaimOut>(() => (DEMO_MODE ? getLocalizedSampleClaim(t) : emptyClaim()));
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Household pre-registration state
  const [savedHousehold, setSavedHousehold] = useState<Household | null>(null);
  const [dlLinked, setDlLinked] = useState(0); // documents the family allowed from DigiLocker
  const [useHousehold, setUseHousehold] = useState<boolean>(true);

  useEffect(() => {
    const loadHh = async () => {
      try {
        const hhId = getSavedHouseholdId();
        if (hhId) {
          const hh = await getHousehold(hhId);
          if (hh) {
            setSavedHousehold(hh);
            try {
              const dl = await getDigiLockerStatus(hh.id);
              setDlLinked(!!dl?.linked && !dl?.expired ? (dl.consented_docs || []).length : 0);
            } catch { /* DigiLocker status is extra information only */ }
          }
        }
      } catch (e) {
        console.warn('Could not load saved household in claim:', e);
      }
    };
    loadHh();
  }, []);

  // Update claim when language changes if still using sample
  useEffect(() => {
    if (DEMO_MODE && step === 1) setClaim(getLocalizedSampleClaim(t));
  }, [i18n.language, t]);

  // Live mode never shows sample data: an error is shown instead.
  const fail = (e: unknown, demoFallback?: () => void) => {
    if (DEMO_MODE && demoFallback) demoFallback();
    else setErrorMsg(errorText(e));
  };
  const show = (value: string | null | undefined, demoValue: string) =>
    value || (DEMO_MODE ? demoValue : t('claim.notGiven', 'Not given yet'));

  // Audio Recording State
  const [isRecording, setIsRecording] = useState<boolean>(false);
  const [recordingSeconds, setRecordingSeconds] = useState<number>(0);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const timerIntervalRef = useRef<any>(null);
  // Guided interview: questions are read aloud and, in hands-free mode, the app listens right
  // after and stops by itself when the person goes quiet.
  const [handsFree, setHandsFree] = useState<boolean>(() => {
    try {
      return localStorage.getItem('aapke_handsfree') !== '0';
    } catch {
      return true;
    }
  });
  const handsFreeRef = useRef(handsFree);
  handsFreeRef.current = handsFree;
  const recordingRef = useRef(false);
  const silenceRef = useRef<{ timer: any; ctx: AudioContext | null }>({ timer: null, ctx: null });
  const discardRef = useRef(false);
  const spokenKeyRef = useRef('');
  const [noSpeech, setNoSpeech] = useState(false);

  // Photo State
  const [photoUploading, setPhotoUploading] = useState<boolean>(false);
  const [cameraOpen, setCameraOpen] = useState<boolean>(false);

  // Field Edit State
  const [editingField, setEditingField] = useState<string | null>(null);
  const [editValue, setEditValue] = useState<string>('');

  // Follow-up answer state
  const [answeredQuestions, setAnsweredQuestions] = useState<Record<string, string>>({});

  // Copied state
  const [copied, setCopied] = useState<boolean>(false);

  // Step 1: Language selection speech
  const playLanguageName = (l: (typeof LANGUAGES)[0]) => {
    speakText(l.label, l.code);
  };

  const handleSelectLanguage = (code: string) => {
    setSelectedLang(code);
    i18n.changeLanguage(code);
  };

  const confirmLanguageAndStart = async () => {
    setLoading(true);
    setErrorMsg(null);
    i18n.changeLanguage(selectedLang);
    try {
      let created = await createClaim({
        language: selectedLang,
        disaster_type: 'flood',
        consent: true,
        consent_text_version: 'v1',
        household_id: (useHousehold && savedHousehold) ? savedHousehold.id : null,
      });
      if (useHousehold && savedHousehold) {
        try {
          created = { ...created, ...(await linkHouseholdToClaim(created.id, savedHousehold.id)) };
        } catch (linkErr) {
          setErrorMsg(
            `${t('claim.vaultLinkFailed', 'Your claim started, but your family vault could not be used')}: ${errorText(linkErr)}`
          );
        }
      }
      setClaim(created);
      setStep(2);
    } catch (e) {
      fail(e, () => {
        setClaim(getLocalizedSampleClaim(t));
        setStep(2);
      });
    } finally {
      setLoading(false);
    }
  };

  // Step 2: Speech instructions & Recording
  const listenAudioInstructions = () => {
    const text = `${t('claim.step2Title', 'Speak What You Lost')}. ${t(
      'claim.step2Subtitle',
      'Press the button below and speak in your language. Tell us about your house damage, lost crops, dead cattle, or washed-away identity papers.'
    )}`;
    speakText(text, i18n.language);
  };

  const stopSilenceWatch = () => {
    if (silenceRef.current.timer) clearInterval(silenceRef.current.timer);
    try {
      silenceRef.current.ctx?.close();
    } catch {
      // already closed
    }
    silenceRef.current = { timer: null, ctx: null };
  };

  /** Hands-free listening, tuned for real phones and real villages:
   *  - first 0.6 s: measures the background noise, so a noisy place does not count as "talking"
   *    and a soft voice still counts (the bar is set relative to that noise, not fixed);
   *  - "talking" needs about 0.3 s of voice, so a cough, a click or the end of the app's own question
   *    does not start the 'stopped talking' countdown;
   *  - stops 3 s after the person stops (people pause to think, elderly people more);
   *  - if nobody speaks within 12 s, nothing is sent; never more than 90 s. */
  const watchSilence = (stream: MediaStream) => {
    try {
      const Ctx: typeof AudioContext = (window as any).AudioContext || (window as any).webkitAudioContext;
      const ctx = new Ctx();
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 2048;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      const started = Date.now();
      const noise: number[] = [];
      let floor = 0.01;
      let voiceMs = 0;
      let heard = false;
      let quietSince = Date.now();
      const STEP = 100;
      const timer = setInterval(() => {
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
        const rms = Math.sqrt(sum / buf.length);
        const now = Date.now();
        if (now - started < 600) { // learn the background noise
          noise.push(rms);
          floor = Math.max(0.004, noise.reduce((a, b) => a + b, 0) / noise.length);
          return;
        }
        const loud = rms > Math.max(floor * 2.2, 0.012);
        if (loud) {
          voiceMs += STEP;
          if (voiceMs >= 300) heard = true;
          quietSince = now;
        } else {
          voiceMs = Math.max(0, voiceMs - STEP);
          if (!heard) floor = floor * 0.95 + rms * 0.05; // keep learning while waiting
        }
        if ((heard && now - quietSince > 3000) || now - started > 90000) {
          stopRecording();
        } else if (!heard && now - started > 12000) {
          discardRef.current = true;
          setNoSpeech(true);
          stopRecording();
        }
      }, STEP);
      silenceRef.current = { timer, ctx };
    } catch {
      // no audio analysis on this phone: the person taps STOP
    }
  };

  const startRecording = async (auto: boolean = false) => {
    if (recordingRef.current) return;
    recordingRef.current = true; // set before waiting for the microphone, so it never starts twice
    stopSpeaking();
    setErrorMsg(null);
    setNoSpeech(false);
    discardRef.current = false;
    audioChunksRef.current = [];
    try {
      // Clean, phone-call style audio: one channel, echo of the app's own voice removed,
      // background noise reduced and quiet voices raised.
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      const type = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']
        .find((m) => (window as any).MediaRecorder?.isTypeSupported?.(m));
      const mediaRecorder = type
        ? new MediaRecorder(stream, { mimeType: type, audioBitsPerSecond: 48000 })
        : new MediaRecorder(stream);
      mediaRecorderRef.current = mediaRecorder;
      if (auto) watchSilence(stream);

      mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          audioChunksRef.current.push(event.data);
        }
      };

      mediaRecorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        if (discardRef.current) return; // nobody spoke: send nothing
        // label the audio with the format this phone really recorded (iPhones record mp4, not webm)
        const audioBlob = new Blob(audioChunksRef.current, { type: (mediaRecorder.mimeType || 'audio/webm').split(';')[0] });
        await processAudioSubmission(audioBlob);
      };

      mediaRecorder.start(250);
      setIsRecording(true);
      setRecordingSeconds(0);

      timerIntervalRef.current = setInterval(() => {
        setRecordingSeconds((prev) => prev + 1);
      }, 1000);
    } catch {
      recordingRef.current = false;
      if (!DEMO_MODE) {
        setErrorMsg(t('claim.micUnavailable', 'Microphone not available. Allow microphone access, or type your answer below.'));
        return;
      }
      setIsRecording(true);
      setRecordingSeconds(0);
      timerIntervalRef.current = setInterval(() => {
        setRecordingSeconds((prev) => prev + 1);
      }, 1000);
    }
  };

  const stopRecording = () => {
    stopSilenceWatch();
    recordingRef.current = false;
    if (timerIntervalRef.current) {
      clearInterval(timerIntervalRef.current);
      timerIntervalRef.current = null;
    }
    setIsRecording(false);
    if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
      mediaRecorderRef.current.stop();
    } else if (DEMO_MODE) {
      setTimeout(() => {
        setClaim(getLocalizedSampleClaim(t));
      }, 600);
    }
  };

  const processAudioSubmission = async (audioBlob: Blob) => {
    setLoading(true);
    try {
      if (!navigator.onLine) {
        await queueOfflineItem({ type: 'audio', claimId: claim.id, blob: audioBlob });
        if (DEMO_MODE) setClaim(getLocalizedSampleClaim(t));
        else setErrorMsg(t('claim.savedOffline', 'No network. Your recording is saved on this phone and will be sent when the signal returns.'));
        return;
      }
      setErrorMsg(null);
      const updated = await uploadAudio(claim.id, audioBlob);
      setClaim(updated);
    } catch (e) {
      fail(e, () => setClaim(getLocalizedSampleClaim(t)));
    } finally {
      setLoading(false);
    }
  };

  const handleRetryAudio = async () => {
    setLoading(true);
    try {
      setErrorMsg(null);
      const updated = await retryAudio(claim.id);
      setClaim(updated);
    } catch (e) {
      fail(e, () => setClaim(getLocalizedSampleClaim(t)));
    } finally {
      setLoading(false);
    }
  };

  // Step 3: Question Handling
  const [typedAnswer, setTypedAnswer] = useState<string>('');

  const handleAnswerQuestion = async (field: string, answer: string) => {
    setAnsweredQuestions((prev) => ({ ...prev, [field]: answer }));
    if (DEMO_MODE || !answer.trim()) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      setClaim(await sendText(claim.id, answer.trim()));
      setTypedAnswer('');
    } catch (e) {
      fail(e);
    } finally {
      setLoading(false);
    }
  };

  const handleSpeakQuestion = (q: string) => {
    speakText(q, i18n.language);
  };

  // Step 4: Photo Capture & Upload. Photos come only from the in-app camera (no gallery), with
  // their GPS fix and time stamped on them and signed on this phone; the server checks the proof.
  const triggerCamera = () => setCameraOpen(true);

  const handlePhotoCaptured = async ({ file, capture }: CapturedPhoto) => {
    setCameraOpen(false);
    setPhotoUploading(true);
    setErrorMsg(null);
    try {
      const updated = await uploadPhoto(claim.id, file, capture);
      setClaim(updated);
    } catch (e) {
      setErrorMsg(errorText(e));
    } finally {
      setPhotoUploading(false);
    }
  };

  const handleReverify = async (photoId: number) => {
    try {
      const updated = await reverifyPhoto(claim.id, photoId);
      setClaim(updated);
    } catch (e) {
      fail(e);
    }
  };

  // Step 5: Save Field Edits & Final Submit
  const saveFieldEdit = async (fieldName: string) => {
    if (!editValue) return;
    try {
      const updated = await updateFields(claim.id, { [fieldName]: editValue });
      setClaim(updated);
      setErrorMsg(null);
    } catch (e) {
      if (!DEMO_MODE) {
        setErrorMsg(errorText(e));
        return;
      }
      setClaim({
        ...claim,
        fields: {
          ...claim.fields,
          [fieldName]: editValue,
        },
      });
    } finally {
      setEditingField(null);
      setEditValue('');
    }
  };

  const submittingRef = useRef(false);
  const handleFinalSubmit = async () => {
    if (submittingRef.current) return; // repeated taps while it is sending
    submittingRef.current = true;
    setLoading(true);
    try {
      setErrorMsg(null);
      const updated = await submitClaim(claim.id);
      setClaim(updated);
      setStep(6);
    } catch (e) {
      fail(e, () => setStep(6));
    } finally {
      submittingRef.current = false;
      setLoading(false);
    }
  };

  const handleDownloadPdf = async () => {
    try {
      await getClaimPdf(claim.id);
    } catch (e) {
      fail(e, () => window.open('/sample-claim.pdf', '_blank'));
    }
  };

  // Review-screen answers that go straight to the claim (and recalculate relief).
  const saveFields = async (fields: Record<string, any>) => {
    try {
      setErrorMsg(null);
      setClaim(await updateFields(claim.id, fields));
    } catch (e) {
      fail(e);
    }
  };
  const toggleVulnerability = (code: string) => {
    const now = new Set(claim.fields.vulnerability || []);
    if (now.has(code)) now.delete(code);
    else now.add(code);
    saveFields({ vulnerability: Array.from(now) });
  };
  const setCropInsured = (value: boolean) => saveFields({ crop_insured: value });
  const setHillyArea = (value: boolean) => saveFields({ is_hilly: value });

  const [draftBusy, setDraftBusy] = useState<string | null>(null);
  const handleDownloadDraft = async (docType: string) => {
    if (DEMO_MODE) return handleDownloadPdf();
    setDraftBusy(docType);
    setErrorMsg(null);
    try {
      const d = await draftDocument(claim.id, docType);
      saveTextFile(d.text, `${docType}-${claim.id}.txt`);
    } catch (e) {
      setErrorMsg(errorText(e));
    } finally {
      setDraftBusy(null);
    }
  };
  const hasCropLoss = (claim.fields.losses || []).some((l) => l.category === 'crop');

  const copyClaimId = () => {
    navigator.clipboard.writeText(claim.id);
    setCopied(true);
    setTimeout(() => setCopied(false), 3000);
  };

  const handleShareWhatsApp = () => {
    const text = encodeURIComponent(
      `Aapke Liye relief claim ${claim.id} has been submitted. Track it here: ${window.location.origin}/track?id=${claim.id}`
    );
    window.open(`https://api.whatsapp.com/send?text=${text}`, '_blank');
  };

  // The AI's reply to the last voice note or typed answer: what it understood and what it
  // asks next. Shown right under the transcript so the person sees an answer immediately.
  const understood = [
    claim.fields.name,
    claim.fields.village,
    claim.fields.district,
    claim.fields.state,
    claim.fields.disaster_type,
    claim.fields.date_of_incident,
    claim.fields.phone,
  ].filter(Boolean) as string[];
  const iv = claim.interview;
  const nextQuestion = (iv && !iv.done ? iv.question : null) || claim.follow_up_questions[0]?.question;

  const handleSkip = async () => {
    stopSpeaking();
    setLoading(true);
    setErrorMsg(null);
    try {
      setClaim(await skipQuestion(claim.id));
    } catch (e) {
      fail(e);
    } finally {
      setLoading(false);
    }
  };

  // Ask each new question aloud once; in hands-free mode, listen as soon as it has been read.
  const askKey = !iv || DEMO_MODE ? '' : iv.done ? `${claim.id}|done` : iv.current ? `${claim.id}|${iv.current}|${iv.asked?.[iv.current] || 0}` : '';
  useEffect(() => {
    if (step !== 2 || loading || !askKey || spokenKeyRef.current === askKey || !iv) return;
    spokenKeyRef.current = askKey;
    if (iv.done) {
      if (iv.done_message) speakText(iv.done_message, i18n.language);
      return;
    }
    if (!iv.question) return;
    const listen = () => {
      // short gap after the question, so the end of the app's own voice is not recorded
      setTimeout(() => {
        if (handsFreeRef.current && !recordingRef.current) void startRecording(true);
      }, 450);
    };
    // listen after the question is read, and also if this phone cannot read it aloud
    speakText(iv.question, i18n.language, listen, listen);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askKey, step, loading]);

  useEffect(() => () => {
    stopSilenceWatch();
    stopSpeaking();
  }, []);
  // Only say "everything is filled" when the server really checked it. Words saved on the
  // phone with no internet have not been understood yet, so nothing is filled.
  const allFilled = !!iv?.done || ((claim.missing_fields || []).length === 0 && !!claim.fields?.name && !String(claim.id || '').startsWith('offline-'));

  // When the internet comes back, the offline banner sends everything saved on the phone.
  // Then load the claim again so this page shows what the server understood.
  useEffect(() => {
    const onSynced = async (e: Event) => {
      const ids: Record<string, string> = (e as CustomEvent).detail || {};
      if (!claim.id || DEMO_MODE) return;
      const id = ids[claim.id] || claim.id;
      if (id.startsWith('offline-')) return;
      try {
        setClaim(await getClaim(id));
      } catch (err) {
        console.warn('Could not reload the claim after syncing', err);
      }
    };
    window.addEventListener('aapke:synced', onSynced);
    return () => window.removeEventListener('aapke:synced', onSynced);
  }, [claim.id]);
  const aiReply =
    DEMO_MODE || (!loading && !claim.transcript) ? null : (
      <div
        aria-live="polite"
        style={{
          marginTop: '16px',
          textAlign: 'left',
          backgroundColor: '#FFFFFF',
          padding: '18px 20px',
          borderRadius: '14px',
          border: '1.5px solid var(--primary)',
        }}
      >
        {loading ? (
          <strong>{t('claim.thinking', 'Understanding what you said…')}</strong>
        ) : (
          <>
            {understood.length > 0 && (
              <p style={{ margin: '0 0 8px 0', fontWeight: 700, color: 'var(--text)' }}>
                {t('claim.understood', 'Understood:')} {understood.join(' · ')}
                {claim.relief?.total
                  ? ` · ${t('claim.sdrfShort', 'SDRF relief')} ₹${claim.relief.total.toLocaleString('en-IN')}`
                  : ''}
                {claim.relief?.claimed_total
                  ? ` · ${t('claim.youReported', 'you reported')} ₹${claim.relief.claimed_total.toLocaleString('en-IN')}`
                  : ''}
              </p>
            )}
            {iv && iv.progress?.length > 0 && (
              <div style={{ marginBottom: 10 }}>
                <div style={{ fontSize: '0.85rem', fontWeight: 800, color: 'var(--text-muted)', marginBottom: 6 }}>
                  {t('interview.progress', {
                    done: iv.progress.filter((p) => p.status !== 'todo').length, total: iv.progress.length,
                    defaultValue: `${iv.progress.filter((p) => p.status !== 'todo').length} of ${iv.progress.length} answered`,
                  })}
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {iv.progress.map((p) => (
                    <span key={p.topic} style={{
                      padding: '3px 10px', borderRadius: 999, fontSize: '0.8rem', fontWeight: 800,
                      backgroundColor: p.status === 'done' ? '#E3F2E8' : p.status === 'skipped' ? '#F1F3F5' : p.topic === iv.current ? '#FFE8DE' : '#FFFFFF',
                      color: p.status === 'done' ? '#1E6B3A' : p.status === 'skipped' ? 'var(--text-muted)' : 'var(--text)',
                      border: p.topic === iv.current ? '2px solid var(--accent)' : '1px solid var(--border)',
                    }}>
                      {p.status === 'done' ? '✓ ' : p.status === 'skipped' ? '– ' : ''}{t(`interview.topics.${p.topic}`, p.topic)}
                    </span>
                  ))}
                </div>
              </div>
            )}
            {nextQuestion ? (
              <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                <span style={{ fontSize: '1.1rem', fontWeight: 800, color: 'var(--primary)' }}>{nextQuestion}</span>
                <button
                  onClick={() => handleSpeakQuestion(nextQuestion)}
                  className="btn-outline-pill"
                  style={{ padding: '6px 14px', minHeight: '40px', fontWeight: 700 }}
                >
                  <Volume2 size={16} /> {t('common.listen', 'Listen')}
                </button>
                {iv && !iv.done && (
                  <button onClick={handleSkip} disabled={loading} className="btn-outline-pill" style={{ padding: '6px 14px', minHeight: '40px', fontWeight: 700 }}>
                    {t('interview.skip', "Skip / I don't know")}
                  </button>
                )}
              </div>
            ) : allFilled ? (
              <span style={{ fontWeight: 800, color: 'var(--leaf)' }}>
                {t('claim.allFilled', 'Everything needed is filled. You can add photos now.')}
              </span>
            ) : (
              <span style={{ fontWeight: 800, color: 'var(--accent)' }}>
                {t('claim.waitingForInternet', 'Saved on your phone. We will read what you said as soon as the internet is back.')}
              </span>
            )}
            {isRecording && iv && !iv.done && (
              <p style={{ margin: '8px 0 0 0', fontWeight: 800, color: 'var(--accent)' }}>{t('interview.listening', 'Listening… speak now')}</p>
            )}
            {(claim as any).ai_unavailable && !isRecording && !loading && (
              <p role="alert" style={{ margin: '8px 0 0 0', fontWeight: 700, color: '#8A5A00', backgroundColor: '#FFF6DD', border: '1px solid #E8C36A', borderRadius: 8, padding: '8px 10px' }}>
                {t('interview.aiDown', 'Our voice assistant is not reachable right now, so we could not understand that recording. Please type your answer below, or try speaking again in a few minutes.')}
              </p>
            )}
            {noSpeech && !isRecording && (
              <p style={{ margin: '8px 0 0 0', fontWeight: 700, color: 'var(--accent)' }}>
                {t('interview.noSpeech', "I didn't hear anything. Tap the microphone to answer.")}
              </p>
            )}
            <p style={{ margin: '8px 0 0 0', fontSize: '0.9rem', color: 'var(--text-muted)', fontWeight: 600 }}>
              {t('claim.answerHint', 'Answer by speaking again, or type below.')}
            </p>
            {iv && !iv.done && (
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, marginTop: 8, fontWeight: 700, fontSize: '0.9rem', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={handsFree}
                  onChange={(e) => {
                    setHandsFree(e.target.checked);
                    try {
                      localStorage.setItem('aapke_handsfree', e.target.checked ? '1' : '0');
                    } catch {
                      // private mode
                    }
                  }}
                />
                {t('interview.handsFree', 'Ask and listen automatically (hands-free)')}
              </label>
            )}
          </>
        )}
      </div>
    );

  // Typed answers go through the same claim AI as voice (live mode only).
  const typeBox = DEMO_MODE ? null : (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        handleAnswerQuestion(claim.missing_fields[0] || 'text', typedAnswer);
      }}
      style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', marginTop: '20px' }}
    >
      <input
        value={typedAnswer}
        onChange={(e) => setTypedAnswer(e.target.value)}
        placeholder={t('claim.typeAnswer', 'Or type here, in your language…')}
        aria-label={t('claim.typeAnswer', 'Or type here, in your language…')}
        maxLength={2000}
        style={{
          flex: '1 1 240px',
          minHeight: '48px',
          padding: '10px 16px',
          borderRadius: '14px',
          border: '1.5px solid var(--border)',
          fontSize: '1rem',
        }}
      />
      <button
        type="submit"
        disabled={loading || !typedAnswer.trim()}
        className="btn-pill btn-outline-pill"
        style={{ minHeight: '48px', padding: '12px 22px', fontWeight: 800 }}
      >
        {loading ? t('common.loading', 'Sending…') : t('claim.send', 'Send')}
      </button>
    </form>
  );

  const selectedLangObj = LANGUAGES.find((l) => l.code === selectedLang) || LANGUAGES[0];

  return (
    <div
      style={{
        maxWidth: '920px',
        margin: '20px auto 60px auto',
        padding: '0 clamp(12px, 3.5vw, 24px)',
      }}
    >
      {/* Progress Bar "Step x of 6" */}
      <div
        style={{
          marginBottom: '20px',
          backgroundColor: '#FFFFFF',
          borderRadius: '16px',
          border: '1.5px solid var(--border)',
          padding: '14px 20px',
          boxShadow: '0 2px 10px rgba(26, 75, 117, 0.04)',
        }}
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginBottom: '10px',
          }}
        >
          <span style={{ fontWeight: 700, color: 'var(--text)', fontSize: '1.1rem' }}>
            <span
              style={{
                backgroundColor: 'var(--accent)',
                color: '#FFFFFF',
                padding: '4px 12px',
                borderRadius: '999px',
                fontSize: '0.82rem',
                marginRight: '10px',
                fontWeight: 700,
              }}
            >
              {t('howItWorks.stepOf', { num: step, defaultValue: `Step ${step} of 6` })}
            </span>
            {step === 1 && t('claim.step1Name', 'Select Language')}
            {step === 2 && t('claim.step2Name', 'Speak Your Losses')}
            {step === 3 && t('claim.step3Name', 'Answer Questions')}
            {step === 4 && t('claim.step4Name', 'Damage Photos')}
            {step === 5 && t('claim.step5Name', 'Review & Schemes')}
            {step === 6 && t('claim.step6Name', 'Submitted & Documents')}
          </span>
          <span style={{ fontSize: '0.88rem', color: 'var(--leaf)', fontWeight: 700 }}>
            {Math.round((step / 6) * 100)}% {t('howItWorks.complete', 'Complete! ✓')}
          </span>
        </div>

        {/* Progress bar visual */}
        <div
          style={{
            height: '8px',
            backgroundColor: 'var(--bg-alt)',
            borderRadius: '999px',
            overflow: 'hidden',
          }}
        >
          <div
            style={{
              height: '100%',
              width: `${(step / 6) * 100}%`,
              backgroundColor: 'var(--accent)',
              transition: 'width 0.3s ease',
              borderRadius: '999px',
            }}
          />
        </div>
      </div>

      {errorMsg && (
        <div
          role="alert"
          style={{
            backgroundColor: '#FDEAE8',
            color: 'var(--accent)',
            border: '1px solid #F5C2BE',
            padding: '14px 20px',
            borderRadius: '14px',
            marginBottom: '24px',
            display: 'flex',
            alignItems: 'center',
            gap: '10px',
          }}
        >
          <AlertTriangle size={20} />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* ================= STEP 1: LANGUAGE ================= */}
      {step === 1 && (
        <div className="card-soft" style={{ textAlign: 'center', padding: 'clamp(24px, 4vw, 40px) clamp(16px, 3vw, 28px)' }}>
          <h2 style={{ fontSize: 'clamp(1.7rem, 2.8vw, 2.2rem)', marginBottom: '6px', color: 'var(--text)', fontWeight: 800 }}>
            {t('claim.step1Title', 'Choose Your Language')}
          </h2>
          <p style={{ color: 'var(--text-muted)', marginBottom: '22px', fontSize: 'clamp(0.96rem, 1.1vw, 1.05rem)', fontWeight: 600 }}>
            {t(
              'claim.step1Subtitle',
              'Tap a language to listen. You will be able to speak freely in your mother tongue without typing.'
            )}
          </p>

          <div
            className="claim-lang-grid"
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
              gap: '12px',
              marginBottom: '24px',
            }}
          >
            {LANGUAGES.map((lang) => {
              const isSelected = selectedLang === lang.code;
              return (
                <div
                  key={lang.code}
                  onClick={() => handleSelectLanguage(lang.code)}
                  style={{
                    backgroundColor: isSelected ? 'rgba(26, 75, 117, 0.08)' : '#FFFFFF',
                    border: isSelected ? '2.5px solid var(--primary)' : '1.5px solid var(--border)',
                    borderRadius: '14px',
                    padding: '14px 16px',
                    cursor: 'pointer',
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: '4px',
                    minHeight: '84px',
                    transition: 'all 0.15s ease',
                  }}
                >
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      width: '100%',
                    }}
                  >
                    <span
                      style={{
                        fontSize: '1.45rem',
                        fontWeight: 800,
                        color: isSelected ? 'var(--primary)' : 'var(--text)',
                      }}
                    >
                      {lang.label}
                    </span>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        playLanguageName(lang);
                      }}
                      className="btn-outline-pill"
                      style={{
                        padding: '6px 10px',
                        minHeight: '40px',
                        minWidth: '40px',
                        cursor: 'pointer',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                      }}
                      aria-label={`${t('claim.btnPlayAudio', 'Listen')} ${lang.sub}`}
                    >
                      <Volume2 size={18} style={{ color: 'var(--accent)' }} />
                    </button>
                  </div>
                  <div style={{ fontSize: '0.88rem', color: 'var(--leaf)', fontWeight: 800 }}>
                    {lang.sub}
                  </div>
                  <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)', fontStyle: 'italic', fontWeight: 600 }}>
                    "{lang.sample}"
                  </div>
                </div>
              );
            })}
          </div>

          {savedHousehold && (
            <div
              style={{
                backgroundColor: '#F0FDF4',
                border: '1.5px solid var(--primary)',
                borderRadius: '12px',
                padding: '16px',
                marginBottom: '20px',
                textAlign: 'left',
                maxWidth: '640px',
                marginInline: 'auto',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <ShieldCheck size={20} style={{ color: 'var(--primary)' }} />
                  <span style={{ fontWeight: 800, color: 'var(--primary)', fontSize: '0.98rem' }}>
                    {t('claim.savedHouseholdFound', 'Pre-registered Household Available')}
                  </span>
                </div>
                <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontWeight: 700, fontSize: '0.9rem' }}>
                  <input
                    type="checkbox"
                    checked={useHousehold}
                    onChange={(e) => setUseHousehold(e.target.checked)}
                    style={{ width: '18px', height: '18px', accentColor: 'var(--primary)' }}
                  />
                  <span>{t('claim.useMyHousehold', 'Use my household records')}</span>
                </label>
              </div>
              <p style={{ margin: '6px 0 0 0', fontSize: '0.85rem', color: 'var(--muted)' }}>
                {savedHousehold.head_name} · {savedHousehold.village}, {savedHousehold.district} ({t('claim.papersInVault', { count: savedHousehold.documents?.length || 0, defaultValue: '{{count}} papers in vault' })}{dlLinked > 0 ? ` · ${t('claim.dlLinked', { count: dlLinked, defaultValue: 'DigiLocker connected: {{count}} documents' })}` : ''})
              </p>
            </div>
          )}

          <button
            onClick={confirmLanguageAndStart}
            disabled={loading}
            className="btn-pill btn-orange-pill"
            style={{ width: '100%', maxWidth: '420px', minHeight: '48px', fontSize: '1.08rem', fontWeight: 800 }}
          >
            <span>
              {t('claim.btnConfirmLanguage', {
                lang: selectedLangObj.label,
                defaultValue: `Start In ${selectedLangObj.label} →`,
              })}
            </span>
            <ChevronRight size={20} />
          </button>
        </div>
      )}

      {/* ================= STEP 2: SPEAK ================= */}
      {step === 2 && (
        <div className="card-soft" style={{ textAlign: 'center', padding: 'clamp(24px, 4vw, 40px) clamp(16px, 3vw, 28px)' }}>
          <h2 style={{ fontSize: 'clamp(1.7rem, 2.8vw, 2.2rem)', marginBottom: '8px', color: 'var(--text)', fontWeight: 800 }}>
            {t('claim.step2Title', 'Speak What You Lost')}
          </h2>
          <p style={{ color: 'var(--text-muted)', maxWidth: '620px', margin: '0 auto 20px auto', fontSize: 'clamp(0.96rem, 1.1vw, 1.05rem)', fontWeight: 600 }}>
            {t(
              'claim.step2Subtitle',
              'Press the button below and speak in your language. Tell us about your house damage, lost crops, dead cattle, or washed-away identity papers.'
            )}
          </p>

          <button
            onClick={listenAudioInstructions}
            className="btn-outline-pill"
            style={{
              padding: '10px 22px',
              minHeight: '48px',
              fontSize: '0.96rem',
              fontWeight: 800,
              marginBottom: '24px',
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '8px',
            }}
          >
            <Volume2 size={18} style={{ color: 'var(--accent)' }} />
            <span>{t('claim.listenInstructions', 'Listen to spoken instructions')}</span>
          </button>

          {/* Huge Round ORANGE Record Button */}
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '16px',
            }}
          >
            <button
              onClick={isRecording ? stopRecording : () => startRecording(false)}
              aria-label={
                isRecording
                  ? t('claim.tapToStop', 'Tap to Stop Recording')
                  : t('claim.tapToRecord', 'Tap to Speak (Voice Claim)')
              }
              style={{
                width: '128px',
                height: '128px',
                borderRadius: '50%',
                backgroundColor: 'var(--accent)',
                color: '#FFFFFF',
                border: isRecording ? '8px solid rgba(244, 96, 54, 0.4)' : '8px solid rgba(244, 96, 54, 0.2)',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                cursor: 'pointer',
                boxShadow: '0 8px 30px rgba(244, 96, 54, 0.38)',
                transition: 'all 0.2s cubic-bezier(0.16, 1, 0.3, 1)',
              }}
            >
              {isRecording ? <Square size={42} /> : <Mic size={46} />}
              <span style={{ fontSize: '0.85rem', fontWeight: 800, marginTop: '6px', letterSpacing: '0.5px' }}>
                {isRecording ? t('claim.tapToStop', 'STOP') : t('claim.tapToRecord', 'TAP TO SPEAK')}
              </span>
            </button>

            {/* Live Timer */}
            {isRecording && (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  color: 'var(--accent)',
                  fontWeight: 800,
                  fontSize: '1.25rem',
                }}
              >
                <div
                  style={{
                    width: '12px',
                    height: '12px',
                    borderRadius: '50%',
                    backgroundColor: 'var(--accent)',
                  }}
                />
                <span>
                  {t('claim.recordingActive', 'Recording')}:{' '}
                  {Math.floor(recordingSeconds / 60)
                    .toString()
                    .padStart(2, '0')}
                  :{(recordingSeconds % 60).toString().padStart(2, '0')}
                </span>
              </div>
            )}

            <VoiceWaveform isRecording={isRecording} />
          </div>

          {/* Transcript / Result */}
          {claim.transcript && (
            <div
              style={{
                marginTop: '24px',
                textAlign: 'left',
                backgroundColor: 'var(--bg)',
                padding: '18px 20px',
                borderRadius: '14px',
                border: '1.5px solid var(--border)',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
                <Sparkles size={18} style={{ color: 'var(--accent)' }} />
                <strong style={{ color: 'var(--text)', fontSize: '1rem', fontWeight: 800 }}>
                  {t('claim.transcriptHeader', 'What we heard:')}
                </strong>
              </div>
              <p style={{ margin: 0, fontStyle: 'italic', color: 'var(--text-muted)', fontSize: '0.98rem', fontWeight: 600 }}>
                "{claim.transcript}"
              </p>
            </div>
          )}

          {aiReply}

          {typeBox}

          <div
            className="claim-nav-buttons"
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              gap: '14px',
              marginTop: '32px',
            }}
          >
            <button
              onClick={() => setStep(1)}
              className="btn-pill btn-outline-pill"
              style={{ minHeight: '48px', padding: '12px 24px', fontSize: '1rem', fontWeight: 800 }}
            >
              <ChevronLeft size={18} />
              <span>{t('claim.back', 'Back')}</span>
            </button>

            <div className="claim-nav-right" style={{ display: 'flex', gap: '12px' }}>
              <button
                onClick={
                  DEMO_MODE || claim.recordings.some((r) => r.status === 'pending') ? handleRetryAudio : () => startRecording(false)
                }
                title={t('claim.reRecord', 'Record Again')}
                className="btn-pill btn-outline-pill"
                style={{ minHeight: '48px', padding: '12px 20px', fontSize: '0.98rem', fontWeight: 800 }}
              >
                <RefreshCw size={16} />
                <span>{t('claim.reRecord', 'Record Again')}</span>
              </button>

              <button
                onClick={() => setStep(3)}
                className="btn-pill btn-orange-pill"
                style={{ minHeight: '48px', padding: '12px 24px', fontSize: '1rem', fontWeight: 800 }}
              >
                <span>{t('claim.nextQuestions', 'Next: Answer Question')}</span>
                <ChevronRight size={18} />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ================= STEP 3: FOLLOW-UP QUESTIONS ================= */}
      {step === 3 && (
        <div className="card-soft" style={{ padding: 'clamp(24px, 4vw, 40px) clamp(16px, 3vw, 32px)' }}>
          <h2 style={{ fontSize: 'clamp(1.7rem, 2.8vw, 2.2rem)', marginBottom: '8px', color: 'var(--text)', fontWeight: 800 }}>
            {t('claim.step3Title', 'Just One Clarification')}
          </h2>
          <p style={{ color: 'var(--text-muted)', marginBottom: '24px', fontSize: 'clamp(0.96rem, 1.1vw, 1.05rem)', fontWeight: 600 }}>
            {t(
              'claim.step3Subtitle',
              'We have noted all your losses. To send money straight to your bank, please answer this quick question:'
            )}
          </p>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '16px', marginBottom: '28px' }}>
            {claim.follow_up_questions.map((q, idx) => (
              <div
                key={idx}
                style={{
                  padding: '20px',
                  backgroundColor: '#FFFFFF',
                  borderRadius: '16px',
                  border: '1.5px solid var(--border)',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '12px', marginBottom: '14px' }}>
                  <span style={{ fontSize: '1.15rem', fontWeight: 800, color: 'var(--text)' }}>
                    {q.question}
                  </span>
                  <button
                    onClick={() => handleSpeakQuestion(q.question)}
                    className="btn-outline-pill"
                    style={{ padding: '8px 16px', minHeight: '44px', fontSize: '0.92rem', fontWeight: 700 }}
                    aria-label={t('common.listen', 'Listen')}
                  >
                    <Volume2 size={16} style={{ color: 'var(--accent)' }} />
                    <span>{t('common.listen', 'Listen')}</span>
                  </button>
                </div>

                {/* Suggested answers pills */}
                {q.suggested_answers && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px' }}>
                    {q.suggested_answers.map((ans, aIdx) => {
                      const isChosen = answeredQuestions[q.field] === ans;
                      return (
                        <button
                          key={aIdx}
                          onClick={() => handleAnswerQuestion(q.field, ans)}
                          style={{
                            padding: '12px 22px',
                            minHeight: '48px',
                            borderRadius: '999px',
                            border: isChosen ? '2.5px solid var(--primary)' : '1.5px solid var(--border)',
                            backgroundColor: isChosen ? 'rgba(26, 75, 117, 0.1)' : 'var(--bg-alt)',
                            color: isChosen ? 'var(--primary)' : 'var(--text)',
                            fontWeight: isChosen ? 800 : 700,
                            cursor: 'pointer',
                            display: 'flex',
                            alignItems: 'center',
                            gap: '8px',
                            fontSize: '1rem',
                          }}
                        >
                          {isChosen && <Check size={18} />}
                          <span>{ans}</span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            ))}
            {!DEMO_MODE && claim.follow_up_questions.length === 0 && (
              <p style={{ fontWeight: 700, color: 'var(--leaf)' }}>
                {t('claim.nothingMissing', 'Nothing more is needed. You can add photos now.')}
              </p>
            )}
            {typeBox}
          </div>

          <div className="claim-nav-buttons" style={{ display: 'flex', justifyContent: 'space-between', gap: '14px' }}>
            <button onClick={() => setStep(2)} className="btn-pill btn-outline-pill" style={{ minHeight: '48px', padding: '12px 24px', fontSize: '1rem', fontWeight: 800 }}>
              <ChevronLeft size={18} />
              <span>{t('claim.back', 'Back')}</span>
            </button>
            <button onClick={() => setStep(4)} className="btn-pill btn-orange-pill" style={{ minHeight: '48px', padding: '12px 24px', fontSize: '1rem', fontWeight: 800 }}>
              <span>{t('claim.nextPhotos', 'Next: Add Damage Photos')}</span>
              <ChevronRight size={18} />
            </button>
          </div>
        </div>
      )}

      {/* ================= STEP 4: PHOTOS ================= */}
      {step === 4 && (
        <div className="card-soft" style={{ padding: 'clamp(24px, 4vw, 40px) clamp(16px, 3vw, 32px)' }}>
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '16px',
              marginBottom: '24px',
            }}
          >
            <div>
              <h2 style={{ fontSize: 'clamp(1.7rem, 2.8vw, 2.2rem)', margin: 0, color: 'var(--text)', fontWeight: 800 }}>
                {t('claim.step4Title', 'Add Damage Photos')}
              </h2>
              <p style={{ color: 'var(--text-muted)', margin: '6px 0 0 0', fontSize: 'clamp(0.96rem, 1.1vw, 1.05rem)', fontWeight: 600 }}>
                {t(
                  'claim.step4Subtitle',
                  'Take photos with the app camera. Each photo is stamped with its GPS location and time for the officer to verify.'
                )}
              </p>
            </div>

            <InAppCamera
              open={cameraOpen}
              claimId={claim.id}
              onClose={() => setCameraOpen(false)}
              onCaptured={handlePhotoCaptured}
            />

            <button
              onClick={triggerCamera}
              disabled={photoUploading}
              className="btn-pill btn-orange-pill"
              style={{ gap: '8px', minHeight: '48px', padding: '12px 26px', fontSize: '1.02rem', fontWeight: 800 }}
            >
              <Camera size={20} />
              <span>
                {photoUploading
                  ? t('claim.uploadingVerifying', 'Uploading & Verifying…')
                  : t('claim.takePhoto', 'Take Photo')}
              </span>
            </button>
          </div>

          {/* Photo list */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '18px', marginBottom: '28px' }}>
            {claim.photos.map((photo) => (
              <div
                key={photo.id}
                className="claim-photo-grid"
                style={{
                  border: '1.5px solid var(--border)',
                  borderRadius: '16px',
                  padding: '18px',
                  backgroundColor: '#FFFFFF',
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
                  gap: '18px',
                }}
              >
                <div>
                  <div
                    style={{
                      height: '170px',
                      backgroundColor: 'var(--bg-alt)',
                      borderRadius: '12px',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      overflow: 'hidden',
                      position: 'relative',
                    }}
                  >
                    {photo.url ? (
                      <img
                        src={photo.url}
                        alt={t('claim.photoAlt', 'Damage evidence')}
                        style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                      />
                    ) : (
                      <div style={{ textAlign: 'center', color: 'var(--text-muted)', padding: '10px' }}>
                        <Camera size={36} style={{ color: 'var(--primary)', marginBottom: '6px' }} />
                        <div style={{ fontSize: '0.88rem', fontWeight: 700 }}>
                          {t('claim.photoEvidenceLabel', { id: photo.id, defaultValue: `Damage Evidence Photo #${photo.id}` })}
                        </div>
                      </div>
                    )}
                    <span
                      style={{
                        position: 'absolute',
                        top: '8px',
                        right: '8px',
                        backgroundColor:
                          photo.verification.damage_level === 'total' || photo.verification.damage_level === 'severe'
                            ? 'var(--accent)'
                            : 'var(--leaf)',
                        color: '#FFF',
                        padding: '4px 14px',
                        borderRadius: '999px',
                        fontSize: '0.82rem',
                        fontWeight: 800,
                        textTransform: 'uppercase',
                      }}
                    >
                      {photo.verification.damage_level === 'total'
                        ? t('claim.totalDamage', 'Total Damage')
                        : photo.verification.damage_level === 'severe'
                        ? t('claim.severeDamage', 'Severe Damage')
                        : t('claim.evaluatedDamage', 'Evaluated Damage')}
                    </span>
                  </div>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between', gap: '12px' }}>
                  <div>
                    <PhotoCaptureInfo photo={photo} />

                    <div style={{ fontSize: '0.98rem', color: 'var(--text)', lineHeight: 1.55, fontWeight: 600 }}>
                      <strong>{t('claim.geminiAssessment', 'AI photo check:')}</strong>{' '}
                      {photo.verification.gemini_reason}
                    </div>

                    {/* Before/After side-by-side comparison from photo.verification.before_after */}
                    {(photo.verification?.before_after || savedHousehold?.baseline_photo_url || photo.verification?.comparison) && (
                      <div
                        style={{
                          marginTop: '12px',
                          padding: '14px',
                          backgroundColor: '#FDFBF7',
                          border: '1.5px solid var(--border)',
                          borderRadius: '10px',
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '6px', marginBottom: '8px' }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                            <Sparkles size={16} style={{ color: 'var(--accent)' }} />
                            <span style={{ fontWeight: 800, fontSize: '0.88rem', color: 'var(--secondary)' }}>
                              {t('claim.beforeAfterTitle', 'Before / After Damage Comparison')}
                            </span>
                          </div>
                          {photo.verification?.before_after?.status === 'complete' && (
                            <span
                              style={{
                                fontSize: '0.75rem',
                                padding: '2px 8px',
                                borderRadius: '999px',
                                backgroundColor: photo.verification.before_after.same_property ? '#E8F5E9' : '#FFF3E0',
                                color: photo.verification.before_after.same_property ? 'var(--primary)' : '#B26A00',
                                fontWeight: 700,
                              }}
                            >
                              {photo.verification.before_after.same_property
                                ? t('claim.samePropertyConfirmed', '✓ Same Property Confirmed')
                                : t('claim.reviewPropertyMatch', '⚠ Check Property Match')}
                            </span>
                          )}
                        </div>

                        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', marginBottom: '10px' }}>
                          <div>
                            <span style={{ display: 'block', fontSize: '0.74rem', fontWeight: 700, color: 'var(--muted)', marginBottom: '3px' }}>
                              {t('claim.beforeLabel', 'BEFORE (Vault Baseline)')}
                            </span>
                            <img
                              src={savedHousehold?.baseline_photo_url || undefined}
                              alt="Before baseline"
                              style={{ width: '100%', height: '90px', objectFit: 'cover', borderRadius: '6px', border: '1px solid var(--border)' }}
                            />
                          </div>
                          <div>
                            <span style={{ display: 'block', fontSize: '0.74rem', fontWeight: 700, color: 'var(--accent)', marginBottom: '3px' }}>
                              {t('claim.afterLabel', 'AFTER (Current Flood)')}
                            </span>
                            <img
                              src={photo.url || undefined}
                              alt="After damage"
                              style={{ width: '100%', height: '90px', objectFit: 'cover', borderRadius: '6px', border: '1.5px solid var(--accent)' }}
                            />
                          </div>
                        </div>

                        {photo.verification?.before_after?.status === 'complete' ? (
                          <div>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
                              <span style={{ fontWeight: 800, fontSize: '0.9rem', color: 'var(--accent)' }}>
                                {t('claim.damageScore', 'Damage:')} {photo.verification.before_after.damage_score}% ({photo.verification.before_after.level})
                              </span>
                            </div>
                            <div style={{ fontSize: '0.84rem', color: 'var(--text)', lineHeight: 1.45 }}>
                              {photo.verification.before_after.reason}
                            </div>
                            {photo.verification.before_after.same_property === false && (
                              <div role="alert" style={{ marginTop: '4px', fontSize: '0.84rem', fontWeight: 800, color: '#8A1C1C' }}>
                                {t('claim.notSameProperty', 'This does not look like the same property as your before photo. An official will check it.')}
                              </div>
                            )}
                            {(photo.verification.before_after.damaged_items || []).length > 0 && (
                              <div style={{ marginTop: '4px', fontSize: '0.8rem', color: 'var(--muted)', fontWeight: 600 }}>
                                {t('claim.damagedItems', 'Damaged elements:')} {(photo.verification.before_after.damaged_items || []).join(', ')}
                              </div>
                            )}
                          </div>
                        ) : photo.verification?.before_after?.status === 'unavailable' ? (
                          <div style={{ fontSize: '0.82rem', color: 'var(--muted)', fontWeight: 600 }}>
                            {t('claim.beforeAfterUnavailable', 'Baseline photo safely recorded. AI comparison will complete when AI service returns.')}
                          </div>
                        ) : (
                          <div style={{ fontSize: '0.82rem', color: 'var(--primary)', fontWeight: 700 }}>
                            {t('claim.beforeAfterPending', 'Comparing this photo with your before photo…')}
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                    <button
                      onClick={() => handleReverify(photo.id)}
                      className="btn-outline-pill"
                      style={{ padding: '8px 18px', minHeight: '44px', fontSize: '0.9rem', fontWeight: 800 }}
                    >
                      <RefreshCw size={15} /> {t('claim.reverify', 'Reverify Photo')}
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="claim-nav-buttons" style={{ display: 'flex', justifyContent: 'space-between', gap: '14px' }}>
            <button onClick={() => setStep(3)} className="btn-pill btn-outline-pill" style={{ minHeight: '48px', padding: '12px 24px', fontSize: '1rem', fontWeight: 800 }}>
              <ChevronLeft size={18} />
              <span>{t('claim.back', 'Back')}</span>
            </button>
            <button onClick={() => setStep(5)} className="btn-pill btn-orange-pill" style={{ minHeight: '48px', padding: '12px 24px', fontSize: '1rem', fontWeight: 800 }}>
              <span>{t('claim.nextReview', 'Next: Review & Relief Amount')}</span>
              <ChevronRight size={18} />
            </button>
          </div>
        </div>
      )}

      {/* ================= STEP 5: REVIEW & SCHEMES ================= */}
      {step === 5 && (
        <div className="card-soft" style={{ padding: 'clamp(24px, 4vw, 40px) clamp(16px, 3vw, 32px)' }}>
          <h2 style={{ fontSize: 'clamp(1.7rem, 2.8vw, 2.2rem)', marginBottom: '8px', color: 'var(--text)', fontWeight: 800 }}>
            {t('claim.step5Title', 'Review Your Extracted Claim Details')}
          </h2>
          <p style={{ color: 'var(--text-muted)', marginBottom: '24px', fontSize: 'clamp(0.96rem, 1.1vw, 1.05rem)', fontWeight: 600 }}>
            {t(
              'claim.step5Subtitle',
              'Check the extracted information below. Tap "Edit" if anything needs to be changed.'
            )}
          </p>

          {/* SDRF Relief Estimated Amount Banner (Royal River Blue) */}
          <div
            className="sdrf-banner"
            style={{
              backgroundColor: 'var(--primary)',
              color: '#FFFFFF',
              borderRadius: '20px',
              padding: '24px 30px',
              marginBottom: '28px',
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '20px',
              boxShadow: '0 8px 24px rgba(26, 75, 117, 0.25)',
            }}
          >
            <div>
              <span style={{ fontSize: '0.88rem', color: '#D2E3EE', textTransform: 'uppercase', letterSpacing: '1px', fontWeight: 700 }}>
                {t('claim.sdrfBannerTitle', 'Estimated Government Compensation (SDRF Norms)')}
              </span>
              <div className="sdrf-banner-amount" style={{ fontSize: '2.6rem', fontWeight: 800 }}>
                ₹{claim.relief?.total ? claim.relief.total.toLocaleString('en-IN') : DEMO_MODE ? '2,06,300' : '0'}
              </div>
              {!DEMO_MODE && (
                <div style={{ fontSize: '0.88rem', color: '#D2E3EE', marginTop: '4px', fontWeight: 600, maxWidth: '560px' }}>
                  {claim.relief?.claimed_total
                    ? `${t('claim.youReportedLoss', 'Loss you reported')}: ₹${claim.relief.claimed_total.toLocaleString('en-IN')}. `
                    : ''}
                  {t(
                    'claim.sdrfFixedNote',
                    'SDRF relief is a fixed government amount per item (e.g. ₹1,20,000 for a fully destroyed house), not the full value of the loss. Insurance and PMAY-G can add more.'
                  )}
                </div>
              )}
              <div style={{ fontSize: '0.92rem', color: '#FFE082', marginTop: '4px', fontWeight: 700 }}>
                {t('claim.matchedSchemes', {
                  schemes: claim.relief?.matched_schemes.join(' · ') || (DEMO_MODE ? 'SDRF, PMFBY, PMAY-G' : 'SDRF'),
                  defaultValue: `Matched Schemes: ${claim.relief?.matched_schemes.join(' · ') || (DEMO_MODE ? 'SDRF, PMFBY, PMAY-G' : 'SDRF')}`,
                })}
              </div>
            </div>

            <div style={{ backgroundColor: 'rgba(255,255,255,0.15)', padding: '14px 22px', borderRadius: '14px' }}>
              <div style={{ fontSize: '0.85rem', color: '#E1EBF2', fontWeight: 600 }}>{t('claim.dbtTitle', 'Direct Benefit Transfer (DBT)')}</div>
              <div style={{ fontWeight: 800, color: '#A3E635', fontSize: '1rem' }}>{t('claim.dbtStatus', 'Ready for District Sanction')}</div>
            </div>
          </div>

          {/* Breakdown cards */}
          <div style={{ marginBottom: '28px' }}>
            <h3 style={{ fontSize: '1.3rem', marginBottom: '14px', color: 'var(--text)', fontWeight: 800 }}>
              {t('claim.lossBreakdown', 'Loss Breakdown')}
            </h3>
            <div className="claim-breakdown-grid" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '14px' }}>
              {claim.relief?.breakdown.map((item, idx) => (
                <div
                  key={idx}
                  style={{
                    backgroundColor: '#FFFFFF',
                    borderRadius: '14px',
                    padding: '16px 18px',
                    border: '1.5px solid var(--border)',
                  }}
                >
                  <div style={{ fontWeight: 800, color: 'var(--text)', fontSize: '1.05rem' }}>{item.item}</div>
                  <div style={{ fontSize: '0.9rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                    {t('claim.qtyRate', {
                      qty: item.quantity,
                      rate: item.rate.toLocaleString('en-IN'),
                      defaultValue: `Qty: ${item.quantity} · Rate: ₹${item.rate.toLocaleString('en-IN')}`,
                    })}
                  </div>
                  <div style={{ fontWeight: 800, color: 'var(--accent)', marginTop: '4px', fontSize: '1.18rem' }}>
                    ₹{item.amount.toLocaleString('en-IN')}
                  </div>
                  {item.description && (
                    <div style={{ fontSize: '0.85rem', color: 'var(--text-muted)', marginTop: '4px', fontWeight: 600 }}>
                      {item.description}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>

          {/* Extracted Details Cards with "Correct / Edit" */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', marginBottom: '28px' }}>
            <h3 style={{ fontSize: '1.3rem', margin: '0 0 4px 0', color: 'var(--text)', fontWeight: 800 }}>
              {t('claim.applicantDetails', 'Applicant Details')}
            </h3>

            {[
              { label: t('claim.claimantName', 'Claimant Name'), key: 'name', value: show(claim.fields.name, 'Sunita Mondal') },
              { label: t('claim.mobileNumber', 'Mobile Number'), key: 'phone', value: show(claim.fields.phone, '+91 98301 23456') },
              { label: t('claim.villageBlock', 'Village / Block'), key: 'village', value: show(claim.fields.village, 'Ghatal Block-II') },
              {
                label: t('claim.districtState', 'District / State'),
                key: 'district',
                value: `${show(claim.fields.district, 'Paschim Medinipur')}, ${show(claim.fields.state, 'West Bengal')}`,
              },
              { label: t('claim.disasterType', 'Disaster Type'), key: 'disaster_type', value: DEMO_MODE ? t('claim.floodVal', 'Flood') : show(claim.fields.disaster_type, '') },
              { label: t('claim.dateOfFlood', 'Date of Flood'), key: 'date_of_incident', value: show(claim.fields.date_of_incident, '2026-10-14') },
            ].map((f) => (
              <div
                key={f.key}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: '8px',
                  padding: '14px 18px',
                  backgroundColor: '#FFFFFF',
                  border: '1.5px solid var(--border)',
                  borderRadius: '14px',
                }}
              >
                <div>
                  <span style={{ fontSize: '0.82rem', color: 'var(--text-muted)', display: 'block', fontWeight: 600 }}>{f.label}</span>
                  {editingField === f.key ? (
                    <div style={{ display: 'flex', gap: '8px', marginTop: '6px' }}>
                      <input
                        type="text"
                        value={editValue}
                        onChange={(e) => setEditValue(e.target.value)}
                        style={{ padding: '8px 14px', borderRadius: '999px', border: '1px solid var(--border)', fontSize: '1rem' }}
                      />
                      <button
                        onClick={() => saveFieldEdit(f.key)}
                        className="btn-pill btn-orange-pill"
                        style={{ minHeight: '44px', padding: '8px 18px', fontSize: '0.92rem', fontWeight: 800 }}
                      >
                        {t('claim.saveBtn', 'Save')}
                      </button>
                    </div>
                  ) : (
                    <span style={{ fontWeight: 800, fontSize: '1.08rem', color: 'var(--text)' }}>{f.value}</span>
                  )}
                </div>

                {editingField !== f.key && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span style={{ color: 'var(--leaf)', fontSize: '0.92rem', fontWeight: 800 }}>
                      {t('claim.correctBadge', 'Correct ✓')}
                    </span>
                    <button
                      onClick={() => {
                        setEditingField(f.key);
                        setEditValue(f.value);
                      }}
                      className="btn-outline-pill"
                      style={{ padding: '8px 16px', minHeight: '44px', fontSize: '0.9rem', fontWeight: 700 }}
                    >
                      <Edit2 size={14} /> {t('claim.editBtn', 'Edit')}
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>

          {/* Household needs + crop insurance (live mode) */}
          {!DEMO_MODE && (
            <div
              style={{
                backgroundColor: '#FFFFFF',
                border: '1.5px solid var(--border)',
                borderRadius: '16px',
                padding: '20px',
                marginBottom: '28px',
              }}
            >
              <h4 style={{ margin: '0 0 6px 0', fontSize: '1.12rem', fontWeight: 800 }}>
                {t('claim.vulnerableTitle', 'Does anyone in your family need help first?')}
              </h4>
              <p style={{ margin: '0 0 12px 0', fontSize: '0.92rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                {t('claim.vulnerableHint', 'Officials visit these families first. Tap all that apply.')}
              </p>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px' }}>
                {[
                  ['elderly', t('claim.vElderly', 'Elderly person (60+)')],
                  ['disabled', t('claim.vDisabled', 'Person with a disability')],
                  ['single_mother', t('claim.vSingleMother', 'Single mother / woman-headed home')],
                  ['child_under_5', t('claim.vChild', 'Child under 5')],
                ].map(([code, text]) => {
                  const on = (claim.fields.vulnerability || []).includes(code);
                  return (
                    <button
                      key={code}
                      aria-pressed={on}
                      onClick={() => toggleVulnerability(code)}
                      style={{
                        padding: '10px 18px',
                        minHeight: '48px',
                        borderRadius: '999px',
                        border: on ? '2.5px solid var(--primary)' : '1.5px solid var(--border)',
                        backgroundColor: on ? 'rgba(26, 75, 117, 0.1)' : 'var(--bg-alt)',
                        fontWeight: on ? 800 : 700,
                        cursor: 'pointer',
                      }}
                    >
                      {on ? '✓ ' : ''}
                      {text}
                    </button>
                  );
                })}
              </div>

              {(claim.fields.losses || []).some((l) => l.category === 'crop') && (
                <div style={{ marginTop: '18px' }}>
                  <h4 style={{ margin: '0 0 10px 0', fontSize: '1.05rem', fontWeight: 800 }}>
                    {t('claim.cropInsuredQ', 'Was your crop insured under PMFBY (crop insurance)?')}
                  </h4>
                  <div style={{ display: 'flex', gap: '10px' }}>
                    {[
                      [true, t('common.yes', 'Yes')],
                      [false, t('common.no', 'No / not sure')],
                    ].map(([val, text]) => (
                      <button
                        key={String(val)}
                        aria-pressed={claim.fields.crop_insured === val}
                        onClick={() => setCropInsured(val as boolean)}
                        className="btn-outline-pill"
                        style={{
                          minHeight: '48px',
                          padding: '10px 22px',
                          fontWeight: 800,
                          border: claim.fields.crop_insured === val ? '2.5px solid var(--primary)' : undefined,
                        }}
                      >
                        {text as string}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Hilly area question (is_hilly) */}
              <div style={{ marginTop: '20px', paddingTop: '16px', borderTop: '1px dashed var(--border)' }}>
                <h4 style={{ margin: '0 0 6px 0', fontSize: '1.05rem', fontWeight: 800 }}>
                  {t('claim.hillyAreaQ', 'Is your village in a hilly area?')}
                </h4>
                <p style={{ margin: '0 0 10px 0', fontSize: '0.88rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                  {t(
                    'claim.hillyAreaHelp',
                    'Government relief norms provide higher SDRF assistance (₹1,30,000 vs ₹1,20,000) for fully destroyed homes in hilly regions.'
                  )}
                </p>
                <div style={{ display: 'flex', gap: '10px' }}>
                  {[
                    [true, t('common.yes', 'Yes')],
                    [false, t('common.no', 'No / not sure')],
                  ].map(([val, text]) => (
                    <button
                      key={String(val)}
                      type="button"
                      aria-pressed={claim.fields.is_hilly === val}
                      onClick={() => setHillyArea(val as boolean)}
                      className="btn-outline-pill"
                      style={{
                        minHeight: '48px',
                        padding: '10px 22px',
                        fontWeight: 800,
                        border: claim.fields.is_hilly === val ? '2.5px solid var(--primary)' : undefined,
                        backgroundColor: claim.fields.is_hilly === val ? 'rgba(42, 123, 76, 0.12)' : undefined,
                      }}
                    >
                      {text as string}
                    </button>
                  ))}
                </div>
              </div>

              <SchemeList
                schemes={claim.relief?.may_also_qualify || []}
                onDownloadForm={DEMO_MODE ? undefined : handleDownloadPdf}
                autoRead
                place={{ state: claim.fields?.state, district: claim.fields?.district }}
              />
            </div>
          )}

          {/* Documents Secured from Pre-Disaster Vault */}
          {claim.documents_in_vault && claim.documents_in_vault.length > 0 && (
            <div
              style={{
                backgroundColor: '#F0F9F4',
                border: '1.5px solid var(--primary)',
                borderRadius: '16px',
                padding: '20px',
                marginBottom: '20px',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
                <ShieldCheck size={20} style={{ color: 'var(--primary)' }} />
                <h4 style={{ margin: 0, color: 'var(--primary)', fontSize: '1.12rem', fontWeight: 800 }}>
                  {t('claim.vaultDocsAvailable', 'Documents Secured from Pre-Disaster Vault:')}
                </h4>
              </div>
              <p style={{ margin: '0 0 12px 0', fontSize: '0.88rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                {t(
                  'claim.vaultDocsNote',
                  'These papers were saved before the disaster. They are marked available and require no lost-document proof substitution.'
                )}
              </p>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px' }}>
                {claim.documents_in_vault.map((d, idx) => (
                  <span
                    key={idx}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '6px',
                      padding: '6px 14px',
                      borderRadius: '999px',
                      backgroundColor: '#FFFFFF',
                      border: '1px solid var(--border)',
                      fontSize: '0.86rem',
                      fontWeight: 700,
                      color: 'var(--secondary)',
                    }}
                  >
                    <span>{d.document.replace(/_/g, ' ')}</span>
                    <span
                      style={{
                        fontSize: '0.75rem',
                        padding: '2px 8px',
                        borderRadius: '999px',
                        backgroundColor: d.source === 'digilocker_mock' ? '#E3F2FD' : '#E8F5E9',
                        color: d.source === 'digilocker_mock' ? '#0B4EA2' : 'var(--primary)',
                        fontWeight: 700,
                      }}
                    >
                      {d.source === 'digilocker_mock' ? 'DigiLocker (demo)' : 'Vault ✓'}
                    </span>
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Proof Substitution Suggestions */}
          {claim.proof_suggestions && claim.proof_suggestions.length > 0 && (
            <div
              style={{
                backgroundColor: 'rgba(42, 123, 76, 0.08)',
                border: '1.5px solid var(--border)',
                borderRadius: '16px',
                padding: '20px',
                marginBottom: '28px',
              }}
            >
              <h4 style={{ margin: '0 0 10px 0', color: 'var(--leaf)', fontSize: '1.12rem', fontWeight: 800 }}>
                {t('claim.acceptedProof', 'Accepted Proof Substitutions for Lost Papers:')}
              </h4>
              <ul style={{ margin: 0, paddingLeft: '20px', fontSize: '0.98rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                {claim.proof_suggestions.map((p, pIdx) => (
                  <li key={pIdx} style={{ marginBottom: '8px' }}>
                    <strong style={{ color: 'var(--text)', fontWeight: 800 }}>{p.document}:</strong> {p.suggestions.join(' · ')}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="claim-nav-buttons" style={{ display: 'flex', justifyContent: 'space-between', gap: '14px' }}>
            <button onClick={() => setStep(4)} className="btn-pill btn-outline-pill" style={{ minHeight: '48px', padding: '12px 24px', fontSize: '1rem', fontWeight: 800 }}>
              <ChevronLeft size={18} />
              <span>{t('claim.back', 'Back')}</span>
            </button>
            <button onClick={handleFinalSubmit} disabled={loading} className="btn-pill btn-orange-pill" style={{ minHeight: '48px', padding: '12px 24px', fontSize: '1.05rem', fontWeight: 800 }}>
              <span>{t('claim.submitClaim', 'Submit Official Claim Package')}</span>
              <ChevronRight size={18} />
            </button>
          </div>
        </div>
      )}

      {/* ================= STEP 6: DONE ================= */}
      {step === 6 && (
        <div className="card-soft" style={{ textAlign: 'center', padding: 'clamp(28px, 4vw, 48px) clamp(16px, 3vw, 36px)' }}>
          <div
            style={{
              width: '74px',
              height: '74px',
              borderRadius: '50%',
              backgroundColor: 'rgba(42, 123, 76, 0.14)',
              color: 'var(--leaf)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              margin: '0 auto 16px auto',
            }}
          >
            <CheckCircle2 size={46} />
          </div>

          <h2 style={{ fontSize: 'clamp(1.85rem, 3vw, 2.3rem)', marginBottom: '8px', color: 'var(--text)', fontWeight: 800 }}>
            {claim.status === 'Draft' && !DEMO_MODE
              ? t('claim.step6SavedTitle', 'Claim saved on this phone')
              : t('claim.step6Title', 'Claim Submitted Successfully!')}
          </h2>
          <p style={{ color: 'var(--text-muted)', marginBottom: '26px', fontSize: 'clamp(1rem, 1.2vw, 1.1rem)', fontWeight: 600 }}>
            {claim.status === 'Draft' && !DEMO_MODE
              ? t(
                  'claim.step6SavedSubtitle',
                  'There is no network right now. It will be sent and submitted automatically when the signal returns, or a neighbour can carry it for you from the Mesh page.'
                )
              : t(
                  'claim.step6Subtitle',
                  'Your relief application has been submitted to the relief office. Keep your claim ID to track it.'
                )}
          </p>

          {/* Claim ID Box */}
          <div
            style={{
              backgroundColor: 'var(--bg-alt)',
              border: '2px dashed var(--accent)',
              borderRadius: '18px',
              padding: '20px',
              maxWidth: '520px',
              margin: '0 auto 30px auto',
            }}
          >
            <span style={{ fontSize: '0.88rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.5px', fontWeight: 700 }}>
              {t('claim.claimRefLabel', 'Your Official Claim Reference Number:')}
            </span>
            <div
              style={{
                fontSize: 'clamp(1.6rem, 2.5vw, 2.1rem)',
                fontWeight: 800,
                color: 'var(--primary)',
                letterSpacing: '0.5px',
                margin: '8px 0',
              }}
            >
              {claim.id}
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: '10px', marginTop: '16px' }}>
              <button
                onClick={copyClaimId}
                className="btn-pill btn-outline-pill"
                style={{ padding: '10px 22px', minHeight: '48px', fontSize: '0.96rem', fontWeight: 800, flex: 1, minWidth: '130px' }}
              >
                <Copy size={16} />
                <span>{copied ? t('claim.copied', 'Copied ✓') : t('claim.copyId', 'Copy ID')}</span>
              </button>

              <button
                onClick={handleShareWhatsApp}
                className="btn-pill"
                style={{
                  backgroundColor: '#25D366',
                  color: '#FFFFFF',
                  padding: '10px 22px',
                  minHeight: '48px',
                  fontSize: '0.96rem',
                  fontWeight: 800,
                  flex: 1,
                  minWidth: '160px',
                }}
              >
                <Share2 size={16} />
                <span>{t('claim.shareWhatsApp', 'WhatsApp to Family')}</span>
              </button>
            </div>
          </div>

          {/* Download Official PDF */}
          <div style={{ marginBottom: '32px' }}>
            <button
              onClick={handleDownloadPdf}
              className="btn-pill btn-blue-pill"
              style={{
                maxWidth: '440px',
                width: '100%',
                fontSize: '1.18rem',
                minHeight: '48px',
                fontWeight: 800,
                margin: '0 auto',
                gap: '10px',
              }}
            >
              <Download size={22} />
              <span>{t('claim.downloadPdf', 'Download Relief Form (PDF)')}</span>
            </button>
          </div>

          {/* "Also prepare:" Cards for document re-issuance & insurance */}
          <div style={{ textAlign: 'left', marginTop: '36px', borderTop: '1.5px solid var(--border)', paddingTop: '28px' }}>
            <h3 style={{ fontSize: '1.38rem', marginBottom: '6px', color: 'var(--text)', fontWeight: 800 }}>
              {t('claim.alsoPreparedTitle', 'Also Prepared For You (One-Click Application Drafts)')}
            </h3>
            <p style={{ fontSize: '1rem', color: 'var(--text-muted)', marginBottom: '20px', fontWeight: 600 }}>
              {(claim.fields?.documents_lost || []).length > 0
                ? t('claim.alsoPreparedSubtitle', 'Since flood waters swept away your papers, we generated ready-to-sign formal draft letters for state agencies:')
                : t('claim.alsoPreparedSubtitleNoLoss', 'If any of your papers were lost or damaged, these ready-to-sign letters help you get copies from the right office:')}
            </p>

            <div
              className="claim-drafts-grid"
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
                gap: '16px',
              }}
            >
              {[
                {
                  docType: 'aadhaar_reissue',
                  title: t('claim.draft1Title', 'Aadhaar Re-print Request'),
                  dept: t('claim.draft1Dept', 'UIDAI / Aadhaar Seva Kendra'),
                  desc: t(
                    'claim.draft1Desc',
                    'Letter with Panchayat attestation requesting emergency biometric reprint without fee.'
                  ),
                },
                {
                  docType: 'ration_card_reissue',
                  title: t('claim.draft2Title', 'Ration Card Duplicate Application'),
                  dept: t('claim.draft2Dept', 'Dept. of Food & Supplies'),
                  desc: t(
                    'claim.draft2Desc',
                    'Family member endorsement requesting emergency duplicate ration booklet.'
                  ),
                },
                {
                  docType: 'land_record_reissue',
                  title: t('claim.draft3Title', 'Land Record (RoR) Certificate'),
                  dept: t('claim.draft3Dept', 'Block Land Reforms Office (BL&LRO)'),
                  desc: t(
                    'claim.draft3Desc',
                    'Plot verification request supported by geo-tagged photos and neighbours’ statements.'
                  ),
                },
                {
                  docType: hasCropLoss ? 'insurance_crop' : 'insurance_home',
                  title: t('claim.draft4Title', 'Crop & House Insurance Notice'),
                  dept: t('claim.draft4Dept', 'PMFBY / General Insurance'),
                  desc: t(
                    'claim.draft4Desc',
                    'Formal 72-hour disaster intimation notice for crop inundation & building loss.'
                  ),
                },
              ].map((draft, dIdx) => (
                <div
                  key={dIdx}
                  style={{
                    backgroundColor: '#FFFFFF',
                    border: '1.5px solid var(--border)',
                    borderRadius: '16px',
                    padding: '20px',
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'space-between',
                  }}
                >
                  <div>
                    <div style={{ fontSize: '0.84rem', color: 'var(--accent)', fontWeight: 800 }}>
                      {draft.dept}
                    </div>
                    <div style={{ fontWeight: 800, fontSize: '1.08rem', color: 'var(--text)', margin: '4px 0 8px 0' }}>
                      {draft.title}
                    </div>
                    <p style={{ fontSize: '0.92rem', color: 'var(--text-muted)', margin: 0, lineHeight: 1.5, fontWeight: 600 }}>
                      {draft.desc}
                    </p>
                  </div>
                  <button
                    onClick={() => handleDownloadDraft(draft.docType)}
                    disabled={draftBusy !== null}
                    className="btn-outline-pill"
                    style={{
                      marginTop: '16px',
                      padding: '10px 18px',
                      fontSize: '0.9rem',
                      fontWeight: 800,
                      minHeight: '44px',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '6px',
                    }}
                  >
                    <FileText size={16} />{' '}
                    {draftBusy === draft.docType
                      ? t('claim.drafting', 'Preparing letter…')
                      : t('claim.downloadDraft', 'Download Ready Draft')}
                  </button>
                </div>
              ))}
            </div>

            {/* Mesh Relay Option */}
            <div
              style={{
                marginTop: '28px',
                padding: '20px',
                backgroundColor: '#FFF8E1',
                borderRadius: '12px',
                border: '1.5px solid #FFC107',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: '14px',
              }}
            >
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '4px' }}>
                  <Radio size={20} style={{ color: '#E65100' }} />
                  <span style={{ fontWeight: 800, fontSize: '1.05rem', color: '#E65100' }}>
                    {t('claim.meshRelayNotice', 'Zero Signal? Hand to a Neighbour')}
                  </span>
                </div>
                <p style={{ margin: 0, fontSize: '0.88rem', color: 'var(--text-muted)', maxWidth: '520px' }}>
                  {t(
                    'claim.meshRelayDesc',
                    'If network towers are knocked out, generate a sealed QR code to hand this claim to a moving neighbour or volunteer travelling to signal.'
                  )}
                </p>
              </div>

              <button
                type="button"
                onClick={() => navigate('/mesh')}
                className="btn-primary"
                style={{
                  minHeight: '48px',
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '8px',
                  padding: '12px 22px',
                  borderRadius: '8px',
                  fontWeight: 700,
                  backgroundColor: '#E65100',
                  color: '#FFFFFF',
                  border: 'none',
                  cursor: 'pointer',
                }}
              >
                <Radio size={18} />
                <span>{t('claim.openMeshBtn', 'Open Mesh QR Code')}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default Claim;
