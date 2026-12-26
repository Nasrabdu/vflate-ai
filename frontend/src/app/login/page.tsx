"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { AlertCircle, Eye, EyeOff, Loader2, Lock, ScanText, ShieldCheck, User } from "lucide-react";
import { api } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!username.trim() || !password) {
      setError("يرجى إدخال اسم المستخدم وكلمة المرور.");
      return;
    }

    setSubmitting(true);
    try {
      await api.login(username.trim(), password);
      router.replace("/");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "فشل تسجيل الدخول");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-gradient-to-b from-[#f4fbf9] via-white to-[#f7f8fa] px-4 py-10">
      <div className="w-full max-w-sm rounded-3xl border border-gray-200/80 bg-white p-7 shadow-xl shadow-black/[0.04] animate-fade-up">
        {/* Brand */}
        <div className="mb-6 flex flex-col items-center text-center">
          <span className="mb-3 flex h-14 w-14 items-center justify-center rounded-2xl bg-[#23c2a2] text-white shadow-lg shadow-[#23c2a2]/30">
            <ScanText className="h-7 w-7" />
          </span>
          <h1 className="text-xl font-bold text-[#14171f]">Vflate PDF Studio</h1>
          <p className="mt-1 text-xs text-gray-500">سجّل الدخول للوصول إلى مكتبتك ومستنداتك</p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="vflate-user" className="mb-1.5 block text-xs font-bold text-gray-700">
              اسم المستخدم
            </label>
            <div className="relative">
              <User className="pointer-events-none absolute right-3.5 top-3 h-4 w-4 text-gray-400" />
              <input
                id="vflate-user"
                type="text"
                dir="ltr"
                autoFocus
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="admin"
                className="w-full rounded-xl border border-gray-200 bg-gray-50/60 py-2.5 pl-3.5 pr-10 text-sm text-[#14171f] transition focus:border-[#23c2a2] focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label htmlFor="vflate-pass" className="mb-1.5 block text-xs font-bold text-gray-700">
              كلمة المرور
            </label>
            <div className="relative">
              <Lock className="pointer-events-none absolute right-3.5 top-3 h-4 w-4 text-gray-400" />
              <input
                id="vflate-pass"
                type={showPassword ? "text" : "password"}
                dir="ltr"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full rounded-xl border border-gray-200 bg-gray-50/60 py-2.5 pl-10 pr-10 text-sm text-[#14171f] transition focus:border-[#23c2a2] focus:bg-white focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? "إخفاء كلمة المرور" : "إظهار كلمة المرور"}
                className="absolute left-2.5 top-2 rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700"
              >
                {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          {error && (
            <div className="flex items-start gap-2 rounded-2xl bg-rose-50 p-3 text-xs font-semibold text-rose-700">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              <span>{error}</span>
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="btn-primary mt-2 w-full !py-3 text-sm"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Lock className="h-4 w-4" />}
            <span>{submitting ? "جاري التحقق..." : "تسجيل الدخول"}</span>
          </button>
        </form>

        <div className="mt-5 flex items-center justify-center gap-1.5 border-t border-gray-100 pt-4 text-[11px] text-gray-400">
          <ShieldCheck className="h-3.5 w-3.5 text-[#1cad90]" />
          <span>حماية مشفّرة (scrypt + جلسة HttpOnly آمنة)</span>
        </div>
      </div>
    </main>
  );
}
