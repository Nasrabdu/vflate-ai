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
