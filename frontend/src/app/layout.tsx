import type { Metadata } from "next";
import { AuthGate } from "@/components/auth-gate";
import "./globals.css";

export const metadata: Metadata = {
  title: "OpenMeerkat Control Plane",
  description: "Always on lookout for your apps, servers, and computers",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen antialiased">
        <AuthGate>{children}</AuthGate>
      </body>
    </html>
  );
}
