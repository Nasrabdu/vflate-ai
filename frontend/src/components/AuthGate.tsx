"use client";

import { useCallback, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { Loader2, Shield } from "lucide-react";
import { api } from "@/lib/api";

export function AuthGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const isLoginPage = pathname === "/login";

  const [state, setState] = useState<"checking" | "allowed" | "redirecting">("checking");

  const check = useCallback(async () => {
    try {
      const status = await api.getAuthStatus();
      if (!status.auth_enabled) {
        if (isLoginPage) {
          setState("redirecting");
          router.replace("/");
        } else {
          setState("allowed");
        }
        return;
      }

      if (status.authenticated) {
        if (isLoginPage) {
          setState("redirecting");
          router.replace("/");
        } else {
          setState("allowed");
        }
      } else {
        if (isLoginPage) {
          setState("allowed");
        } else {
          setState("redirecting");
          router.replace("/login");
        }
      }
    } catch {
      // If auth endpoint is temporarily unreachable, fail safe to login on protected routes
      setState(isLoginPage ? "allowed" : "checking");
    }
  }, [isLoginPage, router]);

  useEffect(() => {
    check();
  }, [check]);

  useEffect(() => {
    const onUnauthorized = () => {
      if (!isLoginPage) {
        setState("redirecting");
        router.replace("/login");
      }
    };
    window.addEventListener("vflate:unauthorized", onUnauthorized);
    return () => window.removeEventListener("vflate:unauthorized", onUnauthorized);
  }, [isLoginPage, router]);

  if (state !== "allowed") {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-[#f8fafb] px-4 text-center">
        <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#ebfbf7] text-[#158d75]">
          <Shield className="h-6 w-6" />
        </span>
        <div className="flex items-center gap-2 text-sm font-bold text-[#14171f]">
          <Loader2 className="h-4 w-4 animate-spin text-[#23c2a2]" />
          <span>جاري التحقق من الجلسة...</span>
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
