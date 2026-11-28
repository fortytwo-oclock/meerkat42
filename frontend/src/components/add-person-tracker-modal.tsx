"use client";

import { useEffect, useState } from "react";
import { Check, Copy, Download, Smartphone, UserPlus } from "lucide-react";
import { Dialog } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, type Group, type PersonTrackerSetupResult } from "@/lib/api";

function suggestInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return (parts[0][0] + parts[1][0]).toUpperCase();
  }
  return name.replace(/[^A-Za-z0-9]/g, "").slice(0, 2).toUpperCase();
}

export function AddPersonTrackerModal({
  open,
  groups,
  onClose,
  onCreated,
}: {
  open: boolean;
  groups: Group[];
  onClose: () => void;
  onCreated: () => void;
}) {
  const [name, setName] = useState("");
  const [circle, setCircle] = useState("family");
  const [newCircle, setNewCircle] = useState("");
  const [trackerId, setTrackerId] = useState("");
  const [platform, setPlatform] = useState<"ios" | "android">("ios");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PersonTrackerSetupResult | null>(null);
  const [copiedField, setCopiedField] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setName("");
    const hasFamily = groups.some((g) => g.slug === "family");
    setCircle(hasFamily ? "family" : "__new__");
    setNewCircle(hasFamily ? "" : "Family");
    setTrackerId("");
    setPlatform("ios");
    setError(null);
    setResult(null);
    setCopiedField(null);
  }, [open, groups]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError("Enter a person or device name (e.g., Sarah's iPhone).");
      return;
    }
    const targetCircle = circle === "__new__" ? newCircle.trim() || "Family" : circle;
    setBusy(true);
    setError(null);
    try {
      const res = await api.setupPersonTracker({
        name: trimmedName,
        circle: targetCircle,
        create_circle: true,
        tracker_id: (trackerId.trim() || suggestInitials(trimmedName)).slice(0, 2),
        platform,
      });
      setResult(res);
      onCreated();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not create person tracker.");
    } finally {
      setBusy(false);
    }
  };

  const downloadOtrc = () => {
    if (!result) return;
    const blob = new Blob([JSON.stringify(result.otrc_config, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = result.otrc_filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const copyValue = async (key: string, val: string) => {
    try {
      await navigator.clipboard.writeText(val);
      setCopiedField(key);
      setTimeout(() => setCopiedField((prev) => (prev === key ? null : prev)), 2000);
    } catch {
      // Clipboard blocked
    }
  };

  return (
    <Dialog open={open} onClose={onClose} className="max-w-lg max-h-[90vh] overflow-y-auto">
      <div className="space-y-4 text-sm">
        <div className="flex items-center justify-between gap-2 border-b pb-3">
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <UserPlus className="h-4 w-4 text-emerald-400" />
            Add iPhone / Person (24/7 Background GPS)
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded px-2 py-0.5 text-sm text-muted-foreground hover:bg-muted hover:text-foreground"
            aria-label="Close"
          >
            ✕
          </button>
        </div>

        {!result ? (
          <form onSubmit={handleCreate} className="space-y-4">
            <p className="text-xs text-muted-foreground">
              Uses the free, open-source <strong>OwnTracks</strong> app from the Apple App Store (or Google Play)
              for 24/7 Life360-style background GPS, battery %, speed, and Arrival/Departure Place alerts — with{" "}
              <strong>1-tap `.otrc` iPhone setup</strong> and zero Apple Developer fee.
            </p>

            <div className="space-y-1.5">
              <label className="text-xs font-medium">Person / Phone Name</label>
              <Input
                value={name}
                onChange={(e) => {
                  const next = e.target.value;
                  setName(next);
                  if (!trackerId) {
                    // Leave empty so placeholder updates dynamically
                  }
                }}
                placeholder="e.g. Sarah's iPhone, Kyle iPhone, Mom"
                required
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label className="text-xs font-medium">Circle / Group</label>
                <select
                  value={circle}
                  onChange={(e) => setCircle(e.target.value)}
                  className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                >
                  {groups.map((g) => (
                    <option key={g.slug} value={g.slug}>
                      {g.name} ({g.slug})
                    </option>
                  ))}
                  <option value="__new__">+ Create new circle…</option>
                </select>
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-medium">Map Avatar Initials (2 chars)</label>
                <Input
                  value={trackerId}
                  onChange={(e) => setTrackerId(e.target.value.toUpperCase().slice(0, 2))}
                  placeholder={suggestInitials(name) || "KJ"}
                  maxLength={2}
                />
              </div>
            </div>

            {circle === "__new__" && (
              <div className="space-y-1.5">
                <label className="text-xs font-medium">New Circle Name</label>
                <Input
                  value={newCircle}
                  onChange={(e) => setNewCircle(e.target.value)}
                  placeholder="Family, Field Team, Kids…"
                />
              </div>
            )}

            <div className="space-y-1.5">
              <label className="text-xs font-medium">Device Platform</label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setPlatform("ios")}
                  className={`flex items-center justify-center gap-2 rounded-md border px-3 py-2 text-xs font-medium ${
                    platform === "ios"
                      ? "border-emerald-500 bg-emerald-500/15 text-emerald-300"
                      : "text-muted-foreground hover:bg-muted"
                  }`}
                >
                  <Smartphone className="h-3.5 w-3.5" />
                  iPhone / iPad (iOS)
                </button>
                <button
                  type="button"
                  onClick={() => setPlatform("android")}
                  className={`flex items-center justify-center gap-2 rounded-md border px-3 py-2 text-xs font-medium ${
                    platform === "android"
                      ? "border-emerald-500 bg-emerald-500/15 text-emerald-300"
                      : "text-muted-foreground hover:bg-muted"
                  }`}
                >
                  <Smartphone className="h-3.5 w-3.5" />
                  Android (OwnTracks)
                </button>
              </div>
            </div>

            {error && (
              <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
                {error}
              </p>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" disabled={busy}>
                {busy ? "Creating tracker…" : "Create Tracker & .otrc File"}
              </Button>
            </div>
          </form>
        ) : (
          <div className="space-y-4">
            <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs">
              <div className="font-semibold text-emerald-300">
                {result.hostname} is ready in Circle &ldquo;{result.circle}&rdquo; (Avatar: {result.tracker_id})
              </div>
              <p className="mt-1 text-muted-foreground">
                Download the 1-tap config file below and open it on the{" "}
                {result.platform === "ios" ? "iPhone" : "phone"} in OwnTracks.
              </p>
            </div>

            <Button className="w-full" onClick={downloadOtrc}>
              <Download className="mr-2 h-4 w-4" />
              Download 1-Tap OwnTracks Config ({result.otrc_filename})
            </Button>

            <ol className="list-decimal space-y-1.5 pl-5 text-xs text-muted-foreground">
              <li>
                Install the free <strong>OwnTracks</strong> app from the{" "}
                {result.platform === "ios" ? "Apple App Store" : "Google Play Store"}.
              </li>
              <li>
                Send <code>{result.otrc_filename}</code> to the phone (AirDrop, iMessage, or Email), tap it, and
                choose <strong>Open in OwnTracks</strong> → <strong>Import</strong>.
              </li>
              <li>
                In {result.platform === "ios" ? "iOS Settings → OwnTracks → Location" : "Android Location Settings"},
                select <strong>Always</strong> so it tracks 24/7 in the background and fires Home/Work Place alerts.
              </li>
            </ol>

            <details className="rounded-lg border bg-muted/20 p-3 text-xs">
              <summary className="cursor-pointer font-medium">
                Manual OwnTracks Setup (Copy HTTP URL)
              </summary>
              <div className="mt-3 space-y-2">
                <div>
                  <div className="mb-1 text-[11px] text-muted-foreground">
                    OwnTracks → Settings → Connection → Mode: <strong>HTTP</strong> → URL:
                  </div>
                  <div className="flex gap-1.5">
                    <Input readOnly value={result.owntracks_url} className="h-8 font-mono text-[11px]" />
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => void copyValue("url", result.owntracks_url)}
                    >
                      {copiedField === "url" ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                    </Button>
                  </div>
                </div>
                <p className="text-[11px] text-muted-foreground">
                  Auth toggle: <strong>Off</strong> (the scoped token is embedded securely in the URL above), Tracker
                  ID: <code>{result.tracker_id}</code>, Device ID: <code>{result.node_id}</code>.
                </p>
              </div>
            </details>

            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setResult(null)}>
                Add Another Person
              </Button>
              <Button onClick={onClose}>Done</Button>
            </div>
          </div>
        )}
      </div>
    </Dialog>
  );
}
