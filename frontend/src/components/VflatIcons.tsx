"use client";

import React from "react";

/**
 * Iconic vFlat [T] status badge displayed in the top-right corner of every page container:
 * - "unrecognized": coral-red [T] square with exclamation (!) circle dot (matches vFlat screenshot!)
 * - "running": mint-teal [T] square with pulsing/spinning dot
 * - "done": mint-teal [T] square with check (✓) circle dot
 */
export function VflatPageTBadge({
  state,
  onClick,
}: {
  state: "unrecognized" | "running" | "done";
  onClick?: (e: React.MouseEvent) => void;
}) {
  const isDone = state === "done";
  const isRunning = state === "running";
  const bg = isDone ? "#23c2a2" : isRunning ? "#0ea5e9" : "#f06449";

  return (
    <span
      role={onClick ? "button" : undefined}
      onClick={onClick}
      title={
        isDone
          ? "تم استخراج النص القابل للبحث (اضغط للمعاينة)"
          : isRunning
            ? "جاري استخراج النص..."
            : "لم يُستخرج النص بعد — اضغط «نص» بالأسفل لاستخراجه"
      }
      className="relative inline-flex h-6 w-6 items-center justify-center rounded-[6px] text-white shadow-xs select-none"
      style={{ backgroundColor: bg }}
    >
      <span className="font-serif text-[14px] font-extrabold leading-none tracking-tight">T</span>
      {/* Corner status dot */}
      <span
        className={`absolute -right-1 -top-1 flex h-3.5 w-3.5 items-center justify-center rounded-full border border-white text-[9px] font-black leading-none text-white ${
          isRunning ? "animate-ping" : ""
        }`}
        style={{ backgroundColor: bg }}
      >
        {isDone ? "✓" : isRunning ? "•" : "!"}
      </span>
    </span>
  );
}

/** Stacked pages count icon (❐) next to page count in the Library */
export function StackedPagesIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" className={className} aria-hidden="true">
      <rect x="6" y="3" width="10" height="12" rx="2" fill="#E5E7EB" />
      <rect x="3" y="6" width="10" height="12" rx="2" fill="#D1D5DB" />
    </svg>
  );
}

/** vFlat bottom-bar "استيراد" icon (image frame with inward arrow) */
export function VflatImportIcon({ className = "h-6 w-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" className={className}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M19 11V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h7" />
      <path strokeLinecap="round" strokeLinejoin="round" d="m3 14 4-4 3.5 3.5L13 11l2 2" />
      <path strokeLinecap="round" strokeLinejoin="round" d="M21 16h-6m0 0 2.5-2.5M15 16l2.5 2.5" />
    </svg>
  );
}

/** vFlat bottom-bar "نص" [T] corner-brackets OCR icon */
export function VflatOcrTextIcon({ className = "h-6 w-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" className={className}>
      <path strokeLinecap="round" d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3" />
      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.1" d="M8.5 8.5h7M12 8.5v7.5" />
    </svg>
  );
}

/** vFlat bottom-bar "إنشاء PDF" document icon with PDF label */
export function VflatPdfIcon({ className = "h-6 w-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" className={className}>
      <path
        d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5Z"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <path d="M14 3v5h5" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
      <text x="12" y="16.5" textAnchor="middle" fill="currentColor" fontSize="6.4" fontWeight="800" fontFamily="sans-serif">
        PDF
      </text>
    </svg>
  );
}

/** vFlat bottom-bar "ZIP / تصدير" folder icon with ZIP label */
export function VflatZipIcon({ className = "h-6 w-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" className={className}>
      <path
        d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <text x="12" y="16" textAnchor="middle" fill="currentColor" fontSize="6.2" fontWeight="800" fontFamily="sans-serif">
        ZIP
      </text>
    </svg>
  );
}

/**
 * Exact vFlat page-card centered processing overlay (matches user's vFlat video 00:03–00:10):
 * - "waiting": soft dimmed veil + centered gray circle with gray 'T' (queued / pending)
 * - "running": soft dimmed veil + centered animated spinning mint-green (#23c2a2) ring + mint 'T'
 */
export function VflatPageProcessingOverlay({ state }: { state: "waiting" | "running" }) {
  const isRunning = state === "running";
  return (
    <div
      className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center bg-black/[0.14] transition-opacity"
      aria-label={isRunning ? "العمل جاري" : "العمل ينتظر"}
    >
      <div className="relative flex h-12 w-12 items-center justify-center rounded-full bg-white/75 shadow-sm backdrop-blur-[1px] sm:h-14 sm:w-14">
        {isRunning ? (
          <svg
            viewBox="0 0 48 48"
            className="absolute inset-0 h-full w-full -rotate-90 animate-spin"
            style={{ animationDuration: "1.15s" }}
            aria-hidden="true"
          >
            <circle cx="24" cy="24" r="21" fill="none" stroke="#d9e2e0" strokeWidth="3.2" />
            <circle
              cx="24"
              cy="24"
              r="21"
              fill="none"
              stroke="#23c2a2"
              strokeWidth="3.4"
              strokeLinecap="round"
              strokeDasharray="88 132"
            />
          </svg>
        ) : (
          <svg viewBox="0 0 48 48" className="absolute inset-0 h-full w-full" aria-hidden="true">
            <circle cx="24" cy="24" r="21" fill="none" stroke="#9aa0a6" strokeWidth="2.4" strokeOpacity="0.65" />
          </svg>
        )}
        <span
          className={`font-serif text-[22px] font-bold leading-none select-none sm:text-[25px] ${
            isRunning ? "text-[#23c2a2]" : "text-[#6b7280]"
          }`}
        >
          T
        </span>
      </div>
    </div>
  );
}

/**
 * Exact vFlat Single-Page Viewer segmented pill: [ صورة | [T!] نص ]
 * Matches the user's attached screenshot 1:1.
 */
export function VflatViewerModePill({
  mode,
  hasText,
  onChange,
}: {
  mode: "image" | "text";
  hasText: boolean;
  onChange: (next: "image" | "text") => void;
}) {
  return (
    <div
      dir="rtl"
      className="inline-flex items-center rounded-full bg-[#9b9fa5]/95 p-1 shadow-[0_6px_20px_rgba(0,0,0,0.18)] backdrop-blur-sm select-none"
    >
      {/* Right segment in RTL: [T!] نص */}
      <button
        type="button"
        onClick={() => onChange("text")}
        className={`inline-flex items-center gap-2 rounded-full px-5 py-2 text-[14px] font-bold transition ${
          mode === "text"
            ? "bg-[#5a5e63] text-white shadow-xs"
            : "bg-transparent text-white/95 hover:bg-white/10"
        }`}
      >
        <span
          className="relative inline-flex h-5 w-5 items-center justify-center rounded-[5px] text-white"
          style={{ backgroundColor: hasText ? "#23c2a2" : "#d9423a" }}
        >
          <span className="font-serif text-[12px] font-extrabold leading-none">T</span>
          {!hasText && (
            <span className="absolute -left-1.5 -top-1.5 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-[#d9423a] text-[9px] font-black leading-none text-white ring-1 ring-[#5a5e63]">
              !
            </span>
          )}
        </span>
        <span>نص</span>
      </button>

      {/* Left segment in RTL: صورة */}
      <button
        type="button"
        onClick={() => onChange("image")}
        className={`inline-flex items-center justify-center rounded-full px-5 py-2 text-[14px] font-bold transition ${
          mode === "image"
            ? "bg-[#5a5e63] text-white shadow-xs"
            : "bg-transparent text-white/95 hover:bg-white/10"
        }`}
      >
        صورة
      </button>
    </div>
  );
}

/**
 * Exact vFlat Single-Page Viewer live processing pill (matches video 00:11–00:24):
 * - "waiting": (clock) العمل ينتظر | Cancel
 * - "running": (spinner) العمل جاري | Cancel
 */
export function VflatViewerWorkPill({
  state,
  onCancel,
  cancelling,
}: {
  state: "waiting" | "running";
  onCancel: () => void;
  cancelling?: boolean;
}) {
  const isRunning = state === "running";
  return (
    <div
      dir="rtl"
      className="inline-flex items-center gap-3 rounded-full bg-[#92969c]/95 px-5 py-2.5 text-[14px] font-bold text-white shadow-[0_6px_20px_rgba(0,0,0,0.2)] backdrop-blur-sm select-none"
    >
      <span className="inline-flex items-center gap-2">
        {isRunning ? (
          <svg
            viewBox="0 0 24 24"
            className="h-5 w-5 animate-spin text-white"
            style={{ animationDuration: "1s" }}
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="9" fill="none" stroke="rgba(255,255,255,0.35)" strokeWidth="2.4" />
            <path
              d="M12 3a9 9 0 0 1 9 9"
              fill="none"
              stroke="white"
              strokeWidth="2.6"
              strokeLinecap="round"
            />
          </svg>
        ) : (
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="h-5 w-5 text-white/95">
            <circle cx="12" cy="12" r="9" />
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 7v5l3 2" />
          </svg>
        )}
        <span>{isRunning ? "العمل جاري" : "العمل ينتظر"}</span>
      </span>

      <span className="h-4 w-px bg-white/40" aria-hidden="true" />

      <button
        type="button"
        disabled={cancelling}
        onClick={onCancel}
        className="text-[13px] font-semibold tracking-wide text-white/95 transition hover:text-rose-200 disabled:opacity-50"
      >
        {cancelling ? "..." : "Cancel"}
      </button>
    </div>
  );
}

/**
 * Exact vFlat floating white CTA pill (matches video 00:15):
 * [ [T] قم بتشغيل التعرف على النص ]
 */
export function VflatRunOcrFloatButton({
  onClick,
  loading,
}: {
  onClick: () => void;
  loading?: boolean;
}) {
  return (
    <button
      type="button"
      disabled={loading}
      onClick={onClick}
      className="inline-flex items-center gap-3 rounded-2xl border border-gray-200 bg-white px-6 py-3 text-[14px] font-bold text-[#14171f] shadow-[0_8px_28px_rgba(0,0,0,0.12)] transition hover:border-[#23c2a2] hover:text-[#158d75] active:scale-[0.99] disabled:opacity-60"
    >
      <span>{loading ? "جاري بدء التعرف على النص..." : "قم بتشغيل التعرف على النص"}</span>
      <VflatOcrTextIcon className="h-5 w-5 text-[#14171f]" />
    </button>
  );
}
