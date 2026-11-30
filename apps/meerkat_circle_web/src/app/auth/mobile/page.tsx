"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, ExternalLink } from "lucide-react";
import { CircleAuthCard } from "@/components/circle-auth-card";
import { circleApi } from "@/lib/circle-api";

function isSafeRedirect(url: string): boolean {
  const lower = url.trim().toLowerCase();
  return (
    lower.startsWith("meerkatcircle://") ||
    lower.startsWith("meerkat42://") ||
    lower.startsWith("https://") ||
    lower.startsWith("http://localhost") ||
    lower.startsWith("http://127.0.0.1")
  );
}

function MobileAuthContent() {
  const searchParams = useSearchParams();
  const stateParam = (searchParams.get("state") || "").trim();

  const [checkingExisting, setCheckingExisting] = useState(true);
  const [completing, setCompleting] = useState(false);
  const [done, setDone] = useState<{
    email: string;
    tenantName: string;
    redirectUrl: string;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const completedRef = useRef(false);

  const finalizeHandoff = useCallback(async () => {
    if (!stateParam || completedRef.current) return;
    completedRef.current = true;
    setCompleting(true);
    setError(null);
    try {
      const res = await circleApi.completeMobileAuth(stateParam);
      if (!isSafeRedirect(res.redirect_url)) {
        throw new Error("Unexpected mobile callback URL.");
      }
      setDone({
        email: res.email,
        tenantName: res.tenant?.name || "Circle",
        redirectUrl: res.redirect_url,
      });
    } catch (err) {
      completedRef.current = false;
      setError(err instanceof Error ? err.message : "Could not complete Circle sign-in.");
    } finally {
      setCompleting(false);
    }
  }, [stateParam]);

  useEffect(() => {
    if (!stateParam) {
      setCheckingExisting(false);
      return;
    }
    circleApi
      .currentPrincipal()
      .then((me) => {
        if (me?.user_account_id) {
          return finalizeHandoff();
        }
      })
      .catch(() => {})
      .finally(() => setCheckingExisting(false));
  }, [stateParam, finalizeHandoff]);

  useEffect(() => {
    if (!done?.redirectUrl || !isSafeRedirect(done.redirectUrl)) return;
    const timer = setTimeout(() => {
      window.location.href = done.redirectUrl;
    }, 250);
    return () => clearTimeout(timer);
  }, [done]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#070b14] p-4 sm:p-6">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-[#0d1321] p-6 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src="/icons/icon-192.png"
              alt="Meerkat Circle"
              className="h-8 w-8 rounded-lg ring-1 ring-orange-400/30"
            />
            <h1 className="text-lg font-bold text-white">Meerkat Circle Sign-In</h1>
          </div>
          <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
            Mobile App
          </span>
        </div>
        <p className="mb-5 text-xs text-slate-400">
          Sign in with Google, Apple, Passkey, Magic Link / 6-digit code, or password to connect
          your Meerkat Circle app automatically.
        </p>

        {!stateParam ? (
          <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-200">
            Missing sign-in session. Please start sign-in from the Meerkat Circle app.
          </p>
        ) : done ? (
          <div className="space-y-4 py-2 text-center">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-emerald-500/15 text-emerald-400">
              <CheckCircle2 className="h-7 w-7" />
            </div>
            <div className="space-y-1">
              <p className="text-base font-semibold text-white">You&apos;re signed in!</p>
              <p className="text-xs text-slate-400">
                Connected <strong className="text-slate-200">{done.email}</strong>. Returning to Meerkat Circle…
              </p>
            </div>
            <a
              href={done.redirectUrl}
              className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-3 text-sm font-semibold text-slate-950 hover:bg-emerald-400"
            >
              {done.redirectUrl.startsWith("https://") || done.redirectUrl.startsWith("http://")
                ? "Continue to Meerkat Circle"
                : "Open Meerkat Circle App"}
              <ExternalLink className="h-4 w-4" />
            </a>
          </div>
        ) : checkingExisting || completing ? (
          <p className="py-6 text-center text-xs text-slate-400">
            {completing ? "Connecting your Meerkat Circle app…" : "Checking session…"}
          </p>
        ) : (
          <div className="space-y-3">
            {error && (
              <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-200">
                {error}
              </p>
            )}
            <CircleAuthCard
              mode="signin"
              mobileState={stateParam}
              onAuthenticated={() => {
                finalizeHandoff();
              }}
            />
          </div>
        )}
      </div>
    </main>
  );
}

export default function MobileAuthPage() {
  return (
    <Suspense
      fallback={
        <main className="flex min-h-screen items-center justify-center bg-[#070b14] text-sm text-slate-400">
          Loading sign-in…
        </main>
      }
    >
      <MobileAuthContent />
    </Suspense>
  );
}
