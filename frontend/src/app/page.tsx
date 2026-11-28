"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { FleetMatrix } from "@/components/fleet-matrix";
import { AlertsPanel } from "@/components/alerts-panel";
import { LicenseModal } from "@/components/license-modal";
import { AddDeviceModal } from "@/components/add-device-modal";
import {
  api,
  type AlertEvent,
  type Branding,
  type DeviceClass,
  type Group,
  type LicenseInfo,
} from "@/lib/api";

const DEVICE_TABS: { key: DeviceClass | undefined; label: string }[] = [
  { key: undefined, label: "All devices" },
  { key: "server", label: "Servers" },
  { key: "workstation", label: "Workstations" },
  { key: "mobile", label: "Mobile" },
  { key: "iot", label: "IoT" },
];

export default function DashboardPage() {
  const [groups, setGroups] = useState<Group[]>([]);
  const [active, setActive] = useState<string | undefined>(undefined);
  const [deviceClass, setDeviceClass] = useState<DeviceClass | undefined>(undefined);
  const [alerts, setAlerts] = useState<AlertEvent[]>([]);
  const [license, setLicense] = useState<LicenseInfo | null>(null);
  const [branding, setBranding] = useState<Branding | null>(null);
  const [showLicense, setShowLicense] = useState(false);
  const [showAddDevice, setShowAddDevice] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadMeta = useCallback(async () => {
    try {
      const [g, l, b] = await Promise.all([
        api.groups(),
        api.license(),
        api.branding().catch(() => null),
      ]);
      setGroups(g.groups);
      setLicense(l);
      setBranding(b);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load dashboard data");
    }
  }, []);

  const loadAlerts = useCallback(async () => {
    try {
      const { alerts } = await api.alerts(active);
      setAlerts(alerts);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load alerts");
    }
  }, [active]);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  useEffect(() => {
    loadAlerts();
    const t = setInterval(loadAlerts, 10000);
    return () => clearInterval(t);
  }, [loadAlerts]);

  const logo = branding?.logo_url ?? license?.white_label_logo ?? null;
  const productName = branding?.product_name ?? "Meerkat42";

  return (
    <main
      className="mx-auto max-w-7xl space-y-6 p-6"
      style={
        branding?.primary_color
          ? ({ "--primary": branding.primary_color } as Record<string, string>)
          : undefined
      }
    >
      <header className="flex flex-col items-start gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-semibold">
            {logo ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={logo} alt={productName} className="h-7" />
            ) : (
              productName
            )}
          </h1>
          <p className="text-sm text-muted-foreground">
            {license
              ? `${license.active_tier} · ${license.current_nodes_count}/${
                  license.is_unlimited ? "∞" : license.max_nodes
                } devices`
              : "…"}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setShowAddDevice(true)}>
            <Plus className="mr-1 h-4 w-4" />
            Add device
          </Button>
          <Link
            href="/portal"
            className="inline-flex h-9 items-center rounded-md border border-input px-4 text-sm font-medium hover:bg-muted"
          >
            Plans &amp; Portal
          </Link>
          <Link
            href="/settings"
            className="inline-flex h-9 items-center rounded-md border border-input px-4 text-sm font-medium hover:bg-muted"
          >
            Settings
          </Link>
          <Button variant="outline" onClick={() => setShowLicense(true)}>
            Manage license
          </Button>
        </div>
      </header>

      {error && (
        <p role="alert" className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          Authentication is required. Save your operator token in Settings.
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => setActive(undefined)}
            className={`rounded-full border px-3 py-1 text-xs ${
              active === undefined ? "bg-primary text-primary-foreground" : ""
            }`}
          >
            All rooms
          </button>
          {groups.map((g) => (
            <button
              key={g.slug}
              onClick={() => setActive(g.slug)}
              className={`rounded-full border px-3 py-1 text-xs ${
                active === g.slug ? "bg-primary text-primary-foreground" : ""
              }`}
            >
              {g.name} ({g.node_count})
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {DEVICE_TABS.map((t) => (
            <button
              key={t.label}
              onClick={() => setDeviceClass(t.key)}
              className={`rounded-md border px-2.5 py-1 text-xs ${
                deviceClass === t.key ? "bg-secondary font-medium text-secondary-foreground" : "text-muted-foreground hover:bg-muted"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <FleetMatrix group={active} deviceClass={deviceClass} />
        <AlertsPanel alerts={alerts} onChange={loadAlerts} />
      </div>

      <LicenseModal
        open={showLicense}
        onClose={() => setShowLicense(false)}
        license={license}
        onApplied={loadMeta}
      />

      <AddDeviceModal
        open={showAddDevice}
        onClose={() => setShowAddDevice(false)}
        groups={groups}
      />
    </main>
  );
}
