"use client";

import { useState } from "react";
import {
  Mail,
  Play,
  Plus,
  RefreshCw,
  ShieldBan,
  Terminal,
  Trash2,
} from "lucide-react";
import type { AgentLogEntry, BlacklistConfig, HealthInfo } from "@/lib/api";

interface AgentControlPanelProps {
  health: HealthInfo | null;
  logs: AgentLogEntry[];
  blacklist: BlacklistConfig | null;
  busyHunt: boolean;
  busyMail: boolean;
  onRunHunt: () => void;
  onSyncMail: () => void;
  onAddEsn: (company: string) => Promise<void>;
  onRemoveEsn: (company: string) => Promise<void>;
  onRefreshLogs: () => void;
}

const LEVEL_STYLES: Record<string, string> = {
  SUCCESS: "text-emerald-400",
  WARN: "text-amber-300",
  ERROR: "text-rose-400",
  INFO: "text-sky-300",
};

export function AgentControlPanel({
  health,
  logs,
  blacklist,
  busyHunt,
  busyMail,
  onRunHunt,
  onSyncMail,
  onAddEsn,
  onRemoveEsn,
  onRefreshLogs,
}: AgentControlPanelProps) {
  const [newEsn, setNewEsn] = useState("");
  const [esnSearch, setEsnSearch] = useState("");
  const [activeTab, setActiveTab] = useState<"logs" | "blacklist">("logs");

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newEsn.trim()) return;
    await onAddEsn(newEsn.trim());
    setNewEsn("");
  };

  const filteredCompanies = (blacklist?.blacklisted_companies || []).filter((c) =>
    c.toLowerCase().includes(esnSearch.toLowerCase().trim())
  );

  return (
    <section className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left: Orchestration Triggers */}
      <div className="lg:col-span-4 rounded-xl border border-slate-800/90 bg-slate-900/70 p-4 flex flex-col justify-between gap-4">
        <div>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-200">
            Panneau de contrôle des Agents
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Orchestration locale LangGraph + Ollama ({health?.ollama_model || "llama3.2"}) + Playwright.
          </p>

          <div className="mt-4 space-y-2.5">
            <button
              type="button"
              disabled={busyHunt}
              onClick={onRunHunt}
              className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow hover:bg-blue-500 disabled:opacity-50 cursor-pointer transition"
            >
              <Play className={`h-4 w-4 ${busyHunt ? "animate-pulse" : ""}`} />
              {busyHunt ? "Cycle Scout → Tailor → Applier..." : "Run Scout + Applier"}
            </button>

            <button
              type="button"
              disabled={busyMail}
              onClick={onSyncMail}
              className="w-full inline-flex items-center justify-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-4 py-2.5 text-sm font-semibold text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-50 cursor-pointer transition"
            >
              <Mail className={`h-4 w-4 ${busyMail ? "animate-bounce" : ""}`} />
              {busyMail ? "Synchronisation Gmail & Coach..." : "Sync Mail Tracker"}
            </button>
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Mode d&apos;exécution</span>
            <span className="font-mono font-semibold text-blue-300 uppercase">
              {health?.mode || "demo"}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-400">LLM Local Ollama</span>
            <span
              className={`font-medium ${
                health?.ollama_online ? "text-emerald-400" : "text-amber-300"
              }`}
            >
              {health?.ollama_online ? "En ligne" : "Fallback local actif"}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-400">API Gmail OAuth2</span>
            <span
              className={`font-medium ${
                health?.gmail_configured ? "text-emerald-400" : "text-slate-400"
              }`}
            >
              {health?.gmail_configured ? "Connecté" : "Démo (voir README)"}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-400">ESN bloquées</span>
            <span className="font-semibold text-rose-300">
              {blacklist?.blacklisted_companies.length ?? 0} entreprises
            </span>
          </div>
        </div>
      </div>

      {/* Right: Real-Time Logs & ESN Blacklist Editor */}
      <div className="lg:col-span-8 rounded-xl border border-slate-800/90 bg-slate-900/70 p-4 flex flex-col">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setActiveTab("logs")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition cursor-pointer ${
                activeTab === "logs"
                  ? "bg-slate-800 text-white border border-slate-700"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Terminal className="h-3.5 w-3.5 text-cyan-400" />
              Logs Agents en temps réel ({logs.length})
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("blacklist")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition cursor-pointer ${
                activeTab === "blacklist"
                  ? "bg-slate-800 text-white border border-slate-700"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <ShieldBan className="h-3.5 w-3.5 text-rose-400" />
              Liste noire ZÉRO ESN ({blacklist?.blacklisted_companies.length ?? 0})
            </button>
          </div>

          {activeTab === "logs" && (
            <button
              type="button"
              onClick={onRefreshLogs}
              className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/70 px-2.5 py-1 text-xs text-slate-300 hover:text-white cursor-pointer"
            >
              <RefreshCw className="h-3 w-3" />
              Rafraîchir
            </button>
          )}
        </div>

        {activeTab === "logs" ? (
          <div className="mt-3 h-56 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-xs space-y-1.5">
            {logs.length === 0 ? (
              <p className="text-slate-500">Aucun log agent pour le moment.</p>
            ) : (
              logs.map((entry) => {
                const time = entry.created_at
                  ? new Date(entry.created_at).toLocaleTimeString("fr-FR")
                  : "--:--:--";
                return (
                  <div key={entry.id} className="leading-relaxed">
                    <span className="text-slate-500">[{time}]</span>{" "}
                    <span className="font-semibold text-indigo-300">{entry.agent_name}</span>{" "}
                    <span className={LEVEL_STYLES[entry.level] || "text-slate-300"}>
                      {entry.message}
                    </span>
                  </div>
                );
              })
            )}
          </div>
        ) : (
          <div className="mt-3 space-y-3">
            <form onSubmit={handleAdd} className="flex flex-wrap gap-2">
              <input
                type="text"
                value={newEsn}
                onChange={(e) => setNewEsn(e.target.value)}
                placeholder="Ajouter une ESN / cabinet de conseil à bloquer..."
                className="flex-1 min-w-[200px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-rose-500 focus:outline-none"
              />
              <button
                type="submit"
                className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-500 cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" />
                Bloquer ESN
              </button>
              <input
                type="text"
                value={esnSearch}
                onChange={(e) => setEsnSearch(e.target.value)}
                placeholder="Filtrer la liste..."
                className="w-40 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
              />
            </form>

            <div className="h-44 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
              <div className="flex flex-wrap gap-1.5">
                {filteredCompanies.map((company) => (
                  <span
                    key={company}
                    className="inline-flex items-center gap-1.5 rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-1 text-xs text-rose-200"
                  >
                    {company}
                    <button
                      type="button"
                      onClick={() => onRemoveEsn(company)}
                      title={`Retirer ${company}`}
                      className="text-rose-400 hover:text-rose-100 cursor-pointer"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
