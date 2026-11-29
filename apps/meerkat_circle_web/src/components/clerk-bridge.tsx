"use client";

import { createContext, useContext, useEffect, useRef, useState } from "react";
import {
  ClerkProvider,
  SignIn,
  SignUp,
  UserButton,
  useAuth,
  useClerk,
} from "@clerk/nextjs";
import { dark } from "@clerk/ui/themes";
import { circleApi, getHubToken, setHubToken } from "@/lib/circle-api";

export const CLERK_PUBLISHABLE_KEY =
  process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY || "";

export const isClerkEnabled = Boolean(CLERK_PUBLISHABLE_KEY);

const SSO_POLL_STORAGE_KEY = "omk_circle_sso_poll";
const ClerkActiveContext = createContext(false);

function isFirstPartyClerkHostname(hostname: string): boolean {
  const h = hostname.trim().toLowerCase();
  return (
    h === "openmeerkat.com" ||
    h.endsWith(".openmeerkat.com") ||
    h === "localhost" ||
    h === "127.0.0.1"
  );
}

const clerkAppearance = {
  theme: dark,
  variables: {
    colorPrimary: "#10b981",
    colorPrimaryForeground: "#022c22",
    colorBackground: "#0d1321",
    colorForeground: "#f8fafc",
    colorMuted: "#1e293b",
    colorMutedForeground: "#cbd5e1",
    colorInput: "#070b14",
    colorInputForeground: "#f8fafc",
    colorBorder: "#334155",
    colorDanger: "#f87171",
    borderRadius: "0.75rem",
  },
  elements: {
    card: "bg-[#0d1321] border border-slate-700/80 shadow-2xl",
    headerTitle: "text-slate-50",
    headerSubtitle: "text-slate-300",
    socialButtonsBlockButton:
      "bg-[#070b14] border border-slate-700 text-slate-100 hover:bg-slate-800",
    socialButtonsBlockButtonText: "text-slate-100",
    formFieldLabel: "text-slate-200",
    formFieldInput:
      "bg-[#070b14] border border-slate-700 text-slate-50 placeholder:text-slate-400",
    footerActionText: "text-slate-300",
    footerActionLink: "text-emerald-400 hover:text-emerald-300",
  },
};

function WebSsoReturnHandler() {
  const handledRef = useRef(false);

  useEffect(() => {
    if (handledRef.current || typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const authState = (params.get("auth_state") || "").trim();
    if (!authState) return;

    const pollToken = (window.sessionStorage.getItem(SSO_POLL_STORAGE_KEY) || "").trim();
    handledRef.current = true;
    params.delete("auth_state");
    const cleanSearch = params.toString();
    const cleanUrl = `${window.location.pathname}${cleanSearch ? `?${cleanSearch}` : ""}${window.location.hash}`;
    window.history.replaceState({}, "", cleanUrl);

    if (!pollToken) return;
    window.sessionStorage.removeItem(SSO_POLL_STORAGE_KEY);

    (async () => {
      try {
        const res = await fetch("/api/v1/auth/mobile/poll", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ state: authState, poll_token: pollToken }),
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.status === "completed" && data.token) {
          setHubToken(data.token);
          window.dispatchEvent(new Event("meerkat-circle:auth-changed"));
        }
      } catch (err) {
        console.error("Meerkat Circle SSO redemption failed:", err);
      }
    })();
  }, []);

  return null;
}

function ClerkToHubBridge() {
  const { isLoaded, isSignedIn, userId, getToken } = useAuth();
  const syncedUserRef = useRef<string | null>(null);
  const syncingRef = useRef(false);

  useEffect(() => {
    if (!isLoaded) return;
    if (!isSignedIn || !userId) {
      if (syncedUserRef.current) {
        syncedUserRef.current = null;
        setHubToken("");
        window.dispatchEvent(new Event("meerkat-circle:auth-changed"));
      }
      return;
    }
    if (syncedUserRef.current === userId && getHubToken()) return;
    if (syncingRef.current) return;

    let cancelled = false;
    syncingRef.current = true;
    (async () => {
      try {
        const jwt = await getToken();
        if (!jwt || cancelled) return;
        const res = await circleApi.exchangeClerkSession(jwt);
        if (cancelled) return;
        setHubToken(res.token);
        syncedUserRef.current = userId;
        window.dispatchEvent(new Event("meerkat-circle:auth-changed"));
      } catch (err) {
        console.error("Clerk -> Hub exchange failed:", err);
      } finally {
        syncingRef.current = false;
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [isLoaded, isSignedIn, userId, getToken]);

  return null;
}

export function CircleClerkProvider({ children }: { children: React.ReactNode }) {
  const [useDirectClerk, setUseDirectClerk] = useState(false);

  useEffect(() => {
    if (!isClerkEnabled || typeof window === "undefined") return;
    if (isFirstPartyClerkHostname(window.location.hostname)) {
      setUseDirectClerk(true);
    }
  }, []);

  if (!isClerkEnabled || !useDirectClerk) {
    return (
      <ClerkActiveContext.Provider value={false}>
        <WebSsoReturnHandler />
        {children}
      </ClerkActiveContext.Provider>
    );
  }
  return (
    <ClerkActiveContext.Provider value={true}>
      <ClerkProvider
        publishableKey={CLERK_PUBLISHABLE_KEY}
        appearance={clerkAppearance}
        signInFallbackRedirectUrl="/"
        signUpFallbackRedirectUrl="/"
        afterSignOutUrl="/"
      >
        <WebSsoReturnHandler />
        <ClerkToHubBridge />
        {children}
      </ClerkProvider>
    </ClerkActiveContext.Provider>
  );
}

export function ClerkCircleSignIn({ mode = "signin" }: { mode?: "signin" | "signup" }) {
  const clerkActive = useContext(ClerkActiveContext);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (!isClerkEnabled) return null;

  if (!clerkActive) {
    const startWebSso = async () => {
      setBusy(true);
      setErr(null);
      try {
        const returnUrl = `${window.location.origin}${window.location.pathname}`;
        const res = await fetch("/api/v1/auth/mobile/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            app: "circle",
            platform: "web",
            device_name: "Meerkat Circle Web",
            web_return_url: returnUrl,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.auth_url || !data.poll_token) {
          throw new Error(data.detail || "Could not start sign-in. Try Email & Password below.");
        }
        window.sessionStorage.setItem(SSO_POLL_STORAGE_KEY, data.poll_token);
        window.location.href = data.auth_url;
      } catch (e) {
        setErr(e instanceof Error ? e.message : "Could not start sign-in.");
        setBusy(false);
      }
    };

    return (
      <div className="space-y-3 rounded-2xl border border-slate-700/80 bg-[#0d1321] p-5 text-center shadow-xl">
        <p className="text-sm font-semibold text-white">
          {mode === "signup" ? "Create your Meerkat Circle account" : "Sign in to Meerkat Circle"}
        </p>
        <p className="text-xs text-slate-400">
          Use Google, Apple, GitHub, or your existing OpenMeerkat account — one account works everywhere.
        </p>
        {err && (
          <p className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-200">
            {err}
          </p>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={startWebSso}
          className="w-full rounded-xl bg-emerald-500 px-4 py-3 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
        >
          {busy
            ? "Connecting to OpenMeerkat Sign-In…"
            : mode === "signup"
              ? "Continue with Google, Apple, or OpenMeerkat"
              : "Sign in with Google, Apple, or OpenMeerkat"}
        </button>
      </div>
    );
  }

  if (mode === "signup") {
    return (
      <div className="flex justify-center">
        <SignUp routing="hash" fallbackRedirectUrl="/" appearance={clerkAppearance} />
      </div>
    );
  }
  return (
    <div className="flex justify-center">
      <SignIn routing="hash" fallbackRedirectUrl="/" appearance={clerkAppearance} />
    </div>
  );
}

function ClerkActiveAccountMenu({ onLocalSignOut }: { onLocalSignOut: () => void }) {
  const { isSignedIn } = useAuth();
  const { signOut } = useClerk();

  if (!isSignedIn) {
    return (
      <button
        type="button"
        onClick={onLocalSignOut}
        className="rounded-lg border border-slate-700/80 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:bg-slate-800 hover:text-white"
      >
        Sign out
      </button>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <UserButton appearance={clerkAppearance} />
      <button
        type="button"
        onClick={async () => {
          setHubToken("");
          await signOut({ redirectUrl: "/" });
          onLocalSignOut();
        }}
        className="rounded-lg border border-slate-700/80 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:bg-slate-800 hover:text-white"
      >
        Sign out
      </button>
    </div>
  );
}

export function ClerkAccountMenu({ onLocalSignOut }: { onLocalSignOut: () => void }) {
  const clerkActive = useContext(ClerkActiveContext);
  if (!clerkActive) {
    return (
      <button
        type="button"
        onClick={onLocalSignOut}
        className="rounded-lg border border-slate-700/80 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:bg-slate-800 hover:text-white"
      >
        Sign out
      </button>
    );
  }
  return <ClerkActiveAccountMenu onLocalSignOut={onLocalSignOut} />;
}

function ClerkActiveMobileCircleAuthBridge({
  stateParam,
  onCompleted,
  onError,
}: {
  stateParam: string;
  onCompleted: (info: { email: string; tenantName: string; redirectUrl: string }) => void;
  onError: (msg: string) => void;
}) {
  const { isLoaded, isSignedIn, getToken } = useAuth();
  const { signOut } = useClerk();
  const completedRef = useRef(false);

  useEffect(() => {
    if (!isLoaded || !isSignedIn || !stateParam || completedRef.current) return;
    completedRef.current = true;

    let cancelled = false;
    (async () => {
      try {
        const jwt = await getToken();
        if (!jwt) {
          throw new Error("Could not obtain a Clerk session token. Please sign in again.");
        }
        const res = await fetch("/api/v1/auth/mobile/complete", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${jwt}`,
          },
          body: JSON.stringify({ state: stateParam, clerk_token: jwt }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || `Sign-in handoff failed (${res.status}).`);
        }
        if (cancelled) return;
        onCompleted({
          email: data.email || "",
          tenantName: data.tenant?.name || "Meerkat Circle",
          redirectUrl:
            data.redirect_url ||
            `meerkatcircle://auth?state=${encodeURIComponent(stateParam)}`,
        });
      } catch (err) {
        if (!cancelled) {
          completedRef.current = false;
          onError(err instanceof Error ? err.message : "Unable to finish sign-in.");
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [isLoaded, isSignedIn, stateParam, getToken, onCompleted, onError]);

  if (!isLoaded) {
    return (
      <div className="py-8 text-center text-sm text-slate-400">
        Connecting to OpenMeerkat Account (clerk.openmeerkat.com)…
      </div>
    );
  }

  if (isSignedIn) {
    return (
      <div className="space-y-4 py-6 text-center">
        <p className="text-sm text-slate-300">
          Completing sign-in and returning to your Meerkat Circle app…
        </p>
        <button
          type="button"
          onClick={async () => {
            completedRef.current = false;
            await signOut();
          }}
          className="text-xs text-slate-400 underline hover:text-slate-200"
        >
          Use a different account
        </button>
      </div>
    );
  }

  return (
    <div className="flex justify-center">
      <SignIn
        routing="hash"
        fallbackRedirectUrl={`/auth/mobile?state=${encodeURIComponent(stateParam)}&app=circle`}
        appearance={clerkAppearance}
      />
    </div>
  );
}

export function ClerkMobileCircleAuthBridge(props: {
  stateParam: string;
  onCompleted: (info: { email: string; tenantName: string; redirectUrl: string }) => void;
  onError: (msg: string) => void;
}) {
  const clerkActive = useContext(ClerkActiveContext);
  if (!clerkActive) {
    return (
      <div className="py-8 text-center text-sm text-slate-400">
        Connecting to OpenMeerkat Account (clerk.openmeerkat.com)…
      </div>
    );
  }
  return <ClerkActiveMobileCircleAuthBridge {...props} />;
}
