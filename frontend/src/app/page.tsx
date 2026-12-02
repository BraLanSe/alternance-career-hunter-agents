"use client";

import { useCallback, useEffect, useState } from "react";
import { BellRing, Bot, Briefcase, ShieldCheck, Users } from "lucide-react";
import {
  api,
  type AgentLogEntry,
  type ApplicationItem,
  type BlacklistConfig,
  type DiscoveredContact,
  type HealthInfo,
  type KpiSummary,
} from "@/lib/api";
import { AgentControlPanel } from "@/components/AgentControlPanel";
import { ApplicationsTable } from "@/components/ApplicationsTable";
import { CoachModal } from "@/components/CoachModal";
import { ContactsPanel } from "@/components/ContactsPanel";
import { CvPreviewModal } from "@/components/CvPreviewModal";
import { FilterBar } from "@/components/FilterBar";
import { KpiBar } from "@/components/KpiBar";

const EMPTY_KPIS: KpiSummary = {
  total_applications: 0,
  total_sent: 0,
  spontaneous_count: 0,
  positive_rate_pct: 0,
  interviews_count: 0,
  action_required_count: 0,
  refusals_count: 0,
  followups_count: 0,
  average_monthly_gross_eur: 0,
};

export default function DashboardPage() {
  const [activeTab, setActiveTab] = useState<"applications" | "contacts">("applications");
  const [applications, setApplications] = useState<ApplicationItem[]>([]);
  const [contacts, setContacts] = useState<DiscoveredContact[]>([]);
  const [kpis, setKpis] = useState<KpiSummary>(EMPTY_KPIS);
  const [logs, setLogs] = useState<AgentLogEntry[]>([]);
  const [blacklist, setBlacklist] = useState<BlacklistConfig | null>(null);
  const [health, setHealth] = useState<HealthInfo | null>(null);

  const [statusFilter, setStatusFilter] = useState("ALL");
  const [deptFilter, setDeptFilter] = useState("ALL");
  const [domainFilter, setDomainFilter] = useState("ALL");
  const [appTypeFilter, setAppTypeFilter] = useState("ALL");
  const [sortBy, setSortBy] = useState("match_score");
  const [searchFilter, setSearchFilter] = useState("");

  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoBanner, setInfoBanner] = useState<string | null>(null);
  const [busyHunt, setBusyHunt] = useState(false);
  const [busySpontaneous, setBusySpontaneous] = useState(false);
  const [busyMail, setBusyMail] = useState(false);
  const [busyLogin, setBusyLogin] = useState(false);
  const [busyDiscover, setBusyDiscover] = useState(false);
  const [busySendContactId, setBusySendContactId] = useState<number | null>(null);
  const [busyPortalId, setBusyPortalId] = useState<number | null>(null);

  const [selectedCvApp, setSelectedCvApp] = useState<ApplicationItem | null>(null);
  const [selectedCoachApp, setSelectedCoachApp] = useState<ApplicationItem | null>(null);
  const [loadingCoach, setLoadingCoach] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      setErrorMsg(null);
      const [appsData, contactsData, kpiData, logsData, blData, healthData] = await Promise.all([
        api.getApplications({
          status: statusFilter,
          department: deptFilter,
          domain: domainFilter,
          application_type: appTypeFilter,
          sort_by: sortBy,
          search: searchFilter,
        }),
        api.getContacts(),
        api.getKpis(),
        api.getLogs(80),
        api.getBlacklist(),
        api.getHealth(),
      ]);
      setApplications(appsData);
      setContacts(contactsData);
      setKpis(kpiData);
      setLogs(logsData);
      setBlacklist(blData);
      setHealth(healthData);
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? `Impossible de joindre l'API backend (${err.message}). Démarrez FastAPI sur le port 8000.`
          : "Erreur de connexion au backend."
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter, deptFilter, domainFilter, appTypeFilter, sortBy, searchFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    const timer = setInterval(async () => {
      try {
        const logsData = await api.getLogs(80);
        setLogs(logsData);
      } catch {
        // Silent background polling
      }
    }, 8000);
    return () => clearInterval(timer);
  }, []);

  const handleRunHunt = async () => {
    setBusyHunt(true);
    setInfoBanner(null);
    try {
      await api.runHunt(true);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Erreur cycle Hunt live");
    } finally {
      setBusyHunt(false);
    }
  };

  const handleRunSpontaneous = async () => {
    setBusySpontaneous(true);
    setInfoBanner(null);
    try {
      await api.runSpontaneous(5);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Erreur candidatures spontanées");
    } finally {
      setBusySpontaneous(false);
    }
  };

  const handleSyncMail = async () => {
    setBusyMail(true);
    setInfoBanner(null);
    try {
      await api.syncMail();
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Erreur synchro Gmail OAuth2");
    } finally {
      setBusyMail(false);
    }
  };

  const handleBrowserLogin = async () => {
    setBusyLogin(true);
    setErrorMsg(null);
    try {
      const res = await api.launchBrowserLogin();
      setInfoBanner(res.message);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Erreur ouverture Chromium");
    } finally {
      setBusyLogin(false);
    }
  };

  const handleApplyPortal = async (appId: number) => {
    setBusyPortalId(appId);
    setErrorMsg(null);
    try {
      await api.applyOnPortal(appId);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Erreur pré-remplissage Playwright");
    } finally {
      setBusyPortalId(null);
    }
  };

  const handleConfirmManual = async (appId: number) => {
    try {
      await api.confirmManual(appId);
      await loadAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Erreur confirmation manuelle");
    }
  };

  const handleOpenCoach = async (app: ApplicationItem) => {
    setSelectedCoachApp(app);
    if (!app.has_interview_prep) {
      setLoadingCoach(true);
      try {
        const res = await api.generateCoach(app.id);
        setSelectedCoachApp({
          ...app,
          interview_prep: res.interview_prep,
          has_interview_prep: true,
        });
        await loadAll();
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "Erreur génération Coach");
      } finally {
        setLoadingCoach(false);
      }
    }
  };

  const handleAddEsn = async (company: string) => {
    const updated = await api.addBlacklistedCompany(company);
    setBlacklist(updated);
    const logsData = await api.getLogs(80);
    setLogs(logsData);
  };

  const handleRemoveEsn = async (company: string) => {
    const updated = await api.removeBlacklistedCompany(company);
    setBlacklist(updated);
    const logsData = await api.getLogs(80);
    setLogs(logsData);
  };

  const handleDiscoverContacts = async (params: {
    company_name?: string;
    explicit_domain?: string;
    max_companies?: number;
  }) => {
    setBusyDiscover(true);
    setErrorMsg(null);
    setInfoBanner(null);
    try {
      const res = await api.findContacts(params);
      setInfoBanner(
        `Agent_ContactFinder terminé : ${res.result.total_contacts_found} contact(s) pro découvert(s) sur ${res.result.companies_scanned} entreprise(s), dont ${res.result.total_verified} fiable(s).`
      );
      await loadAll();
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Erreur lors de la recherche OSINT de contacts."
      );
    } finally {
      setBusyDiscover(false);
    }
  };

  const handleSendSpontaneousToContact = async (contactId: number) => {
    setBusySendContactId(contactId);
    setErrorMsg(null);
    setInfoBanner(null);
    try {
      const res = await api.sendSpontaneousToContact(contactId);
      if (res.sent) {
        setInfoBanner(
          `Candidature spontanée ESME envoyée par Gmail à ${res.contact.full_name} (${res.contact.email}).`
        );
      } else {
        setInfoBanner(
          `Candidature préparée pour ${res.contact.full_name} (${res.contact.email}) sans envoi auto (${res.reason || "anti-rebond / brouillon"}).`
        );
      }
      await loadAll();
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Erreur lors de l'envoi au contact."
      );
    } finally {
      setBusySendContactId(null);
    }
  };

  const positiveAlerts = applications.filter((a) => a.status === "ENTRETIEN_POSITIF");
  const hasActiveFilters =
    statusFilter !== "ALL" ||
    deptFilter !== "ALL" ||
    domainFilter !== "ALL" ||
    appTypeFilter !== "ALL" ||
    searchFilter.trim() !== "";

  return (
    <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8 space-y-6">
      {/* Header */}
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800/80 pb-5">
        <div className="flex items-center gap-3.5">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-blue-500/40 bg-blue-600/20 text-blue-400">
            <Bot className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-50 sm:text-2xl">
              Alternance Career Hunter Agents
            </h1>
            <p className="text-xs text-slate-400 sm:text-sm">
              Mode Production Réelle · Alternance Ingénieur 2–3 ans (Sept. 2027) · Île-de-France uniquement
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-3 py-1 text-xs font-semibold text-emerald-300">
            <ShieldCheck className="h-3.5 w-3.5" />
            ZÉRO ESN · Anti-Hallucination ATS
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/35 bg-cyan-500/10 px-3 py-1 text-xs font-semibold text-cyan-300">
            IDF Strict : 75 · 77 · 78 · 91 · 92 · 93 · 94 · 95
          </span>
        </div>
      </header>

      {/* Priority Interview Alert Banner */}
      {positiveAlerts.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-500/40 bg-emerald-950/40 px-4 py-3">
          <div className="flex items-center gap-3">
            <BellRing className="h-5 w-5 text-emerald-400 shrink-0" />
            <p className="text-sm text-emerald-100">
              <span className="font-bold">{positiveAlerts.length} réponse(s) positive(s) / entretien(s)</span>{" "}
              détectée(s) chez{" "}
              <span className="font-semibold">
                {positiveAlerts.map((a) => a.company).join(", ")}
              </span>
              . Les fiches Agent_Coach sont prêtes !
            </p>
          </div>
          <button
            type="button"
            onClick={() => setStatusFilter("ENTRETIEN_POSITIF")}
            className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 cursor-pointer"
          >
            Voir uniquement les entretiens
          </button>
        </div>
      )}

      {infoBanner && (
        <div className="rounded-xl border border-blue-500/40 bg-blue-950/40 px-4 py-3 text-sm text-blue-200">
          {infoBanner}
        </div>
      )}

      {errorMsg && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* KPIs */}
      <KpiBar kpis={kpis} />

      {/* Agent Control Panel */}
      <AgentControlPanel
        health={health}
        logs={logs}
        blacklist={blacklist}
        busyHunt={busyHunt}
        busySpontaneous={busySpontaneous}
        busyMail={busyMail}
        busyLogin={busyLogin}
        onRunHunt={handleRunHunt}
        onRunSpontaneous={handleRunSpontaneous}
        onSyncMail={handleSyncMail}
        onBrowserLogin={handleBrowserLogin}
        onAddEsn={handleAddEsn}
        onRemoveEsn={handleRemoveEsn}
        onRefreshLogs={loadAll}
      />

      {/* View Switcher Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-800/80 pb-3">
        <button
          type="button"
          onClick={() => setActiveTab("applications")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold transition cursor-pointer ${
            activeTab === "applications"
              ? "bg-blue-600 text-white shadow"
              : "border border-slate-800 bg-slate-900/70 text-slate-300 hover:bg-slate-800"
          }`}
        >
          <Briefcase className="h-4 w-4" />
          Suivi des Candidatures
          <span className="rounded-full bg-slate-950/50 px-2 py-0.5 text-[11px]">
            {applications.length}
          </span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("contacts")}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold transition cursor-pointer ${
            activeTab === "contacts"
              ? "bg-indigo-600 text-white shadow"
              : "border border-slate-800 bg-slate-900/70 text-slate-300 hover:bg-slate-800"
          }`}
        >
          <Users className="h-4 w-4" />
          Contacts RH &amp; Managers
          <span className="rounded-full bg-slate-950/50 px-2 py-0.5 text-[11px]">
            {contacts.length}
          </span>
        </button>
      </div>

      {activeTab === "applications" ? (
        <>
          {/* Quick Filters */}
          <FilterBar
            status={statusFilter}
            department={deptFilter}
            domain={domainFilter}
            appType={appTypeFilter}
            sortBy={sortBy}
            search={searchFilter}
            onStatusChange={setStatusFilter}
            onDepartmentChange={setDeptFilter}
            onDomainChange={setDomainFilter}
            onAppTypeChange={setAppTypeFilter}
            onSortByChange={setSortBy}
            onSearchChange={setSearchFilter}
            onReset={() => {
              setStatusFilter("ALL");
              setDeptFilter("ALL");
              setDomainFilter("ALL");
              setAppTypeFilter("ALL");
              setSortBy("match_score");
              setSearchFilter("");
            }}
          />

          {/* Applications Table */}
          <ApplicationsTable
            applications={applications}
            loading={loading}
            hasActiveFilters={hasActiveFilters}
            cvLoaded={Boolean(health?.cv_loaded)}
            busyPortalId={busyPortalId}
            onRunHunt={handleRunHunt}
            onRunSpontaneous={handleRunSpontaneous}
            onOpenCv={(app) => setSelectedCvApp(app)}
            onOpenCoach={handleOpenCoach}
            onApplyPortal={handleApplyPortal}
            onConfirmManual={handleConfirmManual}
          />
        </>
      ) : (
        <ContactsPanel
          contacts={contacts}
          minEmailConfidence={health?.min_email_confidence ?? 70}
          busyDiscover={busyDiscover}
          busySendContactId={busySendContactId}
          onDiscoverContacts={handleDiscoverContacts}
          onSendSpontaneous={handleSendSpontaneousToContact}
        />
      )}

      {/* Modals */}
      <CvPreviewModal
        application={selectedCvApp}
        onClose={() => setSelectedCvApp(null)}
        onSentSuccess={loadAll}
      />
      <CoachModal
        application={selectedCoachApp}
        loading={loadingCoach}
        onClose={() => setSelectedCoachApp(null)}
      />
    </main>
  );
}
