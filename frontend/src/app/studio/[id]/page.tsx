"use client";

import { Suspense, use, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  AlertCircle,
  ArrowRight,
  Check,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  Clock,
  Cloud,
  Copy,
  Download,
  Eye,
  FileOutput,
  Hash,
  KeyRound,
  Loader2,
  MoreHorizontal,
  MoreVertical,
  Pause,
  Pencil,
  Play,
  RefreshCw,
  RotateCw,
  Save,
  Search,
  Share2,
  Smartphone,
  Sparkles,
  Square,
  Target,
  Trash2,
  X,
  Zap,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { BeforeAfterSlider } from "@/components/BeforeAfterSlider";
import { ApiKeysModal, RetentionStorageCard } from "@/components/ApiKeysModal";
import { OcrModeCard } from "@/components/OcrModeCard";
import {
  SmartOcrSaverPanel,
  TokenOptionRow,
  TokenUsageModal,
  TokenUsagePill,
  useTokenUsage,
} from "@/components/TokenUsageWidget";
import {
  VflatImportIcon,
  VflatOcrTextIcon,
  VflatPageProcessingOverlay,
  VflatPageTBadge,
  VflatPdfIcon,
  VflatRunOcrFloatButton,
  VflatViewerModePill,
  VflatViewerWorkPill,
} from "@/components/VflatIcons";
import {
  api,
  documentDownloadUrl,
  eventsStreamUrl,
  fastImportPdf,
  formatBytes,
  formatEta,
  formatTimeRemaining,
  pageImageUrl,
} from "@/lib/api";
import {
  BROWSER_GEMINI_EVENT,
  hydrateBrowserEngines,
  isBrowserGeminiConfigured,
  runBrowserGeminiDocumentOcr,
  type BrowserOcrProgress,
} from "@/lib/browserGemini";
import type {
  ApiProviderId,
  ColorMode,
  DocumentOut,
  EngineInfo,
  OcrEngineId,
  PageDetail,
  PageOut,
  ProcessingSettings,
  SearchHit,
} from "@/lib/types";

const ACTIVE_DOC_STATES = ["queued", "ingesting", "processing", "assembling"];

function StudioInner({ id }: { id: string }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialPageParam = searchParams.get("page");

  const [doc, setDoc] = useState<DocumentOut | null>(null);
  const [pages, setPages] = useState<PageOut[]>([]);
  const [engines, setEngines] = useState<EngineInfo[]>([]);
  const [loading, setLoading] = useState(true);

  // Grid display options (3 columns by default — exact vFlat Screenshot 2 layout!)
  const [cols, setCols] = useState<3 | 4 | 5>(3);
  const [showOriginalInGrid, setShowOriginalInGrid] = useState(false);
  const [imgBust, setImgBust] = useState(1);

  // Title inline rename
  const [editingTitle, setEditingTitle] = useState(false);
  const [titleDraft, setTitleDraft] = useState("");

  // Multi-select mode in grid
  const [selectMode, setSelectMode] = useState(false);
  const [selectedPageIds, setSelectedPageIds] = useState<Set<string>>(new Set());

  // Opened single-page inspector modal (null = showing the vFlat grid)
  const [openPageId, setOpenPageId] = useState<string | null>(initialPageParam);
  const [viewerTab, setViewerTab] = useState<"image" | "text">("image");
  const [splitCompare, setSplitCompare] = useState(false);
  const [detail, setDetail] = useState<PageDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [viewMode, setViewMode] = useState<"compare" | "clean" | "orig">("clean");
  const [showOcrBoxes, setShowOcrBoxes] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [activeLineIdx, setActiveLineIdx] = useState<number | null>(null);
  const [draftText, setDraftText] = useState("");
  const [textDirty, setTextDirty] = useState(false);
  const [savingText, setSavingText] = useState(false);
  const [copied, setCopied] = useState(false);
  const [reColor, setReColor] = useState<ColorMode>("bw");
  const [reDewarp, setReDewarp] = useState(true);
  const [showPageEnhancePop, setShowPageEnhancePop] = useState(false);
  const [reprocessing, setReprocessing] = useState(false);
  const [quickOcrBusy, setQuickOcrBusy] = useState(false);
  const [cancellingPage, setCancellingPage] = useState(false);
  const [ocrStartBanner, setOcrStartBanner] = useState(false);
  const ocrBannerTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Search drawer
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [searchHits, setSearchHits] = useState<SearchHit[]>([]);
  const [searchTotal, setSearchTotal] = useState<number | null>(null);
  const [highlightBoxes, setHighlightBoxes] = useState<[number, number, number, number][]>([]);

  // Bottom bar sheets: "نص" (OCR), "أكثر" (More), Jump to page, API keys
  const [ocrSheetOpen, setOcrSheetOpen] = useState(false);
  const [moreSheetOpen, setMoreSheetOpen] = useState(false);
  const [apiKeysOpen, setApiKeysOpen] = useState(false);
  const [apiKeysInitialTab, setApiKeysInitialTab] = useState<ApiProviderId>("gemini_browser");
  const [jumpModalOpen, setJumpModalOpen] = useState(false);
  const [jumpInput, setJumpInput] = useState("");
  const [ocrEnginePick, setOcrEnginePick] = useState<OcrEngineId>("gemini_browser");
  const [ocrScope, setOcrScope] = useState<"selected" | "unrecognized" | "all">("unrecognized");
  const [rangeOpen, setRangeOpen] = useState(false);
  const [rangeFrom, setRangeFrom] = useState("1");
  const [rangeTo, setRangeTo] = useState("");
  const [tokenSaver, setTokenSaver] = useState(true);
  const [textOnly, setTextOnly] = useState(false);
  const [ocrBatchSize, setOcrBatchSize] = useState(3);
  const [ocrRunningReq, setOcrRunningReq] = useState(false);
  const [browserOcr, setBrowserOcr] = useState<BrowserOcrProgress | null>(null);
  const browserAbortRef = useRef<AbortController | null>(null);
  const [tokenModalOpen, setTokenModalOpen] = useState(false);
  const {
    usage: tokenUsage,
    setUsage: setTokenUsage,
    visible: showTokenPill,
    setVisible: setShowTokenPill,
    refresh: refreshTokenUsage,
  } = useTokenUsage(id, 4500);

  // Quick import from inside document view
  const importInputRef = useRef<HTMLInputElement>(null);
  const [importingNew, setImportingNew] = useState(false);
  const [importPct, setImportPct] = useState(0);

  const [dirtyEdits, setDirtyEdits] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const gridScrollRef = useRef<HTMLDivElement>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3200);
  };

  const showOcrStartSnackbar = useCallback(() => {
    setOcrStartBanner(true);
    refreshTokenUsage();
    if (ocrBannerTimerRef.current) clearTimeout(ocrBannerTimerRef.current);
    ocrBannerTimerRef.current = setTimeout(() => setOcrStartBanner(false), 4600);
  }, [refreshTokenUsage]);

  const fetchAll = useCallback(async () => {
    try {
      const [d, list] = await Promise.all([api.getDocument(id), api.listPages(id)]);
      setDoc(d);
      setPages(list);
      setTitleDraft((prev) => (prev ? prev : d.title));
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "تعذّر تحميل المستند");
    } finally {
      setLoading(false);
    }
  }, [id]);

  const refreshEngines = useCallback(() => {
    api
      .getEngines()
      .then((res) => {
        const list = hydrateBrowserEngines(res.engines);
        setEngines(list);
        const avail = list.find((e) => e.available);
        if (avail) {
          setOcrEnginePick((prev) => {
            const curAvail = list.find((e) => e.id === prev)?.available;
            return curAvail ? prev : avail.id;
          });
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    fetchAll();
    refreshEngines();
    window.addEventListener(BROWSER_GEMINI_EVENT, refreshEngines);

    // Live SSE progress updates while background worker enhances/OCRs pages!
    const es = new EventSource(eventsStreamUrl(id));
    es.addEventListener("progress", (ev) => {
      try {
        const d = JSON.parse((ev as MessageEvent).data) as DocumentOut;
        setDoc(d);
        api.listPages(id).then((list) => {
          setPages(list);
          setImgBust((b) => b + 1);
          refreshTokenUsage();
        }).catch(() => {});
      } catch {}
    });
    return () => {
      es.close();
      window.removeEventListener(BROWSER_GEMINI_EVENT, refreshEngines);
    };
  }, [id, fetchAll, refreshEngines, refreshTokenUsage]);

  // Warn before accidentally closing tab while direct browser OCR is running, and abort cleanly on unmount
  useEffect(() => {
    if (!browserOcr?.running) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [browserOcr?.running]);

  useEffect(() => {
    return () => {
      browserAbortRef.current?.abort();
    };
  }, []);

  const loadDetail = useCallback(async (pid: string, silent = false) => {
    if (!silent) {
      setLoadingDetail(true);
      setActiveLineIdx(null);
      setShowPageEnhancePop(false);
      setTextDirty(false);
    }
    try {
      const d = await api.getPageDetail(pid);
      setDetail(d);
      if (!silent) {
        setDraftText(d.raw_text || "");
        setReColor(((d.overrides?.color_mode as ColorMode) || "bw") as ColorMode);
        setReDewarp(Boolean(d.overrides?.dewarp ?? true));
      } else {
        setTextDirty((dirty) => {
          if (!dirty) setDraftText(d.raw_text || "");
          return dirty;
        });
      }
    } finally {
      if (!silent) setLoadingDetail(false);
    }
  }, []);

  useEffect(() => {
    if (openPageId) {
      loadDetail(openPageId, false).catch(() => {});
    } else {
      setDetail(null);
      setSplitCompare(false);
    }
  }, [openPageId, loadDetail]);

  const hasActivePages =
    pages.some((p) => p.status === "pending" || p.status === "processing" || p.status === "ocr_pending" || p.status === "ocr") ||
    Boolean(doc && ACTIVE_DOC_STATES.includes(doc.status));

  // Fast live polling (1.2s) while any server-side page is queued/running so vFlat T-ring & viewer pills animate in real time
  useEffect(() => {
    if (!hasActivePages || browserOcr?.running) return;
    const iv = setInterval(() => {
      Promise.all([api.getDocument(id), api.listPages(id)])
        .then(([d, list]) => {
          setDoc(d);
          setPages(list);
          setImgBust((b) => b + 1);
          refreshTokenUsage();
        })
        .catch(() => {});
      if (openPageId) {
        loadDetail(openPageId, true).catch(() => {});
      }
    }, 1200);
    return () => clearInterval(iv);
  }, [hasActivePages, id, openPageId, loadDetail, refreshTokenUsage]);

  // Row virtualizer so 1,000 page containers scroll effortlessly at 60fps
  const rowCount = Math.ceil(pages.length / cols);
  const rowVirtualizer = useVirtualizer({
    count: rowCount,
    getScrollElement: () => gridScrollRef.current,
    estimateSize: () => (cols === 3 ? 330 : cols === 4 ? 270 : 230),
    overscan: 3,
  });

  useEffect(() => {
    rowVirtualizer.measure();
  }, [cols, pages.length, rowVirtualizer]);

  const saveTitle = async () => {
    setEditingTitle(false);
    if (!doc || !titleDraft.trim() || titleDraft.trim() === doc.title) return;
    try {
      const updated = await api.renameDocument(doc.id, titleDraft.trim());
      setDoc(updated);
    } catch {}
  };

  const toggleSelectPage = (pid: string) => {
    setSelectedPageIds((prev) => {
      const next = new Set(prev);
      if (next.has(pid)) next.delete(pid);
      else next.add(pid);
      return next;
    });
  };

  const selectAllPages = () => {
    if (selectedPageIds.size === pages.length && pages.length > 0) {
      setSelectedPageIds(new Set());
      setSelectMode(false);
    } else {
      setSelectedPageIds(new Set(pages.map((p) => p.id)));
    }
  };

  const selectUnrecognizedPages = () => {
    const unrec = pages.filter((p) => !p.has_text).map((p) => p.id);
    setSelectedPageIds(new Set(unrec));
  };

  const applyPageRange = (e: React.FormEvent) => {
    e.preventDefault();
    const fromN = Math.max(1, parseInt(rangeFrom || "1", 10) || 1);
    const toN = Math.min(pages.length, parseInt(rangeTo || String(pages.length), 10) || pages.length);
    const lo = Math.min(fromN, toN);
    const hi = Math.max(fromN, toN);
    const ids = pages.filter((p) => p.index >= lo && p.index <= hi).map((p) => p.id);
    setSelectedPageIds(new Set(ids));
    setRangeOpen(false);
    showToast(`تم تحديد الصفحات من ${lo} إلى ${hi} (${ids.length} صفحة)`);
  };

  const openOcrModal = (preferredScope?: "selected" | "unrecognized" | "all") => {
    setErrMsg(null);
    if (preferredScope) {
      setOcrScope(preferredScope);
    } else if (selectedPageIds.size > 0) {
      setOcrScope("selected");
    } else if (pages.some((p) => !p.has_text)) {
      setOcrScope("unrecognized");
    } else {
      setOcrScope("all");
    }
    setOcrSheetOpen(true);
  };

  const handleBatchAction = async (action: "delete" | "rotate_cw") => {
    if (selectedPageIds.size === 0) return;
    const ids = Array.from(selectedPageIds);
    await api.batchPages(id, ids, action);
    setSelectedPageIds(new Set());
    setSelectMode(false);
    setDirtyEdits(true);
    setImgBust((b) => b + 1);
    await fetchAll();
    showToast(action === "delete" ? `تم حذف ${ids.length} صفحة` : `تم تدوير ${ids.length} صفحة`);
  };

  const openApiKeysFor = (tab: ApiProviderId = "gemini_browser") => {
    setApiKeysInitialTab(tab);
    setApiKeysOpen(true);
  };

  const stopBrowserGeminiOcr = useCallback(() => {
    browserAbortRef.current?.abort();
    browserAbortRef.current = null;
    setBrowserOcr(null);
    showToast("تم إيقاف الاستخراج المباشر (الصفحات المكتملة محفوظة بأمان)");
    fetchAll();
    if (openPageId) loadDetail(openPageId, true).catch(() => {});
  }, [fetchAll, openPageId, loadDetail]);

  const startBrowserGeminiOcr = useCallback(
    async (targetIds: string[]) => {
      if (targetIds.length === 0) {
        showToast("لا توجد صفحات مطلوبة للاستخراج");
        return;
      }
      if (!isBrowserGeminiConfigured()) {
        setOcrSheetOpen(false);
        openApiKeysFor("gemini_browser");
        showToast("أضف مفتاح Gemini المجاني في تبويب «جهازك» أولاً");
        return;
      }

      browserAbortRef.current?.abort();
      const ctrl = new AbortController();
      browserAbortRef.current = ctrl;

      const targetSet = new Set(targetIds);
      setOcrSheetOpen(false);
      setSelectedPageIds(new Set());
      setSelectMode(false);
      setPages((prev) =>
        prev.map((p) => (targetSet.has(p.id) ? { ...p, status: "ocr_pending", error: null } : p))
      );
      if (openPageId && targetSet.has(openPageId)) {
        setDetail((prev) => (prev && prev.id === openPageId ? { ...prev, status: "ocr_pending", error: null } : prev));
      }
      setBrowserOcr({
        running: true,
        total: targetIds.length,
        completed: 0,
        failed: 0,
        activePageIds: [],
        statusText: "جاري تجهيز الصور والاتصال بـ Gemini من جهازك...",
      });

      const savedSoFar = new Set<string>();

      try {
        const res = await runBrowserGeminiDocumentOcr({
          docId: id,
          pageIds: targetIds,
          tokenSaver,
          textOnly,
          batchSize: ocrBatchSize,
          signal: ctrl.signal,
          onProgress: (prog) => {
            setBrowserOcr(prog);
            const actSet = new Set(prog.activePageIds);
            setPages((prev) =>
              prev.map((p) => {
                if (savedSoFar.has(p.id) || !targetSet.has(p.id)) return p;
                if (actSet.has(p.id)) return { ...p, status: "ocr", error: null };
                return p;
              })
            );
            if (openPageId && actSet.has(openPageId)) {
              setDetail((prev) => (prev && prev.id === openPageId ? { ...prev, status: "ocr", error: null } : prev));
            }
          },
          onBatchSaved: (updatedDoc, savedPageIds) => {
            for (const sp of savedPageIds) savedSoFar.add(sp);
            setDoc(updatedDoc);
            refreshTokenUsage();
            api
              .listPages(id)
              .then((list) => {
                setPages((prev) => {
                  const activeUi = new Map(
                    prev
                      .filter((p) => targetSet.has(p.id) && !savedSoFar.has(p.id) && (p.status === "ocr" || p.status === "ocr_pending"))
                      .map((p) => [p.id, p.status])
                  );
                  return list.map((p) => {
                    const uiSt = activeUi.get(p.id);
                    return uiSt ? { ...p, status: uiSt } : p;
                  });
                });
              })
              .catch(() => {});
            if (openPageId && savedPageIds.includes(openPageId)) {
              loadDetail(openPageId, true).catch(() => {});
            }
          },
        });

        if (!ctrl.signal.aborted) {
          setBrowserOcr(null);
          browserAbortRef.current = null;
          await fetchAll();
          if (openPageId) loadDetail(openPageId, true).catch(() => {});
          refreshTokenUsage();
          if (res.failed > 0 && res.completed === 0) {
            setErrMsg(res.lastError || "تعذّر استخراج النصوص عبر Gemini من جهازك");
            showToast(res.lastError || "تعذّر استخراج النصوص عبر Gemini من جهازك");
          } else if (res.failed > 0) {
            showToast(`اكتمل استخراج ${res.completed} صفحة (تعذّر ${res.failed}: ${res.lastError || ""})`);
          } else {
            showToast(`تم استخراج ${res.completed} صفحة بنجاح عبر Gemini من جهازك!`);
          }
        }
      } catch (e) {
        if (!ctrl.signal.aborted) {
          const msg = e instanceof Error ? e.message : "تعذّر الاستخراج المباشر";
          setBrowserOcr(null);
          browserAbortRef.current = null;
          setErrMsg(msg);
          showToast(msg);
          fetchAll();
          if (openPageId) loadDetail(openPageId, true).catch(() => {});
        }
      }
    },
    [id, tokenSaver, textOnly, ocrBatchSize, openPageId, fetchAll, loadDetail, refreshTokenUsage]
  );

  const handleStartOcr = async () => {
    setErrMsg(null);
    if (ocrScope === "selected" && selectedPageIds.size === 0) {
      setErrMsg("يرجى تحديد صفحة واحدة على الأقل أو اختيار «تحديد الكل».");
      return;
    }
    const targetList =
      ocrScope === "selected"
        ? pages.filter((p) => selectedPageIds.has(p.id)).map((p) => p.id)
        : ocrScope === "unrecognized"
          ? pages.filter((p) => !p.has_text).map((p) => p.id)
          : pages.map((p) => p.id);

    if (ocrEnginePick === "gemini_browser") {
      await startBrowserGeminiOcr(targetList);
      return;
    }

    const targetIdSet = new Set(targetList);

    setOcrRunningReq(true);
    try {
      const updated = await api.runDocumentOcr(id, {
        ocr_engine: ocrEnginePick,
        scope: ocrScope,
        page_ids: ocrScope === "selected" ? Array.from(selectedPageIds) : [],
        token_saver: tokenSaver,
        text_only: textOnly,
        ocr_batch_size: ocrBatchSize,
      });
      setDoc(updated);
      // Immediately reflect vFlat 'waiting' gray T-circle inside targeted containers
      setPages((prev) =>
        prev.map((p) => (targetIdSet.has(p.id) ? { ...p, status: "pending", error: null } : p))
      );
      setOcrSheetOpen(false);
      setSelectedPageIds(new Set());
      setSelectMode(false);
      showOcrStartSnackbar();
      await fetchAll();
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : "تعذّر بدء استخراج النص");
    } finally {
      setOcrRunningReq(false);
    }
  };

  /** Direct 1-tap OCR start for the currently opened page inside the vFlat Single-Page Viewer (video 00:15 -> 00:16) */
  const handleQuickSinglePageOcr = async (pid: string) => {
    const picked = engines.find((e) => e.id === ocrEnginePick && e.available) || engines.find((e) => e.available);
    if (!picked) {
      setSelectedPageIds(new Set([pid]));
      openOcrModal("selected");
      return;
    }
    if (picked.id === "gemini_browser") {
      await startBrowserGeminiOcr([pid]);
      return;
    }
    setQuickOcrBusy(true);
    try {
      setPages((prev) => prev.map((p) => (p.id === pid ? { ...p, status: "pending", error: null } : p)));
      setDetail((prev) => (prev && prev.id === pid ? { ...prev, status: "pending", error: null } : prev));
      const updated = await api.runDocumentOcr(id, {
        ocr_engine: picked.id,
        scope: "selected",
        page_ids: [pid],
        token_saver: tokenSaver,
        text_only: textOnly,
        ocr_batch_size: ocrBatchSize,
      });
      setDoc(updated);
      showOcrStartSnackbar();
      fetchAll();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "تعذّر بدء التعرف على النص");
      fetchAll();
      loadDetail(pid, true).catch(() => {});
    } finally {
      setQuickOcrBusy(false);
    }
  };

  /** vFlat 'Cancel' button inside the floating work pill (video 00:11–00:24) */
  const handleCancelSinglePage = async (pid: string) => {
    if (browserOcr?.running) {
      stopBrowserGeminiOcr();
      return;
    }
    setCancellingPage(true);
    try {
      const updatedPage = await api.cancelPageOcr(pid);
      setPages((prev) => prev.map((p) => (p.id === pid ? { ...p, ...updatedPage } : p)));
      setDetail((prev) => (prev && prev.id === pid ? { ...prev, ...updatedPage } : prev));
      showToast("تم إلغاء معالجة الصفحة");
      fetchAll();
    } catch (e) {
      showToast(e instanceof Error ? e.message : "تعذّر إلغاء المعالجة");
    } finally {
      setCancellingPage(false);
    }
  };

  const handleCreateOrDownloadPdf = async () => {
    if (!doc) return;
    if (dirtyEdits) {
      await api.rebuildDocument(doc.id);
      setDirtyEdits(false);
      showToast("جاري تحديث وتجميع ملف PDF القابل للبحث...");
      return;
    }
    if (doc.output_ready) {
      window.location.href = documentDownloadUrl(doc.id);
      return;
    }
    if (!ACTIVE_DOC_STATES.includes(doc.status)) {
      await api.rebuildDocument(doc.id);
      showToast("جاري إنشاء ملف PDF القابل للبحث...");
    } else {
      showToast(`جاري تجهيز الملف (${Math.round(doc.progress)}%) — سيصبح جاهزاً خلال لحظات`);
    }
  };

  const handleQuickImport = async (file: File | null | undefined) => {
    if (!file || importingNew) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      showToast("يرجى اختيار ملف PDF");
      return;
    }
    setImportingNew(true);
    setImportPct(0);
    try {
      let savedSettings: ProcessingSettings = {
        preset: "flat",
        color_mode: "bw",
        split_spreads: "off",
        rtl_order: true,
        auto_crop: false,
        dewarp: false,
        deskew: true,
        remove_shadows: true,
        clean_borders: true,
        ocr_engine: ocrEnginePick,
        languages: ["ar", "en"],
        keep_digital_pages: true,
        auto_ocr: false,
        token_saver: tokenSaver,
        text_only: textOnly,
        ocr_batch_size: ocrBatchSize,
      };
      try {
        const s = localStorage.getItem("vflate_import_settings_v2");
        if (s) savedSettings = { ...savedSettings, ...JSON.parse(s) };
      } catch {}
      const newDoc = await fastImportPdf(
        file,
        file.name.replace(/\.pdf$/i, ""),
        savedSettings,
        (p) => setImportPct(p)
      );
      router.push(`/studio/${newDoc.id}`);
    } catch (e) {
      showToast(e instanceof Error ? e.message : "فشل الاستيراد");
    } finally {
      setImportingNew(false);
    }
  };

  const runSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) {
      setSearchHits([]);
      setSearchTotal(null);
      setHighlightBoxes([]);
      return;
    }
    setSearching(true);
    try {
      const res = await api.searchDocument(id, query.trim());
      setSearchHits(res.results);
      setSearchTotal(res.total);
    } finally {
      setSearching(false);
    }
  };

  // Inspector navigation
  const openIdx = pages.findIndex((p) => p.id === openPageId);
  const stepPage = (delta: number) => {
    const next = pages[openIdx + delta];
    if (next) {
      setOpenPageId(next.id);
      setHighlightBoxes([]);
    }
  };

  const handleSaveText = async () => {
    if (!detail) return;
    setSavingText(true);
    try {
      await api.patchPage(detail.id, { raw_text: draftText });
      setDetail({ ...detail, raw_text: draftText, text_edited: true, has_text: Boolean(draftText.trim()) });
      setDirtyEdits(true);
      showToast("تم حفظ النص بنجاح");
      fetchAll();
    } finally {
      setSavingText(false);
    }
  };

  const handleRotateSingle = async () => {
    if (!detail) return;
    const nextRot = (detail.rotation + 90) % 360;
    await api.patchPage(detail.id, { rotation: nextRot });
    setDirtyEdits(true);
    setImgBust((b) => b + 1);
    showToast("تم تدوير الصفحة وجاري تحديثها...");
    await loadDetail(detail.id);
    fetchAll();
  };

  const handleReprocessSingle = async () => {
    if (!detail) return;
    setReprocessing(true);
    try {
      await api.reprocessPage(detail.id, { color_mode: reColor, dewarp: reDewarp });
      setShowPageEnhancePop(false);
      setDirtyEdits(true);
      showToast("جاري إعادة تحسين هذه الصفحة...");
      await loadDetail(detail.id);
      fetchAll();
    } finally {
      setReprocessing(false);
    }
  };

  const handleJumpToPage = (e: React.FormEvent) => {
    e.preventDefault();
    const n = parseInt(jumpInput, 10);
    if (!Number.isFinite(n) || pages.length === 0) return;
    const targetIdx = Math.max(0, Math.min(pages.length - 1, n - 1));
    const rowIdx = Math.floor(targetIdx / cols);
    rowVirtualizer.scrollToIndex(rowIdx, { align: "start" });
    setJumpModalOpen(false);
  };

  const activeJob = doc ? ACTIVE_DOC_STATES.includes(doc.status) : false;
  const recognizedCount = pages.filter((p) => p.has_text).length;

  return (
    <div className="flex h-screen flex-col bg-[#fafafa]">
      <input
        ref={importInputRef}
        type="file"
        accept=".pdf,application/pdf"
        className="hidden"
        onChange={(e) => handleQuickImport(e.target.files?.[0])}
      />

      {/* ---------- Exact vFlat Folder Header (normal & selection mode matching video 00:00–00:02) ---------- */}
      <header className="z-30 shrink-0 border-b border-[#eceeef] bg-white">
        {selectMode || selectedPageIds.size > 0 ? (
          <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
            {/* Right: X cancel + "تم تحديد X" */}
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => {
                  setSelectMode(false);
                  setSelectedPageIds(new Set());
                }}
                aria-label="إلغاء التحديد"
                className="flex h-10 w-10 items-center justify-center rounded-full text-[#14171f] transition hover:bg-gray-100"
              >
                <X className="h-6 w-6" />
              </button>
              <span className="text-[19px] font-bold text-[#14171f] tabular-nums">
                تم تحديد {selectedPageIds.size}
              </span>
            </div>

            {/* Left: "اختر الكل" */}
            <button
              type="button"
              onClick={selectAllPages}
              className="rounded-full px-3.5 py-1.5 text-[15px] font-bold text-[#14171f] transition hover:bg-[#ebfbf7] hover:text-[#158d75]"
            >
              {selectedPageIds.size === pages.length && pages.length > 0 ? "إلغاء الكل" : "اختر الكل"}
            </button>
          </div>
        ) : (
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-3 sm:px-6">
          {/* Right: Back arrow to Library */}
          <div className="flex items-center gap-2">
            <Link
              href="/"
              className="flex h-10 w-10 items-center justify-center rounded-full text-[#14171f] transition hover:bg-gray-100"
              aria-label="العودة إلى المكتبة"
            >
              <ArrowRight className="h-6 w-6" />
            </Link>
          </div>

          {/* Center: Document Title with dashed underline (click to rename!) */}
          <div className="flex min-w-0 flex-1 flex-col items-center px-2">
            {editingTitle ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  saveTitle();
                }}
                className="flex items-center gap-1"
              >
                <input
                  autoFocus
                  value={titleDraft}
                  onChange={(e) => setTitleDraft(e.target.value)}
                  onBlur={saveTitle}
                  className="w-48 rounded-lg border border-[#23c2a2] px-2.5 py-1 text-center text-base font-bold focus:outline-none sm:w-72"
                />
              </form>
            ) : (
              <button
                type="button"
                onClick={() => {
                  setTitleDraft(doc?.title || "");
                  setEditingTitle(true);
                }}
                title="اضغط لتغيير اسم الملف"
                className="group inline-flex max-w-[230px] items-center gap-1.5 border-b-2 border-dashed border-gray-300 pb-0.5 text-[19px] font-bold text-[#14171f] hover:border-[#23c2a2] sm:max-w-md sm:text-[21px]"
              >
                <span className="truncate">{doc?.title || "..."}</span>
                <Pencil className="h-3.5 w-3.5 shrink-0 text-gray-300 opacity-0 transition group-hover:opacity-100" />
              </button>
            )}
            {(() => {
              const exp = formatTimeRemaining(doc?.expires_at);
              return exp ? (
                <span
                  className={`mt-0.5 inline-flex items-center gap-1 text-[10px] font-semibold ${
                    exp.urgent ? "text-amber-600" : "text-gray-400"
                  }`}
                  title="يُحذف الملف تلقائياً بعد يومين من الرفع لتوفير المساحة"
                >
                  <Clock className="h-2.5 w-2.5" />
                  <span>حذف تلقائي بعد يومين ({exp.text})</span>
                </span>
              ) : null;
            })()}
          </div>

          {/* Left: API Keys, Search & Menu */}
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setApiKeysOpen(true)}
              className="flex h-10 w-10 items-center justify-center rounded-full text-[#14171f] transition hover:bg-gray-100"
              aria-label="إدارة مفاتيح API"
              title="إدارة مفاتيح API بأمان"
            >
              <KeyRound className="h-5 w-5 text-[#1cad90]" />
            </button>
            <button
              type="button"
              onClick={() => setSearchOpen((v) => !v)}
              className={`flex h-10 w-10 items-center justify-center rounded-full transition ${
                searchOpen ? "bg-[#ebfbf7] text-[#1cad90]" : "text-[#14171f] hover:bg-gray-100"
              }`}
              aria-label="بحث في النصوص"
            >
              <Search className="h-5 w-5" />
            </button>
            <button
              type="button"
              onClick={() => setMoreSheetOpen(true)}
              className="flex h-10 w-10 items-center justify-center rounded-full text-[#14171f] transition hover:bg-gray-100"
              aria-label="خيارات إضافية"
            >
              <MoreVertical className="h-5 w-5" />
            </button>
          </div>
        </div>
        )}

        {/* Direct Browser-Gemini Live Progress Banner */}
        {browserOcr?.running && (
          <div className="border-t border-teal-200 bg-[#ebfbf7] px-4 py-2">
            <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 text-[11px] font-bold text-[#0f5c4c]">
              <span className="flex min-w-0 items-center gap-2">
                <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#158d75]" />
                <Smartphone className="h-3.5 w-3.5 shrink-0 text-[#158d75]" />
                <span className="truncate">
                  {browserOcr.statusText} ({browserOcr.completed} / {browserOcr.total}) — أبقِ الصفحة مفتوحة
                </span>
              </span>
              <div className="flex shrink-0 items-center gap-2">
                <span className="tabular-nums">
                  {Math.round(((browserOcr.completed + browserOcr.failed) / Math.max(1, browserOcr.total)) * 100)}%
                </span>
                <button
                  type="button"
                  onClick={stopBrowserGeminiOcr}
                  className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2.5 py-0.5 text-[10px] font-bold text-white hover:bg-rose-700"
                >
                  <Square className="h-2.5 w-2.5 fill-current" />
                  <span>إيقاف</span>
                </button>
              </div>
            </div>
            <div className="mx-auto mt-1.5 h-1.5 max-w-6xl overflow-hidden rounded-full bg-[#c9f3e8]">
              <div
                className="h-full rounded-full bg-[#1cad90] transition-all duration-300"
                style={{
                  width: `${Math.max(4, Math.round(((browserOcr.completed + browserOcr.failed) / Math.max(1, browserOcr.total)) * 100))}%`,
                }}
              />
            </div>
          </div>
        )}

        {/* Thin live progress bar when enhancing / running OCR on pages */}
        {doc && activeJob && !browserOcr?.running && (
          <div className="border-t border-gray-100 bg-[#f6fefc] px-4 py-1.5">
            <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 text-[11px] font-semibold text-[#158d75]">
              <span className="flex items-center gap-1.5">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>
                  جاري معالجة الصفحات بالخلفية ({doc.done_pages} / {doc.total_pages || doc.source_page_count})
                  {doc.eta_seconds !== null ? ` · متبقٍ ${formatEta(doc.eta_seconds)}` : ""}
                </span>
              </span>
              <span className="tabular-nums font-bold">{Math.round(doc.progress)}%</span>
            </div>
            <div className="mx-auto mt-1 h-1 max-w-6xl overflow-hidden rounded-full bg-[#cef6ec]">
              <div
                className="h-full rounded-full bg-[#23c2a2] transition-all duration-300"
                style={{ width: `${doc.progress}%` }}
              />
            </div>
          </div>
        )}

        {/* Always-accessible Page Selection & Convert-to-Text Bar */}
        {pages.length > 0 && (
          <div className="border-t border-gray-100 bg-[#f9fafb] px-3 py-2 sm:px-6">
            <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={selectAllPages}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-bold transition ${
                    selectedPageIds.size === pages.length
                      ? "border-[#23c2a2] bg-[#23c2a2] text-white"
                      : "border-gray-200 bg-white text-[#14171f] hover:border-[#23c2a2] hover:text-[#158d75]"
                  }`}
                >
                  <CheckSquare className="h-3.5 w-3.5" />
                  <span>
                    {selectedPageIds.size === pages.length
                      ? `إلغاء تحديد الكل (${pages.length})`
                      : `تحديد الكل (${pages.length})`}
                  </span>
                </button>

                {recognizedCount > 0 && recognizedCount < pages.length && (
                  <button
                    type="button"
                    onClick={selectUnrecognizedPages}
                    className="rounded-full border border-gray-200 bg-white px-2.5 py-1 font-semibold text-gray-600 transition hover:border-[#23c2a2] hover:text-[#158d75]"
                  >
                    غير المقروءة ({pages.length - recognizedCount})
                  </button>
                )}

                <div className="relative">
                  <button
                    type="button"
                    onClick={() => {
                      if (!rangeTo) setRangeTo(String(Math.min(10, pages.length)));
                      setRangeOpen((v) => !v);
                    }}
                    className={`rounded-full border px-2.5 py-1 font-semibold transition ${
                      rangeOpen
                        ? "border-[#23c2a2] bg-[#ebfbf7] text-[#158d75]"
                        : "border-gray-200 bg-white text-gray-600 hover:border-[#23c2a2]"
                    }`}
                  >
                    نطاق (من–إلى)
                  </button>

                  {rangeOpen && (
                    <form
                      onSubmit={applyPageRange}
                      className="absolute right-0 top-9 z-40 flex items-center gap-1.5 rounded-2xl border border-gray-200 bg-white p-2.5 shadow-xl"
                    >
                      <span className="text-[11px] font-bold text-gray-500">من</span>
                      <input
                        type="number"
                        min={1}
                        max={pages.length}
                        value={rangeFrom}
                        onChange={(e) => setRangeFrom(e.target.value)}
                        className="w-14 rounded-lg border border-gray-200 px-2 py-1 text-center text-xs font-bold tabular-nums focus:border-[#23c2a2] focus:outline-none"
                      />
                      <span className="text-[11px] font-bold text-gray-500">إلى</span>
                      <input
                        type="number"
                        min={1}
                        max={pages.length}
                        value={rangeTo}
                        onChange={(e) => setRangeTo(e.target.value)}
                        className="w-14 rounded-lg border border-gray-200 px-2 py-1 text-center text-xs font-bold tabular-nums focus:border-[#23c2a2] focus:outline-none"
                      />
                      <button
                        type="submit"
                        className="rounded-lg bg-[#23c2a2] px-2.5 py-1 text-[11px] font-bold text-white hover:bg-[#1aa88b]"
                      >
                        تحديد
                      </button>
                    </form>
                  )}
                </div>

                {selectedPageIds.size > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedPageIds(new Set());
                      setSelectMode(false);
                    }}
                    className="rounded-full px-2 py-1 font-semibold text-gray-400 hover:text-gray-700"
                  >
                    مسح ({selectedPageIds.size})
                  </button>
                )}
              </div>

              <div className="flex items-center gap-1.5">
                {selectedPageIds.size > 0 ? (
                  <>
                    <button
                      type="button"
                      onClick={() => openOcrModal("selected")}
                      className="inline-flex items-center gap-1.5 rounded-full bg-[#23c2a2] px-3.5 py-1.5 font-bold text-white shadow-xs transition hover:bg-[#1aa88b]"
                    >
                      <VflatOcrTextIcon className="h-4 w-4" />
                      <span>تحويل المحدد لنص ({selectedPageIds.size})</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleBatchAction("rotate_cw")}
                      title="تدوير الصفحات المحددة"
                      className="rounded-full border border-gray-200 bg-white p-1.5 text-gray-600 hover:bg-gray-50"
                    >
                      <RotateCw className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleBatchAction("delete")}
                      title="حذف الصفحات المحددة"
                      className="rounded-full border border-rose-200 bg-rose-50 p-1.5 text-rose-600 hover:bg-rose-100"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={() => openOcrModal(recognizedCount < pages.length ? "unrecognized" : "all")}
                    className="inline-flex items-center gap-1.5 rounded-full bg-[#ebfbf7] px-3.5 py-1.5 font-bold text-[#158d75] ring-1 ring-[#9feddb] transition hover:bg-[#cef6ec]"
                  >
                    <VflatOcrTextIcon className="h-4 w-4" />
                    <span>
                      {recognizedCount === 0
                        ? `تحويل الكل لنص (${pages.length})`
                        : recognizedCount < pages.length
                          ? `تحويل المتبقي لنص (${pages.length - recognizedCount})`
                          : "إعادة التحويل لنص"}
                    </span>
                  </button>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Expandable Search Drawer across all 1,000 pages */}
        {searchOpen && (
          <div className="border-t border-gray-100 bg-white px-4 py-3 shadow-sm">
            <div className="mx-auto max-w-3xl">
              <form onSubmit={runSearch} className="flex gap-2">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute right-3.5 top-2.5 h-4 w-4 text-gray-400" />
                  <input
                    type="text"
                    autoFocus
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="ابحث عن أي كلمة أو جملة داخل جميع الصفحات (عربي / إنجليزي)..."
                    className="w-full rounded-full border border-gray-200 bg-gray-50 py-2 pr-10 pl-4 text-sm focus:border-[#23c2a2] focus:bg-white focus:outline-none"
                  />
                </div>
                <button
                  type="submit"
                  disabled={searching}
                  className="rounded-full bg-[#23c2a2] px-5 py-2 text-xs font-bold text-white hover:bg-[#1aa88b]"
                >
                  {searching ? <Loader2 className="h-4 w-4 animate-spin" /> : "بحث"}
                </button>
              </form>

              {searchTotal !== null && (
                <div className="mt-3">
                  <div className="mb-1.5 flex items-center justify-between text-xs font-bold text-gray-500">
                    <span>النتائج المطابقة: {searchTotal} صفحة</span>
                    <button
                      type="button"
                      onClick={() => {
                        setQuery("");
                        setSearchHits([]);
                        setSearchTotal(null);
                        setHighlightBoxes([]);
                      }}
                      className="text-[#1cad90] hover:underline"
                    >
                      مسح
                    </button>
                  </div>
                  {searchHits.length > 0 && (
                    <div className="flex gap-2 overflow-x-auto pb-1">
                      {searchHits.map((hit) => (
                        <button
                          key={hit.page_id}
                          type="button"
                          onClick={() => {
                            setHighlightBoxes(hit.boxes);
                            setOpenPageId(hit.page_id);
                          }}
                          className="w-60 shrink-0 rounded-2xl border border-gray-200 bg-gray-50 p-2.5 text-right text-xs transition hover:border-[#23c2a2] hover:bg-white"
                        >
                          <div className="flex items-center justify-between font-bold text-[#14171f]">
                            <span>صفحة {hit.page_number}</span>
                            <span className="rounded-full bg-[#ebfbf7] px-2 py-0.5 text-[10px] text-[#158d75]">
                              {hit.matches} مطابقة
                            </span>
                          </div>
                          <p className="mt-1 line-clamp-2 text-[11px] text-gray-500">{hit.snippet}</p>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </header>

      {toast && (
        <div className="z-20 shrink-0 bg-[#14171f] px-4 py-1.5 text-center text-xs font-semibold text-white">
          {toast}
        </div>
      )}

      {/* ---------- Main Virtualized vFlat Page Containers Grid (Screenshot 2!) ---------- */}
      <div ref={gridScrollRef} className="min-h-0 flex-1 overflow-y-auto px-3 pt-4 pb-28 sm:px-6">
        <div className="mx-auto max-w-5xl">
          {loading && pages.length === 0 ? (
            <div className="flex min-h-[55vh] flex-col items-center justify-center gap-3 text-gray-400">
              <Loader2 className="h-8 w-8 animate-spin text-[#23c2a2]" />
              <span className="text-sm font-medium">جاري تحضير حاويات صور الصفحات...</span>
            </div>
          ) : pages.length === 0 ? (
            <div className="flex min-h-[50vh] flex-col items-center justify-center gap-2 text-gray-400">
              <Loader2 className="h-7 w-7 animate-spin text-[#23c2a2]" />
              <span className="text-sm">جاري تفكيك صفحات الملف...</span>
            </div>
          ) : (
            <div style={{ height: `${rowVirtualizer.getTotalSize()}px`, position: "relative" }}>
              {rowVirtualizer.getVirtualItems().map((vRow) => {
                const start = vRow.index * cols;
                const rowPages = pages.slice(start, start + cols);
                const gridColsCls =
                  cols === 3
                    ? "grid-cols-3"
                    : cols === 4
                      ? "grid-cols-2 sm:grid-cols-4"
                      : "grid-cols-3 sm:grid-cols-5";

                return (
                  <div
                    key={vRow.key}
                    data-index={vRow.index}
                    ref={rowVirtualizer.measureElement}
                    style={{
                      position: "absolute",
                      top: 0,
                      left: 0,
                      width: "100%",
                      transform: `translateY(${vRow.start}px)`,
                    }}
                    className={`grid ${gridColsCls} gap-3 pb-5 sm:gap-5 sm:pb-6`}
                  >
                    {rowPages.map((p) => {
                      const isSelected = selectedPageIds.has(p.id);
                      const hasAnySelection = selectMode || selectedPageIds.size > 0;
                      const isWaiting = p.status === "pending" || p.status === "ocr_pending";
                      const isRunning = p.status === "processing" || p.status === "ocr";
                      const thumbKind =
                        !showOriginalInGrid && p.has_clean ? "clean_thumb" : "thumb";

                      return (
                        <div key={p.id} className="flex flex-col items-center">
                          {/* White A4 Page Container showing the actual page image */}
                          <div
                            role="button"
                            tabIndex={0}
                            onClick={() => {
                              if (hasAnySelection) toggleSelectPage(p.id);
                              else {
                                setHighlightBoxes([]);
                                setViewerTab("image");
                                setOpenPageId(p.id);
                              }
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                if (hasAnySelection) toggleSelectPage(p.id);
                                else {
                                  setViewerTab("image");
                                  setOpenPageId(p.id);
                                }
                              }
                            }}
                            className={`vflat-page-card group relative aspect-[1/1.38] w-full cursor-pointer overflow-hidden rounded-[6px] p-1.5 transition sm:p-2.5 ${
                              isSelected ? "!border-2 !border-[#23c2a2] bg-[#f4fdfb]" : ""
                            }`}
                          >
                            {/* Actual Page Image inside the container */}
                            <div className="flex h-full w-full items-center justify-center overflow-hidden bg-white">
                              <img
                                src={pageImageUrl(p.id, thumbKind, p.has_clean ? imgBust : 0)}
                                alt={`صفحة ${p.index}`}
                                loading="lazy"
                                className="h-full w-full object-contain"
                              />
                            </div>

                            {/* Exact vFlat Centered Processing Overlay (video 00:03–00:10):
                                Gray T-circle when waiting, spinning Mint #23c2a2 T-ring when running */}
                            {(isWaiting || isRunning) && (
                              <VflatPageProcessingOverlay state={isRunning ? "running" : "waiting"} />
                            )}

                            {/* Iconic vFlat [T] Badge in Top-Right corner (hidden during centered T-ring animation) */}
                            {!isWaiting && !isRunning && !hasAnySelection && (
                              <div className="absolute right-2 top-2 z-10 sm:right-2.5 sm:top-2.5">
                                <VflatPageTBadge
                                  state={p.has_text ? "done" : "unrecognized"}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setHighlightBoxes([]);
                                    setViewerTab("text");
                                    setOpenPageId(p.id);
                                  }}
                                />
                              </div>
                            )}

                            {/* Exact vFlat Bottom-Right Circular Selection Checkbox (video 00:00–00:02) */}
                            {!isWaiting && !isRunning && (
                              <button
                                type="button"
                                aria-label={isSelected ? `إلغاء تحديد صفحة ${p.index}` : `تحديد صفحة ${p.index}`}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggleSelectPage(p.id);
                                }}
                                className={`absolute bottom-2 right-2 z-20 flex h-6 w-6 items-center justify-center rounded-full border-2 shadow-xs transition sm:bottom-2.5 sm:right-2.5 ${
                                  isSelected
                                    ? "border-[#23c2a2] bg-[#23c2a2] text-white opacity-100"
                                    : hasAnySelection
                                      ? "border-gray-300 bg-white/95 text-transparent opacity-100 hover:border-[#23c2a2]"
                                      : "border-gray-300/85 bg-white/85 text-transparent opacity-75 group-hover:opacity-100 hover:border-[#23c2a2]"
                                }`}
                              >
                                <Check className="h-3.5 w-3.5 stroke-[2.8]" />
                              </button>
                            )}
                          </div>

                          {/* Centered Bold Page Number Below Container (1, 2, 3...) */}
                          <span className="mt-2 text-center text-[14px] font-bold tabular-nums text-[#14171f] sm:text-[15px]">
                            {p.index}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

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
        hasDocument
      />

      {/* ---------- Floating Mint Quick-Jump Button (Bottom-Left, Screenshot 2 FAB) ---------- */}
      <button
        type="button"
        onClick={() => setJumpModalOpen(true)}
        title="الانتقال السريع لرقم صفحة (1..1000)"
        className="fixed bottom-24 left-6 z-30 flex h-14 w-14 items-center justify-center rounded-full bg-[#23c2a2] text-white shadow-[0_6px_20px_rgba(35,194,162,0.48)] transition hover:scale-105 hover:bg-[#1aa88b] active:scale-95"
      >
        <Hash className="h-6 w-6" />
      </button>

      {/* ---------- Fixed Bottom vFlat Action Bar (Exact 5 Items from Screenshot 2) ---------- */}
      <nav className="fixed inset-x-0 bottom-0 z-30 border-t border-[#eaecef] bg-white/98 backdrop-blur">
        <div className="mx-auto grid h-[74px] max-w-3xl grid-cols-5 items-center px-2">
          <BottomAction
            icon={<VflatImportIcon className="h-6 w-6" />}
            label="استيراد"
            onClick={() => importInputRef.current?.click()}
          />
          <BottomAction
            icon={<VflatOcrTextIcon className="h-6 w-6" />}
            label="نص"
            badge={
              selectedPageIds.size > 0
                ? String(selectedPageIds.size)
                : pages.length > 0 && recognizedCount < pages.length
                  ? String(pages.length - recognizedCount)
                  : undefined
            }
            onClick={() => openOcrModal()}
          />
          <BottomAction
            icon={<Share2 className="h-5 w-5" />}
            label="مشاركة"
            onClick={() => router.push(`/studio/${id}/export`)}
          />
          <BottomAction
            icon={<VflatPdfIcon className="h-6 w-6" />}
            label="إنشاء PDF"
            highlight={Boolean(doc?.output_ready)}
            onClick={handleCreateOrDownloadPdf}
          />
          <BottomAction
            icon={<MoreHorizontal className="h-6 w-6" />}
            label="أكثر"
            onClick={() => setMoreSheetOpen(true)}
          />
        </div>
      </nav>

      {/* ---------- Exact vFlat Dark Bottom Snackbar ("ابدأ التعرف على النص | X متبقية >") ---------- */}
      {ocrStartBanner && (
        <div className="fixed inset-x-0 bottom-[74px] z-50 bg-[#1a1d21] text-white shadow-xl animate-fade-up">
          <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-3 text-sm">
            <span className="font-bold">ابدأ التعرف على النص</span>
            <button
              type="button"
              onClick={() => {
                setOcrStartBanner(false);
                refreshTokenUsage();
                setTokenModalOpen(true);
              }}
              className="inline-flex items-center gap-1 text-xs font-bold text-[#a3acb7] transition hover:text-white"
            >
              <span className="tabular-nums">
                {tokenUsage ? `${tokenUsage.remaining.toLocaleString("en-US")} توكن متبقية` : "عرض الرصيد"}
              </span>
              <ChevronLeft className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}

      {/* ---------- Exact vFlat Single-Page Viewer (matches video 00:11–00:24 & attached PNG!) ---------- */}
      {openPageId && (() => {
        const livePage = pages.find((p) => p.id === openPageId) || detail;
        const pageStatus = livePage?.status || "imported";
        const isPageWaiting = pageStatus === "pending" || pageStatus === "ocr_pending";
        const isPageRunning = pageStatus === "processing" || pageStatus === "ocr";
        const pageHasText = Boolean(livePage?.has_text || detail?.has_text);
        const pageNumber = detail?.index ?? (openIdx >= 0 ? openIdx + 1 : 1);

        return (
          <div className="fixed inset-0 z-40 flex flex-col bg-[#f5f6f8] animate-fade-up">
            {/* Top vFlat Viewer Header */}
            <div className="z-20 shrink-0 border-b border-[#eceeef] bg-white px-3 py-2.5 sm:px-5">
              <div className="mx-auto flex max-w-6xl items-center justify-between gap-2">
                {/* Right: Back arrow + Title & 1 / N counter */}
                <div className="flex min-w-0 items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setOpenPageId(null)}
                    className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-[#14171f] hover:bg-gray-100"
                    title="العودة لشبكة الصفحات"
                  >
                    <ArrowRight className="h-5 w-5" />
                  </button>
                  <div className="min-w-0">
                    <div className="truncate text-[16px] font-bold text-[#14171f]">
                      {doc?.title || "صفحة"}
                    </div>
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-gray-500 tabular-nums">
                      <button
                        type="button"
                        disabled={openIdx <= 0}
                        onClick={() => stepPage(-1)}
                        className="rounded p-0.5 hover:bg-gray-100 disabled:opacity-30"
                        title="الصفحة السابقة"
                      >
                        <ChevronRight className="h-3.5 w-3.5" />
                      </button>
                      <span>
                        {pageNumber} / {pages.length}
                      </span>
                      <button
                        type="button"
                        disabled={openIdx < 0 || openIdx >= pages.length - 1}
                        onClick={() => stepPage(1)}
                        className="rounded p-0.5 hover:bg-gray-100 disabled:opacity-30"
                        title="الصفحة التالية"
                      >
                        <ChevronLeft className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                </div>

                {/* Center/Left contextual image or text tools */}
                <div className="flex items-center gap-1.5">
                  {viewerTab === "image" && (
                    <>
                      <div className="hidden items-center rounded-full bg-gray-100 p-0.5 text-[11px] font-bold sm:inline-flex">
                        {(
                          [
                            ["clean", "بعد vFlat"],
                            ["compare", "قبل / بعد"],
                            ["orig", "الأصل"],
                          ] as const
                        ).map(([m, lbl]) => (
                          <button
                            key={m}
                            type="button"
                            onClick={() => setViewMode(m)}
                            className={`rounded-full px-2.5 py-1 transition ${
                              viewMode === m ? "bg-white text-[#14171f] shadow-xs" : "text-gray-500"
                            }`}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                      {pageHasText && (
                        <button
                          type="button"
                          onClick={() => setShowOcrBoxes((v) => !v)}
                          className={`hidden items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-bold md:inline-flex ${
                            showOcrBoxes
                              ? "border-[#23c2a2] bg-[#ebfbf7] text-[#158d75]"
                              : "border-gray-200 bg-white text-gray-600"
                          }`}
                        >
                          <Eye className="h-3.5 w-3.5" />
                          <span>السطور</span>
                        </button>
                      )}
                      <div className="hidden items-center gap-1 rounded-full border border-gray-200 bg-white px-2 py-1 text-[11px] sm:inline-flex">
                        <button type="button" onClick={() => setZoom((z) => Math.max(0.5, +(z - 0.15).toFixed(2)))}>
                          <ZoomOut className="h-3.5 w-3.5" />
                        </button>
                        <span className="w-9 text-center font-bold tabular-nums">{Math.round(zoom * 100)}%</span>
                        <button type="button" onClick={() => setZoom((z) => Math.min(2.2, +(z + 0.15).toFixed(2)))}>
                          <ZoomIn className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </>
                  )}

                  {viewerTab === "text" && pageHasText && (
                    <>
                      <button
                        type="button"
                        onClick={() => setSplitCompare((v) => !v)}
                        className={`hidden items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-bold lg:inline-flex ${
                          splitCompare
                            ? "border-[#23c2a2] bg-[#ebfbf7] text-[#158d75]"
                            : "border-gray-200 bg-white text-gray-600"
                        }`}
                      >
                        <Eye className="h-3.5 w-3.5" />
                        <span>مقارنة مع الصورة</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          navigator.clipboard.writeText(draftText);
                          setCopied(true);
                          setTimeout(() => setCopied(false), 1800);
                        }}
                        className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-white px-3 py-1.5 text-xs font-bold text-gray-700 hover:bg-gray-50"
                      >
                        {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
                        <span>{copied ? "تم النسخ" : "نسخ"}</span>
                      </button>
                      <button
                        type="button"
                        disabled={savingText || !detail}
                        onClick={async () => {
                          await handleSaveText();
                          setTextDirty(false);
                        }}
                        className="inline-flex items-center gap-1 rounded-full bg-[#23c2a2] px-3.5 py-1.5 text-xs font-bold text-white hover:bg-[#1aa88b]"
                      >
                        {savingText ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                        <span>حفظ</span>
                      </button>
                    </>
                  )}

                  <button
                    type="button"
                    onClick={() => setApiKeysOpen(true)}
                    title="إدارة مفاتيح API"
                    className="flex h-9 w-9 items-center justify-center rounded-full text-[#1cad90] hover:bg-gray-100"
                  >
                    <KeyRound className="h-4.5 w-4.5" />
                  </button>
                </div>
              </div>
            </div>

            {/* Main Viewer Canvas (Image or Text — crisp vFlat full-canvas presentation) */}
            <div className="relative min-h-0 flex-1 overflow-hidden">
              {loadingDetail || !detail ? (
                <div className="flex h-full items-center justify-center">
                  <Loader2 className="h-8 w-8 animate-spin text-[#23c2a2]" />
                </div>
              ) : viewerTab === "text" && pageHasText ? (
                <div
                  className={`grid h-full min-h-0 ${
                    splitCompare ? "grid-cols-1 lg:grid-cols-12" : "grid-cols-1"
                  }`}
                >
                  {splitCompare && (
                    <div className="hidden min-h-0 overflow-hidden border-l border-gray-200 bg-[#f3f4f6] lg:col-span-6 lg:block">
                      <BeforeAfterSlider
                        origUrl={pageImageUrl(detail.id, "orig", imgBust)}
                        cleanUrl={pageImageUrl(detail.id, "clean", imgBust)}
                        hasClean={detail.has_clean}
                        viewMode={viewMode}
                        showOcrBoxes={showOcrBoxes}
                        lines={detail.lines || []}
                        highlightBoxes={highlightBoxes}
                        activeLineIndex={activeLineIdx}
                        onSelectLine={(idx) => setActiveLineIdx(idx)}
                        zoom={zoom}
                      />
                    </div>
                  )}

                  <div
                    className={`flex min-h-0 flex-col overflow-y-auto px-4 pt-5 pb-32 sm:px-6 ${
                      splitCompare ? "lg:col-span-6" : ""
                    }`}
                  >
                    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col rounded-3xl border border-gray-200/80 bg-white p-5 shadow-xs sm:p-7">
                      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-3">
                        <div className="flex items-center gap-2">
                          <VflatPageTBadge state="done" />
                          <span className="text-sm font-bold text-[#14171f]">
                            النص المستخرج — صفحة {pageNumber}
                          </span>
                          {detail.ocr_engine && (
                            <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-bold text-gray-600">
                              {detail.ocr_engine}
                            </span>
                          )}
                          {typeof detail.timings?.tokens === "number" && detail.timings.tokens > 0 && (
                            <span className="rounded-full bg-[#ebfbf7] px-2 py-0.5 text-[10px] font-bold tabular-nums text-[#158d75]">
                              {detail.timings.tokens.toLocaleString("en-US")} توكن
                            </span>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => handleQuickSinglePageOcr(detail.id)}
                          disabled={quickOcrBusy || isPageRunning || isPageWaiting}
                          className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-2.5 py-1 text-[11px] font-bold text-gray-600 hover:bg-[#ebfbf7] hover:text-[#158d75]"
                        >
                          <RefreshCw className="h-3 w-3" />
                          <span>إعادة القراءة</span>
                        </button>
                      </div>

                      <textarea
                        dir="auto"
                        value={draftText}
                        onChange={(e) => {
                          setDraftText(e.target.value);
                          setTextDirty(true);
                        }}
                        placeholder="النص المستخرج..."
                        className="min-h-[340px] flex-1 resize-none border-0 bg-transparent text-[15px] leading-9 text-[#14171f] focus:outline-none"
                      />
                    </div>
                  </div>
                </div>
              ) : (
                /* Image mode OR unrecognized page when user tapped "[T!] نص" */
                <div className="relative h-full w-full bg-[#f5f6f8] pb-24">
                  <BeforeAfterSlider
                    origUrl={pageImageUrl(detail.id, "orig", imgBust)}
                    cleanUrl={pageImageUrl(detail.id, "clean", imgBust)}
                    hasClean={detail.has_clean}
                    viewMode={detail.has_clean ? viewMode : "orig"}
                    showOcrBoxes={showOcrBoxes}
                    lines={detail.lines || []}
                    highlightBoxes={highlightBoxes}
                    activeLineIndex={activeLineIdx}
                    onSelectLine={(idx) => setActiveLineIdx(idx)}
                    zoom={zoom}
                  />

                  {/* Side navigation chevrons on larger screens */}
                  {openIdx > 0 && (
                    <button
                      type="button"
                      onClick={() => stepPage(-1)}
                      aria-label="الصفحة السابقة"
                      className="absolute right-4 top-1/2 z-20 hidden h-11 w-11 -translate-y-1/2 items-center justify-center rounded-full bg-white/90 text-[#14171f] shadow-md transition hover:bg-white sm:flex"
                    >
                      <ChevronRight className="h-6 w-6" />
                    </button>
                  )}
                  {openIdx >= 0 && openIdx < pages.length - 1 && (
                    <button
                      type="button"
                      onClick={() => stepPage(1)}
                      aria-label="الصفحة التالية"
                      className="absolute left-4 top-1/2 z-20 hidden h-11 w-11 -translate-y-1/2 items-center justify-center rounded-full bg-white/90 text-[#14171f] shadow-md transition hover:bg-white sm:flex"
                    >
                      <ChevronLeft className="h-6 w-6" />
                    </button>
                  )}
                </div>
              )}

              {/* ---------- Floating Bottom Center Pill Stack (Exact vFlat Video & PNG!) ---------- */}
              <div className="pointer-events-none absolute inset-x-0 bottom-4 z-30 flex flex-col items-center gap-2.5 px-4">
                <div className="pointer-events-auto flex flex-col items-center gap-2.5">
                  {isPageWaiting || isPageRunning ? (
                    /* Video 00:11–00:14 & 00:16–00:24: "(⏳) العمل ينتظر | Cancel" or "(↻) العمل جاري | Cancel" */
                    <VflatViewerWorkPill
                      state={isPageRunning ? "running" : "waiting"}
                      onCancel={() => handleCancelSinglePage(openPageId)}
                      cancelling={cancellingPage}
                    />
                  ) : (
                    <>
                      {/* Video 00:15: White floating "[T] قم بتشغيل التعرف على النص" button when text isn't extracted yet */}
                      {!pageHasText && viewerTab === "text" && (
                        <VflatRunOcrFloatButton
                          onClick={() => handleQuickSinglePageOcr(openPageId)}
                          loading={quickOcrBusy}
                        />
                      )}

                      {/* Attached PNG: Exact segmented "[ صورة | [T!] نص ]" pill */}
                      <VflatViewerModePill
                        mode={viewerTab}
                        hasText={pageHasText}
                        onChange={(next) => setViewerTab(next)}
                      />
                    </>
                  )}
                </div>
              </div>

              {/* AI Enhance Popover anchored above bottom bar */}
              {showPageEnhancePop && (
                <div className="absolute bottom-4 left-4 z-40 w-64 space-y-3 rounded-2xl border border-gray-200 bg-white p-4 shadow-2xl animate-fade-up">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-[#14171f]">تصحيح المسح بالذكاء الاصطناعي</span>
                    <button
                      type="button"
                      onClick={() => setShowPageEnhancePop(false)}
                      className="rounded-full p-1 text-gray-400 hover:bg-gray-100"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <select
                    value={reColor}
                    onChange={(e) => setReColor(e.target.value as ColorMode)}
                    className="w-full rounded-xl border border-gray-200 bg-gray-50 px-2.5 py-2 text-xs font-semibold"
                  >
                    <option value="bw">أبيض وأسود ناصع للنص</option>
                    <option value="color">ألوان محسّنة</option>
                    <option value="gray">رمادي نظيف</option>
                    <option value="original">الأصل</option>
                  </select>
                  <label className="flex items-center gap-2 text-xs font-semibold text-gray-700">
                    <input
                      type="checkbox"
                      checked={reDewarp}
                      onChange={(e) => setReDewarp(e.target.checked)}
                      className="accent-[#23c2a2]"
                    />
                    <span>تسطيح التقوّس (UVDoc)</span>
                  </label>
                  <button
                    type="button"
                    disabled={reprocessing}
                    onClick={handleReprocessSingle}
                    className="btn-primary w-full !py-2 !text-xs"
                  >
                    {reprocessing && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    <span>تطبيق على هذه الصفحة</span>
                  </button>
                </div>
              )}
            </div>

            {/* Exact vFlat 5-Item Bottom Action Bar inside Single-Page Viewer (video 00:11–00:24) */}
            <nav className="z-20 shrink-0 border-t border-[#eaecef] bg-white">
              <div className="mx-auto grid h-[74px] max-w-3xl grid-cols-5 items-center px-2">
                <BottomAction
                  icon={<RotateCw className="h-5 w-5" />}
                  label="تدوير"
                  onClick={handleRotateSingle}
                />
                <BottomAction
                  icon={<Share2 className="h-5 w-5" />}
                  label="مشاركة"
                  onClick={() => {
                    if (draftText.trim()) {
                      navigator.clipboard.writeText(draftText);
                      showToast("تم نسخ نص الصفحة");
                    } else {
                      router.push(`/studio/${id}/export`);
                    }
                  }}
                />
                <BottomAction
                  icon={<VflatPdfIcon className="h-6 w-6" />}
                  label="إنشاء PDF"
                  highlight={Boolean(doc?.output_ready)}
                  onClick={handleCreateOrDownloadPdf}
                />
                <BottomAction
                  icon={<Sparkles className="h-5 w-5" />}
                  label="تصحيح ذكي"
                  highlight={showPageEnhancePop}
                  onClick={() => setShowPageEnhancePop((v) => !v)}
                />
                <BottomAction
                  icon={<MoreHorizontal className="h-6 w-6" />}
                  label="أكثر"
                  onClick={() => {
                    setSelectedPageIds(new Set([openPageId]));
                    openOcrModal("selected");
                  }}
                />
              </div>
            </nav>
          </div>
        );
      })()}

      {/* ---------- vFlat "نص" [T] OCR Bottom Sheet ---------- */}
      {ocrSheetOpen && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4"
          onClick={() => setOcrSheetOpen(false)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-t-3xl bg-white p-6 shadow-2xl sm:rounded-3xl animate-fade-up"
          >
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <VflatPageTBadge state={recognizedCount === pages.length && pages.length > 0 ? "done" : "unrecognized"} />
                <div>
                  <h2 className="text-lg font-bold">التعرف على النصوص (OCR)</h2>
                  <p className="text-xs text-gray-500">
                    النصوص الجاهزة: {recognizedCount} من {pages.length} صفحة
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setOcrSheetOpen(false)}
                className="rounded-full p-2 text-gray-400 hover:bg-gray-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {errMsg && (
              <div className="mb-4 flex items-start gap-2 rounded-2xl bg-rose-50 p-3 text-xs font-semibold text-rose-700">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{errMsg}</span>
              </div>
            )}

            <div className="space-y-4">
              <div>
                <p className="mb-2 text-xs font-bold text-gray-700">الصفحات المراد تحويلها لنص</p>
                <div className="grid grid-cols-3 gap-2">
                  <button
                    type="button"
                    disabled={selectedPageIds.size === 0}
                    onClick={() => setOcrScope("selected")}
                    className={`rounded-2xl border p-2.5 text-center text-xs font-bold transition disabled:cursor-not-allowed disabled:opacity-40 ${
                      ocrScope === "selected"
                        ? "border-[#23c2a2] bg-[#ebfbf7]/80 text-[#158d75]"
                        : "border-gray-200 text-gray-600 hover:bg-gray-50"
                    }`}
                  >
                    <div>المحددة</div>
                    <div className="mt-0.5 text-[11px] tabular-nums">({selectedPageIds.size})</div>
                  </button>
                  <button
                    type="button"
                    onClick={() => setOcrScope("unrecognized")}
                    className={`rounded-2xl border p-2.5 text-center text-xs font-bold transition ${
                      ocrScope === "unrecognized"
                        ? "border-[#23c2a2] bg-[#ebfbf7]/80 text-[#158d75]"
                        : "border-gray-200 text-gray-600 hover:bg-gray-50"
                    }`}
                  >
                    <div>غير المقروءة</div>
                    <div className="mt-0.5 text-[11px] tabular-nums">
                      ({Math.max(0, pages.length - recognizedCount)})
                    </div>
                  </button>
                  <button
                    type="button"
                    onClick={() => setOcrScope("all")}
                    className={`rounded-2xl border p-2.5 text-center text-xs font-bold transition ${
                      ocrScope === "all"
                        ? "border-[#23c2a2] bg-[#ebfbf7]/80 text-[#158d75]"
                        : "border-gray-200 text-gray-600 hover:bg-gray-50"
                    }`}
                  >
                    <div>تحديد الكل</div>
                    <div className="mt-0.5 text-[11px] tabular-nums">({pages.length})</div>
                  </button>
                </div>
              </div>

              <div>
                <OcrModeCard
                  onModeChanged={() => {
                    refreshEngines();
                    showToast("تم تحديث وضع استخراج النصوص");
                  }}
                />
                <div className="mb-2 mt-3 flex items-center justify-between">
                  <p className="text-xs font-bold text-gray-700">اختر محرك القراءة (عربي + إنجليزي)</p>
                  <button
                    type="button"
                    onClick={() => setApiKeysOpen(true)}
                    className="inline-flex items-center gap-1 rounded-full bg-[#ebfbf7] px-2.5 py-1 text-[11px] font-bold text-[#158d75] hover:bg-[#d7f7ef]"
                  >
                    <KeyRound className="h-3 w-3" />
                    <span>إضافة / تعديل API</span>
                  </button>
                </div>
                <div className="space-y-2">
                  {engines.map((eng) => {
                    const selected = ocrEnginePick === eng.id;
                    return (
                      <button
                        key={eng.id}
                        type="button"
                        onClick={() => setOcrEnginePick(eng.id)}
                        className={`flex w-full items-center justify-between rounded-2xl border p-3 text-right transition ${
                          selected
                            ? "border-[#23c2a2] bg-[#ebfbf7]/60"
                            : "border-gray-200 hover:bg-gray-50"
                        }`}
                      >
                        <div className="flex items-center gap-2.5">
                          {eng.kind === "browser" ? (
                            <Smartphone className="h-4.5 w-4.5 text-[#1cad90]" />
                          ) : eng.kind === "cloud" ? (
                            <Cloud className="h-4.5 w-4.5 text-sky-500" />
                          ) : eng.id === "qari_hybrid" ? (
                            <Target className="h-4.5 w-4.5 text-[#1cad90]" />
                          ) : (
                            <Zap className="h-4.5 w-4.5 text-[#1cad90]" />
                          )}
                          <div>
                            <div className="text-xs font-bold text-[#14171f]">{eng.name}</div>
                            <div className="text-[11px] text-gray-500">{eng.description}</div>
                          </div>
                        </div>
                        <span
                          className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            eng.available
                              ? "bg-emerald-50 text-emerald-700"
                              : "bg-amber-50 text-amber-700"
                          }`}
                        >
                          {eng.available ? "جاهز" : "غير مفعّل"}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {engines.find((e) => e.id === ocrEnginePick && (e.kind === "cloud" || e.kind === "browser") && !e.available) && (
                <div className="flex items-center justify-between gap-2 rounded-2xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                  <span>
                    {ocrEnginePick === "gemini_browser"
                      ? "أضف مفتاح Gemini المجاني على جهازك ليبدأ الاستخراج المباشر بدون قيود السيرفر."
                      : "هذا المحرك السحابي يحتاج مفتاح API لتشغيله."}
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      openApiKeysFor(
                        ocrEnginePick === "gemini_browser"
                          ? "gemini_browser"
                          : ocrEnginePick === "mistral_ocr"
                            ? "mistral_ocr"
                            : ocrEnginePick === "openrouter"
                              ? "openrouter"
                              : ocrEnginePick === "google_vision"
                                ? "google_vision"
                                : ocrEnginePick === "azure_read"
                                  ? "azure_read"
                                  : "gemini"
                      )
                    }
                    className="shrink-0 rounded-full bg-[#23c2a2] px-3 py-1 font-bold text-white hover:bg-[#1aa88b]"
                  >
                    إضافة المفتاح
                  </button>
                </div>
              )}

              {(ocrEnginePick === "gemini_browser" || ocrEnginePick === "gemini_hybrid" || ocrEnginePick === "openrouter") && (
                <SmartOcrSaverPanel
                  tokenSaver={tokenSaver}
                  textOnly={textOnly}
                  batchSize={ocrBatchSize}
                  onChange={(patch) => {
                    if (patch.token_saver !== undefined) setTokenSaver(patch.token_saver);
                    if (patch.text_only !== undefined) setTextOnly(patch.text_only);
                    if (patch.ocr_batch_size !== undefined) setOcrBatchSize(patch.ocr_batch_size);
                  }}
                />
              )}
            </div>

            <div className="mt-6 flex flex-col gap-2 sm:flex-row">
              <button
                type="button"
                disabled={ocrRunningReq || Boolean(browserOcr?.running)}
                onClick={handleStartOcr}
                className="btn-primary flex-1"
              >
                {ocrRunningReq || browserOcr?.running ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <VflatOcrTextIcon className="h-5 w-5" />
                )}
                <span>
                  {browserOcr?.running
                    ? "جاري الاستخراج من جهازك..."
                    : ocrEnginePick === "gemini_browser"
                      ? "بدء الاستخراج من جهازك (Gemini)"
                      : "بدء استخراج النصوص"}
                </span>
              </button>
              {recognizedCount > 0 && (
                <Link href={`/studio/${id}/export`} className="btn-ghost justify-center">
                  <FileOutput className="h-4 w-4" />
                  <span>تصدير النصوص</span>
                </Link>
              )}
            </div>
          </div>
        </div>
      )}

      {/* ---------- vFlat "أكثر" Tools Sheet ---------- */}
      {moreSheetOpen && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4"
          onClick={() => setMoreSheetOpen(false)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md space-y-4 rounded-t-3xl bg-white p-6 shadow-2xl sm:rounded-3xl animate-fade-up"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold">خيارات العرض والأدوات</h2>
              <button
                type="button"
                onClick={() => setMoreSheetOpen(false)}
                className="rounded-full p-1.5 text-gray-400 hover:bg-gray-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div>
              <p className="mb-2 text-xs font-bold text-gray-500">عدد الأعمدة في الشبكة</p>
              <div className="grid grid-cols-3 gap-2">
                {([3, 4, 5] as const).map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setCols(c)}
                    className={`rounded-xl border py-2 text-xs font-bold ${
                      cols === c
                        ? "border-[#23c2a2] bg-[#ebfbf7] text-[#158d75]"
                        : "border-gray-200 text-gray-600"
                    }`}
                  >
                    {c} أعمدة
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <button
                type="button"
                onClick={() => {
                  setShowOriginalInGrid((v) => !v);
                  setMoreSheetOpen(false);
                }}
                className="flex w-full items-center justify-between rounded-2xl border border-gray-200 p-3.5 text-sm font-semibold hover:bg-gray-50"
              >
                <span>عرض الصور في الحاويات</span>
                <span className="text-xs font-bold text-[#1cad90]">
                  {showOriginalInGrid ? "الأصلية (قبل)" : "المحسّنة (بعد vFlat)"}
                </span>
              </button>

              <button
                type="button"
                onClick={() => {
                  setSelectMode(true);
                  setMoreSheetOpen(false);
                }}
                className="flex w-full items-center gap-3 rounded-2xl border border-gray-200 p-3.5 text-sm font-semibold hover:bg-gray-50"
              >
                <CheckSquare className="h-4.5 w-4.5 text-[#1cad90]" />
                <span>تحديد صفحات (حذف / تدوير / استخراج نص)</span>
              </button>

              {doc && activeJob && (
                <button
                  type="button"
                  onClick={async () => {
                    setDoc(await api.pauseDocument(doc.id));
                    setMoreSheetOpen(false);
                  }}
                  className="flex w-full items-center gap-3 rounded-2xl border border-gray-200 p-3.5 text-sm font-semibold hover:bg-gray-50"
                >
                  <Pause className="h-4.5 w-4.5 text-amber-600" />
                  <span>إيقاف المعالجة مؤقتاً</span>
                </button>
              )}

              {doc?.status === "paused" && (
                <button
                  type="button"
                  onClick={async () => {
                    setDoc(await api.resumeDocument(doc.id));
                    setMoreSheetOpen(false);
                  }}
                  className="flex w-full items-center gap-3 rounded-2xl border border-gray-200 p-3.5 text-sm font-semibold hover:bg-gray-50"
                >
                  <Play className="h-4.5 w-4.5 text-[#1cad90]" />
                  <span>استئناف المعالجة</span>
                </button>
              )}

              <button
                type="button"
                onClick={async () => {
                  if (!doc) return;
                  await api.rebuildDocument(doc.id);
                  setMoreSheetOpen(false);
                  showToast("جاري إعادة بناء ملف PDF القابل للبحث...");
                }}
                className="flex w-full items-center gap-3 rounded-2xl border border-gray-200 p-3.5 text-sm font-semibold hover:bg-gray-50"
              >
                <RefreshCw className="h-4.5 w-4.5 text-gray-600" />
                <span>إعادة تجميع ملف PDF النهائي</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  setMoreSheetOpen(false);
                  setApiKeysOpen(true);
                }}
                className="flex w-full items-center gap-3 rounded-2xl border border-[#23c2a2]/40 bg-[#ebfbf7]/50 p-3.5 text-sm font-semibold text-[#158d75] hover:bg-[#ebfbf7]"
              >
                <KeyRound className="h-4.5 w-4.5" />
                <span>إدارة مفاتيح API السحابية بأمان</span>
              </button>

              <TokenOptionRow
                usage={tokenUsage}
                visible={showTokenPill}
                onToggleVisible={setShowTokenPill}
                onOpenDetails={() => {
                  setMoreSheetOpen(false);
                  refreshTokenUsage();
                  setTokenModalOpen(true);
                }}
              />

              <RetentionStorageCard onCleaned={fetchAll} />
            </div>
          </div>
        </div>
      )}

      {/* ---------- Quick Jump to Page Modal (1..1000) ---------- */}
      {jumpModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
          onClick={() => setJumpModalOpen(false)}
        >
          <form
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleJumpToPage}
            className="w-full max-w-xs space-y-4 rounded-3xl bg-white p-5 shadow-2xl animate-fade-up"
          >
            <h3 className="text-base font-bold">الانتقال السريع لصفحة</h3>
            <input
              type="number"
              min={1}
              max={Math.max(1, pages.length)}
              autoFocus
              value={jumpInput}
              onChange={(e) => setJumpInput(e.target.value)}
              placeholder={`أدخل رقماً من 1 إلى ${pages.length}`}
              className="w-full rounded-2xl border border-gray-200 px-4 py-2.5 text-center text-base font-bold focus:border-[#23c2a2] focus:outline-none"
            />
            <div className="flex gap-2">
              <button type="submit" className="btn-primary flex-1 !py-2">
                انتقال
              </button>
              <button
                type="button"
                onClick={() => setJumpModalOpen(false)}
                className="btn-ghost !py-2"
              >
                إلغاء
              </button>
            </div>
          </form>
        </div>
      )}

      {/* ---------- Secure API Keys Modal ---------- */}
      <ApiKeysModal
        open={apiKeysOpen}
        initialTab={apiKeysInitialTab}
        onClose={() => setApiKeysOpen(false)}
        onUpdated={() => {
          refreshEngines();
          showToast("تم حفظ وتحديث مفتاح API بنجاح");
        }}
      />

      {/* ---------- Importing New PDF Overlay ---------- */}
      {importingNew && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-sm rounded-3xl bg-white p-6 text-center shadow-2xl">
            <Loader2 className="mx-auto h-8 w-8 animate-spin text-[#23c2a2]" />
            <p className="mt-3 text-sm font-bold">جاري استيراد الملف الجديد ({importPct}%)...</p>
          </div>
        </div>
      )}
    </div>
  );
}

function BottomAction({
  icon,
  label,
  onClick,
  badge,
  highlight,
}: {
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
  badge?: string;
  highlight?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`relative flex flex-col items-center justify-center gap-1 rounded-xl py-1.5 text-center transition ${
        highlight
          ? "text-[#1cad90]"
          : "text-[#1f2937] hover:bg-gray-50 hover:text-[#1cad90]"
      }`}
    >
      <span className="relative">
        {icon}
        {badge && (
          <span className="absolute -top-1.5 -left-2.5 rounded-full bg-[#f06449] px-1.5 py-0.2 text-[9px] font-extrabold text-white">
            {badge}
          </span>
        )}
      </span>
      <span className="text-[11px] font-bold leading-tight">{label}</span>
    </button>
  );
}

export default function StudioPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <Suspense
      fallback={
        <div className="flex h-screen items-center justify-center bg-white">
          <Loader2 className="h-8 w-8 animate-spin text-[#23c2a2]" />
        </div>
      }
    >
      <StudioInner id={id} />
    </Suspense>
  );
}
