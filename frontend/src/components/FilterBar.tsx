"use client";

import { Filter, Search, X } from "lucide-react";
import { IDF_DEPARTMENTS, TARGET_DOMAINS } from "@/lib/api";

interface FilterBarProps {
  status: string;
  department: string;
  domain: string;
  appType: string;
  sortBy: string;
  search: string;
  onStatusChange: (val: string) => void;
  onDepartmentChange: (val: string) => void;
  onDomainChange: (val: string) => void;
  onAppTypeChange: (val: string) => void;
  onSortByChange: (val: string) => void;
  onSearchChange: (val: string) => void;
  onReset: () => void;
}

const STATUS_PILLS = [
  { id: "ALL", label: "Tous statuts" },
  { id: "ENTRETIEN_POSITIF", label: "Entretien / Positif" },
  { id: "ACTION_REQUIRED", label: "Action requise" },
  { id: "POSTULE_AUTO", label: "Postulé auto" },
  { id: "ACCUSE_RECEPTION", label: "Accusé reçu" },
  { id: "RELANCE_REQUISE", label: "Relance 14j" },
  { id: "REFUS", label: "Refus" },
];

export function FilterBar({
  status,
  department,
  domain,
  appType,
  sortBy,
  search,
  onStatusChange,
  onDepartmentChange,
  onDomainChange,
  onAppTypeChange,
  onSortByChange,
  onSearchChange,
  onReset,
}: FilterBarProps) {
  const hasFilters =
    status !== "ALL" ||
    department !== "ALL" ||
    domain !== "ALL" ||
    appType !== "ALL" ||
    search.trim() !== "";

  return (
    <section className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-4 space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400 mr-1">
          <Filter className="h-3.5 w-3.5" />
          Filtres rapides :
        </span>
        {STATUS_PILLS.map((pill) => {
          const active = status === pill.id;
          return (
            <button
              key={pill.id}
              type="button"
              onClick={() => onStatusChange(pill.id)}
              className={`rounded-full px-3 py-1 text-xs font-medium transition cursor-pointer ${
                active
                  ? pill.id === "ENTRETIEN_POSITIF"
                    ? "bg-emerald-500/25 text-emerald-200 border border-emerald-400/60"
                    : "bg-blue-600 text-white border border-blue-400/50"
                  : "bg-slate-800/80 text-slate-300 border border-slate-700 hover:bg-slate-800 hover:text-white"
              }`}
            >
              {pill.label}
            </button>
          );
        })}
        {hasFilters && (
          <button
            type="button"
            onClick={onReset}
            className="ml-auto inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs text-slate-400 hover:bg-slate-800 hover:text-slate-100 cursor-pointer"
          >
            <X className="h-3.5 w-3.5" />
            Réinitialiser
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-5">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Rechercher entreprise, poste, ville..."
            className="w-full rounded-lg border border-slate-700/80 bg-slate-950/70 py-2 pl-9 pr-3 text-sm text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
          />
        </div>

        <select
          value={sortBy}
          onChange={(e) => onSortByChange(e.target.value)}
          className="rounded-lg border border-slate-700/80 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 focus:border-blue-500 focus:outline-none"
        >
          <option value="match_score">Tri : Meilleur Score Match (%)</option>
          <option value="recent">Tri : Plus récentes</option>
        </select>

        <select
          value={appType}
          onChange={(e) => onAppTypeChange(e.target.value)}
          className="rounded-lg border border-slate-700/80 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 focus:border-blue-500 focus:outline-none"
        >
          <option value="ALL">Tous types (Offres & Spontanées)</option>
          <option value="OFFRE">Offres publiées uniquement</option>
          <option value="SPONTANEE">Candidatures spontanées uniquement</option>
        </select>

        <select
          value={department}
          onChange={(e) => onDepartmentChange(e.target.value)}
          className="rounded-lg border border-slate-700/80 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 focus:border-blue-500 focus:outline-none"
        >
          <option value="ALL">Tous départements Île-de-France (75–95)</option>
          {IDF_DEPARTMENTS.map((dept) => (
            <option key={dept.code} value={dept.code}>
              {dept.name}
            </option>
          ))}
        </select>

        <select
          value={domain}
          onChange={(e) => onDomainChange(e.target.value)}
          className="rounded-lg border border-slate-700/80 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 focus:border-blue-500 focus:outline-none"
        >
          <option value="ALL">Tous domaines ingénierie (5 cibles)</option>
          {TARGET_DOMAINS.map((dom) => (
            <option key={dom} value={dom}>
              {dom}
            </option>
          ))}
        </select>
      </div>
    </section>
  );
}
