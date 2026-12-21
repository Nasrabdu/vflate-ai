"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, Coins, Pencil, RotateCcw, X, Zap } from "lucide-react";
import { api } from "@/lib/api";
import type { TokenUsageSummary } from "@/lib/types";

export function formatCompactTokens(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return "0";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n % 1_000_000 === 0 ? 0 : 2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(n % 1_000 === 0 ? 0 : 1)}K`;
  return String(n);
}

const PREF_KEY = "vflate_show_tokens";

export function useTokenUsage(documentId?: string, pollMs = 5000) {
  const [usage, setUsage] = useState<TokenUsageSummary | null>(null);
  const [visible, setVisibleState] = useState(true);

  useEffect(() => {
    try {
      const saved = localStorage.getItem(PREF_KEY);
      if (saved === "0") setVisibleState(false);
    } catch {}
  }, []);

  const setVisible = (v: boolean) => {
    setVisibleState(v);
    try {
      localStorage.setItem(PREF_KEY, v ? "1" : "0");
    } catch {}
  };

  const refresh = useCallback(async () => {
    try {
      const data = await api.getUsage(documentId, 30);
      setUsage(data);
    } catch {
      // ignore transient offline error
    }
  }, [documentId]);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, pollMs);
    return () => clearInterval(t);
  }, [refresh, pollMs]);

  return { usage, setUsage, visible, setVisible, refresh };
}

/** Compact floating pill displaying used + remaining tokens without cluttering the page */
export function TokenUsagePill({
  usage,
  onClick,
}: {
  usage: TokenUsageSummary | null;
  onClick: () => void;
}) {
  if (!usage) return null;
  const barColor =
    usage.used_pct >= 95 ? "bg-rose-500" : usage.used_pct >= 80 ? "bg-amber-500" : "bg-[#23c2a2]";

  return (
    <button
      type="button"
      onClick={onClick}
      title="تفاصيل استهلاك التوكن لكل عملية والرصيد المتبقي"
      className="fixed bottom-[86px] right-4 z-30 inline-flex items-center gap-2 rounded-full border border-[#e4e7ec] bg-white/95 px-3 py-1.5 text-[11px] font-semibold text-[#1f2937] shadow-[0_4px_14px_rgba(15,23,42,0.08)] backdrop-blur transition hover:border-[#23c2a2] hover:shadow-md sm:right-6"
    >
      <Coins className="h-3.5 w-3.5 shrink-0 text-[#1cad90]" />
      <span className="tabular-nums">
        <span className="text-gray-400">مستهلك </span>
        <b className="text-[#14171f]">{formatCompactTokens(usage.total_used)}</b>
      </span>
      <span className="h-3 w-px bg-gray-200" />
      <span className="tabular-nums">
        <span className="text-gray-400">متبقٍ </span>
        <b className={usage.used_pct >= 95 ? "text-rose-600" : "text-[#158d75]"}>
          {formatCompactTokens(usage.remaining)}
        </b>
      </span>
      <span className="hidden h-1.5 w-10 overflow-hidden rounded-full bg-gray-100 sm:inline-block">
        <span
          className={`block h-full rounded-full transition-all duration-300 ${barColor}`}
          style={{ width: `${Math.max(usage.total_used > 0 ? 3 : 0, usage.used_pct)}%` }}
        />
      </span>
    </button>
  );
}

/** Compact option row matching the exact "خيارات العرض والأدوات" sheet style */
export function TokenOptionRow({
  usage,
  visible,
  onToggleVisible,
  onOpenDetails,
}: {
  usage: TokenUsageSummary | null;
  visible: boolean;
  onToggleVisible: (v: boolean) => void;
  onOpenDetails: () => void;
}) {
  return (
    <div className="rounded-2xl border border-gray-200 bg-white p-3.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <Coins className="h-4.5 w-4.5 shrink-0 text-[#1cad90]" />
          <div>
            <div className="text-sm font-semibold text-[#14171f]">عرض استهلاك التوكن</div>
            <div className="text-[11px] text-gray-500 tabular-nums">
              {usage
                ? `مستهلك: ${usage.total_used.toLocaleString("en-US")} · متبقٍ: ${usage.remaining.toLocaleString("en-US")}`
                : "جاري الحساب..."}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onOpenDetails}
            className="rounded-full bg-[#ebfbf7] px-2.5 py-1 text-[11px] font-bold text-[#158d75] transition hover:bg-[#cef6ec]"
          >
            السجل
          </button>
          <button
            type="button"
            role="switch"
            aria-checked={visible}
            aria-label="إظهار شارة التوكن على الصفحة"
            onClick={() => onToggleVisible(!visible)}
            className={`relative h-6 w-11 shrink-0 rounded-full transition ${
              visible ? "bg-[#23c2a2]" : "bg-gray-200"
            }`}
          >
            <span
              className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${
                visible ? "right-0.5" : "right-[1.375rem]"
              }`}
            />
          </button>
        </div>
      </div>

      {usage && (
        <div className="mt-2.5">
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-gray-100">
            <div
              className={`h-full rounded-full transition-all ${
                usage.used_pct >= 95 ? "bg-rose-500" : usage.used_pct >= 80 ? "bg-amber-500" : "bg-[#23c2a2]"
              }`}
              style={{ width: `${Math.max(usage.total_used > 0 ? 2 : 0, usage.used_pct)}%` }}
            />
          </div>
          {usage.last_operation && (
            <div className="mt-1.5 flex items-center justify-between text-[10px] text-gray-400 tabular-nums">
              <span>
                آخر عملية (صفحة {usage.last_operation.page_number}):{" "}
                <b className="text-gray-600">{usage.last_operation.total_tokens.toLocaleString("en-US")}</b> توكن
              </span>
              <span>{usage.used_pct}% من الحد</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

const BUDGET_PRESETS = [
  { label: "250K", value: 250_000 },
  { label: "1M", value: 1_000_000 },
  { label: "5M", value: 5_000_000 },
  { label: "10M", value: 10_000_000 },
];

/** Compact detailed sheet showing total remaining, per-document usage, and per-operation log */
export function TokenUsageModal({
  open,
  onClose,
  usage,
  onUpdated,
  hasDocument,
}: {
  open: boolean;
  onClose: () => void;
  usage: TokenUsageSummary | null;
  onUpdated: (u: TokenUsageSummary) => void;
  hasDocument?: boolean;
}) {
  const [editingBudget, setEditingBudget] = useState(false);
  const [budgetDraft, setBudgetDraft] = useState("");
  const [saving, setSaving] = useState(false);

  if (!open || !usage) return null;

  const saveBudget = async (val: number) => {
    if (!Number.isFinite(val) || val < 0) return;
    setSaving(true);
    try {
      const updated = await api.updateTokenBudget(Math.round(val));
      onUpdated(updated);
      setEditingBudget(false);
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    setSaving(true);
    try {
      const updated = await api.resetTokenUsage();
      onUpdated(updated);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4"
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md rounded-t-3xl bg-white p-5 shadow-2xl sm:rounded-3xl animate-fade-up"
      >
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#ebfbf7] text-[#1cad90]">
              <Coins className="h-4.5 w-4.5" />
            </span>
            <div>
              <h2 className="text-sm font-bold text-[#14171f]">استهلاك التوكن والرصيد</h2>
              <p className="text-[11px] text-gray-400">{usage.total_ops} عملية مسجّلة</p>
            </div>
          </div>
          <button type="button" onClick={onClose} className="rounded-full p-1.5 text-gray-400 hover:bg-gray-100">
            <X className="h-4.5 w-4.5" />
          </button>
        </div>

        {/* 3 compact stat tiles */}
        <div className="grid grid-cols-3 gap-2 text-center">
          <div className="rounded-2xl bg-gray-50 p-2.5">
            <div className="text-[10px] font-semibold text-gray-400">
              {hasDocument ? "هذا الملف" : "آخر عملية"}
            </div>
            <div className="mt-0.5 text-sm font-extrabold tabular-nums text-[#14171f]">
              {formatCompactTokens(
                hasDocument ? usage.document_used : usage.last_operation?.total_tokens ?? 0
              )}
            </div>
          </div>
          <div className="rounded-2xl bg-gray-50 p-2.5">
            <div className="text-[10px] font-semibold text-gray-400">المستهلك الكلي</div>
            <div className="mt-0.5 text-sm font-extrabold tabular-nums text-[#14171f]">
              {formatCompactTokens(usage.total_used)}
            </div>
          </div>
          <div className="rounded-2xl bg-[#ebfbf7] p-2.5">
            <div className="text-[10px] font-semibold text-[#158d75]">المتبقي الكلي</div>
            <div className="mt-0.5 text-sm font-extrabold tabular-nums text-[#158d75]">
              {formatCompactTokens(usage.remaining)}
            </div>
          </div>
        </div>

        {/* Progress + editable budget */}
        <div className="mt-3.5 rounded-2xl border border-gray-100 bg-gray-50/70 p-3">
          <div className="flex items-center justify-between text-[11px] font-semibold">
            <span className="tabular-nums text-gray-600">
              {usage.total_used.toLocaleString("en-US")} / {usage.budget.toLocaleString("en-US")} توكن
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setBudgetDraft(String(usage.budget));
                  setEditingBudget((v) => !v);
                }}
                className="inline-flex items-center gap-1 text-[#1cad90] hover:underline"
              >
                <Pencil className="h-3 w-3" />
                <span>تعديل الحد</span>
              </button>
              <button
                type="button"
                disabled={saving || usage.total_used === 0}
                onClick={handleReset}
                title="تصفير العداد"
                className="inline-flex items-center gap-1 text-gray-400 hover:text-rose-600 disabled:opacity-35"
              >
                <RotateCcw className="h-3 w-3" />
              </button>
            </div>
          </div>

          <div className="mt-2 h-2 overflow-hidden rounded-full bg-gray-200/80">
            <div
              className={`h-full rounded-full transition-all ${
                usage.used_pct >= 95 ? "bg-rose-500" : usage.used_pct >= 80 ? "bg-amber-500" : "bg-[#23c2a2]"
              }`}
              style={{ width: `${Math.max(usage.total_used > 0 ? 2 : 0, usage.used_pct)}%` }}
            />
          </div>

          {editingBudget && (
            <div className="mt-3 space-y-2 border-t border-gray-200/70 pt-2.5">
              <div className="flex gap-1.5">
                {BUDGET_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => saveBudget(p.value)}
                    className={`flex-1 rounded-lg border py-1 text-[11px] font-bold ${
                      usage.budget === p.value
                        ? "border-[#23c2a2] bg-[#ebfbf7] text-[#158d75]"
                        : "border-gray-200 bg-white text-gray-600 hover:bg-gray-100"
                    }`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  saveBudget(Number(budgetDraft));
                }}
                className="flex gap-1.5"
              >
                <input
                  type="number"
                  min={0}
                  value={budgetDraft}
                  onChange={(e) => setBudgetDraft(e.target.value)}
                  className="flex-1 rounded-xl border border-gray-200 bg-white px-3 py-1.5 text-xs font-bold tabular-nums focus:border-[#23c2a2] focus:outline-none"
                  placeholder="أدخل الرصيد الكلي..."
                />
                <button
                  type="submit"
                  disabled={saving}
                  className="inline-flex items-center gap-1 rounded-xl bg-[#23c2a2] px-3 py-1.5 text-xs font-bold text-white"
                >
                  <Check className="h-3.5 w-3.5" />
                  حفظ
                </button>
              </form>
            </div>
          )}
        </div>

        {/* Per-operation history */}
        <div className="mt-4">
          <div className="mb-2 flex items-center justify-between text-xs font-bold text-gray-700">
            <span>التوكن المستهلك لكل عملية</span>
            <span className="text-[10px] font-medium text-gray-400">الأحدث أولاً</span>
          </div>
          <div className="max-h-48 space-y-1.5 overflow-y-auto pl-1">
            {usage.recent.length === 0 ? (
              <p className="py-6 text-center text-xs text-gray-400">
                لا توجد عمليات OCR سحابية مسجّلة بعد.
              </p>
            ) : (
              usage.recent.map((op) => (
                <div
                  key={op.id}
                  className="flex items-center justify-between rounded-xl border border-gray-100 bg-gray-50/50 px-3 py-2 text-[11px]"
                >
                  <div className="min-w-0 flex-1 pl-2">
                    <div className="truncate font-bold text-[#14171f]">
                      صفحة {op.page_number}
                      {op.document_title ? ` · ${op.document_title}` : ""}
                    </div>
                    <div className="text-[10px] text-gray-400 tabular-nums">
                      إدخال {op.prompt_tokens.toLocaleString("en-US")} · إخراج{" "}
                      {op.output_tokens.toLocaleString("en-US")}
                      {op.thoughts_tokens > 0 ? ` · تفكير ${op.thoughts_tokens.toLocaleString("en-US")}` : ""}
                    </div>
                  </div>
                  <span className="shrink-0 rounded-full bg-white px-2.5 py-0.5 text-[11px] font-extrabold tabular-nums text-[#158d75] shadow-2xs ring-1 ring-gray-100">
                    {op.total_tokens.toLocaleString("en-US")}
                  </span>
                </div>
              ))
            )}
          </div>
        </div>

        <p className="mt-3 text-[10px] leading-4 text-gray-400">
          يُقاس الاستهلاك بدقة من استجابة Gemini API (usageMetadata)، والمتبقي يُحسب من الرصيد الكلي الذي تحدده.
        </p>
      </div>
    </div>
  );
}

/** Compact smart token-saver & multi-page batching controls (shared by OCR sheet & Library settings) */
export function SmartOcrSaverPanel({
  tokenSaver,
  textOnly,
  batchSize,
  onChange,
}: {
  tokenSaver: boolean;
  textOnly: boolean;
  batchSize: number;
  onChange: (patch: { token_saver?: boolean; text_only?: boolean; ocr_batch_size?: number }) => void;
}) {
  return (
    <div className="space-y-2.5 rounded-2xl border border-[#cef6ec] bg-[#f4fdfb] p-3">
      <div className="flex items-center gap-1.5 text-[11px] font-bold text-[#158d75]">
        <Zap className="h-3.5 w-3.5" />
        <span>تسريع الاستخراج وتوفير التوكن الذكي</span>
      </div>

      <div className="flex items-center justify-between gap-2 text-xs">
        <div>
          <div className="font-semibold text-[#14171f]">الوضع الاقتصادي الذكي</div>
          <div className="text-[10px] text-gray-500">قص الهوامش البيضاء + رمادي + دقة مثالية + JSON مضغوط</div>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={tokenSaver}
          onClick={() => onChange({ token_saver: !tokenSaver })}
          className={`relative h-5 w-9 shrink-0 rounded-full transition ${
            tokenSaver ? "bg-[#23c2a2]" : "bg-gray-300"
          }`}
        >
          <span
            className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all ${
              tokenSaver ? "right-0.5" : "right-[1.125rem]"
            }`}
          />
        </button>
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-[#dcf7ef] pt-2 text-xs">
        <div>
          <div className="font-semibold text-[#14171f]">وضع «نص فقط» (بدون إحداثيات)</div>
          <div className="text-[10px] text-gray-500">
            للتصدير إلى Word / TXT فقط — لملف PDF قابل للبحث بإبراز دقيق فوق الكلمات اتركه مطفأ
          </div>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={textOnly}
          onClick={() => onChange({ text_only: !textOnly })}
          className={`relative h-5 w-9 shrink-0 rounded-full transition ${
            textOnly ? "bg-[#23c2a2]" : "bg-gray-300"
          }`}
        >
          <span
            className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all ${
              textOnly ? "right-0.5" : "right-[1.125rem]"
            }`}
          />
        </button>
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-[#dcf7ef] pt-2 text-xs">
        <div>
          <div className="font-semibold text-[#14171f]">تجميع الصفحات في طلب واحد</div>
          <div className="text-[10px] text-gray-500">يقلل تكرار الأوامر ويسرّع الكتب الكبيرة</div>
        </div>
        <div className="inline-flex gap-1 rounded-full bg-white p-0.5 ring-1 ring-[#cef6ec]">
          {[1, 2, 3, 4].map((n) => (
            <button
              key={n}
              type="button"
              onClick={() => onChange({ ocr_batch_size: n })}
              className={`h-6 w-6 rounded-full text-[11px] font-bold transition ${
                batchSize === n ? "bg-[#23c2a2] text-white" : "text-gray-600 hover:bg-gray-100"
              }`}
              title={`${n} صفحة في الطلب الواحد`}
            >
              {n}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
