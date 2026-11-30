"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Check,
  Copy,
  Download,
  ExternalLink,
  FolderOpen,
  Lock,
  Maximize2,
  Monitor,
  RefreshCw,
  ShieldCheck,
  Terminal,
  X,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  api,
  type MeshCentralNode,
  type RemoteAccessInstallCommands,
  type RemoteAccessStatus,
} from "@/lib/api";

interface RemoteAccessPanelProps {
  nodeId: string;
  hostname: string;
  platform?: string | null;
  meshNodeId?: string | null;
  onUpdated?: () => void;
}

export function RemoteAccessPanel({
  nodeId,
  hostname,
  platform,
  meshNodeId,
  onUpdated,
}: RemoteAccessPanelProps) {
  const [status, setStatus] = useState<RemoteAccessStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [installCmds, setInstallCmds] = useState<RemoteAccessInstallCommands | null>(null);
  const [showManual, setShowManual] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);
  const [meshNodes, setMeshNodes] = useState<MeshCentralNode[]>([]);
  const [activeSession, setActiveSession] = useState<{
    url: string;
    popoutUrl?: string;
    mode: "desktop" | "terminal" | "files";
    online?: boolean;
  } | null>(null);

  const loadStatus = useCallback(async () => {
    try {
      const s = await api.remoteAccessStatus();
      setStatus(s);
      if (s.install_commands) {
        setInstallCmds(s.install_commands);
      }
    } catch {
      setStatus(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  const isMobile = platform === "ios" || platform === "android";
  if (isMobile) {
    return null;
  }

  const copyText = (key: string, value: string) => {
    navigator.clipboard.writeText(value);
    setCopied(key);
    setTimeout(() => setCopied(null), 2000);
  };

  const handleBuyAddon = async (interval: "month" | "year") => {
    setBusy(`addon_${interval}`);
    setMessage(null);
    try {
      const res = await api.remoteAccessAddonCheckout(interval);
      if (res.url) {
        window.location.href = res.url;
        return;
      }
      if (res.already_active) {
        await loadStatus();
      }
    } catch (e) {
      setMessage({
        text: e instanceof Error ? e.message : "Could not start Remote Access checkout.",
        error: true,
      });
    } finally {
      setBusy(null);
    }
  };

  const handleInstallRemoteAgent = async () => {
    setBusy("install");
    setMessage(null);
    try {
      const res = await api.remoteAccessInstallAgent(nodeId);
      setInstallCmds(res.install_commands);
      setMessage({
        text: `Queued MeshAgent install on ${hostname} (isolated group ${res.mesh_group_id}). It will appear ready in ~15 seconds — or run the manual snippet below if this agent is offline.`,
        error: false,
      });
      await loadStatus();
      onUpdated?.();
    } catch (e) {
      setMessage({
        text: e instanceof Error ? e.message : "Could not queue MeshAgent installation.",
        error: true,
      });
    } finally {
      setBusy(null);
    }
  };

  const handleProvisionManual = async () => {
    setBusy("provision");
    setMessage(null);
    try {
      const res = await api.remoteAccessProvision();
      setInstallCmds(res.install_commands);
      setShowManual(true);
      await loadStatus();
    } catch (e) {
      setMessage({
        text: e instanceof Error ? e.message : "Could not provision isolated tenant Mesh group.",
        error: true,
      });
    } finally {
      setBusy(null);
    }
  };

  const handleSyncDevices = async () => {
    setBusy("sync");
    setMessage(null);
    try {
      const res = await api.remoteAccessSyncNodes();
      setMeshNodes(res.mesh_nodes);
      if (res.matched_count > 0) {
        setMessage({
          text: `Synced ${res.mesh_nodes.length} MeshCentral device(s) in your workspace and linked ${res.matched_count} device(s).`,
          error: false,
        });
        onUpdated?.();
      } else if (res.mesh_nodes.length > 0) {
        setMessage({
          text: `Found ${res.mesh_nodes.length} MeshCentral device(s) in your isolated workspace. Pick one below to link to ${hostname}.`,
          error: false,
        });
      } else {
        setMessage({
          text: "No MeshAgent devices have checked into your isolated workspace group yet.",
          error: false,
        });
      }
    } catch (e) {
      setMessage({
        text: e instanceof Error ? e.message : "Could not sync MeshCentral devices.",
        error: true,
      });
    } finally {
      setBusy(null);
    }
  };

  const handleLinkMeshNode = async (targetMeshNodeId: string) => {
    setBusy("link");
    setMessage(null);
    try {
      await api.remoteAccessLinkNode(nodeId, targetMeshNodeId);
      setMessage({
        text: `Linked ${hostname} to MeshCentral device (${targetMeshNodeId}).`,
        error: false,
      });
      onUpdated?.();
    } catch (e) {
      setMessage({
        text: e instanceof Error ? e.message : "Could not link MeshCentral device.",
        error: true,
      });
    } finally {
      setBusy(null);
    }
  };

  const handleLaunchSession = async (
    mode: "desktop" | "terminal" | "files",
    popout = false,
  ) => {
    setBusy(`session_${mode}`);
    setMessage(null);
    try {
      const res = await api.remoteAccessStartSession(nodeId, mode);
      if (popout) {
        window.open(res.popout_url || res.url, "_blank", "noopener,noreferrer");
      } else {
        setActiveSession({
          url: res.url,
          popoutUrl: res.popout_url || res.url,
          mode,
          online: res.online,
        });
      }
      onUpdated?.();
    } catch (e) {
      setMessage({
        text: e instanceof Error ? e.message : `Could not open remote ${mode} session.`,
        error: true,
      });
    } finally {
      setBusy(null);
    }
  };

  if (loading || !status) {
    return null;
  }

  return (
    <>
      <Card className="border-emerald-500/25 bg-card">
        <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle className="flex flex-wrap items-center gap-2 text-base">
              <Monitor className="h-4 w-4 text-emerald-400" />
              Remote Control &amp; Web Terminal
              <Badge variant="outline" className="text-[11px]">
                MeshCentral · Tenant Isolated
              </Badge>
              {status.entitled && (
                <Badge variant="secondary" className="text-[11px] text-emerald-400">
                  {status.source === "enterprise"
                    ? "Included in Enterprise"
                    : status.source === "addon"
                      ? "Add-on Active"
                      : "Enabled"}
                </Badge>
              )}
            </CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              Browser-based Remote Desktop (KVM), live Web Terminal, and File Transfer — isolated strictly to your workspace.
            </p>
          </div>
          {status.entitled && status.configured && (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={busy !== null}
                onClick={handleSyncDevices}
              >
                <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${busy === "sync" ? "animate-spin" : ""}`} />
                Sync Mesh
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy !== null}
                onClick={() => {
                  if (installCmds) {
                    setShowManual((v) => !v);
                  } else {
                    void handleProvisionManual();
                  }
                }}
              >
                <Download className="mr-1.5 h-3.5 w-3.5" />
                Manual Install
              </Button>
            </div>
          )}
        </CardHeader>

        <CardContent className="space-y-4">
          {message && (
            <div
              className={`rounded-md border px-3 py-2 text-xs ${
                message.error
                  ? "border-destructive/40 bg-destructive/10 text-destructive"
                  : "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              }`}
            >
              {message.text}
            </div>
          )}

          {!status.entitled ? (
            <div className="flex flex-col justify-between gap-4 rounded-lg border border-dashed border-emerald-500/40 bg-emerald-500/5 p-4 sm:flex-row sm:items-center">
              <div className="space-y-1">
                <p className="flex items-center gap-1.5 text-sm font-semibold">
                  <Lock className="h-4 w-4 text-emerald-400" />
                  Unlock Remote Desktop, Web Terminal &amp; File Transfer
                </p>
                <p className="text-xs text-muted-foreground">
                  Add isolated MeshCentral remote control for <strong>{status.addon.monthly_label}</strong> (or{" "}
                  <strong>{status.addon.yearly_label}</strong>) across your workspace — or upgrade to{" "}
                  <strong>Enterprise</strong> where it&apos;s included free.
                </p>
              </div>
              <div className="flex shrink-0 flex-wrap gap-2">
                <Button
                  size="sm"
                  disabled={busy !== null || !status.addon.stripe_available}
                  onClick={() => void handleBuyAddon("month")}
                >
                  {busy === "addon_month"
                    ? "Opening Checkout…"
                    : `Add Remote Access (${status.addon.monthly_label})`}
                </Button>
                {status.addon.annual_available && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy !== null || !status.addon.stripe_available}
                    onClick={() => void handleBuyAddon("year")}
                  >
                    {busy === "addon_year" ? "Opening…" : `${status.addon.yearly_label} (Save 17%)`}
                  </Button>
                )}
              </div>
            </div>
          ) : !status.configured ? (
            <p className="text-xs text-muted-foreground">
              MeshCentral server URL is not configured on this Hub yet.
            </p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  disabled={busy !== null}
                  onClick={() => void handleLaunchSession("desktop", false)}
                >
                  <Monitor className="mr-1.5 h-4 w-4" />
                  {busy === "session_desktop" ? "Connecting…" : "Remote Desktop"}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy !== null}
                  onClick={() => void handleLaunchSession("terminal", false)}
                >
                  <Terminal className="mr-1.5 h-4 w-4" />
                  {busy === "session_terminal" ? "Connecting…" : "Web Terminal"}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy !== null}
                  onClick={() => void handleLaunchSession("files", false)}
                >
                  <FolderOpen className="mr-1.5 h-4 w-4" />
                  {busy === "session_files" ? "Connecting…" : "Files"}
                </Button>
                {!meshNodeId && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy !== null}
                    onClick={handleInstallRemoteAgent}
                  >
                    <Download className="mr-1.5 h-4 w-4" />
                    {busy === "install" ? "Queuing Install…" : "Install Remote Agent"}
                  </Button>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                {meshNodeId ? (
                  <span>
                    MeshAgent paired:{" "}
                    <code className="rounded bg-muted px-1.5 py-0.5 text-[11px]">{meshNodeId}</code>
                  </span>
                ) : (
                  <span>
                    MeshAgent not yet linked to <strong>{hostname}</strong>. Click{" "}
                    <strong>Install Remote Agent</strong> to deploy automatically over your OpenMeerkat agent, or use{" "}
                    <strong>Manual Install</strong>.
                  </span>
                )}
              </div>

              {meshNodes.length > 0 && !meshNodeId && (
                <div className="space-y-2 rounded-lg border bg-muted/20 p-3">
                  <p className="text-xs font-medium">
                    MeshCentral devices in your isolated workspace — click to link to {hostname}:
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {meshNodes.map((mn) => (
                      <Button
                        key={mn.mesh_node_id}
                        size="sm"
                        variant="outline"
                        disabled={busy !== null}
                        onClick={() => void handleLinkMeshNode(mn.mesh_node_id)}
                      >
                        {mn.name || mn.node_suffix} {mn.online ? "●" : "○"}
                      </Button>
                    ))}
                  </div>
                </div>
              )}

              {showManual && installCmds && (
                <div className="space-y-3 rounded-lg border bg-muted/30 p-3 text-xs">
                  <p className="font-medium text-foreground">
                    Tenant-Scoped MeshAgent Install Commands (Server: {installCmds.server_url})
                  </p>
                  {(
                    [
                      ["linux", "Linux (Ubuntu / Debian / RHEL / ARM64)", installCmds.linux_sh],
                      ["windows", "Windows (PowerShell as Administrator)", installCmds.windows_ps1],
                      ["macos", "macOS (Terminal)", installCmds.macos_sh],
                    ] as const
                  ).map(([key, label, cmd]) => (
                    <div key={key} className="space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-medium text-muted-foreground">{label}</span>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="h-6 px-2 text-[11px]"
                          onClick={() => copyText(key, cmd)}
                        >
                          {copied === key ? (
                            <>
                              <Check className="mr-1 h-3 w-3 text-emerald-400" /> Copied
                            </>
                          ) : (
                            <>
                              <Copy className="mr-1 h-3 w-3" /> Copy
                            </>
                          )}
                        </Button>
                      </div>
                      <pre className="overflow-x-auto rounded bg-background p-2 font-mono text-[11px]">
                        {cmd}
                      </pre>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      {/* Embedded Full-Screen Remote Desktop / Terminal / Files Modal */}
      {activeSession && (
        <div className="fixed inset-0 z-50 flex flex-col bg-black/90 backdrop-blur-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-950 px-4 py-2.5 text-slate-100">
            <div className="flex flex-wrap items-center gap-2 text-sm font-semibold">
              {activeSession.mode === "desktop" ? (
                <Monitor className="h-4 w-4 text-emerald-400" />
              ) : activeSession.mode === "terminal" ? (
                <Terminal className="h-4 w-4 text-emerald-400" />
              ) : (
                <FolderOpen className="h-4 w-4 text-emerald-400" />
              )}
              <span>
                {hostname} —{" "}
                {activeSession.mode === "desktop"
                  ? "Remote Desktop"
                  : activeSession.mode === "terminal"
                    ? "Web Terminal"
                    : "File Transfer"}
              </span>
              <Badge variant="outline" className="text-[11px] text-emerald-300">
                Tenant Isolated
              </Badge>
              {activeSession.online === false && (
                <Badge variant="destructive" className="text-[11px]">
                  MeshAgent Offline
                </Badge>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={busy !== null}
                onClick={() => void handleLaunchSession(activeSession.mode, false)}
                title="Mint a fresh SSO session"
              >
                <RefreshCw
                  className={`mr-1.5 h-3.5 w-3.5 ${busy === `session_${activeSession.mode}` ? "animate-spin" : ""}`}
                />
                Refresh
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy !== null}
                onClick={() => void handleLaunchSession(activeSession.mode, true)}
              >
                <Maximize2 className="mr-1.5 h-3.5 w-3.5" />
                Pop Out
                <ExternalLink className="ml-1 h-3 w-3" />
              </Button>
              <Button
                size="sm"
                variant="destructive"
                onClick={() => setActiveSession(null)}
              >
                <X className="mr-1 h-4 w-4" />
                Close Session
              </Button>
            </div>
          </div>
          <iframe
            key={activeSession.url}
            src={activeSession.url}
            title={`Remote ${activeSession.mode} — ${hostname}`}
            className="h-full w-full flex-1 border-0 bg-black"
            allow="clipboard-read; clipboard-write; fullscreen; microphone; camera"
          />
        </div>
      )}
    </>
  );
}
