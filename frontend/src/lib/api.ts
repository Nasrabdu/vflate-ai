import type {
  ApiKeysStatus,
  ApiProviderId,
  AuthStatus,
  BrowserOcrSubmitIn,
  DocumentOut,
  EnginesResponse,
  ExportOut,
  OcrEngineId,
  OcrMode,
  PageDetail,
  PageOut,
  ProcessingSettings,
  SearchResponse,
  StorageCleanupResult,
  StorageStatus,
  SystemOcrModeStatus,
  TokenUsageSummary,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE !== undefined
    ? process.env.NEXT_PUBLIC_API_BASE.replace(/\/+$/, "")
    : "";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    ...init,
    headers: {
      ...(init?.body && !(init.body instanceof Blob) ? { "Content-Type": "application/json" } : {}),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/api/v1/auth/")) {
      window.dispatchEvent(new Event("vflate:unauthorized"));
    }
    let msg = `خطأ في الخادم (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") msg = data.detail;
      else if (data?.detail) msg = JSON.stringify(data.detail);
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export function pageImageUrl(
  pageId: string,
  kind: "thumb" | "clean_thumb" | "orig" | "clean",
  bust?: string | number
): string {
  const q = bust ? `?v=${bust}` : "";
  return `${API_BASE}/api/v1/pages/${pageId}/image/${kind}${q}`;
}

export function documentCoverUrl(docId: string, bust?: string | number): string {
  const q = bust ? `?v=${bust}` : "";
  return `${API_BASE}/api/v1/documents/${docId}/cover${q}`;
}

export function documentDownloadUrl(docId: string): string {
  return `${API_BASE}/api/v1/documents/${docId}/download`;
}

export function exportDownloadUrl(exportId: string): string {
  return `${API_BASE}/api/v1/exports/${exportId}/download`;
}

export function eventsStreamUrl(docId: string): string {
  return `${API_BASE}/api/v1/documents/${docId}/events`;
}

export const api = {
  getEngines: () => req<EnginesResponse>("/api/v1/engines"),
  listDocuments: () => req<DocumentOut[]>("/api/v1/documents"),
  getDocument: (id: string) => req<DocumentOut>(`/api/v1/documents/${id}`),
  createDocument: (upload_id: string, title: string, settings: ProcessingSettings) =>
    req<DocumentOut>("/api/v1/documents", {
      method: "POST",
      body: JSON.stringify({ upload_id, title, settings }),
    }),
  renameDocument: (id: string, title: string) =>
    req<DocumentOut>(`/api/v1/documents/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  runDocumentOcr: (
    id: string,
    body: {
      ocr_engine?: OcrEngineId;
      scope?: "unrecognized" | "all" | "selected";
      page_ids?: string[];
      re_enhance?: boolean;
      preset?: "book" | "flat" | "photo";
      token_saver?: boolean;
      text_only?: boolean;
      ocr_batch_size?: number;
    }
  ) =>
    req<DocumentOut>(`/api/v1/documents/${id}/run-ocr`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  submitBrowserOcrResults: (id: string, body: BrowserOcrSubmitIn) =>
    req<DocumentOut>(`/api/v1/documents/${id}/browser-ocr-results`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  pauseDocument: (id: string) => req<DocumentOut>(`/api/v1/documents/${id}/pause`, { method: "POST" }),
  resumeDocument: (id: string) => req<DocumentOut>(`/api/v1/documents/${id}/resume`, { method: "POST" }),
  cancelDocument: (id: string) => req<DocumentOut>(`/api/v1/documents/${id}/cancel`, { method: "POST" }),
  retryFailed: (id: string) => req<DocumentOut>(`/api/v1/documents/${id}/retry-failed`, { method: "POST" }),
  rebuildDocument: (id: string) => req<DocumentOut>(`/api/v1/documents/${id}/rebuild`, { method: "POST" }),
  deleteDocument: (id: string) => req<{ deleted: boolean }>(`/api/v1/documents/${id}`, { method: "DELETE" }),

  listPages: (docId: string, status?: string) => {
    const q = new URLSearchParams({ limit: "1000" });
    if (status && status !== "all") q.set("status", status);
    return req<PageOut[]>(`/api/v1/documents/${docId}/pages?${q.toString()}`);
  },
  getPageDetail: (pageId: string) => req<PageDetail>(`/api/v1/pages/${pageId}`),
  patchPage: (pageId: string, body: { rotation?: number; raw_text?: string; deleted?: boolean }) =>
    req<PageOut>(`/api/v1/pages/${pageId}`, { method: "PATCH", body: JSON.stringify(body) }),
  reprocessPage: (pageId: string, overrides: Record<string, unknown>) =>
    req<PageOut>(`/api/v1/pages/${pageId}/reprocess`, { method: "POST", body: JSON.stringify({ overrides }) }),
  cancelPageOcr: (pageId: string) =>
    req<PageOut>(`/api/v1/pages/${pageId}/cancel`, { method: "POST" }),
  batchPages: (docId: string, page_ids: string[], action: "delete" | "rotate_cw") =>
    req<{ updated: number }>(`/api/v1/documents/${docId}/pages/batch`, {
      method: "POST",
      body: JSON.stringify({ page_ids, action }),
    }),

  searchDocument: (docId: string, q: string) =>
    req<SearchResponse>(`/api/v1/documents/${docId}/search?q=${encodeURIComponent(q)}`),

  listExports: (docId: string) => req<ExportOut[]>(`/api/v1/documents/${docId}/exports`),
  createExport: (docId: string, format: ExportOut["format"], quality: "small" | "balanced" | "high" = "balanced") =>
    req<ExportOut>(`/api/v1/documents/${docId}/exports`, {
      method: "POST",
      body: JSON.stringify({ format, quality }),
    }),

  getUsage: (documentId?: string, limit = 30) => {
    const q = new URLSearchParams({ limit: String(limit) });
    if (documentId) q.set("document_id", documentId);
    return req<TokenUsageSummary>(`/api/v1/usage?${q.toString()}`);
  },
  updateTokenBudget: (budget: number) =>
    req<TokenUsageSummary>("/api/v1/usage/budget", {
      method: "PATCH",
      body: JSON.stringify({ budget }),
    }),
  resetTokenUsage: () => req<TokenUsageSummary>("/api/v1/usage/reset", { method: "POST" }),

  getApiKeys: () => req<ApiKeysStatus>("/api/v1/api-keys"),
  saveApiKey: (
    provider: ApiProviderId,
    body: { api_key?: string; model?: string; endpoint?: string; verify?: boolean }
  ) =>
    req<ApiKeysStatus>(`/api/v1/api-keys/${provider}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  testApiKey: (
    provider: ApiProviderId,
    body?: { api_key?: string; model?: string; endpoint?: string }
  ) =>
    req<{ ok: boolean; message: string; model?: string }>(`/api/v1/api-keys/${provider}/test`, {
      method: "POST",
      body: JSON.stringify(body || {}),
    }),
  deleteApiKey: (provider: ApiProviderId) =>
    req<ApiKeysStatus>(`/api/v1/api-keys/${provider}`, { method: "DELETE" }),

  getStorageStatus: () => req<StorageStatus>("/api/v1/storage/status"),
  cleanupStorage: () => req<StorageCleanupResult>("/api/v1/storage/cleanup", { method: "POST" }),

  getOcrMode: () => req<SystemOcrModeStatus>("/api/v1/system/ocr-mode"),
  setOcrMode: (mode: OcrMode) =>
    req<SystemOcrModeStatus>("/api/v1/system/ocr-mode", {
      method: "PUT",
      body: JSON.stringify({ mode }),
    }),
  rotateRemoteGpuToken: () =>
    req<{ token: string; status: SystemOcrModeStatus }>("/api/v1/system/remote-gpu-token/rotate", {
      method: "POST",
    }),

  getAuthStatus: () => req<AuthStatus>("/api/v1/auth/status"),
  login: (username: string, password: string) =>
    req<{ ok: boolean; username: string }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => req<{ ok: boolean }>("/api/v1/auth/logout", { method: "POST" }),
  changePassword: (body: { current_password: string; new_username?: string; new_password: string }) =>
    req<{ ok: boolean; username: string; message: string }>("/api/v1/auth/change-password", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};

class HttpUploadError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.status = status;
  }
}

function xhrUpload<T>(
  path: string,
  method: "POST" | "PUT",
  body: Blob | FormData,
  onUploadBytes?: (loaded: number, total: number) => void,
  signal?: AbortSignal
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    if (signal?.aborted) {
      reject(new Error("تم إلغاء الرفع"));
      return;
    }
    const xhr = new XMLHttpRequest();
    xhr.open(method, `${API_BASE}${path}`, true);
    xhr.withCredentials = true;

    const onAbort = () => {
      xhr.abort();
      reject(new Error("تم إلغاء الرفع"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });

    const cleanup = () => {
      signal?.removeEventListener("abort", onAbort);
    };

    xhr.upload.onprogress = (ev) => {
      if (onUploadBytes) {
        onUploadBytes(ev.loaded, ev.lengthComputable ? ev.total : 0);
      }
    };

    xhr.onload = () => {
      cleanup();
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as T);
        } catch {
          resolve({} as T);
        }
        return;
      }
      if (xhr.status === 401 && typeof window !== "undefined" && !path.startsWith("/api/v1/auth/")) {
        window.dispatchEvent(new Event("vflate:unauthorized"));
      }
      let msg = `خطأ في الخادم (${xhr.status})`;
      try {
        const data = JSON.parse(xhr.responseText);
        if (typeof data?.detail === "string") msg = data.detail;
        else if (data?.detail) msg = JSON.stringify(data.detail);
      } catch {
        // ignore non-json error body
      }
      reject(new HttpUploadError(msg, xhr.status));
    };

    xhr.onerror = () => {
      cleanup();
      reject(new Error("تعذّر الاتصال بالخادم أثناء الرفع"));
    };

    xhr.onabort = () => {
      cleanup();
      reject(new Error("تم إلغاء الرفع"));
    };

    xhr.send(body);
  });
}

export type UploadProgressCallback = (
  pct: number,
  uploadedBytes: number,
  totalBytes: number,
  speedBps?: number
) => void;

/**
 * Parallel resumable chunked PDF upload with real-time byte-level XHR progress & auto-retries.
 * Uses 4 concurrent chunk streams (adaptive 1–4 MB chunks) so mobile/WAN uploads saturate uplink cleanly.
 */
export async function uploadPdfChunked(
  file: File,
  onProgress?: UploadProgressCallback,
  signal?: AbortSignal
): Promise<{ upload_id: string; page_count: number }> {
  const init = await req<{ upload_id: string; chunk_size: number; total_chunks: number }>("/api/v1/uploads/init", {
    method: "POST",
    body: JSON.stringify({ filename: file.name, size_bytes: file.size }),
    signal,
  });

  const totalBytes = Math.max(1, file.size);
  const chunkLoaded = new Array<number>(init.total_chunks).fill(0);
  const startedAt = performance.now();
  let lastEmit = 0;

  const emitProgress = (force = false) => {
    const now = performance.now();
    if (!force && now - lastEmit < 60) return;
    lastEmit = now;
    let sum = 0;
    for (let k = 0; k < chunkLoaded.length; k++) sum += chunkLoaded[k];
    const clamped = Math.min(totalBytes, sum);
    const elapsedSec = Math.max(0.15, (now - startedAt) / 1000);
    const speedBps = clamped / elapsedSec;
    const pct = Math.min(97, Math.max(1, Math.round((clamped / totalBytes) * 97)));
    onProgress?.(pct, clamped, totalBytes, speedBps);
  };

  let nextIndex = 0;
  let fatalErr: unknown = null;
  const poolCtrl = new AbortController();
  const forwardAbort = () => poolCtrl.abort();
  signal?.addEventListener("abort", forwardAbort, { once: true });

  const uploadOneChunk = async (idx: number) => {
    const start = idx * init.chunk_size;
    const end = Math.min(file.size, start + init.chunk_size);
    const slice = file.slice(start, end);
    const expectedLen = end - start;

    let lastErr: unknown = null;
    for (let attempt = 0; attempt < 3; attempt++) {
      if (poolCtrl.signal.aborted) throw new Error("تم إلغاء الرفع");
      try {
        await xhrUpload<{ received: number; total: number }>(
          `/api/v1/uploads/${init.upload_id}/chunks/${idx}`,
          "PUT",
          slice,
          (loaded) => {
            chunkLoaded[idx] = Math.min(expectedLen, loaded);
            emitProgress(false);
          },
          poolCtrl.signal
        );
        chunkLoaded[idx] = expectedLen;
        emitProgress(true);
        return;
      } catch (e) {
        lastErr = e;
        chunkLoaded[idx] = 0;
        if (poolCtrl.signal.aborted || signal?.aborted) throw e;
        // Do not retry permanent 4xx errors (e.g. invalid PDF header or size limit)
        if (e instanceof HttpUploadError && e.status && e.status >= 400 && e.status < 500 && e.status !== 408 && e.status !== 429) {
          throw e;
        }
        await new Promise((r) => setTimeout(r, 400 * (attempt + 1)));
      }
    }
    throw lastErr;
  };

  const concurrency = Math.min(4, Math.max(1, init.total_chunks));
  const workers = Array.from({ length: concurrency }, async () => {
    while (!fatalErr && !poolCtrl.signal.aborted) {
      const idx = nextIndex++;
      if (idx >= init.total_chunks) break;
      try {
        await uploadOneChunk(idx);
      } catch (e) {
        if (!fatalErr) {
          fatalErr = e;
          poolCtrl.abort();
        }
        break;
      }
    }
  });

  try {
    await Promise.all(workers);
  } finally {
    signal?.removeEventListener("abort", forwardAbort);
  }
  if (fatalErr) throw fatalErr;
  if (signal?.aborted) throw new Error("تم إلغاء الرفع");

  onProgress?.(98, file.size, file.size);
  const done = await req<{ upload_id: string; page_count: number }>(
    `/api/v1/uploads/${init.upload_id}/complete`,
    { method: "POST", signal }
  );
  onProgress?.(100, file.size, file.size);
  return done;
}

const DIRECT_IMPORT_MAX_BYTES = 4 * 1024 * 1024; // 4 MB single-request fast path

/**
 * Fastest end-to-end PDF import:
 * - Client-side instant %PDF- validation (<1ms)
 * - Single-request direct multipart XHR for <= 4 MB PDFs (1 HTTP round-trip)
 * - 4-way parallel adaptive chunked XHR upload for > 4 MB PDFs (up to 1 GB)
 */
export async function fastImportPdf(
  file: File,
  title: string,
  settings: ProcessingSettings,
  onProgress?: UploadProgressCallback,
  signal?: AbortSignal
): Promise<DocumentOut> {
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    throw new Error("يُرجى اختيار ملف بصيغة PDF فقط.");
  }
  // Instant client-side magic header check before sending any network bytes
  try {
    const head = await file.slice(0, 5).text();
    if (!head.startsWith("%PDF-")) {
      throw new Error("الملف ليس PDF صالحاً");
    }
  } catch (e) {
    if (e instanceof Error && e.message === "الملف ليس PDF صالحاً") throw e;
  }

  if (file.size <= DIRECT_IMPORT_MAX_BYTES) {
    const fd = new FormData();
    fd.append("file", file, file.name);
    fd.append("title", title);
    fd.append("settings_json", JSON.stringify(settings));
    const startedAt = performance.now();
    const doc = await xhrUpload<DocumentOut>(
      "/api/v1/documents/quick-import",
      "POST",
      fd,
      (loaded, total) => {
        const denom = Math.max(1, total || file.size);
        const elapsedSec = Math.max(0.1, (performance.now() - startedAt) / 1000);
        const pct = Math.min(98, Math.max(1, Math.round((loaded / denom) * 98)));
        onProgress?.(pct, Math.min(file.size, loaded), file.size, loaded / elapsedSec);
      },
      signal
    );
    onProgress?.(100, file.size, file.size);
    return doc;
  }

  const up = await uploadPdfChunked(file, onProgress, signal);
  return api.createDocument(up.upload_id, title, settings);
}

export function formatSpeed(bytesPerSec?: number): string {
  if (!bytesPerSec || !Number.isFinite(bytesPerSec) || bytesPerSec <= 0) return "";
  return `${formatBytes(bytesPerSec)}/ث`;
}

export function formatBytes(bytes: number): string {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = bytes;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export function formatEta(seconds: number | null): string {
  if (seconds === null || seconds < 0) return "جاري التقدير...";
  if (seconds < 60) return `${seconds} ثانية`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  if (m < 60) return `${m} د ${s} ث`;
  const h = Math.floor(m / 60);
  return `${h} س ${m % 60} د`;
}

export function formatTimeRemaining(expiresAt?: string | null): { text: string; urgent: boolean } | null {
  if (!expiresAt) return null;
  const iso = /[zZ]|[+-]\d{2}:\d{2}$/.test(expiresAt) ? expiresAt : `${expiresAt}Z`;
  const targetMs = Date.parse(iso);
  if (!Number.isFinite(targetMs)) return null;
  const diffMs = targetMs - Date.now();
  if (diffMs <= 0) return { text: "قيد الحذف التلقائي", urgent: true };
  const totalHours = Math.ceil(diffMs / (1000 * 60 * 60));
  if (totalHours <= 1) return { text: "أقل من ساعة", urgent: true };
  if (totalHours < 24) return { text: `${totalHours} س متبقية`, urgent: totalHours <= 6 };
  const days = Math.floor(totalHours / 24);
  const remH = totalHours % 24;
  if (remH === 0) {
    return { text: days === 1 ? "يوم واحد متبقٍ" : days === 2 ? "يومان متبقيان" : `${days} أيام`, urgent: false };
  }
  const dayLabel = days === 1 ? "يوم" : days === 2 ? "يومان" : `${days} أيام`;
  return { text: `${dayLabel} و${remH} س`, urgent: false };
}
