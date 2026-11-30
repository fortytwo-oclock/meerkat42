import registryRaw from "@/lib/marketplace-registry.json";
import type { MarketplaceCatalogResponse, MarketplacePlugin } from "@/lib/api";

interface RawConfigField {
  key: string;
  label: string;
  default?: string;
  placeholder?: string;
}

interface RawPlugin {
  slug: string;
  name: string;
  tagline: string;
  description: string;
  category: string;
  author?: string;
  license?: string;
  version?: string;
  platforms?: string[];
  tags?: string[];
  interval_sec?: number;
  collector?: Record<string, unknown>;
  config_fields?: RawConfigField[];
  metrics?: { key: string; label: string; unit?: string }[];
  recommended_alerts?: {
    name: string;
    metric: string;
    operator: string;
    threshold: number;
    duration_sec: number;
    severity: string;
  }[];
  source_url?: string;
}

const PUBLIC_HUB_BASE = "https://app.openmeerkat.com";

export function buildStaticMarketplaceCatalog(): MarketplaceCatalogResponse {
  const rawPlugins = (registryRaw.plugins || []) as RawPlugin[];
  const categories: Record<string, number> = {};

  const plugins: MarketplacePlugin[] = rawPlugins.map((raw) => {
    const cfg: Record<string, string> = {};
    for (const f of raw.config_fields || []) {
      cfg[f.key] = String(f.default ?? "");
    }
    const manifestObj = {
      slug: raw.slug,
      name: raw.name,
      version: raw.version || "1.0.0",
      interval_sec: raw.interval_sec || 30,
      collector: raw.collector || {},
      config: cfg,
    };
    const manifestJson = JSON.stringify(manifestObj, null, 2);
    const scriptUrl = `${PUBLIC_HUB_BASE}/api/v1/marketplace/install-script/${raw.slug}`;
    const cat = raw.category || "servers";
    categories[cat] = (categories[cat] || 0) + 1;

    return {
      slug: raw.slug,
      name: raw.name,
      tagline: raw.tagline,
      description: raw.description,
      category: cat,
      author: raw.author || "OpenMeerkat Community",
      license: raw.license || "MIT",
      version: raw.version || "1.0.0",
      platforms: raw.platforms || ["linux"],
      tags: raw.tags || [],
      interval_sec: raw.interval_sec || 30,
      collector: raw.collector || {},
      config_fields: raw.config_fields || [],
      metrics: raw.metrics || [],
      recommended_alerts: raw.recommended_alerts || [],
      source_url: raw.source_url,
      source: "registry",
      installed: false,
      installed_config: cfg,
      installed_at: null,
      install: {
        linux_macos: `sudo mkdir -p /etc/meerkat-agent/plugins.d && sudo tee /etc/meerkat-agent/plugins.d/${raw.slug}.json > /dev/null <<'EOF'\n${manifestJson}\nEOF\nsudo systemctl restart meerkat-agent || true`,
        windows_powershell: `New-Item -ItemType Directory -Force -Path "$env:ProgramData\\OpenMeerkat\\plugins.d" | Out-Null\n@'\n${manifestJson}\n'@ | Set-Content -Encoding UTF8 "$env:ProgramData\\OpenMeerkat\\plugins.d\\${raw.slug}.json"\nRestart-Service OpenMeerkatAgent -ErrorAction SilentlyContinue`,
        quick_curl: `curl -fsSL ${scriptUrl} | sudo bash`,
        manifest_json: manifestJson,
      },
    };
  });

  return {
    registry_name: registryRaw.registry_name || "OpenMeerkat Open-Source Plugin Registry",
    repository: registryRaw.repository || "https://github.com/fortytwo-oclock/meerkat42",
    license: registryRaw.license || "MIT",
    total: plugins.length,
    installed_count: 0,
    categories,
    plugins,
  };
}
