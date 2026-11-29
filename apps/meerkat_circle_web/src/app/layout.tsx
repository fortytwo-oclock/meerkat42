import type { Metadata, Viewport } from "next";
import { CircleClerkProvider } from "@/components/clerk-bridge";
import "./globals.css";

export const metadata: Metadata = {
  title: "Meerkat Circle — Friends & Family Location Sharing",
  description:
    "Private Friends & Family location sharing powered by OpenMeerkat. One person pays, everyone else joins free with a 6-character circle code.",
  manifest: "/manifest.webmanifest",
  appleWebApp: {
    capable: true,
    statusBarStyle: "black-translucent",
    title: "Meerkat Circle",
  },
  icons: {
    icon: [{ url: "/icon.svg", type: "image/svg+xml" }],
    apple: [{ url: "/icon.svg" }],
  },
};

export const viewport: Viewport = {
  themeColor: "#10b981",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-[#070b14] text-slate-50 antialiased selection:bg-emerald-500/30">
        <CircleClerkProvider>{children}</CircleClerkProvider>
      </body>
    </html>
  );
}
