"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { startAuthentication } from "@simplewebauthn/browser";
import { Fingerprint, KeyRound, Mail, ShieldCheck, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  api,
  setAdminToken,
  type AuthProvidersInfo,
  type AuthSessionResponse,
  type PrincipalInfo,
} from "@/lib/api";

type AuthTab = "magic" | "password" | "token";

export interface FirstPartyAuthCardProps {
  /** Initial form intent: sign in or create workspace. */
  defaultIntent?: "signin" | "signup";
  /** Show the API/Admin token tab (for self-hosted operators & control plane). */
  allowTokenTab?: boolean;
  /** Optional mobile/desktop app handoff state (for /auth/mobile). */
  mobileState?: string;
  /** Where OAuth redirects should land after completion. */
  returnTo?: string;
  /** Called once the user has a verified first-party session (HttpOnly cookie set). */
  onAuthenticated: (principal: PrincipalInfo) => void;
  /** Optional link footer override. */
  hideFooterLinks?: boolean;
}

function isMfaChallenge(
  res: AuthSessionResponse | { mfa_required: true; mfa_token: string; email: string; methods: string[] },
): res is { mfa_required: true; mfa_token: string; email: string; methods: string[] } {
  return "mfa_required" in res && res.mfa_required === true;
}

export function FirstPartyAuthCard({
  defaultIntent = "signin",
  allowTokenTab = true,
  mobileState,
  returnTo = "/portal",
  onAuthenticated,
  hideFooterLinks = false,
}: FirstPartyAuthCardProps) {
  const [providers, setProviders] = useState<AuthProvidersInfo>({
    google_enabled: false,
    apple_enabled: false,
    magic_link_enabled: true,
    email_otp_enabled: true,
    passkeys_enabled: true,
    totp_enabled: true,
    password_auth_enabled: true,
    mobile_browser_auth_enabled: true,
  });
  const [ssoUrl, setSsoUrl] = useState<string | null>(null);
  const [ssoProvider, setSsoProvider] = useState("SSO");

  const [tab, setTab] = useState<AuthTab>(defaultIntent === "signup" ? "password" : "magic");
  const [intent, setIntent] = useState<"signin" | "signup">(defaultIntent);

  // Magic Link / 6-digit OTP state
  const [magicEmail, setMagicEmail] = useState("");
  const [magicCode, setMagicCode] = useState("");
  const [magicSent, setMagicSent] = useState(false);

  // Email + Password state
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [displayName, setDisplayName] = useState("");

  // TOTP step-up state
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [mfaEmail, setMfaEmail] = useState("");
  const [totpCode, setTotpCode] = useState("");

  // Password reset state
  const [resetMode, setResetMode] = useState(false);
  const [resetSent, setResetSent] = useState(false);
  const [resetTokenParam, setResetTokenParam] = useState<string | null>(null);
  const [resetCode, setResetCode] = useState("");
  const [newPassword, setNewPassword] = useState("");

  // Operator token state
  const [tokenInput, setTokenInput] = useState("");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    api
      .authProviders()
      .then((p) => {
        setProviders(p);
        if (!p.magic_link_enabled && tab === "magic") {
          setTab("password");
        }
      })
      .catch(() => {});

    api
      .ssoConfig()
      .then((s) => {
        if (s?.enabled && s.authorization_endpoint) {
          setSsoUrl("/api/v1/sso/login");
          setSsoProvider(s.provider_name || "SSO");
        }
      })
      .catch(() => {});

    // Handle query-string callbacks (?magic_token=..., ?reset_token=..., ?oauth_error=...)
    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const oauthErr = params.get("oauth_error");
      if (oauthErr) {
        setError(`Sign-in was canceled or failed (${oauthErr}). Please try again.`);
      }
      const magicTok = params.get("magic_token");
      if (magicTok) {
        setBusy(true);
        setNotice("Verifying your magic sign-in link…");
        api
          .magicVerify({ token: magicTok })
          .then(async () => {
            // Clear any legacy localStorage token; session now lives in HttpOnly cookie
            setAdminToken("");
            const me = await api.currentPrincipal();
            window.dispatchEvent(new Event("meerkat:auth-changed"));
            onAuthenticated(me);
          })
          .catch((err) => {
            setNotice(null);
            setError(err instanceof Error ? err.message : "Magic link expired or invalid.");
          })
          .finally(() => setBusy(false));
      }
      const resetTok = params.get("reset_token");
      if (resetTok) {
        setTab("password");
        setResetMode(true);
        setResetSent(true);
        setResetTokenParam(resetTok);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function finishSession() {
    // Prefer HttpOnly session cookie over localStorage for browser sessions
    setAdminToken("");
    const me = await api.currentPrincipal();
    window.dispatchEvent(new Event("meerkat:auth-changed"));
    onAuthenticated(me);
  }

  function oauthStartHref(provider: "google" | "apple") {
    const qs = new URLSearchParams();
    if (mobileState) {
      qs.set("mobile_state", mobileState);
    } else if (returnTo) {
      qs.set("return_to", returnTo);
    }
    return `/api/v1/auth/oauth/${provider}/start?${qs.toString()}`;
  }

  async function handlePasskeySignIn() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const hintEmail = (magicEmail || email).trim() || undefined;
      const { challenge_id, options } = await api.passkeyLoginOptions(hintEmail);
      const assertion = await startAuthentication({
        optionsJSON: options as unknown as Parameters<typeof startAuthentication>[0]["optionsJSON"],
      });
      await api.passkeyLoginVerify({
        challenge_id,
        credential: assertion as unknown as Record<string, unknown>,
      });
      await finishSession();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Passkey sign-in canceled or failed.";
      if (!msg.toLowerCase().includes("abort") && !msg.toLowerCase().includes("notallowed")) {
        setError(msg);
      } else {
        setError("Passkey prompt was dismissed. Try again or use email sign-in.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleMagicStart(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.magicStart({
        email: magicEmail.trim(),
        workspace_name: workspaceName.trim() || undefined,
        display_name: displayName.trim() || undefined,
        mobile_state: mobileState || undefined,
      });
      setMagicSent(true);
      setNotice(`We sent a 6-digit code and 1-click magic link to ${magicEmail.trim()}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send sign-in email.");
    } finally {
      setBusy(false);
    }
  }

  async function handleMagicCodeVerify(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.magicVerify({
        email: magicEmail.trim(),
        code: magicCode.trim(),
        workspace_name: workspaceName.trim() || undefined,
        display_name: displayName.trim() || undefined,
      });
      await finishSession();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid or expired 6-digit code.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePasswordSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      if (intent === "signup") {
        if (password.length < 8) {
          setError("Password must be at least 8 characters.");
          setBusy(false);
          return;
        }
        await api.registerAccount({
          email: email.trim(),
          password,
          workspace_name: workspaceName.trim() || undefined,
          display_name: displayName.trim() || undefined,
        });
        await finishSession();
      } else {
        const res = await api.loginAccount({ email: email.trim(), password });
        if (isMfaChallenge(res)) {
          setMfaToken(res.mfa_token);
          setMfaEmail(res.email);
          setTotpCode("");
          setPassword("");
          return;
        }
        setPassword("");
        await finishSession();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid email or password.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTotpStepUp(e: React.FormEvent) {
    e.preventDefault();
    if (!mfaToken) return;
    setBusy(true);
    setError(null);
    try {
      await api.totpVerify(mfaToken, totpCode.trim());
      setMfaToken(null);
      setTotpCode("");
      await finishSession();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid authenticator or recovery code.");
    } finally {
      setBusy(false);
    }
  }

  async function handleResetStart(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.passwordResetStart(email.trim());
      setResetSent(true);
      setNotice("If an account exists for that email, a 6-digit reset code has been sent.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send password reset email.");
    } finally {
      setBusy(false);
    }
  }

  async function handleResetConfirm(e: React.FormEvent) {
    e.preventDefault();
    if (newPassword.length < 8) {
      setError("New password must be at least 8 characters.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.passwordResetConfirm({
        email: resetTokenParam ? undefined : email.trim(),
        code: resetTokenParam ? undefined : resetCode.trim(),
        token: resetTokenParam || undefined,
        new_password: newPassword,
      });
      setResetMode(false);
      setResetSent(false);
      setResetTokenParam(null);
      setResetCode("");
      setNewPassword("");
      setNotice("Password updated! Sign in with your new password below.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid or expired reset code.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTokenSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = tokenInput.trim();
    if (!trimmed) {
      setError("Enter your Admin or API token.");
      return;
    }
    setBusy(true);
    setError(null);
    setAdminToken(trimmed);
    try {
      const me = await api.currentPrincipal();
      setTokenInput("");
      window.dispatchEvent(new Event("meerkat:auth-changed"));
      onAuthenticated(me);
    } catch {
      setAdminToken("");
      setError("Invalid or revoked token.");
    } finally {
      setBusy(false);
    }
  }

  // TOTP 2FA Step-Up screen
  if (mfaToken) {
    return (
      <form onSubmit={handleTotpStepUp} className="space-y-4">
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-200">
          <div className="flex items-center gap-2 font-medium text-emerald-300">
            <ShieldCheck className="h-4 w-4" />
            Two-Factor Authentication Required
          </div>
          <p className="mt-1 text-emerald-200/80">
            Enter the 6-digit code from your authenticator app (or a recovery code) for{" "}
            <strong>{mfaEmail}</strong>.
          </p>
        </div>
        <div className="space-y-1.5">
          <label htmlFor="mfa-totp-code" className="text-xs font-medium text-muted-foreground">
            Authenticator or Recovery Code
          </label>
          <Input
            id="mfa-totp-code"
            inputMode="numeric"
            autoComplete="one-time-code"
            placeholder="123456 or ABCD-EFGH"
            value={totpCode}
            onChange={(e) => setTotpCode(e.target.value)}
            autoFocus
            required
          />
        </div>
        {error && (
          <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
            {error}
          </p>
        )}
        <div className="flex gap-2">
          <Button type="submit" className="flex-1" disabled={busy}>
            {busy ? "Verifying…" : "Verify & Sign In"}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setMfaToken(null);
              setError(null);
            }}
          >
            Back
          </Button>
        </div>
      </form>
    );
  }

  const showQuickButtons =
    providers.google_enabled || providers.apple_enabled || providers.passkeys_enabled;

  return (
    <div className="space-y-4">
      {showQuickButtons && (
        <div className="space-y-2">
          {providers.google_enabled && (
            <a href={oauthStartHref("google")} className="block">
              <Button type="button" variant="outline" className="w-full justify-center gap-2" disabled={busy}>
                <svg className="h-4 w-4" viewBox="0 0 24 24" aria-hidden="true">
                  <path
                    fill="#4285F4"
                    d="M23.745 12.27c0-.79-.07-1.54-.19-2.27h-11.3v4.51h6.47c-.29 1.48-1.14 2.73-2.4 3.58v3h3.86c2.26-2.09 3.56-5.17 3.56-8.82z"
                  />
                  <path
                    fill="#34A853"
                    d="M12.255 24c3.24 0 5.95-1.08 7.93-2.91l-3.86-3c-1.08.72-2.45 1.16-4.07 1.16-3.13 0-5.78-2.11-6.73-4.96h-3.98v3.09C3.515 21.3 7.565 24 12.255 24z"
                  />
                  <path
                    fill="#FBBC05"
                    d="M5.525 14.29c-.25-.72-.38-1.49-.38-2.29s.14-1.57.38-2.29V6.62h-3.98a11.86 11.86 0 000 10.76l3.98-3.09z"
                  />
                  <path
                    fill="#EA4335"
                    d="M12.255 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C18.205 1.19 15.495 0 12.255 0c-4.69 0-8.74 2.7-10.71 6.62l3.98 3.09c.95-2.85 3.6-4.96 6.73-4.96z"
                  />
                </svg>
                Continue with Google
              </Button>
            </a>
          )}

          {providers.apple_enabled && (
            <a href={oauthStartHref("apple")} className="block">
              <Button type="button" variant="outline" className="w-full justify-center gap-2" disabled={busy}>
                <svg className="h-4 w-4 fill-current" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M16.365 1.43c0 1.14-.493 2.27-1.177 3.08-.744.9-1.99 1.57-2.987 1.57-.12 0-.23-.02-.3-.03-.01-.06-.04-.22-.04-.39 0-1.15.572-2.27 1.206-2.98.804-.94 2.142-1.64 3.248-1.68.03.13.05.28.05.43zm4.565 15.71c-.03.07-.463 1.58-1.518 3.12-.945 1.34-1.94 2.71-3.43 2.71-1.517 0-1.9-.88-3.63-.88-1.698 0-2.302.91-3.67.91-1.377 0-2.332-1.26-3.428-2.8-1.287-1.82-2.323-4.63-2.323-7.28 0-4.28 2.797-6.55 5.552-6.55 1.448 0 2.675.95 3.6.95.865 0 2.222-1.01 3.902-1.01.613 0 2.886.06 4.374 2.19-.13.09-2.383 1.37-2.383 4.19 0 3.26 2.854 4.42 2.955 4.45z" />
                </svg>
                Continue with Apple
              </Button>
            </a>
          )}

          {providers.passkeys_enabled && (
            <Button
              type="button"
              variant="outline"
              className="w-full justify-center gap-2 border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20 hover:text-emerald-200"
              disabled={busy}
              onClick={handlePasskeySignIn}
            >
              <Fingerprint className="h-4 w-4 text-emerald-400" />
              Sign in with Passkey
            </Button>
          )}
        </div>
      )}

      {showQuickButtons && (
        <div className="relative">
          <div className="absolute inset-0 flex items-center">
            <span className="w-full border-t border-border/70" />
          </div>
          <div className="relative flex justify-center text-[11px] uppercase tracking-wider">
            <span className="bg-card px-2 text-muted-foreground">or continue with</span>
          </div>
        </div>
      )}

      <div
        className={`grid gap-1 rounded-md border bg-muted/40 p-1 text-xs ${
          allowTokenTab ? "grid-cols-3" : "grid-cols-2"
        }`}
      >
        {providers.magic_link_enabled && (
          <button
            type="button"
            onClick={() => {
              setTab("magic");
              setError(null);
            }}
            className={`flex items-center justify-center gap-1 rounded py-1.5 font-medium transition-colors ${
              tab === "magic"
                ? "bg-background text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            Magic / OTP
          </button>
        )}
        <button
          type="button"
          onClick={() => {
            setTab("password");
            setError(null);
          }}
          className={`flex items-center justify-center gap-1 rounded py-1.5 font-medium transition-colors ${
            tab === "password"
              ? "bg-background text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground"
          }`}
        >
          <Mail className="h-3.5 w-3.5" />
          Password
        </button>
        {allowTokenTab && (
          <button
            type="button"
            onClick={() => {
              setTab("token");
              setError(null);
            }}
            className={`flex items-center justify-center gap-1 rounded py-1.5 font-medium transition-colors ${
              tab === "token"
                ? "bg-background text-foreground shadow-sm"
                : "text-muted-foreground hover:text-foreground"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" />
            API Token
          </button>
        )}
      </div>

      {notice && (
        <p className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          {notice}
        </p>
      )}
      {error && (
        <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </p>
      )}

      {/* TAB 1: Magic Link & 6-Digit Email OTP */}
      {tab === "magic" && (
        !magicSent ? (
          <form onSubmit={handleMagicStart} className="space-y-3">
            <div className="space-y-1.5">
              <label htmlFor="fp-magic-email" className="text-xs font-medium text-muted-foreground">
                Email Address
              </label>
              <Input
                id="fp-magic-email"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={magicEmail}
                onChange={(e) => setMagicEmail(e.target.value)}
                required
                autoFocus
              />
            </div>
            <p className="text-[11px] text-muted-foreground">
              We&apos;ll email you both a 1-click magic link and a 6-digit code. New emails automatically create a free workspace.
            </p>
            <Button type="submit" className="w-full" disabled={busy}>
              {busy ? "Sending code…" : "Email Sign-In Link & Code"}
            </Button>
          </form>
        ) : (
          <form onSubmit={handleMagicCodeVerify} className="space-y-3">
            <div className="space-y-1.5">
              <label htmlFor="fp-magic-code" className="text-xs font-medium text-muted-foreground">
                Enter 6-Digit Code (or click the link in your email)
              </label>
              <Input
                id="fp-magic-code"
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="123456"
                maxLength={8}
                value={magicCode}
                onChange={(e) => setMagicCode(e.target.value)}
                required
                autoFocus
              />
            </div>
            <div className="flex gap-2">
              <Button type="submit" className="flex-1" disabled={busy}>
                {busy ? "Verifying…" : "Verify 6-Digit Code"}
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setMagicSent(false);
                  setMagicCode("");
                  setNotice(null);
                  setError(null);
                }}
              >
                Change email
              </Button>
            </div>
          </form>
        )
      )}

      {/* TAB 2: Email + Password (Sign In / Sign Up / Reset Password) */}
      {tab === "password" && (
        resetMode ? (
          !resetSent ? (
            <form onSubmit={handleResetStart} className="space-y-3">
              <div className="space-y-1.5">
                <label htmlFor="fp-reset-email" className="text-xs font-medium text-muted-foreground">
                  Account Email
                </label>
                <Input
                  id="fp-reset-email"
                  type="email"
                  autoComplete="email"
                  placeholder="you@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                  autoFocus
                />
              </div>
              <div className="flex gap-2">
                <Button type="submit" className="flex-1" disabled={busy}>
                  {busy ? "Sending…" : "Send Reset Code"}
                </Button>
                <Button type="button" variant="outline" onClick={() => setResetMode(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <form onSubmit={handleResetConfirm} className="space-y-3">
              {!resetTokenParam && (
                <div className="space-y-1.5">
                  <label htmlFor="fp-reset-code" className="text-xs font-medium text-muted-foreground">
                    6-Digit Reset Code
                  </label>
                  <Input
                    id="fp-reset-code"
                    inputMode="numeric"
                    placeholder="123456"
                    value={resetCode}
                    onChange={(e) => setResetCode(e.target.value)}
                    required
                    autoFocus
                  />
                </div>
              )}
              <div className="space-y-1.5">
                <label htmlFor="fp-reset-newpw" className="text-xs font-medium text-muted-foreground">
                  New Password (min 8 characters)
                </label>
                <Input
                  id="fp-reset-newpw"
                  type="password"
                  autoComplete="new-password"
                  placeholder="••••••••"
                  minLength={8}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  required
                />
              </div>
              <div className="flex gap-2">
                <Button type="submit" className="flex-1" disabled={busy}>
                  {busy ? "Updating…" : "Set New Password"}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => {
                    setResetMode(false);
                    setResetSent(false);
                    setResetTokenParam(null);
                  }}
                >
                  Cancel
                </Button>
              </div>
            </form>
          )
        ) : (
          <form onSubmit={handlePasswordSubmit} className="space-y-3">
            {intent === "signup" && (
              <>
                <div className="space-y-1.5">
                  <label htmlFor="fp-workspace" className="text-xs font-medium text-muted-foreground">
                    Workspace / Fleet Name
                  </label>
                  <Input
                    id="fp-workspace"
                    placeholder="Home Lab, Acme IT, Studio Fleet…"
                    value={workspaceName}
                    onChange={(e) => setWorkspaceName(e.target.value)}
                  />
                </div>
                <div className="space-y-1.5">
                  <label htmlFor="fp-name" className="text-xs font-medium text-muted-foreground">
                    Your Name
                  </label>
                  <Input
                    id="fp-name"
                    placeholder="Alex Rivera"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                  />
                </div>
              </>
            )}
            <div className="space-y-1.5">
              <label htmlFor="fp-email" className="text-xs font-medium text-muted-foreground">
                Email
              </label>
              <Input
                id="fp-email"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <label htmlFor="fp-password" className="text-xs font-medium text-muted-foreground">
                  {intent === "signup" ? "Password (min 8 characters)" : "Password"}
                </label>
                {intent === "signin" && (
                  <button
                    type="button"
                    onClick={() => {
                      setResetMode(true);
                      setError(null);
                    }}
                    className="text-[11px] text-primary hover:underline"
                  >
                    Forgot password?
                  </button>
                )}
              </div>
              <Input
                id="fp-password"
                type="password"
                autoComplete={intent === "signup" ? "new-password" : "current-password"}
                placeholder="••••••••"
                minLength={intent === "signup" ? 8 : 1}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            <Button type="submit" className="w-full" disabled={busy}>
              {busy
                ? intent === "signup"
                  ? "Creating workspace…"
                  : "Signing in…"
                : intent === "signup"
                  ? "Create Free Workspace"
                  : "Sign In"}
            </Button>
          </form>
        )
      )}

      {/* TAB 3: API / Admin Token */}
      {tab === "token" && allowTokenTab && (
        <form onSubmit={handleTokenSubmit} className="space-y-3">
          <div className="space-y-1.5">
            <label htmlFor="fp-token" className="text-xs font-medium text-muted-foreground">
              Access Token
            </label>
            <Input
              id="fp-token"
              type="password"
              autoComplete="current-password"
              placeholder="omk_admin_… or cpt_…"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              autoFocus
            />
          </div>
          <Button type="submit" className="w-full" disabled={busy}>
            {busy ? "Signing in…" : "Sign In with Token"}
          </Button>
        </form>
      )}

      {ssoUrl && (
        <div className="border-t pt-3">
          <a href={ssoUrl} className="block">
            <Button type="button" variant="outline" className="w-full">
              Continue with {ssoProvider}
            </Button>
          </a>
        </div>
      )}

      {!hideFooterLinks && (
        <div className="flex items-center justify-between border-t pt-3 text-xs text-muted-foreground">
          {intent === "signup" ? (
            <>
              <span>Already have an account?</span>
              <Link
                href="/login"
                onClick={() => setIntent("signin")}
                className="font-medium text-primary underline underline-offset-2"
              >
                Sign in →
              </Link>
            </>
          ) : (
            <>
              <span>New to OpenMeerkat?</span>
              <Link
                href="/signup"
                onClick={() => setIntent("signup")}
                className="font-medium text-primary underline underline-offset-2"
              >
                Create a free workspace →
              </Link>
            </>
          )}
        </div>
      )}
    </div>
  );
}
