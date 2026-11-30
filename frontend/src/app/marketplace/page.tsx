import type { Metadata } from "next";
import { buildStaticMarketplaceCatalog } from "@/lib/marketplace-static";
import { MarketplaceClient } from "./marketplace-client";

export const metadata: Metadata = {
  metadataBase: new URL("https://app.openmeerkat.com"),
  title: "Open-Source Plugin Marketplace — OpenMeerkat Monitoring Collectors",
  description:
    "Browse MIT-licensed OpenMeerkat Edge Agent plugins for NVIDIA GPUs, Ollama local LLMs, PostgreSQL, Redis, Nginx, Caddy, WireGuard, UPS units, and homelab servers.",
  robots: { index: true, follow: true },
  alternates: {
    canonical: "https://app.openmeerkat.com/marketplace",
  },
  openGraph: {
    type: "website",
    url: "https://app.openmeerkat.com/marketplace",
    siteName: "OpenMeerkat",
    locale: "en_US",
    title: "Open-Source Plugin Marketplace — OpenMeerkat",
    description:
      "Extend the OpenMeerkat Go Edge Agent with MIT-licensed monitoring plugins for GPUs, databases, AI servers, networking, and homelab apps.",
    images: [
      {
        url: "https://openmeerkat.com/assets/og-openmeerkat.jpg",
        width: 1200,
        height: 630,
        alt: "OpenMeerkat Open-Source Plugin Marketplace",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "Open-Source Plugin Marketplace — OpenMeerkat",
    description:
      "MIT-licensed monitoring collectors for Linux, macOS, and Windows servers, AI GPU rigs, databases, and homelabs.",
    images: ["https://openmeerkat.com/assets/og-openmeerkat.jpg"],
  },
};

export default function MarketplacePage() {
  const catalog = buildStaticMarketplaceCatalog();

  const collectionJsonLd = {
    "@context": "https://schema.org",
    "@type": "CollectionPage",
    name: "OpenMeerkat Open-Source Plugin Marketplace",
    url: "https://app.openmeerkat.com/marketplace",
    description:
      "MIT-licensed community monitoring plugins for the OpenMeerkat Go Edge Agent.",
    mainEntity: {
      "@type": "ItemList",
      numberOfItems: catalog.plugins.length,
      itemListElement: catalog.plugins.map((p, idx) => ({
        "@type": "ListItem",
        position: idx + 1,
        name: p.name,
        description: p.tagline,
        url: p.source_url || "https://github.com/fortytwo-oclock/meerkat42/tree/master/plugins",
      })),
    },
  };

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(collectionJsonLd) }}
      />
      <MarketplaceClient initialCatalog={catalog} />
    </>
  );
}
