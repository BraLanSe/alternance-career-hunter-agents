export interface InterviewQA {
  question: string;
  expected_answer: string;
}

export interface InterviewPrep {
  generated_by?: string;
  company_overview: string;
  role_technical_stakes: string[];
  pitch_30s?: string;
  technical_questions: InterviewQA[];
  recruiter_questions: string[];
}

export interface ApplicationItem {
  id: number;
  external_id: string;
  application_type: "OFFRE" | "SPONTANEE" | string;
  company: string;
  company_badge: string;
  sector: string;
  title: string;
  domain: string;
  city: string;
  department_code: string;
  department_name: string;
  salary_monthly_gross: number;
  salary_annual_gross: number;
  salary_is_estimated: boolean;
  salary_note: string;
  source_portal: string;
  ats_type: string;
  offer_url: string;
  description: string;
  status: string;
  action_required_reason: string | null;
  cv_pdf_path: string | null;
  has_cv: boolean;
  cover_letter: string | null;
  ats_match_score: number | null;
  fact_check_passed: boolean;
  match_score: number | null;
  match_reason: string | null;
  contract_duration: string | null;
  start_date_detected: string | null;
  contact_name: string | null;
  contact_role: string | null;
  contact_email: string | null;
  has_confirmation_screenshot?: boolean;
  applied_at: string | null;
  last_email_at: string | null;
  last_email_subject: string | null;
  last_email_summary: string | null;
  followup_draft_id: string | null;
  followup_draft_body: string | null;
  interview_prep: InterviewPrep | null;
  has_interview_prep: boolean;
  priority_alert: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface KpiSummary {
  total_applications: number;
  total_sent: number;
  spontaneous_count: number;
  positive_rate_pct: number;
  interviews_count: number;
  action_required_count: number;
  refusals_count: number;
  followups_count: number;
  average_monthly_gross_eur: number;
}

export interface AgentLogEntry {
  id: number;
  agent_name: string;
  level: string;
  message: string;
  created_at: string | null;
}

export interface BlacklistConfig {
  blacklisted_companies: string[];
  prestation_phrases: string[];
  whitelist_final_clients: string[];
}

export interface DiscoveredContact {
  id: number;
  company_name: string;
  domain: string;
  full_name: string;
  role: string;
  department_target: string;
  email: string;
  linkedin_url: string | null;
  source_url: string | null;
  confidence_score: number;
  verification_status: "VERIFIED" | "LIKELY_PATTERN" | "GENERIC_HR" | "UNVERIFIED" | string;
  priority_rank: number;
  used_for_application: boolean;
  created_at: string | null;
}

export interface HealthInfo {
  status: string;
  mode: string;
  ollama_model: string;
  ollama_online: boolean;
  gmail_configured: boolean;
  browser_session_ready: boolean;
  cv_loaded: boolean;
  cv_source_file: string | null;
  min_email_confidence?: number;
}

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`API ${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getHealth: () => apiFetch<HealthInfo>("/api/health"),
  getKpis: () => apiFetch<KpiSummary>("/api/kpis"),
  getApplications: (params?: {
    status?: string;
    department?: string;
    domain?: string;
    application_type?: string;
    sort_by?: string;
    search?: string;
  }) => {
    const qs = new URLSearchParams();
    if (params?.status && params.status !== "ALL") qs.set("status", params.status);
    if (params?.department && params.department !== "ALL") qs.set("department", params.department);
    if (params?.domain && params.domain !== "ALL") qs.set("domain", params.domain);
    if (params?.application_type && params.application_type !== "ALL") {
      qs.set("application_type", params.application_type);
    }
    if (params?.sort_by) qs.set("sort_by", params.sort_by);
    if (params?.search?.trim()) qs.set("search", params.search.trim());
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<ApplicationItem[]>(`/api/applications${suffix}`);
  },
  runHunt: (runApplier = true) =>
    apiFetch<{ ok: boolean; result: Record<string, unknown> }>("/api/agents/hunt", {
      method: "POST",
      body: JSON.stringify({ run_applier: runApplier }),
    }),
  runSpontaneous: (maxCompanies = 5, discoverContacts = false) =>
    apiFetch<{ ok: boolean; result: Record<string, unknown> }>("/api/agents/spontaneous", {
      method: "POST",
      body: JSON.stringify({
        max_companies: maxCompanies,
        discover_contacts: discoverContacts,
        submit_via_playwright: false,
        create_gmail_drafts: true,
      }),
    }),
  getContacts: (params?: {
    company?: string;
    verification_status?: string;
    min_confidence?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.company?.trim()) qs.set("company", params.company.trim());
    if (params?.verification_status && params.verification_status !== "ALL") {
      qs.set("verification_status", params.verification_status);
    }
    if (typeof params?.min_confidence === "number" && params.min_confidence > 0) {
      qs.set("min_confidence", String(params.min_confidence));
    }
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<DiscoveredContact[]>(`/api/contacts${suffix}`);
  },
  findContacts: (payload?: {
    company_name?: string;
    explicit_domain?: string;
    max_companies?: number;
  }) =>
    apiFetch<{
      ok: boolean;
      result: {
        companies_scanned: number;
        total_contacts_found: number;
        total_verified: number;
        results: unknown[];
      };
    }>("/api/agents/find-contacts", {
      method: "POST",
      body: JSON.stringify({
        company_name: payload?.company_name?.trim() || null,
        explicit_domain: payload?.explicit_domain?.trim() || "",
        max_companies: payload?.max_companies ?? 5,
      }),
    }),
  sendSpontaneousToContact: (contactId: number) =>
    apiFetch<{
      ok: boolean;
      sent: boolean;
      reason: string | null;
      contact: DiscoveredContact;
      application: ApplicationItem;
    }>(`/api/contacts/${contactId}/send-spontaneous`, {
      method: "POST",
    }),
  syncMail: () =>
    apiFetch<{ ok: boolean; result: Record<string, unknown> }>("/api/agents/mail-sync", {
      method: "POST",
    }),
  launchBrowserLogin: () =>
    apiFetch<{ ok: boolean; message: string }>("/api/auth/browser-login", {
      method: "POST",
    }),
  generateCoach: (appId: number) =>
    apiFetch<{ ok: boolean; interview_prep: InterviewPrep }>(`/api/agents/coach/${appId}`, {
      method: "POST",
    }),
  sendByGmail: (appId: number, toEmail: string) =>
    apiFetch<{ ok: boolean; application: ApplicationItem }>(
      `/api/applications/${appId}/send-email`,
      {
        method: "POST",
        body: JSON.stringify({ to_email: toEmail }),
      }
    ),
  applyOnPortal: (appId: number) =>
    apiFetch<{ ok: boolean; application: ApplicationItem }>(
      `/api/applications/${appId}/apply-portal`,
      { method: "POST" }
    ),
  confirmManual: (appId: number) =>
    apiFetch<ApplicationItem>(`/api/applications/${appId}/confirm-manual`, {
      method: "POST",
      body: JSON.stringify({ note: "Validation 1-clic depuis le dashboard" }),
    }),
  getLogs: (limit = 80) => apiFetch<AgentLogEntry[]>(`/api/logs?limit=${limit}`),
  getBlacklist: () => apiFetch<BlacklistConfig>("/api/blacklist"),
  addBlacklistedCompany: (company: string) =>
    apiFetch<BlacklistConfig>("/api/blacklist/company", {
      method: "POST",
      body: JSON.stringify({ company }),
    }),
  removeBlacklistedCompany: (company: string) =>
    apiFetch<BlacklistConfig>(`/api/blacklist/company/${encodeURIComponent(company)}`, {
      method: "DELETE",
    }),
  getCvDownloadUrl: (appId: number) => `${API_BASE}/api/applications/${appId}/cv`,
};

export const IDF_DEPARTMENTS: { code: string; name: string }[] = [
  { code: "75", name: "75 — Paris" },
  { code: "77", name: "77 — Seine-et-Marne" },
  { code: "78", name: "78 — Yvelines" },
  { code: "91", name: "91 — Essonne" },
  { code: "92", name: "92 — Hauts-de-Seine" },
  { code: "93", name: "93 — Seine-Saint-Denis" },
  { code: "94", name: "94 — Val-de-Marne" },
  { code: "95", name: "95 — Val-d'Oise" },
];

export const TARGET_DOMAINS: string[] = [
  "Cybersécurité",
  "Cloud & Infrastructure Réseau",
  "Systèmes Embarqués",
  "Data Engineering",
  "Énergie / Smart Grids",
];

export const STATUS_META: Record<
  string,
  { label: string; badgeClass: string }
> = {
  ENTRETIEN_POSITIF: {
    label: "Entretien / Positif",
    badgeClass:
      "bg-emerald-500/15 text-emerald-300 border border-emerald-500/40 ring-1 ring-emerald-500/20",
  },
  POSTULE_AUTO: {
    label: "Postulé auto",
    badgeClass: "bg-blue-500/15 text-blue-300 border border-blue-500/35",
  },
  ACTION_REQUIRED: {
    label: "Action requise",
    badgeClass: "bg-amber-500/15 text-amber-300 border border-amber-500/40",
  },
  ACCUSE_RECEPTION: {
    label: "Accusé reçu",
    badgeClass: "bg-sky-500/15 text-sky-300 border border-sky-500/35",
  },
  RELANCE_REQUISE: {
    label: "Relance requise",
    badgeClass: "bg-violet-500/15 text-violet-300 border border-violet-500/40",
  },
  REFUS: {
    label: "Refus",
    badgeClass: "bg-rose-500/15 text-rose-300 border border-rose-500/35",
  },
  TAILORED: {
    label: "CV ATS prêt",
    badgeClass: "bg-slate-700/60 text-slate-300 border border-slate-600",
  },
  DISCOVERED: {
    label: "Détectée",
    badgeClass: "bg-slate-800 text-slate-400 border border-slate-700",
  },
};

export const VERIFICATION_META: Record<
  string,
  { label: string; badgeClass: string }
> = {
  VERIFIED: {
    label: "Vérifié (MX)",
    badgeClass: "bg-emerald-500/15 text-emerald-300 border border-emerald-500/40",
  },
  LIKELY_PATTERN: {
    label: "Pattern probable",
    badgeClass: "bg-blue-500/15 text-blue-300 border border-blue-500/40",
  },
  GENERIC_HR: {
    label: "Boîte RH vérifiée",
    badgeClass: "bg-cyan-500/15 text-cyan-300 border border-cyan-500/40",
  },
  UNVERIFIED: {
    label: "Non vérifié",
    badgeClass: "bg-rose-500/15 text-rose-300 border border-rose-500/40",
  },
};
