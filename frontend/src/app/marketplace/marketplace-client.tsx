"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Check,
  Code2,
  Copy,
  Cpu,
  Database,
  ExternalLink,
  Globe,
  Home,
  Package,
  Plus,
  Search,
  Server,
  Shield,
  Terminal,
  Trash2,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Dialog } from "@/components/ui/dialog";
import { api, type MarketplaceCatalogResponse, type MarketplacePlugin } from "@/lib/api";

const CATEGORIES = [
  { id: "all", label: "All Plugins", icon: Package },
  { id: "servers", label: "Servers & Web", icon: Server },
  { id: "ai-gpu", label: "AI & GPU", icon: Cpu },
  { id: "databases", label: "Databases", icon: Database },
  { id: "networking", label: "Networking", icon: Globe },
  { id: "homelab", label: "Homelab & Media", icon: Home },
  { id: "security", label: "Security", icon: Shield },
] as const;

const SAMPLE_CUSTOM_COLLECTOR = JSON.stringify(
  {
    type: "http_json",
    url: "{{url}}/health",
    extract: {
      queue_depth: "queue.depth",
    },
  },
  null,
  2,
);

export function MarketplaceClient({
  initialCatalog,
}: {
  initialCatalog: MarketplaceCatalogResponse;
}) {
  const [catalog, setCatalog] = useState<MarketplaceCatalogResponse | null>(initialCatalog);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [category, setCategory] = useState<string>("all");
  const [search, setSearch] = useState("");
  const [installedOnly, setInstalledOnly] = useState(false);

  const [selected, setSelected] = useState<MarketplacePlugin | null>(null);
  const [draftConfig, setDraftConfig] = useState<Record<string, string>>({});
  const [installTab, setInstallTab] = useState<"linux" | "windows" | "manifest">("linux");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Import custom open-source plugin modal state
  const [customOpen, setCustomOpen] = useState(false);
  const [customSlug, setCustomSlug] = useState("");
  const [customName, setCustomName] = useState("");
  const [customTagline, setCustomTagline] = useState("");
  const [customCategory, setCustomCategory] = useState("servers");
  const [customSourceUrl, setCustomSourceUrl] = useState("");
  const [customCollectorJson, setCustomCollectorJson] = useState(SAMPLE_CUSTOM_COLLECTOR);
  const [customConfigJson, setCustomConfigJson] = useState('{\n  "url": "http://127.0.0.1:8080"\n}');
  const [customErr, setCustomErr] = useState<string | null>(null);

  const load = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const res = await api.marketplacePlugins();
      setCatalog(res);
      setError(null);
    } catch (e) {
      // Unauthenticated public visitors browse the SSR open-source registry cleanly.
      if (!silent) {
        setError(e instanceof Error ? e.message : "Sign in to sync installed plugins.");
      }
    } finally {
      if (!silent) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void load(true);
  }, [load]);

  const filteredPlugins = useMemo(() => {
    const list = catalog?.plugins ?? [];
    const q = search.trim().toLowerCase();
    return list.filter((p) => {
      if (installedOnly && !p.installed) return false;
      if (category !== "all" && p.category !== category) return false;
      if (!q) return true;
      return (
        p.name.toLowerCase().includes(q) ||
        p.slug.toLowerCase().includes(q) ||
        p.tagline.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q) ||
        (p.tags ?? []).some((t) => t.toLowerCase().includes(q))
      );
    });
  }, [catalog, category, search, installedOnly]);

  function openPlugin(plugin: MarketplacePlugin) {
    setSelected(plugin);
    setDraftConfig({ ...(plugin.installed_config || {}) });
    setInstallTab("linux");
    setNotice(null);
  }

  function copyText(key: string, text: string) {
    navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  }

  async function handleInstallOrUpdate() {
    if (!selected) return;
    setBusy(true);
    setNotice(null);
    try {
      const res = await api.installMarketplacePlugin(selected.slug, draftConfig, true);
      setSelected((prev) =>
        prev
          ? {
              ...prev,
              installed: true,
              installed_config: res.config,
              install: res.install,
            }
          : prev,
      );
      setNotice(
        `Saved ${selected.name} to your workspace. Run the 1-line command below on any agent node to start streaming plugin.${selected.slug}.* metrics.`,
      );
      await load();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Failed to install plugin.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUninstall() {
    if (!selected) return;
    setBusy(true);
    setNotice(null);
    try {
      await api.uninstallMarketplacePlugin(selected.slug);
      setSelected((prev) => (prev ? { ...prev, installed: false } : prev));
      setNotice(`Removed ${selected.name} from workspace.`);
      await load();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Failed to uninstall plugin.");
    } finally {
      setBusy(false);
    }
  }

  async function handleImportCustom() {
    setCustomErr(null);
    setBusy(true);
    try {
      const collector = JSON.parse(customCollectorJson);
      const config = customConfigJson.trim() ? JSON.parse(customConfigJson) : {};
      await api.importCustomPlugin({
        slug: customSlug.trim().toLowerCase(),
        name: customName.trim(),
        tagline: customTagline.trim() || "Custom open-source collector plugin",
        category: customCategory,
        source_url: customSourceUrl.trim() || undefined,
        collector,
        config,
      });
      setCustomOpen(false);
      setCustomSlug("");
      setCustomName("");
      setCustomTagline("");
      setCustomSourceUrl("");
      await load();
    } catch (e) {
      setCustomErr(e instanceof Error ? e.message : "Invalid plugin JSON or slug.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-7xl space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-semibold tracking-tight">
              Open-Source Plugin Marketplace
            </h1>
            <Badge variant="secondary">MIT Open Source</Badge>
            {catalog && (
              <Badge variant="outline">
                {catalog.installed_count} installed · {catalog.plugins.length} available
              </Badge>
            )}
          </div>
          <p className="max-w-2xl text-sm text-muted-foreground">
            Extend the OpenMeerkat Edge Agent with community-built collectors for GPUs, databases,
            local AI servers, VPN meshes, UPS units, and homelab apps. Every plugin streams straight
            into Metric Explorer &amp; Alert Rules.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setCustomOpen(true)}>
            <Plus className="mr-1.5 h-4 w-4" />
            Import Custom Plugin
          </Button>
          <a
            href="https://github.com/fortytwo-oclock/meerkat42/tree/main/plugins"
            target="_blank"
            rel="noopener noreferrer"
          >
            <Button size="sm">
              <Code2 className="mr-1.5 h-4 w-4" />
              Submit Plugin on GitHub
              <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
            </Button>
          </a>
        </div>
      </div>

      {/* Filter bar */}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap gap-1.5">
          {CATEGORIES.map((cat) => {
            const Icon = cat.icon;
            const active = category === cat.id;
            const count =
              cat.id === "all"
                ? catalog?.plugins.length ?? 0
                : catalog?.categories?.[cat.id] ?? 0;
            return (
              <button
                key={cat.id}
                type="button"
                onClick={() => setCategory(cat.id)}
                className={`inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "border-primary bg-primary text-primary-foreground"
                    : "border-border bg-card text-muted-foreground hover:text-foreground"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {cat.label}
                <span className="opacity-75">({count})</span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search plugins, metrics, apps…"
              className="pl-8"
            />
          </div>
          <Button
            size="sm"
            variant={installedOnly ? "default" : "outline"}
            onClick={() => setInstalledOnly((v) => !v)}
          >
            Installed Only
          </Button>
        </div>
      </div>

      {error && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
          {error}
        </div>
      )}

      {loading ? (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div key={idx} className="h-48 animate-pulse rounded-lg border bg-muted/20" />
          ))}
        </div>
      ) : filteredPlugins.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            No plugins match your current filter. Try clearing search or import a custom open-source
            collector JSON.
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {filteredPlugins.map((plugin) => (
            <Card
              key={plugin.slug}
              className={`flex flex-col justify-between transition-colors hover:border-primary/60 ${
                plugin.installed ? "border-emerald-500/50 bg-emerald-500/5" : ""
              }`}
            >
              <CardHeader className="space-y-2 pb-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="space-y-0.5">
                    <CardTitle className="text-base">{plugin.name}</CardTitle>
                    <p className="font-mono text-[11px] text-muted-foreground">
                      {plugin.slug} · v{plugin.version} · {plugin.license}
                    </p>
                  </div>
                  {plugin.installed ? (
                    <Badge variant="success">Installed</Badge>
                  ) : (
                    <Badge variant="outline">
                      {String(plugin.collector?.type || "plugin")}
                    </Badge>
                  )}
                </div>
                <p className="text-xs text-muted-foreground">{plugin.tagline}</p>
              </CardHeader>

              <CardContent className="space-y-3 pt-0">
                <div className="flex flex-wrap gap-1">
                  {plugin.platforms.map((plat) => (
                    <span
                      key={plat}
                      className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium uppercase text-muted-foreground"
                    >
                      {plat}
                    </span>
                  ))}
                  {plugin.source === "custom" && (
                    <span className="rounded bg-primary/15 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                      Custom
                    </span>
                  )}
                </div>

                {plugin.metrics.length > 0 && (
                  <div className="space-y-1">
                    <p className="text-[11px] font-medium text-muted-foreground">Emitted Metrics</p>
                    <div className="flex flex-wrap gap-1">
                      {plugin.metrics.slice(0, 3).map((m) => (
                        <code
                          key={m.key}
                          className="rounded border bg-background px-1.5 py-0.5 font-mono text-[10px]"
                        >
                          {m.key.replace(`plugin.${plugin.slug}.`, "")}
                        </code>
                      ))}
                      {plugin.metrics.length > 3 && (
                        <span className="text-[10px] text-muted-foreground">
                          +{plugin.metrics.length - 3} more
                        </span>
                      )}
                    </div>
                  </div>
                )}

                <Button
                  size="sm"
                  variant={plugin.installed ? "outline" : "default"}
                  className="w-full"
                  onClick={() => openPlugin(plugin)}
                >
                  {plugin.installed ? "Configure & Install Command" : "Configure & Install"}
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {/* Plugin Detail / Configure & Install Dialog */}
      <Dialog
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        className="max-h-[90vh] max-w-2xl overflow-y-auto"
      >
        {selected && (
          <div className="space-y-4 text-sm">
            <div className="flex items-start justify-between gap-3 border-b pb-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-lg font-semibold">{selected.name}</h2>
                  <Badge variant="secondary">{selected.license}</Badge>
                  {selected.installed && <Badge variant="success">Installed</Badge>}
                </div>
                <p className="mt-0.5 text-xs text-muted-foreground">{selected.description || selected.tagline}</p>
              </div>
              <button
                type="button"
                onClick={() => setSelected(null)}
                className="rounded px-2 py-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                aria-label="Close"
              >
                ✕
              </button>
            </div>

            {notice && (
              <div className="rounded-md border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs text-emerald-300">
                {notice}
              </div>
            )}

            {selected.config_fields.length > 0 && (
              <div className="space-y-3 rounded-lg border bg-muted/20 p-3">
                <p className="text-xs font-semibold">Plugin Parameters</p>
                <div className="grid gap-3 sm:grid-cols-2">
                  {selected.config_fields.map((field) => (
                    <div key={field.key} className="space-y-1">
                      <label className="text-xs font-medium text-muted-foreground">
                        {field.label}
                      </label>
                      <Input
                        value={draftConfig[field.key] ?? field.default ?? ""}
                        placeholder={field.placeholder || field.default || ""}
                        onChange={(e) =>
                          setDraftConfig((prev) => ({
                            ...prev,
                            [field.key]: e.target.value,
                          }))
                        }
                      />
                    </div>
                  ))}
                </div>
              </div>
            )}

            {selected.metrics.length > 0 && (
              <div className="space-y-2">
                <p className="flex items-center gap-1.5 text-xs font-semibold">
                  <Activity className="h-3.5 w-3.5 text-primary" />
                  Tracked Metrics (auto-discovered in Metric Explorer)
                </p>
                <div className="grid gap-1.5 sm:grid-cols-2">
                  {selected.metrics.map((m) => (
                    <div
                      key={m.key}
                      className="flex items-center justify-between rounded border bg-muted/20 px-2.5 py-1.5 text-xs"
                    >
                      <code className="font-mono text-[11px]">{m.key}</code>
                      <span className="text-muted-foreground">{m.unit || m.label}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-2 rounded-lg border bg-muted/20 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="flex items-center gap-1.5 text-xs font-semibold">
                  <Terminal className="h-3.5 w-3.5 text-emerald-400" />
                  Deploy on Any Agent Node
                </p>
                <div className="flex gap-1 text-xs">
                  {(
                    [
                      ["linux", "Linux / macOS"],
                      ["windows", "Windows PowerShell"],
                      ["manifest", "plugin.json"],
                    ] as const
                  ).map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setInstallTab(id)}
                      className={`rounded px-2 py-0.5 ${
                        installTab === id
                          ? "bg-primary text-primary-foreground"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              {(() => {
                const snippet =
                  installTab === "linux"
                    ? selected.install.linux_macos
                    : installTab === "windows"
                      ? selected.install.windows_powershell
                      : selected.install.manifest_json;
                return (
                  <div className="relative">
                    <pre className="max-h-48 overflow-auto rounded-md border bg-background p-3 font-mono text-[11px] text-foreground">
                      {snippet}
                    </pre>
                    <Button
                      size="sm"
                      variant="outline"
                      className="absolute right-2 top-2 h-7 text-xs"
                      onClick={() => copyText(installTab, snippet)}
                    >
                      {copiedKey === installTab ? (
                        <>
                          <Check className="mr-1 h-3 w-3 text-emerald-400" />
                          Copied
                        </>
                      ) : (
                        <>
                          <Copy className="mr-1 h-3 w-3" />
                          Copy
                        </>
                      )}
                    </Button>
                  </div>
                );
              })()}
              <p className="text-[11px] text-muted-foreground">
                The Edge Agent automatically detects new manifests in{" "}
                <code>/etc/openmeerkat/plugins.d/</code> (Linux/macOS) or{" "}
                <code>%ProgramData%\OpenMeerkat\plugins.d\</code> (Windows) with zero restart required.
              </p>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
              {selected.installed ? (
                <Button
                  size="sm"
                  variant="destructive"
                  disabled={busy}
                  onClick={() => void handleUninstall()}
                >
                  <Trash2 className="mr-1.5 h-3.5 w-3.5" />
                  Uninstall
                </Button>
              ) : (
                <div />
              )}
              <div className="flex gap-2">
                <Button size="sm" variant="outline" onClick={() => setSelected(null)}>
                  Close
                </Button>
                <Button size="sm" disabled={busy} onClick={() => void handleInstallOrUpdate()}>
                  {busy
                    ? "Saving…"
                    : selected.installed
                      ? "Save Configuration"
                      : "Enable in Workspace"}
                </Button>
              </div>
            </div>
          </div>
        )}
      </Dialog>

      {/* Import Custom Open-Source Plugin Dialog */}
      <Dialog
        open={customOpen}
        onClose={() => setCustomOpen(false)}
        className="max-h-[90vh] max-w-xl overflow-y-auto"
      >
        <div className="space-y-4 text-sm">
          <div className="flex items-center justify-between border-b pb-3">
            <h2 className="text-base font-semibold">Import Custom Open-Source Plugin</h2>
            <button
              type="button"
              onClick={() => setCustomOpen(false)}
              className="rounded px-2 py-0.5 text-muted-foreground hover:bg-muted"
            >
              ✕
            </button>
          </div>
          {customErr && (
            <p className="rounded-md border border-destructive/40 bg-destructive/10 p-2.5 text-xs text-destructive">
              {customErr}
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Plugin Slug</label>
              <Input
                placeholder="e.g. minecraft-server"
                value={customSlug}
                onChange={(e) => setCustomSlug(e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Display Name</label>
              <Input
                placeholder="e.g. Minecraft Server"
                value={customName}
                onChange={(e) => setCustomName(e.target.value)}
              />
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Category</label>
              <select
                className="h-10 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                value={customCategory}
                onChange={(e) => setCustomCategory(e.target.value)}
              >
                {CATEGORIES.filter((c) => c.id !== "all").map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">
                GitHub / Source URL (optional)
              </label>
              <Input
                placeholder="https://github.com/..."
                value={customSourceUrl}
                onChange={(e) => setCustomSourceUrl(e.target.value)}
              />
            </div>
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">Short Description</label>
            <Input
              placeholder="What does this plugin monitor?"
              value={customTagline}
              onChange={(e) => setCustomTagline(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">
              Collector Spec JSON (<code>http_json</code>, <code>tcp_tls</code>, or <code>exec</code>)
            </label>
            <textarea
              rows={7}
              value={customCollectorJson}
              onChange={(e) => setCustomCollectorJson(e.target.value)}
              className="w-full rounded-md border border-input bg-background p-2.5 font-mono text-xs"
            />
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">
              Default Config Variables JSON
            </label>
            <textarea
              rows={3}
              value={customConfigJson}
              onChange={(e) => setCustomConfigJson(e.target.value)}
              className="w-full rounded-md border border-input bg-background p-2.5 font-mono text-xs"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button size="sm" variant="outline" onClick={() => setCustomOpen(false)}>
              Cancel
            </Button>
            <Button
              size="sm"
              disabled={busy || !customSlug.trim() || !customName.trim()}
              onClick={() => void handleImportCustom()}
            >
              {busy ? "Importing…" : "Import Plugin"}
            </Button>
          </div>
        </div>
      </Dialog>
    </main>
  );
}
