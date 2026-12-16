import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { Nav } from "@/components/Nav";
import { AuthProvider } from "@/lib/auth";

import "./globals.css";

export const metadata: Metadata = {
  title: "Table27 — Get your table for '27",
  description: "Book New Year's Eve tables at Dubai's best (fictional) venues.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#0b0b12" };

// Every page is rendered per request so it can carry the CSP nonce.
export const dynamic = "force-dynamic";

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <AuthProvider>
          <Nav />
          <main className="mx-auto w-full max-w-5xl px-4 pb-16 pt-6 sm:px-6">{children}</main>
        </AuthProvider>
      </body>
    </html>
  );
}
