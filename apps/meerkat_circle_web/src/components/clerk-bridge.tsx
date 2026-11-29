"use client";

import { useEffect, useRef } from "react";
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
  if (!isClerkEnabled) {
    return <>{children}</>;
  }
  return (
    <ClerkProvider
      publishableKey={CLERK_PUBLISHABLE_KEY}
      appearance={clerkAppearance}
      signInFallbackRedirectUrl="/"
      signUpFallbackRedirectUrl="/"
      afterSignOutUrl="/"
    >
      <ClerkToHubBridge />
      {children}
    </ClerkProvider>
  );
}

export function ClerkCircleSignIn({ mode = "signin" }: { mode?: "signin" | "signup" }) {
  if (!isClerkEnabled) return null;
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

export function ClerkAccountMenu({ onLocalSignOut }: { onLocalSignOut: () => void }) {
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

export function ClerkMobileCircleAuthBridge({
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
