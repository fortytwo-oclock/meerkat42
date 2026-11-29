"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Battery,
  BatteryCharging,
  Bell,
  Car,
  ChevronDown,
  Compass,
  Crosshair,
  Eye,
  EyeOff,
  Home,
  LogOut,
  MapPin,
  Navigation,
  Plus,
  RefreshCw,
  Route,
  Shield,
  Sparkles,
  Trash2,
  UserPlus,
  Users,
  Watch,
  X,
} from "lucide-react";
import {
  circleApi,
  FALLBACK_CIRCLE_PLANS,
  getHubToken,
  getPendingInviteCode,
  setHubToken,
  setPendingInviteCode,
  type CircleDetail,
  type CircleMemberItem,
  type CirclePlanCatalogItem,
  type InvitePreview,
} from "@/lib/circle-api";
import {
  ClerkAccountMenu,
  ClerkCircleSignIn,
  isClerkEnabled,
} from "@/components/clerk-bridge";
import { DriverSafetyModal } from "@/components/driver-safety-modal";
import { FamilyCareModal } from "@/components/family-care-modal";
import { InviteModal } from "@/components/invite-modal";
import { circleTierRank, PricingCards, PricingModal } from "@/components/pricing-modal";
import type { ActiveTrailOverlay, PlaceDraftPreview } from "@/components/circle-map";

const CircleMap = dynamic(
  () => import("@/components/circle-map").then((m) => m.CircleMap),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full w-full items-center justify-center bg-[#090e1a] text-sm text-slate-400">
        Loading OpenFreeMap vector map…
      </div>
    ),
  },
);

function relativeTime(iso?: string | null): string {
  if (!iso) return "never";
  const diffSec = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 45) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

function formatMph(speedMps?: number | null): string | null {
  if (typeof speedMps !== "number" || speedMps < 0.9) return null;
  return `${Math.round(speedMps * 2.23694)} mph`;
}

const PLACE_PRESETS = ["Home", "School", "Work", "Gym", "Soccer Field"];

export function CircleShell({ initialInviteCode = "" }: { initialInviteCode?: string }) {
  const [token, setTokenState] = useState<string>("");
  const [authReady, setAuthReady] = useState(false);

  // Auth form fallback (local-staging / email+password)
  const [authMode, setAuthMode] = useState<"signin" | "signup">("signin");
  const [emailInput, setEmailInput] = useState("");
  const [passwordInput, setPasswordInput] = useState("");
  const [nameInput, setNameInput] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);

  // Circle data
  const [me, setMe] = useState<{ email: string; display_name: string; plan: CirclePlanCatalogItem } | null>(null);
  const [circles, setCircles] = useState<CircleDetail[]>([]);
  const [activeCircleId, setActiveCircleId] = useState<string>("");
  const [plans, setPlans] = useState<CirclePlanCatalogItem[]>(FALLBACK_CIRCLE_PLANS);
  const [loadingCircles, setLoadingCircles] = useState(false);

  // UI state
  const [sidebarTab, setSidebarTab] = useState<"people" | "places" | "activity">("people");
  const [notice, setNotice] = useState<{ tone: "ok" | "err" | "info"; text: string } | null>(null);
  const [showInviteModal, setShowInviteModal] = useState(false);
  const [showPricingModal, setShowPricingModal] = useState(false);
  const [showNewCircleModal, setShowNewCircleModal] = useState(false);

  // Create / Join forms
  const [createName, setCreateName] = useState("");
  const [createDisplayName, setCreateDisplayName] = useState("");
  const [joinCode, setJoinCode] = useState(initialInviteCode);
  const [joinDisplayName, setJoinDisplayName] = useState("");
  const [joinPreview, setJoinPreview] = useState<InvitePreview | null>(null);
  const [joinPreviewError, setJoinPreviewError] = useState<string | null>(null);
  const [circleActionBusy, setCircleActionBusy] = useState(false);

  // Map & Trail & Place creation
  const [focusTarget, setFocusTarget] = useState<{
    lat: number;
    lon: number;
    zoom?: number;
    seq: number;
  } | null>(null);
  const [activeTrail, setActiveTrail] = useState<ActiveTrailOverlay | null>(null);
  const [trailHours, setTrailHours] = useState<number>(24);
  const [trailLoading, setTrailLoading] = useState(false);
  const [checkinBusy, setCheckinBusy] = useState(false);

  const [pickingPlace, setPickingPlace] = useState(false);
  const [placeName, setPlaceName] = useState("");
  const [placeLat, setPlaceLat] = useState("");
  const [placeLon, setPlaceLon] = useState("");
  const [placeRadius, setPlaceRadius] = useState(200);
  const [placeMaxSpeed, setPlaceMaxSpeed] = useState<number | null>(null);
  const [alertEnter, setAlertEnter] = useState(true);
  const [alertExit, setAlertExit] = useState(true);
  const [placeBusy, setPlaceBusy] = useState(false);
  const [driverSafetyMember, setDriverSafetyMember] = useState<CircleMemberItem | null>(null);
  const [careModalMember, setCareModalMember] = useState<CircleMemberItem | null>(null);

  // Sync token on load and on Clerk bridge events
  useEffect(() => {
    const sync = () => {
      setTokenState(getHubToken());
      setAuthReady(true);
    };
    sync();
    window.addEventListener("meerkat-circle:auth-changed", sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener("meerkat-circle:auth-changed", sync);
      window.removeEventListener("storage", sync);
    };
  }, []);

  // Load public plan catalog once
  useEffect(() => {
    circleApi
      .getPlans()
      .then((res) => {
        if (res.plans?.length) setPlans(res.plans);
      })
      .catch(() => {});
  }, []);

  // Capture any pending invite code from URL or storage
  useEffect(() => {
    const code = initialInviteCode || getPendingInviteCode();
    if (code) {
      setJoinCode(code.toUpperCase());
      setPendingInviteCode(code);
    }
  }, [initialInviteCode]);

  // Live preview whenever a 6-character code is typed
  useEffect(() => {
    const clean = joinCode.replace(/[^A-Za-z0-9]/g, "").toUpperCase();
    if (clean.length !== 6) {
      setJoinPreview(null);
      setJoinPreviewError(null);
      return;
    }
    let cancelled = false;
    circleApi
      .previewInvite(clean)
      .then((p) => {
        if (!cancelled) {
          setJoinPreview(p);
          setJoinPreviewError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setJoinPreview(null);
          setJoinPreviewError(err instanceof Error ? err.message : "Code not found");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [joinCode]);

  const loadCircles = useCallback(async () => {
    if (!getHubToken()) return;
    setLoadingCircles(true);
    try {
      const res = await circleApi.listCircles();
      setMe(res.me);
      setCircles(res.circles);
      setActiveCircleId((prev) => {
        if (prev && res.circles.some((c) => c.id === prev)) return prev;
        return res.circles[0]?.id || "";
      });
    } catch (err) {
      const status = (err as { status?: number })?.status;
      if (status === 401) {
        setHubToken("");
        setTokenState("");
      }
    } finally {
      setLoadingCircles(false);
    }
  }, []);

  useEffect(() => {
    if (!token) return;
    void loadCircles();
    const timer = setInterval(loadCircles, 12000);
    return () => clearInterval(timer);
  }, [token, loadCircles]);

  const activeCircle =
    circles.find((c) => c.id === activeCircleId) || circles[0] || null;

  // Handle checkout return banner
  useEffect(() => {
    if (typeof window === "undefined") return;
    const qs = new URLSearchParams(window.location.search);
    const chk = qs.get("checkout");
    if (chk === "success") {
      setNotice({
        tone: "ok",
        text: "Subscription activated! Your Circle seat cap and unlimited Places are now unlocked.",
      });
      void loadCircles();
    } else if (chk === "canceled") {
      setNotice({ tone: "info", text: "Checkout canceled — no charges were made." });
    }
  }, [loadCircles]);

  const handlePasswordAuth = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthBusy(true);
    setAuthError(null);
    try {
      const res =
        authMode === "signup"
          ? await circleApi.registerWithPassword(
              emailInput.trim(),
              passwordInput,
              nameInput.trim() || undefined,
            )
          : await circleApi.loginWithPassword(emailInput.trim(), passwordInput);
      setHubToken(res.token);
      setTokenState(res.token);
      setPasswordInput("");
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setAuthBusy(false);
    }
  };

  const handleLocalSignOut = () => {
    setHubToken("");
    setTokenState("");
    setCircles([]);
    setMe(null);
    setActiveTrail(null);
  };

  const handleCreateCircle = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!createName.trim()) return;
    setCircleActionBusy(true);
    setNotice(null);
    try {
      const res = await circleApi.createCircle(
        createName.trim(),
        createDisplayName.trim() || undefined,
      );
      setCreateName("");
      setCreateDisplayName("");
      setShowNewCircleModal(false);
      await loadCircles();
      setActiveCircleId(res.circle.id);
      setShowInviteModal(true);
      setNotice({
        tone: "ok",
        text: `Created "${res.circle.name}"! Share code ${res.circle.invite_code} so family & friends join free.`,
      });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "Could not create circle.",
      });
    } finally {
      setCircleActionBusy(false);
    }
  };

  const handleJoinCircle = async (e: React.FormEvent) => {
    e.preventDefault();
    const clean = joinCode.replace(/[^A-Za-z0-9]/g, "").toUpperCase();
    if (clean.length !== 6) {
      setNotice({ tone: "err", text: "Please enter a 6-character circle invite code." });
      return;
    }
    setCircleActionBusy(true);
    setNotice(null);
    try {
      const res = await circleApi.joinCircle(
        clean,
        joinDisplayName.trim() || undefined,
      );
      setJoinCode("");
      setJoinDisplayName("");
      setPendingInviteCode("");
      setShowNewCircleModal(false);
      await loadCircles();
      setActiveCircleId(res.circle.id);
      setNotice({
        tone: "ok",
        text: `Joined "${res.circle.name}" for free! Tap Check In Now to share your location.`,
      });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "Could not join circle.",
      });
    } finally {
      setCircleActionBusy(false);
    }
  };

  const handleCheckinNow = async (kind: "checkin" | "sos" = "checkin") => {
    if (!activeCircle) return;
    if (kind === "sos" && !window.confirm("Send an SOS alert with your live GPS location to everyone in this Circle?")) {
      return;
    }
    setCheckinBusy(true);
    setNotice(null);
    try {
      const coords = await new Promise<{
        lat: number;
        lon: number;
        accuracy_m?: number;
        speed_mps?: number;
      }>((resolve, reject) => {
        if (!navigator.geolocation) {
          reject(new Error("Browser geolocation is unavailable on this device."));
          return;
        }
        navigator.geolocation.getCurrentPosition(
          (pos) =>
            resolve({
              lat: pos.coords.latitude,
              lon: pos.coords.longitude,
              accuracy_m: pos.coords.accuracy ?? undefined,
              speed_mps:
                typeof pos.coords.speed === "number" && pos.coords.speed >= 0
                  ? pos.coords.speed
                  : undefined,
            }),
          (err) => reject(new Error(err.message || "Location permission was denied.")),
          { enableHighAccuracy: true, timeout: 10000 },
        );
      });

      const res = await circleApi.checkin(activeCircle.id, {
        ...coords,
        kind,
        note: kind === "sos" ? "triggered an SOS alert" : "Checked in safely",
        source: "web-gps",
      });
      await loadCircles();
      setFocusTarget({ lat: coords.lat, lon: coords.lon, zoom: 15, seq: Date.now() });
      setNotice({
        tone: kind === "sos" ? "err" : "ok",
        text:
          kind === "sos"
            ? "SOS alert broadcast to your Circle with your exact location."
            : res.zone
              ? `Checked in at ${res.zone}!`
              : "Location checked in & breadcrumb saved.",
      });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "Check-in failed.",
      });
    } finally {
      setCheckinBusy(false);
    }
  };

  const handleToggleSharing = async () => {
    if (!activeCircle) return;
    try {
      const next = !activeCircle.my_sharing_enabled;
      await circleApi.updateMyMembership(activeCircle.id, { sharing_enabled: next });
      await loadCircles();
      setNotice({
        tone: "info",
        text: next
          ? "Location sharing resumed — your Circle can see your updates."
          : "Ghost mode ON — your location is hidden from the map until you resume.",
      });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "Could not update sharing state.",
      });
    }
  };

  const handleLoadTrail = async (member: CircleMemberItem, hours = trailHours) => {
    if (!activeCircle) return;
    setTrailLoading(true);
    try {
      const res = await circleApi.getMemberHistory(activeCircle.id, member.id, hours);
      setActiveTrail({
        memberId: member.id,
        displayName: member.display_name,
        color: member.avatar_color,
        points: res.points,
      });
      if (res.points.length > 0) {
        const last = res.points[res.points.length - 1];
        setFocusTarget({ lat: last.lat, lon: last.lon, zoom: 14, seq: Date.now() });
        setNotice({
          tone: "info",
          text: `Showing ${res.points.length} breadcrumbs for ${member.display_name} (last ${res.hours}h).`,
        });
      } else {
        setNotice({
          tone: "info",
          text: `No GPS breadcrumbs recorded for ${member.display_name} in the last ${res.hours}h yet.`,
        });
      }
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "Could not load breadcrumb trail.",
      });
    } finally {
      setTrailLoading(false);
    }
  };

  const handleSavePlace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeCircle) return;
    const lat = Number(placeLat);
    const lon = Number(placeLon);
    if (!placeName.trim() || Number.isNaN(lat) || Number.isNaN(lon)) {
      setNotice({ tone: "err", text: "Name the Place and tap the map to pick its location." });
      return;
    }
    setPlaceBusy(true);
    try {
      await circleApi.createPlace(activeCircle.id, {
        name: placeName.trim(),
        lat,
        lon,
        radius_m: placeRadius,
        alert_on_enter: alertEnter,
        alert_on_exit: alertExit,
        max_speed_mph: placeMaxSpeed,
      });
      setPlaceName("");
      setPlaceLat("");
      setPlaceLon("");
      setPlaceMaxSpeed(null);
      setPickingPlace(false);
      await loadCircles();
      setFocusTarget({ lat, lon, zoom: 15, seq: Date.now() });
      setNotice({ tone: "ok", text: `Saved Place "${placeName.trim()}" (${placeRadius}m radius).` });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "Could not save Place.",
      });
    } finally {
      setPlaceBusy(false);
    }
  };

  const handleDeletePlace = async (placeId: string, name: string) => {
    if (!activeCircle) return;
    try {
      await circleApi.deletePlace(activeCircle.id, placeId);
      await loadCircles();
      setNotice({ tone: "info", text: `Removed Place "${name}".` });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "Could not delete Place.",
      });
    }
  };

  const handleRemoveOrLeave = async (member: CircleMemberItem) => {
    if (!activeCircle) return;
    const isSelf = member.id === activeCircle.my_member_id;
    const msg = isSelf
      ? `Leave "${activeCircle.name}"? Your device will immediately stop sharing location with this circle.`
      : `Remove ${member.display_name} from "${activeCircle.name}"?`;
    if (!window.confirm(msg)) return;
    try {
      await circleApi.removeMember(activeCircle.id, member.id);
      await loadCircles();
      setNotice({
        tone: "info",
        text: isSelf ? `Left "${activeCircle.name}".` : `Removed ${member.display_name}.`,
      });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "Action failed.",
      });
    }
  };

  const handleRotateCode = async () => {
    if (!activeCircle) return;
    await circleApi.rotateInviteCode(activeCircle.id);
    await loadCircles();
    setNotice({ tone: "ok", text: "Generated a fresh 6-character invite code!" });
  };

  const placeDraft: PlaceDraftPreview | null =
    placeLat && placeLon && !Number.isNaN(Number(placeLat)) && !Number.isNaN(Number(placeLon))
      ? {
          name: placeName || "New Place",
          lat: Number(placeLat),
          lon: Number(placeLon),
          radius_m: placeRadius,
        }
      : null;

  if (!authReady) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#070b14] text-sm text-slate-400">
        Starting Meerkat Circle…
      </div>
    );
  }

  // ==================== UNAUTHENTICATED WELCOME & SIGN-IN ====================
  if (!token) {
    return (
      <main className="min-h-screen bg-[#070b14] text-slate-50">
        <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/15 ring-1 ring-emerald-500/40">
              <Compass className="h-5 w-5 text-emerald-400" />
            </div>
            <div>
              <span className="text-base font-bold tracking-tight text-white">
                Meerkat Circle
              </span>
              <span className="ml-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
                by OpenMeerkat
              </span>
            </div>
          </div>
          <div className="flex items-center gap-4 text-xs font-medium text-slate-300">
            <Link href="/join" className="hover:text-emerald-400">
              Have an invite code?
            </Link>
            <Link href="/pricing" className="hover:text-emerald-400">
              Pricing
            </Link>
          </div>
        </header>

        <section className="mx-auto grid max-w-6xl gap-10 px-6 pb-16 pt-6 lg:grid-cols-12 lg:items-start">
          <div className="space-y-6 lg:col-span-6 lg:pt-4">
            <div className="inline-flex items-center gap-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-semibold text-emerald-300">
              <Sparkles className="h-3.5 w-3.5" />
              1 person pays · Everyone else joins completely free
            </div>

            <h1 className="text-4xl font-extrabold tracking-tight text-white sm:text-5xl">
              Private Friends &amp; Family location sharing, without the creepy ads.
            </h1>

            <p className="text-base leading-relaxed text-slate-300">
              See where your family and close friends are on clean day &amp; night street maps,
              get instant arrival &amp; departure alerts at Home or School, and view daily routes —
              completely private and ad-free.
            </p>

            {joinPreview && (
              <div className="rounded-2xl border border-emerald-500/40 bg-emerald-500/10 p-4">
                <p className="text-xs font-semibold uppercase tracking-wider text-emerald-300">
                  Invite Code Ready · {joinPreview.invite_code}
                </p>
                <p className="mt-1 text-base font-bold text-white">
                  {joinPreview.organizer_name} invited you to join &ldquo;{joinPreview.circle_name}&rdquo;
                </p>
                <p className="mt-0.5 text-xs text-slate-300">
                  Sign in or create your free account on the right to join at $0/mo.
                </p>
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-2xl border border-slate-800 bg-[#0d1321] p-4">
                <p className="text-sm font-bold text-white">Family Circle</p>
                <p className="mt-1 text-2xl font-extrabold text-emerald-400">
                  $4.99<span className="text-xs font-medium text-slate-400">/mo</span>
                  <span className="ml-2 text-xs font-normal text-slate-400">or $49/yr</span>
                </p>
                <p className="mt-1 text-xs text-slate-400">
                  Up to <strong>6 people</strong> · Only 1 person pays, 5 join free · Unlimited Places · 7-day routes
                </p>
              </div>
              <div className="rounded-2xl border border-slate-800 bg-[#0d1321] p-4">
                <p className="text-sm font-bold text-white">Extended Circle</p>
                <p className="mt-1 text-2xl font-extrabold text-sky-400">
                  $8.99<span className="text-xs font-medium text-slate-400">/mo</span>
                  <span className="ml-2 text-xs font-normal text-slate-400">or $89/yr</span>
                </p>
                <p className="mt-1 text-xs text-slate-400">
                  Up to <strong>15 people</strong> · Only 1 person pays, 14 join free · 5 circles · 30-day routes
                </p>
              </div>
            </div>
          </div>

          {/* Auth Card: Shares Live Clerk Production + Email/Password fallback */}
          <div className="lg:col-span-6">
            <div className="rounded-2xl border border-slate-800 bg-[#0d1321] p-6 shadow-2xl">
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <h2 className="text-lg font-bold text-white">
                    {authMode === "signin" ? "Sign in to Meerkat Circle" : "Create your free account"}
                  </h2>
                  <p className="text-xs text-slate-400">
                    Sign in with Apple, Google, or your email address
                  </p>
                </div>
                <div className="inline-flex rounded-lg border border-slate-700 bg-[#070b14] p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setAuthMode("signin")}
                    className={`rounded-md px-2.5 py-1 font-medium ${
                      authMode === "signin" ? "bg-emerald-500 text-slate-950" : "text-slate-400"
                    }`}
                  >
                    Sign in
                  </button>
                  <button
                    type="button"
                    onClick={() => setAuthMode("signup")}
                    className={`rounded-md px-2.5 py-1 font-medium ${
                      authMode === "signup" ? "bg-emerald-500 text-slate-950" : "text-slate-400"
                    }`}
                  >
                    Sign up
                  </button>
                </div>
              </div>

              {isClerkEnabled ? (
                <ClerkCircleSignIn mode={authMode} />
              ) : (
                <form onSubmit={handlePasswordAuth} className="space-y-3.5">
                  {authMode === "signup" && (
                    <div>
                      <label className="mb-1 block text-xs font-medium text-slate-300">
                        Your Name
                      </label>
                      <input
                        type="text"
                        value={nameInput}
                        onChange={(e) => setNameInput(e.target.value)}
                        placeholder="e.g. Maya Rivera"
                        className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
                      />
                    </div>
                  )}
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-300">
                      Email Address
                    </label>
                    <input
                      type="email"
                      required
                      value={emailInput}
                      onChange={(e) => setEmailInput(e.target.value)}
                      placeholder="you@example.com"
                      className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-300">
                      Password
                    </label>
                    <input
                      type="password"
                      required
                      minLength={authMode === "signup" ? 8 : 1}
                      value={passwordInput}
                      onChange={(e) => setPasswordInput(e.target.value)}
                      placeholder={authMode === "signup" ? "At least 8 characters" : "••••••••"}
                      className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
                    />
                  </div>

                  {authError && (
                    <p className="rounded-xl border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                      {authError}
                    </p>
                  )}

                  <button
                    type="submit"
                    disabled={authBusy}
                    className="w-full rounded-xl bg-emerald-500 px-4 py-3 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
                  >
                    {authBusy
                      ? "Please wait…"
                      : authMode === "signup"
                        ? "Create Free Account"
                        : "Sign In"}
                  </button>
                </form>
              )}
              <p className="mt-4 text-center text-[11px] leading-relaxed text-slate-500">
                We never track you without permission or share your location with anyone outside
                your chosen Circle.{" "}
                <Link href="/privacy" className="text-slate-300 underline hover:text-emerald-400">
                  Privacy Policy
                </Link>{" "}
                ·{" "}
                <Link href="/terms" className="text-slate-300 underline hover:text-emerald-400">
                  Terms of Service
                </Link>
              </p>
            </div>
          </div>
        </section>

        <footer className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 border-t border-slate-800/80 px-6 py-6 text-xs text-slate-500">
          <span>Meerkat Circle by OpenMeerkat · Private &amp; Ad-Free</span>
          <div className="flex items-center gap-5">
            <Link href="/privacy" className="hover:text-emerald-400">
              Privacy Policy
            </Link>
            <Link href="/terms" className="hover:text-emerald-400">
              Terms of Service
            </Link>
            <Link href="/pricing" className="hover:text-emerald-400">
              Pricing
            </Link>
          </div>
        </footer>
      </main>
    );
  }

  // ==================== AUTHENTICATED ONBOARDING (0 CIRCLES) ====================
  if (!loadingCircles && circles.length === 0) {
    return (
      <main className="min-h-screen bg-[#070b14] text-slate-50">
        <header className="mx-auto flex max-w-5xl items-center justify-between px-6 py-5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/15 ring-1 ring-emerald-500/40">
              <Compass className="h-5 w-5 text-emerald-400" />
            </div>
            <div>
              <p className="text-sm font-bold text-white">Meerkat Circle</p>
              <p className="text-[11px] text-slate-400">{me?.email}</p>
            </div>
          </div>
          {isClerkEnabled ? (
            <ClerkAccountMenu onLocalSignOut={handleLocalSignOut} />
          ) : (
            <button
              type="button"
              onClick={handleLocalSignOut}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
            >
              <LogOut className="h-3.5 w-3.5" /> Sign out
            </button>
          )}
        </header>

        <section className="mx-auto max-w-4xl px-6 pb-16 pt-4">
          <div className="text-center">
            <h1 className="text-3xl font-extrabold text-white">
              Welcome{me?.display_name ? `, ${me.display_name}` : ""}!
            </h1>
            <p className="mt-2 text-sm text-slate-400">
              Join an existing circle for free with a 6-character code, or start your own circle.
            </p>
          </div>

          {notice && (
            <div
              className={`mt-5 rounded-xl border px-4 py-3 text-xs ${
                notice.tone === "err"
                  ? "border-red-500/40 bg-red-500/10 text-red-200"
                  : "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
              }`}
            >
              {notice.text}
            </div>
          )}

          <div className="mt-8 grid gap-6 md:grid-cols-2">
            {/* Join Free Card */}
            <form
              onSubmit={handleJoinCircle}
              className="flex flex-col justify-between rounded-2xl border border-emerald-500/40 bg-[#0d1321] p-6"
            >
              <div className="space-y-4">
                <div className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-2.5 py-1 text-[11px] font-semibold text-emerald-300">
                  <UserPlus className="h-3.5 w-3.5" /> Always Free for Invited Members
                </div>
                <h2 className="text-xl font-bold text-white">Join a Circle</h2>
                <p className="text-xs text-slate-400">
                  Enter the 6-character code from your family or group organizer. No credit card needed.
                </p>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-300">
                    6-Character Invite Code
                  </label>
                  <input
                    type="text"
                    maxLength={7}
                    value={joinCode}
                    onChange={(e) => setJoinCode(e.target.value.toUpperCase())}
                    placeholder="MK7F4Q"
                    className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-4 py-3 text-center font-mono text-2xl font-bold tracking-[0.25em] text-emerald-400 placeholder:text-slate-600 focus:border-emerald-500 focus:outline-none"
                  />
                </div>

                {joinPreview && (
                  <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs">
                    <p className="font-semibold text-white">{joinPreview.circle_name}</p>
                    <p className="text-slate-300">
                      Organized by {joinPreview.organizer_name} · {joinPreview.member_count}/
                      {joinPreview.max_members} people ·{" "}
                      {joinPreview.is_full ? "Circle full" : "Free seat available"}
                    </p>
                  </div>
                )}
                {joinPreviewError && (
                  <p className="text-xs text-amber-300">{joinPreviewError}</p>
                )}

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-300">
                    Your Display Name (optional)
                  </label>
                  <input
                    type="text"
                    value={joinDisplayName}
                    onChange={(e) => setJoinDisplayName(e.target.value)}
                    placeholder={me?.display_name || "e.g. Alex"}
                    className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={circleActionBusy}
                className="mt-6 w-full rounded-xl bg-emerald-500 px-4 py-3 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
              >
                {circleActionBusy ? "Joining…" : "Join Circle for Free"}
              </button>
            </form>

            {/* Create Circle Card */}
            <form
              onSubmit={handleCreateCircle}
              className="flex flex-col justify-between rounded-2xl border border-slate-700/80 bg-[#0d1321] p-6"
            >
              <div className="space-y-4">
                {me?.plan && me.plan.tier !== "free" ? (
                  <div className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-2.5 py-1 text-[11px] font-semibold text-emerald-300">
                    <Sparkles className="h-3.5 w-3.5" /> {me.plan.title} Active · Up to{" "}
                    {me.plan.max_members} People
                  </div>
                ) : (
                  <div className="inline-flex items-center gap-1.5 rounded-full bg-indigo-500/15 px-2.5 py-1 text-[11px] font-semibold text-indigo-300">
                    <Sparkles className="h-3.5 w-3.5" /> Start Free · Upgrade Anytime
                  </div>
                )}
                <h2 className="text-xl font-bold text-white">Create Your Circle</h2>
                <p className="text-xs text-slate-400">
                  {me?.plan && me.plan.tier !== "free"
                    ? `Your ${me.plan.title} plan is already active — invite up to ${me.plan.max_members} family members or friends for free with a 6-character code.`
                    : "Start with a free 2-person preview, or upgrade to Family Circle (6 people, $4.99/mo) or Extended Circle (15 people, $8.99/mo)."}
                </p>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-300">
                    Circle Name
                  </label>
                  <input
                    type="text"
                    required
                    value={createName}
                    onChange={(e) => setCreateName(e.target.value)}
                    placeholder="e.g. The Rivera Family"
                    className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-300">
                    Your Name in Circle (optional)
                  </label>
                  <input
                    type="text"
                    value={createDisplayName}
                    onChange={(e) => setCreateDisplayName(e.target.value)}
                    placeholder={me?.display_name || "e.g. Mom / Maya"}
                    className="w-full rounded-xl border border-slate-700 bg-[#070b14] px-3.5 py-2.5 text-sm text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={circleActionBusy}
                className="mt-6 w-full rounded-xl bg-slate-100 px-4 py-3 text-sm font-semibold text-slate-950 transition hover:bg-white disabled:opacity-60"
              >
                {circleActionBusy ? "Creating…" : "Create Circle & Get 6-Char Code"}
              </button>
            </form>
          </div>

          {circleTierRank(me?.plan?.tier) < 2 && (
            <div className="mt-10">
              <PricingCards
                plans={plans}
                activeTier={me?.plan?.tier || "free"}
                isAuthenticated
              />
            </div>
          )}
        </section>
      </main>
    );
  }

  // ==================== MAIN LIVE MAP & CIRCLE WORKSPACE ====================
  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-[#070b14] text-slate-50 lg:flex-row">
      {/* Left Sidebar (Desktop) / Top+Bottom controls on Mobile */}
      <aside className="flex h-[48vh] w-full shrink-0 flex-col border-b border-slate-800 bg-[#0b101d] lg:h-screen lg:w-[390px] lg:border-b-0 lg:border-r">
        {/* Header & Circle Switcher */}
        <div className="flex items-center justify-between gap-2 border-b border-slate-800/90 px-4 py-3">
          <div className="flex min-w-0 items-center gap-2">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-500/15 ring-1 ring-emerald-500/40">
              <Compass className="h-4 w-4 text-emerald-400" />
            </div>
            <div className="relative min-w-0">
              <select
                value={activeCircle?.id || ""}
                onChange={(e) => {
                  setActiveCircleId(e.target.value);
                  setActiveTrail(null);
                }}
                aria-label="Select circle"
                className="max-w-[175px] appearance-none truncate rounded-lg bg-transparent py-1 pr-6 text-sm font-bold text-white focus:outline-none"
              >
                {circles.map((c) => (
                  <option key={c.id} value={c.id} className="bg-[#0d1321] text-white">
                    {c.name} ({c.member_count}/{c.max_members})
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-0 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setShowNewCircleModal(true)}
              title="Create or join another circle"
              className="rounded-lg border border-slate-700/80 p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              <Plus className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => void loadCircles()}
              title="Refresh locations"
              className="rounded-lg border border-slate-700/80 p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              <RefreshCw className={`h-4 w-4 ${loadingCircles ? "animate-spin" : ""}`} />
            </button>
            {isClerkEnabled ? (
              <ClerkAccountMenu onLocalSignOut={handleLocalSignOut} />
            ) : (
              <button
                type="button"
                onClick={handleLocalSignOut}
                title="Sign out"
                className="rounded-lg border border-slate-700/80 p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white"
              >
                <LogOut className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>

        {/* Quick Action Strip: I'm Here, Sharing ON/OFF, SOS */}
        {activeCircle && (
          <div className="space-y-1.5 border-b border-slate-800/80 bg-[#080d18] px-4 py-2.5">
            <div className="grid grid-cols-3 gap-2">
              <button
                type="button"
                disabled={checkinBusy}
                onClick={() => void handleCheckinNow("checkin")}
                className="flex items-center justify-center gap-1.5 rounded-xl bg-emerald-500 px-2.5 py-2.5 text-xs font-bold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
              >
                <Navigation className="h-3.5 w-3.5" />
                {checkinBusy ? "Updating…" : "I'm Here"}
              </button>
              <button
                type="button"
                onClick={() => void handleToggleSharing()}
                className={`flex items-center justify-center gap-1.5 rounded-xl border px-2 py-2.5 text-xs font-semibold transition ${
                  activeCircle.my_sharing_enabled
                    ? "border-slate-700 bg-slate-900 text-emerald-300 hover:bg-slate-800"
                    : "border-amber-500/50 bg-amber-500/15 text-amber-300"
                }`}
              >
                {activeCircle.my_sharing_enabled ? (
                  <>
                    <Eye className="h-3.5 w-3.5 text-emerald-400" /> Sharing: ON
                  </>
                ) : (
                  <>
                    <EyeOff className="h-3.5 w-3.5" /> Sharing: OFF
                  </>
                )}
              </button>
              <button
                type="button"
                disabled={checkinBusy}
                onClick={() => void handleCheckinNow("sos")}
                className="flex items-center justify-center gap-1.5 rounded-xl border border-red-500/40 bg-red-500/10 px-2.5 py-2.5 text-xs font-bold text-red-300 transition hover:bg-red-500/20 disabled:opacity-60"
              >
                <AlertTriangle className="h-3.5 w-3.5" />
                SOS
              </button>
            </div>
            {!activeCircle.my_sharing_enabled && (
              <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-[11px] text-amber-200">
                Your location is paused. Click <strong>Sharing: OFF</strong> anytime to turn it back on.
              </p>
            )}
          </div>
        )}

        {/* Toast / Notice */}
        {notice && (
          <div
            className={`mx-4 mt-2.5 flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs ${
              notice.tone === "err"
                ? "border-red-500/40 bg-red-500/10 text-red-200"
                : notice.tone === "ok"
                  ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
                  : "border-sky-500/40 bg-sky-500/10 text-sky-200"
            }`}
          >
            <span>{notice.text}</span>
            <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* Active Route Pill */}
        {activeTrail && activeCircle && (
          <div className="mx-4 mt-2.5 flex items-center justify-between gap-2 rounded-xl border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs text-sky-100">
            <div className="flex items-center gap-2 truncate">
              <Route className="h-3.5 w-3.5 shrink-0 text-sky-400" />
              <span className="truncate font-medium">
                {activeTrail.displayName}&apos;s Route · {activeTrail.points.length} stops
              </span>
            </div>
            <div className="flex items-center gap-1">
              {[24, 168].map((h) => (
                <button
                  key={h}
                  type="button"
                  disabled={trailLoading || h > activeCircle.plan.history_hours}
                  onClick={() => {
                    setTrailHours(h);
                    const member = activeCircle.members.find(
                      (m) => m.id === activeTrail.memberId,
                    );
                    if (member) void handleLoadTrail(member, h);
                  }}
                  className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                    trailHours === h
                      ? "bg-sky-500 text-slate-950"
                      : "bg-slate-800 text-slate-300 disabled:opacity-40"
                  }`}
                >
                  {h === 24 ? "24h" : "7d"}
                </button>
              ))}
              <button
                type="button"
                onClick={() => setActiveTrail(null)}
                className="ml-1 rounded p-0.5 text-slate-300 hover:bg-slate-800"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        )}

        {/* Tabs: Family | Places | Activity */}
        <div className="grid grid-cols-3 gap-1 border-b border-slate-800 px-4 pt-3">
          {(
            [
              ["people", "Family", Users],
              ["places", "Places", Home],
              ["activity", "Activity", Bell],
            ] as const
          ).map(([id, label, Icon]) => (
            <button
              key={id}
              type="button"
              onClick={() => setSidebarTab(id)}
              className={`flex items-center justify-center gap-1.5 border-b-2 pb-2.5 text-xs font-semibold transition ${
                sidebarTab === id
                  ? "border-emerald-400 text-emerald-400"
                  : "border-transparent text-slate-400 hover:text-slate-200"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
              {id === "people" && activeCircle && (
                <span className="rounded-full bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                  {activeCircle.member_count}
                </span>
              )}
              {id === "places" && activeCircle && (
                <span className="rounded-full bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                  {activeCircle.places.length}
                </span>
              )}
            </button>
          ))}
        </div>

        {/* Scrollable Tab Content */}
        <div className="flex-1 overflow-y-auto px-4 py-3">
          {activeCircle && sidebarTab === "people" && (
            <div className="space-y-2.5">
              {activeCircle.members.map((m) => {
                const mph = formatMph(m.location?.speed_mps);
                const isSelf = m.id === activeCircle.my_member_id;
                return (
                  <div
                    key={m.id}
                    className="rounded-xl border border-slate-800/90 bg-[#101727] p-3 transition hover:border-slate-700"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          if (m.location) {
                            setFocusTarget({
                              lat: m.location.lat,
                              lon: m.location.lon,
                              zoom: 15,
                              seq: Date.now(),
                            });
                          }
                        }}
                        className="flex min-w-0 flex-1 items-center gap-3 text-left"
                      >
                        <div
                          className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white ring-2 ring-slate-900"
                          style={{ backgroundColor: m.avatar_color }}
                        >
                          {m.initials}
                          <span
                            className={`absolute -bottom-0.5 -right-0.5 h-3 w-3 rounded-full border-2 border-[#101727] ${
                              m.status === "ONLINE"
                                ? "bg-emerald-400"
                                : m.status === "STALE"
                                  ? "bg-amber-400"
                                  : "bg-slate-500"
                            }`}
                          />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-1.5">
                            <p className="truncate text-sm font-semibold text-white">
                              {m.display_name}
                            </p>
                            {isSelf && (
                              <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-300">
                                You
                              </span>
                            )}
                            {m.is_payer && (
                              <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                                Organizer
                              </span>
                            )}
                            {m.teen_driver_enabled && (
                              <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                                Teen Driver
                              </span>
                            )}
                          </div>
                          <p className="mt-0.5 truncate text-xs text-slate-400">
                            {!m.sharing_enabled
                              ? "Location paused right now"
                              : m.location?.zone
                                ? `At ${m.location.zone} · ${relativeTime(m.location.updated_at || m.last_seen)}`
                                : m.location
                                  ? `${mph ? `Driving ${mph} · ` : ""}${relativeTime(m.location.updated_at || m.last_seen)}`
                                  : "Waiting for first location update"}
                          </p>
                        </div>
                      </button>

                      {typeof m.battery_pct === "number" && (
                        <span
                          className={`inline-flex items-center gap-0.5 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                            m.battery_pct <= 20
                              ? "border-red-500/40 bg-red-500/10 text-red-300"
                              : "border-slate-700 bg-slate-900 text-slate-300"
                          }`}
                        >
                          {m.battery_charging ? (
                            <BatteryCharging className="h-3 w-3 text-emerald-400" />
                          ) : (
                            <Battery className="h-3 w-3" />
                          )}
                          {Math.round(m.battery_pct)}%
                        </span>
                      )}
                    </div>

                    <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-slate-800/70 pt-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {m.location && (
                          <button
                            type="button"
                            onClick={() =>
                              setFocusTarget({
                                lat: m.location!.lat,
                                lon: m.location!.lon,
                                zoom: 16,
                                seq: Date.now(),
                              })
                            }
                            className="inline-flex items-center gap-1 rounded-lg bg-slate-800/90 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
                          >
                            <Crosshair className="h-3.5 w-3.5 text-emerald-400" /> Map
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={trailLoading || !m.sharing_enabled}
                          onClick={() => void handleLoadTrail(m)}
                          className="inline-flex items-center gap-1 rounded-lg bg-slate-800/90 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-40"
                        >
                          <Route className="h-3.5 w-3.5 text-sky-400" /> Route
                        </button>
                        {(activeCircle.is_payer || m.teen_driver_enabled) && (
                          <button
                            type="button"
                            onClick={() => setDriverSafetyMember(m)}
                            className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium ${
                              m.teen_driver_enabled
                                ? "bg-sky-500/20 text-sky-200 ring-1 ring-sky-500/40 hover:bg-sky-500/30"
                                : "bg-slate-800/90 text-slate-300 hover:bg-slate-700"
                            }`}
                          >
                            <Car className="h-3.5 w-3.5" /> Driving
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setCareModalMember(m)}
                          className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium ${
                            (m.watches?.length || 0) > 0 || m.night_wander_enabled || m.ice?.has_info
                              ? "bg-emerald-500/15 text-emerald-200 ring-1 ring-emerald-500/40 hover:bg-emerald-500/25"
                              : "bg-slate-800/90 text-slate-300 hover:bg-slate-700"
                          }`}
                        >
                          <Watch className="h-3.5 w-3.5" />
                          {(m.watches?.length || 0) > 0
                            ? `Care · ${m.watches!.length} Watch`
                            : "Care & Watch"}
                        </button>
                      </div>

                      {!m.is_payer && (isSelf || activeCircle.is_payer) && (
                        <button
                          type="button"
                          onClick={() => void handleRemoveOrLeave(m)}
                          className="rounded-lg px-2 py-1 text-xs text-slate-400 hover:bg-red-500/10 hover:text-red-300"
                        >
                          {isSelf ? "Leave" : "Remove"}
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}

              {/* Invite People CTA */}
              <button
                type="button"
                onClick={() => setShowInviteModal(true)}
                className="flex w-full items-center justify-center gap-2 rounded-xl border border-dashed border-emerald-500/40 bg-emerald-500/5 px-4 py-3.5 text-xs font-semibold text-emerald-300 transition hover:bg-emerald-500/15"
              >
                <UserPlus className="h-4 w-4" />
                Invite Family Free · Code {activeCircle.invite_code} ({activeCircle.seats_remaining}{" "}
                seat{activeCircle.seats_remaining === 1 ? "" : "s"} left)
              </button>
            </div>
          )}

          {activeCircle && sidebarTab === "places" && (
            <div className="space-y-3">
              {activeCircle.places.length === 0 ? (
                <div className="rounded-xl border border-slate-800 bg-[#101727] p-4 text-center text-xs text-slate-400">
                  No Saved Places yet. Add Home, School, or Work to get automatic arrival &amp; departure alerts.
                </div>
              ) : (
                activeCircle.places.map((p) => (
                  <div
                    key={p.id}
                    className="flex items-center justify-between gap-2 rounded-xl border border-slate-800 bg-[#101727] p-3"
                  >
                    <button
                      type="button"
                      onClick={() =>
                        setFocusTarget({ lat: p.lat, lon: p.lon, zoom: 15, seq: Date.now() })
                      }
                      className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
                    >
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400">
                        <MapPin className="h-4 w-4" />
                      </div>
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold text-white">{p.name}</p>
                        <p className="text-[11px] text-slate-400">
                          ~{Math.round(p.radius_m * 3.28084)} ft zone ·{" "}
                          {[
                            p.alert_on_enter ? "Arrive" : null,
                            p.alert_on_exit ? "Leave" : null,
                          ]
                            .filter(Boolean)
                            .join(" & ") || "Silent"}
                        </p>
                      </div>
                    </button>
                    {activeCircle.is_payer && (
                      <button
                        type="button"
                        onClick={() => void handleDeletePlace(p.id, p.name)}
                        className="rounded-lg p-1.5 text-slate-400 hover:bg-red-500/10 hover:text-red-300"
                        aria-label={`Delete ${p.name}`}
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                ))
              )}

              {/* Create Place form for Organizer (zero lat/lon typing required!) */}
              {activeCircle.is_payer && (
                <form
                  onSubmit={handleSavePlace}
                  className="space-y-3 rounded-xl border border-slate-800 bg-[#0d1321] p-4"
                >
                  <div>
                    <h3 className="text-xs font-bold text-white">
                      Save a Place (Arrive &amp; Leave Alerts)
                    </h3>
                    <p className="mt-0.5 text-[11px] text-slate-400">
                      Pick a name, then tap the map or use your current location.
                    </p>
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    {PLACE_PRESETS.map((preset) => (
                      <button
                        key={preset}
                        type="button"
                        onClick={() => setPlaceName(preset)}
                        className={`rounded-full border px-2.5 py-1 text-[11px] font-medium ${
                          placeName === preset
                            ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                            : "border-slate-700 bg-slate-900 text-slate-300 hover:border-emerald-500/50 hover:text-white"
                        }`}
                      >
                        {preset}
                      </button>
                    ))}
                  </div>

                  <input
                    type="text"
                    required
                    value={placeName}
                    onChange={(e) => setPlaceName(e.target.value)}
                    placeholder="Place name (e.g. Home, School, Work)"
                    className="w-full rounded-lg border border-slate-700 bg-[#070b14] px-3 py-2 text-xs text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
                  />

                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => setPickingPlace((v) => !v)}
                      className={`rounded-lg px-2.5 py-2 text-xs font-semibold ${
                        pickingPlace
                          ? "bg-sky-500 text-slate-950"
                          : "border border-sky-500/40 bg-sky-500/10 text-sky-300 hover:bg-sky-500/20"
                      }`}
                    >
                      {pickingPlace ? "Tap Map Now…" : "Tap on Map"}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (!navigator.geolocation) {
                          setNotice({ tone: "err", text: "Location is unavailable in this browser." });
                          return;
                        }
                        navigator.geolocation.getCurrentPosition(
                          (pos) => {
                            setPlaceLat(pos.coords.latitude.toFixed(6));
                            setPlaceLon(pos.coords.longitude.toFixed(6));
                            setFocusTarget({
                              lat: pos.coords.latitude,
                              lon: pos.coords.longitude,
                              zoom: 15,
                              seq: Date.now(),
                            });
                            setNotice({ tone: "ok", text: "Using your current location! Click Save Place." });
                          },
                          () => setNotice({ tone: "err", text: "Could not read your current location." }),
                        );
                      }}
                      className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-2 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/20"
                    >
                      Use My Spot
                    </button>
                  </div>

                  {placeLat && placeLon && (
                    <p className="text-[11px] text-emerald-300">
                      ✓ Pin dropped on map — ready to save
                    </p>
                  )}

                  <div>
                    <p className="mb-1.5 text-[11px] text-slate-400">Area Size</p>
                    <div className="grid grid-cols-3 gap-1.5">
                      {(
                        [
                          [100, "Home (~330 ft)"],
                          [200, "School (~650 ft)"],
                          [500, "Campus (~1600 ft)"],
                        ] as const
                      ).map(([meters, label]) => (
                        <button
                          key={meters}
                          type="button"
                          onClick={() => setPlaceRadius(meters)}
                          className={`rounded-lg border px-2 py-1.5 text-[11px] font-medium ${
                            placeRadius === meters
                              ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                              : "border-slate-700 bg-[#070b14] text-slate-300"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div>
                    <p className="mb-1.5 text-[11px] text-slate-400">
                      Optional Slow Zone Speed Limit (Teen Driver)
                    </p>
                    <div className="grid grid-cols-4 gap-1.5">
                      {(
                        [
                          [null, "None"],
                          [20, "20 mph"],
                          [25, "25 mph"],
                          [35, "35 mph"],
                        ] as const
                      ).map(([mph, label]) => (
                        <button
                          key={label}
                          type="button"
                          onClick={() => setPlaceMaxSpeed(mph)}
                          className={`rounded-lg border px-2 py-1.5 text-[11px] font-medium ${
                            placeMaxSpeed === mph
                              ? "border-sky-400 bg-sky-500/20 text-sky-200"
                              : "border-slate-700 bg-[#070b14] text-slate-300"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="flex items-center gap-4 text-xs text-slate-300">
                    <label className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={alertEnter}
                        onChange={(e) => setAlertEnter(e.target.checked)}
                        className="accent-emerald-500"
                      />
                      Alert on arrival
                    </label>
                    <label className="flex items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={alertExit}
                        onChange={(e) => setAlertExit(e.target.checked)}
                        className="accent-emerald-500"
                      />
                      Alert on departure
                    </label>
                  </div>

                  <button
                    type="submit"
                    disabled={placeBusy}
                    className="w-full rounded-xl bg-emerald-500 px-3 py-2.5 text-xs font-bold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-60"
                  >
                    {placeBusy ? "Saving…" : "Save Place"}
                  </button>
                </form>
              )}
            </div>
          )}

          {activeCircle && sidebarTab === "activity" && (
            <div className="space-y-2">
              {activeCircle.recent_events.length === 0 ? (
                <p className="py-6 text-center text-xs text-slate-400">
                  Arrival, departure, speeding, and check-in events appear here in real time.
                </p>
              ) : (
                activeCircle.recent_events.map((ev) => (
                  <div
                    key={ev.id}
                    className={`rounded-xl border p-3 text-xs ${
                      ev.kind === "sos"
                        ? "border-red-500/50 bg-red-500/15 text-red-100"
                        : ev.kind === "speeding" || ev.kind === "curfew_driving"
                          ? "border-amber-500/45 bg-amber-500/15 text-amber-100"
                          : "border-slate-800 bg-[#101727] text-slate-200"
                    }`}
                  >
                    <p className="font-medium">{ev.message}</p>
                    <div className="mt-1 flex items-center justify-between text-[11px] text-slate-400">
                      <span>{relativeTime(ev.created_at)}</span>
                      {typeof ev.lat === "number" && typeof ev.lon === "number" && (
                        <button
                          type="button"
                          onClick={() =>
                            setFocusTarget({
                              lat: ev.lat!,
                              lon: ev.lon!,
                              zoom: 16,
                              seq: Date.now(),
                            })
                          }
                          className="text-emerald-400 hover:underline"
                        >
                          View on map →
                        </button>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}
        </div>

        {/* Footer Plan & 1-Payer Upgrade Bar */}
        {activeCircle && (
          <div className="border-t border-slate-800 bg-[#080d18] px-4 py-3">
            <div className="flex items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="flex items-center gap-1.5 text-xs font-semibold text-white">
                  <Shield className="h-3.5 w-3.5 text-emerald-400" />
                  {activeCircle.plan.title}
                </p>
                <p className="truncate text-[11px] text-slate-400">
                  {activeCircle.is_payer
                    ? `${activeCircle.member_count}/${activeCircle.max_members} people · 1-payer plan`
                    : "Joined free · Covered by circle organizer"}
                </p>
              </div>
              {activeCircle.is_payer && (
                <button
                  type="button"
                  onClick={() => setShowPricingModal(true)}
                  className="shrink-0 rounded-lg bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-300 ring-1 ring-emerald-500/40 hover:bg-emerald-500/25"
                >
                  {activeCircle.plan.tier === "extended_circle" ? "Plans" : "Upgrade"}
                </button>
              )}
            </div>
            <div className="mt-2 flex items-center gap-3 border-t border-slate-800/80 pt-2 text-[11px] text-slate-500">
              <Link href="/privacy" className="hover:text-emerald-400">
                Privacy Policy
              </Link>
              <span>·</span>
              <Link href="/terms" className="hover:text-emerald-400">
                Terms of Service
              </Link>
            </div>
          </div>
        )}
      </aside>

      {/* Right / Full-Bleed OpenFreeMap + MapLibre GL Canvas */}
      <main className="relative flex-1">
        <CircleMap
          members={activeCircle?.members || []}
          places={activeCircle?.places || []}
          focusTarget={focusTarget}
          activeTrail={activeTrail}
          placeDraft={placeDraft}
          pickingPlace={pickingPlace}
          onMapClick={(lat, lon) => {
            if (pickingPlace) {
              setPlaceLat(lat.toFixed(6));
              setPlaceLon(lon.toFixed(6));
              setPickingPlace(false);
              setSidebarTab("places");
              setNotice({
                tone: "info",
                text: `Place pin set (${lat.toFixed(4)}, ${lon.toFixed(4)}). Name it and click Save Place.`,
              });
            }
          }}
        />
      </main>

      {/* Modals */}
      {driverSafetyMember && activeCircle && (
        <DriverSafetyModal
          circleId={activeCircle.id}
          member={driverSafetyMember}
          canEdit={activeCircle.is_payer}
          onClose={() => setDriverSafetyMember(null)}
          onSaved={loadCircles}
          onFocusSpot={(lat, lon) =>
            setFocusTarget({ lat, lon, zoom: 16, seq: Date.now() })
          }
        />
      )}

      {careModalMember && activeCircle && (
        <FamilyCareModal
          circleId={activeCircle.id}
          member={
            activeCircle.members.find((x) => x.id === careModalMember.id) || careModalMember
          }
          places={activeCircle.places}
          canEdit={activeCircle.is_payer || careModalMember.id === activeCircle.my_member_id}
          onClose={() => setCareModalMember(null)}
          onSaved={loadCircles}
        />
      )}

      {showInviteModal && activeCircle && (
        <InviteModal
          circle={activeCircle}
          onClose={() => setShowInviteModal(false)}
          onRotateCode={handleRotateCode}
          onOpenPricing={() => setShowPricingModal(true)}
        />
      )}

      {showPricingModal && (
        <PricingModal
          plans={plans}
          activeTier={
            circleTierRank(me?.plan?.tier) >
            circleTierRank(activeCircle?.plan.tier)
              ? me?.plan?.tier || "free"
              : activeCircle?.plan.tier || me?.plan?.tier || "free"
          }
          circleId={activeCircle?.id}
          isAuthenticated
          onClose={() => setShowPricingModal(false)}
        />
      )}

      {showNewCircleModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-2xl border border-slate-700/80 bg-[#0d1321] p-6 shadow-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-white">Add or Join a Circle</h2>
              <button
                type="button"
                onClick={() => setShowNewCircleModal(false)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handleJoinCircle} className="mt-4 space-y-2.5 border-b border-slate-800 pb-5">
              <p className="text-xs font-semibold text-emerald-300">
                Join Free with a 6-Character Code
              </p>
              <div className="flex gap-2">
                <input
                  type="text"
                  maxLength={7}
                  value={joinCode}
                  onChange={(e) => setJoinCode(e.target.value.toUpperCase())}
                  placeholder="MK7F4Q"
                  className="flex-1 rounded-xl border border-slate-700 bg-[#070b14] px-3 py-2 font-mono text-base font-bold tracking-widest text-emerald-400"
                />
                <button
                  type="submit"
                  disabled={circleActionBusy}
                  className="rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-emerald-400"
                >
                  Join Free
                </button>
              </div>
              {joinPreview && (
                <p className="text-[11px] text-slate-300">
                  {joinPreview.circle_name} ({joinPreview.member_count}/{joinPreview.max_members})
                </p>
              )}
            </form>

            <form onSubmit={handleCreateCircle} className="mt-4 space-y-2.5">
              <p className="text-xs font-semibold text-slate-300">Or Create a New Circle</p>
              <div className="flex gap-2">
                <input
                  type="text"
                  required
                  value={createName}
                  onChange={(e) => setCreateName(e.target.value)}
                  placeholder="e.g. Road Trip Crew"
                  className="flex-1 rounded-xl border border-slate-700 bg-[#070b14] px-3 py-2 text-xs text-white"
                />
                <button
                  type="submit"
                  disabled={circleActionBusy}
                  className="rounded-xl bg-slate-100 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-white"
                >
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
