"use client";

import { useState } from "react";
import { Check, Copy, Link2, RefreshCw, Share2, Sparkles, Users, X } from "lucide-react";
import type { CircleDetail } from "@/lib/circle-api";

export function InviteModal({
  circle,
  onClose,
  onRotateCode,
  onOpenPricing,
}: {
  circle: CircleDetail;
  onClose: () => void;
  onRotateCode: () => Promise<void>;
  onOpenPricing: () => void;
}) {
  const [copiedCode, setCopiedCode] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [rotating, setRotating] = useState(false);

  const formattedCode = `${circle.invite_code.slice(0, 3)} · ${circle.invite_code.slice(3)}`;
  const shareUrl =
    typeof window !== "undefined"
      ? `${window.location.origin}/join?code=${circle.invite_code}`
      : `/join?code=${circle.invite_code}`;

  const copyCode = async () => {
    await navigator.clipboard?.writeText(circle.invite_code);
    setCopiedCode(true);
    setTimeout(() => setCopiedCode(false), 2000);
  };

  const copyLink = async () => {
    await navigator.clipboard?.writeText(shareUrl);
    setCopiedLink(true);
    setTimeout(() => setCopiedLink(false), 2000);
  };

  const nativeShare = async () => {
    if (typeof navigator !== "undefined" && navigator.share) {
      try {
        await navigator.share({
          title: `Join ${circle.name} on Meerkat Circle`,
          text: `Join our private "${circle.name}" location circle for free! Use invite code ${circle.invite_code}:`,
          url: shareUrl,
        });
      } catch {
        // User cancelled share sheet
      }
    } else {
      await copyLink();
    }
  };

  const handleRotate = async () => {
    setRotating(true);
    try {
      await onRotateCode();
    } finally {
      setRotating(false);
    }
  };

  const seatPct = Math.min(100, Math.round((circle.member_count / Math.max(1, circle.max_members)) * 100));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="w-full max-w-md rounded-2xl border border-slate-700/80 bg-[#0d1321] p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
              <Sparkles className="h-3 w-3" /> 1-Payer Circle · Everyone Else Joins Free
            </span>
            <h2 className="mt-2 text-lg font-bold text-white">
              Invite to {circle.name}
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Share this 6-character code. Invited friends &amp; family never pay a cent.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            aria-label="Close invite modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Giant 6-character invite code */}
        <div className="mt-5 rounded-2xl border border-emerald-500/30 bg-[#070b14] p-5 text-center">
          <p className="text-[11px] font-medium uppercase tracking-widest text-slate-400">
            6-Character Circle Code
          </p>
          <p className="mt-2 font-mono text-4xl font-extrabold tracking-[0.22em] text-emerald-400">
            {formattedCode}
          </p>
          <div className="mt-4 flex gap-2">
            <button
              type="button"
              onClick={copyCode}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-emerald-500 px-3 py-2.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400"
            >
              {copiedCode ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
              {copiedCode ? "Code Copied!" : "Copy Code"}
            </button>
            <button
              type="button"
              onClick={copyLink}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2.5 text-xs font-semibold text-slate-100 transition hover:bg-slate-800"
            >
              {copiedLink ? <Check className="h-4 w-4 text-emerald-400" /> : <Link2 className="h-4 w-4" />}
              {copiedLink ? "Link Copied!" : "Copy Link"}
            </button>
          </div>
          <button
            type="button"
            onClick={nativeShare}
            className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-800 bg-slate-900/60 px-3 py-2 text-xs font-medium text-slate-300 transition hover:bg-slate-800 hover:text-white"
          >
            <Share2 className="h-3.5 w-3.5" />
            Share via Messages / AirDrop / Email
          </button>
        </div>

        {/* Seat counter */}
        <div className="mt-4 rounded-xl border border-slate-800 bg-slate-900/50 p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="flex items-center gap-1.5 font-medium text-slate-200">
              <Users className="h-3.5 w-3.5 text-emerald-400" />
              {circle.member_count} of {circle.max_members} people
            </span>
            <span className="text-slate-400">
              {circle.seats_remaining > 0
                ? `${circle.seats_remaining} free seat${circle.seats_remaining === 1 ? "" : "s"} left`
                : "Circle full"}
            </span>
          </div>
          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className={`h-full rounded-full transition-all ${
                circle.is_full ? "bg-amber-400" : "bg-emerald-500"
              }`}
              style={{ width: `${seatPct}%` }}
            />
          </div>
          {circle.is_payer && circle.max_members < 15 && (
            <div className="mt-2.5 flex items-center justify-between">
              <span className="text-[11px] text-slate-400">
                Plan: <strong className="text-slate-200">{circle.plan.title}</strong>
              </span>
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onOpenPricing();
                }}
                className="text-[11px] font-semibold text-emerald-400 hover:text-emerald-300"
              >
                Need up to {circle.max_members < 6 ? "6 or 15" : "15"} seats? Upgrade →
              </button>
            </div>
          )}
        </div>

        {circle.is_payer && (
          <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3">
            <span className="text-[11px] text-slate-500">
              Rotating generates a new code without removing members.
            </span>
            <button
              type="button"
              onClick={handleRotate}
              disabled={rotating}
              className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium text-slate-300 hover:bg-slate-800 hover:text-white disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${rotating ? "animate-spin" : ""}`} />
              Rotate code
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
