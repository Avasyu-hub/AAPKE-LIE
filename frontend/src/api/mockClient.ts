// src/api/mockClient.ts (demo mode: used only when VITE_API_URL is not set)
// Standalone mock client - purely frontend, zero external backend dependencies.
import {
  ClaimCreate,
  ClaimCreated,
  ClaimFields,
  ClaimOut,
  Household,
  PhotoOut,
  SealedClaimEnvelope,
  StaffClaimOut,
  StatusOut,
  VaultDocument,
  CaptureMeta,
} from '../types/api';
import {
  MOCK_CLAIM_ID,
  MOCK_SAMPLE_CLAIM,
  MOCK_STATUS,
  MOCK_STAFF_CLAIMS,
} from '../mocks/sampleData';

// In-memory state persistent across pages during session
let currentClaimState: ClaimOut = JSON.parse(JSON.stringify(MOCK_SAMPLE_CLAIM));

export async function createClaim(payload: ClaimCreate): Promise<ClaimCreated> {
  await new Promise((res) => setTimeout(res, 200));
  const newId = `CLM-2026-${payload.language.toUpperCase()}-${Math.floor(1000 + Math.random() * 9000)}`;
  currentClaimState = {
    ...JSON.parse(JSON.stringify(MOCK_SAMPLE_CLAIM)),
    id: newId,
    language: payload.language,
    disaster_type: payload.disaster_type || 'flood',
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    status: 'Draft',
    recordings: [{ id: 1, status: 'processed' }],
    fields: {
      ...MOCK_SAMPLE_CLAIM.fields,
      is_hilly: false,
      household_id: payload.household_id || null,
    },
  };

  return {
    ...currentClaimState,
    claim_token: `tok_${Math.random().toString(36).substring(2, 12)}`,
  };
}

export async function getClaim(claimId: string): Promise<ClaimOut> {
  await new Promise((res) => setTimeout(res, 150));
  return { ...currentClaimState, id: claimId || currentClaimState.id };
}

export async function uploadAudio(
  claimId: string,
  _audioBlob: Blob,
  onProgressMsg?: (msg: string) => void
): Promise<ClaimOut> {
  if (onProgressMsg) onProgressMsg('Transcribing dialect & emotional speech…');
  await new Promise((res) => setTimeout(res, 800));

  if (onProgressMsg) onProgressMsg('Our AI is reading your losses & matching SDRF norms…');
  await new Promise((res) => setTimeout(res, 900));

  currentClaimState.transcript =
    currentClaimState.transcript ||
    'আমাদের গ্রাম ঘাটাল, পশ্চিম মেদিনীপুর। জলে আমাদের মাটির ঘর সম্পূর্ণ ভেঙে গেছে। ২ বিঘা ধান ডুবে গেছে, এবং দুটি গরু মারা গেছে। আধার কার্ড আর রেশন কার্ড বন্যায় ভেসে গেছে।';
  
  currentClaimState.missing_fields = ['bank_account_number'];
  currentClaimState.follow_up_questions = [
    {
      field: 'bank_account_number',
      question:
        'আপনার বা পরিবারের কারো কি ব্যাংক পাসবই বা অ্যাকাউন্ট নম্বর মনে আছে? (বা আধার লিঙ্ক করা কোনো অ্যাকাউন্ট আছে?)',
      suggested_answers: [
        'হ্যাঁ, স্টেট ব্যাংকে আছে (SBI)',
        'আধার লিঙ্ক করা আছে (DBT)',
        'পাসবই জলে ভিজে গেছে, পরে দেব',
      ],
    },
  ];

  return { ...currentClaimState };
}

export async function retryAudio(claimId: string): Promise<ClaimOut> {
  await new Promise((res) => setTimeout(res, 400));
  return { ...currentClaimState };
}

export async function uploadPhoto(claimId: string, file: File, capture?: CaptureMeta): Promise<ClaimOut> {
  const lat = capture?.lat ?? undefined;
  const lon = capture?.lon ?? undefined;
  const takenAt = capture?.captured_at;
  await new Promise((res) => setTimeout(res, 600));

  const newPhoto: PhotoOut = {
    id: Date.now(),
    sha256: `sha256_${Math.random().toString(36).substring(2, 10)}`,
    lat: lat ?? 22.6683,
    lon: lon ?? 87.7214,
    taken_at: takenAt ?? new Date().toISOString(),
    accuracy_m: capture?.accuracy_m ?? 12,
    capture: capture
      ? { in_app: true, captured_at: capture.captured_at, time_source: 'server', lat: lat ?? null, lon: lon ?? null,
          accuracy_m: capture.accuracy_m, device: 'demo-phone', flags: [], flag_text: [] }
      : null,
    url: URL.createObjectURL(file),
    verification: {
      status: 'complete',
      damage_level: 'severe',
      gemini_reason:
        'AI photo check: Heavy structural mud erosion, collapsed bamboo thatch and standing flood watermark exceeding 3.5 feet visible.',
      gps_valid: true,
      time_valid: true,
      captured_in_app: true,
      duplicate: false,
      comparison: {
        damage_score: 0.88,
        damage_detected: true,
        structural_loss_summary: 'Baseline intact brick roof compared against collapsed mud wall.',
        baseline_matched: true,
      },
    },
  };

  currentClaimState.photos = [newPhoto, ...currentClaimState.photos];
  return { ...currentClaimState };
}

export async function reverifyPhoto(claimId: string, photoId: number): Promise<ClaimOut> {
  await new Promise((res) => setTimeout(res, 500));
  const photo = currentClaimState.photos.find((p) => p.id === photoId);
  if (photo) {
    photo.verification.status = 'complete';
  }
  return { ...currentClaimState };
}

export async function updateFields(
  claimId: string,
  fields: Partial<ClaimFields>
): Promise<ClaimOut> {
  await new Promise((res) => setTimeout(res, 200));
  currentClaimState.fields = { ...currentClaimState.fields, ...fields };

  // Recalculate relief with hilly rate if is_hilly changed
  if (fields.is_hilly !== undefined && currentClaimState.relief) {
    const rate = fields.is_hilly ? 130000 : 120000;
    currentClaimState.relief.breakdown.forEach((b) => {
      if (b.category === 'house') {
        b.rate = rate;
        b.amount = rate * b.quantity;
        b.item = fields.is_hilly ? 'House fully destroyed (hilly area)' : 'House fully destroyed';
      }
    });
    currentClaimState.relief.total = currentClaimState.relief.breakdown.reduce((sum, item) => sum + item.amount, 0);
  }

  return { ...currentClaimState };
}

export async function submitClaim(claimId: string): Promise<ClaimOut> {
  await new Promise((res) => setTimeout(res, 700));
  currentClaimState.status = 'Submitted';
  currentClaimState.submitted_at = new Date().toISOString();
  currentClaimState.pdf_url = '/sample-claim.pdf';
  currentClaimState.history.push({
    status: 'Submitted',
    note: 'Claim package cryptographically sealed & sent to BDO queue.',
    at: new Date().toISOString(),
  });
  return { ...currentClaimState };
}

export async function getClaimPdf(_claimId: string): Promise<Blob> {
  try {
    const res = await fetch('/sample-claim.pdf');
    if (res.ok) {
      return await res.blob();
    }
  } catch (e) {
    console.warn('Could not fetch sample-claim.pdf, creating fallback text blob', e);
  }

  return new Blob(
    [
      `GOVERNMENT RELIEF CLAIM FORM\nClaim Reference ID: ${_claimId}\nApplicant: ${currentClaimState.fields.name || 'Sunita Mondal'}\nEstimated SDRF Assistance: ₹2,06,300\nStatus: Submitted to BDO Office\nAapke Liye Standalone System`,
    ],
    { type: 'application/pdf' }
  );
}

export async function getStatus(claimId: string): Promise<StatusOut> {
  await new Promise((res) => setTimeout(res, 250));
  return {
    ...MOCK_STATUS,
    claim_id: claimId || currentClaimState.id || MOCK_CLAIM_ID,
    status: currentClaimState.status || 'Submitted',
  };
}

export async function getStaffClaim(claimId: string): Promise<StaffClaimOut> {
  await new Promise((res) => setTimeout(res, 250));
  const found = MOCK_STAFF_CLAIMS.find((c) => c.id === claimId);
  return found || MOCK_STAFF_CLAIMS[0];
}

export async function getStaffClaimsList(): Promise<StaffClaimOut[]> {
  await new Promise((res) => setTimeout(res, 200));
  return MOCK_STAFF_CLAIMS;
}
