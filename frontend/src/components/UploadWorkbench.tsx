"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  BookOpen,
  Check,
  Clock,
  Cloud,
  FileText,
  Folder,
  FolderPlus,
  Image as ImageIcon,
  KeyRound,
  Loader2,
  MoreHorizontal,
  MoreVertical,
  RefreshCw,
  Search,
  Smartphone,
  Target,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import {
  api,
  documentCoverUrl,
  documentDownloadUrl,
  fastImportPdf,
  formatBytes,
  formatSpeed,
  formatTimeRemaining,
} from "@/lib/api";
import { BROWSER_GEMINI_EVENT, hydrateBrowserEngines } from "@/lib/browserGemini";
import type {
  DocumentOut,
  EngineInfo,
  OcrEngineId,
  PresetId,
  ProcessingSettings,
} from "@/lib/types";
import {
  StackedPagesIcon,
  VflatImportIcon,
  VflatPdfIcon,
  VflatZipIcon,
} from "./VflatIcons";
import {
  SmartOcrSaverPanel,
  TokenOptionRow,
  TokenUsageModal,
  TokenUsagePill,
  useTokenUsage,
} from "./TokenUsageWidget";
import { ApiKeysModal, RetentionStorageCard } from "./ApiKeysModal";
import { AccountSecurityCard } from "./AccountSecurityCard";
import { OcrModeCard } from "./OcrModeCard";

const DOC_TYPES: {
  id: Exclude<PresetId, "custom">;
  title: string;
  hint: string;
  icon: typeof BookOpen;
  patch: Partial<ProcessingSettings>;
}[] = [
  {
    id: "book",
    title: "كتاب مصوّر (تسطيح vFlat)",
    hint: "تصحيح التقوّس + تقسيم الصفحتين يمين←يسار + إزالة الظلال",
    icon: BookOpen,
    patch: {
      color_mode: "bw",
      split_spreads: "auto",
      auto_crop: true,
      dewarp: true,
      deskew: true,
      remove_shadows: true,
      clean_borders: true,
    },
  },
  {
    id: "flat",
    title: "مستند مسطّح",
    hint: "تصفية الخلفية وتعديل الميل — الأسرع للملفات الطويلة",
    icon: FileText,
    patch: {
      color_mode: "bw",
      split_spreads: "off",
      auto_crop: false,
      dewarp: false,
      deskew: true,
      remove_shadows: true,
      clean_borders: true,
    },
  },
  {
    id: "photo",
    title: "ملوّن مع الصور",
    hint: "الحفاظ على ألوان الغلاف والمخططات مع إزالة الظلال",
    icon: ImageIcon,
    patch: {
      color_mode: "color",
      split_spreads: "auto",
      auto_crop: true,
      dewarp: true,
      deskew: true,
      remove_shadows: true,
      clean_borders: false,
    },
  },
];

const DEFAULT_SETTINGS: ProcessingSettings = {
  preset: "flat",
  color_mode: "bw",
  split_spreads: "off",
  rtl_order: true,
  auto_crop: false,
  dewarp: false,
  deskew: true,
  remove_shadows: true,
  clean_borders: true,
  ocr_engine: "mistral_ocr",
  languages: ["ar", "en"],
  keep_digital_pages: true,
  auto_ocr: false,
  token_saver: true,
  text_only: false,
  ocr_batch_size: 3,
};

const ACTIVE_STATES = ["queued", "ingesting", "processing", "assembling"];

interface PendingUpload {
  tempId: string;
  file: File;
  title: string;
  pct: number;
  uploadedBytes: number;
  totalBytes: number;
  speedBps: number;
  stage: "uploading" | "finalizing" | "error";
  errorMsg?: string;
  controller: AbortController;
}

export function UploadWorkbench() {
  const router = useRouter();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [docs, setDocs] = useState<DocumentOut[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(true);
  const [engines, setEngines] = useState<EngineInfo[]>([]);
  const [maxPages, setMaxPages] = useState(1000);

  // Library UI state
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectMode, setSelectMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [settingsSheetOpen, setSettingsSheetOpen] = useState(false);
  const [apiKeysOpen, setApiKeysOpen] = useState(false);
  const [tokenModalOpen, setTokenModalOpen] = useState(false);
  const {
    usage: tokenUsage,
    setUsage: setTokenUsage,
    visible: showTokenPill,
    setVisible: setShowTokenPill,
    refresh: refreshTokenUsage,
  } = useTokenUsage(undefined, 6000);
  const [dragActive, setDragActive] = useState(false);

  // Default import settings (saved in localStorage so one-tap Import is instant like vFlat!)
  const [settings, setSettings] = useState<ProcessingSettings>(DEFAULT_SETTINGS);

  // Instant inline container uploads (non-blocking — cards appear in library grid at 0ms!)
  const [pendingUploads, setPendingUploads] = useState<PendingUpload[]>([]);
  const [toast, setToast] = useState<{ msg: string; docId?: string } | null>(null);
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [error, setError] = useState<string | null>(null);

  const showToast = (msg: string, docId?: string) => {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    setToast({ msg, docId });
    toastTimerRef.current = setTimeout(() => setToast(null), docId ? 5000 : 3200);
  };

  const refreshDocs = useCallback(async () => {
    try {
      const list = await api.listDocuments();
      setDocs(list);
    } catch {
      // ignore transient error
    } finally {
      setLoadingDocs(false);
    }
  }, []);

  const refreshEngines = useCallback(() => {
    api
      .getEngines()
      .then((res) => {
        const list = hydrateBrowserEngines(res.engines);
        setEngines(list);
        setMaxPages(res.limits.max_pages);
        const firstAvail = list.find((e) => e.available);
        if (firstAvail) {
          setSettings((prev) => {
            const curAvail = list.find((e) => e.id === prev.ocr_engine)?.available;
            return curAvail ? prev : { ...prev, ocr_engine: firstAvail.id };
          });
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    try {
      const saved = localStorage.getItem("vflate_import_settings_v2");
      if (saved) setSettings((prev) => ({ ...prev, ...JSON.parse(saved) }));
    } catch {}

    refreshEngines();
    window.addEventListener(BROWSER_GEMINI_EVENT, refreshEngines);

    refreshDocs();
    const t = setInterval(refreshDocs, 4000);
    return () => {
      clearInterval(t);
      window.removeEventListener(BROWSER_GEMINI_EVENT, refreshEngines);
    };
  }, [refreshDocs, refreshEngines]);

  const updateSettings = (patch: Partial<ProcessingSettings>) => {
    setSettings((prev) => {
      const next = { ...prev, ...patch };
      try {
        localStorage.setItem("vflate_import_settings_v2", JSON.stringify(next));
      } catch {}
      return next;
    });
  };

  const runSingleUpload = useCallback(
    async (item: PendingUpload, snapshotSettings: ProcessingSettings) => {
      try {
        const doc = await fastImportPdf(
          item.file,
          item.title,
          snapshotSettings,
          (pct, done, total, speedBps) => {
            setPendingUploads((prev) =>
              prev.map((p) =>
                p.tempId === item.tempId
                  ? {
                      ...p,
                      pct,
                      uploadedBytes: done,
                      totalBytes: total,
                      speedBps: speedBps ?? p.speedBps,
                      stage: pct >= 98 ? "finalizing" : "uploading",
                    }
                  : p
              )
            );
          },
          item.controller.signal
        );

        // Immediately insert the real document card into the library container grid and remove optimistic card
        setDocs((prev) => [doc, ...prev.filter((d) => d.id !== doc.id)]);
        setPendingUploads((prev) => prev.filter((p) => p.tempId !== item.tempId));
        const pagesNote = doc.total_pages > 0 ? ` (${doc.total_pages} صفحة)` : "";
        showToast(`تم إدراج «${doc.title}»${pagesNote} في المكتبة`, doc.id);
      } catch (e) {
        if (item.controller.signal.aborted) {
          setPendingUploads((prev) => prev.filter((p) => p.tempId !== item.tempId));
          return;
        }
        const msg = e instanceof Error ? e.message : "تعذّر استيراد الملف";
        setPendingUploads((prev) =>
          prev.map((p) =>
            p.tempId === item.tempId ? { ...p, stage: "error", errorMsg: msg, speedBps: 0 } : p
          )
        );
      }
    },
    []
  );

  const handleImportFiles = (fileList: FileList | File[] | null | undefined) => {
    setError(null);
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    const pdfs = files.filter((f) => f.name.toLowerCase().endsWith(".pdf"));
    if (pdfs.length === 0) {
      setError("يُرجى اختيار ملف بصيغة PDF فقط.");
      if (fileInputRef.current) fileInputRef.current.value = "";
      return;
    }

    const snapshotSettings = { ...settings };
    const newItems: PendingUpload[] = pdfs.map((file, idx) => ({
      tempId: `up_${Date.now()}_${idx}_${Math.random().toString(36).slice(2, 7)}`,
      file,
      title: file.name.replace(/\.pdf$/i, ""),
      pct: 1,
      uploadedBytes: 0,
      totalBytes: file.size,
      speedBps: 0,
      stage: "uploading",
      controller: new AbortController(),
    }));

    // Insert instantly into the Library container grid at 0 ms!
    setPendingUploads((prev) => [...newItems, ...prev]);
    if (fileInputRef.current) fileInputRef.current.value = "";

    // Start fast uploads immediately in background
    newItems.forEach((item) => {
      void runSingleUpload(item, snapshotSettings);
    });
  };

  const retryPendingUpload = (tempId: string) => {
    const target = pendingUploads.find((p) => p.tempId === tempId);
    if (!target) return;
    const refreshed: PendingUpload = {
      ...target,
      pct: 1,
      uploadedBytes: 0,
      speedBps: 0,
      stage: "uploading",
      errorMsg: undefined,
      controller: new AbortController(),
    };
    setPendingUploads((prev) => prev.map((p) => (p.tempId === tempId ? refreshed : p)));
    void runSingleUpload(refreshed, { ...settings });
  };

  const cancelOrRemovePending = (tempId: string) => {
    const target = pendingUploads.find((p) => p.tempId === tempId);
    if (target) {
      target.controller.abort();
    }
    setPendingUploads((prev) => prev.filter((p) => p.tempId !== tempId));
  };

  const filteredDocs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return docs;
    return docs.filter((d) => d.title.toLowerCase().includes(q));
  }, [docs, searchQuery]);

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleBottomPdf = () => {
    const targetId = selectedIds.size > 0 ? Array.from(selectedIds)[0] : docs[0]?.id;
    if (!targetId) {
      showToast("استورد ملف PDF أولاً");
      return;
    }
    const doc = docs.find((d) => d.id === targetId);
    if (doc?.output_ready) {
      window.location.href = documentDownloadUrl(doc.id);
    } else {
      router.push(`/studio/${targetId}`);
    }
  };

  const handleBottomExport = () => {
    const targetId = selectedIds.size > 0 ? Array.from(selectedIds)[0] : docs[0]?.id;
    if (!targetId) {
      showToast("استورد ملف PDF أولاً");
      return;
    }
    router.push(`/studio/${targetId}/export`);
  };

  const handleBottomDelete = async () => {
    if (!selectMode) {
      if (docs.length === 0) {
        showToast("المكتبة فارغة حالياً");
        return;
      }
      setSelectMode(true);
      showToast("حدد الملفات المراد حذفها ثم اضغط «حذف» مرة أخرى");
      return;
    }
    if (selectedIds.size === 0) {
      setSelectMode(false);
      return;
    }
    const ids = Array.from(selectedIds);
    await Promise.all(ids.map((id) => api.deleteDocument(id).catch(() => {})));
    setDocs((prev) => prev.filter((d) => !selectedIds.has(d.id)));
    setSelectedIds(new Set());
    setSelectMode(false);
    showToast(`تم حذف ${ids.length} ملف`);
  };

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragActive(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragActive(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setDragActive(false);
        handleImportFiles(e.dataTransfer.files);
      }}
      className="min-h-screen bg-white pb-28"
    >
      {/* Hidden file picker (supports selecting one or multiple PDFs) */}
      <input
        ref={fileInputRef}
        type="file"
        accept=".pdf,application/pdf"
        multiple
        className="hidden"
        onChange={(e) => handleImportFiles(e.target.files)}
      />

      {/* ---------- Exact vFlat Top Header (المكتبة vFlat) ---------- */}
      <header className="sticky top-0 z-30 border-b border-[#efefef] bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-2">
            <h1 className="flex items-baseline gap-1.5 text-[23px] font-bold tracking-tight text-[#14171f]">
              <span>المكتبة</span>
              <span className="font-extrabold text-[#23c2a2]">vFlat</span>
            </h1>
            {selectMode && (
              <span className="mr-2 rounded-full bg-[#ebfbf7] px-2.5 py-0.5 text-xs font-bold text-[#158d75]">
                محدد: {selectedIds.size}
              </span>
            )}
          </div>

          <div className="flex items-center gap-1">
            {selectMode && (
              <button
                type="button"
                onClick={() => {
                  setSelectMode(false);
                  setSelectedIds(new Set());
                }}
                className="rounded-full px-3 py-1.5 text-xs font-bold text-slate-600 hover:bg-slate-100"
              >
                إلغاء التحديد
              </button>
            )}
            <button
              type="button"
              onClick={() => setApiKeysOpen(true)}
              className="inline-flex h-9 items-center gap-1.5 rounded-full border border-gray-200 bg-gray-50 px-3 text-xs font-bold text-[#1f2937] transition hover:border-[#23c2a2] hover:bg-[#ebfbf7] hover:text-[#158d75]"
              title="إضافة وإدارة مفاتيح API بأمان"
            >
              <KeyRound className="h-3.5 w-3.5 text-[#1cad90]" />
              <span className="hidden sm:inline">مفاتيح API</span>
              <span
                className={`h-2 w-2 rounded-full ${
                  engines.some((e) => e.kind === "cloud" && e.available)
                    ? "bg-emerald-500"
                    : "bg-amber-400"
                }`}
              />
            </button>
            <button
              type="button"
              onClick={() => setSearchOpen((v) => !v)}
              className="flex h-10 w-10 items-center justify-center rounded-full text-[#1f2937] transition hover:bg-gray-100"
              aria-label="بحث في المكتبة"
            >
              <Search className="h-5 w-5" />
            </button>
            <button
              type="button"
              onClick={() => setSettingsSheetOpen(true)}
              className="flex h-10 w-10 items-center justify-center rounded-full text-[#1f2937] transition hover:bg-gray-100"
              aria-label="إعدادات الاستيراد"
            >
              <MoreVertical className="h-5 w-5" />
            </button>
          </div>
        </div>

        {searchOpen && (
          <div className="mx-auto max-w-6xl border-t border-gray-100 px-4 py-2.5 sm:px-6">
            <div className="relative">
              <Search className="pointer-events-none absolute right-3.5 top-2.5 h-4 w-4 text-gray-400" />
              <input
                type="text"
                autoFocus
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="ابحث باسم الملف في المكتبة..."
                className="w-full rounded-full border border-gray-200 bg-gray-50 py-2 pr-10 pl-9 text-sm focus:border-[#23c2a2] focus:bg-white focus:outline-none"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery("")}
                  className="absolute left-3 top-2.5 text-gray-400 hover:text-gray-600"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
          </div>
        )}
      </header>

      {/* Toast & Error banners */}
      {toast && (
        <div className="sticky top-16 z-20 flex items-center justify-center gap-3 bg-[#14171f] px-4 py-2 text-center text-xs font-semibold text-white">
          <span className="truncate">{toast.msg}</span>
          {toast.docId && (
            <Link
              href={`/studio/${toast.docId}`}
              className="shrink-0 rounded-full bg-[#23c2a2] px-3 py-0.5 text-[11px] font-bold text-white transition hover:bg-[#1aa88b]"
            >
              فتح الآن
            </Link>
          )}
        </div>
      )}
      {error && (
        <div className="mx-auto mt-4 flex max-w-xl items-center justify-between gap-2 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700">
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            {error}
          </span>
          <button type="button" onClick={() => setError(null)}>
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Drag-over highlight overlay */}
      {dragActive && (
        <div className="pointer-events-none fixed inset-4 z-50 flex flex-col items-center justify-center rounded-3xl border-4 border-dashed border-[#23c2a2] bg-[#ebfbf7]/90 backdrop-blur-xs">
          <VflatImportIcon className="h-14 w-14 text-[#1cad90]" />
          <p className="mt-3 text-xl font-bold text-[#14171f]">أفلت ملف PDF لاستيراده فوراً إلى المكتبة</p>
        </div>
      )}

      {/* ---------- Library Containers Grid (Exact vFlat Screenshot 1 Style) ---------- */}
      <main className="mx-auto max-w-6xl px-4 pt-6 sm:px-6">
        {loadingDocs ? (
          <div className="flex min-h-[50vh] items-center justify-center">
            <Loader2 className="h-8 w-8 animate-spin text-[#23c2a2]" />
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 sm:gap-x-6 md:grid-cols-4 lg:grid-cols-5">
            {pendingUploads.map((item) => (
              <UploadingDocCard
                key={item.tempId}
                item={item}
                onCancel={() => cancelOrRemovePending(item.tempId)}
                onRetry={() => retryPendingUpload(item.tempId)}
              />
            ))}

            {filteredDocs.map((doc) => (
              <LibraryDocCard
                key={doc.id}
                doc={doc}
                selectMode={selectMode}
                selected={selectedIds.has(doc.id)}
                onToggleSelect={() => toggleSelect(doc.id)}
              />
            ))}

            {/* Clean vFlat Import Card (always handy, and central when library is empty) */}
            <div className="flex flex-col">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="group flex aspect-[3/4.08] w-full flex-col items-center justify-center rounded-[14px] border-2 border-dashed border-gray-200 bg-[#f8f9fb] p-4 text-center transition hover:border-[#23c2a2] hover:bg-[#ebfbf7]/50"
              >
                <span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-white text-[#23c2a2] shadow-xs transition group-hover:scale-105">
                  <VflatImportIcon className="h-7 w-7" />
                </span>
                <span className="mt-3 text-sm font-bold text-[#1f2937]">استيراد ملف PDF</span>
                <span className="mt-1 text-[11px] text-gray-400">
                  اسحب الملف أو اضغط هنا (حتى {maxPages} صفحة)
                </span>
              </button>
              <span className="mt-2.5 px-1 text-xs font-medium text-gray-400">ملف جديد</span>
            </div>
          </div>
        )}
      </main>

      {/* ---------- Compact Floating Token Usage Pill ---------- */}
      {showTokenPill && (
        <TokenUsagePill
          usage={tokenUsage}
          onClick={() => {
            refreshTokenUsage();
            setTokenModalOpen(true);
          }}
        />
      )}

      {/* ---------- Token Usage Details Modal ---------- */}
      <TokenUsageModal
        open={tokenModalOpen}
        onClose={() => setTokenModalOpen(false)}
        usage={tokenUsage}
        onUpdated={setTokenUsage}
      />

      {/* ---------- Secure API Keys Modal ---------- */}
      <ApiKeysModal
        open={apiKeysOpen}
        onClose={() => setApiKeysOpen(false)}
        onUpdated={() => {
          refreshEngines();
          showToast("تم حفظ وتحديث مفتاح API المشفّر بنجاح");
        }}
      />

      {/* ---------- Floating Mint vFlat Button (Bottom-Left) ---------- */}
      <button
        type="button"
        onClick={() => fileInputRef.current?.click()}
        title="استيراد ملف PDF جديد"
        className="fixed bottom-24 left-6 z-30 flex h-14 w-14 items-center justify-center rounded-full bg-[#23c2a2] text-white shadow-[0_6px_20px_rgba(35,194,162,0.48)] transition hover:scale-105 hover:bg-[#1aa88b] active:scale-95"
      >
        <FolderPlus className="h-6 w-6" />
      </button>

      {/* ---------- Fixed Bottom vFlat Action Bar (5 Items RTL) ---------- */}
      <nav className="fixed inset-x-0 bottom-0 z-30 border-t border-[#eaecef] bg-white/98 backdrop-blur">
        <div className="mx-auto grid h-[74px] max-w-3xl grid-cols-5 items-center px-2">
          <BottomBarButton
            icon={<VflatImportIcon className="h-6 w-6" />}
            label="استيراد"
            onClick={() => fileInputRef.current?.click()}
          />
          <BottomBarButton
            icon={<VflatPdfIcon className="h-6 w-6" />}
            label="إنشاء PDF"
            onClick={handleBottomPdf}
          />
          <BottomBarButton
            icon={<VflatZipIcon className="h-6 w-6" />}
            label="تصدير ملفات"
            onClick={handleBottomExport}
          />
          <BottomBarButton
            icon={<Trash2 className="h-5 w-5" />}
            label={selectMode && selectedIds.size > 0 ? `حذف (${selectedIds.size})` : "حذف"}
            active={selectMode}
            danger={selectMode && selectedIds.size > 0}
            onClick={handleBottomDelete}
          />
          <BottomBarButton
            icon={<MoreHorizontal className="h-6 w-6" />}
            label="أكثر"
            onClick={() => setSettingsSheetOpen(true)}
          />
        </div>
      </nav>

      {/* ---------- Settings Sheet ("أكثر") ---------- */}
      {settingsSheetOpen && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/35 p-0 sm:items-center sm:p-4"
          onClick={() => setSettingsSheetOpen(false)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-white p-6 shadow-2xl sm:rounded-3xl animate-fade-up"
          >
            <div className="mb-5 flex items-center justify-between">
              <div>
                <h2 className="text-lg font-bold text-[#14171f]">إعدادات الاستيراد والمعالجة (vFlat)</h2>
                <p className="text-xs text-gray-500">تُطبَّق تلقائياً عند استيراد أي ملف PDF جديد</p>
              </div>
              <button
                type="button"
                onClick={() => setSettingsSheetOpen(false)}
                className="rounded-full p-2 text-gray-400 hover:bg-gray-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-5">
              <div>
                <p className="mb-2.5 text-xs font-bold text-gray-700">أسلوب تحسين الصور</p>
                <div className="space-y-2">
                  {DOC_TYPES.map((t) => {
                    const Icon = t.icon;
                    const active = settings.preset === t.id;
                    return (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => updateSettings({ preset: t.id, ...t.patch })}
                        className={`flex w-full items-center gap-3 rounded-2xl border p-3 text-right transition ${
                          active
                            ? "border-[#23c2a2] bg-[#ebfbf7]/60"
                            : "border-gray-200 hover:bg-gray-50"
                        }`}
                      >
                        <span
                          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${
                            active ? "bg-[#23c2a2] text-white" : "bg-gray-100 text-gray-600"
                          }`}
                        >
                          <Icon className="h-5 w-5" />
                        </span>
                        <div className="flex-1">
                          <div className="text-sm font-bold">{t.title}</div>
                          <div className="text-xs text-gray-500">{t.hint}</div>
                        </div>
                        {active && <Check className="h-4 w-4 text-[#1cad90]" />}
                      </button>
                    );
                  })}
                </div>
              </div>

              <OcrModeCard
                onModeChanged={() => {
                  refreshEngines();
                  showToast("تم تحديث وضع استخراج النصوص");
                }}
              />

              <div>
                <p className="mb-2.5 text-xs font-bold text-gray-700">محرك استخراج النصوص (عربي + إنجليزي)</p>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {(engines.length > 0
                    ? engines
                    : [
                        { id: "gemini_browser" as OcrEngineId, name: "Gemini مباشر من جهازك", kind: "browser" as const, available: false, description: "" },
                        { id: "mistral_ocr" as OcrEngineId, name: "Mistral OCR (ممتاز للعربي)", kind: "cloud" as const, available: false, description: "" },
                        { id: "openrouter" as OcrEngineId, name: "OpenRouter (Gemini / Qwen)", kind: "cloud" as const, available: false, description: "" },
                        { id: "gemini_hybrid" as OcrEngineId, name: "Gemini API", kind: "cloud" as const, available: false, description: "" },
                      ]
                  ).map((eng) => {
                    const active = settings.ocr_engine === eng.id;
                    return (
                      <button
                        key={eng.id}
                        type="button"
                        onClick={() => updateSettings({ ocr_engine: eng.id })}
                        className={`flex items-center justify-between rounded-xl border p-3 text-right text-xs transition ${
                          active
                            ? "border-[#23c2a2] bg-[#ebfbf7]/70 font-bold"
                            : "border-gray-200 hover:bg-gray-50"
                        }`}
                      >
                        <span className="flex items-center gap-2">
                          {eng.kind === "browser" ? (
                            <Smartphone className="h-4 w-4 text-[#1cad90]" />
                          ) : eng.kind === "cloud" ? (
                            <Cloud className="h-4 w-4 text-sky-500" />
                          ) : eng.id === "qari_hybrid" ? (
                            <Target className="h-4 w-4 text-[#1cad90]" />
                          ) : (
                            <Zap className="h-4 w-4 text-[#1cad90]" />
                          )}
                          <span>{eng.name}</span>
                        </span>
                        <span
                          className={`h-2 w-2 rounded-full ${
                            eng.available ? "bg-emerald-500" : "bg-gray-300"
                          }`}
                          title={eng.available ? "مفعّل وجاهز" : "يحتاج تفعيل"}
                        />
                      </button>
                    );
                  })}
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setSettingsSheetOpen(false);
                    setApiKeysOpen(true);
                  }}
                  className="mt-2.5 flex w-full items-center justify-between rounded-xl border border-[#23c2a2]/40 bg-[#ebfbf7]/60 px-3.5 py-2.5 text-xs font-bold text-[#158d75] transition hover:bg-[#ebfbf7]"
                >
                  <span className="flex items-center gap-2">
                    <KeyRound className="h-4 w-4" />
                    <span>إضافة / إدارة مفاتيح API السحابية بأمان</span>
                  </span>
                  <span className="text-[11px] font-semibold">تشفير Fernet ←</span>
                </button>
              </div>
              <div className="flex items-center justify-between gap-3 rounded-2xl border border-gray-200 bg-gray-50/70 p-3.5">
                <div>
                  <div className="text-xs font-bold text-[#14171f]">تحويل تلقائي لنص فور الاستيراد</div>
                  <div className="text-[11px] text-gray-500">
                    معطّل افتراضياً: تُعرض الصفحات أولاً لتختار منها أو تضغط «تحديد الكل»
                  </div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={Boolean(settings.auto_ocr)}
                  onClick={() => updateSettings({ auto_ocr: !settings.auto_ocr })}
                  className={`relative h-6 w-11 shrink-0 rounded-full transition ${
                    settings.auto_ocr ? "bg-[#23c2a2]" : "bg-gray-300"
                  }`}
                >
                  <span
                    className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${
                      settings.auto_ocr ? "right-0.5" : "right-[1.375rem]"
                    }`}
                  />
                </button>
              </div>

              {(settings.ocr_engine === "gemini_browser" ||
                settings.ocr_engine === "gemini_hybrid" ||
                settings.ocr_engine === "openrouter") && (
                <SmartOcrSaverPanel
                  tokenSaver={Boolean(settings.token_saver ?? true)}
                  textOnly={Boolean(settings.text_only ?? false)}
                  batchSize={settings.ocr_batch_size ?? 3}
                  onChange={(patch) => updateSettings(patch)}
                />
              )}

              <TokenOptionRow
                usage={tokenUsage}
                visible={showTokenPill}
                onToggleVisible={setShowTokenPill}
                onOpenDetails={() => {
                  setSettingsSheetOpen(false);
                  refreshTokenUsage();
                  setTokenModalOpen(true);
                }}
              />

              <RetentionStorageCard onCleaned={refreshDocs} />

              <AccountSecurityCard />
            </div>

            <button
              type="button"
              onClick={() => setSettingsSheetOpen(false)}
              className="btn-primary mt-6 w-full"
            >
              تم الحفظ
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/** Optimistic Uploading Card inserted immediately (0ms) into the vFlat Library Container Grid */
function UploadingDocCard({
  item,
  onCancel,
  onRetry,
}: {
  item: PendingUpload;
  onCancel: () => void;
  onRetry: () => void;
}) {
  const isError = item.stage === "error";
  const isFinalizing = item.stage === "finalizing";
  const radius = 26;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (Math.min(100, Math.max(0, item.pct)) / 100) * circumference;
  const speedText = formatSpeed(item.speedBps);

  return (
    <div className="flex flex-col animate-fade-up">
      <div
        className={`vflat-page-card relative aspect-[3/4.08] w-full overflow-hidden rounded-[14px] p-1.5 ${
          isError ? "!border-rose-300 bg-rose-50/40" : "!border-[#23c2a2]/60"
        }`}
      >
        <div
          className={`flex h-full w-full flex-col items-center justify-center rounded-[9px] p-3 text-center ${
            isError
              ? "bg-rose-50/70"
              : "bg-gradient-to-b from-[#f4fcf9] via-[#f8fafc] to-[#eff8f5]"
          }`}
        >
          {isError ? (
            <>
              <span className="flex h-12 w-12 items-center justify-center rounded-full bg-rose-100 text-rose-600">
                <AlertCircle className="h-6 w-6" />
              </span>
              <p className="mt-2.5 line-clamp-2 text-[11px] font-bold text-rose-700">
                {item.errorMsg || "تعذّر رفع الملف"}
              </p>
              <button
                type="button"
                onClick={onRetry}
                className="mt-2.5 inline-flex items-center gap-1 rounded-full bg-[#23c2a2] px-3 py-1 text-[11px] font-bold text-white shadow-xs transition hover:bg-[#1aa88b]"
              >
                <RefreshCw className="h-3 w-3" />
                <span>إعادة المحاولة</span>
              </button>
            </>
          ) : (
            <>
              <div className="relative flex h-16 w-16 items-center justify-center">
                <svg className="h-16 w-16 -rotate-90" viewBox="0 0 64 64">
                  <circle
                    cx="32"
                    cy="32"
                    r={radius}
                    fill="none"
                    stroke="#e5e7eb"
                    strokeWidth="4.5"
                  />
                  <circle
                    cx="32"
                    cy="32"
                    r={radius}
                    fill="none"
                    stroke="#23c2a2"
                    strokeWidth="4.5"
                    strokeLinecap="round"
                    strokeDasharray={circumference}
                    strokeDashoffset={offset}
                    className="transition-all duration-150"
                  />
                </svg>
                <span className="absolute text-xs font-extrabold tabular-nums text-[#158d75]">
                  {isFinalizing ? (
                    <Loader2 className="h-4 w-4 animate-spin text-[#23c2a2]" />
                  ) : (
                    `${item.pct}%`
                  )}
                </span>
              </div>

              <p className="mt-2.5 text-[11px] font-bold text-[#158d75]">
                {isFinalizing ? "جاري الإدراج..." : "جاري الرفع السريع"}
              </p>
              <p className="mt-0.5 text-[10px] font-medium tabular-nums text-gray-500">
                {formatBytes(item.uploadedBytes)} / {formatBytes(item.totalBytes)}
              </p>
              {speedText && !isFinalizing && (
                <p className="mt-0.5 text-[10px] font-semibold tabular-nums text-[#1cad90]">
                  {speedText}
                </p>
              )}

              {/* Slim live bottom bar */}
              <div className="absolute inset-x-3 bottom-3 h-1.5 overflow-hidden rounded-full bg-gray-200/80">
                <div
                  className="h-full rounded-full bg-[#23c2a2] transition-all duration-150"
                  style={{ width: `${item.pct}%` }}
                />
              </div>
            </>
          )}
        </div>

        {/* Cancel / Dismiss button */}
        <button
          type="button"
          onClick={onCancel}
          title={isError ? "إزالة" : "إلغاء الرفع"}
          className="absolute left-2.5 top-2.5 flex h-6 w-6 items-center justify-center rounded-full bg-black/55 text-white backdrop-blur-xs transition hover:bg-rose-600"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="mt-2.5 px-0.5 text-right">
        <p className="truncate text-[15px] font-bold text-[#181b22]">{item.title}</p>
        <div className="mt-1 flex items-center gap-1.5 text-[12px] font-medium text-[#1cad90]">
          {isError ? (
            <span className="text-rose-600">فشل الاستيراد</span>
          ) : (
            <span>{isFinalizing ? "جاري حفظ الصفحات..." : `جاري الرفع (${item.pct}%)`}</span>
          )}
        </div>
      </div>
    </div>
  );
}

/** Single Document Container Card in the vFlat Library (matches Screenshot 1!) */
function LibraryDocCard({
  doc,
  selectMode,
  selected,
  onToggleSelect,
}: {
  doc: DocumentOut;
  selectMode: boolean;
  selected: boolean;
  onToggleSelect: () => void;
}) {
  const [coverFailed, setCoverFailed] = useState(false);
  const active = ACTIVE_STATES.includes(doc.status);
  const isStaging = doc.status === "queued" || doc.status === "ingesting";
  const pageCount = doc.total_pages || doc.source_page_count || 0;
  const expiry = formatTimeRemaining(doc.expires_at);

  useEffect(() => {
    setCoverFailed(false);
  }, [doc.id, doc.done_pages, doc.status]);

  const containerInner = (
    <div
      className={`vflat-page-card relative aspect-[3/4.08] w-full overflow-hidden rounded-[14px] p-1.5 ${
        selected ? "!border-[#23c2a2] ring-2 ring-[#23c2a2]/30" : ""
      }`}
    >
      {!coverFailed ? (
        <div className="h-full w-full overflow-hidden rounded-[9px] bg-[#f4f5f7]">
          <img
            src={documentCoverUrl(doc.id, doc.done_pages > 0 ? "1" : "0")}
            alt={doc.title}
            loading="lazy"
            onError={() => setCoverFailed(true)}
            className="h-full w-full object-cover object-top"
          />
        </div>
      ) : (
        /* Soft gray folder placeholder matching Screenshot 1's "المجلد الإفتراضى" */
        <div className="flex h-full w-full items-center justify-center rounded-[10px] bg-[#f2f3f5]">
          <Folder className="h-14 w-14 fill-[#dcdfe4] text-[#dcdfe4]" />
        </div>
      )}

      {/* Subtle processing badge while background worker enhances/OCRs */}
      {active && (
        <span className="absolute left-2.5 top-2.5 inline-flex items-center gap-1 rounded-full bg-black/70 px-2 py-0.5 text-[10px] font-bold text-white backdrop-blur-xs">
          <Loader2 className="h-3 w-3 animate-spin text-[#23c2a2]" />
          {isStaging ? "تجهيز..." : `${Math.round(doc.progress)}%`}
        </span>
      )}

      {/* Selection checkbox circle */}
      {selectMode && (
        <span
          className={`absolute right-2.5 top-2.5 flex h-6 w-6 items-center justify-center rounded-full border-2 shadow-xs ${
            selected
              ? "border-[#23c2a2] bg-[#23c2a2] text-white"
              : "border-white bg-black/25 text-transparent"
          }`}
        >
          <Check className="h-3.5 w-3.5" />
        </span>
      )}
    </div>
  );

  return (
    <div className="flex flex-col animate-fade-up">
      {selectMode ? (
        <button type="button" onClick={onToggleSelect} className="text-right">
          {containerInner}
        </button>
      ) : (
        <Link href={`/studio/${doc.id}`} className="block">
          {containerInner}
        </Link>
      )}

      <div className="mt-2.5 px-0.5 text-right">
        <Link
          href={`/studio/${doc.id}`}
          className="block truncate text-[15px] font-bold text-[#181b22] hover:text-[#1cad90]"
        >
          {doc.title}
        </Link>
        <div className="mt-1 flex items-center gap-1.5 text-[13px] font-medium text-[#6b7280]">
          <span className="tabular-nums">{pageCount}</span>
          <StackedPagesIcon className="h-3.5 w-3.5" />
          {(doc.ocr_done_pages ?? 0) > 0 && (
            <span className="mr-auto rounded bg-[#ebfbf7] px-1.5 py-0.5 text-[10px] font-bold text-[#158d75]">
              T {doc.ocr_done_pages}
            </span>
          )}
        </div>
        {expiry && (
          <div
            className={`mt-1 inline-flex items-center gap-1 text-[10px] font-semibold ${
              expiry.urgent ? "text-amber-600" : "text-gray-400"
            }`}
            title="يُحذف الملف تلقائياً بعد يومين من الرفع لتوفير المساحة"
          >
            <Clock className="h-2.5 w-2.5" />
            <span>حذف تلقائي: {expiry.text}</span>
          </div>
        )}
      </div>
    </div>
  );
}

function BottomBarButton({
  icon,
  label,
  onClick,
  active,
  danger,
}: {
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
  active?: boolean;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex flex-col items-center justify-center gap-1 rounded-xl py-1.5 text-center transition ${
        danger
          ? "text-rose-600"
          : active
            ? "text-[#1cad90]"
            : "text-[#1f2937] hover:bg-gray-50 hover:text-[#1cad90]"
      }`}
    >
      {icon}
      <span className="text-[11px] font-bold leading-tight">{label}</span>
    </button>
  );
}
