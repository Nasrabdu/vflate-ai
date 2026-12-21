"use client";

import { useRef, useState } from "react";
import { MoveHorizontal } from "lucide-react";
import type { OcrLine } from "@/lib/types";

interface BeforeAfterSliderProps {
  origUrl: string;
  cleanUrl: string;
  hasClean: boolean;
  viewMode: "compare" | "clean" | "orig";
  showOcrBoxes: boolean;
  lines: OcrLine[];
  highlightBoxes?: [number, number, number, number][];
  activeLineIndex?: number | null;
  onSelectLine?: (index: number) => void;
  zoom: number;
}

export function BeforeAfterSlider({
  origUrl,
  cleanUrl,
  hasClean,
  viewMode,
  showOcrBoxes,
  lines,
  highlightBoxes = [],
  activeLineIndex = null,
  onSelectLine,
  zoom,
}: BeforeAfterSliderProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [splitPct, setSplitPct] = useState(50);
  const [dragging, setDragging] = useState(false);

  const updateFromClientX = (clientX: number) => {
    const el = containerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const pct = ((clientX - rect.left) / Math.max(1, rect.width)) * 100;
    setSplitPct(Math.max(2, Math.min(98, pct)));
  };

  const showCompare = viewMode === "compare" && hasClean;
  const baseSrc = viewMode === "orig" || !hasClean ? origUrl : cleanUrl;

  return (
    <div className="flex h-full w-full items-start justify-center overflow-auto p-4 sm:p-6">
      <div
        ref={containerRef}
        dir="ltr"
        style={{ width: `${Math.round(640 * zoom)}px`, maxWidth: "none" }}
        className="relative select-none overflow-hidden rounded-2xl border border-white bg-white shadow-xl shadow-violet-900/10"
        onPointerMove={(e) => {
          if (dragging) updateFromClientX(e.clientX);
        }}
        onPointerUp={() => setDragging(false)}
        onPointerLeave={() => setDragging(false)}
      >
        {/* Base image ("After / Cleaned" when comparing, or chosen single mode) */}
        <img
          src={baseSrc}
          alt="صفحة المستند"
          draggable={false}
          className="block h-auto w-full"
        />

        {/* Before image clipped on left side when in compare mode */}
        {showCompare && (
          <>
            <div
              className="pointer-events-none absolute inset-0 overflow-hidden"
              style={{ clipPath: `inset(0 ${100 - splitPct}% 0 0)` }}
            >
              <img
                src={origUrl}
                alt="الصفحة الأصلية قبل المعالجة"
                draggable={false}
                className="block h-full w-full object-cover"
              />
            </div>

            {/* Labels */}
            <div className="pointer-events-none absolute left-3 top-3 rounded-full bg-slate-900/75 px-2.5 py-1 text-[11px] font-bold text-white backdrop-blur-sm">
              قبل (الأصل)
            </div>
            <div className="pointer-events-none absolute right-3 top-3 rounded-full bg-[#23c2a2]/95 px-2.5 py-1 text-[11px] font-bold text-white backdrop-blur-sm">
              بعد (vFlat)
            </div>

            {/* Draggable divider */}
            <div
              className="absolute inset-y-0 z-20 w-0.5 cursor-ew-resize bg-[#23c2a2] shadow-[0_0_10px_rgba(35,194,162,0.7)]"
              style={{ left: `${splitPct}%` }}
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                setDragging(true);
                updateFromClientX(e.clientX);
              }}
            >
              <button
                type="button"
                aria-label="اسحب للمقارنة بين قبل وبعد"
                className="absolute left-1/2 top-1/2 flex h-9 w-9 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border-2 border-white bg-[#23c2a2] text-white shadow-md hover:bg-[#1aa88b]"
              >
                <MoveHorizontal className="h-4 w-4" />
              </button>
            </div>
          </>
        )}

        {/* OCR line boxes overlay */}
        {showOcrBoxes && lines.length > 0 && (
          <div className="absolute inset-0 z-10">
            {lines.map((ln, idx) => {
              const [x0, y0, x1, y1] = ln.bbox;
              const isActive = activeLineIndex === idx;
              return (
                <button
                  key={idx}
                  type="button"
                  title={ln.text}
                  onClick={() => onSelectLine?.(idx)}
                  style={{
                    left: `${x0 * 100}%`,
                    top: `${y0 * 100}%`,
                    width: `${Math.max(0.5, (x1 - x0) * 100)}%`,
                    height: `${Math.max(0.8, (y1 - y0) * 100)}%`,
                  }}
                  className={`absolute rounded-[2px] border transition ${
                    isActive
                      ? "border-[#23c2a2] bg-[#23c2a2]/20 ring-2 ring-[#23c2a2]/40"
                      : "border-sky-500/60 bg-sky-400/10 hover:bg-sky-400/25"
                  }`}
                />
              );
            })}
          </div>
        )}

        {/* Search match highlights — vivid high-contrast marker that keeps black Arabic ink razor sharp */}
        {highlightBoxes.length > 0 && (
          <div className="pointer-events-none absolute inset-0 z-15">
            {highlightBoxes.map((b, i) => (
              <div
                key={i}
                style={{
                  left: `${b[0] * 100}%`,
                  top: `${b[1] * 100}%`,
                  width: `${Math.max(1.5, (b[2] - b[0]) * 100)}%`,
                  height: `${Math.max(1.5, (b[3] - b[1]) * 100)}%`,
                }}
                className="absolute rounded-[4px] border-2 border-orange-500 bg-[#ffea00]/70 shadow-[0_0_0_2px_rgba(255,152,0,0.35)] mix-blend-multiply"
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
