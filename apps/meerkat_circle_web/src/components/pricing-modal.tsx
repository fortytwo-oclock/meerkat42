"use client";

import { useState } from "react";
import { Check, CreditCard, ShieldCheck, Sparkles, Users, X } from "lucide-react";
import {
  circleApi,
  FALLBACK_CIRCLE_PLANS,
  type CirclePlanCatalogItem,
} from "@/lib/circle-api";

export function circleTierRank(tier?: string | null): number {
  const normalized = (tier || "free").trim().toLowerCase();
  if (
    normalized === "extended_circle" ||
    normalized === "team" ||
    normalized === "enterprise" ||
    normalized === "dedicated"
  ) {
    return 2;
  }
  if (normalized === "family_circle" || normalized === "power") {
    return 1;
  }
  return 0;
}

export function PricingCards({
  plans = FALLBACK_CIRCLE_PLANS,
  activeTier = "free",
  circleId,
  isAuthenticated,
  onRequireAuth,
}: {
  plans?: CirclePlanCatalogItem[];
  activeTier?: string;
  circleId?: string;
  isAuthenticated: boolean;
  onRequireAuth?: () => void;
}) {
  const [interval, setInterval] = useState<"month" | "year">("year");
  const [busyTier, setBusyTier] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const currentRank = circleTierRank(activeTier);

  const handleSelect = async (tier: "family_circle" | "extended_circle") => {
    if (circleTierRank(tier) <= currentRank) {
      return;
    }
    if (!isAuthenticated) {
      onRequireAuth?.();
      return;
    }
    setBusyTier(tier);
    setError(null);
    try {
      const res = await circleApi.startCheckout(tier, interval, circleId);
      if (res.url) {
        window.location.href = res.url;
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start checkout.");
    } finally {
      setBusyTier(null);
    }
  };

  return (
    <div className="space-y-5">
      {/* Billing Interval Switcher */}
      <div className="flex flex-col items-center gap-2 sm:flex-row sm:justify-between">
        <div className="inline-flex items-center gap-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
          <ShieldCheck className="h-3.5 w-3.5" />
          Only 1 person pays · Everyone else joins free with a 6-character code
        </div>

        <div className="inline-flex rounded-xl border border-slate-700 bg-[#070b14] p-1">
          <button
            type="button"
            onClick={() => setInterval("month")}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              interval === "month"
                ? "bg-slate-800 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Monthly
          </button>
          <button
            type="button"
            onClick={() => setInterval("year")}
            className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              interval === "year"
                ? "bg-emerald-500 text-slate-950"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Yearly
            <span
              className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
                interval === "year"
                  ? "bg-emerald-950/30 text-emerald-950"
                  : "bg-emerald-500/20 text-emerald-300"
              }`}
            >
              Save 18%
            </span>
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
          {error}
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        {plans.map((plan) => {
          const planRank = circleTierRank(plan.tier);
          const isCurrent = currentRank > 0 && currentRank === planRank;
          const isIncluded = currentRank > planRank;
          const isFamily = plan.tier === "family_circle";
          const isHighlighted = isCurrent || (currentRank === 0 && isFamily);
          const priceDisplay =
            interval === "year" ? plan.yearly_label : plan.monthly_label;
          const subLabel = isCurrent
            ? "Active on your account · covers all circle members"
            : isIncluded
              ? "Already included in your current plan"
              : interval === "year"
                ? `${plan.yearly_effective || ""} · billed annually`
                : currentRank > 0
                  ? "Billed monthly · cancel anytime"
                  : "14-day free trial · cancel anytime";
          const highlights =
            currentRank > 0
              ? plan.highlights.map((h) =>
                  h.replace(/^14-day free trial\s*·\s*/i, ""),
                )
              : plan.highlights;

          return (
            <div
              key={plan.tier}
              className={`relative flex flex-col rounded-2xl border p-5 transition ${
                isHighlighted
                  ? "border-emerald-500/60 bg-gradient-to-b from-emerald-500/10 to-[#0d1321] shadow-lg shadow-emerald-950/30"
                  : "border-slate-700/80 bg-[#0d1321]"
              }`}
            >
              {isCurrent ? (
                <span className="absolute right-4 top-4 inline-flex items-center gap-1 rounded-full bg-emerald-500 px-2.5 py-0.5 text-[11px] font-bold text-slate-950">
                  <Check className="h-3 w-3" />
                  Active Plan
                </span>
              ) : isIncluded ? (
                <span className="absolute right-4 top-4 inline-flex items-center gap-1 rounded-full border border-slate-600/80 bg-slate-800/80 px-2.5 py-0.5 text-[11px] font-semibold text-slate-300">
                  <Check className="h-3 w-3 text-emerald-400" />
                  Included
                </span>
              ) : (
                plan.badge && (
                  <span
                    className={`absolute right-4 top-4 inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                      isFamily
                        ? "bg-emerald-500 text-slate-950"
                        : "border border-indigo-500/30 bg-indigo-500/20 text-indigo-300"
                    }`}
                  >
                    <Sparkles className="h-3 w-3" />
                    {plan.badge}
                  </span>
                )
              )}

              <div className="flex items-center gap-2">
                <Users className="h-5 w-5 text-emerald-400" />
                <h3 className="text-lg font-bold text-white">{plan.title}</h3>
              </div>
              <p className="mt-1 text-xs text-slate-400">{plan.summary}</p>

              <div className="mt-4 flex items-baseline gap-2">
                <span className="text-3xl font-extrabold tracking-tight text-white">
                  {priceDisplay}
                </span>
                <span className="text-xs font-medium text-emerald-400">
                  up to {plan.max_members} people
                </span>
              </div>
              <p className="mt-1 text-[11px] text-slate-400">{subLabel}</p>

              <ul className="mt-5 flex-1 space-y-2.5 text-xs text-slate-200">
                {highlights.map((h) => (
                  <li key={h} className="flex items-start gap-2">
                    <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                    <span>{h}</span>
                  </li>
                ))}
              </ul>

              <button
                type="button"
                disabled={isCurrent || isIncluded || busyTier !== null}
                onClick={() =>
                  handleSelect(plan.tier as "family_circle" | "extended_circle")
                }
                className={`mt-6 flex w-full items-center justify-center gap-2 rounded-xl px-4 py-3 text-sm font-semibold transition ${
                  isCurrent
                    ? "cursor-default border border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                    : isIncluded
                      ? "cursor-default border border-slate-700 bg-slate-800/70 text-slate-300"
                      : isFamily
                        ? "bg-emerald-500 text-slate-950 hover:bg-emerald-400"
                        : "bg-slate-100 text-slate-950 hover:bg-white"
                } disabled:opacity-75`}
              >
                {isCurrent || isIncluded ? (
                  <Check className="h-4 w-4 text-emerald-400" />
                ) : (
                  <CreditCard className="h-4 w-4" />
                )}
                {isCurrent
                  ? "Current Active Plan"
                  : isIncluded
                    ? "Included in Your Plan"
                    : busyTier === plan.tier
                      ? "Opening Stripe Checkout…"
                      : currentRank > 0
                        ? `Upgrade to ${plan.title} — ${priceDisplay}`
                        : `Start 14-Day Free Trial — ${priceDisplay}`}
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function PricingModal({
  plans,
  activeTier,
  circleId,
  isAuthenticated,
  onClose,
}: {
  plans?: CirclePlanCatalogItem[];
  activeTier?: string;
  circleId?: string;
  isAuthenticated: boolean;
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-black/75 p-4 backdrop-blur-sm">
      <div className="my-8 w-full max-w-3xl rounded-2xl border border-slate-700/80 bg-[#090e1a] p-6 shadow-2xl">
        <div className="mb-5 flex items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-bold text-white">
              Simple 1-Payer Circle Plans
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              One subscription covers your entire family or friend group. Invited members always join free.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            aria-label="Close pricing"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <PricingCards
          plans={plans}
          activeTier={activeTier}
          circleId={circleId}
          isAuthenticated={isAuthenticated}
        />
      </div>
    </div>
  );
}
