export type ConnectionState = 'connected' | 'connecting' | 'disconnected' | 'error';

export type BackendSupervisorStatus = 'starting' | 'ready' | 'stopping' | 'stopped' | 'failed';

export interface BackendStatusInfo {
  status: BackendSupervisorStatus;
  host: string;
  port: number;
  pid: number | null;
  managed: boolean;
  error: string | null;
  uptime_seconds: number | null;
}

export interface AppPreferences {
  minimize_to_tray: boolean;
  run_on_startup: boolean;
}

export type ModelStatus =
  | 'not_downloaded'
  | 'download_incomplete'
  | 'downloaded'
  | 'loading'
  | 'ready'
  | 'failed';

export interface ModelAssetInfo {
  name: string;
  category: string;
  purpose: string;
  required: boolean;
  status: ModelStatus;
  file_present: boolean;
  loaded_in_memory: boolean;
  path: string | null;
  size_bytes: number | null;
  approx_required_bytes: number;
  error: string | null;
}

export interface DownloadProgressInfo {
  active: boolean;
  model_category: string | null;
  status: string;
  progress_percent: number;
  downloaded_bytes: number;
  total_bytes: number;
  speed_bytes_sec: number;
  error: string | null;
}

export interface SystemModelsResponse {
  models_dir: string;
  total_disk_space_bytes: number;
  free_disk_space_bytes: number;
  all_ready: boolean;
  required_ready: boolean;
  download_job: DownloadProgressInfo;
  models: ModelAssetInfo[];
}

export interface SystemInfoResponse {
  app_name: string;
  version: string;
  environment: string;
  platform: string;
  os_label: string;
  data_dir: string;
  models_dir: string;
  audio_backend_label: string;
  audio_isolation_hint: string;
  notification_label: string;
  simulator_enabled: boolean;
}

export interface HealthResponse {
  status: string;
  app: string;
  version: string;
  environment: string;
  uptime_seconds: number;
  active_websockets: number;
}

export interface WsMessagePayload {
  [key: string]: any;
}

export interface WebSocketMessage {
  type: string;
  payload?: WsMessagePayload;
}

export interface LogEntry {
  id: string;
  timestamp: string;
  direction: 'in' | 'out' | 'sys';
  type: string;
  details?: any;
}

export type StreamState = 'idle' | 'starting' | 'running' | 'stopping' | 'stopped' | 'error';

export interface AudioDeviceInfo {
  id: string;
  name: string;
  channels: number;
  is_default: boolean;
  is_loopback: boolean;
}

export interface AudioDeviceListResponse {
  microphones: AudioDeviceInfo[];
  speakers: AudioDeviceInfo[];
  default_microphone_id?: string | null;
  default_speaker_id?: string | null;
}

export interface StreamStatus {
  state: StreamState;
  device_id?: string | null;
  device_name?: string | null;
  sample_rate: number;
  channels: number;
  error?: string | null;
}

export interface AudioStatusResponse {
  active: boolean;
  microphone: StreamStatus;
  system_audio: StreamStatus;
}

export interface AudioLevelData {
  rms: number;
  peak: number;
  db: number;
}

export interface AudioLevelPayload {
  microphone: AudioLevelData;
  system_audio: AudioLevelData;
  timestamp: number;
}

export type TranscriptionState = 'stopped' | 'initializing' | 'running' | 'error';

export interface StreamTranscriptionStatus {
  state: TranscriptionState;
  source: string;
  model: string;
  language?: string | null;
  error?: string | null;
}

export interface TranscriptionStatusResponse {
  active: boolean;
  microphone: StreamTranscriptionStatus;
  system_audio: StreamTranscriptionStatus;
  model_size: string;
  device: string;
  compute_type: string;
}

export interface TranscriptSegment {
  id: string;
  text: string;
  source: 'microphone' | 'system_audio' | string;
  start_time: number;
  end_time: number;
  created_at: number;
  duration: number;
  language?: string | null;
  confidence?: number | null;
  status: 'interim' | 'final';
  speaker_id?: string | null;
  speaker_display_name?: string | null;
  speaker_confidence?: number | null;
  attribution_status?: 'assigned' | 'unassigned' | 'manual' | string;
  bookmarked?: boolean;
  words?: WordToken[] | null;
}

export interface WordToken {
  word: string;
  start: number;
  end: number;
  probability: number;
  speaker_id?: string;
  speaker_display_name?: string;
}

export interface Speaker {
  id: string;
  display_name: string;
  is_local_user: boolean;
  first_seen: number;
  last_seen: number;
  total_duration: number;
  segment_count: number;
  attribution_method: string;
}

export interface DiarizationMetrics {
  active_speakers: number;
  total_embeddings_extracted: number;
  avg_inference_ms: number;
  last_inference_ms: number;
}

export interface DiarizationStatusResponse {
  active: boolean;
  speakers: Speaker[];
  total_speakers: number;
  metrics: DiarizationMetrics;
}

export interface TranscriptionMetrics {
  source: string;
  segments_processed: number;
  audio_seconds_processed: number;
  avg_latency_ms: number;
  last_latency_ms: number;
  queue_backlog: number;
  dropped_chunks: number;
}

export interface TranscriptionMetricsPayload {
  microphone: TranscriptionMetrics;
  system_audio: TranscriptionMetrics;
  timestamp: number;
}

// Phase 4 Conversation Intelligence Types

export type AddresseeType = 'user' | 'specific_speaker' | 'group' | 'unknown';

export interface Addressee {
  type: AddresseeType;
  speaker_id?: string | null;
  display_name: string;
  confidence: number;
  evidence_text?: string | null;
}

export type TaskStatus =
  | 'proposed'
  | 'assigned'
  | 'accepted'
  | 'declined'
  | 'completed'
  | 'cancelled'
  | 'uncertain';

export interface ExtractedTask {
  task_id: string;
  title: string;
  description: string;
  assigned_to: Addressee;
  assigned_by: string;
  assigned_by_name: string;
  deadline_text?: string | null;
  normalized_deadline?: string | null;
  status: TaskStatus;
  confidence: number;
  evidence_segment_ids: string[];
  created_at: number;
  last_updated_at: number;
}

export type QuestionType =
  | 'direct_to_user'
  | 'direct_to_other'
  | 'group'
  | 'rhetorical'
  | 'clarification'
  | 'unknown';

export interface ExtractedQuestion {
  question_id: string;
  text: string;
  speaker_id: string;
  speaker_name: string;
  addressee: Addressee;
  question_type: QuestionType;
  requires_response: boolean;
  is_answered: boolean;
  answer_text?: string | null;
  answering_speaker_id?: string | null;
  confidence: number;
  evidence_segment_ids: string[];
  created_at: number;
}

export interface ConversationDecision {
  decision_id: string;
  text: string;
  summary: string;
  speaker_id: string;
  speaker_name: string;
  confidence: number;
  evidence_segment_ids: string[];
  created_at: number;
}

export interface ConversationTopic {
  topic_id: string;
  title: string;
  summary: string;
  keywords: string[];
  active: boolean;
  segment_ids: string[];
  created_at: number;
  updated_at: number;
}

export interface UserProfileConfig {
  preferred_name: string;
  aliases: string[];
  recognition_aliases?: string[];
  watchlist_keywords?: string[];
  local_speaker_id: string;
}

export interface IntelligenceStatusResponse {
  active: boolean;
  total_tasks: number;
  active_tasks: number;
  total_questions: number;
  unanswered_questions: number;
  active_topics: number;
  total_decisions?: number;
  bookmarked_segments?: number;
  user_profile: UserProfileConfig;
}

// --- Phase 5: Attention Detection & Prioritization ---

export type PriorityLevel = 'critical' | 'high' | 'medium' | 'low';

export type NotificationRecommendation =
  | 'immediate'
  | 'delayed'
  | 'digest'
  | 'silent'
  | 'suppress';

export type AttentionEventType =
  | 'direct_address'
  | 'direct_question'
  | 'task_assigned'
  | 'task_accepted'
  | 'task_declined'
  | 'deadline_change'
  | 'unanswered_question'
  | 'keyword_match'
  | 'general_insight';

export type NotificationStatus =
  | 'pending'
  | 'recommended'
  | 'notified'
  | 'acknowledged'
  | 'dismissed'
  | 'suppressed'
  | 'digested'
  | 'failed';

export interface AttentionEvent {
  attention_event_id: string;
  source_event_id: string;
  spoken_text?: string | null;
  context_snippet?: string | null;
  score_breakdown?: string[];
  matched_keyword?: string | null;
  event_type: AttentionEventType;
  title: string;
  description: string;
  priority: PriorityLevel;
  score: number;
  requires_attention: boolean;
  notification_recommendation: NotificationRecommendation;
  notification_reason: string;
  speaker_id: string;
  speaker_name: string;
  addressee: Addressee;
  task_id?: string | null;
  question_id?: string | null;
  evidence_segment_ids: string[];
  created_at: number;
  updated_at: number;
  acknowledged: boolean;
  feedback?: 'helpful' | 'false_positive' | null;
  snoozed_until?: number | null;
  notification_status: NotificationStatus;
  delivery_attempted_at?: number | null;
  delivered_at?: number | null;
  delivery_error?: string | null;
  native_notification_id?: number | null;
}

export interface AttentionPreferences {
  alert_on_direct_questions: boolean;
  alert_on_assigned_tasks: boolean;
  alert_on_deadline_changes: boolean;
  alert_on_unanswered_questions: boolean;
  alert_on_commitments: boolean;
  alert_on_watchlist_keywords?: boolean;
  allow_medium_priority_alerts: boolean;
  cooldown_seconds: number;
  enable_digest_mode: boolean;
  enable_native_notifications: boolean;
  quiet_mode: boolean;
  quiet_mode_override_critical: boolean;
  notification_sound: boolean;
  reply_window_seconds: number;
  suppress_on_local_speech: boolean;
  show_popup_details: boolean;
  critical_threshold: number;
  high_threshold: number;
  medium_threshold: number;
}

export interface AttentionStatusResponse {
  active: boolean;
  total_events: number;
  critical_events: number;
  high_events: number;
  medium_events: number;
  low_events: number;
  pending_notifications: number;
  acknowledged_events: number;
  preferences: AttentionPreferences;
}

export interface NotificationStatusResponse {
  active: boolean;
  native_notifications_enabled: boolean;
  quiet_mode: boolean;
  total_delivered: number;
  total_failed: number;
  pending_delivery: number;
}

export interface AttentionSummary {
  generated_at: number;
  direct_questions_count: number;
  assigned_tasks_count: number;
  upcoming_deadlines: string[];
  key_developments: string[];
  open_action_items: Array<{
    task_id: string;
    title: string;
    description: string;
    deadline_text?: string | null;
    status: string;
    assigned_by: string;
  }>;
}

export interface SpeakerTalkTime {
  speaker_id: string;
  display_name: string;
  is_local_user: boolean;
  duration_seconds: number;
  turn_count: number;
  share_percent: number;
}

export interface QualityMetrics {
  total_evaluated: number;
  total_surfaced: number;
  acknowledged: number;
  dismissed: number;
  snoozed: number;
  helpful_feedback: number;
  false_positives: number;
  false_positive_rate_pct: number;
  avg_alert_score: number;
}

export interface SessionRecap {
  generated_at: number;
  total_segments: number;
  total_talk_seconds: number;
  speaker_talk_time: SpeakerTalkTime[];
  bookmarks: TranscriptSegment[];
  tasks: ExtractedTask[];
  decisions: ConversationDecision[];
  topics: ConversationTopic[];
  questions: ExtractedQuestion[];
  direct_questions_total: number;
  direct_questions_answered: number;
  direct_questions_open: number;
  quality_metrics: QualityMetrics;
}

export interface SimulationLine {
  speaker_id: string;
  speaker_name: string;
  source: 'system_audio' | 'microphone';
  duration: number;
  text: string;
}

export interface SimulationScenario {
  id: string;
  title: string;
  description: string;
  lines: SimulationLine[];
}

export interface SimulationScenariosResponse {
  active_name: string;
  profile_configured: boolean;
  scenarios: SimulationScenario[];
}

export interface AIProviderPreset {
  id: string;
  label: string;
  base_url: string;
  model: string;
  transcription_model: string;
}

export interface AIConfigPublic {
  enabled: boolean;
  provider: string;
  base_url: string;
  model: string;
  transcription_model: string;
  reasoning_effort: 'low' | 'medium' | 'high';
  has_api_key: boolean;
  using_env_key: boolean;
  api_key_hint: string;
  enable_catch_me_up: boolean;
  enable_reply_coach: boolean;
  enable_executive_recap: boolean;
  enable_alert_refinement: boolean;
  enable_cloud_transcription: boolean;
  total_requests: number;
  avg_latency_ms: number;
  last_error?: string | null;
  presets: AIProviderPreset[];
}

export interface CatchMeUpResponse {
  engine: 'llm' | 'local';
  model: string;
  latency_ms: number;
  headline: string;
  bullets: string[];
  waiting_on_you: boolean;
  current_speaker: string;
  suggested_focus: string;
  segment_count: number;
  fallback_reason?: string | null;
}

export interface ReplySuggestion {
  label: string;
  text: string;
}

export interface SuggestReplyResponse {
  engine: 'llm' | 'local';
  model: string;
  latency_ms: number;
  replies: ReplySuggestion[];
  key_point: string;
}

export interface ExecutiveRecapResponse {
  engine: 'llm' | 'local';
  model: string;
  latency_ms: number;
  headline: string;
  highlights: string[];
  risks: string[];
  slack_post: string;
  email_subject: string;
  email_body: string;
}

