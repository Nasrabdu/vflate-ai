"use client";

import { use, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  Braces,
  Check,
  Download,
  FileText,
  FileType2,
  Hash,
  Loader2,
  NotebookText,
} from "lucide-react";
import { api, documentDownloadUrl, exportDownloadUrl, formatBytes } from "@/lib/api";
import type { DocumentOut, ExportOut } from "@/lib/types";

const FORMATS: {
  id: ExportOut["format"];
  title: string;
  hint: string;
  icon: typeof FileText;
  color: string;
}[] = [
  {
    id: "pdf",
    title: "PDF قابل للبحث",
    hint: "نفس صفحات الكتاب مع طبقة نصية مخفية قابلة للبحث والنسخ",
    icon: FileText,
    color: "from-[#23c2a2] to-[#158d75]",
  },
  {
    id: "docx",
    title: "مستند Word (.docx)",
    hint: "قابل للتعديل باتجاه عربي صحيح (RTL)",
    icon: FileType2,
    color: "from-blue-600 to-sky-400",
  },
  {
    id: "txt",
    title: "ملف نصي (.txt)",
    hint: "النصوص الكاملة لجميع الصفحات بترميز UTF-8",
    icon: NotebookText,
    color: "from-slate-700 to-slate-500",
  },
  {
    id: "md",
    title: "Markdown (.md)",
    hint: "مقسّم بعناوين الصفحات لـ Notion و Obsidian",
    icon: Hash,
    color: "from-emerald-600 to-teal-400",
  },
  {
    id: "json",
    title: "بيانات JSON",
    hint: "نصوص وإحداثيات كل سطر وكلمة للمطورين",
    icon: Braces,
    color: "from-amber-500 to-orange-500",
  },
];

const QUALITIES = [
  { id: "small", t: "حجم صغير" },
  { id: "balanced", t: "متوازن" },
  { id: "high", t: "عالي الدقة" },
] as const;

export default function ExportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [doc, setDoc] = useState<DocumentOut | null>(null);
  const [list, setList] = useState<ExportOut[]>([]);
  const [quality, setQuality] = useState<"small" | "balanced" | "high">("balanced");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [d, l] = await Promise.all([api.getDocument(id), api.listExports(id)]);
    setDoc(d);
    setList(l);
  }, [id]);

  useEffect(() => {
    refresh().catch(() => {});
    const t = setInterval(() => refresh().catch(() => {}), 2500);
    return () => clearInterval(t);
  }, [refresh]);

  const make = async (fmt: ExportOut["format"]) => {
    setErr(null);
    setBusy(fmt);
    try {
      await api.createExport(id, fmt, quality);
      await refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "تعذر بدء التصدير");
    } finally {
      setBusy(null);
    }
  };

  const latest = (fmt: string) => list.find((e) => e.format === fmt);

  return (
    <div className="min-h-screen bg-[#fafafa] pb-16">
      <header className="sticky top-0 z-30 border-b border-[#eceeef] bg-white">
        <div className="mx-auto flex h-16 max-w-4xl items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-3">
            <Link
              href={`/studio/${id}`}
              className="flex h-10 w-10 items-center justify-center rounded-full text-[#14171f] hover:bg-gray-100"
            >
              <ArrowRight className="h-6 w-6" />
            </Link>
            <div>
              <h1 className="text-lg font-bold">مشاركة وتصدير الملف</h1>
              <p className="text-xs text-gray-500">{doc?.title}</p>
            </div>
          </div>

          {doc?.output_ready && (
            <a href={documentDownloadUrl(id)} className="btn-primary !px-4 !py-2 !text-xs">
              <Download className="h-4 w-4" />
              <span>تحميل PDF ({formatBytes(doc.output_size_bytes)})</span>
            </a>
          )}
        </div>
      </header>

      <div className="mx-auto max-w-4xl px-4 pt-6 sm:px-6">
        {err && (
          <div className="mb-6 rounded-2xl bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">
            {err}
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {FORMATS.map((f) => {
            const Icon = f.icon;
            const ex = latest(f.id);
            const running = busy === f.id || ex?.status === "pending" || ex?.status === "running";
            return (
              <div key={f.id} className="card flex flex-col gap-4 p-5">
                <div className="flex items-center gap-3">
                  <span
                    className={`flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br ${f.color} text-white shadow-sm`}
                  >
                    <Icon className="h-6 w-6" />
                  </span>
                  <div>
                    <p className="font-bold">{f.title}</p>
                    <p className="text-xs text-gray-500">{f.hint}</p>
                  </div>
                </div>

                {f.id === "pdf" && (
                  <div className="grid grid-cols-3 gap-1 rounded-full bg-gray-100 p-1 text-xs font-semibold">
                    {QUALITIES.map((q) => (
                      <button
                        key={q.id}
                        type="button"
                        onClick={() => setQuality(q.id)}
                        className={`rounded-full py-1.5 transition ${
                          quality === q.id ? "bg-white text-[#14171f] shadow-xs" : "text-gray-500"
                        }`}
                      >
                        {q.t}
                      </button>
                    ))}
                  </div>
                )}

                <div className="mt-auto flex items-center gap-2">
                  {ex?.status === "done" ? (
                    <>
                      <a href={exportDownloadUrl(ex.id)} className="btn-primary flex-1 !py-2.5 text-sm">
                        <Download className="h-4 w-4" />
                        تحميل · {formatBytes(ex.size_bytes)}
                      </a>
                      <button
                        type="button"
                        onClick={() => make(f.id)}
                        className="btn-ghost"
                        title="إعادة التجهيز"
                      >
                        <Check className="h-4 w-4 text-[#1cad90]" />
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      disabled={running}
                      onClick={() => make(f.id)}
                      className="btn-ghost w-full !py-2.5"
                    >
                      {running ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin text-[#23c2a2]" /> جاري التجهيز...
                        </>
                      ) : ex?.status === "failed" ? (
                        "فشل — حاول مجدداً"
                      ) : (
                        "تجهيز الملف"
                      )}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
