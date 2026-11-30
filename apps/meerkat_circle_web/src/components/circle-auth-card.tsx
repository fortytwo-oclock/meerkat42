"use client";

import { useEffect, useState } from "react";
import { startAuthentication } from "@simplewebauthn/browser";
import { Fingerprint, Mail, ShieldCheck, Sparkles } from "lucide-react";
import {
  circleApi,
  setHubToken,
  type AuthSessionResponse,
  type CircleAuthProviders,
  type CircleMfaChallenge,
} from "@/lib/circle-api";

export interface CircleAuthCardProps {
  mode: "signin" | "signup";
  mobileState?: string;
  onAuthenticated: () => void;
}

function isMfaChallenge(
  res: AuthSessionResponse | CircleMfaChallenge,
): res is CircleMfaChallenge {
  return "mfa_required" in res && res.mfa_required === true;
}

export function CircleAuthCard({
  mode,
  mobileState,
  onAuthenticated,
}: CircleAuthCardProps) {
  const [providers, setProviders] = useState<CircleAuthProviders>({
    google_enabled: false,
    apple_enabled: false,
    magic_link_enabled: true,
    email_otp_enabled: true,
    passkeys_enabled: true,
    totp_enabled: true,
    password_auth_enabled: true,
    mobile_browser_auth_enabled: true,
  });

  const [tab, setTab] = useState<"magic" | "password">(mode === "signup" ? "password" : "magic");
  const [emailInput, setEmailInput] = useState("");
  const [passwordInput, setPasswordInput] = useState("");
  const [nameInput, setNameInput] = useState("");

  // Magic link / 6-digit OTP
  const [magicSent, setMagicSent] = useState(false);
  const [magicCode, setMagicCode] = useState("");

  // TOTP step-up
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [mfaEmail, setMfaEmail] = useState("");
  const [totpCode, setTotpCode] = useState("");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (mode === "signup") setTab("password");
  }, [mode]);

  useEffect(() => {
    circleApi
      .getAuthProviders()
      .then((p) => {
        setProviders(p);
        if (!p.magic_link_enabled) setTab("password");
      })
      .catch(() => {});

    if (typeof window !== "undefined") {
      const params = new URLSearchParams(window.location.search);
      const oauthErr = params.get("oauth_error");
      if (oauthErr) {
        setError(`Sign-in was canceled or failed (${oauthErr}). Please try again.`);
      }
      const magicTok = params.get("magic_token");
      if (magicTok) {
        setBusy(true);
        setNotice("Verifying your sign-in link…");
        circleApi
          .magicVerify({ token: magicTok })
          .then(() => {
            setHubToken("");
            window.dispatchEvent(new Event("meerkat-circle:auth-changed"));
            onAuthenticated();
          })
          .catch((err) => {
            setNotice(null);
            setError(err instanceof Error ? err.message : "Magic link expired or invalid.");
          })
          .finally(() => setBusy(false));
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function completeAuth() {
    setHubToken("");
    window.dispatchEvent(new Event("meerkat-circle:auth-changed"));
    onAuthenticated();
  }

  function oauthHref(provider: "google" | "apple") {
    const qs = new URLSearchParams();
    if (mobileState) {
      qs.set("mobile_state", mobileState);
    } else {
      qs.set("return_to", "/");
    }
    return `/api/v1/auth/oauth/${provider}/start?${qs.toString()}`;
  }

  async function handlePasskey() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const { challenge_id, options } = await circleApi.passkeyLoginOptions(
        emailInput.trim() || undefined,
      );
      const assertion = await startAuthentication({
        optionsJSON: options as unknown as Parameters<typeof startAuthentication>[0]["optionsJSON"],
      });
      await circleApi.passkeyLoginVerify(
        challenge_id,
        assertion as unknown as Record<string, unknown>,
      );
      completeAuth();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Passkey sign-in was dismissed or failed.",
      );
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
      await circleApi.magicStart(emailInput.trim(), mobileState);
      setMagicSent(true);
      setNotice(`Sent a 6-digit code and 1-click sign-in link to ${emailInput.trim()}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send sign-in email.");
    } finally {
      setBusy(false);
    }
  }

  async function handleMagicVerify(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await circleApi.magicVerify({
        email: emailInput.trim(),
        code: magicCode.trim(),
      });
      completeAuth();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid or expired 6-digit code.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePasswordAuth(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      if (mode === "signup") {
        await circleApi.registerWithPassword(
          emailInput.trim(),
          passwordInput,
          nameInput.trim() || undefined,
        );
        setPasswordInput("");
        completeAuth();
      } else {
        const res = await circleApi.loginWithPassword(emailInput.trim(), passwordInput);
        if (isMfaChallenge(res)) {
          setMfaToken(res.mfa_token);
          setMfaEmail(res.email);
          setTotpCode("");
          setPasswordInput("");
          return;
        }
        setPasswordInput("");
        completeAuth();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTotpVerify(e: React.FormEvent) {
    e.preventDefault();
    if (!mfaToken) return;
    setBusy(true);
    setError(null);
    try {
      await circleApi.totpVerify(mfaToken, totpCode.trim());
      setMfaToken(null);
      setTotpCode("");
      completeAuth();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid authenticator or recovery code.");
    } finally {
      setBusy(false);
    }
  }

  if (mfaToken) {
    return (
      <form onSubmit={handleTotpVerify} className="space-y-3.5">
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-200">
          <div className="flex items-center gap-2 font-semibold text-emerald-300">
            <ShieldCheck className="h-4 w-4" />
            Two-Factor Authentication
          </div>
          <p className="mt-1 text-emerald-200/80">
            Enter your 6-digit authenticator code (or recovery code) for <strong>{mfaEmail}</strong>.
          </p>
        </div>
        <input
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          required
          value={totpCode}
          onChange={(e) => setTotpCode(e.target.value)}
          placeholder="123456 or ABCD-EFGH"
          className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
        />
        {error && (
          <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
            {error}
          </p>
        )}
        <div className="flex gap-2">
          <button
            type="submit"
            disabled={busy}
            className="flex-1 rounded-xl bg-emerald-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
          >
            {busy ? "Verifying…" : "Verify & Sign In"}
          </button>
          <button
            type="button"
            onClick={() => {
              setMfaToken(null);
              setError(null);
            }}
            className="rounded-xl border border-slate-700 px-3 py-2.5 text-xs text-slate-300 hover:bg-slate-800"
          >
            Back
          </button>
        </div>
      </form>
    );
  }

  const showQuick =
    providers.google_enabled || providers.apple_enabled || providers.passkeys_enabled;

  return (
    <div className="space-y-4">
      {showQuick && (
        <div className="space-y-2">
          {providers.google_enabled && (
            <a
              href={oauthHref("google")}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-700 bg-[#070b14] px-4 py-2.5 text-sm font-medium text-white transition hover:border-slate-500 hover:bg-slate-900"
            >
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
            </a>
          )}
          {providers.apple_enabled && (
            <a
              href={oauthHref("apple")}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-700 bg-[#070b14] px-4 py-2.5 text-sm font-medium text-white transition hover:border-slate-500 hover:bg-slate-900"
            >
              Continue with Apple
            </a>
          )}
          {providers.passkeys_enabled && (
            <button
              type="button"
              disabled={busy}
              onClick={handlePasskey}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-sm font-medium text-emerald-300 transition hover:bg-emerald-500/20 disabled:opacity-60"
            >
              <Fingerprint className="h-4 w-4" />
              Sign in with Passkey
            </button>
          )}
        </div>
      )}

      {providers.magic_link_enabled && (
        <div className="grid grid-cols-2 gap-1 rounded-xl border border-slate-800 bg-[#070b14] p-1 text-xs">
          <button
            type="button"
            onClick={() => {
              setTab("magic");
              setError(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-lg py-1.5 font-medium transition ${
              tab === "magic" ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5 text-emerald-400" />
            Email Code / Magic Link
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("password");
              setError(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-lg py-1.5 font-medium transition ${
              tab === "password" ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Mail className="h-3.5 w-3.5" />
            Password
          </button>
        </div>
      )}

      {notice && (
        <p className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          {notice}
        </p>
      )}
      {error && (
        <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {tab === "magic" && providers.magic_link_enabled ? (
        !magicSent ? (
          <form onSubmit={handleMagicStart} className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-300">
                Email Address
              </label>
              <input
                type="email"
                required
                value={emailInput}
                onChange={(e) => setEmailInput(e.target.value)}
                placeholder="you@example.com"
                className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-xl bg-emerald-500 px-4 py-3 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
            >
              {busy ? "Sending…" : "Email Sign-In Code & Link"}
            </button>
          </form>
        ) : (
          <form onSubmit={handleMagicVerify} className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-300">
                6-Digit Sign-In Code
              </label>
              <input
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                required
                maxLength={8}
                value={magicCode}
                onChange={(e) => setMagicCode(e.target.value)}
                placeholder="123456"
                className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
              />
            </div>
            <div className="flex gap-2">
              <button
                type="submit"
                disabled={busy}
                className="flex-1 rounded-xl bg-emerald-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
              >
                {busy ? "Verifying…" : "Verify & Continue"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setMagicSent(false);
                  setMagicCode("");
                  setNotice(null);
                  setError(null);
                }}
                className="rounded-xl border border-slate-700 px-3 py-2.5 text-xs text-slate-300 hover:bg-slate-800"
              >
                Back
              </button>
            </div>
          </form>
        )
      ) : (
        <form onSubmit={handlePasswordAuth} className="space-y-3.5">
          {mode === "signup" && (
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-300">
                Your Name
              </label>
              <input
                type="text"
                value={nameInput}
                onChange={(e) => setNameInput(e.target.value)}
                placeholder="e.g. Maya Rivera"
                className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
              />
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">
              Email Address
            </label>
            <input
              type="email"
              required
              value={emailInput}
              onChange={(e) => setEmailInput(e.target.value)}
              placeholder="you@example.com"
              className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">
              Password
            </label>
            <input
              type="password"
              required
              minLength={mode === "signup" ? 8 : 1}
              value={passwordInput}
              onChange={(e) => setPasswordInput(e.target.value)}
              placeholder={mode === "signup" ? "At least 8 characters" : "••••••••"}
              className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            disabled={busy}
            className="w-full rounded-xl bg-emerald-500 px-4 py-3 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
          >
            {busy
              ? "Please wait…"
              : mode === "signup"
                ? "Create Free Account"
                : "Sign In"}
          </button>
        </form>
      )}
    </div>
  );
}
