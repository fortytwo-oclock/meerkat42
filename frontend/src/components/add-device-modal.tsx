"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, Copy, Download, Laptop, Monitor, RefreshCw, Server, Smartphone } from "lucide-react";
import { Dialog } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, wsUrl, type Group, type RemoteAccessStatus } from "@/lib/api";

type TabKey = "linux" | "macos" | "windows" | "mobile";

const RELEASE_BASE = "https://github.com/fortytwo-oclock/meerkat42/releases/latest/download";
const RELEASES_PAGE = "https://github.com/fortytwo-oclock/meerkat42/releases";

const DOWNLOADS_BY_TAB: Record<TabKey, { label: string; href: string; primary?: boolean }[]> = {
  linux: [
    { label: "Linux x86-64 (amd64)", href: `${RELEASE_BASE}/meerkat-agent-linux-amd64`, primary: true },
    { label: "Linux ARM64 (Pi / Graviton)", href: `${RELEASE_BASE}/meerkat-agent-linux-arm64` },
    { label: "Linux ARMv7", href: `${RELEASE_BASE}/meerkat-agent-linux-armv7` },
    { label: "SHA256SUMS", href: `${RELEASE_BASE}/SHA256SUMS` },
  ],
  macos: [
    { label: "macOS Apple Silicon (arm64)", href: `${RELEASE_BASE}/meerkat-agent-darwin-arm64`, primary: true },
    { label: "macOS Intel (amd64)", href: `${RELEASE_BASE}/meerkat-agent-darwin-amd64` },
    { label: "All Releases & Mac App", href: RELEASES_PAGE },
  ],
  windows: [
    { label: "Windows x64 MSI (Intune/GPO)", href: `${RELEASE_BASE}/OpenMeerkat-Agent-x64.msi`, primary: true },
    { label: "Windows ARM64 MSI", href: `${RELEASE_BASE}/OpenMeerkat-Agent-arm64.msi` },
    { label: "Windows x64 (.exe)", href: `${RELEASE_BASE}/meerkat-agent-windows-amd64.exe` },
    { label: "All Releases", href: RELEASES_PAGE },
  ],
  mobile: [
    { label: "Apps & Store Rollout", href: "https://openmeerkat.com/#apps", primary: true },
    { label: "GitHub Releases (APK / Beta)", href: RELEASES_PAGE },
  ],
};

export function AddDeviceModal({
  open,
  onClose,
  groups,
}: {
  open: boolean;
  onClose: () => void;
  groups: Group[];
}) {
  const [tab, setTab] = useState<TabKey>("linux");
  const [linuxClass, setLinuxClass] = useState<"server" | "workstation">("server");
  const [winMode, setWinMode] = useState<"msi" | "powershell">("msi");
  const [groupSlug, setGroupSlug] = useState(groups[0]?.slug ?? "default");
  const [expiresDays, setExpiresDays] = useState<number>(7);
  const [token, setToken] = useState("");
  const [minting, setMinting] = useState(false);
  const [mintErr, setMintErr] = useState<string | null>(null);
  const [autoMintedFor, setAutoMintedFor] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  // Optional bundled MeshCentral Remote Agent (tenant-isolated)
  const [remoteStatus, setRemoteStatus] = useState<RemoteAccessStatus | null>(null);
  const [bundleMesh, setBundleMesh] = useState(false);
  const [provisioningMesh, setProvisioningMesh] = useState(false);

  const streamUrl =
    typeof window !== "undefined"
      ? wsUrl("/api/v1/agent/stream")
      : "wss://app.openmeerkat.com/api/v1/agent/stream";
  const httpHubUrl = streamUrl
    .replace(/^wss:\/\//, "https://")
    .replace(/^ws:\/\//, "http://")
    .replace(/\/api\/v1\/agent\/stream$/, "");
  const effectiveToken = token.trim() || "<YOUR_ENROLLMENT_TOKEN>";
  const effectiveGroup = groupSlug || "default";

  const meshHex = remoteStatus?.install_commands?.mesh_id_hex || "";
  const meshServerUrl = remoteStatus?.install_commands?.server_url || remoteStatus?.server_url || "https://remote.openmeerkat.com";
  const canBundleMesh = Boolean(remoteStatus?.configured && remoteStatus?.entitled);
  const includeMeshInCmd = Boolean(canBundleMesh && bundleMesh && meshHex);

  const mintToken = useCallback(
    async (targetGroup: string, days: number, platformTab: TabKey) => {
      setMinting(true);
      setMintErr(null);
      try {
        const suffix = Math.random().toString(36).slice(2, 6);
        const created = await api.createAgentToken({
          name: `${platformTab}-${new Date().toISOString().slice(0, 10)}-${suffix}`,
          group_slug: targetGroup,
          expires_in_days: days > 0 ? days : null,
        });
        setToken(created.token);
        setAutoMintedFor(`${targetGroup}:${days}`);
      } catch (e: unknown) {
        setMintErr(
          e instanceof Error
            ? e.message
            : "Unable to auto-mint enrollment token (owner role required).",
        );
      } finally {
        setMinting(false);
      }
    },
    [],
  );

  // Check remote access status when opened so MeshAgent can be bundled automatically when provisioned.
  useEffect(() => {
    if (!open) return;
    api
      .remoteAccessStatus()
      .then((st) => {
        setRemoteStatus(st);
        if (st.configured && st.entitled && st.install_commands?.mesh_id_hex) {
          setBundleMesh(true);
        }
      })
      .catch(() => {
        setRemoteStatus(null);
      });
  }, [open]);

  // Automatically mint a fresh randomized group-scoped enrollment token when opened.
  useEffect(() => {
    if (!open) {
      setToken("");
      setAutoMintedFor(null);
      setMintErr(null);
      return;
    }
    const key = `${effectiveGroup}:${expiresDays}`;
    if (autoMintedFor !== key && !minting) {
      void mintToken(effectiveGroup, expiresDays, tab);
    }
  }, [open, effectiveGroup, expiresDays, autoMintedFor, minting, mintToken, tab]);

  async function handleToggleBundleMesh(checked: boolean) {
    setBundleMesh(checked);
    if (checked && canBundleMesh && !meshHex && !provisioningMesh) {
      setProvisioningMesh(true);
      try {
        await api.remoteAccessProvision();
        const refreshed = await api.remoteAccessStatus();
        setRemoteStatus(refreshed);
      } catch {
        setBundleMesh(false);
      } finally {
        setProvisioningMesh(false);
      }
    }
  }

  function commandForTab(): string {
    if (tab === "linux") {
      const lines = [
        `# 1. Install the Linux client (auto-detects amd64 / arm64 / armv7):`,
        `curl -fsSL https://meerkatnode.com/agent.sh | sudo bash`,
        ``,
        `# 2. Enroll & install as a systemd service${includeMeshInCmd ? " (+ bundled MeshAgent)" : ""}:`,
        `export HUB_URL="${streamUrl}"`,
        `export AUTH_TOKEN="${effectiveToken}"`,
        `export CLIENT_GROUP="${effectiveGroup}"`,
        `export DEVICE_CLASS="${linuxClass}"`,
      ];
      if (includeMeshInCmd) {
        lines.push(`export MESH_SERVER_URL="${meshServerUrl}"`);
        lines.push(`export MESH_ID_HEX="${meshHex}"`);
      }
      lines.push(`sudo -E /usr/local/bin/meerkat-agent service install`);
      return lines.join("\n");
    }
    if (tab === "macos") {
      const lines = [
        `# After downloading the macOS binary above:`,
        `chmod +x ./meerkat-agent-darwin-arm64`,
        `export HUB_URL="${streamUrl}"`,
        `export AUTH_TOKEN="${effectiveToken}"`,
        `export CLIENT_GROUP="${effectiveGroup}"`,
        `export DEVICE_CLASS="workstation"`,
      ];
      if (includeMeshInCmd) {
        lines.push(`export MESH_SERVER_URL="${meshServerUrl}"`);
        lines.push(`export MESH_ID_HEX="${meshHex}"`);
      }
      lines.push(`sudo -E ./meerkat-agent-darwin-arm64 service install`);
      return lines.join("\n");
    }
    if (tab === "windows") {
      if (winMode === "msi") {
        const lines = [
          `# Silent Enterprise MSI Install (Intune, AD GPO, SCCM, or Admin PowerShell)${includeMeshInCmd ? " + Bundled MeshAgent" : ""}:`,
          `msiexec /i OpenMeerkat-Agent-x64.msi /qn \``,
          `  HUB_URL="${httpHubUrl}" \``,
          `  ENROLL_TOKEN="${effectiveToken}" \``,
          `  CLIENT_GROUP="${effectiveGroup}"${includeMeshInCmd ? " `" : ""}`,
        ];
        if (includeMeshInCmd) {
          lines.push(`  MESH_SERVER_URL="${meshServerUrl}" \``);
          lines.push(`  MESH_ID_HEX="${meshHex}"`);
        }
        return lines.join("\n");
      }
      const lines = [
        `# Windows 10/11 or Windows Server (PowerShell as Administrator)${includeMeshInCmd ? " + Bundled MeshAgent" : ""}:`,
        `$RegPath = 'HKLM:\\SOFTWARE\\OpenMeerkat\\Agent'`,
        `New-Item -Path $RegPath -Force | Out-Null`,
        `Set-ItemProperty -Path $RegPath -Name 'HubURL' -Value '${streamUrl}'`,
        `Set-ItemProperty -Path $RegPath -Name 'AuthToken' -Value '${effectiveToken}'`,
        `Set-ItemProperty -Path $RegPath -Name 'ClientGroup' -Value '${effectiveGroup}'`,
      ];
      if (includeMeshInCmd) {
        lines.push(`Set-ItemProperty -Path $RegPath -Name 'MeshServerURL' -Value '${meshServerUrl}'`);
        lines.push(`Set-ItemProperty -Path $RegPath -Name 'MeshIDHex' -Value '${meshHex}'`);
      }
      lines.push(
        `New-Item -ItemType Directory -Force -Path 'C:\\Program Files\\OpenMeerkat' | Out-Null`,
        `Copy-Item .\\meerkat-agent-windows-amd64.exe 'C:\\Program Files\\OpenMeerkat\\meerkat-agent.exe' -Force`,
        `New-Service -Name 'OpenMeerkatAgent' -BinaryPathName '"C:\\Program Files\\OpenMeerkat\\meerkat-agent.exe"' -DisplayName 'OpenMeerkat Edge Agent' -StartupType Automatic`,
        `Start-Service -Name 'OpenMeerkatAgent'`,
      );
      return lines.join("\n");
    }
    const pairUri = `meerkat42://enroll?hub=${encodeURIComponent(streamUrl)}&token=${encodeURIComponent(effectiveToken)}&group=${encodeURIComponent(effectiveGroup)}`;
    return [
      `# OpenMeerkat Mobile / Store App Pairing URI (iOS, Android, Mac, Windows):`,
      pairUri,
    ].join("\n");
  }

  async function copyCommand() {
    try {
      await navigator.clipboard.writeText(commandForTab());
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* ignore clipboard error */
    }
  }

  const tabs: { key: TabKey; label: string; icon: typeof Server }[] = [
    { key: "linux", label: "Linux (Server / Desktop)", icon: Server },
    { key: "macos", label: "macOS", icon: Laptop },
    { key: "windows", label: "Windows (MSI / PC)", icon: Monitor },
    { key: "mobile", label: "Mobile / Store App", icon: Smartphone },
  ];

  const downloads = DOWNLOADS_BY_TAB[tab];

  return (
    <Dialog open={open} onClose={onClose}>
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold">Add Device</h2>
            <p className="text-xs text-muted-foreground">
              Download the OpenMeerkat client and connect a server, computer, or mobile device.
              A fresh randomized enrollment token is generated automatically for each device.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {tabs.map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium ${
                tab === key ? "bg-primary text-primary-foreground" : "hover:bg-muted"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        <div className="space-y-1.5 rounded-md border bg-muted/30 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-medium">
              <Download className="h-3.5 w-3.5" />
              Download client
            </span>
            {tab === "linux" && (
              <div className="inline-flex rounded-md border bg-background p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setLinuxClass("server")}
                  className={`rounded px-2 py-0.5 font-medium ${
                    linuxClass === "server" ? "bg-primary text-primary-foreground" : "text-muted-foreground"
                  }`}
                >
                  Server
                </button>
                <button
                  type="button"
                  onClick={() => setLinuxClass("workstation")}
                  className={`rounded px-2 py-0.5 font-medium ${
                    linuxClass === "workstation" ? "bg-primary text-primary-foreground" : "text-muted-foreground"
                  }`}
                >
                  Desktop
                </button>
              </div>
            )}
            {tab === "windows" && (
              <div className="inline-flex rounded-md border bg-background p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setWinMode("msi")}
                  className={`rounded px-2 py-0.5 font-medium ${
                    winMode === "msi" ? "bg-primary text-primary-foreground" : "text-muted-foreground"
                  }`}
                >
                  Enterprise MSI
                </button>
                <button
                  type="button"
                  onClick={() => setWinMode("powershell")}
                  className={`rounded px-2 py-0.5 font-medium ${
                    winMode === "powershell" ? "bg-primary text-primary-foreground" : "text-muted-foreground"
                  }`}
                >
                  PowerShell (.exe)
                </button>
              </div>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {downloads.map((item) => (
              <a
                key={item.label}
                href={item.href}
                target="_blank"
                rel="noopener noreferrer"
                className={`inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
                  item.primary
                    ? "border-primary bg-primary text-primary-foreground hover:opacity-90"
                    : "border-input bg-background hover:bg-muted"
                }`}
              >
                <Download className="h-3 w-3" />
                {item.label}
              </a>
            ))}
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          <div className="space-y-1">
            <label className="text-xs font-medium">Room / Client group</label>
            <select
              value={effectiveGroup}
              onChange={(e) => setGroupSlug(e.target.value)}
              className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
            >
              {groups.length === 0 ? (
                <option value="default">default</option>
              ) : (
                groups.map((g) => (
                  <option key={g.slug} value={g.slug}>
                    {g.name} ({g.slug})
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium">Token lifetime</label>
            <select
              value={expiresDays}
              onChange={(e) => setExpiresDays(Number(e.target.value))}
              className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
            >
              <option value={7}>7 days (recommended)</option>
              <option value={30}>30 days</option>
              <option value={365}>1 year</option>
              <option value={0}>No expiry</option>
            </select>
          </div>

          <div className="space-y-1">
            <label className="text-xs font-medium">Randomized token</label>
            <div className="flex gap-1.5">
              <Input
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder={minting ? "Generating fresh token…" : "cpa_…"}
                className="h-9 font-mono text-xs"
              />
              <Button
                size="sm"
                variant="outline"
                title="Mint a new randomized enrollment token"
                onClick={() => void mintToken(effectiveGroup, expiresDays, tab)}
                disabled={minting}
              >
                <RefreshCw className={`h-3.5 w-3.5 ${minting ? "animate-spin" : ""}`} />
              </Button>
            </div>
            {mintErr && <p className="text-[11px] text-destructive">{mintErr}</p>}
          </div>
        </div>

        {canBundleMesh && tab !== "mobile" && (
          <label className="flex items-center justify-between gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/5 px-3 py-2 text-xs">
            <span className="inline-flex items-center gap-2">
              <input
                type="checkbox"
                checked={bundleMesh}
                disabled={provisioningMesh}
                onChange={(e) => void handleToggleBundleMesh(e.target.checked)}
              />
              <span>
                <strong>Bundle MeshCentral Remote Agent</strong> (auto-installs tenant-isolated Remote Desktop,
                Terminal &amp; File Transfer)
              </span>
            </span>
            {provisioningMesh && <span className="text-[11px] text-muted-foreground">Provisioning…</span>}
          </label>
        )}

        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium">
              Setup command {token ? "· token pre-filled" : ""}
              {includeMeshInCmd ? " · MeshAgent bundled" : ""}
            </span>
            <Button size="sm" variant="outline" onClick={copyCommand}>
              {copied ? <Check className="mr-1 h-3.5 w-3.5" /> : <Copy className="mr-1 h-3.5 w-3.5" />}
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
          <pre className="overflow-x-auto rounded-md border bg-muted/50 p-3 text-xs leading-relaxed">
            {commandForTab()}
          </pre>
        </div>

        <div className="flex justify-end">
          <Button variant="outline" onClick={onClose}>
            Done
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
