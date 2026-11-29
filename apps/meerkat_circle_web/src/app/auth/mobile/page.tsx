"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, Compass, ExternalLink } from "lucide-react";
import {
  ClerkMobileCircleAuthBridge,
  isClerkEnabled,
} from "@/components/clerk-bridge";

function MobileAuthContent() {
  const searchParams = useSearchParams();
  const stateParam = (searchParams.get("state") || "").trim();
  const [done, setDone] = useState<{
    email: string;
    tenantName: string;
    redirectUrl: string;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleCompleted = useCallback(
    (info: { email: string; tenantName: string; redirectUrl: string }) => {
      setError(null);
      setDone(info);
    },
    [],
  );

  const handleError = useCallback((msg: string) => {
    setError(msg);
  }, []);

  useEffect(() => {
    if (!done?.redirectUrl) return;
    const timer = setTimeout(() => {
      window.location.href = done.redirectUrl;
    }, 250);
    return () => clearTimeout(timer);
  }, [done]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#070b14] p-4 sm:p-6">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-[#0d1321] p-6 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Compass className="h-5 w-5 text-emerald-400" />
            <h1 className="text-lg font-bold text-white">Meerkat Circle Sign-In</h1>
          </div>
          <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
            Mobile App
          </span>
        </div>
        <p className="mb-5 text-xs text-slate-400">
          Sign in with your OpenMeerkat account (clerk.openmeerkat.com) to connect your Meerkat Circle app automatically.
        </p>

        {!stateParam ? (
          <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-200">
            Missing sign-in session. Please start sign-in from the Meerkat Circle app.
          </p>
        ) : !isClerkEnabled ? (
          <p className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
            Clerk sign-in is not configured on this host. Use Email &amp; Password inside the Meerkat Circle app.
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
        ) : (
          <div className="space-y-3">
            {error && (
              <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-3.5 py-2 text-xs text-red-200">
                {error}
              </p>
            )}
            <ClerkMobileCircleAuthBridge
              stateParam={stateParam}
              onCompleted={handleCompleted}
              onError={handleError}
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
