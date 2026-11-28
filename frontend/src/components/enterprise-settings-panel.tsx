"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Bell,
  Check,
  Copy,
  Download,
  Globe,
  MapPin,
  Palette,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { api, type Branding } from "@/lib/api";

type SsoState = Awaited<ReturnType<typeof api.ssoConfig>>;
type CustomIngestState = Awaited<ReturnType<typeof api.customIngest>>;

export function EnterpriseSettingsPanel() {
  const [pushDevices, setPushDevices] = useState<
    {
      id: string;
      platform: string;
      device_name: string;
      principal: string;
      enabled: boolean;
      last_seen_at: string;
    }[]
  >([]);
  const [geofences, setGeofences] = useState<
    {
      id: string;
      name: string;
      lat: number;
      lon: number;
      radius_m: number;
      alert_on_exit: boolean;
      alert_on_enter: boolean;
      severity: string;
    }[]
  >([]);
  const [geofenceLicensed, setGeofenceLicensed] = useState(true);

  // Branding state
  const [branding, setBranding] = useState<Branding | null>(null);
  const [brandName, setBrandName] = useState("");
  const [brandLogo, setBrandLogo] = useState("");
  const [brandColor, setBrandColor] = useState("#10b981");

  // OIDC SSO state
  const [sso, setSso] = useState<SsoState | null>(null);
  const [ssoEnabled, setSsoEnabled] = useState(true);
  const [ssoProvider, setSsoProvider] = useState("Enterprise SSO");
  const [ssoIssuer, setSsoIssuer] = useState("");
  const [ssoClientId, setSsoClientId] = useState("");
  const [ssoClientSecret, setSsoClientSecret] = useState("");
  const [ssoRedirectUri, setSsoRedirectUri] = useState("");
  const [ssoScopes, setSsoScopes] = useState("openid email profile");
  const [ssoDomain, setSsoDomain] = useState("");

  // Custom Ingest Hostname state
  const [customIngest, setCustomIngest] = useState<CustomIngestState | null>(null);
  const [ingestHostInput, setIngestHostInput] = useState("");
  const [copiedCname, setCopiedCname] = useState(false);

  // Geofence inputs
  const [gfName, setGfName] = useState("");
  const [gfLat, setGfLat] = useState("37.7749");
  const [gfLon, setGfLon] = useState("-122.4194");
  const [gfRadius, setGfRadius] = useState("250");

  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const p = await api.pushDevices();
      setPushDevices(p.devices);
    } catch {
      setPushDevices([]);
    }
    try {
      const g = await api.geofences();
      setGeofences(g.geofences);
      setGeofenceLicensed(true);
    } catch {
      setGeofenceLicensed(false);
    }
    try {
      const b = await api.branding();
      setBranding(b);
      setBrandName(b.product_name && b.product_name !== "Control Plane" ? b.product_name : "");
      setBrandLogo(b.logo_url ?? "");
      setBrandColor(b.primary_color ?? "#10b981");
    } catch {
      setBranding(null);
    }
    try {
      const s = await api.ssoConfig();
      setSso(s);
      setSsoEnabled(s.toggle_enabled ?? s.enabled);
      setSsoProvider(s.provider_name || "Enterprise SSO");
      setSsoIssuer(s.issuer_url ?? "");
      setSsoClientId(s.client_id ?? "");
      setSsoRedirectUri(
        s.redirect_uri ||
          (typeof window !== "undefined" ? `${window.location.origin}/login` : "https://app.openmeerkat.com/login"),
      );
      setSsoScopes(s.scopes || "openid email profile");
      setSsoDomain(s.allowed_domain ?? "");
    } catch {
      setSso(null);
    }
    try {
      const ci = await api.customIngest();
      setCustomIngest(ci);
      setIngestHostInput(ci.hostname ?? "");
    } catch {
      setCustomIngest(null);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function saveBranding() {
    setBusy("branding");
    setNotice(null);
    try {
      const updated = await api.updateBranding({
        product_name: brandName.trim(),
        logo_url: brandLogo.trim(),
        primary_color: brandColor.trim(),
      });
      setBranding(updated);
      setNotice({ tone: "ok", text: "White-label branding saved for your workspace." });
    } catch (e: unknown) {
      setNotice({ tone: "err", text: e instanceof Error ? e.message : "Failed to save branding" });
    } finally {
      setBusy(null);
    }
  }

  async function saveSso() {
    setBusy("sso");
    setNotice(null);
    try {
      const updated = await api.updateSsoConfig({
        enabled: ssoEnabled,
        provider_name: ssoProvider.trim() || "Enterprise SSO",
        issuer_url: ssoIssuer.trim(),
        client_id: ssoClientId.trim(),
        client_secret: ssoClientSecret.trim() || undefined,
        redirect_uri: ssoRedirectUri.trim(),
        scopes: ssoScopes.trim() || "openid email profile",
        allowed_domain: ssoDomain.trim(),
      });
      setSso(updated);
      setSsoClientSecret("");
      setNotice({
        tone: "ok",
        text: "OIDC SSO configuration saved to your workspace (overrides server environment defaults).",
      });
    } catch (e: unknown) {
      setNotice({ tone: "err", text: e instanceof Error ? e.message : "Failed to save OIDC SSO settings" });
    } finally {
      setBusy(null);
    }
  }

  async function resetSso() {
    setBusy("sso-clear");
    setNotice(null);
    try {
      await api.clearSsoConfig();
      setSsoClientSecret("");
      await load();
      setNotice({
        tone: "ok",
        text: "Cleared Dashboard OIDC override (reverts to Hub environment variables if configured).",
      });
    } catch (e: unknown) {
      setNotice({ tone: "err", text: e instanceof Error ? e.message : "Failed to clear SSO config" });
    } finally {
      setBusy(null);
    }
  }

  async function saveCustomIngest() {
    setBusy("ingest");
    setNotice(null);
    try {
      const updated = await api.updateCustomIngest(ingestHostInput.trim());
      setCustomIngest(updated);
      setNotice({
        tone: "ok",
        text: updated.edge_synced
          ? `Registered ${updated.hostname} on Cloudflare Edge — add the CNAME record below to complete activation.`
          : `Saved ${updated.hostname}. Add the CNAME record below pointing to ${updated.cname_target}.`,
      });
    } catch (e: unknown) {
      setNotice({ tone: "err", text: e instanceof Error ? e.message : "Failed to save custom ingest hostname" });
    } finally {
      setBusy(null);
    }
  }

  async function clearCustomIngest() {
    setBusy("ingest-del");
    setNotice(null);
    try {
      const updated = await api.deleteCustomIngest();
      setCustomIngest(updated);
      setIngestHostInput("");
      setNotice({ tone: "ok", text: "Custom ingest hostname removed." });
    } catch (e: unknown) {
      setNotice({ tone: "err", text: e instanceof Error ? e.message : "Failed to remove custom ingest hostname" });
    } finally {
      setBusy(null);
    }
  }

  async function addGeofence() {
    setNotice(null);
    try {
      await api.createGeofence({
        name: gfName.trim(),
        lat: Number(gfLat),
        lon: Number(gfLon),
        radius_m: Number(gfRadius),
        alert_on_exit: true,
        severity: "WARNING",
      });
      setGfName("");
      await load();
      setNotice({ tone: "ok", text: "Geofence zone added." });
    } catch (e: unknown) {
      setNotice({ tone: "err", text: e instanceof Error ? e.message : "Failed to create geofence" });
    }
  }

  async function downloadAudit(format: "ndjson" | "json") {
    setNotice(null);
    try {
      const text = await api.exportAuditLogsText(format);
      const blob = new Blob([text], {
        type: format === "ndjson" ? "application/x-ndjson" : "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `openmeerkat-audit.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e: unknown) {
      setNotice({ tone: "err", text: e instanceof Error ? e.message : "Audit export requires Enterprise license" });
    }
  }

  return (
    <div className="space-y-6">
      {notice && (
        <p
          role={notice.tone === "err" ? "alert" : "status"}
          className={`rounded-md border p-3 text-xs ${
            notice.tone === "ok"
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-400"
              : "border-destructive/40 bg-destructive/10 text-destructive"
          }`}
        >
          {notice.text}
        </p>
      )}

      {/* 1. White-Label Branding */}
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <Palette className="h-4 w-4 text-muted-foreground" />
              White-Label Branding
            </CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              Customize the product title, header logo, and accent color shown across your workspace and client portals.
              Overrides signed license claims when configured here.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {branding?.source && branding.source !== "default" && (
              <Badge variant="outline">Source: {branding.source}</Badge>
            )}
            <Badge variant={branding?.white_label ? "default" : "secondary"}>
              {branding?.white_label ? "Enterprise Active" : "Enterprise"}
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          {!branding?.white_label ? (
            <p className="text-xs text-muted-foreground">
              White-label branding requires an Enterprise plan (<code>white_label</code> feature).
            </p>
          ) : (
            <>
              <div className="grid gap-3 sm:grid-cols-3">
                <div className="space-y-1">
                  <label className="text-xs font-medium text-muted-foreground">Product / Brand Name</label>
                  <Input
                    placeholder="Acme NOC Monitor"
                    value={brandName}
                    onChange={(e) => setBrandName(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-muted-foreground">Logo URL (HTTPS)</label>
                  <Input
                    placeholder="https://example.com/logo.png"
                    value={brandLogo}
                    onChange={(e) => setBrandLogo(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-muted-foreground">Primary Accent Color</label>
                  <div className="flex items-center gap-2">
                    <input
                      type="color"
                      aria-label="Pick brand color"
                      className="h-9 w-11 cursor-pointer rounded border border-input bg-background p-1"
                      value={/^#[0-9a-fA-F]{6}$/.test(brandColor) ? brandColor : "#10b981"}
                      onChange={(e) => setBrandColor(e.target.value)}
                    />
                    <Input
                      placeholder="#10b981"
                      value={brandColor}
                      onChange={(e) => setBrandColor(e.target.value)}
                    />
                  </div>
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border bg-muted/20 px-3 py-2">
                <div className="flex items-center gap-3 text-xs">
                  <span className="text-muted-foreground">Preview:</span>
                  {brandLogo.trim().startsWith("http") ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={brandLogo.trim()} alt="Brand preview" className="h-6 max-w-[140px] object-contain" />
                  ) : (
                    <span className="font-semibold" style={{ color: brandColor || undefined }}>
                      {brandName.trim() || "OpenMeerkat"}
                    </span>
                  )}
                </div>
                <Button size="sm" disabled={busy !== null} onClick={() => void saveBranding()}>
                  {busy === "branding" ? "Saving…" : "Save Branding"}
                </Button>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* 2. Enterprise OIDC / SSO */}
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <ShieldCheck className="h-4 w-4 text-muted-foreground" />
              Enterprise SSO / OIDC (Okta, Entra ID, Authentik, Google)
            </CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              Configure OIDC PKCE login directly in the dashboard for Managed Cloud &amp; Dedicated Boxes, or leave
              blank on self-hosted hubs to use <code>OIDC_*</code> environment variables.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {sso?.source && sso.source !== "none" && (
              <Badge variant="outline">Source: {sso.source === "env" ? "Server Env" : "Dashboard"}</Badge>
            )}
            <Badge variant={sso?.licensed ? "default" : "secondary"}>
              {sso?.licensed ? "Enterprise Active" : "Enterprise"}
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          {!sso?.licensed ? (
            <p className="text-xs text-muted-foreground">
              Enterprise OIDC SSO requires an Enterprise license (<code>sso_oidc</code> feature).
            </p>
          ) : (
            <>
              <div className="flex items-center justify-between rounded-md border bg-muted/20 px-3 py-2 text-xs">
                <div>
                  <span className="font-medium">Enable OIDC Single Sign-On</span>
                  <p className="text-muted-foreground">
                    Status: {sso.enabled ? "Active & accepting OIDC sign-ins" : "Configured/disabled"}
                  </p>
                </div>
                <Switch
                  aria-label="Enable OIDC SSO"
                  checked={ssoEnabled}
                  onCheckedChange={setSsoEnabled}
                />
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <label className="text-xs font-medium text-muted-foreground">Identity Provider Display Name</label>
                  <Input
                    placeholder="Okta / Microsoft Entra ID / Authentik"
                    value={ssoProvider}
                    onChange={(e) => setSsoProvider(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-muted-foreground">Issuer URL</label>
                  <Input
                    placeholder="https://your-org.okta.com/oauth2/default"
                    value={ssoIssuer}
                    onChange={(e) => setSsoIssuer(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-muted-foreground">Client ID</label>
                  <Input
                    placeholder="0oa1b2c3d4e5f6g7h8i9"
                    value={ssoClientId}
                    onChange={(e) => setSsoClientId(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-muted-foreground">
                    Client Secret {sso.has_client_secret ? "(saved — leave blank to keep)" : "(optional for PKCE)"}
                  </label>
                  <Input
                    type="password"
                    placeholder={sso.has_client_secret ? "••••••••••••••••" : "Enter client secret"}
                    value={ssoClientSecret}
                    onChange={(e) => setSsoClientSecret(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-muted-foreground">Redirect URI</label>
                  <Input
                    placeholder="https://app.openmeerkat.com/login"
                    value={ssoRedirectUri}
                    onChange={(e) => setSsoRedirectUri(e.target.value)}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium text-muted-foreground">
                    Allowed Email Domain (optional restriction)
                  </label>
                  <Input
                    placeholder="yourdomain.com"
                    value={ssoDomain}
                    onChange={(e) => setSsoDomain(e.target.value)}
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" disabled={busy !== null} onClick={() => void saveSso()}>
                    {busy === "sso" ? "Saving…" : "Save SSO Configuration"}
                  </Button>
                  {sso.source === "dashboard" && (
                    <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => void resetSso()}>
                      Reset to Server Env
                    </Button>
                  )}
                </div>
                <span className="text-xs text-muted-foreground">Scopes: {ssoScopes}</span>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* 3. Custom White-Label Ingest Hostname */}
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <Globe className="h-4 w-4 text-muted-foreground" />
              Custom Ingest Domain (Cloudflare for SaaS)
            </CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              Point agents at your own hostname (e.g. <code>wss://ingest.yourdomain.com/api/v1/agent/stream</code>) so
              zero <code>openmeerkat.com</code> domains appear in customer firewall allowlists.
            </p>
          </div>
          <Badge variant={customIngest?.licensed ? "default" : "secondary"}>
            {customIngest?.licensed ? "Enterprise Active" : "Enterprise"}
          </Badge>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {!customIngest?.licensed ? (
            <p className="text-xs text-muted-foreground">
              Custom ingest hostnames require an Enterprise license (<code>white_label</code> feature).
            </p>
          ) : (
            <>
              <div className="flex flex-col gap-2 sm:flex-row">
                <Input
                  placeholder="ingest.yourdomain.com"
                  value={ingestHostInput}
                  onChange={(e) => setIngestHostInput(e.target.value)}
                />
                <Button
                  size="sm"
                  disabled={!ingestHostInput.trim() || busy !== null}
                  onClick={() => void saveCustomIngest()}
                >
                  {busy === "ingest" ? "Saving…" : "Save Hostname"}
                </Button>
                {customIngest.hostname && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy !== null}
                    onClick={() => void clearCustomIngest()}
                  >
                    Remove
                  </Button>
                )}
              </div>

              <div className="rounded-md border bg-muted/30 p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-medium">Required DNS Record: </span>
                    <code>
                      {customIngest.hostname || "ingest.yourdomain.com"} CNAME {customIngest.cname_target}
                    </code>
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      navigator.clipboard.writeText(customIngest.cname_target);
                      setCopiedCname(true);
                      setTimeout(() => setCopiedCname(false), 2000);
                    }}
                  >
                    {copiedCname ? (
                      <>
                        <Check className="mr-1 h-3.5 w-3.5 text-emerald-400" />
                        Copied Target
                      </>
                    ) : (
                      <>
                        <Copy className="mr-1 h-3.5 w-3.5" />
                        Copy CNAME Target
                      </>
                    )}
                  </Button>
                </div>
                {customIngest.hostname && (
                  <p className="mt-1 text-muted-foreground">
                    Status: <Badge variant="outline">{customIngest.status ?? "pending_dns"}</Badge>
                  </p>
                )}
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* 4. GPS Geofencing */}
      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <MapPin className="h-4 w-4 text-muted-foreground" />
              Device Tracking Geofences
            </CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              Trigger automatic alerts whenever tracked mobile or laptop devices leave an approved physical boundary.
            </p>
          </div>
          <Badge variant={geofenceLicensed ? "default" : "secondary"}>
            {geofenceLicensed ? "Enterprise Active" : "Enterprise"}
          </Badge>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {!geofenceLicensed ? (
            <p className="text-xs text-muted-foreground">
              Continuous device tracking &amp; geofencing alerts require an Enterprise license with the{" "}
              <code>geofencing</code> feature.
            </p>
          ) : (
            <>
              {geofences.map((z) => (
                <div
                  key={z.id}
                  className="flex items-center justify-between gap-2 rounded-md border p-2.5 text-xs"
                >
                  <div>
                    <span className="font-medium">{z.name}</span>{" "}
                    <Badge variant="secondary">{z.severity}</Badge>
                    <div className="text-muted-foreground">
                      {z.lat.toFixed(4)}, {z.lon.toFixed(4)} · radius {z.radius_m}m
                    </div>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={async () => {
                      await api.deleteGeofence(z.id);
                      await load();
                    }}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              ))}
              <div className="grid gap-2 pt-1 sm:grid-cols-5">
                <Input
                  placeholder="Zone name (e.g. HQ)"
                  value={gfName}
                  onChange={(e) => setGfName(e.target.value)}
                />
                <Input
                  placeholder="Lat"
                  type="number"
                  step="any"
                  value={gfLat}
                  onChange={(e) => setGfLat(e.target.value)}
                />
                <Input
                  placeholder="Lon"
                  type="number"
                  step="any"
                  value={gfLon}
                  onChange={(e) => setGfLon(e.target.value)}
                />
                <Input
                  placeholder="Radius (m)"
                  type="number"
                  value={gfRadius}
                  onChange={(e) => setGfRadius(e.target.value)}
                />
                <Button disabled={!gfName.trim()} onClick={addGeofence}>
                  Add zone
                </Button>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* 5. Push Devices & SIEM Audit Export */}
      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Bell className="h-4 w-4 text-muted-foreground" />
              Mobile &amp; Desktop Push Devices ({pushDevices.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            {pushDevices.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                No store apps registered for push notifications yet. Sign in from the OpenMeerkat Android, iOS, macOS,
                or Windows app to register a device token.
              </p>
            ) : (
              pushDevices.map((d) => (
                <div
                  key={d.id}
                  className="flex items-center justify-between gap-2 rounded-md border p-2.5 text-xs"
                >
                  <div>
                    <div className="font-medium">
                      {d.device_name}{" "}
                      <Badge variant="secondary" className="ml-1">
                        {d.platform}
                      </Badge>
                    </div>
                    <div className="text-muted-foreground">
                      {d.principal} · seen {new Date(d.last_seen_at).toLocaleString()}
                    </div>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={async () => {
                      await api.deletePushDevice(d.id);
                      await load();
                    }}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              ))
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Download className="h-4 w-4 text-muted-foreground" />
              SIEM &amp; Compliance Audit Export
            </CardTitle>
            <p className="text-xs text-muted-foreground">
              Download tamper-evident operator, remote command, SSO, and settings audit trails for Splunk, Elastic, or
              SOC2 reviews.
            </p>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => downloadAudit("ndjson")}>
              <Download className="mr-1.5 h-3.5 w-3.5" />
              Export SIEM Audit (NDJSON)
            </Button>
            <Button size="sm" variant="outline" onClick={() => downloadAudit("json")}>
              <Download className="mr-1.5 h-3.5 w-3.5" />
              Export Audit (JSON)
            </Button>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
