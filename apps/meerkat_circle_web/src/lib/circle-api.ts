export interface MemberLocation {
  lat: number;
  lon: number;
  accuracy_m?: number;
  altitude_m?: number;
  speed_mps?: number;
  zone?: string;
  source?: string;
  updated_at?: string;
}

export interface CircleWatchDevice {
  id: string;
  member_id: string;
  label: string;
  platform: "watchos" | "wearos" | "garmin" | string;
  platform_title: string;
  battery_pct: number | null;
  heart_rate_bpm: number | null;
  last_lat: number | null;
  last_lon: number | null;
  last_zone: string | null;
  last_seen: string | null;
  paired_at: string | null;
  is_active: boolean;
}

export interface CircleIceCard {
  blood_type: string | null;
  allergies: string | null;
  medications: string | null;
  doctor_phone: string | null;
  notes: string | null;
  has_info: boolean;
}

export interface WatchPairCodeResponse {
  code: string;
  formatted_code: string;
  expires_at: string;
  circle_id: string;
  circle_name: string;
  member_id: string;
  member_name: string;
  platform_hint: string;
  label_hint: string;
}

export interface CircleMemberItem {
  id: string;
  display_name: string;
  email: string;
  initials: string;
  avatar_color: string;
  role: "owner" | "admin" | "member" | string;
  is_payer: boolean;
  sharing_enabled: boolean;
  teen_driver_enabled?: boolean;
  max_speed_mph?: number | null;
  speed_over_limit_mph?: number;
  curfew_enabled?: boolean;
  curfew_start?: string | null;
  curfew_end?: string | null;
  low_battery_alert_enabled?: boolean;
  low_battery_threshold?: number;
  night_wander_enabled?: boolean;
  night_wander_start?: string | null;
  night_wander_end?: string | null;
  wellness_checkin_enabled?: boolean;
  wellness_cutoff_time?: string | null;
  last_wellness_ok_at?: string | null;
  wellness_checked_in_today?: boolean;
  expected_place_name?: string | null;
  expected_by_time?: string | null;
  ice?: CircleIceCard;
  watches?: CircleWatchDevice[];
  heart_rate_bpm?: number | null;
  active_device_label?: string | null;
  node_id: string | null;
  platform: string | null;
  status: "ONLINE" | "STALE" | "OFFLINE" | "UNKNOWN" | string;
  last_seen: string | null;
  battery_pct: number | null;
  battery_charging: boolean | null;
  location: MemberLocation | null;
  joined_at: string | null;
}

export interface CirclePlace {
  id: string;
  name: string;
  lat: number;
  lon: number;
  radius_m: number;
  alert_on_enter: boolean;
  alert_on_exit: boolean;
  max_speed_mph?: number | null;
  severity: string;
  enabled: boolean;
}

export interface DrivingIncident {
  id: string;
  kind: "speeding" | "curfew_driving" | string;
  message: string;
  road_or_zone: string | null;
  lat: number | null;
  lon: number | null;
  created_at: string;
}

export interface DrivingSummary {
  member_id: string;
  display_name: string;
  days: number;
  teen_driver_enabled: boolean;
  max_speed_mph: number | null;
  speed_over_limit_mph: number;
  curfew_enabled: boolean;
  curfew_start: string | null;
  curfew_end: string | null;
  safety_score: number;
  top_speed_mph: number;
  total_miles: number;
  speeding_count: number;
  curfew_count: number;
  incidents: DrivingIncident[];
}

export interface CircleEvent {
  id: string;
  member_id: string | null;
  kind: "joined" | "checkin" | "place_enter" | "place_exit" | "sos" | "sharing_paused" | "sharing_resumed" | string;
  message: string;
  lat: number | null;
  lon: number | null;
  place_name: string | null;
  created_at: string;
}

export interface CirclePlanInfo {
  tier: string;
  title: string;
  max_members: number;
  max_places: number;
  history_hours: number;
}

export interface CircleDetail {
  id: string;
  name: string;
  invite_code: string;
  invite_code_rotated_at: string;
  client_group: string;
  plan: CirclePlanInfo;
  member_count: number;
  max_members: number;
  seats_remaining: number;
  is_full: boolean;
  is_payer: boolean;
  my_role: string;
  my_member_id: string;
  my_node_id: string | null;
  my_sharing_enabled: boolean;
  members: CircleMemberItem[];
  places: CirclePlace[];
  recent_events: CircleEvent[];
  created_at: string;
}

export interface CirclePlanCatalogItem {
  tier: "family_circle" | "extended_circle" | string;
  title: string;
  max_members: number;
  max_places: number;
  max_circles: number;
  history_hours: number;
  monthly_price_usd: number;
  yearly_price_usd: number;
  monthly_label: string;
  yearly_label: string;
  yearly_effective?: string;
  monthly_sku?: string;
  yearly_sku?: string;
  badge?: string | null;
  summary: string;
  highlights: string[];
  stripe_available?: boolean;
  annual_available?: boolean;
}

export interface InvitePreview {
  valid: boolean;
  invite_code: string;
  circle_name: string;
  organizer_name: string;
  plan_title: string;
  member_count: number;
  max_members: number;
  seats_remaining: number;
  is_full: boolean;
  joins_free: boolean;
}

export interface BreadcrumbPoint {
  lat: number;
  lon: number;
  ts: string;
  accuracy_m?: number;
  speed_mps?: number;
  battery_pct?: number;
  zone?: string;
}

export interface MemberHistoryResponse {
  member_id: string;
  node_id?: string;
  display_name: string;
  hours: number;
  max_hours: number;
  points: BreadcrumbPoint[];
  total: number;
  sharing_enabled: boolean;
}

export interface AuthSessionResponse {
  token: string;
  email: string;
  display_name: string;
  tenant: { id: string; slug: string; name: string };
}

const TOKEN_STORAGE_KEY = "meerkat_circle_hub_token";
const PENDING_CODE_KEY = "meerkat_circle_pending_invite";

export function getHubToken(): string {
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem(TOKEN_STORAGE_KEY) || "";
}

export function setHubToken(token: string): void {
  if (typeof window === "undefined") return;
  if (token) {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export function getPendingInviteCode(): string {
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem(PENDING_CODE_KEY) || "";
}

export function setPendingInviteCode(code: string): void {
  if (typeof window === "undefined") return;
  const cleaned = code.replace(/[^A-Za-z0-9]/g, "").toUpperCase().slice(0, 6);
  if (cleaned) {
    window.localStorage.setItem(PENDING_CODE_KEY, cleaned);
  } else {
    window.localStorage.removeItem(PENDING_CODE_KEY);
  }
}

export class CircleApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(
  path: string,
  opts: RequestInit & { auth?: boolean } = {},
): Promise<T> {
  const { auth = true, headers: extraHeaders, ...rest } = opts;
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...(rest.body ? { "Content-Type": "application/json" } : {}),
    ...(extraHeaders as Record<string, string> | undefined),
  };
  if (auth) {
    const token = getHubToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }
  const res = await fetch(path, { credentials: "include", ...rest, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail =
      typeof data?.detail === "string"
        ? data.detail
        : `Request failed (${res.status})`;
    throw new CircleApiError(res.status, detail);
  }
  return data as T;
}

export interface CircleAuthProviders {
  google_enabled: boolean;
  apple_enabled: boolean;
  magic_link_enabled: boolean;
  email_otp_enabled: boolean;
  passkeys_enabled: boolean;
  totp_enabled: boolean;
  password_auth_enabled: boolean;
  mobile_browser_auth_enabled: boolean;
}

export interface CircleMfaChallenge {
  mfa_required: true;
  mfa_token: string;
  email: string;
  methods: string[];
}

export const circleApi = {
  currentPrincipal: () =>
    req<{
      label: string;
      role: string;
      tenant_id: string;
      user_account_id?: string | null;
      email?: string | null;
      display_name?: string | null;
      totp_enabled?: boolean;
      passkey_count?: number;
    }>("/api/v1/auth/me"),

  logout: () =>
    req<{ ok: boolean }>("/api/v1/auth/logout", {
      method: "POST",
    }),

  getAuthProviders: () =>
    req<CircleAuthProviders>("/api/v1/auth/providers", { auth: false }),

  loginWithPassword: (email: string, password: string) =>
    req<AuthSessionResponse | CircleMfaChallenge>("/api/v1/auth/login", {
      method: "POST",
      auth: false,
      body: JSON.stringify({ email, password }),
    }),

  registerWithPassword: (
    email: string,
    password: string,
    displayName?: string,
  ) =>
    req<AuthSessionResponse>("/api/v1/auth/register", {
      method: "POST",
      auth: false,
      body: JSON.stringify({
        email,
        password,
        display_name: displayName || undefined,
      }),
    }),

  magicStart: (email: string, mobileState?: string) =>
    req<{ ok: boolean; email: string; expires_in_seconds: number }>("/api/v1/auth/magic/start", {
      method: "POST",
      auth: false,
      body: JSON.stringify({
        email,
        mobile_state: mobileState || undefined,
      }),
    }),

  magicVerify: (body: { token?: string; email?: string; code?: string }) =>
    req<AuthSessionResponse>("/api/v1/auth/magic/verify", {
      method: "POST",
      auth: false,
      body: JSON.stringify(body),
    }),

  passwordResetStart: (email: string) =>
    req<{ ok: boolean }>("/api/v1/auth/password-reset/start", {
      method: "POST",
      auth: false,
      body: JSON.stringify({ email }),
    }),

  passwordResetConfirm: (body: {
    email?: string;
    code?: string;
    token?: string;
    new_password: string;
  }) =>
    req<{ ok: boolean }>("/api/v1/auth/password-reset/confirm", {
      method: "POST",
      auth: false,
      body: JSON.stringify(body),
    }),

  passkeyLoginOptions: (email?: string) =>
    req<{ challenge_id: string; options: Record<string, unknown> }>(
      "/api/v1/auth/passkey/login/options",
      {
        method: "POST",
        auth: false,
        body: JSON.stringify(email ? { email } : {}),
      },
    ),

  passkeyLoginVerify: (challenge_id: string, credential: Record<string, unknown>) =>
    req<AuthSessionResponse>("/api/v1/auth/passkey/login/verify", {
      method: "POST",
      auth: false,
      body: JSON.stringify({ challenge_id, credential }),
    }),

  totpVerify: (mfa_token: string, code: string) =>
    req<AuthSessionResponse>("/api/v1/auth/totp/verify", {
      method: "POST",
      auth: false,
      body: JSON.stringify({ mfa_token, code }),
    }),

  completeMobileAuth: (state: string) =>
    req<{
      ok: boolean;
      email: string;
      display_name: string;
      tenant: { id: string; slug: string; name: string };
      redirect_url: string;
    }>("/api/v1/auth/mobile/complete", {
      method: "POST",
      body: JSON.stringify({ state }),
    }),

  getPlans: () =>
    req<{
      model: string;
      trial_days: number;
      free_plan: CirclePlanCatalogItem;
      plans: CirclePlanCatalogItem[];
    }>("/api/v1/circles/plans", { auth: false }),

  previewInvite: (code: string) =>
    req<InvitePreview>(`/api/v1/circles/invite/${encodeURIComponent(code)}`, {
      auth: false,
    }),

  listCircles: () =>
    req<{
      me: { email: string; display_name: string; plan: CirclePlanCatalogItem };
      circles: CircleDetail[];
      total: number;
    }>("/api/v1/circles"),

  getCircle: (circleId: string) =>
    req<CircleDetail>(`/api/v1/circles/${encodeURIComponent(circleId)}`),

  createCircle: (name: string, displayName?: string) =>
    req<{
      circle: CircleDetail;
      checkin_token: string;
      node_id: string;
      client_group: string;
      checkin_url: string;
    }>("/api/v1/circles", {
      method: "POST",
      body: JSON.stringify({
        name,
        display_name: displayName || undefined,
        platform: "web",
      }),
    }),

  joinCircle: (inviteCode: string, displayName?: string) =>
    req<{
      joined: boolean;
      already_member: boolean;
      circle: CircleDetail;
      checkin_token: string;
      node_id: string;
      client_group: string;
      checkin_url: string;
    }>("/api/v1/circles/join", {
      method: "POST",
      body: JSON.stringify({
        invite_code: inviteCode,
        display_name: displayName || undefined,
        platform: "web",
      }),
    }),

  renameCircle: (circleId: string, name: string) =>
    req<CircleDetail>(`/api/v1/circles/${encodeURIComponent(circleId)}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }),

  rotateInviteCode: (circleId: string) =>
    req<{ circle_id: string; invite_code: string; invite_code_rotated_at: string }>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/invite/rotate`,
      { method: "POST" },
    ),

  updateMyMembership: (
    circleId: string,
    payload: { display_name?: string; sharing_enabled?: boolean; avatar_color?: string },
  ) =>
    req<{ member: CircleMemberItem }>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/members/me`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    ),

  removeMember: (circleId: string, memberId: string) =>
    req<{ removed: string }>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/members/${encodeURIComponent(memberId)}`,
      { method: "DELETE" },
    ),

  checkin: (
    circleId: string,
    payload: {
      lat?: number;
      lon?: number;
      accuracy_m?: number;
      speed_mps?: number;
      battery_pct?: number;
      charging?: boolean;
      note?: string;
      kind?: "checkin" | "sos";
      source?: string;
    },
  ) =>
    req<{
      ok: boolean;
      kind: string;
      zone: string | null;
      checked_in_at: string;
      member: CircleMemberItem;
    }>(`/api/v1/circles/${encodeURIComponent(circleId)}/checkin`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateDriverSafety: (
    circleId: string,
    memberId: string,
    payload: {
      teen_driver_enabled?: boolean;
      max_speed_mph?: number | null;
      speed_over_limit_mph?: number;
      curfew_enabled?: boolean;
      curfew_start?: string;
      curfew_end?: string;
    },
  ) =>
    req<{ member: CircleMemberItem }>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/members/${encodeURIComponent(memberId)}/driver-safety`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    ),

  getDrivingSummary: (circleId: string, memberId: string, days = 7) =>
    req<DrivingSummary>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/members/${encodeURIComponent(memberId)}/driving?days=${days}`,
    ),

  updateCareSafety: (
    circleId: string,
    memberId: string,
    payload: {
      low_battery_alert_enabled?: boolean;
      low_battery_threshold?: number;
      night_wander_enabled?: boolean;
      night_wander_start?: string;
      night_wander_end?: string;
      wellness_checkin_enabled?: boolean;
      wellness_cutoff_time?: string;
      expected_place_name?: string;
      expected_by_time?: string;
    },
  ) =>
    req<{ member: CircleMemberItem }>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/members/${encodeURIComponent(memberId)}/care-safety`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),

  updateIceCard: (
    circleId: string,
    memberId: string,
    payload: {
      blood_type?: string;
      allergies?: string;
      medications?: string;
      doctor_phone?: string;
      notes?: string;
    },
  ) =>
    req<{ member: CircleMemberItem }>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/members/${encodeURIComponent(memberId)}/ice`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),

  createWatchPairCode: (
    circleId: string,
    memberId: string,
    payload: { platform: "watchos" | "wearos" | "garmin"; label?: string },
  ) =>
    req<WatchPairCodeResponse>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/members/${encodeURIComponent(memberId)}/watches/pair-code`,
      { method: "POST", body: JSON.stringify(payload) },
    ),

  unpairWatch: (circleId: string, watchId: string) =>
    req<{ unpaired: string }>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/watches/${encodeURIComponent(watchId)}`,
      { method: "DELETE" },
    ),

  submitWellnessOk: (circleId: string, note?: string) =>
    req<{ ok: boolean; checked_in_at: string; message: string }>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/wellness-ok`,
      { method: "POST", body: JSON.stringify({ note }) },
    ),

  createPlace: (
    circleId: string,
    payload: {
      name: string;
      lat: number;
      lon: number;
      radius_m: number;
      alert_on_enter: boolean;
      alert_on_exit: boolean;
      max_speed_mph?: number | null;
    },
  ) =>
    req<CirclePlace>(`/api/v1/circles/${encodeURIComponent(circleId)}/places`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deletePlace: (circleId: string, placeId: string) =>
    req<{ deleted: string }>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/places/${encodeURIComponent(placeId)}`,
      { method: "DELETE" },
    ),

  getMemberHistory: (circleId: string, memberId: string, hours = 24) =>
    req<MemberHistoryResponse>(
      `/api/v1/circles/${encodeURIComponent(circleId)}/members/${encodeURIComponent(memberId)}/history?hours=${hours}`,
    ),

  startCheckout: (
    plan: "family_circle" | "extended_circle",
    interval: "month" | "year",
    circleId?: string,
  ) =>
    req<{ url: string; plan: string; interval: string; trial_days: number }>(
      "/api/v1/circles/billing/checkout",
      {
        method: "POST",
        body: JSON.stringify({
          plan,
          interval,
          circle_id: circleId,
          return_url: typeof window !== "undefined" ? window.location.origin : undefined,
        }),
      },
    ),

  openBillingPortal: () =>
    req<{ url: string }>("/api/v1/billing/portal", { method: "POST" }),
};

export const FALLBACK_CIRCLE_PLANS: CirclePlanCatalogItem[] = [
  {
    tier: "family_circle",
    title: "Family Circle",
    max_members: 6,
    max_places: -1,
    max_circles: 2,
    history_hours: 168,
    monthly_price_usd: 4.99,
    yearly_price_usd: 49,
    monthly_label: "$4.99 / mo",
    yearly_label: "$49 / yr",
    yearly_effective: "$4.08 / mo",
    badge: "Most Popular",
    summary: "1 person pays, up to 5 family members join completely free.",
    highlights: [
      "Up to 6 people — only 1 person pays, everyone else joins free",
      "6-character circle invite code for instant family onboarding",
      "Unlimited Places geofencing (Home, School, Work) with arrival & departure alerts",
      "7-day GPS breadcrumb history & live battery/speed indicators",
      "24/7 screen-off iOS & Android background check-ins",
      "14-day free trial · Zero ads & zero location data resale",
    ],
  },
  {
    tier: "extended_circle",
    title: "Extended Circle",
    max_members: 15,
    max_places: -1,
    max_circles: 5,
    history_hours: 720,
    monthly_price_usd: 8.99,
    yearly_price_usd: 89,
    monthly_label: "$8.99 / mo",
    yearly_label: "$89 / yr",
    yearly_effective: "$7.42 / mo",
    badge: "Best Value",
    summary: "1 person pays for extended family, travel crews, or close friends up to 15.",
    highlights: [
      "Up to 15 people — only 1 person pays, up to 14 join free",
      "Up to 5 separate circles (Family, Friends, Road Trip Crew)",
      "Unlimited Places geofencing with arrival & departure alerts",
      "30-day extended GPS breadcrumb trail history",
      "Priority SOS & safety check-in feed",
      "14-day free trial · Cancel anytime",
    ],
  },
];
