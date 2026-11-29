export interface PlanDetail {
  tier: string;
  title: string;
  badge?: string;
  audience: string;
  monthly: string;
  yearly: string;
  yearlyMonthly: string;
  deviceLimit: string;
  highlights: string[];
}

export const CLOUD_PLAN_DETAILS: Record<string, PlanDetail> = {
  home: {
    tier: "home",
    title: "Home Cloud",
    audience: "Personal servers, NAS boxes & family PCs",
    monthly: "$5 / mo",
    yearly: "$50 / yr",
    yearlyMonthly: "$4.17/mo effective",
    deviceLimit: "Up to 10 devices",
    highlights: [
      "Real-time CPU, RAM, disk, ZFS & Docker container telemetry",
      "Discord, Slack, webhook & SMTP alert channels",
      "Appliance Email-to-Alert (UPS, Synology, Proxmox, TrueNAS)",
      "Randomized enrollment tokens + 1-line Linux/Windows/macOS install",
      "External Cloudflare Dead-Man's Switch hub monitoring",
    ],
  },
  power: {
    tier: "power",
    title: "Power User",
    badge: "Popular",
    audience: "Homelabs, creators & multi-node self-hosters",
    monthly: "$12 / mo",
    yearly: "$120 / yr",
    yearlyMonthly: "$10/mo effective",
    deviceLimit: "Up to 30 devices",
    highlights: [
      "Everything in Home Cloud, scaled to 30 devices",
      "Infrastructure Vault automated config & Compose backups",
      "Audited remote actions (container restarts, updates & scripts)",
      "AI MCP server (12 tools for Claude Desktop, Cursor & Windsurf)",
      "Action1 RMM patch & CVE visibility integration",
    ],
  },
  team: {
    tier: "team",
    title: "Team / MSP",
    audience: "Small IT teams & managed service providers",
    monthly: "$29 / mo",
    yearly: "$290 / yr",
    yearlyMonthly: "$24.17/mo effective",
    deviceLimit: "Up to 100 devices",
    highlights: [
      "Everything in Power User, scaled to 100 devices",
      "Multi-room client groups & read-only client portal tokens",
      "Role-Based Access Control (Owner, Admin, Viewer)",
      "Mobile push notifications for critical fleet alerts",
      "Full workspace export & zero-lock-in self-host migration",
    ],
  },
  enterprise: {
    tier: "enterprise",
    title: "Enterprise",
    audience: "Growing MSPs, compliance teams & large fleets",
    monthly: "$99 / mo",
    yearly: "$990 / yr",
    yearlyMonthly: "$82.50/mo effective",
    deviceLimit: "Unlimited devices",
    highlights: [
      "Unlimited monitored devices across all rooms & client groups",
      "SSO / OIDC login (Okta, Entra ID, Authentik, Google Workspace)",
      "GPS Geofencing zones with enter/exit alerting",
      "White-label branding & custom ingest hostname (ingest.yourdomain.com)",
      "SIEM / compliance audit log exports & offline Ed25519 license",
    ],
  },
};

export const DEDICATED_BOX_DETAIL: PlanDetail = {
  tier: "dedicated",
  title: "Dedicated Single-Tenant Box",
  badge: "Isolated VPS",
  audience: "MSPs & security-sensitive orgs needing dedicated infrastructure",
  monthly: "$199 / mo",
  yearly: "$1,990 / yr",
  yearlyMonthly: "$165.83/mo effective",
  deviceLimit: "Unlimited devices · private VPS",
  highlights: [
    "Dedicated single-tenant Postgres, Redis, Hub & Worker VPS managed by us",
    "All Enterprise features unlocked (SSO, Geofencing, SIEM, White-label)",
    "Custom domain + Cloudflare Edge Ingest routing & DDoS shielding",
    "External 5-min Cloudflare Dead-Man's Switch Watchdog alerting",
    "Full database ownership & anytime portability to your own hardware",
  ],
};

export const TIER_RANK: Record<string, number> = {
  free: 0,
  community: 0,
  home: 1,
  pro: 2,
  power: 2,
  team: 3,
  msp: 3,
  enterprise: 4,
  dedicated: 5,
};

export function tierRank(tier?: string | null): number {
  if (!tier) return 0;
  return TIER_RANK[tier.trim().toLowerCase()] ?? 0;
}

export function getPlanDetail(tier: string, maxNodes?: number): PlanDetail {
  const key = tier.trim().toLowerCase();
  if (CLOUD_PLAN_DETAILS[key]) {
    return CLOUD_PLAN_DETAILS[key];
  }
  return {
    tier: key,
    title: tier,
    audience: "Managed OpenMeerkat Cloud workspace",
    monthly: "Custom",
    yearly: "Custom",
    yearlyMonthly: "",
    deviceLimit: maxNodes === -1 ? "Unlimited devices" : `Up to ${maxNodes ?? "—"} devices`,
    highlights: [
      "Real-time fleet telemetry & alert routing",
      "Randomized agent enrollment tokens",
      "AI MCP server & Action1 RMM integration",
    ],
  };
}
