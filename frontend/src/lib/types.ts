export type OcrEngineId =
  | "surya"
  | "qari_hybrid"
  | "gemini_browser"
  | "mistral_ocr"
  | "openrouter"
  | "google_vision"
  | "azure_read"
  | "gemini_hybrid";

export type ColorMode = "original" | "color" | "gray" | "bw";
export type PresetId = "book" | "flat" | "photo" | "custom";
export type SplitSpreadsMode = "auto" | "off" | "force";

export interface ProcessingSettings {
  preset: PresetId;
  color_mode: ColorMode;
  split_spreads: SplitSpreadsMode;
  rtl_order: boolean;
  auto_crop: boolean;
  dewarp: boolean;
  deskew: boolean;
  remove_shadows: boolean;
  clean_borders: boolean;
  ocr_engine: OcrEngineId;
  languages: string[];
  keep_digital_pages: boolean;
  auto_ocr?: boolean;
  token_saver?: boolean;
  text_only?: boolean;
  ocr_batch_size?: number;
}

export type OcrMode = "cloud_only" | "hybrid";

export interface RemoteGpuWorker {
  worker_id: string;
  hostname: string;
  gpu_name: string;
  engines: OcrEngineId[];
  tasks_completed: number;
  last_seen_seconds_ago: number;
}

export interface SystemOcrModeStatus {
  mode: OcrMode;
  env_default: OcrMode;
  local_gpu: {
    surya: boolean;
    qari_hybrid: boolean;
    cuda: boolean;
    gpu_name: string | null;
  };
  remote_gpu: {
    connected: boolean;
    workers: RemoteGpuWorker[];
    token_configured: boolean;
    token_source: "saved" | "env" | "none";
    masked_token: string;
    token_updated_at: string | null;
  };
}

export interface EngineInfo {
  id: OcrEngineId;
  name: string;
  kind: "local" | "cloud" | "browser";
  available: boolean;
  via_remote?: boolean;
  description: string;
}

export interface EnginesResponse {
  ocr_mode?: OcrMode;
  limits: { max_pages: number; max_upload_mb: number; retention_hours?: number };
  hardware?: {
    cuda: boolean;
    gpu_name: string | null;
    remote_gpu_connected?: boolean;
    remote_workers?: RemoteGpuWorker[];
  };
  engines: EngineInfo[];
}

export interface DocumentOut {
  id: string;
  title: string;
  status:
    | "queued"
    | "ingesting"
    | "ready"
    | "processing"
    | "paused"
    | "assembling"
    | "completed"
    | "completed_with_errors"
    | "failed"
    | "cancelled";
  source_page_count: number;
  total_pages: number;
  done_pages: number;
  failed_pages: number;
  progress: number;
  eta_seconds: number | null;
  settings: Partial<ProcessingSettings>;
  output_ready: boolean;
  output_size_bytes: number;
  source_size_bytes: number;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  expires_at?: string | null;
  stage_counts: Record<string, number>;
  cover_page_id?: string | null;
  ocr_done_pages?: number;
}

export interface PageOut {
  id: string;
  index: number;
  source_index: number;
  sub_index: number;
  split_side: "right" | "left" | null;
  status: "imported" | "pending" | "processing" | "ocr_pending" | "ocr" | "enhanced" | "done" | "failed" | "skipped";
  page_type: "digital" | "scanned" | "blank" | "unknown";
  width_px: number;
  height_px: number;
  rotation: number;
  avg_confidence: number | null;
  ocr_engine: string | null;
  text_edited: boolean;
  error: string | null;
  has_clean: boolean;
  has_text: boolean;
  text_preview: string;
}

export interface OcrWord {
  text: string;
  bbox: [number, number, number, number];
  confidence: number;
}

export interface OcrLine {
  text: string;
  bbox: [number, number, number, number];
  confidence: number;
  rtl: boolean;
  words: OcrWord[];
}

export interface PageDetail extends PageOut {
  raw_text: string;
  lines: OcrLine[];
  overrides: Record<string, unknown>;
  timings: Record<string, number>;
}

export interface SearchHit {
  page_id: string;
  page_number: number;
  matches: number;
  snippet: string;
  boxes: [number, number, number, number][];
}

export interface SearchResponse {
  query: string;
  total: number;
  results: SearchHit[];
}

export interface ExportOut {
  id: string;
  format: "pdf" | "txt" | "md" | "docx" | "json";
  status: "pending" | "running" | "done" | "failed";
  size_bytes: number;
  error: string | null;
  created_at: string;
}

export interface LogEvent {
  id: number;
  kind: string;
  level: string;
  message: string;
  page_id?: string | null;
  data?: Record<string, unknown>;
}

export interface TokenUsageEntry {
  id: number;
  document_id: string | null;
  document_title: string;
  page_id: string | null;
  page_number: number;
  engine: string;
  model: string;
  prompt_tokens: number;
  output_tokens: number;
  thoughts_tokens: number;
  total_tokens: number;
  created_at: string;
}

export interface TokenUsageSummary {
  budget: number;
  total_used: number;
  remaining: number;
  used_pct: number;
  total_ops: number;
  document_used: number;
  document_ops: number;
  last_operation: TokenUsageEntry | null;
  recent: TokenUsageEntry[];
}

export type ApiProviderId = "gemini_browser" | "mistral_ocr" | "openrouter" | "gemini" | "google_vision" | "azure_read";

export interface BrowserOcrLineIn {
  text: string;
  bbox?: [number, number, number, number] | null;
  confidence?: number;
}

export interface BrowserOcrPageResultIn {
  page_id: string;
  lines: BrowserOcrLineIn[];
  raw_text?: string | null;
  model: string;
  prompt_tokens: number;
  output_tokens: number;
  thoughts_tokens: number;
  total_tokens: number;
  elapsed_s: number;
  skipped_blank?: boolean;
}

export interface BrowserOcrSubmitIn {
  results: BrowserOcrPageResultIn[];
  finalize?: boolean;
}

export interface ApiProviderStatus {
  configured: boolean;
  source: "saved" | "env" | "none";
  masked_key: string;
  model?: string;
  endpoint?: string;
  updated_at: string | null;
}

export interface ApiKeysStatus {
  encrypted_at_rest: boolean;
  encryption_alg: string;
  gemini_models: { id: string; label: string }[];
  mistral_models?: { id: string; label: string }[];
  openrouter_models?: { id: string; label: string }[];
  providers: Record<ApiProviderId, ApiProviderStatus>;
}

export interface StorageStatus {
  retention_hours: number;
  retention_days: number;
  total_bytes: number;
  document_count: number;
  next_expiry_at: string | null;
}

export interface AuthStatus {
  auth_enabled: boolean;
  authenticated: boolean;
  username: string | null;
  configured: boolean;
}

export interface StorageCleanupResult {
  deleted_documents: number;
  deleted_uploads: number;
  deleted_orphans: number;
  freed_bytes: number;
  retention_hours: number;
  status: StorageStatus;
}
