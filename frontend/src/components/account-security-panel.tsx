"use client";

import { useCallback, useEffect, useState } from "react";
import { startRegistration } from "@simplewebauthn/browser";
import QRCode from "qrcode";
import {
  Check,
  Copy,
  Fingerprint,
  KeyRound,
  Plus,
  ShieldCheck,
  Smartphone,
  Trash2,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { api, type PrincipalInfo, type UserPasskeyInfo } from "@/lib/api";

export function AccountSecurityPanel() {
  const [principal, setPrincipal] = useState<PrincipalInfo | null>(null);
  const [passkeys, setPasskeys] = useState<UserPasskeyInfo[]>([]);
  const [passkeyLabel, setPasskeyLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // TOTP enrollment state
  const [totpSecret, setTotpSecret] = useState<string | null>(null);
  const [totpQrDataUrl, setTotpQrDataUrl] = useState<string | null>(null);
  const [totpCode, setTotpCode] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [disableCode, setDisableCode] = useState("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [me, pk] = await Promise.all([
        api.currentPrincipal(),
        api.listPasskeys().catch(() => ({ passkeys: [] })),
      ]);
      setPrincipal(me);
      setPasskeys(pk.passkeys || []);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function copyText(text: string, key: string) {
    navigator.clipboard.writeText(text).catch(() => {});
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  }

  async function handleAddPasskey() {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const { challenge_id, options } = await api.passkeyRegisterOptions();
      const attestation = await startRegistration({
        optionsJSON: options as unknown as Parameters<typeof startRegistration>[0]["optionsJSON"],
      });
      const label =
        passkeyLabel.trim() ||
        (typeof navigator !== "undefined" && navigator.platform
          ? `${navigator.platform} Passkey`
          : "My Passkey");
      await api.passkeyRegisterVerify({
        challenge_id,
        credential: attestation as unknown as Record<string, unknown>,
        label,
      });
      setPasskeyLabel("");
      setSuccess(`Passkey "${label}" registered. You can now sign in with Face ID, Touch ID, Windows Hello, or your security key.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not register passkey.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeletePasskey(id: string) {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await api.deletePasskey(id);
      setSuccess("Passkey removed.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove passkey.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStartTotp() {
    setBusy(true);
    setError(null);
    setSuccess(null);
    setRecoveryCodes(null);
    try {
      const res = await api.totpSetup();
      setTotpSecret(res.secret);
      const dataUrl = await QRCode.toDataURL(res.otpauth_uri, {
        width: 192,
        margin: 1,
        color: { dark: "#09090b", light: "#ffffff" },
      });
      setTotpQrDataUrl(dataUrl);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start authenticator setup.");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmTotp(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api.totpConfirm(totpCode.trim());
      setRecoveryCodes(res.recovery_codes);
      setTotpSecret(null);
      setTotpQrDataUrl(null);
      setTotpCode("");
      setSuccess("Authenticator App 2FA is now enabled! Save your 10 recovery codes below.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid 6-digit authenticator code.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDisableTotp(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      await api.totpDisable(disableCode.trim());
      setDisableCode("");
      setRecoveryCodes(null);
      setSuccess("Authenticator App 2FA has been disabled.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid code.");
    } finally {
      setBusy(false);
    }
  }

  if (!principal?.user_account_id) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <ShieldCheck className="h-4 w-4 text-emerald-400" />
            Account Sign-In Security (Passkeys &amp; 2FA)
          </CardTitle>
        </CardHeader>
        <CardContent className="text-xs text-muted-foreground">
          You are signed in with a static API/Admin token. Sign in with your OpenMeerkat user
          account to enroll Passkeys or an Authenticator App.
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2 text-base">
            <ShieldCheck className="h-4 w-4 text-emerald-400" />
            Account Sign-In Security
          </CardTitle>
          <div className="flex flex-wrap items-center gap-1.5">
            {principal.email && <Badge variant="outline">{principal.email}</Badge>}
            {(principal.linked_providers || []).map((prov) => (
              <Badge key={prov} variant="secondary" className="capitalize">
                {prov} Linked
              </Badge>
            ))}
            {principal.totp_enabled ? (
              <Badge variant="success">2FA Enabled</Badge>
            ) : (
              <Badge variant="outline">2FA Off</Badge>
            )}
          </div>
        </div>
        <p className="text-xs text-muted-foreground">
          Protect your OpenMeerkat workspace with phishing-resistant WebAuthn Passkeys and TOTP
          Authenticator Apps (1Password, Google Authenticator, Authy).
        </p>
      </CardHeader>
      <CardContent className="space-y-6">
        {error && (
          <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
            {error}
          </p>
        )}
        {success && (
          <p className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
            {success}
          </p>
        )}

        {/* PASSKEYS SECTION */}
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <Fingerprint className="h-4 w-4 text-emerald-400" />
            <h3 className="text-sm font-semibold">Passkeys (Face ID, Touch ID, Windows Hello, YubiKey)</h3>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <Input
              placeholder="Passkey name (e.g. MacBook Touch ID, YubiKey 5C)"
              value={passkeyLabel}
              onChange={(e) => setPasskeyLabel(e.target.value)}
              className="sm:max-w-sm"
            />
            <Button type="button" size="sm" disabled={busy} onClick={handleAddPasskey}>
              <Plus className="mr-1.5 h-4 w-4" />
              Register New Passkey
            </Button>
          </div>
          {passkeys.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              No passkeys registered yet. Registering a passkey enables 1-tap passwordless sign-in.
            </p>
          ) : (
            <div className="divide-y rounded-md border">
              {passkeys.map((pk) => (
                <div
                  key={pk.id}
                  className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs"
                >
                  <div>
                    <div className="font-medium text-foreground">{pk.label}</div>
                    <div className="text-[11px] text-muted-foreground">
                      Added {pk.created_at ? new Date(pk.created_at).toLocaleDateString() : "—"}
                      {pk.last_used_at
                        ? ` · Last used ${new Date(pk.last_used_at).toLocaleDateString()}`
                        : ""}
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-7 text-destructive hover:text-destructive"
                    disabled={busy}
                    onClick={() => handleDeletePasskey(pk.id)}
                  >
                    <Trash2 className="mr-1 h-3.5 w-3.5" />
                    Remove
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* TOTP AUTHENTICATOR 2FA SECTION */}
        <div className="space-y-3 border-t pt-5">
          <div className="flex items-center gap-2">
            <Smartphone className="h-4 w-4 text-emerald-400" />
            <h3 className="text-sm font-semibold">Authenticator App 2FA (TOTP)</h3>
          </div>

          {recoveryCodes && (
            <div className="space-y-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
              <div className="flex items-center justify-between">
                <strong className="text-amber-300">
                  Save your 10 single-use recovery codes now (shown once)
                </strong>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="h-7 text-xs"
                  onClick={() => copyText(recoveryCodes.join("\n"), "recovery")}
                >
                  {copiedKey === "recovery" ? (
                    <>
                      <Check className="mr-1 h-3.5 w-3.5 text-emerald-400" /> Copied
                    </>
                  ) : (
                    <>
                      <Copy className="mr-1 h-3.5 w-3.5" /> Copy All
                    </>
                  )}
                </Button>
              </div>
              <div className="grid grid-cols-2 gap-1.5 font-mono text-[11px] sm:grid-cols-5">
                {recoveryCodes.map((c) => (
                  <div key={c} className="rounded border border-amber-500/30 bg-background/70 px-2 py-1 text-center">
                    {c}
                  </div>
                ))}
              </div>
            </div>
          )}

          {principal.totp_enabled ? (
            <form onSubmit={handleDisableTotp} className="space-y-2">
              <p className="text-xs text-muted-foreground">
                Authenticator 2FA is active for password logins. To disable it, enter a current
                6-digit authenticator code (or recovery code):
              </p>
              <div className="flex flex-col gap-2 sm:flex-row">
                <Input
                  placeholder="6-digit code or recovery code"
                  value={disableCode}
                  onChange={(e) => setDisableCode(e.target.value)}
                  className="sm:max-w-xs"
                  required
                />
                <Button type="submit" variant="destructive" size="sm" disabled={busy}>
                  Disable 2FA
                </Button>
              </div>
            </form>
          ) : totpSecret ? (
            <div className="grid gap-4 rounded-lg border bg-muted/20 p-4 sm:grid-cols-[200px_1fr]">
              {totpQrDataUrl && (
                <div className="flex flex-col items-center justify-center rounded-md bg-white p-2">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={totpQrDataUrl}
                    alt="Scan this QR code in your authenticator app"
                    className="h-44 w-44"
                  />
                </div>
              )}
              <div className="space-y-3">
                <p className="text-xs text-muted-foreground">
                  1. Scan the QR code with 1Password, Google Authenticator, Apple Passwords, or
                  Authy — or copy the manual setup key below:
                </p>
                <div className="flex items-center gap-2">
                  <code className="flex-1 break-all rounded border bg-background px-2.5 py-1.5 font-mono text-xs">
                    {totpSecret}
                  </code>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => copyText(totpSecret, "totp-secret")}
                  >
                    {copiedKey === "totp-secret" ? (
                      <Check className="h-3.5 w-3.5 text-emerald-400" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" />
                    )}
                  </Button>
                </div>
                <form onSubmit={handleConfirmTotp} className="space-y-2 pt-1">
                  <label htmlFor="totp-confirm-input" className="text-xs font-medium text-muted-foreground">
                    2. Enter the 6-digit code shown in your app to confirm:
                  </label>
                  <div className="flex flex-wrap gap-2">
                    <Input
                      id="totp-confirm-input"
                      inputMode="numeric"
                      placeholder="123456"
                      maxLength={8}
                      value={totpCode}
                      onChange={(e) => setTotpCode(e.target.value)}
                      className="max-w-[180px]"
                      required
                    />
                    <Button type="submit" size="sm" disabled={busy}>
                      <KeyRound className="mr-1.5 h-3.5 w-3.5" />
                      Verify &amp; Enable 2FA
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        setTotpSecret(null);
                        setTotpQrDataUrl(null);
                      }}
                    >
                      Cancel
                    </Button>
                  </div>
                </form>
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs text-muted-foreground">
                Require a 6-digit time-based code from your authenticator app on email/password sign-in.
              </p>
              <Button type="button" size="sm" variant="outline" disabled={busy} onClick={handleStartTotp}>
                <Smartphone className="mr-1.5 h-4 w-4" />
                Set Up Authenticator App
              </Button>
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
