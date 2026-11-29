"use client";

import { useState } from "react";
import {
  BatteryWarning,
  Check,
  Copy,
  HeartPulse,
  Moon,
  ShieldAlert,
  Sun,
  Trash2,
  Watch,
  X,
} from "lucide-react";
import {
  circleApi,
  type CircleMemberItem,
  type CirclePlace,
  type WatchPairCodeResponse,
} from "@/lib/circle-api";

interface FamilyCareModalProps {
  circleId: string;
  member: CircleMemberItem;
  places: CirclePlace[];
  canEdit: boolean;
  onClose: () => void;
  onSaved: () => Promise<void> | void;
}

export function FamilyCareModal({
  circleId,
  member,
  places,
  canEdit,
  onClose,
  onSaved,
}: FamilyCareModalProps) {
  const [tab, setTab] = useState<"care" | "ice" | "watch">("care");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // Care & Safety state
  const [lowBattEnabled, setLowBattEnabled] = useState(member.low_battery_alert_enabled ?? true);
  const [lowBattPct, setLowBattPct] = useState(member.low_battery_threshold ?? 15);
  const [nightWanderEnabled, setNightWanderEnabled] = useState(
    member.night_wander_enabled ?? false,
  );
  const [nightStart, setNightStart] = useState(member.night_wander_start || "22:00");
  const [nightEnd, setNightEnd] = useState(member.night_wander_end || "06:00");
  const [wellnessEnabled, setWellnessEnabled] = useState(member.wellness_checkin_enabled ?? false);
  const [wellnessCutoff, setWellnessCutoff] = useState(member.wellness_cutoff_time || "11:00");
  const [expectedPlace, setExpectedPlace] = useState(member.expected_place_name || "");
  const [expectedTime, setExpectedTime] = useState(member.expected_by_time || "08:15");

  // Private ICE Medical Card state
  const [bloodType, setBloodType] = useState(member.ice?.blood_type || "");
  const [allergies, setAllergies] = useState(member.ice?.allergies || "");
  const [medications, setMedications] = useState(member.ice?.medications || "");
  const [doctorPhone, setDoctorPhone] = useState(member.ice?.doctor_phone || "");
  const [iceNotes, setIceNotes] = useState(member.ice?.notes || "");

  // Watch pairing state
  const [watchPlatform, setWatchPlatform] = useState<"watchos" | "wearos" | "garmin">("watchos");
  const [watchLabel, setWatchLabel] = useState("");
  const [pairResult, setPairResult] = useState<WatchPairCodeResponse | null>(null);
  const [copied, setCopied] = useState(false);

  const handleSaveCare = async () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      await circleApi.updateCareSafety(circleId, member.id, {
        low_battery_alert_enabled: lowBattEnabled,
        low_battery_threshold: lowBattPct,
        night_wander_enabled: nightWanderEnabled,
        night_wander_start: nightStart,
        night_wander_end: nightEnd,
        wellness_checkin_enabled: wellnessEnabled,
        wellness_cutoff_time: wellnessCutoff,
        expected_place_name: expectedPlace.trim(),
        expected_by_time: expectedPlace.trim() ? expectedTime : "",
      });
      await onSaved();
      setMsg("Family Care safety rules saved!");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not save safety rules.");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveIce = async () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      await circleApi.updateIceCard(circleId, member.id, {
        blood_type: bloodType,
        allergies,
        medications,
        doctor_phone: doctorPhone,
        notes: iceNotes,
      });
      await onSaved();
      setMsg("Private Emergency Medical Card saved for your Circle.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not save Medical Card.");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateWatchCode = async () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const res = await circleApi.createWatchPairCode(circleId, member.id, {
        platform: watchPlatform,
        label: watchLabel.trim() || undefined,
      });
      setPairResult(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not generate Watch Code.");
    } finally {
      setBusy(false);
    }
  };

  const handleUnpairWatch = async (watchId: string) => {
    if (!window.confirm("Unpair this watch? It will immediately stop sharing location.")) return;
    setBusy(true);
    setErr(null);
    try {
      await circleApi.unpairWatch(circleId, watchId);
      await onSaved();
      setMsg("Watch unpaired.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not unpair watch.");
    } finally {
      setBusy(false);
    }
  };

  const watches = member.watches || [];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-slate-700/80 bg-[#0d1321] p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-white">
              {member.display_name} — Family Care &amp; Watch
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Kids &amp; aging-parent safety alerts, private ICE Medical Card, and Apple Watch /
              Wear OS / Garmin pairing.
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

        {/* Tab Bar */}
        <div className="mt-4 grid grid-cols-3 gap-1.5 rounded-xl bg-[#070b14] p-1 text-xs font-semibold">
          <button
            type="button"
            onClick={() => {
              setTab("care");
              setMsg(null);
              setErr(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-lg py-2 ${
              tab === "care" ? "bg-emerald-500 text-slate-950" : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <ShieldAlert className="h-3.5 w-3.5" /> Safety &amp; Care
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("ice");
              setMsg(null);
              setErr(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-lg py-2 ${
              tab === "ice" ? "bg-rose-500 text-white" : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <HeartPulse className="h-3.5 w-3.5" /> Medical / ICE
          </button>
          <button
            type="button"
            onClick={() => {
              setTab("watch");
              setMsg(null);
              setErr(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-lg py-2 ${
              tab === "watch" ? "bg-sky-500 text-slate-950" : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <Watch className="h-3.5 w-3.5" /> Watches ({watches.length})
          </button>
        </div>

        {msg && (
          <div className="mt-3 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
            {msg}
          </div>
        )}
        {err && (
          <div className="mt-3 rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
            {err}
          </div>
        )}

        {/* TAB 1: SAFETY & CARE */}
        {tab === "care" && (
          <div className="mt-4 space-y-4">
            {/* Low Battery Warning */}
            <div className="rounded-xl border border-slate-800 bg-[#070b14] p-4">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <BatteryWarning className="h-4 w-4 text-amber-400" />
                  <div>
                    <p className="text-sm font-semibold text-white">Low-Battery Warning</p>
                    <p className="text-[11px] text-slate-400">
                      Alert your Circle before their phone or watch dies
                    </p>
                  </div>
                </div>
                <input
                  type="checkbox"
                  disabled={!canEdit}
                  checked={lowBattEnabled}
                  onChange={(e) => setLowBattEnabled(e.target.checked)}
                  className="h-4 w-4 accent-emerald-500"
                />
              </div>
              {lowBattEnabled && (
                <div className="mt-3 flex gap-2">
                  {[10, 15, 20, 25].map((pct) => (
                    <button
                      key={pct}
                      type="button"
                      disabled={!canEdit}
                      onClick={() => setLowBattPct(pct)}
                      className={`rounded-lg px-3 py-1 text-xs font-semibold ${
                        lowBattPct === pct
                          ? "bg-amber-500 text-slate-950"
                          : "border border-slate-700 text-slate-300 hover:bg-slate-800"
                      }`}
                    >
                      Below {pct}%
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Nighttime Wandering / Left-Home Late Alert */}
            <div className="rounded-xl border border-slate-800 bg-[#070b14] p-4">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Moon className="h-4 w-4 text-indigo-400" />
                  <div>
                    <p className="text-sm font-semibold text-white">
                      Nighttime Wandering / Left-Home Alert
                    </p>
                    <p className="text-[11px] text-slate-400">
                      Instant alert if an aging parent or child leaves Home late at night
                    </p>
                  </div>
                </div>
                <input
                  type="checkbox"
                  disabled={!canEdit}
                  checked={nightWanderEnabled}
                  onChange={(e) => setNightWanderEnabled(e.target.checked)}
                  className="h-4 w-4 accent-emerald-500"
                />
              </div>
              {nightWanderEnabled && (
                <div className="mt-3 grid grid-cols-2 gap-3 text-xs">
                  <label className="space-y-1 text-slate-400">
                    <span>Start Time</span>
                    <input
                      type="time"
                      disabled={!canEdit}
                      value={nightStart}
                      onChange={(e) => setNightStart(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-[#0d1321] px-2.5 py-1.5 text-white"
                    />
                  </label>
                  <label className="space-y-1 text-slate-400">
                    <span>End Time</span>
                    <input
                      type="time"
                      disabled={!canEdit}
                      value={nightEnd}
                      onChange={(e) => setNightEnd(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-[#0d1321] px-2.5 py-1.5 text-white"
                    />
                  </label>
                </div>
              )}
            </div>

            {/* Daily Wellness Check-In */}
            <div className="rounded-xl border border-slate-800 bg-[#070b14] p-4">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Sun className="h-4 w-4 text-emerald-400" />
                  <div>
                    <p className="text-sm font-semibold text-white">Daily Wellness Check-In</p>
                    <p className="text-[11px] text-slate-400">
                      Gentle reminder if no activity or check-in happens by your chosen cutoff
                    </p>
                  </div>
                </div>
                <input
                  type="checkbox"
                  disabled={!canEdit}
                  checked={wellnessEnabled}
                  onChange={(e) => setWellnessEnabled(e.target.checked)}
                  className="h-4 w-4 accent-emerald-500"
                />
              </div>
              {wellnessEnabled && (
                <div className="mt-3 flex items-center justify-between gap-3 text-xs">
                  <span className="text-slate-400">Expected check-in by:</span>
                  <input
                    type="time"
                    disabled={!canEdit}
                    value={wellnessCutoff}
                    onChange={(e) => setWellnessCutoff(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-[#0d1321] px-2.5 py-1.5 text-white"
                  />
                </div>
              )}
            </div>

            {/* Expected-By School/Place Schedule */}
            <div className="rounded-xl border border-slate-800 bg-[#070b14] p-4">
              <p className="text-sm font-semibold text-white">
                &ldquo;Expected By&rdquo; School / Place Alert (Optional)
              </p>
              <p className="mt-0.5 text-[11px] text-slate-400">
                Notify you if {member.display_name} hasn&apos;t arrived at a Saved Place on time
              </p>
              <div className="mt-3 grid grid-cols-2 gap-3 text-xs">
                <label className="space-y-1 text-slate-400">
                  <span>Place Name</span>
                  <input
                    type="text"
                    disabled={!canEdit}
                    list="circle-places-datalist"
                    value={expectedPlace}
                    onChange={(e) => setExpectedPlace(e.target.value)}
                    placeholder="e.g. School"
                    className="w-full rounded-lg border border-slate-700 bg-[#0d1321] px-2.5 py-1.5 text-white"
                  />
                  <datalist id="circle-places-datalist">
                    {places.map((p) => (
                      <option key={p.id} value={p.name} />
                    ))}
                  </datalist>
                </label>
                <label className="space-y-1 text-slate-400">
                  <span>Expected By</span>
                  <input
                    type="time"
                    disabled={!canEdit}
                    value={expectedTime}
                    onChange={(e) => setExpectedTime(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-[#0d1321] px-2.5 py-1.5 text-white"
                  />
                </label>
              </div>
            </div>

            {canEdit && (
              <button
                type="button"
                disabled={busy}
                onClick={handleSaveCare}
                className="w-full rounded-xl bg-emerald-500 py-2.5 text-sm font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-60"
              >
                {busy ? "Saving…" : "Save Family Care Rules"}
              </button>
            )}
          </div>
        )}

        {/* TAB 2: PRIVATE ICE MEDICAL CARD */}
        {tab === "ice" && (
          <div className="mt-4 space-y-3 text-xs">
            <p className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-rose-200">
              Stored privately inside your Circle only — never shared with anyone outside your
              family.
            </p>
            <div className="grid grid-cols-2 gap-3">
              <label className="space-y-1 text-slate-400">
                <span>Blood Type</span>
                <input
                  type="text"
                  disabled={!canEdit}
                  value={bloodType}
                  onChange={(e) => setBloodType(e.target.value)}
                  placeholder="e.g. O+"
                  className="w-full rounded-lg border border-slate-700 bg-[#070b14] px-3 py-2 text-white"
                />
              </label>
              <label className="space-y-1 text-slate-400">
                <span>Primary Doctor Phone</span>
                <input
                  type="tel"
                  disabled={!canEdit}
                  value={doctorPhone}
                  onChange={(e) => setDoctorPhone(e.target.value)}
                  placeholder="(555) 555-0199"
                  className="w-full rounded-lg border border-slate-700 bg-[#070b14] px-3 py-2 text-white"
                />
              </label>
            </div>
            <label className="block space-y-1 text-slate-400">
              <span>Allergies</span>
              <input
                type="text"
                disabled={!canEdit}
                value={allergies}
                onChange={(e) => setAllergies(e.target.value)}
                placeholder="e.g. Penicillin, Peanuts"
                className="w-full rounded-lg border border-slate-700 bg-[#070b14] px-3 py-2 text-white"
              />
            </label>
            <label className="block space-y-1 text-slate-400">
              <span>Current Medications</span>
              <textarea
                rows={2}
                disabled={!canEdit}
                value={medications}
                onChange={(e) => setMedications(e.target.value)}
                placeholder="e.g. Lisinopril 10mg daily"
                className="w-full rounded-lg border border-slate-700 bg-[#070b14] px-3 py-2 text-white"
              />
            </label>
            <label className="block space-y-1 text-slate-400">
              <span>Emergency Notes</span>
              <textarea
                rows={2}
                disabled={!canEdit}
                value={iceNotes}
                onChange={(e) => setIceNotes(e.target.value)}
                placeholder="e.g. Preferred hospital, pacemaker info, neighbor with spare key"
                className="w-full rounded-lg border border-slate-700 bg-[#070b14] px-3 py-2 text-white"
              />
            </label>
            {canEdit && (
              <button
                type="button"
                disabled={busy}
                onClick={handleSaveIce}
                className="w-full rounded-xl bg-rose-500 py-2.5 text-sm font-bold text-white hover:bg-rose-400 disabled:opacity-60"
              >
                {busy ? "Saving…" : "Save Emergency Medical Card"}
              </button>
            )}
          </div>
        )}

        {/* TAB 3: SMARTWATCH PAIRING (APPLE WATCH, WEAR OS, GARMIN) */}
        {tab === "watch" && (
          <div className="mt-4 space-y-4">
            {canEdit && (
              <div className="rounded-xl border border-slate-800 bg-[#070b14] p-4">
                <p className="text-sm font-semibold text-white">
                  Pair an Apple Watch, Google/Samsung Watch, or Garmin
                </p>
                <p className="mt-0.5 text-[11px] text-slate-400">
                  Works standalone over LTE cellular data — no phone required on the wrist and zero
                  passwords to type.
                </p>
                <div className="mt-3 grid grid-cols-3 gap-2 text-xs font-semibold">
                  {(
                    [
                      ["watchos", "Apple Watch"],
                      ["wearos", "Wear OS"],
                      ["garmin", "Garmin"],
                    ] as const
                  ).map(([plat, title]) => (
                    <button
                      key={plat}
                      type="button"
                      onClick={() => setWatchPlatform(plat)}
                      className={`rounded-lg py-2 ${
                        watchPlatform === plat
                          ? "bg-sky-500 text-slate-950"
                          : "border border-slate-700 text-slate-300 hover:bg-slate-800"
                      }`}
                    >
                      {title}
                    </button>
                  ))}
                </div>
                <div className="mt-3 flex gap-2">
                  <input
                    type="text"
                    value={watchLabel}
                    onChange={(e) => setWatchLabel(e.target.value)}
                    placeholder={`e.g. ${member.display_name.split(" ")[0]}'s Watch`}
                    className="flex-1 rounded-lg border border-slate-700 bg-[#0d1321] px-3 py-2 text-xs text-white"
                  />
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleGenerateWatchCode}
                    className="rounded-lg bg-sky-500 px-3.5 py-2 text-xs font-bold text-slate-950 hover:bg-sky-400 disabled:opacity-60"
                  >
                    Generate Watch Code
                  </button>
                </div>

                {pairResult && (
                  <div className="mt-3 rounded-xl border border-sky-500/40 bg-sky-500/10 p-3 text-center">
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-sky-300">
                      Enter this 6-Letter Code on the Watch (Expires in 15 min)
                    </p>
                    <p className="mt-1 font-mono text-3xl font-extrabold tracking-widest text-white">
                      {pairResult.formatted_code}
                    </p>
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard?.writeText(pairResult.code);
                        setCopied(true);
                        setTimeout(() => setCopied(false), 1800);
                      }}
                      className="mt-2 inline-flex items-center gap-1 rounded-lg bg-slate-800 px-3 py-1 text-xs text-slate-200 hover:bg-slate-700"
                    >
                      {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                      {copied ? "Copied!" : "Copy Code"}
                    </button>
                  </div>
                )}
              </div>
            )}

            <div className="space-y-2">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Paired Watches
              </p>
              {watches.length === 0 ? (
                <p className="rounded-xl border border-slate-800 bg-[#070b14] p-4 text-center text-xs text-slate-400">
                  No smartwatches paired for {member.display_name} yet.
                </p>
              ) : (
                watches.map((w) => (
                  <div
                    key={w.id}
                    className="flex items-center justify-between gap-2 rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-3"
                  >
                    <div>
                      <p className="text-sm font-semibold text-white">{w.label}</p>
                      <p className="text-[11px] text-slate-400">
                        {w.platform_title}
                        {w.battery_pct !== null ? ` · ${Math.round(w.battery_pct)}% battery` : ""}
                        {w.heart_rate_bpm ? ` · ${w.heart_rate_bpm} bpm` : ""}
                        {w.last_zone ? ` · At ${w.last_zone}` : ""}
                      </p>
                    </div>
                    {canEdit && (
                      <button
                        type="button"
                        onClick={() => handleUnpairWatch(w.id)}
                        className="rounded-lg p-1.5 text-slate-400 hover:bg-red-500/15 hover:text-red-400"
                        title="Unpair Watch"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
