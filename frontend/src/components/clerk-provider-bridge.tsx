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
import { api, getAdminToken, setAdminToken } from "@/lib/api";

export const CLERK_PUBLISHABLE_KEY =
  process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY || "";

export const isClerkEnabled = Boolean(CLERK_PUBLISHABLE_KEY);

const clerkDarkAppearance = {
  variables: {
    colorPrimary: "#10b981",
    colorBackground: "#0d1321",
    colorInputBackground: "#070b14",
    colorInputText: "#f8fafc",
    colorText: "#f8fafc",
    colorTextSecondary: "#94a3b8",
    borderRadius: "0.5rem",
  },
  elements: {
    card: "bg-card border border-border shadow-none",
    headerTitle: "text-foreground",
    headerSubtitle: "text-muted-foreground",
    socialButtonsBlockButton:
      "bg-background border border-border text-foreground hover:bg-muted",
    formFieldInput:
      "bg-background border-border text-foreground",
    footerActionLink: "text-primary hover:text-primary/80",
  },
};

function ClerkHubSessionBridge() {
  const { isLoaded, isSignedIn, userId, getToken } = useAuth();
  const syncedUserRef = useRef<string | null>(null);
  const syncingRef = useRef(false);

  useEffect(() => {
    if (!isLoaded) return;

    if (!isSignedIn || !userId) {
      if (syncedUserRef.current) {
        syncedUserRef.current = null;
        setAdminToken("");
        window.dispatchEvent(new Event("meerkat:auth-changed"));
      }
      return;
    }

    // Already exchanged for this Clerk user and a Hub token is present
    if (syncedUserRef.current === userId && getAdminToken()) {
      return;
    }
    if (syncingRef.current) return;

    let cancelled = false;
    syncingRef.current = true;
    (async () => {
      try {
        const jwt = await getToken();
        if (!jwt || cancelled) return;
        const res = await api.exchangeClerkSession(jwt);
        if (cancelled) return;
        setAdminToken(res.token);
        syncedUserRef.current = userId;
        window.dispatchEvent(new Event("meerkat:auth-changed"));
      } catch (err) {
        console.error("Clerk -> Hub session exchange failed:", err);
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

export function OptionalClerkProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  if (!isClerkEnabled) {
    return <>{children}</>;
  }
  return (
    <ClerkProvider
      publishableKey={CLERK_PUBLISHABLE_KEY}
      appearance={clerkDarkAppearance}
      signInUrl="/login"
      signUpUrl="/signup"
      signInFallbackRedirectUrl="/portal"
      signUpFallbackRedirectUrl="/portal"
    >
      <ClerkHubSessionBridge />
      {children}
    </ClerkProvider>
  );
}

export function ClerkSignInWidget() {
  if (!isClerkEnabled) return null;
  return (
    <div className="flex justify-center">
      <SignIn
        routing="hash"
        signUpUrl="/signup"
        fallbackRedirectUrl="/portal"
        appearance={clerkDarkAppearance}
      />
    </div>
  );
}

export function ClerkSignUpWidget() {
  if (!isClerkEnabled) return null;
  return (
    <div className="flex justify-center">
      <SignUp
        routing="hash"
        signInUrl="/login"
        fallbackRedirectUrl="/portal"
        appearance={clerkDarkAppearance}
      />
    </div>
  );
}

export function ClerkNavControls({
  onLocalSignOut,
}: {
  onLocalSignOut: () => void;
}) {
  const { isSignedIn } = useAuth();
  const { signOut } = useClerk();

  if (!isSignedIn) {
    return (
      <button
        type="button"
        onClick={onLocalSignOut}
        className="rounded px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
      >
        Sign out
      </button>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <UserButton
        afterSignOutUrl="/login"
        appearance={clerkDarkAppearance}
      />
      <button
        type="button"
        onClick={async () => {
          setAdminToken("");
          await signOut({ redirectUrl: "/login" });
          onLocalSignOut();
        }}
        className="rounded px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
      >
        Sign out
      </button>
    </div>
  );
}
