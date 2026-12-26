import type { Metadata } from "next";
import { IBM_Plex_Sans_Arabic } from "next/font/google";
import { AuthGate } from "@/components/AuthGate";
import "./globals.css";

const plex = IBM_Plex_Sans_Arabic({
  subsets: ["arabic", "latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-arabic",
  display: "swap",
});

export const metadata: Metadata = {
  title: "المكتبة vFlat — معالجة ملفات PDF وتحويلها لنصوص قابلة للبحث",
  description: "استورد ملفات PDF حتى 1,000 صفحة بنفس أسلوب vFlat وحوّلها إلى نصوص وملفات PDF قابلة للبحث.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ar" dir="rtl" className={plex.variable}>
      <body className="min-h-screen bg-white font-sans text-ink antialiased">
        <AuthGate>{children}</AuthGate>
      </body>
    </html>
  );
}
