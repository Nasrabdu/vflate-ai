/**
 * Client-Side Direct Gemini OCR Engine ("Gemini مباشر من جهازك").
 *
 * Calls Google's official CORS-enabled Gemini REST API directly from the user's
 * phone or computer browser using the user's own API key (stored locally on the
 * device only, never sent to the Vflate VPS), then submits the extracted OCR
 * lines + bounding boxes + token stats back to Vflate for library storage,
 * full-text search, exports, and searchable PDF assembly.
 */

import { api, pageImageUrl } from "./api";
import type { BrowserOcrLineIn, BrowserOcrPageResultIn, DocumentOut, EngineInfo } from "./types";

const LS_KEY = "vflate_browser_gemini_api_key_v1";
const LS_MODEL = "vflate_browser_gemini_model_v1";
export const BROWSER_GEMINI_EVENT = "vflate:browser-gemini-updated";

export const DEFAULT_BROWSER_GEMINI_MODEL = "gemini-3.5-flash-lite";

export const BROWSER_GEMINI_MODELS: { id: string; label: string }[] = [
  { id: "gemini-3.5-flash-lite", label: "Gemini 3.5 Flash Lite (مجاني، الأسرع والأوفر توكن)" },
  { id: "gemini-3.1-flash-lite", label: "Gemini 3.1 Flash Lite (احتياطي سريع)" },
  { id: "gemini-2.5-flash", label: "Gemini 2.5 Flash (مستقر)" },
  { id: "gemini-2.5-flash-lite", label: "Gemini 2.5 Flash Lite (خفيف جداً)" },
  { id: "gemini-3.5-flash", label: "Gemini 3.5 Flash (أعلى دقة للخطوط الصعبة)" },
];

export function getBrowserGeminiKey(): string {
  if (typeof window === "undefined") return "";
  try {
    return (localStorage.getItem(LS_KEY) || "").trim();
  } catch {
    return "";
  }
}

export function setBrowserGeminiKey(key: string): void {
  if (typeof window === "undefined") return;
  const trimmed = key.trim();
  try {
    if (trimmed) localStorage.setItem(LS_KEY, trimmed);
    else localStorage.removeItem(LS_KEY);
    window.dispatchEvent(new Event(BROWSER_GEMINI_EVENT));
  } catch {
    // ignore storage quota errors
  }
}

export function clearBrowserGeminiKey(): void {
  setBrowserGeminiKey("");
}

export function getBrowserGeminiModel(): string {
  if (typeof window === "undefined") return DEFAULT_BROWSER_GEMINI_MODEL;
  try {
    return (localStorage.getItem(LS_MODEL) || DEFAULT_BROWSER_GEMINI_MODEL).trim() || DEFAULT_BROWSER_GEMINI_MODEL;
  } catch {
    return DEFAULT_BROWSER_GEMINI_MODEL;
  }
}

export function setBrowserGeminiModel(model: string): void {
  if (typeof window === "undefined") return;
  const clean = model.trim() || DEFAULT_BROWSER_GEMINI_MODEL;
  try {
    localStorage.setItem(LS_MODEL, clean);
    window.dispatchEvent(new Event(BROWSER_GEMINI_EVENT));
  } catch {
    // ignore
  }
}

export function isBrowserGeminiConfigured(): boolean {
  return Boolean(getBrowserGeminiKey());
}

export function maskBrowserGeminiKey(key: string): string {
  const s = (key || "").trim();
  if (!s) return "";
  if (s.length <= 8) return "*".repeat(s.length);
  return `${s.slice(0, 5)}••••${s.slice(-4)}`;
}

/** Merge live browser-local availability into the engine list returned by /api/v1/engines. */
export function hydrateBrowserEngines(engines: EngineInfo[]): EngineInfo[] {
  const ready = isBrowserGeminiConfigured();
  return engines.map((e) => (e.id === "gemini_browser" ? { ...e, available: ready } : e));
}

function modelCandidates(model: string): string[] {
  const mdl = (model || DEFAULT_BROWSER_GEMINI_MODEL).trim();
  const out = [mdl];
  const fallbackMap: Record<string, string[]> = {
    "gemini-3.5-flash-lite": ["gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-2.5-flash-lite"],
    "gemini-3.1-flash-lite": ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-2.5-flash-lite"],
    "gemini-3.5-flash": ["gemini-3.5-flash-lite", "gemini-2.5-flash"],
    "gemini-2.5-flash": ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite"],
    "gemini-2.5-flash-lite": ["gemini-3.5-flash-lite", "gemini-2.5-flash"],
  };
  for (const cand of fallbackMap[mdl] || ["gemini-3.5-flash-lite", "gemini-2.5-flash"]) {
    if (!out.includes(cand)) out.push(cand);
  }
  return out;
}

function endpointUrls(model: string, method: "countTokens" | "generateContent"): [string, string][] {
  return [
    ["aistudio", `https://generativelanguage.googleapis.com/v1beta/models/${model}:${method}`],
    ["vertex", `https://aiplatform.googleapis.com/v1/publishers/google/models/${model}:${method}`],
  ];
}

function extractGoogleError(bodyText: string, apiKey: string): string {
  let msg = "";
  try {
    const parsed = JSON.parse(bodyText);
    if (typeof parsed?.error?.message === "string") {
      msg = parsed.error.message;
    }
  } catch {
    msg = (bodyText || "").slice(0, 240);
  }
  if (apiKey && msg.includes(apiKey)) {
    msg = msg.split(apiKey).join("***");
  }
  return msg.trim().slice(0, 260);
}

/** Test a Gemini API key directly from this browser using 0-token countTokens. */
export async function testBrowserGeminiKey(
  keyOverride?: string,
  modelOverride?: string
): Promise<{ ok: boolean; message: string; model?: string }> {
  const apiKey = (keyOverride ?? getBrowserGeminiKey()).trim();
  if (!apiKey) {
    return { ok: false, message: "يرجى إدخال مفتاح Gemini API أولاً." };
  }
  const requestedModel = (modelOverride || getBrowserGeminiModel()).trim();
  const cands = modelCandidates(requestedModel);
  const pingBody = JSON.stringify({ contents: [{ role: "user", parts: [{ text: "ping" }] }] });

  let lastStatus = 0;
  let lastMsg = "";
  let sawGeo = false;
  let sawAuth = false;

  for (const cand of cands) {
    for (const [backend, url] of endpointUrls(cand, "countTokens")) {
      try {
        const resp = await fetch(url, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "x-goog-api-key": apiKey,
          },
          body: pingBody,
        });
        lastStatus = resp.status;
        if (resp.ok) {
          const via = backend === "vertex" ? "Vertex AI" : "Google AI Studio";
          return {
            ok: true,
            model: cand,
            message:
              cand === requestedModel
                ? `متصل بنجاح مباشرة من جهازك عبر ${via} بنموذج ${cand} (0 توكن للاختبار).`
                : `متصل بنجاح من جهازك عبر ${via} (سيُستخدم النموذج ${cand} تلقائياً).`,
          };
        }
        const txt = await resp.text();
        const gmsg = extractGoogleError(txt, apiKey);
        if (gmsg) lastMsg = gmsg;
        const low = gmsg.toLowerCase();
        if (low.includes("user location is not supported")) {
          sawGeo = true;
          continue;
        }
        if (resp.status === 429) {
          return {
            ok: true,
            model: cand,
            message: `المفتاح صالح ومتصل من جهازك، لكنه وصل مؤقتاً لحد الطلبات (429): ${gmsg}`,
          };
        }
        if (resp.status === 401 || resp.status === 403 || low.includes("api key not valid")) {
          sawAuth = true;
          continue;
        }
        if (resp.status === 404) {
          continue;
        }
      } catch (e) {
        lastMsg = e instanceof Error ? e.message : "فشل الاتصال بالشبكة";
      }
    }
  }

  if (sawGeo) {
    return {
      ok: false,
      message:
        "تلقّى متصفحك رسالة أن الموقع غير مدعوم من Google AI Studio (User location is not supported) — تأكد من إيقاف أي VPN على جهازك أو تفعيل الفوترة/Vertex AI.",
    };
  }
  if (sawAuth) {
    return {
      ok: false,
      message: `مفتاح Gemini غير صالح أو لا يملك الصلاحية (${lastMsg || `HTTP ${lastStatus}`}).`,
    };
  }
  return {
    ok: false,
    message: `تعذّر الاتصال بـ Gemini من المتصفح (${lastMsg || `HTTP ${lastStatus}`}).`,
  };
}

// ---------------------------------------------------------------------------
// Fast Client-Side Image Preparation (Margin Trim + Grayscale + Blank Check)
// ---------------------------------------------------------------------------

type CropNorm = [number, number, number, number];
type MediaRes = "MEDIA_RESOLUTION_LOW" | "MEDIA_RESOLUTION_MEDIUM" | "MEDIA_RESOLUTION_HIGH";

interface PreparedPage {
  pageId: string;
  base64Jpeg: string;
  cropNorm: CropNorm;
  isBlank: boolean;
  mediaResolution: MediaRes;
}

async function decodeBlobToSource(
  blob: Blob
): Promise<{ width: number; height: number; draw: (ctx: CanvasRenderingContext2D, sx: number, sy: number, sw: number, sh: number, dw: number, dh: number) => void; close: () => void }> {
  if (typeof createImageBitmap === "function") {
    const bmp = await createImageBitmap(blob);
    return {
      width: bmp.width,
      height: bmp.height,
      draw: (ctx, sx, sy, sw, sh, dw, dh) => ctx.drawImage(bmp, sx, sy, sw, sh, 0, 0, dw, dh),
      close: () => bmp.close(),
    };
  }
  const url = URL.createObjectURL(blob);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error("تعذّر فك تشفير صورة الصفحة"));
      el.src = url;
    });
    return {
      width: img.naturalWidth || img.width,
      height: img.naturalHeight || img.height,
      draw: (ctx, sx, sy, sw, sh, dw, dh) => ctx.drawImage(img, sx, sy, sw, sh, 0, 0, dw, dh),
      close: () => URL.revokeObjectURL(url),
    };
  } catch (e) {
    URL.revokeObjectURL(url);
    throw e;
  }
}

async function preparePageForBrowserGemini(
  pageId: string,
  tokenSaver: boolean,
  signal?: AbortSignal
): Promise<PreparedPage> {
  const resp = await fetch(pageImageUrl(pageId, "clean"), {
    credentials: "include",
    signal,
  });
  if (!resp.ok) {
    throw new Error(`تعذّر تحميل صورة الصفحة (${resp.status})`);
  }
  const blob = await resp.blob();
  const src = await decodeBlobToSource(blob);

  try {
    const origW = src.width;
    const origH = src.height;
    if (origW <= 0 || origH <= 0) {
      return {
        pageId,
        base64Jpeg: "",
        cropNorm: [0, 0, 1, 1],
        isBlank: true,
        mediaResolution: "MEDIA_RESOLUTION_LOW",
      };
    }

    let cropX0 = 0;
    let cropY0 = 0;
    let cropX1 = origW;
    let cropY1 = origH;
    let cropNorm: CropNorm = [0, 0, 1, 1];
    let mediaResolution: MediaRes = "MEDIA_RESOLUTION_HIGH";

    if (tokenSaver) {
      // Quick downsampled probe for blank-page detection & white-margin trimming
      const probeMax = 240;
      const probeScale = Math.min(1, probeMax / Math.max(origW, origH));
      const pw = Math.max(8, Math.round(origW * probeScale));
      const ph = Math.max(8, Math.round(origH * probeScale));

      const probeCanvas = document.createElement("canvas");
      probeCanvas.width = pw;
      probeCanvas.height = ph;
      const pctx = probeCanvas.getContext("2d", { willReadFrequently: true });

      if (pctx) {
        src.draw(pctx, 0, 0, origW, origH, pw, ph);
        const imgData = pctx.getImageData(0, 0, pw, ph).data;
        const nPx = pw * ph;
        const luma = new Uint8Array(nPx);
        const hist = new Uint32Array(256);

        for (let i = 0; i < nPx; i++) {
          const o = i * 4;
          const y = (imgData[o] * 77 + imgData[o + 1] * 150 + imgData[o + 2] * 29) >> 8;
          luma[i] = y;
          hist[y]++;
        }

        // 85th percentile paper brightness
        const target85 = Math.floor(nPx * 0.85);
        let acc = 0;
        let bgVal = 245;
        for (let v = 0; v < 256; v++) {
          acc += hist[v];
          if (acc >= target85) {
            bgVal = v;
            break;
          }
        }
        const inkThresh = Math.max(110, bgVal - 35);

        let inkCount = 0;
        let minX = pw;
        let minY = ph;
        let maxX = -1;
        let maxY = -1;

        for (let y = 0; y < ph; y++) {
          const row = y * pw;
          for (let x = 0; x < pw; x++) {
            if (luma[row + x] < inkThresh) {
              inkCount++;
              if (x < minX) minX = x;
              if (x > maxX) maxX = x;
              if (y < minY) minY = y;
              if (y > maxY) maxY = y;
            }
          }
        }

        probeCanvas.width = 0;
        probeCanvas.height = 0;

        if (inkCount / Math.max(1, nPx) < 0.0003 || maxX < 0) {
          return {
            pageId,
            base64Jpeg: "",
            cropNorm: [0, 0, 1, 1],
            isBlank: true,
            mediaResolution: "MEDIA_RESOLUTION_LOW",
          };
        }

        const pad = Math.max(18, Math.round(Math.min(origW, origH) * 0.025));
        const x0 = Math.max(0, Math.floor(minX / probeScale) - pad);
        const y0 = Math.max(0, Math.floor(minY / probeScale) - pad);
        const x1 = Math.min(origW, Math.ceil((maxX + 1) / probeScale) + pad);
        const y1 = Math.min(origH, Math.ceil((maxY + 1) / probeScale) + pad);

        if ((x1 - x0) * (y1 - y0) < origW * origH * 0.92 && x1 - x0 >= 40 && y1 - y0 >= 24) {
          cropX0 = x0;
          cropY0 = y0;
          cropX1 = x1;
          cropY1 = y1;
          cropNorm = [x0 / origW, y0 / origH, x1 / origW, y1 / origH];
        }
      }

      const cropHFrac = cropNorm[3] - cropNorm[1];
      mediaResolution =
        cropHFrac > 0.58 || origH * cropHFrac > 1500 ? "MEDIA_RESOLUTION_MEDIUM" : "MEDIA_RESOLUTION_LOW";
    }

    const cw = Math.max(1, cropX1 - cropX0);
    const ch = Math.max(1, cropY1 - cropY0);
    const maxDim = tokenSaver ? 1536 : 2200;
    const outScale = Math.min(1, maxDim / Math.max(cw, ch));
    const dw = Math.max(1, Math.round(cw * outScale));
    const dh = Math.max(1, Math.round(ch * outScale));

    const outCanvas = document.createElement("canvas");
    outCanvas.width = dw;
    outCanvas.height = dh;
    const octx = outCanvas.getContext("2d", { willReadFrequently: tokenSaver });
    if (!octx) {
      throw new Error("المتصفح لا يدعم تجهيز صور Canvas");
    }
    octx.fillStyle = "#ffffff";
    octx.fillRect(0, 0, dw, dh);
    src.draw(octx, cropX0, cropY0, cw, ch, dw, dh);

    if (tokenSaver) {
      // Crisp grayscale saves bandwidth & helps Arabic ink contrast
      const img = octx.getImageData(0, 0, dw, dh);
      const d = img.data;
      for (let i = 0; i < d.length; i += 4) {
        const y = (d[i] * 77 + d[i + 1] * 150 + d[i + 2] * 29) >> 8;
        d[i] = y;
        d[i + 1] = y;
        d[i + 2] = y;
      }
      octx.putImageData(img, 0, 0);
    }

    const dataUrl = outCanvas.toDataURL("image/jpeg", tokenSaver ? 0.8 : 0.88);
    outCanvas.width = 0;
    outCanvas.height = 0;
    const commaIdx = dataUrl.indexOf(",");
    const base64Jpeg = commaIdx >= 0 ? dataUrl.slice(commaIdx + 1) : dataUrl;

    return {
      pageId,
      base64Jpeg,
      cropNorm,
      isBlank: false,
      mediaResolution,
    };
  } finally {
    src.close();
  }
}

// ---------------------------------------------------------------------------
// Compact JSON Parsing & Coordinate Remapping (1:1 match with Python backend)
// ---------------------------------------------------------------------------

function clamp01(v: number): number {
  return Math.max(0, Math.min(1, Number.isFinite(v) ? v : 0));
}

function clampBox(b: [number, number, number, number]): [number, number, number, number] {
  const x0 = clamp01(Math.min(b[0], b[2]));
  const y0 = clamp01(Math.min(b[1], b[3]));
  const x1 = Math.max(x0 + 0.001, clamp01(Math.max(b[0], b[2])));
  const y1 = Math.max(y0 + 0.001, clamp01(Math.max(b[1], b[3])));
  return [x0, y0, Math.min(1, x1), Math.min(1, y1)];
}

function remapCropBox(
  ymin: number,
  xmin: number,
  ymax: number,
  xmax: number,
  cropNorm: CropNorm
): [number, number, number, number] {
  const [nx0, ny0, nx1, ny1] = cropNorm;
  const cw = Math.max(1e-5, nx1 - nx0);
  const ch = Math.max(1e-5, ny1 - ny0);
  return clampBox([
    nx0 + (xmin / 1000) * cw,
    ny0 + (ymin / 1000) * ch,
    nx0 + (xmax / 1000) * cw,
    ny0 + (ymax / 1000) * ch,
  ]);
}

function parseCompactPageLines(rawLines: unknown, cropNorm: CropNorm, textOnly: boolean): BrowserOcrLineIn[] {
  if (!Array.isArray(rawLines)) return [];
  const [nx0, ny0, nx1, ny1] = cropNorm;
  const cw = Math.max(1e-5, nx1 - nx0);
  const ch = Math.max(1e-5, ny1 - ny0);

  const valid: { text: string; coords: number[] | null }[] = [];
  for (const item of rawLines) {
    if (typeof item === "string") {
      const txt = item.trim();
      if (txt) valid.push({ text: txt, coords: null });
    } else if (Array.isArray(item) && item.length >= 1) {
      const txt = String(item[0] ?? "").trim();
      if (!txt) continue;
      const coords =
        !textOnly && item.length >= 5 ? item.slice(1, 5).map((v) => Number(v)) : null;
      valid.push({ text: txt, coords });
    } else if (item && typeof item === "object") {
      const rec = item as Record<string, unknown>;
      const txt = String(rec.text ?? rec.t ?? "").trim();
      if (!txt) continue;
      const b2d = rec.box_2d ?? rec.b;
      const coords =
        !textOnly && Array.isArray(b2d) && b2d.length === 4 ? b2d.map((v) => Number(v)) : null;
      valid.push({ text: txt, coords });
    }
  }

  const n = Math.max(1, valid.length);
  return valid.map((entry, idx) => {
    let bbox: [number, number, number, number] | null = null;
    if (entry.coords && entry.coords.every((v) => Number.isFinite(v))) {
      bbox = remapCropBox(entry.coords[0], entry.coords[1], entry.coords[2], entry.coords[3], cropNorm);
    }
    if (!bbox) {
      bbox = clampBox([
        nx0 + 0.01 * cw,
        ny0 + (idx / n) * ch,
        nx1 - 0.01 * cw,
        ny0 + ((idx + 1) / n) * ch,
      ]);
    }
    return { text: entry.text, bbox, confidence: 0.97 };
  });
}

function splitUsageAcrossPages(
  meta: Record<string, unknown>,
  usedModel: string,
  weights: number[]
): { model: string; prompt_tokens: number; output_tokens: number; thoughts_tokens: number; total_tokens: number }[] {
  const n = Math.max(1, weights.length);
  const promptT = Number(meta.promptTokenCount || 0) || 0;
  const outputT = Number(meta.candidatesTokenCount || 0) || 0;
  const thoughtsT = Number(meta.thoughtsTokenCount || 0) || 0;
  const totalT = Number(meta.totalTokenCount || 0) || promptT + outputT + thoughtsT;

  const wSum = weights.reduce((a, w) => a + Math.max(1, w), 0);
  const out = [];
  let accP = 0;
  let accO = 0;
  let accTh = 0;
  let accTot = 0;

  for (let i = 0; i < n; i++) {
    let pI: number;
    let oI: number;
    let thI: number;
    let totI: number;
    if (i === n - 1) {
      pI = Math.max(0, promptT - accP);
      oI = Math.max(0, outputT - accO);
      thI = Math.max(0, thoughtsT - accTh);
      totI = Math.max(0, totalT - accTot);
    } else {
      const frac = Math.max(1, weights[i]) / wSum;
      pI = Math.floor(promptT / n);
      oI = Math.round(outputT * frac);
      thI = Math.round(thoughtsT * frac);
      totI = pI + oI + thI;
      accP += pI;
      accO += oI;
      accTh += thI;
      accTot += totI;
    }
    out.push({
      model: usedModel,
      prompt_tokens: pI,
      output_tokens: oI,
      thoughts_tokens: thI,
      total_tokens: totI,
    });
  }
  return out;
}

function sleepAbortable(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

async function callGeminiDirectBatch(
  prepared: PreparedPage[],
  opts: {
    apiKey: string;
    model: string;
    tokenSaver: boolean;
    textOnly: boolean;
    onRateLimit?: (msg: string) => void;
    signal?: AbortSignal;
  }
): Promise<{ linesPerPage: BrowserOcrLineIn[][]; usageMeta: Record<string, unknown>; usedModel: string }> {
  const n = prepared.length;
  let prompt: string;
  if (opts.textOnly) {
    prompt =
      n === 1
        ? 'OCR this page in reading order (AR/EN). Keep tashkeel, numbers, punctuation. No hallucination. Return ONLY compact JSON: {"p":["line1","line2",...]}'
        : `OCR ${n} pages in order (AR/EN). Keep tashkeel, numbers, punctuation. No hallucination. Return ONLY compact JSON with exactly ${n} inner string arrays (one per page): {"p":[["p1_l1","p1_l2"],["p2_l1","p2_l2"]]}`;
  } else {
    prompt =
      n === 1
        ? 'OCR this page in reading order (AR/EN). Keep tashkeel, numbers, punctuation. No hallucination. Each line is [text,ymin,xmin,ymax,xmax] (box 0-1000). Return ONLY compact JSON: {"p":[["txt",y0,x0,y1,x1],...]}'
        : `OCR ${n} pages in order (AR/EN). Keep tashkeel, numbers, punctuation. No hallucination. Each line is [text,ymin,xmin,ymax,xmax] (box 0-1000). Return ONLY compact JSON with exactly ${n} page arrays: {"p":[[["txt",y0,x0,y1,x1]],[["txt",y0,x0,y1,x1]]]}`;
  }

  const partsPayload: Record<string, unknown>[] = [{ text: prompt }];
  for (let i = 0; i < n; i++) {
    if (n > 1) partsPayload.push({ text: `P${i + 1}:` });
    partsPayload.push({
      inlineData: {
        mimeType: "image/jpeg",
        data: prepared[i].base64Jpeg,
      },
    });
  }

  const baseGenCfg: Record<string, unknown> = {
    temperature: 0.0,
    responseMimeType: "application/json",
  };
  if (opts.tokenSaver) {
    const resLevels = prepared.map((p) => p.mediaResolution);
    if (resLevels.includes("MEDIA_RESOLUTION_HIGH")) {
      baseGenCfg.mediaResolution = "MEDIA_RESOLUTION_HIGH";
    } else if (resLevels.includes("MEDIA_RESOLUTION_MEDIUM")) {
      baseGenCfg.mediaResolution = "MEDIA_RESOLUTION_MEDIUM";
    } else {
      baseGenCfg.mediaResolution = "MEDIA_RESOLUTION_LOW";
    }
  } else {
    baseGenCfg.mediaResolution = "MEDIA_RESOLUTION_HIGH";
  }

  const models = modelCandidates(opts.model);
  let body: Record<string, unknown> | null = null;
  let usedModel = opts.model;
  let lastErr = "";

  outer: for (const candModel of models) {
    for (const [backendName, url] of endpointUrls(candModel, "generateContent")) {
      const activeCfg: Record<string, unknown> = { ...baseGenCfg };
      if (backendName === "vertex") {
        delete activeCfg.mediaResolution;
      }
      let moveNext = false;

      for (let attempt = 0; attempt < 4; attempt++) {
        if (opts.signal?.aborted) throw new DOMException("Aborted", "AbortError");
        let resp: Response;
        try {
          resp = await fetch(url, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "x-goog-api-key": opts.apiKey,
            },
            body: JSON.stringify({
              contents: [{ role: "user", parts: partsPayload }],
              generationConfig: activeCfg,
            }),
            signal: opts.signal,
          });
        } catch (err) {
          if (opts.signal?.aborted) throw err;
          lastErr = err instanceof Error ? err.message : "خطأ في الاتصال بالإنترنت";
          await sleepAbortable(1500 * (attempt + 1), opts.signal);
          continue;
        }

        if (resp.ok) {
          body = (await resp.json()) as Record<string, unknown>;
          usedModel = candModel;
          break outer;
        }

        const errTxt = await resp.text();
        const gmsg = extractGoogleError(errTxt, opts.apiKey);
        const low = gmsg.toLowerCase();

        if (resp.status === 400 && low.includes("mediaresolution") && "mediaResolution" in activeCfg) {
          delete activeCfg.mediaResolution;
          continue;
        }
        if (resp.status === 429 || resp.status >= 500) {
          const waitMs = resp.status === 429 ? Math.min(20000, 3500 * Math.pow(2, attempt)) : 2000 * (attempt + 1);
          lastErr = `Gemini (${resp.status}): ${gmsg}`;
          opts.onRateLimit?.(
            resp.status === 429
              ? `تهدئة مؤقتة (${Math.round(waitMs / 1000)}ث) لاحترام حد Gemini المجاني...`
              : `إعادة محاولة اتصال Gemini...`
          );
          await sleepAbortable(waitMs, opts.signal);
          continue;
        }
        if (resp.status === 401 || resp.status === 403 || resp.status === 404 || low.includes("user location is not supported")) {
          lastErr = gmsg || `Gemini HTTP ${resp.status}`;
          moveNext = true;
          break;
        }
        throw new Error(`خطأ من Gemini (${resp.status}): ${gmsg}`);
      }
      if (!moveNext) break;
    }
  }

  if (!body) {
    throw new Error(lastErr || "تعذّر الحصول على استجابة من Gemini");
  }

  const candidates = (body.candidates as Record<string, unknown>[] | undefined) || [];
  if (!candidates.length) {
    throw new Error("لم يُرجع Gemini أي نص لهذه الصفحة");
  }
  const content = (candidates[0].content as Record<string, unknown> | undefined) || {};
  const parts = (content.parts as Record<string, unknown>[] | undefined) || [];
  let rawStr = "";
  for (let i = parts.length - 1; i >= 0; i--) {
    const p = parts[i];
    if (!p.thought && typeof p.text === "string") {
      rawStr = p.text;
      break;
    }
  }
  if (!rawStr && parts.length && typeof parts[parts.length - 1].text === "string") {
    rawStr = String(parts[parts.length - 1].text);
  }
  rawStr = rawStr.trim();
  if (rawStr.startsWith("```")) {
    rawStr = rawStr
      .replace(/^```(?:json)?/i, "")
      .replace(/```$/, "")
      .trim();
  }

  const parsed = JSON.parse(rawStr);
  let pagesArr: unknown = parsed && typeof parsed === "object" && "p" in parsed ? (parsed as { p: unknown }).p : parsed;
  if (!Array.isArray(pagesArr)) {
    throw new Error("صيغة JSON غير متوقعة من Gemini");
  }

  if (n === 1) {
    const first = pagesArr[0];
    const alreadyWrapped =
      pagesArr.length === 1 &&
      Array.isArray(first) &&
      first.length > 0 &&
      (Array.isArray(first[0]) || (opts.textOnly && first.every((x) => typeof x === "string")));
    if (!alreadyWrapped) {
      pagesArr = [pagesArr];
    }
  }

  if ((pagesArr as unknown[]).length !== n) {
    throw new Error(`عدم تطابق عدد الصفحات: المتوقع ${n} والمستلم ${(pagesArr as unknown[]).length}`);
  }

  const linesPerPage = (pagesArr as unknown[]).map((arr, idx) =>
    parseCompactPageLines(arr, prepared[idx].cropNorm, opts.textOnly)
  );
  const usageMeta = (body.usageMetadata as Record<string, unknown> | undefined) || {};
  return { linesPerPage, usageMeta, usedModel };
}

// ---------------------------------------------------------------------------
// Document-Level Orchestrator (Batches of 1..4 pages + Live Save to Vflate)
// ---------------------------------------------------------------------------

export interface BrowserOcrProgress {
  running: boolean;
  total: number;
  completed: number;
  failed: number;
  activePageIds: string[];
  statusText: string;
}

export async function runBrowserGeminiDocumentOcr(params: {
  docId: string;
  pageIds: string[];
  tokenSaver: boolean;
  textOnly: boolean;
  batchSize: number;
  signal: AbortSignal;
  onProgress: (p: BrowserOcrProgress) => void;
  onBatchSaved: (doc: DocumentOut, savedPageIds: string[]) => void;
}): Promise<{ completed: number; failed: number; lastError: string | null }> {
  const apiKey = getBrowserGeminiKey();
  if (!apiKey) {
    throw new Error("أضف مفتاح Gemini المجاني في خيار «جهازك (Gemini)» داخل مفاتيح API أولاً.");
  }
  const model = getBrowserGeminiModel();
  const batchSize = Math.max(1, Math.min(4, Math.round(params.batchSize || 3)));
  const total = params.pageIds.length;
  if (total === 0) {
    return { completed: 0, failed: 0, lastError: null };
  }

  // Split into chunks of 1..4 pages
  const chunks: string[][] = [];
  for (let i = 0; i < total; i += batchSize) {
    chunks.push(params.pageIds.slice(i, i + batchSize));
  }

  let completed = 0;
  let failed = 0;
  let lastError: string | null = null;
  let rateLimitedOnce = false;
  const activeSet = new Set<string>();
  let statusText = "جاري تجهيز الصور والاتصال بـ Gemini من جهازك...";

  const emit = () => {
    params.onProgress({
      running: true,
      total,
      completed,
      failed,
      activePageIds: Array.from(activeSet),
      statusText,
    });
  };

  const processOneChunk = async (chunkIds: string[], isLastChunk: boolean): Promise<void> => {
    for (const pid of chunkIds) activeSet.add(pid);
    statusText = `جاري استخراج ${chunkIds.length} صفحة عبر Gemini من جهازك (${completed}/${total})...`;
    emit();

    const t0 = performance.now();
    try {
      // Prepare images in parallel for this batch
      const prepped = await Promise.all(
        chunkIds.map((pid) => preparePageForBrowserGemini(pid, params.tokenSaver, params.signal))
      );

      const finalResults: BrowserOcrPageResultIn[] = [];
      const activePrepped: PreparedPage[] = [];

      for (const p of prepped) {
        if (p.isBlank) {
          finalResults.push({
            page_id: p.pageId,
            lines: [],
            model,
            prompt_tokens: 0,
            output_tokens: 0,
            thoughts_tokens: 0,
            total_tokens: 0,
            elapsed_s: 0.05,
            skipped_blank: true,
          });
        } else {
          activePrepped.push(p);
        }
      }

      if (activePrepped.length > 0) {
        try {
          const { linesPerPage, usageMeta, usedModel } = await callGeminiDirectBatch(activePrepped, {
            apiKey,
            model,
            tokenSaver: params.tokenSaver,
            textOnly: params.textOnly,
            signal: params.signal,
            onRateLimit: (msg) => {
              rateLimitedOnce = true;
              statusText = msg;
              emit();
            },
          });
          const elapsedEach = (performance.now() - t0) / 1000 / Math.max(1, activePrepped.length);
          const weights = linesPerPage.map((lns) => lns.reduce((acc, l) => acc + l.text.length, 0) + 10);
          const usages = splitUsageAcrossPages(usageMeta, usedModel, weights);
          for (let i = 0; i < activePrepped.length; i++) {
            finalResults.push({
              page_id: activePrepped[i].pageId,
              lines: linesPerPage[i],
              model: usages[i].model,
              prompt_tokens: usages[i].prompt_tokens,
              output_tokens: usages[i].output_tokens,
              thoughts_tokens: usages[i].thoughts_tokens,
              total_tokens: usages[i].total_tokens,
              elapsed_s: Number(elapsedEach.toFixed(3)),
            });
          }
        } catch (batchErr) {
          if (params.signal.aborted) throw batchErr;
          if (activePrepped.length === 1) throw batchErr;
          // Graceful fallback: process each page individually so a single malformed batch never fails all 4 pages
          statusText = "إعادة قراءة دفعة بشكل فردي لضمان الدقة...";
          emit();
          for (const single of activePrepped) {
            if (params.signal.aborted) throw new DOMException("Aborted", "AbortError");
            const tSingle = performance.now();
            try {
              const { linesPerPage, usageMeta, usedModel } = await callGeminiDirectBatch([single], {
                apiKey,
                model,
                tokenSaver: params.tokenSaver,
                textOnly: params.textOnly,
                signal: params.signal,
                onRateLimit: (msg) => {
                  rateLimitedOnce = true;
                  statusText = msg;
                  emit();
                },
              });
              const u = splitUsageAcrossPages(usageMeta, usedModel, [1])[0];
              finalResults.push({
                page_id: single.pageId,
                lines: linesPerPage[0],
                model: u.model,
                prompt_tokens: u.prompt_tokens,
                output_tokens: u.output_tokens,
                thoughts_tokens: u.thoughts_tokens,
                total_tokens: u.total_tokens,
                elapsed_s: Number(((performance.now() - tSingle) / 1000).toFixed(3)),
              });
            } catch (singleErr) {
              if (params.signal.aborted) throw singleErr;
              failed += 1;
              lastError = singleErr instanceof Error ? singleErr.message : String(singleErr);
            }
          }
        }
      }

      if (finalResults.length > 0) {
        const updatedDoc = await api.submitBrowserOcrResults(params.docId, {
          results: finalResults,
          finalize: isLastChunk && chunks.length === 1,
        });
        completed += finalResults.length;
        params.onBatchSaved(
          updatedDoc,
          finalResults.map((r) => r.page_id)
        );
      }
    } catch (err) {
      if (params.signal.aborted) throw err;
      failed += chunkIds.length;
      lastError = err instanceof Error ? err.message : String(err);
    } finally {
      for (const pid of chunkIds) activeSet.delete(pid);
      emit();
    }
  };

  // Run with adaptive concurrency: 2 concurrent batches normally, auto-drops to 1 if Gemini returns 429
  let nextIdx = 0;
  const maxWorkers = Math.min(2, chunks.length);

  const worker = async (workerId: number) => {
    while (true) {
      if (params.signal.aborted) return;
      if (workerId > 0 && rateLimitedOnce) return; // politely throttle to 1 stream after any 429
      const idx = nextIdx++;
      if (idx >= chunks.length) return;
      await processOneChunk(chunks[idx], chunks.length === 1);
      // Small breathing gap on free tier when doing many chunks
      if (rateLimitedOnce && nextIdx < chunks.length) {
        await sleepAbortable(1200, params.signal).catch(() => {});
      }
    }
  };

  await Promise.all(Array.from({ length: maxWorkers }, (_, i) => worker(i)));

  // Trigger final searchable PDF assembly once all browser batches finish (when >1 chunk and at least 1 saved)
  if (!params.signal.aborted && completed > 0 && chunks.length > 1) {
    try {
      statusText = "جاري تجميع ملف PDF القابل للبحث على السيرفر...";
      emit();
      const finalDoc = await api.submitBrowserOcrResults(params.docId, {
        results: [],
        finalize: true,
      });
      params.onBatchSaved(finalDoc, []);
    } catch {
      // non-fatal: pages are already saved!
    }
  }

  return { completed, failed, lastError };
}
