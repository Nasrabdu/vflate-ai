"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertCircle, CheckCircle2, KeyRound, Loader2, LogOut, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import type { AuthStatus } from "@/lib/types";

export function AccountSecurityCard() {
  const router = useRouter();
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    api
      .getAuthStatus()
      .then((s) => {
        setAuth(s);
        if (s.username) setNewUsername(s.username);
      })
      .catch(() => {});
  }, []);

  if (!auth?.auth_enabled) return null;

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await api.logout();
      router.replace("/login");
      router.refresh();
    } finally {
      setLoggingOut(false);
    }
  };

  const handleChange = async (e: React.FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    if (!currentPassword || newPassword.length < 4) {
      setFeedback({ ok: false, text: "أدخل كلمة المرور الحالية وكلمة مرور جديدة (4 أحرف على الأقل)." });
      return;
    }
    setSaving(true);
    try {
      const res = await api.changePassword({
        current_password: currentPassword,
        new_username: newUsername.trim() || undefined,
        new_password: newPassword,
      });
      setAuth((prev) => (prev ? { ...prev, username: res.username } : prev));
      setCurrentPassword("");
      setNewPassword("");
      setFeedback({ ok: true, text: res.message });
    } catch (err) {
      setFeedback({ ok: false, text: err instanceof Error ? err.message : "تعذّر تحديث كلمة المرور" });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-2xl border border-gray-200 bg-gray-50/70 p-3.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#ebfbf7] text-[#158d75]">
            <ShieldCheck className="h-4 w-4" />
          </span>
          <div>
            <div className="text-xs font-bold text-[#14171f]">
              حساب الدخول: <span dir="ltr">{auth.username || "admin"}</span>
            </div>
            <div className="text-[11px] text-gray-500">محفوظ ومشفّر بـ scrypt في قاعدة البيانات</div>
          </div>
        </div>

        <button
          type="button"
          disabled={loggingOut}
          onClick={handleLogout}
          className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-bold text-rose-600 hover:bg-rose-100 disabled:opacity-50"
        >
          {loggingOut ? <Loader2 className="h-3 w-3 animate-spin" /> : <LogOut className="h-3 w-3" />}
          <span>خروج</span>
        </button>
      </div>

      <button
        type="button"
        onClick={() => {
          setShowForm((v) => !v);
          setFeedback(null);
        }}
        className="mt-2.5 inline-flex items-center gap-1.5 text-[11px] font-bold text-[#158d75] hover:underline"
      >
        <KeyRound className="h-3.5 w-3.5" />
        <span>{showForm ? "إخفاء نموذج تغيير كلمة المرور" : "تغيير اسم المستخدم أو كلمة المرور"}</span>
      </button>

      {showForm && (
        <form onSubmit={handleChange} className="mt-3 space-y-2.5 border-t border-gray-200 pt-3">
          <input
            type="text"
            dir="ltr"
            value={newUsername}
            onChange={(e) => setNewUsername(e.target.value)}
            placeholder="اسم المستخدم"
            className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs focus:border-[#23c2a2] focus:outline-none"
          />
          <input
            type="password"
            dir="ltr"
            autoComplete="current-password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            placeholder="كلمة المرور الحالية"
            className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs focus:border-[#23c2a2] focus:outline-none"
          />
          <input
            type="password"
            dir="ltr"
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            placeholder="كلمة المرور الجديدة (4 أحرف فأكثر)"
            className="w-full rounded-xl border border-gray-200 bg-white px-3 py-2 text-xs focus:border-[#23c2a2] focus:outline-none"
          />

          {feedback && (
            <div
              className={`flex items-start gap-1.5 rounded-xl p-2.5 text-[11px] font-semibold ${
                feedback.ok ? "bg-emerald-50 text-emerald-800" : "bg-rose-50 text-rose-700"
              }`}
            >
              {feedback.ok ? (
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
              ) : (
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
              )}
              <span>{feedback.text}</span>
            </div>
          )}

          <button type="submit" disabled={saving} className="btn-primary w-full !py-2 text-xs">
            {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />}
            <span>حفظ بيانات الدخول الجديدة</span>
          </button>
        </form>
      )}
    </div>
  );
}
