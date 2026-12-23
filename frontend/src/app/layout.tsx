import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { SITE_NAME, SITE_URL } from "@/lib/seo";
import "./globals.css";

// Search Console tokens come from the environment. The Google token below is the one already in use, kept as the default.
const google = process.env.GOOGLE_SITE_VERIFICATION ?? "3AoCTeXDwV2ya0zPDuIUBUjM3-fgehTrlhdTRqhGNrU";
const bing = process.env.BING_SITE_VERIFICATION;

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: SITE_NAME,
  description: "Academic Timetable & Room Allocation Management System",
  applicationName: SITE_NAME,
  // Every page is private (not indexed) unless it sets robots itself. The public pages do.
  robots: { index: false, follow: false },
  verification: { google: google || undefined, other: bing ? { "msvalidate.01": bing } : undefined },
  icons: {
    icon: [{ url: "/favicon.ico", sizes: "any" }, { url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }],
    apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180", type: "image/png" }],
  },
  openGraph: { type: "website", siteName: SITE_NAME, locale: "en_IN" },
};

export const viewport: Viewport = { themeColor: "#1e3a8a" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
