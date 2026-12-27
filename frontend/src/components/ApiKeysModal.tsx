"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Eye,
  EyeOff,
  HardDrive,
  KeyRound,
  Loader2,
  Lock,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { api, formatBytes } from "@/lib/api";
import {
  BROWSER_GEMINI_MODELS,
  clearBrowserGeminiKey,
  getBrowserGeminiKey,
  getBrowserGeminiModel,
  maskBrowserGeminiKey,
  setBrowserGeminiKey,
  setBrowserGeminiModel,
  testBrowserGeminiKey,
} from "@/lib/browserGemini";
import type { ApiKeysStatus, ApiProviderId, StorageStatus } from "@/lib/types";

const PROVIDERS: {
  id: ApiProviderId;
  shortLabel: string;
  title: string;
  subtitle: string;
  keyPlaceholder: string;
  signupUrl?: string;
  signupLabel?: string;
  isBrowserLocal?: boolean;
}[] = [
  {
    id: "gemini_browser",
    shortLabel: "جهازك",
    title: "Gemini مباشر من جهازك (مجاني وسريع)",
    subtitle: "يعمل من متصفح جوالك أو كمبيوترك مباشرة بدون قيود السيرفر — الأسرع للعربي مع تجميع 2–4 صفحات",
    keyPlaceholder: "AIza... أو AQ.Ab8R...",
    signupUrl: "https://aistudio.google.com/apikey",
    signupLabel: "إنشاء مفتاح Gemini مجاني في Google AI Studio",
    isBrowserLocal: true,
  },
  {
    id: "mistral_ocr",
    shortLabel: "Mistral",
    title: "Mistral OCR (للسيرفر في أوروبا)",
    subtitle: "مجاني للبدء (بعد تفعيل خطة Experiment) ويعمل بالخلفية من السيرفر",
    keyPlaceholder: "مفتاح API من console.mistral.ai",
    signupUrl: "https://console.mistral.ai/api-keys/",
    signupLabel: "إنشاء مفتاح مجاني في console.mistral.ai",
  },
  {
    id: "openrouter",
    shortLabel: "OpenRouter",
    title: "OpenRouter (Gemini / Qwen / GPT Vision)",
    subtitle: "يعمل في أوروبا بدون حظر ويدعم Gemini Flash و Qwen VL وبطاقات افتراضية",
    keyPlaceholder: "sk-or-v1-...",
    signupUrl: "https://openrouter.ai/keys",
    signupLabel: "إنشاء مفتاح في openrouter.ai/keys",
  },
  {
    id: "gemini",
    shortLabel: "Gemini خادم",
    title: "Gemini API على السيرفر (للحسابات المدفوعة / Vertex)",
    subtitle: "يُشغّل Gemini بالخلفية من السيرفر (يتطلب فوترة مفعّلة أو Vertex AI في أوروبا)",
    keyPlaceholder: "AIza... أو AQ.Ab8R...",
  },
  {
    id: "google_vision",
    shortLabel: "Vision",
    title: "Google Cloud Vision",
    subtitle: "سحابي سريع بصناديق كلمات دقيقة للعربية والإنجليزية",
    keyPlaceholder: "AIza...",
  },
  {
    id: "azure_read",
    shortLabel: "Azure",
    title: "Azure Document Intelligence",
    subtitle: "خدمة Azure Read للمستندات العربية والجداول",
    keyPlaceholder: "مفتاح الاشتراك من Azure Portal",
  },
];

export function ApiKeysModal({
  open,
  onClose,
  onUpdated,
  initialTab,
}: {
  open: boolean;
  onClose: () => void;
  onUpdated?: () => void;
  initialTab?: ApiProviderId;
}) {
  const [status, setStatus] = useState<ApiKeysStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [activeTab, setActiveTab] = useState<ApiProviderId>(initialTab || "gemini_browser");

  // Browser-local Gemini key status (stored ONLY in this device's browser, never sent to VPS)
  const [browserKeySaved, setBrowserKeySaved] = useState("");
  const [browserModel, setBrowserModel] = useState("gemini-3.5-flash-lite");

  // Form inputs (never prefilled with raw keys — backend never sends raw keys!)
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [mistralModel, setMistralModel] = useState("mistral-ocr-latest");
  const [openrouterModel, setOpenrouterModel] = useState("particle-ai/particle-1:free");
  const [geminiModel, setGeminiModel] = useState("gemini-3.5-flash-lite");
  const [azureEndpoint, setAzureEndpoint] = useState("");
  const [verifyBeforeSave, setVerifyBeforeSave] = useState(true);

  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const syncBrowserLocal = useCallback(() => {
    setBrowserKeySaved(getBrowserGeminiKey());
    setBrowserModel(getBrowserGeminiModel());
  }, []);

  const loadStatus = useCallback(async () => {
    syncBrowserLocal();
    setLoading(true);
    try {
      const data = await api.getApiKeys();
      setStatus(data);
      if (data.providers.mistral_ocr?.model) setMistralModel(data.providers.mistral_ocr.model);
      if (data.providers.openrouter?.model) setOpenrouterModel(data.providers.openrouter.model);
      if (data.providers.gemini?.model) setGeminiModel(data.providers.gemini.model);
      if (data.providers.azure_read?.endpoint) setAzureEndpoint(data.providers.azure_read.endpoint);
    } catch (e) {
      setFeedback({ ok: false, text: e instanceof Error ? e.message : "تعذّر تحميل حالة المفاتيح" });
    } finally {
      setLoading(false);
    }
  }, [syncBrowserLocal]);

  useEffect(() => {
    if (open) {
      if (initialTab) setActiveTab(initialTab);
      setFeedback(null);
      setApiKeyInput("");
      setShowKey(false);
      loadStatus();
    }
  }, [open, initialTab, loadStatus]);

  const switchTab = (tab: ApiProviderId) => {
    setActiveTab(tab);
    setApiKeyInput("");
    setShowKey(false);
    setFeedback(null);
  };

  if (!open) return null;

  const isBrowserTab = activeTab === "gemini_browser";
  const curProvider = isBrowserTab
    ? {
        configured: Boolean(browserKeySaved),
        source: (browserKeySaved ? "saved" : "none") as "saved" | "env" | "none",
        masked_key: maskBrowserGeminiKey(browserKeySaved),
        model: browserModel,
        updated_at: null,
      }
    : status?.providers[activeTab];
  const curMeta = PROVIDERS.find((p) => p.id === activeTab)!;

  const activeModel =
    activeTab === "gemini_browser"
      ? browserModel
      : activeTab === "mistral_ocr"
        ? mistralModel
        : activeTab === "openrouter"
          ? openrouterModel
          : activeTab === "gemini"
            ? geminiModel
            : undefined;

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    const trimmedKey = apiKeyInput.trim();

    if (isBrowserTab) {
      const effectiveKey = trimmedKey || browserKeySaved;
      if (!effectiveKey) {
        setFeedback({ ok: false, text: "يرجى لصق مفتاح Gemini المجاني أولاً." });
        return;
      }
      setSaving(true);
      try {
        let modelToSave = browserModel;
        if (verifyBeforeSave && trimmedKey) {
          const check = await testBrowserGeminiKey(trimmedKey, browserModel);
          if (!check.ok) {
            setFeedback({ ok: false, text: check.message });
            return;
          }
          if (check.model) modelToSave = check.model;
        }
        if (trimmedKey) setBrowserGeminiKey(trimmedKey);
        setBrowserGeminiModel(modelToSave);
        syncBrowserLocal();
        setApiKeyInput("");
        setShowKey(false);
        setFeedback({
          ok: true,
          text: trimmedKey
            ? `تم حفظ مفتاح Gemini على جهازك وتفعيله فوراً بنموذج ${modelToSave} — جاهز للاستخراج المباشر!`
            : `تم تحديث النموذج إلى ${modelToSave} بنجاح.`,
        });
        onUpdated?.();
      } finally {
        setSaving(false);
      }
      return;
    }

    if (
      (activeTab === "mistral_ocr" || activeTab === "openrouter" || activeTab === "gemini") &&
      !trimmedKey &&
      activeModel === curProvider?.model
    ) {
      setFeedback({ ok: false, text: "أدخل مفتاح API جديداً أو غيّر النموذج للحفظ." });
      return;
    }
    if (activeTab === "google_vision" && !trimmedKey) {
      setFeedback({ ok: false, text: "يرجى لصق مفتاح Google Cloud Vision." });
      return;
    }
    if (activeTab === "azure_read" && !azureEndpoint.trim()) {
      setFeedback({ ok: false, text: "يرجى إدخال رابط Azure Endpoint (يبدأ بـ https://)." });
      return;
    }

    setSaving(true);
    try {
      const updated = await api.saveApiKey(activeTab, {
        api_key: trimmedKey || undefined,
        model: activeModel,
        endpoint: activeTab === "azure_read" ? azureEndpoint.trim() : undefined,
        verify: verifyBeforeSave && Boolean(trimmedKey),
      });
      setStatus(updated);
      setApiKeyInput("");
      setShowKey(false);
      setFeedback({
        ok: true,
        text: trimmedKey
          ? "تم تشفير المفتاح وحفظه بأمان وتفعيله فوراً دون إعادة تشغيل."
          : "تم حفظ إعدادات النموذج بنجاح.",
      });
      onUpdated?.();
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "فشل حفظ المفتاح" });
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setFeedback(null);
    setTesting(true);
    try {
      if (isBrowserTab) {
        const res = await testBrowserGeminiKey(apiKeyInput.trim() || browserKeySaved, browserModel);
        setFeedback({ ok: res.ok, text: res.message });
        return;
      }
      const res = await api.testApiKey(activeTab, {
        api_key: apiKeyInput.trim() || undefined,
        model: activeModel,
        endpoint: activeTab === "azure_read" ? azureEndpoint.trim() : undefined,
      });
      setFeedback({ ok: res.ok, text: res.message });
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "فشل اختبار الاتصال" });
    } finally {
      setTesting(false);
    }
  };

  const handleDelete = async () => {
    setFeedback(null);
    setDeleting(true);
    try {
      if (isBrowserTab) {
        clearBrowserGeminiKey();
        syncBrowserLocal();
        setApiKeyInput("");
        setFeedback({ ok: true, text: "تم مسح مفتاح Gemini من متصفح هذا الجهاز نهائياً." });
        onUpdated?.();
        return;
      }
      const updated = await api.deleteApiKey(activeTab);
      setStatus(updated);
      setApiKeyInput("");
      const stillEnv = updated.providers[activeTab]?.source === "env";
      setFeedback({
        ok: true,
        text: stillEnv
          ? "تم حذف المفتاح المحفوظ من الواجهة (لا يزال مفتاح ملف .env الاحتياطي مفعّلاً)."
          : "تم حذف المفتاح المشفّر نهائياً.",
      });
      onUpdated?.();
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "تعذّر حذف المفتاح" });
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/45 p-0 backdrop-blur-xs sm:items-center sm:p-4"
      onClick={onClose}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-white p-6 shadow-2xl sm:rounded-3xl animate-fade-up"
      >
        {/* Header */}
        <div className="mb-4 flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[#ebfbf7] text-[#158d75]">
              <KeyRound className="h-5 w-5" />
            </span>
            <div>
              <h2 className="text-lg font-bold text-[#14171f]">إدارة مفاتيح API بأمان</h2>
              <p className="text-xs text-gray-500">
                أضف مفتاحك السحابي مباشرة من الواجهة دون تعديل ملفات الخادم
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full p-2 text-gray-400 hover:bg-gray-100"
            aria-label="إغلاق"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Security Assurance Banner */}
        {isBrowserTab ? (
          <div className="mb-4 flex items-start gap-2.5 rounded-2xl border border-teal-200/90 bg-[#ebfbf7]/80 p-3 text-[11px] text-[#0f5c4c]">
            <Smartphone className="mt-0.5 h-4 w-4 shrink-0 text-[#158d75]" />
            <div>
              <span className="font-bold">اتصال مباشر من جهازك إلى Google (بدون قيود السيرفر):</span> يُحفظ
              هذا المفتاح في متصفح جهازك الحالي فقط ولا يُرسل إلى الخادم؛ يتصل متصفحك بـ Gemini
              المجاني مباشرة وبأقصى سرعة ثم يحفظ النص المستخرج في مكتبتك.
            </div>
          </div>
        ) : (
          <div className="mb-4 flex items-start gap-2.5 rounded-2xl border border-emerald-200/80 bg-emerald-50/70 p-3 text-[11px] text-emerald-900">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
            <div>
              <span className="font-bold">تخزين مشفّر على الخادم (Fernet AES + HMAC):</span> يُحفظ
              المفتاح مشفّراً في قاعدة البيانات ولا يُعاد إرساله للمتصفح بصيغته الأصلية مطلقاً.
            </div>
          </div>
        )}

        {/* Provider Tabs */}
        <div className="mb-4 grid grid-cols-3 gap-1.5 rounded-2xl bg-gray-100 p-1 sm:grid-cols-6">
          {PROVIDERS.map((p) => {
            const configured =
              p.id === "gemini_browser" ? Boolean(browserKeySaved) : Boolean(status?.providers[p.id]?.configured);
            const active = activeTab === p.id;
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => switchTab(p.id)}
                className={`flex flex-col items-center justify-center rounded-xl px-1.5 py-2 text-[11px] font-bold transition ${
                  active ? "bg-white text-[#14171f] shadow-xs" : "text-gray-500 hover:text-gray-800"
                }`}
              >
                <span className="flex items-center gap-1">
                  <span
                    className={`h-2 w-2 shrink-0 rounded-full ${
                      configured ? "bg-emerald-500" : "bg-gray-300"
                    }`}
                  />
                  <span className="truncate">{p.shortLabel}</span>
                </span>
              </button>
            );
          })}
        </div>

        {loading && !status ? (
          <div className="flex items-center justify-center py-10">
            <Loader2 className="h-6 w-6 animate-spin text-[#23c2a2]" />
          </div>
        ) : (
          <form onSubmit={handleSave} className="space-y-4">
            {/* Current Status Box */}
            <div className="rounded-2xl border border-gray-200 bg-gray-50/70 p-3.5">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-sm font-bold text-[#14171f]">{curMeta.title}</div>
                  <div className="text-[11px] text-gray-500">{curMeta.subtitle}</div>
                </div>
                <span
                  className={`shrink-0 rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                    curProvider?.configured
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-gray-200 text-gray-600"
                  }`}
                >
                  {isBrowserTab
                    ? curProvider?.configured
                      ? "محفوظ على جهازك"
                      : "غير مفعّل"
                    : curProvider?.source === "saved"
                      ? "محفوظ ومشفّر"
                      : curProvider?.source === "env"
                        ? "مفعّل من .env"
                        : "غير مفعّل"}
                </span>
              </div>

              {curMeta.signupUrl && (
                <div className="mt-2">
                  <a
                    href={curMeta.signupUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-[11px] font-bold text-[#158d75] underline hover:text-[#116f5c]"
                  >
                    {curMeta.signupLabel} ↗
                  </a>
                </div>
              )}

              {curProvider?.configured && curProvider.masked_key && (
                <div className="mt-2.5 flex items-center justify-between rounded-xl bg-white px-3 py-2 text-xs border border-gray-100">
                  <span className="flex items-center gap-1.5 text-gray-500">
                    <Lock className="h-3.5 w-3.5 text-[#1cad90]" />
                    <span>المفتاح الحالي:</span>
                  </span>
                  <code dir="ltr" className="font-mono font-bold text-[#14171f]">
                    {curProvider.masked_key}
                  </code>
                </div>
              )}
            </div>

            {/* Azure Endpoint Input */}
            {activeTab === "azure_read" && (
              <div>
                <label className="mb-1.5 block text-xs font-bold text-gray-700">
                  رابط Azure Endpoint
                </label>
                <input
                  type="url"
                  dir="ltr"
                  value={azureEndpoint}
                  onChange={(e) => setAzureEndpoint(e.target.value)}
                  placeholder="https://your-resource.cognitiveservices.azure.com"
                  className="w-full rounded-xl border border-gray-200 bg-white px-3.5 py-2.5 text-xs font-mono focus:border-[#23c2a2] focus:outline-none"
                />
              </div>
            )}

            {/* Secret API Key Input */}
            <div>
              <label className="mb-1.5 block text-xs font-bold text-gray-700">
                {curProvider?.configured ? "تحديث مفتاح API (اتركه فارغاً للإبقاء على الحالي)" : "أدخل مفتاح API"}
              </label>
              <div className="relative">
                <input
                  type={showKey ? "text" : "password"}
                  dir="ltr"
                  autoComplete="new-password"
                  spellCheck={false}
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  placeholder={curMeta.keyPlaceholder}
                  className="w-full rounded-xl border border-gray-200 bg-white py-2.5 pl-10 pr-3.5 text-xs font-mono focus:border-[#23c2a2] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowKey((v) => !v)}
                  title={showKey ? "إخفاء المفتاح" : "إظهار المفتاح مؤقتاً"}
                  className="absolute left-2.5 top-2 rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700"
                >
                  {showKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            {/* Browser-Direct Gemini Model Picker */}
            {activeTab === "gemini_browser" && (
              <div>
                <label className="mb-1.5 flex items-center gap-1.5 text-xs font-bold text-gray-700">
                  <Sparkles className="h-3.5 w-3.5 text-[#1cad90]" />
                  <span>نموذج Gemini المباشر</span>
                </label>
                <select
                  value={browserModel}
                  onChange={(e) => setBrowserModel(e.target.value)}
                  className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2.5 text-xs font-semibold text-[#14171f] focus:border-[#23c2a2] focus:outline-none"
                >
                  {BROWSER_GEMINI_MODELS.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Mistral Model Picker */}
            {activeTab === "mistral_ocr" && (
              <div>
                <label className="mb-1.5 flex items-center gap-1.5 text-xs font-bold text-gray-700">
                  <Sparkles className="h-3.5 w-3.5 text-[#1cad90]" />
                  <span>نموذج Mistral OCR</span>
                </label>
                <select
                  value={mistralModel}
                  onChange={(e) => setMistralModel(e.target.value)}
                  className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2.5 text-xs font-semibold text-[#14171f] focus:border-[#23c2a2] focus:outline-none"
                >
                  {(status?.mistral_models || [
                    { id: "mistral-ocr-latest", label: "Mistral OCR Latest" },
                  ]).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* OpenRouter Model Picker + Custom Model ID */}
            {activeTab === "openrouter" && (
              <div className="space-y-2">
                <label className="mb-1 flex items-center gap-1.5 text-xs font-bold text-gray-700">
                  <Sparkles className="h-3.5 w-3.5 text-[#1cad90]" />
                  <span>نموذج OpenRouter للرؤية واستخراج النصوص</span>
                </label>
                <select
                  value={
                    (status?.openrouter_models || []).some((m) => m.id === openrouterModel)
                      ? openrouterModel
                      : "__custom__"
                  }
                  onChange={(e) => {
                    if (e.target.value !== "__custom__") setOpenrouterModel(e.target.value);
                  }}
                  className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2.5 text-xs font-semibold text-[#14171f] focus:border-[#23c2a2] focus:outline-none"
                >
                  {(status?.openrouter_models || []).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                  <option value="__custom__">نموذج مخصص (أدخل المعرّف بالأسفل)...</option>
                </select>
                <input
                  type="text"
                  dir="ltr"
                  value={openrouterModel}
                  onChange={(e) => setOpenrouterModel(e.target.value)}
                  placeholder="particle-ai/particle-1:free"
                  className="w-full rounded-xl border border-gray-200 bg-gray-50/60 px-3 py-2 text-[11px] font-mono text-gray-700 focus:border-[#23c2a2] focus:bg-white focus:outline-none"
                />
              </div>
            )}

            {/* Gemini Model Picker */}
            {activeTab === "gemini" && (
              <div>
                <label className="mb-1.5 flex items-center gap-1.5 text-xs font-bold text-gray-700">
                  <Sparkles className="h-3.5 w-3.5 text-[#1cad90]" />
                  <span>نموذج Gemini المستخدم</span>
                </label>
                <select
                  value={geminiModel}
                  onChange={(e) => setGeminiModel(e.target.value)}
                  className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2.5 text-xs font-semibold text-[#14171f] focus:border-[#23c2a2] focus:outline-none"
                >
                  {(status?.gemini_models || []).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Verify Toggle */}
            <label className="flex cursor-pointer items-center gap-2 text-xs text-gray-600">
              <input
                type="checkbox"
                checked={verifyBeforeSave}
                onChange={(e) => setVerifyBeforeSave(e.target.checked)}
                className="h-4 w-4 rounded border-gray-300 accent-[#23c2a2]"
              />
              <span>اختبار صلاحية المفتاح تلقائياً قبل الحفظ (دون استهلاك توكن)</span>
            </label>

            {/* Feedback Banner */}
            {feedback && (
              <div
                className={`flex items-start gap-2 rounded-2xl p-3 text-xs font-semibold ${
                  feedback.ok ? "bg-emerald-50 text-emerald-800" : "bg-rose-50 text-rose-700"
                }`}
              >
                {feedback.ok ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                ) : (
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                )}
                <span>{feedback.text}</span>
              </div>
            )}

            {/* Actions */}
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="submit"
                disabled={saving}
                className="btn-primary flex-1 !py-2.5 text-xs"
              >
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : isBrowserTab ? <Smartphone className="h-4 w-4" /> : <Lock className="h-4 w-4" />}
                <span>{isBrowserTab ? "حفظ وتفعيل على جهازك" : "حفظ وتشفير بأمان"}</span>
              </button>

              <button
                type="button"
                disabled={testing || (!apiKeyInput.trim() && !curProvider?.configured)}
                onClick={handleTest}
                className="btn-ghost !py-2.5 text-xs disabled:opacity-45"
              >
                {testing ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4 text-[#1cad90]" />}
                <span>اختبار</span>
              </button>

              {curProvider?.source === "saved" && (
                <button
                  type="button"
                  disabled={deleting}
                  onClick={handleDelete}
                  title="حذف المفتاح المحفوظ"
                  className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs font-bold text-rose-600 hover:bg-rose-100 disabled:opacity-45"
                >
                  {deleting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4" />}
                </button>
              )}
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

/** Compact 48-hour automatic retention & storage card for the Settings sheet */
export function RetentionStorageCard({
  onCleaned,
}: {
  onCleaned?: () => void;
}) {
  const [info, setInfo] = useState<StorageStatus | null>(null);
  const [cleaning, setCleaning] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setInfo(await api.getStorageStatus());
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const runClean = async () => {
    setCleaning(true);
    setNote(null);
    try {
      const res = await api.cleanupStorage();
      setInfo(res.status);
      if (res.deleted_documents + res.deleted_uploads + res.deleted_orphans > 0) {
        setNote(`تم تنظيف ${res.deleted_documents} مستند وتحرير ${formatBytes(res.freed_bytes)}`);
        onCleaned?.();
      } else {
        setNote("لا توجد ملفات منتهية الصلاحية حالياً");
      }
    } catch {
      setNote("تعذّر تشغيل التنظيف الآن");
    } finally {
      setCleaning(false);
    }
  };

  const hours = info?.retention_hours ?? 48;

  return (
    <div className="rounded-2xl border border-amber-200/80 bg-amber-50/50 p-3.5">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-start gap-2.5">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
            <Clock className="h-4 w-4" />
          </span>
          <div>
            <div className="text-xs font-bold text-[#14171f]">
              حذف تلقائي بعد يومين ({hours} ساعة) لتوفير المساحة
            </div>
            <div className="mt-0.5 text-[11px] text-gray-600">
              تُحذف ملفات PDF والصور المؤقتة تلقائياً بعد مرور يومين من رفعها.
            </div>
          </div>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-amber-200/60 pt-2.5 text-[11px]">
        <span className="inline-flex items-center gap-1.5 font-semibold text-gray-700">
          <HardDrive className="h-3.5 w-3.5 text-amber-700" />
          <span>
            المساحة المستخدمة:{" "}
            <strong className="tabular-nums">{info ? formatBytes(info.total_bytes) : "..."}</strong>
            {info ? ` (${info.document_count} ملف)` : ""}
          </span>
        </span>
        <button
          type="button"
          disabled={cleaning}
          onClick={runClean}
          className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-bold text-amber-800 hover:bg-amber-100/70 disabled:opacity-50"
        >
          {cleaning ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />}
          <span>تنظيف المنتهي الآن</span>
        </button>
      </div>

      {note && <div className="mt-2 text-[11px] font-semibold text-amber-800">{note}</div>}
    </div>
  );
}
