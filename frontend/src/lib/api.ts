// Typed client for the Control Plane Hub REST + WebSocket API.

export type DeviceClass = "server" | "workstation" | "mobile" | "iot" | "container_host";

export interface DeviceLocation {
  lat: number;
  lon: number;
  accuracy_m?: number;
  altitude_m?: number;
  speed_mps?: number;
  zone?: string;
  source?: string;
  updated_at?: string;
}

export interface NodeSummary {
  node_id: string;
  hostname: string;
  device_class?: DeviceClass;
  platform?: string | null;
  arch: string | null;
  client_group: string;
  status: "ONLINE" | "STALE" | "OFFLINE" | "UNKNOWN";
  last_seen: string | null;
  agent_version: string | null;
  cpu_usage_pct: number;
  ram_usage_pct: number;
  load_1: number;
  containers_total: number;
  containers_running: number;
  crash_loop_count: number;
  container_updates_available: number;
  zfs_pools_count: number;
  zfs_degraded_count: number;
  battery_pct?: number | null;
  battery_charging?: boolean | null;
  tracker_id?: string | null;
  last_location?: DeviceLocation | null;
}

export interface LocationBreadcrumb {
  lat: number;
  lon: number;
  ts: string;
  accuracy_m?: number;
  speed_mps?: number;
  battery_pct?: number;
  zone?: string;
}

export interface PersonTrackerSetupResult {
  node_id: string;
  hostname: string;
  circle: string;
  tracker_id: string;
  platform: string;
  token: string;
  owntracks_url: string;
  owntracks_base_url: string;
  basic_username: string;
  otrc_filename: string;
  otrc_config: Record<string, unknown>;
}

export interface AlertEvent {
  id: string;
  severity: "INFO" | "WARNING" | "HIGH" | "CRITICAL";
  node_id: string;
  type: string;
  subject: string;
  message: string;
  state: "FIRING" | "ACKNOWLEDGED" | "RESOLVED";
  value: number | null;
  started_at: string;
  acknowledged_by: string | null;
}

export interface LicenseInfo {
  active_tier: string;
  customer_name: string;
  max_nodes: number;
  current_nodes_count: number;
  features: string[];
  enterprise_features?: Record<string, boolean>;
  expires_at: number;
  is_unlimited: boolean;
  is_custom_license: boolean;
  white_label_logo: string | null;
}

export interface EnterpriseFeatureItem {
  key: string;
  name: string;
  category: string;
  description: string;
  tier: string;
  enabled: boolean;
}

export interface Group {
  slug: string;
  name: string;
  description: string | null;
  node_count: number;
}

export interface Channel {
  id: string;
  name: string;
  kind: "discord" | "slack" | "smtp" | "webhook";
  config: Record<string, unknown>;
  min_severity: string;
  enabled: boolean;
  muted_until: string | null;
  last_error: string | null;
  last_sent_at: string | null;
}

export interface AlertRule {
  id: string;
  name: string;
  metric: string;
  comparator: string;
  threshold: number | null;
  duration_sec: number;
  severity: string;
  enabled: boolean;
  is_builtin: boolean;
}

export interface Branding {
  white_label: boolean;
  source?: "dashboard" | "license" | "default";
  product_name: string;
  logo_url: string | null;
  primary_color: string | null;
  customer_name: string | null;
  tier: string | null;
}

export interface ApiTokenInfo {
  id: string;
  name: string;
  role: string;
  group_id: string | null;
  created_at: string;
  created_by: string;
  last_used_at: string | null;
  revoked: boolean;
}

export interface PrincipalInfo {
  label: string;
  role: "owner" | "admin" | "viewer";
  tenant_id: string;
  group_id: string | null;
  user_account_id?: string | null;
  email?: string | null;
  display_name?: string | null;
  email_verified?: boolean;
  totp_enabled?: boolean;
  passkey_count?: number;
  linked_providers?: string[];
  is_platform_admin?: boolean;
}

export interface AgentTokenInfo {
  id: string;
  name: string;
  group_slug: string;
  created_at: string;
  created_by: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked: boolean;
}

export interface BackupMeta {
  id: string;
  node_id: string;
  status: "PENDING" | "COMPLETE" | "ERROR";
  error: string | null;
  file_count: number;
  total_bytes: number;
  key_fingerprint: string | null;
  requested_by: string;
  requested_at: string;
  completed_at: string | null;
}

export interface RemoteCommand {
  id: string;
  node_id: string;
  action: string;
  status: "AWAITING_APPROVAL" | "QUEUED" | "DISPATCHED" | "SUCCEEDED" | "FAILED" | "TIMED_OUT" | "CANCELED";
  requested_by: string;
  destructive: boolean;
  approval_required: boolean;
  attempts: number;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface MetricSeries {
  node_id: string;
  metric: string;
  resolution: string;
  points: { ts: string; value: number }[];
}

export interface BillingSubscription {
  stripe_customer_id: string;
  stripe_subscription_id: string;
  stripe_product_id: string;
  status: string;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
}

export interface BillingPlan {
  product_id: string;
  tier: string;
  max_nodes: number;
  features: string[];
  annual_available?: boolean;
}

export interface IssuedBillingLicense {
  license_token: string;
  claims: Record<string, unknown>;
  issued_at: string;
  expires_at: string | null;
  delivery_email: string | null;
  delivery_status: "PENDING" | "RETRY" | "SENT" | "FAILED" | "SKIPPED";
  delivery_attempts: number;
  delivered_at: string | null;
  delivery_error: string | null;
}

const BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

/** Optional operator token for mutating endpoints when the hub sets ADMIN_TOKEN. */
export function setAdminToken(token: string) {
  try {
    if (token) localStorage.setItem("hub_admin_token", token);
    else localStorage.removeItem("hub_admin_token");
  } catch {
    /* ignore */
  }
}

function adminHeader(): Record<string, string> {
  const t = getAdminToken();
  return t ? { "X-Admin-Token": t } : {};
}

export function getAdminToken(): string {
  try {
    return localStorage.getItem("hub_admin_token") ?? "";
  } catch {
    return "";
  }
}

async function j<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    credentials: "include",
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...adminHeader(),
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `${res.status} ${res.statusText}`);
  }
  return res.json();
}

export const api = {
  currentPrincipal: () => j<PrincipalInfo>(`/api/v1/auth/me`),
  nodes: (group?: string, deviceClass?: string, platform?: string) => {
    const qs = new URLSearchParams();
    if (group) qs.set("client_group", group);
    if (deviceClass) qs.set("device_class", deviceClass);
    if (platform) qs.set("platform", platform);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return j<{ nodes: NodeSummary[]; total: number }>(`/api/v1/nodes${suffix}`);
  },
  node: (id: string) => j<any>(`/api/v1/nodes/${encodeURIComponent(id)}`),
  updateNode: (
    id: string,
    body: {
      hostname?: string;
      client_group?: string;
      create_group?: boolean;
      device_class?: DeviceClass;
      location?: {
        lat: number;
        lon: number;
        accuracy_m?: number;
        zone?: string;
        source?: string;
      };
      clear_location?: boolean;
    },
  ) =>
    j<NodeSummary>(`/api/v1/nodes/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteNode: (id: string) =>
    j<{ deleted: string }>(`/api/v1/nodes/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  nodeMetrics: (id: string, metric: string, rangeHours = 6) =>
    j<MetricSeries>(
      `/api/v1/nodes/${encodeURIComponent(id)}/metrics?metric=${encodeURIComponent(metric)}&range_hours=${rangeHours}`,
    ),
  nodeMetricsCatalog: (id: string) =>
    j<{ node_id: string; metrics: string[]; total: number }>(
      `/api/v1/nodes/${encodeURIComponent(id)}/metrics/catalog`,
    ),
  setNodeStreamRate: (id: string, interval_sec = 1, ttl_sec = 60) =>
    j<{ node_id: string; command_id: string; interval_sec: number; ttl_sec: number }>(
      `/api/v1/nodes/${encodeURIComponent(id)}/stream-rate`,
      { method: "POST", body: JSON.stringify({ interval_sec, ttl_sec }) },
    ),
  alerts: (group?: string) =>
    j<{ alerts: AlertEvent[]; total: number }>(
      `/api/v1/alerts${group ? `?client_group=${encodeURIComponent(group)}` : ""}`,
    ),
  ackAlert: (id: string) =>
    j(`/api/v1/alerts/${id}/ack`, { method: "POST" }),
  license: () => j<LicenseInfo>(`/api/v1/license`),
  licenseFeatures: () =>
    j<{
      active_tier: string;
      community_features: string[];
      enterprise_features: EnterpriseFeatureItem[];
    }>(`/api/v1/license/features`),
  applyLicense: (license_token: string) =>
    j<{ success: boolean; claims: Record<string, unknown> }>(`/api/v1/license`, {
      method: "POST",
      body: JSON.stringify({ license_token }),
    }),
  groups: () => j<{ groups: Group[] }>(`/api/v1/groups`),
  createGroup: (name: string, description?: string) =>
    j<{ id: string; slug: string; name: string }>(`/api/v1/groups`, {
      method: "POST",
      body: JSON.stringify({ name, description: description || null }),
    }),

  alertRules: () => j<{ rules: AlertRule[] }>(`/api/v1/alert-rules`),
  createAlertRule: (body: Record<string, unknown>) =>
    j(`/api/v1/alert-rules`, { method: "POST", body: JSON.stringify(body) }),
  updateAlertRule: (id: string, body: Record<string, unknown>) =>
    j(`/api/v1/alert-rules/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteAlertRule: (id: string) =>
    j(`/api/v1/alert-rules/${id}`, { method: "DELETE" }),

  channels: () => j<{ channels: Channel[] }>(`/api/v1/channels`),
  createChannel: (body: Record<string, unknown>) =>
    j<Channel>(`/api/v1/channels`, { method: "POST", body: JSON.stringify(body) }),
  updateChannel: (id: string, body: Record<string, unknown>) =>
    j<Channel>(`/api/v1/channels/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteChannel: (id: string) =>
    j(`/api/v1/channels/${id}`, { method: "DELETE" }),
  muteChannel: (id: string, minutes: number) =>
    j(`/api/v1/channels/${id}/mute`, { method: "POST", body: JSON.stringify({ minutes }) }),
  testChannel: (id: string) =>
    j<{ ok: boolean }>(`/api/v1/channels/${id}/test`, { method: "POST" }),

  branding: () => j<Branding>(`/api/v1/branding`),

  tokens: () => j<{ tokens: ApiTokenInfo[] }>(`/api/v1/tokens`),
  createToken: (body: Record<string, unknown>) =>
    j<ApiTokenInfo & { token: string }>(`/api/v1/tokens`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeToken: (id: string) => j(`/api/v1/tokens/${id}`, { method: "DELETE" }),

  agentTokens: () => j<{ tokens: AgentTokenInfo[] }>(`/api/v1/agent-tokens`),
  createAgentToken: (body: Record<string, unknown>) =>
    j<AgentTokenInfo & { token: string }>(`/api/v1/agent-tokens`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeAgentToken: (id: string) =>
    j(`/api/v1/agent-tokens/${id}`, { method: "DELETE" }),

  backups: (nodeId: string) =>
    j<{ backups: BackupMeta[] }>(`/api/v1/nodes/${encodeURIComponent(nodeId)}/backups`),
  requestBackup: (nodeId: string) =>
    j<{ backup_id: string; status: string }>(
      `/api/v1/nodes/${encodeURIComponent(nodeId)}/backup`,
      { method: "POST" },
    ),

  commands: (nodeId: string) =>
    j<{ commands: RemoteCommand[] }>(
      `/api/v1/nodes/${encodeURIComponent(nodeId)}/commands`,
    ),
  createCommand: (nodeId: string, action: string, payload: Record<string, unknown> = {}) =>
    j<RemoteCommand>(`/api/v1/nodes/${encodeURIComponent(nodeId)}/commands`, {
      method: "POST",
      headers: { "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify({ action, payload }),
    }),
  cancelCommand: (id: string) =>
    j<RemoteCommand>(`/api/v1/commands/${id}/cancel`, { method: "POST" }),
  approveCommand: (id: string) =>
    j<RemoteCommand>(`/api/v1/commands/${id}/approve`, { method: "POST" }),
  emergencyStatus: () => j<{ enabled: boolean }>(`/api/v1/emergency/status`),
  createEmergencySession: (totp: string) =>
    j<{ grant: string; expires_at: string }>(`/api/v1/emergency/sessions`, {
      method: "POST",
      headers: { "X-TOTP-Code": totp },
    }),
  runDiagnostic: (nodeId: string, diagnostic: string, grant: string) =>
    j<RemoteCommand>(`/api/v1/nodes/${encodeURIComponent(nodeId)}/diagnostics`, {
      method: "POST",
      headers: { "X-Emergency-Grant": grant },
      body: JSON.stringify({ diagnostic }),
    }),

  billingSubscription: () =>
    j<BillingSubscription>(`/api/v1/billing/subscription`),
  billingLicense: () => j<IssuedBillingLicense>(`/api/v1/billing/license`),
  retryBillingLicenseDelivery: () =>
    j<{ status: string }>(`/api/v1/billing/license/retry`, { method: "POST" }),
  billingPlans: () => j<{ plans: BillingPlan[] }>(`/api/v1/billing/plans`),
  createCheckout: (product_id: string, customer_email?: string) =>
    j<{ url: string }>(`/api/v1/billing/checkout`, {
      method: "POST",
      headers: { "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify({ product_id, customer_email: customer_email || null }),
    }),
  createBillingPortal: () =>
    j<{ url: string }>(`/api/v1/billing/portal`, {
      method: "POST",
      headers: { "Idempotency-Key": crypto.randomUUID() },
    }),

  pushDevices: () =>
    j<{
      devices: {
        id: string;
        platform: string;
        device_name: string;
        principal: string;
        enabled: boolean;
        last_seen_at: string;
      }[];
      total: number;
    }>(`/api/v1/push/devices`),
  deletePushDevice: (id: string) =>
    j<{ deleted: string }>(`/api/v1/push/devices/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  geofences: () =>
    j<{
      geofences: {
        id: string;
        name: string;
        lat: number;
        lon: number;
        radius_m: number;
        alert_on_exit: boolean;
        alert_on_enter: boolean;
        severity: string;
        enabled: boolean;
      }[];
      total: number;
    }>(`/api/v1/geofences`),
  createGeofence: (body: {
    name: string;
    lat: number;
    lon: number;
    radius_m: number;
    alert_on_exit?: boolean;
    alert_on_enter?: boolean;
    severity?: string;
  }) =>
    j(`/api/v1/geofences`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteGeofence: (id: string) =>
    j<{ deleted: string }>(`/api/v1/geofences/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  ssoConfig: () =>
    j<{
      licensed: boolean;
      configured: boolean;
      enabled: boolean;
      toggle_enabled?: boolean;
      source?: "dashboard" | "env" | "none";
      provider_name: string;
      issuer_url: string | null;
      client_id?: string;
      redirect_uri?: string;
      allowed_domain?: string;
      has_client_secret?: boolean;
      authorization_endpoint: string | null;
      scopes: string;
    }>(`/api/v1/sso/config`),

  updateSsoConfig: (body: {
    enabled: boolean;
    provider_name: string;
    issuer_url: string;
    client_id: string;
    client_secret?: string;
    clear_secret?: boolean;
    redirect_uri: string;
    scopes?: string;
    allowed_domain?: string;
  }) =>
    j<{
      licensed: boolean;
      configured: boolean;
      enabled: boolean;
      toggle_enabled?: boolean;
      source?: "dashboard" | "env" | "none";
      provider_name: string;
      issuer_url: string | null;
      client_id?: string;
      redirect_uri?: string;
      allowed_domain?: string;
      has_client_secret?: boolean;
      authorization_endpoint: string | null;
      scopes: string;
    }>(`/api/v1/sso/config`, { method: "PUT", body: JSON.stringify(body) }),

  clearSsoConfig: () =>
    j<{
      licensed: boolean;
      configured: boolean;
      enabled: boolean;
      source?: "dashboard" | "env" | "none";
      provider_name: string;
      issuer_url: string | null;
      scopes: string;
    }>(`/api/v1/sso/config`, { method: "DELETE" }),

  updateBranding: (body: {
    product_name: string;
    logo_url: string;
    primary_color: string;
  }) => j<Branding>(`/api/v1/branding`, { method: "PUT", body: JSON.stringify(body) }),

  customIngest: () =>
    j<{
      licensed: boolean;
      hostname: string | null;
      status: string | null;
      cname_target: string;
      edge_sync_available: boolean;
    }>(`/api/v1/custom-ingest`),

  updateCustomIngest: (hostname: string) =>
    j<{
      licensed: boolean;
      hostname: string | null;
      status: string | null;
      cname_target: string;
      edge_synced?: boolean;
      edge_sync_available: boolean;
    }>(`/api/v1/custom-ingest`, {
      method: "PUT",
      body: JSON.stringify({ hostname }),
    }),

  deleteCustomIngest: () =>
    j<{
      licensed: boolean;
      hostname: string | null;
      status: string | null;
      cname_target: string;
      edge_sync_available: boolean;
    }>(`/api/v1/custom-ingest`, { method: "DELETE" }),

  exportAuditLogsText: async (format: "ndjson" | "json" = "ndjson") => {
    const res = await fetch(`${BASE}/api/v1/audit/export?format=${format}`, {
      headers: { ...adminHeader() },
      cache: "no-store",
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.detail ?? `${res.status} ${res.statusText}`);
    }
    return res.text();
  },

  fleetSummary: () =>
    j<{
      generated_at: string;
      total_nodes: number;
      total_groups: number;
      by_status: Record<string, number>;
      by_platform: Record<string, number>;
      by_device_class: Record<string, number>;
      active_alerts_count: number;
      active_alerts_by_severity: Record<string, number>;
    }>(`/api/v1/fleet/summary`),

  tenantRouting: () =>
    j<{
      tenant_slug: string;
      tenant_name: string;
      mode: "cloud" | "self_hosted";
      cloud_primary_url: string;
      cloud_base_domain: string | null;
      vanity_subdomain_url: string | null;
      mcp_endpoint: string;
      export_endpoint: string;
      import_endpoint: string;
    }>(`/api/v1/tenant/routing`),

  updateTenantRouting: (body: { slug?: string; name?: string }) =>
    j<{
      tenant_slug: string;
      tenant_name: string;
      mode: "cloud" | "self_hosted";
      cloud_primary_url: string;
      cloud_base_domain: string | null;
      vanity_subdomain_url: string | null;
      mcp_endpoint: string;
      export_endpoint: string;
      import_endpoint: string;
    }>(`/api/v1/tenant/routing`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  exportTenantWorkspace: (includeSecrets = false, includeTelemetry = false) =>
    j<Record<string, unknown>>(
      `/api/v1/tenant/export?include_secrets=${includeSecrets}&include_telemetry=${includeTelemetry}`,
    ),

  importTenantWorkspace: (bundle: Record<string, unknown>, importNodes = true) =>
    j<{ ok: boolean; counts: Record<string, number>; warnings: string[] }>(
      `/api/v1/tenant/import`,
      {
        method: "POST",
        body: JSON.stringify({ bundle, import_nodes: importNodes }),
      },
    ),

  migrateAgentsToHub: (body: {
    hub_url: string;
    enrollment_token?: string;
    verify_tls?: boolean;
    all_nodes?: boolean;
    node_ids?: string[];
  }) =>
    j<{ ok: boolean; target_hub_url: string; queued_count: number }>(
      `/api/v1/tenant/migrate-agents`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),

  mcpManifest: () =>
    j<{
      enabled: boolean;
      server: { name: string; version: string };
      protocol_version: string;
      transport: string;
      endpoint: string;
      authentication: string;
      tools: string[];
      resources: string[];
    }>(`/api/v1/mcp/manifest`),

  action1Status: () =>
    j<{
      configured: boolean;
      source?: "dashboard" | "env" | "none";
      region: string;
      client_id?: string;
      has_client_secret?: boolean;
      default_org_id: string | null;
      supported_regions: string[];
      free_endpoints_included?: number;
      signup_url?: string;
    }>(`/api/v1/integrations/action1/status`),
  updateAction1Config: (body: {
    region: string;
    client_id: string;
    client_secret?: string;
    default_org_id?: string;
  }) =>
    j<{
      configured: boolean;
      source?: "dashboard" | "env" | "none";
      region: string;
      client_id?: string;
      has_client_secret?: boolean;
      default_org_id: string | null;
      supported_regions: string[];
      free_endpoints_included?: number;
      signup_url?: string;
    }>(`/api/v1/integrations/action1/config`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  clearAction1Config: () =>
    j<{
      configured: boolean;
      source?: "dashboard" | "env" | "none";
      region: string;
      client_id?: string;
      has_client_secret?: boolean;
      default_org_id: string | null;
      supported_regions: string[];
      free_endpoints_included?: number;
      signup_url?: string;
    }>(`/api/v1/integrations/action1/config`, { method: "DELETE" }),
  action1Endpoints: () =>
    j<{ org_id: string; total: number; items: Record<string, unknown>[] }>(
      `/api/v1/integrations/action1/endpoints`,
    ),
  action1Updates: () =>
    j<{ org_id: string; total: number; items: Record<string, unknown>[] }>(
      `/api/v1/integrations/action1/updates`,
    ),
  action1Vulnerabilities: (score = "Critical") =>
    j<{ org_id: string; total: number; items: Record<string, unknown>[] }>(
      `/api/v1/integrations/action1/vulnerabilities?score=${encodeURIComponent(score)}`,
    ),
  action1DeployUpdates: (body: {
    name?: string;
    endpoint_ids?: string[];
    group_ids?: string[];
    auto_reboot?: boolean;
  }) =>
    j<{ ok: boolean; org_id: string; deployment: Record<string, unknown> }>(
      `/api/v1/integrations/action1/deploy-updates`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  action1GenerateMeerkatScript: (body: {
    group_slug?: string;
    platform?: "Windows" | "Linux" | "macOS";
    device_class?: "workstation" | "server";
    token_expires_days?: number | null;
    include_meshagent?: boolean;
  }) =>
    j<{
      platform: "Windows" | "Linux" | "macOS";
      language: string;
      group_slug: string;
      device_class: string;
      token_id: string;
      expires_at: string | null;
      hub_ws_url: string;
      includes_meshagent: boolean;
      script: string;
    }>(`/api/v1/integrations/action1/meerkat-script`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  action1DeployMeerkatAgent: (body: {
    name?: string;
    group_slug?: string;
    platform?: "Windows" | "Linux" | "macOS";
    device_class?: "workstation" | "server";
    endpoint_ids?: string[];
    group_ids?: string[];
    token_expires_days?: number | null;
    include_meshagent?: boolean;
  }) =>
    j<{
      ok: boolean;
      org_id: string;
      platform: "Windows" | "Linux" | "macOS";
      language: string;
      group_slug: string;
      token_id: string;
      includes_meshagent: boolean;
      script: string;
      targets: { id: string; type: string }[];
      deployment: Record<string, unknown>;
    }>(`/api/v1/integrations/action1/deploy-meerkat-agent`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  registerAccount: (body: {
    email: string;
    password: string;
    workspace_name?: string;
    display_name?: string;
  }) =>
    j<AuthSessionResponse>(`/api/v1/auth/register`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  loginAccount: (body: { email: string; password: string }) =>
    j<AuthSessionResponse | AuthMfaChallengeResponse>(`/api/v1/auth/login`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  logout: () =>
    j<{ ok: boolean }>(`/api/v1/auth/logout`, {
      method: "POST",
    }),

  authProviders: () => j<AuthProvidersInfo>(`/api/v1/auth/providers`),

  magicStart: (body: {
    email: string;
    workspace_name?: string;
    display_name?: string;
    mobile_state?: string;
  }) =>
    j<{ ok: boolean; email: string; expires_in_seconds: number }>(`/api/v1/auth/magic/start`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  magicVerify: (body: {
    token?: string;
    email?: string;
    code?: string;
    workspace_name?: string;
    display_name?: string;
  }) =>
    j<AuthSessionResponse>(`/api/v1/auth/magic/verify`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  passwordResetStart: (email: string) =>
    j<{ ok: boolean }>(`/api/v1/auth/password-reset/start`, {
      method: "POST",
      body: JSON.stringify({ email }),
    }),

  passwordResetConfirm: (body: {
    email?: string;
    code?: string;
    token?: string;
    new_password: string;
  }) =>
    j<{ ok: boolean }>(`/api/v1/auth/password-reset/confirm`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listPasskeys: () => j<{ passkeys: UserPasskeyInfo[] }>(`/api/v1/auth/passkeys`),

  deletePasskey: (id: string) =>
    j<{ deleted: string }>(`/api/v1/auth/passkeys/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  passkeyRegisterOptions: () =>
    j<{ challenge_id: string; options: Record<string, unknown> }>(
      `/api/v1/auth/passkey/register/options`,
      { method: "POST" },
    ),

  passkeyRegisterVerify: (body: {
    challenge_id: string;
    credential: Record<string, unknown>;
    label?: string;
  }) =>
    j<{ id: string; label: string; created_at: string }>(`/api/v1/auth/passkey/register/verify`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  passkeyLoginOptions: (email?: string) =>
    j<{ challenge_id: string; options: Record<string, unknown> }>(
      `/api/v1/auth/passkey/login/options`,
      {
        method: "POST",
        body: JSON.stringify(email ? { email } : {}),
      },
    ),

  passkeyLoginVerify: (body: { challenge_id: string; credential: Record<string, unknown> }) =>
    j<AuthSessionResponse>(`/api/v1/auth/passkey/login/verify`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  totpSetup: () =>
    j<{ secret: string; otpauth_uri: string; issuer: string; email: string }>(
      `/api/v1/auth/totp/setup`,
      { method: "POST" },
    ),

  totpConfirm: (code: string) =>
    j<{ enabled: boolean; recovery_codes: string[] }>(`/api/v1/auth/totp/confirm`, {
      method: "POST",
      body: JSON.stringify({ code }),
    }),

  totpVerify: (mfa_token: string, code: string) =>
    j<AuthSessionResponse & { recovery_codes_remaining?: number }>(`/api/v1/auth/totp/verify`, {
      method: "POST",
      body: JSON.stringify({ mfa_token, code }),
    }),

  totpDisable: (code: string) =>
    j<{ enabled: boolean }>(`/api/v1/auth/totp`, {
      method: "DELETE",
      body: JSON.stringify({ code }),
    }),

  completeMobileAuth: (state: string) =>
    j<{
      ok: boolean;
      email: string;
      display_name: string;
      tenant: { id: string; slug: string; name: string };
      redirect_url: string;
    }>(`/api/v1/auth/mobile/complete`, {
      method: "POST",
      body: JSON.stringify({ state }),
    }),

  mapTileUsage: () =>
    j<{
      provider: string;
      key_configured: boolean;
      month_utc: string;
      upstream_requests: number;
      cache_hits: number;
      total_tiles_served: number;
      cache_hit_ratio_pct: number;
      monthly_limit: number;
      hard_cap: number;
      warning_threshold_pct: number;
      percent_used: number;
      status: "ok" | "warning" | "capped";
    }>(`/api/v1/map/usage`),

  portalSummary: () =>
    j<{
      principal: PrincipalInfo;
      tenant: {
        id: string;
        slug: string;
        name: string;
        mode: "cloud" | "self_hosted";
        vanity_subdomain_url: string | null;
        mcp_endpoint: string;
      };
      license: {
        active_tier: string;
        customer_name: string;
        max_nodes: number;
        current_nodes_count: number;
        is_unlimited: boolean;
        expires_at: number | null;
        enterprise_features: Record<string, boolean>;
      };
      fleet: {
        total_nodes: number;
        online_nodes: number;
        groups_count: number;
        active_agent_tokens: number;
      };
      billing: {
        stripe_configured: boolean;
        has_subscription: boolean;
        subscription_status: string | null;
        plans: {
          product_id: string;
          tier: string;
          max_nodes: number;
          features: string[];
          annual_available?: boolean;
        }[];
      };
    }>(`/api/v1/auth/portal`),

  createBillingCheckout: (
    product_id: string,
    customer_email?: string,
    interval: "month" | "year" = "month",
  ) =>
    j<{
      url?: string | null;
      upgraded?: boolean;
      already_active?: boolean;
      tier?: string;
      interval?: "month" | "year";
      subscription_id?: string;
    }>(`/api/v1/billing/checkout`, {
      method: "POST",
      body: JSON.stringify({ product_id, customer_email, interval }),
    }),

  setupPersonTracker: (body: {
    name: string;
    circle?: string;
    create_circle?: boolean;
    tracker_id?: string;
    platform?: "ios" | "android";
  }) =>
    j<PersonTrackerSetupResult>(`/api/v1/location/setup`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  locationHistory: (nodeId: string, hours = 24) =>
    j<{
      node_id: string;
      hostname: string;
      tracker_id: string;
      hours: number;
      points: LocationBreadcrumb[];
      total: number;
      current_location: DeviceLocation | null;
    }>(`/api/v1/location/history/${encodeURIComponent(nodeId)}?hours=${hours}`),

  marketplacePlugins: (params?: {
    category?: string;
    platform?: string;
    q?: string;
    installed_only?: boolean;
  }) => {
    const qs = new URLSearchParams();
    if (params?.category && params.category !== "all") qs.set("category", params.category);
    if (params?.platform && params.platform !== "all") qs.set("platform", params.platform);
    if (params?.q) qs.set("q", params.q);
    if (params?.installed_only) qs.set("installed_only", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return j<MarketplaceCatalogResponse>(`/api/v1/marketplace/plugins${suffix}`);
  },

  installMarketplacePlugin: (slug: string, config: Record<string, string>, enabled = true) =>
    j<{
      ok: boolean;
      slug: string;
      installed: boolean;
      config: Record<string, string>;
      install: MarketplaceInstallCommands;
    }>(`/api/v1/marketplace/plugins/${encodeURIComponent(slug)}/install`, {
      method: "POST",
      body: JSON.stringify({ config, enabled }),
    }),

  uninstallMarketplacePlugin: (slug: string) =>
    j<{ ok: boolean; slug: string; installed: boolean }>(
      `/api/v1/marketplace/plugins/${encodeURIComponent(slug)}/install`,
      { method: "DELETE" },
    ),

  importCustomPlugin: (body: {
    slug: string;
    name: string;
    tagline: string;
    description?: string;
    category?: string;
    license?: string;
    platforms?: string[];
    interval_sec?: number;
    collector: Record<string, unknown>;
    config?: Record<string, string>;
    source_url?: string;
  }) =>
    j<{
      ok: boolean;
      slug: string;
      installed: boolean;
      install: MarketplaceInstallCommands;
    }>(`/api/v1/marketplace/custom`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  platformAdminOverview: () =>
    j<PlatformAdminOverview>(`/api/v1/platform-admin/overview`),

  platformAdminSetTier: (tenantId: string, tier: string, durationDays = 365, reason?: string) =>
    j<{ ok: boolean; tenant_id: string; slug: string; active_tier: string; max_nodes: number }>(
      `/api/v1/platform-admin/tenants/${encodeURIComponent(tenantId)}/tier`,
      {
        method: "POST",
        body: JSON.stringify({ tier, duration_days: durationDays, reason }),
      },
    ),

  platformAdminSetStatus: (tenantId: string, isActive: boolean) =>
    j<{ ok: boolean; tenant_id: string; slug: string; is_active: boolean }>(
      `/api/v1/platform-admin/tenants/${encodeURIComponent(tenantId)}/status`,
      {
        method: "PATCH",
        body: JSON.stringify({ is_active: isActive }),
      },
    ),

  platformAdminSetRemoteAccess: (tenantId: string, enabled: boolean, reason?: string) =>
    j<{ ok: boolean; tenant_id: string; slug: string; remote_access_enabled: boolean }>(
      `/api/v1/platform-admin/tenants/${encodeURIComponent(tenantId)}/remote-access`,
      {
        method: "POST",
        body: JSON.stringify({ enabled, reason }),
      },
    ),

  remoteAccessStatus: () => j<RemoteAccessStatus>(`/api/v1/remote-access/status`),

  remoteAccessAddonCheckout: (interval: "month" | "year" = "month") =>
    j<{ url: string | null; already_active?: boolean; source?: string; interval?: string }>(
      `/api/v1/remote-access/addon/checkout`,
      { method: "POST", body: JSON.stringify({ interval }) },
    ),

  remoteAccessProvision: () =>
    j<{
      ok: boolean;
      mesh_group_id: string;
      mesh_group_hex: string;
      mesh_username: string;
      install_commands: RemoteAccessInstallCommands;
    }>(`/api/v1/remote-access/provision`, { method: "POST" }),

  remoteAccessSyncNodes: () =>
    j<{
      mesh_nodes: MeshCentralNode[];
      matched_count: number;
    }>(`/api/v1/remote-access/nodes`),

  remoteAccessInstallAgent: (nodeId: string) =>
    j<{
      command_id: string;
      status: string;
      mesh_group_id: string;
      install_commands: RemoteAccessInstallCommands;
    }>(`/api/v1/remote-access/nodes/${encodeURIComponent(nodeId)}/install`, {
      method: "POST",
    }),

  remoteAccessLinkNode: (nodeId: string, meshNodeId: string) =>
    j<{ ok: boolean; node_id: string; mesh_node_id: string }>(
      `/api/v1/remote-access/nodes/${encodeURIComponent(nodeId)}/link`,
      { method: "POST", body: JSON.stringify({ mesh_node_id: meshNodeId }) },
    ),

  remoteAccessStartSession: (nodeId: string, mode: "desktop" | "terminal" | "files") =>
    j<{
      url: string;
      popout_url?: string;
      mode: "desktop" | "terminal" | "files";
      node_id: string;
      mesh_node_id: string;
      mesh_group_id: string;
      online?: boolean;
    }>(`/api/v1/remote-access/nodes/${encodeURIComponent(nodeId)}/session`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),
  remoteAccessConsoleSession: (compact = true) =>
    j<{
      url: string;
      popout_url: string;
      mesh_group_id: string;
      mesh_group_hex: string;
      mesh_username: string;
      install_commands: {
        server_url: string;
        mesh_id_hex: string;
        linux_sh: string;
        macos_sh: string;
        windows_ps1: string;
        msh_url: string;
        host: string;
      };
    }>(`/api/v1/remote-access/console-session`, {
      method: "POST",
      body: JSON.stringify({ compact }),
    }),
  agentUpdatesLatest: (refresh = false) =>
    j<{
      latest_version: string;
      release_url: string;
      published_at: string | null;
      repo: string;
      has_checksums: boolean;
      available_targets: string[];
      fleet: {
        total_nodes: number;
        total_updatable: number;
        online_updatable: number;
        outdated_count: number;
        up_to_date_count: number;
      };
      nodes: {
        node_id: string;
        hostname: string;
        platform: string | null;
        arch: string | null;
        status: string;
        online: boolean;
        current_version: string | null;
        eligible: boolean;
        artifact_available: boolean;
        target_filename: string | null;
        outdated: boolean;
      }[];
    }>(`/api/v1/agent-updates/latest${refresh ? "?refresh=true" : ""}`),
  agentUpdatesPush: (body: {
    node_ids?: string[];
    group_slug?: string;
    version?: string;
    only_outdated?: boolean;
    include_offline?: boolean;
    restart?: boolean;
  }) =>
    j<{
      ok: boolean;
      target_version: string;
      release_url: string;
      queued_count: number;
      skipped_count: number;
      queued: {
        node_id: string;
        hostname: string;
        command_id: string;
        status: string;
        filename: string;
        sha256: string;
      }[];
      skipped: { node_id: string; reason: string }[];
    }>(`/api/v1/agent-updates/push`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  agentUpdateNode: (nodeId: string, body?: { version?: string; restart?: boolean }) =>
    j<{
      ok: boolean;
      node_id: string;
      command_id: string;
      status: string;
      target_version: string;
      filename: string;
      sha256: string;
    }>(`/api/v1/agent-updates/nodes/${encodeURIComponent(nodeId)}`, {
      method: "POST",
      body: JSON.stringify(body ?? {}),
    }),
};

export interface RemoteAccessInstallCommands {
  server_url: string;
  mesh_id_hex: string;
  linux_sh: string;
  macos_sh: string;
  windows_ps1: string;
  msh_url: string;
  host: string;
}

export interface MeshCentralNode {
  mesh_node_id: string;
  node_suffix: string;
  name: string;
  osdesc: string;
  ip: string;
  online: boolean;
  conn: number;
}

export interface RemoteAccessStatus {
  configured: boolean;
  entitled: boolean;
  source: "enterprise" | "addon" | "platform_admin" | "none" | string;
  server_url: string;
  tenant_mesh_provisioned: boolean;
  mesh_group_id: string | null;
  mesh_username: string | null;
  install_commands: RemoteAccessInstallCommands | null;
  addon: {
    name: string;
    included_in: string[];
    monthly_usd: number;
    yearly_usd: number;
    monthly_label: string;
    yearly_label: string;
    annual_available: boolean;
    stripe_available: boolean;
    trial_days: number;
  };
}

export interface PlatformAdminTenantRow {
  id: string;
  slug: string;
  name: string;
  is_active: boolean;
  created_at: string | null;
  owner_emails: string[];
  users_count: number;
  last_login_at: string | null;
  nodes_total: number;
  nodes_online: number;
  groups_count: number;
  plugins_count: number;
  active_alerts: number;
  active_tier: string;
  max_nodes: number;
  subscription_status: string;
  stripe_customer_id: string | null;
  current_period_end: string | null;
}

export interface AuthProvidersInfo {
  google_enabled: boolean;
  apple_enabled: boolean;
  magic_link_enabled: boolean;
  email_otp_enabled: boolean;
  passkeys_enabled: boolean;
  totp_enabled: boolean;
  password_auth_enabled: boolean;
  mobile_browser_auth_enabled: boolean;
}

export interface AuthSessionResponse {
  token: string;
  email: string;
  display_name: string;
  is_new_user?: boolean;
  totp_enabled?: boolean;
  principal: PrincipalInfo;
  tenant: { id: string; slug: string; name: string };
}

export interface AuthMfaChallengeResponse {
  mfa_required: true;
  mfa_token: string;
  email: string;
  methods: string[];
}

export interface UserPasskeyInfo {
  id: string;
  label: string;
  transports: string[];
  created_at: string | null;
  last_used_at: string | null;
}

export interface PlatformAdminUserRow {
  id: string;
  email: string;
  display_name: string;
  role: string;
  totp_enabled: boolean;
  email_verified: boolean;
  is_active: boolean;
  tenant_id: string;
  tenant_slug: string;
  tenant_name: string;
  created_at: string | null;
  last_login_at: string | null;
}

export interface PlatformAdminOverview {
  generated_at: string;
  kpis: {
    total_tenants: number;
    active_tenants: number;
    total_users: number;
    mfa_enabled_users: number;
    recent_signups_7d: number;
    total_nodes: number;
    online_nodes: number;
    stale_nodes: number;
    offline_nodes: number;
    active_subscriptions: number;
    trialing_subscriptions: number;
    estimated_mrr_usd: number;
    installed_plugins_count: number;
    active_alerts_count: number;
    webhook_failures_24h: number;
    stripe_mode: "live" | "test" | "unconfigured";
  };
  tier_breakdown: Record<string, number>;
  nodes_by_platform: Record<string, number>;
  nodes_by_class: Record<string, number>;
  tenants: PlatformAdminTenantRow[];
  users: PlatformAdminUserRow[];
  recent_audit: {
    id: string;
    tenant_slug: string;
    actor: string;
    action: string;
    target_type: string;
    target_id: string;
    details: Record<string, unknown>;
    created_at: string | null;
  }[];
  recent_webhooks: {
    event_id: string;
    event_type: string;
    status: string;
    livemode: boolean;
    error: string | null;
    received_at: string | null;
    processed_at: string | null;
  }[];
}

export interface MarketplaceInstallCommands {
  linux_macos: string;
  windows_powershell: string;
  quick_curl: string;
  manifest_json: string;
}

export interface MarketplacePlugin {
  slug: string;
  name: string;
  tagline: string;
  description: string;
  category: string;
  author: string;
  license: string;
  version: string;
  platforms: string[];
  tags: string[];
  interval_sec: number;
  collector: Record<string, unknown>;
  config_fields: { key: string; label: string; default?: string; placeholder?: string }[];
  metrics: { key: string; label: string; unit?: string }[];
  recommended_alerts: {
    name: string;
    metric: string;
    operator: string;
    threshold: number;
    duration_sec: number;
    severity: string;
  }[];
  source_url?: string;
  source: "registry" | "custom";
  installed: boolean;
  installed_config: Record<string, string>;
  installed_at?: string | null;
  install: MarketplaceInstallCommands;
}

export interface MarketplaceCatalogResponse {
  registry_name: string;
  repository: string;
  license: string;
  total: number;
  installed_count: number;
  categories: Record<string, number>;
  plugins: MarketplacePlugin[];
}

export function wsUrl(path: string): string {
  if (typeof window === "undefined") return "";
  const base = process.env.NEXT_PUBLIC_WS_BASE;
  if (base) return `${base}${path}`;
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}
