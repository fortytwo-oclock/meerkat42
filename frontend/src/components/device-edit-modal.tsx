"use client";

import { useEffect, useRef, useState } from "react";
import { Crosshair, MapPin, Pencil, Trash2 } from "lucide-react";
import { Dialog } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, type DeviceClass, type DeviceLocation, type Group } from "@/lib/api";

export interface EditableDevice {
  node_id: string;
  hostname: string;
  client_group: string;
  device_class?: DeviceClass;
  last_location?: DeviceLocation | null;
}

const DEVICE_CLASSES: { value: DeviceClass; label: string }[] = [
  { value: "server", label: "Server" },
  { value: "workstation", label: "Workstation / Laptop" },
  { value: "mobile", label: "Mobile (Phone / Tablet)" },
  { value: "iot", label: "IoT / Appliance" },
  { value: "container_host", label: "Container Host" },
];

export function DeviceEditModal({
  open,
  device,
  groups,
  onClose,
  onSaved,
}: {
  open: boolean;
  device: EditableDevice | null;
  groups: Group[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const [hostname, setHostname] = useState("");
  const [selectedGroup, setSelectedGroup] = useState("default");
  const [newGroupName, setNewGroupName] = useState("");
  const [deviceClass, setDeviceClass] = useState<DeviceClass>("server");
  const [lat, setLat] = useState("");
  const [lon, setLon] = useState("");
  const [zone, setZone] = useState("");
  const [clearLoc, setClearLoc] = useState(false);
  const [busy, setBusy] = useState(false);
  const [geoBusy, setGeoBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const initializedForRef = useRef<string | null>(null);

  useEffect(() => {
    if (!open || !device) {
      initializedForRef.current = null;
      return;
    }
    if (initializedForRef.current === device.node_id) {
      return;
    }
    initializedForRef.current = device.node_id;
    setHostname(device.hostname || device.node_id);
    setSelectedGroup(device.client_group || "default");
    setNewGroupName("");
    setDeviceClass(device.device_class || "server");
    setLat(device.last_location ? String(device.last_location.lat) : "");
    setLon(device.last_location ? String(device.last_location.lon) : "");
    setZone(device.last_location?.zone || "");
    setClearLoc(false);
    setError(null);
  }, [device, open]);

  if (!device) return null;

  const useBrowserGps = () => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setError("Geolocation is not supported by this browser.");
      return;
    }
    setGeoBusy(true);
    setError(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLat(pos.coords.latitude.toFixed(6));
        setLon(pos.coords.longitude.toFixed(6));
        setClearLoc(false);
        setGeoBusy(false);
      },
      (err) => {
        setError(`Could not read browser GPS: ${err.message}`);
        setGeoBusy(false);
      },
      { enableHighAccuracy: true, timeout: 10000 },
    );
  };

  const handleSave = async () => {
    setBusy(true);
    setError(null);
    try {
      const creatingNewGroup = selectedGroup === "__new__";
      const groupTarget = creatingNewGroup ? newGroupName.trim() : selectedGroup;
      if (!hostname.trim()) {
        throw new Error("Device name cannot be blank.");
      }
      if (!groupTarget) {
        throw new Error("Enter a name for the new room / group.");
      }

      const payload: Parameters<typeof api.updateNode>[1] = {
        hostname: hostname.trim(),
        client_group: groupTarget,
        create_group: creatingNewGroup,
        device_class: deviceClass,
      };

      if (clearLoc) {
        payload.clear_location = true;
      } else if (lat.trim() && lon.trim()) {
        const parsedLat = Number(lat);
        const parsedLon = Number(lon);
        if (!Number.isFinite(parsedLat) || !Number.isFinite(parsedLon)) {
          throw new Error("Latitude and longitude must be valid numbers.");
        }
        payload.location = {
          lat: parsedLat,
          lon: parsedLon,
          zone: zone.trim() || undefined,
          source: "manual",
        };
      }

      await api.updateNode(device.node_id, payload);
      onSaved();
      onClose();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to update device.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} className="max-w-lg max-h-[90vh] overflow-y-auto">
      <div className="space-y-4 text-sm">
        <div className="flex items-center justify-between gap-2 border-b pb-3">
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <Pencil className="h-4 w-4 text-primary" />
            Manage {device.hostname}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded px-2 py-0.5 text-sm text-muted-foreground hover:bg-muted hover:text-foreground"
            aria-label="Close"
          >
            ✕
          </button>
        </div>
        <p className="text-xs text-muted-foreground">
          Node ID: <code className="rounded bg-muted px-1.5 py-0.5">{device.node_id}</code> · Custom names and
          room assignments stay locked across future agent reconnects.
        </p>

        {error && (
          <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-2.5 text-xs text-destructive">
            {error}
          </p>
        )}

        <div className="space-y-1.5">
          <label className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <Pencil className="h-3.5 w-3.5" />
            Display Name
          </label>
          <Input
            placeholder="e.g. Kyle's Pixel 9, Living Room NAS"
            value={hostname}
            onChange={(e) => setHostname(e.target.value)}
          />
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">Room / Client Group</label>
            <select
              aria-label="Room or client group"
              className="h-10 w-full rounded-md border border-input bg-background px-2.5 text-sm"
              value={selectedGroup}
              onChange={(e) => setSelectedGroup(e.target.value)}
            >
              {groups.map((g) => (
                <option key={g.slug} value={g.slug}>
                  {g.name} ({g.slug})
                </option>
              ))}
              {!groups.some((g) => g.slug === device.client_group) && device.client_group && (
                <option value={device.client_group}>{device.client_group}</option>
              )}
              <option value="__new__">+ Create new room / group…</option>
            </select>
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">Device Type</label>
            <select
              aria-label="Device class"
              className="h-10 w-full rounded-md border border-input bg-background px-2.5 text-sm"
              value={deviceClass}
              onChange={(e) => setDeviceClass(e.target.value as DeviceClass)}
            >
              {DEVICE_CLASSES.map((dc) => (
                <option key={dc.value} value={dc.value}>
                  {dc.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {selectedGroup === "__new__" && (
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">New Room / Group Name</label>
            <Input
              placeholder="e.g. Mobile Devices, Office Rack, Client Acme"
              value={newGroupName}
              onChange={(e) => setNewGroupName(e.target.value)}
            />
          </div>
        )}

        <div className="space-y-2 rounded-lg border bg-muted/20 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-1.5 text-xs font-medium">
              <MapPin className="h-3.5 w-3.5 text-emerald-400" />
              Geo Location Pin (optional)
            </label>
            <div className="flex items-center gap-1.5">
              <Button size="sm" variant="outline" className="h-7 text-xs" disabled={geoBusy} onClick={useBrowserGps}>
                <Crosshair className="mr-1 h-3 w-3" />
                {geoBusy ? "Locating…" : "Use My GPS"}
              </Button>
              {(lat || lon || device.last_location) && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 text-xs text-muted-foreground"
                  onClick={() => {
                    setLat("");
                    setLon("");
                    setZone("");
                    setClearLoc(true);
                  }}
                >
                  <Trash2 className="mr-1 h-3 w-3" />
                  Clear
                </Button>
              )}
            </div>
          </div>
          <div className="grid gap-2 sm:grid-cols-3">
            <Input
              placeholder="Latitude"
              type="number"
              step="any"
              value={lat}
              onChange={(e) => {
                setLat(e.target.value);
                setClearLoc(false);
              }}
            />
            <Input
              placeholder="Longitude"
              type="number"
              step="any"
              value={lon}
              onChange={(e) => {
                setLon(e.target.value);
                setClearLoc(false);
              }}
            />
            <Input
              placeholder="Location label (e.g. HQ)"
              value={zone}
              onChange={(e) => {
                setZone(e.target.value);
                setClearLoc(false);
              }}
            />
          </div>
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <Button variant="outline" disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy} onClick={() => void handleSave()}>
            {busy ? "Saving…" : "Save Changes"}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
