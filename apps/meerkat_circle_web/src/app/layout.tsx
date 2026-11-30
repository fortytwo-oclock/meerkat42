import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL("https://meerkatcircle.app"),
  title: "Meerkat Circle — Private Friends & Family Location Sharing",
  description:
    "Private Friends & Family location sharing powered by OpenMeerkat. One person pays, everyone else joins free with a 6-character circle code. Zero ads.",
  alternates: {
    canonical: "/",
  },
  openGraph: {
    type: "website",
    url: "https://meerkatcircle.app/",
    siteName: "Meerkat Circle",
    locale: "en_US",
    title: "Meerkat Circle — Private Friends & Family Location Sharing",
    description:
      "See where family and close friends are on clean day & night maps with arrival alerts and daily trails. One person pays; everyone else joins free.",
    images: [
      {
        url: "https://meerkatcircle.app/og-circle.jpg",
        width: 1200,
        height: 630,
        alt: "Meerkat Circle — Private Friends & Family Location Sharing",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "Meerkat Circle — Private Friends & Family Location Sharing",
    description:
      "Ad-free private Friends & Family location sharing for iOS, Android, and Web. One person pays; everyone else joins free.",
    images: ["https://meerkatcircle.app/og-circle.jpg"],
  },
  manifest: "/manifest.webmanifest",
  appleWebApp: {
    capable: true,
    statusBarStyle: "black-translucent",
    title: "Meerkat Circle",
  },
  icons: {
    icon: [
      { url: "/favicon.ico", sizes: "any" },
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

const CIRCLE_ORG_JSONLD = {
  "@context": "https://schema.org",
  "@type": "Organization",
  name: "42 O'Clock Studios (Frequency 42 LLC)",
  alternateName: "Meerkat Circle",
  url: "https://meerkatcircle.app/",
  sameAs: [
    "https://openmeerkat.com/",
    "https://meerkat42.com/",
    "https://github.com/fortytwo-oclock/meerkat42",
  ],
};

const CIRCLE_APP_JSONLD = {
  "@context": "https://schema.org",
  "@type": "MobileApplication",
  name: "Meerkat Circle",
  applicationCategory: "LifestyleApplication",
  operatingSystem: "iOS, Android, Web",
  url: "https://meerkatcircle.app/",
  description:
    "Private, ad-free Friends & Family location sharing with arrival alerts, place geofences, and family safety check-ins.",
  offers: {
    "@type": "Offer",
    price: "0",
    priceCurrency: "USD",
  },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <head>
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(CIRCLE_ORG_JSONLD) }}
        />
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(CIRCLE_APP_JSONLD) }}
        />
      </head>
      <body className="min-h-screen bg-[#070b14] text-slate-50 antialiased selection:bg-emerald-500/30">
        {children}
      </body>
    </html>
  );
}
