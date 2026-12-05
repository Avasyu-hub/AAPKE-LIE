// src/types/api.ts
// Derived directly from Member-2/backend/app/schemas.py

export interface Loss {
  category: string; // "house" | "crop" | "livestock" | "household" | "ex_gratia"
  item: string;
  quantity: number;
  damage_percent?: number | null;
  claimed_amount?: number | null;
}

export interface ClaimFields {
  name?: string | null;
  phone?: string | null;
  village?: string | null;
  district?: string | null;
  state?: string | null;
  disaster_type?: string | null;
  date_of_incident?: string | null; // YYYY-MM-DD
  incident_description?: string | null; // what happened, in plain words
  documents_safe?: string[] | null; // papers the family says are safe
  losses?: Loss[] | null;
  documents_lost?: string[] | null;
  bank_account_available?: boolean | null;
  vulnerability?: string[] | null; // elderly | disabled | single_mother | child_under_5
  crop_insured?: boolean | null; // PMFBY
  is_hilly?: boolean | null; // SDRF hilly area rate (Rs 1,30,000 vs Rs 1,20,000)
  household_id?: string | null;
  [key: string]: any;
}

export interface ClaimCreate {
  language: string;
  disaster_type?: string | null;
  consent: true;
  consent_text_version: string;
  household_id?: string | null;
}

export interface ClaimFieldsUpdate {
  fields: ClaimFields;
}

export interface StatusUpdate {
  status: string;
  note?: string | null;
}

export interface BeforeAfterComparison {
  status: 'complete' | 'unavailable' | 'pending';
  same_property?: boolean;
  damage_score?: number; // 0-100
  level?: string;
  damaged_items?: string[];
  reason?: string;
  confidence?: number;
  needs_human_review?: boolean;
  baseline_document_id?: number | string;
  before_already_damaged?: boolean;
  fits_disaster?: boolean | null;
  deliberate_damage_signs?: boolean;
  distance_m?: number;
  same_spot?: boolean;
  baseline_url?: string;
  baseline_taken_at?: string;
  baseline_in_app?: boolean;
  baseline_after_event?: boolean;
}

/** One trust score per claim with every reason (see backend trust.py). */
export interface TrustReason {
  signal: string;
  effect: 'plus' | 'minus' | 'neutral' | 'not_checked';
  text: string;
  weight?: number;
  score?: number;
}
export interface TrustScore {
  score: number;
  band: 'high' | 'medium' | 'low';
  action: string;
  hard_warnings: string[];
  review_warnings?: string[];
  reasons: TrustReason[];
  checks_done: number;
  computed_at: string;
}
export interface OwnershipCheck {
  status: 'owner_verified' | 'resident_verified' | 'name_mismatch' | 'place_mismatch' | 'not_verified' | 'pending' | 'unreadable' | 'no_documents';
  summary?: string;
  checks: { check: string; ok: boolean; detail: string; source: string }[];
  plot?: { plot?: string; khata?: string; village?: string; district?: string };
  tenant_path?: boolean;
  sandbox?: boolean;
}
export interface SatelliteSpot {
  status: 'changed' | 'no_change' | 'waiting' | 'unavailable' | 'not_applicable';
  summary?: string;
  signals?: { signal: string; text: string }[];
  before?: { date?: string; ndvi: number; nbr: number; mndwi: number } | null;
  after?: { date?: string; ndvi: number; nbr: number; mndwi: number } | null;
  change?: { ndvi: number; nbr: number; mndwi: number };
  satellite_flood?: { after_flooded?: boolean | null; after_date?: string | null; before_flooded?: boolean | null };
  checked_at?: string;
}
export interface Attestation {
  name: string;
  phone_masked: string;
  role: string;
  relation?: string;
  confirms: { knows_family: boolean; lives_there: boolean; intact_before: boolean; damaged_by_disaster: boolean };
  note?: string;
  at: string;
  distance_km?: number;
}

export interface PhotoComparison {
  damage_score: number;
  damage_detected?: boolean;
  notes?: string[];
  before_url?: string;
  after_url?: string;
  baseline_matched?: boolean;
  structural_loss_summary?: string; // demo data only
}

export interface PhotoVerification {
  status: 'pending' | 'complete';
  damage_level?: 'none' | 'partial' | 'severe' | 'total';
  gemini_reason?: string;
  gps_valid?: boolean;
  time_valid?: boolean;
  exif_valid?: boolean;
  duplicate?: boolean;
  before_after?: BeforeAfterComparison;
  comparison?: PhotoComparison;
  [key: string]: any;
}

export interface PhotoOut {
  id: number;
  sha256: string;
  lat: number | null;
  lon: number | null;
  taken_at: string | null;
  verification: PhotoVerification;
  url?: string;
  duplicate_of_claim_id?: string | null; // officials only
  accuracy_m?: number | null;
  capture?: PhotoCapture | null;
  area_check?: AreaCheck | null;
}

/** Is the photo's location inside a live disaster area (SACHET, GDACS, USGS, NASA FIRMS, Copernicus)? */
export interface AreaMatch {
  source: string;
  title: string;
  kind: 'warning' | 'observed' | 'estimated';
  kind_text?: string;
  hazards: string[];
  start?: string | null;
  end?: string | null;
  distance_km: number;
  url?: string | null;
}
export interface AreaCheck {
  status: 'inside' | 'near' | 'outside' | 'pending' | 'no_live_data';
  matches: AreaMatch[];
  checked_at: string;
  photos_checked?: number;
  photos_inside?: number;
}

/** Where and when the photo was taken, as proven by the in-app camera's signed proof. */
export interface PhotoCapture {
  in_app: boolean;
  captured_at: string;
  /** "server" = proven by the server's one-time code; "satellite" = GPS satellite time (Android app,
   *  works offline, not affected by changing the phone's date); "phone" = phone clock only */
  time_source: 'server' | 'satellite' | 'phone';
  phone_time?: string;
  satellite_time?: string | null;
  mock_location?: boolean;
  sensors?: {
    focus_m?: number | null; focus_mode?: string | null; zoom?: number | null; motion_samples?: number;
    accel_std?: number | null; gyro_mean?: number | null; pitch?: number | null; heading?: number | null; mobile?: boolean;
  } | null;
  server_window?: { from: string; to: string } | null;
  lat: number | null;
  lon: number | null;
  accuracy_m: number | null;
  location_at?: string | null;
  device: string;
  flags: string[];
  flag_text: string[];
}

/** What the app camera hands over with each photo (signed on this phone). */
export interface CaptureMeta {
  proof: string;
  sig: string;
  lat: number | null;
  lon: number | null;
  accuracy_m: number | null;
  captured_at: string;
}

export interface StaffPhotoOut extends PhotoOut {
  duplicate_of_claim_id?: string | null;
}

export interface RecordingOut {
  id: number;
  status: string; // "pending" | "processed"
}

export interface StatusEventOut {
  status: string;
  note: string | null;
  at: string;
}

export interface StatusOut {
  claim_id: string;
  status: string;
  updated_at: string;
  timeline: StatusEventOut[];
}

export interface ReliefScheme {
  scheme_name: string;
  category: string;
  item: string;
  quantity: number;
  rate: number;
  amount: number;
  description?: string;
}

export interface ReliefSummary {
  total: number;
  currency: string;
  breakdown: ReliefScheme[];
  matched_schemes: string[]; // ["SDRF", "PMFBY", "PMAY-G"]
  estimate_only?: boolean; // rules still marked "sample" by Member 5
  claimed_total?: number | null; // what the person said they lost (₹); SDRF pays fixed rates
  may_also_qualify?: OtherScheme[];
}

/** A government or NGO scheme the family may also apply for (backend/app/schemes.py). */
export interface OtherScheme {
  scheme_code: string;
  scheme_name?: string;
  provider?: 'govt_central' | 'govt_state' | 'govt_district' | 'insurer' | 'ngo' | 'csr';
  /** catalogue = hand-made list; official = found on a .gov.in/.nic.in site; provider = posted by
   *  the provider; checked = found elsewhere and checked by an officer */
  badge?: 'catalogue' | 'official' | 'provider' | 'checked' | 'community';
  /** district = the family's own district; state; national; nearby = another district of their state */
  area_match?: 'district' | 'state' | 'national' | 'nearby';
  amount_text?: string | null;
  source_url?: string;
  last_checked?: string | null;
  deadline?: string | null;
  how_to_apply?: string | null;
  districts?: string[];
  run_by?: string;
  description?: string; // in the claim's language
  estimated_amount?: number | null;
  documents?: string[];
  documents_ready?: string[]; // already saved in the family vault
  url?: string;
  helpline?: string;
  conditions?: string[];
}

export interface ClaimOut {
  id: string;
  language: string;
  disaster_type: string | null;
  transcript: string | null;
  fields: ClaimFields;
  missing_fields: string[];
  follow_up_questions: Array<{
    field: string;
    question: string;
    suggested_answers?: string[];
  }>;
  relief: ReliefSummary | null;
  proof_suggestions: Array<{
    document: string;
    suggestions: string[];
  }>;
  household_id?: string | null;
  documents_in_vault?: Array<{
    document: string;
    source: string;
    id?: number;
  }>;
  status: 'Draft' | 'Submitted' | 'Verified' | 'Approved' | 'Paid' | 'Rejected';
  /** Guided voice interview (backend/app/interview.py): the next question, asked aloud. */
  interview?: InterviewState | null;
  pdf_url?: string | null;
  area_check?: AreaCheck | null;
  trust?: TrustScore | null;
  ownership?: OwnershipCheck | null;
  satellite?: SatelliteSpot | null;
  duplicates?: { items: { type: string; claim_id: string; detail: string; severity: string }[] } | null;
  attestations?: Attestation[];
  field_visit?: { result: 'confirmed' | 'partly' | 'not_confirmed'; note?: string; by?: string; at?: string } | null;
  witness_checks?: { items: { index: number; name: string; flags: string[]; ok: boolean }[] } | null;
  patterns?: { alerts: { type: string; detail: string; claims?: string[] }[]; village_claims: number } | null;
  photos: PhotoOut[];
  recordings: RecordingOut[];
  history: StatusEventOut[];
  consent_text_version: string;
  consent_given_at: string;
  submitted_at: string | null;
  created_at: string;
  updated_at: string;
  is_offline_draft?: boolean;
}

export interface ClaimCreated extends ClaimOut {
  claim_token: string;
}

export interface StaffClaimOut extends ClaimOut {
  photos: StaffPhotoOut[];
  /** the family asked why the claim is stuck and is waiting for a reply */
  reraised?: boolean;
  escalated?: { open: boolean; since?: string; count?: number; days_pending?: number } | null;
  reraises?: { id: number; at: string; days_pending: number; message?: string; reply?: { by: string; at: string; note: string } | null }[];
  vulnerability_flags?: {
    is_elderly?: boolean;
    is_disabled?: boolean;
    is_single_mother?: boolean;
    has_child_under_5?: boolean;
  };
}

// ---------- Pre-disaster Document Vault & Household Types ----------

export interface VaultDocument {
  id: string;
  household_id: string;
  doc_type: 'aadhaar' | 'ration_card' | 'land_record' | 'bank_passbook' | 'baseline_photo' | string;
  filename: string;
  file_url?: string;
  source: 'upload' | 'digilocker_mock';
  uploaded_at: string;
  verified?: boolean;
}

export interface Household {
  id: string;
  token: string;
  head_name: string;
  phone: string;
  village: string;
  district: string;
  state: string;
  ration_card_no?: string;
  baseline_photo_url?: string;
  documents: VaultDocument[];
  created_at: string;
}

// ---------- Mesh Phone-to-Phone Relay Types ----------

export interface SealedClaimEnvelope {
  claim_id: string; // envelope id (UUID), also Member 3's de-duplication key
  local_claim_id?: string; // the claim on this phone (sender only)
  created_at: string;
  sender_device_id: string;
  priority: 'urgent' | 'normal';
  summary: {
    // shown only on the sender's phone; never inside the QR code
    name: string;
    village: string;
    disaster_type: string;
    losses_count: number;
    has_photos: boolean;
  };
  sealed_text: string; // Member 3 envelope JSON (encrypted): this is what the QR code holds
  fits_in_qr: boolean;
  own: boolean; // true = my claim, false = carried for a neighbour
  receipt?: string; // set only from a real Member 3 receipt
  receipt_verified?: boolean; // Ed25519 signature checked
  delivery_status?: string; // submitted | draft | draft_missing_details | duplicate
}

/** Officer review queue item (backend/app/scheme_discovery.py). */
export interface SchemeDraft {
  name: string | null;
  run_by?: string | null;
  provider?: string;
  disaster_types?: string[];
  loss_categories?: string[];
  states?: string[];
  districts?: string[];
  amount_min?: number | null;
  amount_max?: number | null;
  amount_text?: string | null;
  who_qualifies?: string | null;
  how_to_apply?: string | null;
  documents?: string[];
  deadline?: string | null;
  helpline?: string | null;
  apply_url?: string | null;
  summary?: Record<string, string>;
}

export interface SchemeCandidate {
  id: string;
  kind: 'new' | 'update';
  origin: 'discovered' | 'provider' | 'community';
  status: 'pending' | 'approved' | 'rejected';
  trust: 'official' | 'unverified' | 'provider' | 'community';
  scheme: SchemeDraft;
  sources: { url: string; title?: string; trusted?: boolean; seen_at?: string }[];
  flags: string[];
  reports: number;
  diff?: Record<string, [unknown, unknown]>;
  organisation?: string;
  contact?: Record<string, string>;
  proof?: { url: string; name: string } | null;
  report?: { transcript?: string; photo?: string | null; state?: string; district?: string; language?: string };
  created_at: string;
  updated_at?: string;
  reason?: string;
}

export interface LiveScheme extends SchemeDraft {
  code: string;
  origin: string;
  badge: string;
  status: 'active' | 'closed';
  sources: { url: string; title?: string }[];
  last_checked?: string;
  approved_by?: string;
  approved_at?: string;
}

export interface SchemeSource {
  url: string;
  name: string;
  official: boolean;
  status?: string | null;
  error?: string | null;
  last_try?: string | null;
  changed_at?: string | null;
  schemes_found?: number | null;
  disabled?: boolean;
  /** site not reachable from our server: what Google search (through Gemini) found instead */
  via_search?: { at: string; ok: boolean; error?: string | null; google_results: number; found: number } | null;
}

export interface InterviewState {
  current: string | null; // what | when | where | damage | house_detail | crop_detail | animal_detail | documents | name | phone | family
  question: string | null; // in the claim's language
  done: boolean;
  done_message?: string | null;
  asked: Record<string, number>;
  progress: { topic: string; status: 'done' | 'skipped' | 'todo' }[];
}
