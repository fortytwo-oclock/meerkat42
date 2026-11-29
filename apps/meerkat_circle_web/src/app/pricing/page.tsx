"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowLeft, Compass } from "lucide-react";
import {
  circleApi,
  FALLBACK_CIRCLE_PLANS,
  getHubToken,
  type CirclePlanCatalogItem,
} from "@/lib/circle-api";
import { PricingCards } from "@/components/pricing-modal";

export default function PricingPage() {
  const [plans, setPlans] = useState<CirclePlanCatalogItem[]>(FALLBACK_CIRCLE_PLANS);
  const [isAuthed, setIsAuthed] = useState(false);
  const [activeTier, setActiveTier] = useState<string>("free");

  useEffect(() => {
    circleApi
      .getPlans()
      .then((res) => {
        if (res.plans?.length) setPlans(res.plans);
      })
      .catch(() => {});

    const syncAuthAndTier = () => {
      const authed = Boolean(getHubToken());
      setIsAuthed(authed);
      if (!authed) {
        setActiveTier("free");
        return;
      }
      circleApi
        .listCircles()
        .then((res) => {
          const ownTier = res.me?.plan?.tier || "free";
          const ownedCircleTier =
            res.circles?.find((c) => c.is_payer)?.plan?.tier || "free";
          setActiveTier(
            ownedCircleTier === "extended_circle" || ownTier === "extended_circle"
              ? "extended_circle"
              : ownedCircleTier === "family_circle" || ownTier === "family_circle"
                ? "family_circle"
                : ownTier,
          );
        })
        .catch(() => {});
    };

    syncAuthAndTier();
    window.addEventListener("meerkat-circle:auth-changed", syncAuthAndTier);
    return () => {
      window.removeEventListener("meerkat-circle:auth-changed", syncAuthAndTier);
    };
  }, []);

  return (
    <main className="min-h-screen bg-[#070b14] px-6 py-8 text-slate-50">
      <div className="mx-auto max-w-4xl space-y-8">
        <header className="flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2 text-sm font-bold text-white">
            <Compass className="h-5 w-5 text-emerald-400" />
            Meerkat Circle
          </Link>
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800 hover:text-white"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Map
          </Link>
        </header>

        <div className="text-center">
          <h1 className="text-3xl font-extrabold tracking-tight text-white sm:text-4xl">
            1-Payer Friends &amp; Family Pricing
          </h1>
          <p className="mx-auto mt-2 max-w-2xl text-sm text-slate-400">
            One subscription unlocks your whole circle. Share your 6-character invite code and
            everyone else joins completely free — forever.
          </p>
        </div>

        <PricingCards
          plans={plans}
          activeTier={activeTier}
          isAuthenticated={isAuthed}
          onRequireAuth={() => {
            window.location.href = "/";
          }}
        />

        <footer className="flex flex-wrap items-center justify-between gap-4 border-t border-slate-800 pt-6 text-xs text-slate-500">
          <span>Only 1 person pays · We never sell or share your location</span>
          <div className="flex items-center gap-4">
            <Link href="/privacy" className="hover:text-emerald-400">
              Privacy Policy
            </Link>
            <Link href="/terms" className="hover:text-emerald-400">
              Terms of Service
            </Link>
          </div>
        </footer>
      </div>
    </main>
  );
}
