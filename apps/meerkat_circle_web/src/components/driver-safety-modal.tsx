"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Car, Gauge, MapPin, Moon, ShieldCheck, X } from "lucide-react";
import {
  circleApi,
  type CircleMemberItem,
  type DrivingSummary,
} from "@/lib/circle-api";

export function DriverSafetyModal({
  circleId,
  member,
  canEdit,
  onClose,
  onSaved,
  onFocusSpot,
}: {
  circleId: string;
  member: CircleMemberItem;
  canEdit: boolean;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onFocusSpot: (lat: number, lon: number) => void;
}) {
  const [summary, setSummary] = useState<DrivingSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [enabled, setEnabled] = useState(Boolean(member.teen_driver_enabled));
  const [maxSpeed, setMaxSpeed] = useState<number>(member.max_speed_mph ?? 70);
  const [bufferMph, setBufferMph] = useState<number>(member.speed_over_limit_mph ?? 10);
  const [curfewEnabled, setCurfewEnabled] = useState(Boolean(member.curfew_enabled));
  const [curfewStart, setCurfewStart] = useState(member.curfew_start || "23:00");
  const [curfewEnd, setCurfewEnd] = useState(member.curfew_end || "05:00");

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    circleApi
      .getDrivingSummary(circleId, member.id, 7)
      .then((res) => {
        if (cancelled) return;
        setSummary(res);
        setEnabled(res.teen_driver_enabled);
        setMaxSpeed(res.max_speed_mph ?? 70);
        setBufferMph(res.speed_over_limit_mph ?? 10);
        setCurfewEnabled(res.curfew_enabled);
        setCurfewStart(res.curfew_start || "23:00");
        setCurfewEnd(res.curfew_end || "05:00");
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load report.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [circleId, member.id]);

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      await circleApi.updateDriverSafety(circleId, member.id, {
        teen_driver_enabled: enabled,
        max_speed_mph: maxSpeed,
        speed_over_limit_mph: bufferMph,
        curfew_enabled: curfewEnabled,
        curfew_start: curfewStart,
        curfew_end: curfewEnd,
      });
      await onSaved();
      const refreshed = await circleApi.getDrivingSummary(circleId, member.id, 7);
      setSummary(refreshed);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save driver safety settings.");
    } finally {
      setSaving(false);
    }
  };

  const score = summary?.safety_score ?? 100;
  const scoreColor =
    score >= 90 ? "text-emerald-400" : score >= 75 ? "text-amber-300" : "text-red-400";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-black/75 p-4 backdrop-blur-sm">
      <div className="my-8 w-full max-w-lg rounded-2xl border border-slate-700/80 bg-[#0d1321] p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-sky-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-sky-300">
              <Car className="h-3.5 w-3.5" /> Teen Driver Safety
            </span>
            <h2 className="mt-2 text-lg font-bold text-white">
              {member.display_name}&apos;s Driving Report
            </h2>
            <p className="text-xs text-slate-400">
              Checks real posted road speed limits, school Slow Zones, and your family speed cap.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 7-Day Safety Score & Stats */}
        <div className="mt-5 grid grid-cols-3 gap-2.5">
          <div className="rounded-xl border border-slate-800 bg-[#070b14] p-3 text-center">
            <p className="text-[11px] text-slate-400">7-Day Score</p>
            <p className={`mt-1 text-2xl font-extrabold ${scoreColor}`}>
              {loading ? "—" : `${score}/100`}
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-[#070b14] p-3 text-center">
            <p className="text-[11px] text-slate-400">Top Speed</p>
            <p className="mt-1 text-2xl font-extrabold text-white">
              {loading ? "—" : `${Math.round(summary?.top_speed_mph || 0)}`}
              <span className="ml-0.5 text-xs font-normal text-slate-400">mph</span>
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-[#070b14] p-3 text-center">
            <p className="text-[11px] text-slate-400">Speed Alerts</p>
            <p className="mt-1 text-2xl font-extrabold text-amber-300">
              {loading ? "—" : summary?.speeding_count ?? 0}
            </p>
          </div>
        </div>

        {/* Organizer Controls */}
        {canEdit && (
          <div className="mt-5 space-y-4 rounded-xl border border-slate-800 bg-[#090e1a] p-4">
            <label className="flex items-center justify-between gap-3">
              <div>
                <p className="text-sm font-semibold text-white">Enable Teen Driver Safety</p>
                <p className="text-[11px] text-slate-400">
                  Alerts the Circle if {member.display_name} speeds on a road or Slow Zone.
                </p>
              </div>
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
                className="h-5 w-5 accent-emerald-500"
              />
            </label>

            {enabled && (
              <>
                <div>
                  <p className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-slate-300">
                    <Gauge className="h-3.5 w-3.5 text-emerald-400" />
                    Maximum Speed Cap (even on highways)
                  </p>
                  <div className="grid grid-cols-4 gap-1.5">
                    {[65, 70, 75, 80].map((v) => (
                      <button
                        key={v}
                        type="button"
                        onClick={() => setMaxSpeed(v)}
                        className={`rounded-lg border py-1.5 text-xs font-semibold ${
                          maxSpeed === v
                            ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                            : "border-slate-700 bg-[#070b14] text-slate-300"
                        }`}
                      >
                        {v} mph
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <p className="mb-1.5 text-xs font-medium text-slate-300">
                    Posted Road Speed Limit Alert Buffer
                  </p>
                  <div className="grid grid-cols-3 gap-1.5">
                    {[5, 10, 15].map((b) => (
                      <button
                        key={b}
                        type="button"
                        onClick={() => setBufferMph(b)}
                        className={`rounded-lg border py-1.5 text-xs font-semibold ${
                          bufferMph === b
                            ? "border-sky-400 bg-sky-500/20 text-sky-200"
                            : "border-slate-700 bg-[#070b14] text-slate-300"
                        }`}
                      >
                        +{b} mph over
                      </button>
                    ))}
                  </div>
                </div>

                <div className="border-t border-slate-800 pt-3">
                  <label className="flex items-center justify-between text-xs font-medium text-slate-200">
                    <span className="flex items-center gap-1.5">
                      <Moon className="h-3.5 w-3.5 text-indigo-400" />
                      Night Driving Curfew Alert
                    </span>
                    <input
                      type="checkbox"
                      checked={curfewEnabled}
                      onChange={(e) => setCurfewEnabled(e.target.checked)}
                      className="h-4 w-4 accent-emerald-500"
                    />
                  </label>
                  {curfewEnabled && (
                    <div className="mt-2 grid grid-cols-2 gap-2">
                      <input
                        type="time"
                        value={curfewStart}
                        onChange={(e) => setCurfewStart(e.target.value)}
                        className="rounded-lg border border-slate-700 bg-[#070b14] px-2.5 py-1.5 text-xs text-white"
                      />
                      <input
                        type="time"
                        value={curfewEnd}
                        onChange={(e) => setCurfewEnd(e.target.value)}
                        className="rounded-lg border border-slate-700 bg-[#070b14] px-2.5 py-1.5 text-xs text-white"
                      />
                    </div>
                  )}
                </div>
              </>
            )}

            {error && (
              <p className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-1.5 text-xs text-red-300">
                {error}
              </p>
            )}

            <button
              type="button"
              disabled={saving}
              onClick={() => void handleSave()}
              className="w-full rounded-xl bg-emerald-500 px-4 py-2.5 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-60"
            >
              {saving ? "Saving…" : "Save Teen Driver Settings"}
            </button>
          </div>
        )}

        {/* Recent Speeding / Curfew Incidents */}
        <div className="mt-5">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
            Last 7 Days Driving Alerts
          </h3>
          {loading ? (
            <p className="py-4 text-center text-xs text-slate-400">Loading report…</p>
          ) : !summary || summary.incidents.length === 0 ? (
            <div className="mt-2 flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-3 text-xs text-emerald-200">
              <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" />
              No speeding or curfew alerts in the last 7 days — great driving!
            </div>
          ) : (
            <div className="mt-2 max-h-48 space-y-2 overflow-y-auto">
              {summary.incidents.map((inc) => (
                <div
                  key={inc.id}
                  className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-100"
                >
                  <div className="flex items-start gap-2">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                    <div className="flex-1">
                      <p className="font-medium">{inc.message}</p>
                      <div className="mt-1 flex items-center justify-between text-[11px] text-amber-200/80">
                        <span>{new Date(inc.created_at).toLocaleString()}</span>
                        {typeof inc.lat === "number" && typeof inc.lon === "number" && (
                          <button
                            type="button"
                            onClick={() => {
                              onFocusSpot(inc.lat!, inc.lon!);
                              onClose();
                            }}
                            className="inline-flex items-center gap-1 font-semibold text-emerald-300 hover:underline"
                          >
                            <MapPin className="h-3 w-3" /> Show road
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
