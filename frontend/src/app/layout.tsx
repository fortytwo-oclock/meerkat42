import type { Metadata, Viewport } from "next";
import { AuthGate } from "@/components/auth-gate";
import { OptionalClerkProvider } from "@/components/clerk-provider-bridge";
import { PwaInstallBanner } from "@/components/pwa-install-banner";
import "./globals.css";

export const metadata: Metadata = {
  title: "OpenMeerkat Control Plane",
  description: "Always on lookout for your apps, servers, and computers",
  manifest: "/manifest.webmanifest",
  robots: { index: false, follow: false },
  appleWebApp: {
    capable: true,
    statusBarStyle: "black-translucent",
    title: "OpenMeerkat",
  },
  icons: {
    icon: [
      { url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { url: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
    apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180", type: "image/png" }],
  },
};

export const viewport: Viewport = {
  themeColor: "#10b981",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen antialiased">
        <OptionalClerkProvider>
          <PwaInstallBanner />
          <AuthGate>{children}</AuthGate>
        </OptionalClerkProvider>
      </body>
    </html>
  );
}
