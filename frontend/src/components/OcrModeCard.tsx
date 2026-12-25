"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Check,
  Cloud,
  Copy,
  Cpu,
  KeyRound,
  Loader2,
  RefreshCw,
  Terminal,
  Wifi,
  WifiOff,
} from "lucide-react";
import { api } from "@/lib/api";
import type { OcrMode, SystemOcrModeStatus } from "@/lib/types";

export function OcrModeCard({
  compact = false,
  onModeChanged,
}: {
  compact?: boolean;
  onModeChanged?: (mode: OcrMode) => void;
}) {
  const [status, setStatus] = useState<SystemOcrModeStatus | null>(null);
  const [saving, setSaving] = useState(false);
  const [rotating, setRotating] = useState(false);
  const [freshToken, setFreshToken] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const s = await api.getOcrMode();
      setStatus(s);
    } catch {
      // ignore transient poll errors
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [load]);

  const switchMode = async (next: OcrMode) => {
    if (!status || status.mode === next || saving) return;
    setSaving(true);
    setErr(null);
    try {
      const updated = await api.setOcrMode(next);
      setStatus(updated);
      onModeChanged?.(updated.mode);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "تعذّر تغيير وضع الاستخراج");
    } finally {
      setSaving(false);
    }
  };

  const handleRotateToken = async () => {
    setRotating(true);
    setErr(null);
    try {
      const res = await api.rotateRemoteGpuToken();
      setFreshToken(res.token);
      setStatus(res.status);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "تعذّر توليد رمز الربط");
    } finally {
      setRotating(false);
    }
  };

  const mode = status?.mode ?? "cloud_only";
  const hasLocalDirect = Boolean(status?.local_gpu?.surya || status?.local_gpu?.qari_hybrid);
  const remoteWorkers = status?.remote_gpu?.workers || [];
  const serverOrigin =
    typeof window !== "undefined" ? window.location.origin : "http://185.117.73.27";
  const connectCmd = freshToken
    ? `.\\connect_local_gpu.ps1 -ServerUrl "${serverOrigin}" -Token "${freshToken}"`
    : `.\\connect_local_gpu.ps1 -ServerUrl "${serverOrigin}" -Token "<YOUR_TOKEN>"`;

  const copyCommand = async () => {
    try {
      await navigator.clipboard.writeText(connectCmd);
      setCopied(true);
      setTimeout(() => setCopied(false), 2200);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <div className="rounded-2xl border border-gray-200 bg-gray-50/70 p-3.5">
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <div className="text-xs font-bold text-[#14171f]">وضع استخراج النصوص</div>
        {saving && <Loader2 className="h-3.5 w-3.5 animate-spin text-[#1cad90]" />}
      </div>

      {/* Mode segmented toggle */}
      <div className="grid grid-cols-2 gap-1.5 rounded-xl bg-gray-200/70 p-1">
        <button
          type="button"
          onClick={() => switchMode("cloud_only")}
          disabled={saving}
          className={`flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-2 text-[11px] font-bold transition ${
            mode === "cloud_only"
              ? "bg-white text-[#14171f] shadow-xs"
              : "text-gray-600 hover:text-gray-900"
          }`}
        >
          <Cloud className="h-3.5 w-3.5 text-sky-500" />
          <span>API فقط (سحابي)</span>
        </button>

        <button
          type="button"
          onClick={() => switchMode("hybrid")}
          disabled={saving}
          className={`flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-2 text-[11px] font-bold transition ${
            mode === "hybrid"
              ? "bg-white text-[#14171f] shadow-xs"
              : "text-gray-600 hover:text-gray-900"
          }`}
        >
          <Cpu className="h-3.5 w-3.5 text-[#1cad90]" />
          <span>محلي + API معاً</span>
        </button>
      </div>

      <p className="mt-2 text-[11px] text-gray-500">
        {mode === "cloud_only"
          ? "الوضع الخفيف للاستضافة: يعمل الاستخراج عبر API السحابية فقط (Gemini / Vision / Azure) دون الحاجة لكرت شاشة."
          : hasLocalDirect
            ? "الوضع الهجين: المحركات المحلية (GPU) والواجهات السحابية (API) متاحة معاً على هذا الجهاز."
            : "الوضع الهجين: يمكنك استخدام API السحابية في أي وقت + ربط جهازك المحلي (GPU) اختيارياً لتشغيل Surya و Qari."}
      </p>

      {/* Remote Local-GPU Bridge panel (shown in hybrid mode when server has no direct GPU models) */}
      {mode === "hybrid" && !hasLocalDirect && (
        <div className="mt-3 rounded-xl border border-emerald-200/80 bg-white p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-[11px] font-bold text-[#14171f]">
              {remoteWorkers.length > 0 ? (
                <Wifi className="h-3.5 w-3.5 text-emerald-500" />
              ) : (
                <WifiOff className="h-3.5 w-3.5 text-gray-400" />
              )}
              <span>جسر GPU المحلي (اختياري)</span>
            </span>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                remoteWorkers.length > 0
                  ? "bg-emerald-100 text-emerald-800"
                  : "bg-gray-100 text-gray-600"
              }`}
            >
              {remoteWorkers.length > 0 ? `متصل (${remoteWorkers[0].gpu_name})` : "غير متصل حالياً"}
            </span>
          </div>

          {!compact && (
            <>
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                <span className="inline-flex items-center gap-1 text-gray-500">
                  <KeyRound className="h-3 w-3 text-[#1cad90]" />
                  <span>
                    {status?.remote_gpu?.token_configured
                      ? `الرمز: ${status.remote_gpu.masked_token}`
                      : "لم يُولَّد رمز ربط بعد"}
                  </span>
                </span>
                <button
                  type="button"
                  disabled={rotating}
                  onClick={handleRotateToken}
                  className="inline-flex items-center gap-1 rounded-full border border-[#23c2a2]/50 bg-[#ebfbf7] px-2.5 py-1 text-[10px] font-bold text-[#158d75] hover:bg-[#d7f7ef] disabled:opacity-50"
                >
                  {rotating ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3 w-3" />
                  )}
                  <span>{status?.remote_gpu?.token_configured ? "تجديد الرمز" : "توليد رمز الربط"}</span>
                </button>
              </div>

              {(freshToken || status?.remote_gpu?.token_configured) && (
                <div className="mt-2.5 rounded-lg bg-[#14171f] p-2.5 text-[10px] text-emerald-200">
                  <div className="mb-1 flex items-center justify-between text-gray-400">
                    <span className="inline-flex items-center gap-1 font-bold">
                      <Terminal className="h-3 w-3" />
                      <span>شغّله على جهازك المحلي (PowerShell):</span>
                    </span>
                    <button
                      type="button"
                      onClick={copyCommand}
                      className="inline-flex items-center gap-1 rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-white hover:bg-white/20"
                    >
                      {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                      <span>{copied ? "تم النسخ" : "نسخ"}</span>
                    </button>
                  </div>
                  <code dir="ltr" className="block break-all font-mono leading-relaxed text-emerald-300">
                    {connectCmd}
                  </code>
                  {freshToken && (
                    <div className="mt-1.5 text-[10px] text-amber-300">
                      احفظ هذا الرمز الآن — يُعرض مرة واحدة فقط لأسباب أمنية.
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {err && <div className="mt-2 text-[11px] font-semibold text-rose-600">{err}</div>}
    </div>
  );
}
