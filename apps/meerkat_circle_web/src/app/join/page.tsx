"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { CircleShell } from "@/components/circle-shell";

function JoinContent() {
  const params = useSearchParams();
  const code = (params.get("code") || "").trim().toUpperCase();
  return <CircleShell initialInviteCode={code} />;
}

export default function JoinPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-[#070b14] text-sm text-slate-400">
          Loading circle invite…
        </div>
      }
    >
      <JoinContent />
    </Suspense>
  );
}
