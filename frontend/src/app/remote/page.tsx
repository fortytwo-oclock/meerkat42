"use client";

import { RemoteConsoleEmbed } from "@/components/remote-console-embed";

export default function RemoteConsolePage() {
  return (
    <main className="mx-auto max-w-[1600px] space-y-4 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Remote Console</h1>
          <p className="text-xs text-muted-foreground">
            Full tenant-isolated MeshCentral workspace — automatic SSO, Remote Desktop, Web Terminal, File Transfer, and
            Agent Downloads.
          </p>
        </div>
      </div>
      <RemoteConsoleEmbed fullPage />
    </main>
  );
}
