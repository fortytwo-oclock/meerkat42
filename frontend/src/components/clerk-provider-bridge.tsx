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
import { api, getAdminToken, setAdminToken } from "@/lib/api";

export const CLERK_PUBLISHABLE_KEY =
  process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY || "";

export const isClerkEnabled = Boolean(CLERK_PUBLISHABLE_KEY);

const clerkDarkAppearance = {
  theme: dark,
  variables: {
    colorPrimary: "#10b981",
    colorPrimaryForeground: "#042f2e",
    colorBackground: "#0d1321",
    colorForeground: "#f8fafc",
    colorMuted: "#1e293b",
    colorMutedForeground: "#cbd5e1",
    colorNeutral: "#e2e8f0",
    colorInput: "#070b14",
    colorInputForeground: "#f8fafc",
    colorBorder: "#334155",
    colorDanger: "#f87171",
    borderRadius: "0.5rem",
  },
  elements: {
    card: "bg-[#0d1321] border border-slate-700/80 shadow-xl",
    modalContent: "bg-[#0d1321] text-slate-50 border border-slate-700",
    navbar: "bg-[#090e1a] border-r border-slate-800 text-slate-100",
    navbarButton: "text-slate-200 hover:text-white hover:bg-slate-800/80",
    pageScrollBox: "bg-[#0d1321] text-slate-50",
    profileSectionTitleText: "text-slate-100 font-semibold",
    profileSectionContent: "text-slate-200",
    profileSectionPrimaryButton: "text-emerald-400 hover:text-emerald-300",
    accordionTriggerButton: "text-slate-100 hover:bg-slate-800/70",
    badge: "bg-slate-800 text-slate-100 border border-slate-700",
    userButtonPopoverCard: "bg-[#0d1321] border border-slate-700 text-slate-50",
    userButtonPopoverActionButton: "text-slate-100 hover:bg-slate-800",
    userButtonPopoverActionButtonText: "text-slate-100",
    userButtonPopoverActionButtonIcon: "text-slate-300",
    userButtonPopoverFooter: "bg-[#090e1a] border-t border-slate-800",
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
    dividerText: "text-slate-300",
    dividerLine: "bg-slate-700",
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
      afterSignOutUrl="/login"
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
        appearance={clerkDarkAppearance}
        userProfileProps={{ appearance: clerkDarkAppearance }}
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
