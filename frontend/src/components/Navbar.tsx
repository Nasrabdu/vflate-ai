"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Plus, ScanText } from "lucide-react";

export function Navbar() {
  const pathname = usePathname();
  const inStudio = pathname?.startsWith("/studio");

  return (
    <header className={`sticky top-0 z-40 ${inStudio ? "bg-white border-b border-[var(--border)]" : ""}`}>
      <div className={`mx-auto flex h-16 items-center justify-between px-4 sm:px-6 ${inStudio ? "max-w-none" : "max-w-6xl"}`}>
        <Link href="/" className="group flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-500 to-sky-500 text-white shadow-lg shadow-brand-500/30 transition group-hover:rotate-6">
            <ScanText className="h-5 w-5" />
          </span>
          <span className="text-lg font-bold tracking-tight">
            Vflate<span className="text-brand-600">.</span>
          </span>
        </Link>

        {pathname !== "/" && (
          <Link href="/" className="btn-ghost">
            <Plus className="h-4 w-4" />
            <span>ملف جديد</span>
          </Link>
        )}
      </div>
    </header>
  );
}
