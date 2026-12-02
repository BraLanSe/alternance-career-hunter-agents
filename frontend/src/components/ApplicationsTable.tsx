"use client";

import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  ExternalLink,
  FileText,
  GraduationCap,
  MapPin,
  Play,
  Radar,
  SendHorizontal,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { STATUS_META, type ApplicationItem } from "@/lib/api";

interface ApplicationsTableProps {
  applications: ApplicationItem[];
  loading: boolean;
  hasActiveFilters: boolean;
  cvLoaded: boolean;
  busyPortalId: number | null;
  onRunHunt: () => void;
  onRunSpontaneous: () => void;
  onOpenCv: (app: ApplicationItem) => void;
  onOpenCoach: (app: ApplicationItem) => void;
  onApplyPortal: (appId: number) => void;
  onConfirmManual: (appId: number) => void;
}

function formatDate(iso: string | null): string {
  if (!iso) return "—";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "—";
  return dt.toLocaleDateString("fr-FR", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export function ApplicationsTable({
  applications,
  loading,
  hasActiveFilters,
  cvLoaded,
  busyPortalId,
  onRunHunt,
  onRunSpontaneous,
  onOpenCv,
  onOpenCoach,
  onApplyPortal,
  onConfirmManual,
}: ApplicationsTableProps) {
  if (loading) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-10 text-center text-sm text-slate-400">
        Chargement des candidatures depuis applications.db...
      </div>
    );
  }

  if (applications.length === 0) {
    return (
      <div className="rounded-2xl border border-dashed border-slate-700/90 bg-slate-900/50 px-6 py-14 text-center">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl border border-blue-500/30 bg-blue-500/10 text-blue-400">
          <Radar className="h-6 w-6" />
        </div>
        <h3 className="mt-4 text-base font-semibold text-slate-100">
          {hasActiveFilters
            ? "Aucune candidature ne correspond à ces filtres"
            : "Aucune candidature enregistrée — Mode Production Réelle"}
        </h3>
        <p className="mx-auto mt-2 max-w-xl text-xs leading-relaxed text-slate-400">
          {hasActiveFilters
            ? "Modifiez ou réinitialisez vos filtres pour afficher vos candidatures."
            : "Votre base SQLite démarre propre et vide (zéro donnée fictive). Déposez votre vrai CV dans data/my_cv.pdf puis lancez une collecte en direct ou des candidatures spontanées auprès des grands groupes d'Île-de-France."}
        </p>

        {!hasActiveFilters && (
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              onClick={onRunHunt}
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-xs font-semibold text-white shadow hover:bg-blue-500 cursor-pointer transition"
            >
              <Play className="h-4 w-4" />
              Lancer une chasse en direct (Offres IDF)
            </button>
            <button
              type="button"
              onClick={onRunSpontaneous}
              className="inline-flex items-center gap-2 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-4 py-2.5 text-xs font-semibold text-indigo-200 hover:bg-indigo-500/25 cursor-pointer transition"
            >
              <SendHorizontal className="h-4 w-4" />
              Générer 5 candidatures spontanées IDF
            </button>
          </div>
        )}

        {!hasActiveFilters && (
          <p className="mt-4 text-[11px] text-slate-500">
            CV source :{" "}
            <span className={cvLoaded ? "text-emerald-400 font-semibold" : "text-amber-300 font-semibold"}>
              {cvLoaded
                ? "data/my_cv.pdf chargé — contrôle anti-hallucination actif"
                : "en attente de data/my_cv.pdf (ou data/my_cv.docx)"}
            </span>
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-800/90 bg-slate-900/60 shadow-lg">
      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-800/90 text-left text-sm">
          <thead className="bg-slate-950/80 text-xs uppercase tracking-wider text-slate-400">
            <tr>
              <th className="px-4 py-3.5 font-semibold">Type</th>
              <th className="px-4 py-3.5 font-semibold">Score Match</th>
              <th className="px-4 py-3.5 font-semibold">Entreprise</th>
              <th className="px-4 py-3.5 font-semibold">Intitulé du poste & Domaine</th>
              <th className="px-4 py-3.5 font-semibold">Localisation (IDF)</th>
              <th className="px-4 py-3.5 font-semibold">Rémunération</th>
              <th className="px-4 py-3.5 font-semibold">Date</th>
              <th className="px-4 py-3.5 font-semibold">Statut</th>
              <th className="px-4 py-3.5 font-semibold">Dernier email (résumé IA)</th>
              <th className="px-4 py-3.5 text-right font-semibold">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {applications.map((app) => {
              const meta = STATUS_META[app.status] || {
                label: app.status,
                badgeClass: "bg-slate-800 text-slate-300 border border-slate-700",
              };
              const isSpontaneous = app.application_type === "SPONTANEE";

              return (
                <tr
                  key={app.id}
                  className={`transition hover:bg-slate-800/40 ${
                    app.priority_alert ? "bg-emerald-950/20" : ""
                  }`}
                >
                  {/* Type (Offre vs Spontanée) */}
                  <td className="px-4 py-3.5 align-top whitespace-nowrap">
                    <span
                      className={`inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-semibold ${
                        isSpontaneous
                          ? "border border-fuchsia-500/40 bg-fuchsia-500/15 text-fuchsia-200"
                          : "border border-cyan-500/35 bg-cyan-500/10 text-cyan-200"
                      }`}
                    >
                      {isSpontaneous ? "Spontanée" : "Offre"}
                    </span>
                    {app.ats_match_score !== null && (
                      <p className="mt-1 text-[10px] font-medium text-emerald-300/90">
                        ATS {app.ats_match_score}% {app.fact_check_passed ? "✓" : ""}
                      </p>
                    )}
                  </td>

                  {/* Score Match (%) + Justification Tooltip */}
                  <td className="px-4 py-3.5 align-top whitespace-nowrap">
                    {app.match_score !== null && app.match_score !== undefined ? (
                      <div className="group relative inline-block">
                        <span
                          title={app.match_reason || "Score d'adéquation profil"}
                          className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-bold cursor-help ${
                            app.match_score >= 80
                              ? "border border-emerald-500/50 bg-emerald-500/15 text-emerald-300"
                              : app.match_score >= 70
                                ? "border border-blue-500/45 bg-blue-500/15 text-blue-200"
                                : "border border-slate-600 bg-slate-800 text-slate-300"
                          }`}
                        >
                          {app.match_score} %
                        </span>
                        {app.match_reason && (
                          <div className="pointer-events-none absolute left-0 top-full z-30 mt-1.5 hidden w-72 whitespace-normal rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-[11px] leading-relaxed text-slate-200 shadow-xl group-hover:block">
                            <p className="font-semibold text-blue-300 mb-1">
                              Justification Profile Matcher :
                            </p>
                            <p>{app.match_reason}</p>
                          </div>
                        )}
                      </div>
                    ) : (
                      <span className="text-xs text-slate-500">—</span>
                    )}
                    {app.contract_duration && (
                      <p className="mt-1 text-[10px] text-slate-400">{app.contract_duration}</p>
                    )}
                  </td>

                  {/* Entreprise + Badge Company Type réel (Client Final / ETI / ESN) */}
                  <td className="px-4 py-3.5 align-top">
                    <div className="flex items-start gap-2">
                      <Building2 className="mt-0.5 h-4 w-4 shrink-0 text-blue-400" />
                      <div>
                        <p className="font-semibold text-slate-100">{app.company}</p>
                        {(() => {
                          const badge = app.company_badge || "Entreprise IT IDF";
                          const isEsn = badge.toUpperCase().includes("ESN");
                          const isEti = badge.toUpperCase().includes("ETI");
                          const cls = isEsn
                            ? "border-amber-500/35 bg-amber-500/10 text-amber-300"
                            : isEti
                              ? "border-cyan-500/35 bg-cyan-500/10 text-cyan-300"
                              : "border-emerald-500/30 bg-emerald-500/10 text-emerald-300";
                          return (
                            <span
                              className={`mt-1 inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[11px] font-medium ${cls}`}
                            >
                              <ShieldCheck className="h-3 w-3" />
                              {badge}
                            </span>
                          );
                        })()}
                        <p className="mt-0.5 text-[11px] text-slate-500">{app.sector}</p>
                        {(app.contact_name || app.contact_email) && (
                          <p
                            className="mt-1 text-[11px] text-cyan-300/90 leading-snug"
                            title={app.contact_role || undefined}
                          >
                            À :{" "}
                            <span className="font-medium">
                              {app.contact_name || "Recrutement"}
                            </span>
                            {app.contact_email && (
                              <span className="block font-mono text-[10px] text-slate-400">
                                {app.contact_email}
                              </span>
                            )}
                          </p>
                        )}
                      </div>
                    </div>
                  </td>

                  {/* Intitulé + Domaine */}
                  <td className="px-4 py-3.5 align-top max-w-[260px]">
                    <p className="font-medium text-slate-100 leading-snug">{app.title}</p>
                    <span className="mt-1.5 inline-block rounded-md border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-[11px] font-medium text-indigo-300">
                      {app.domain}
                    </span>
                    <span className="ml-1.5 inline-block text-[11px] text-slate-500">
                      via {app.source_portal}
                    </span>
                  </td>

                  {/* Localisation IDF */}
                  <td className="px-4 py-3.5 align-top whitespace-nowrap">
                    <div className="inline-flex items-center gap-1.5 text-slate-200">
                      <MapPin className="h-3.5 w-3.5 text-cyan-400" />
                      <span>{app.city}</span>
                    </div>
                    <p className="mt-0.5 text-xs text-slate-400">
                      {app.department_code} — {app.department_name}
                    </p>
                  </td>

                  {/* Rémunération */}
                  <td className="px-4 py-3.5 align-top whitespace-nowrap">
                    <p className="font-semibold text-slate-100">
                      {Math.round(app.salary_monthly_gross).toLocaleString("fr-FR")} €{" "}
                      <span className="text-xs font-normal text-slate-400">brut/mois</span>
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      {app.salary_is_estimated ? "Estimé grille légale" : "Précisé offre"}
                    </p>
                  </td>

                  {/* Date */}
                  <td className="px-4 py-3.5 align-top whitespace-nowrap text-xs text-slate-300">
                    {formatDate(app.applied_at || app.created_at)}
                  </td>

                  {/* Statut */}
                  <td className="px-4 py-3.5 align-top">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap ${meta.badgeClass}`}
                    >
                      {app.priority_alert && <Sparkles className="h-3 w-3" />}
                      {app.status === "ACTION_REQUIRED" && (
                        <AlertTriangle className="h-3 w-3" />
                      )}
                      {meta.label}
                    </span>
                    {app.status === "ACTION_REQUIRED" && (
                      <div className="mt-1.5 space-y-1.5 max-w-[200px]">
                        <p className="text-[11px] text-amber-200/80 leading-tight">
                          {app.action_required_reason || "Validation manuelle requise"}
                        </p>
                        <button
                          type="button"
                          onClick={() => onConfirmManual(app.id)}
                          className="inline-flex items-center gap-1 rounded-md border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-200 hover:bg-amber-500/25 cursor-pointer"
                        >
                          <CheckCircle2 className="h-3 w-3" />
                          Confirmer envoi manuel
                        </button>
                      </div>
                    )}
                  </td>

                  {/* Dernier email reçu */}
                  <td className="px-4 py-3.5 align-top max-w-[240px]">
                    {app.last_email_summary ? (
                      <div className="space-y-0.5">
                        <p className="text-xs text-slate-200 leading-relaxed line-clamp-3">
                          {app.last_email_summary}
                        </p>
                        {app.last_email_at && (
                          <p className="text-[11px] text-slate-500">
                            Reçu le {formatDate(app.last_email_at)}
                          </p>
                        )}
                      </div>
                    ) : (
                      <span className="text-xs text-slate-500 italic">
                        En attente de réponse Gmail...
                      </span>
                    )}
                  </td>

                  {/* Actions */}
                  <td className="px-4 py-3.5 align-top text-right">
                    <div className="flex flex-col items-end gap-1.5">
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => onOpenCv(app)}
                          title="Voir le CV PDF ATS généré & la lettre de motivation"
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:border-blue-500/50 hover:bg-slate-800 cursor-pointer"
                        >
                          <FileText className="h-3.5 w-3.5 text-blue-400" />
                          CV
                        </button>
                        {app.offer_url && (
                          <a
                            href={app.offer_url}
                            target="_blank"
                            rel="noreferrer"
                            title={isSpontaneous ? "Ouvrir le portail carrières" : "Ouvrir l'offre originale"}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:border-cyan-500/50 hover:bg-slate-800"
                          >
                            <ExternalLink className="h-3.5 w-3.5 text-cyan-400" />
                            {isSpontaneous ? "Portail" : "Offre"}
                          </a>
                        )}
                      </div>
                      {app.offer_url && (
                        <button
                          type="button"
                          disabled={busyPortalId === app.id}
                          onClick={() => onApplyPortal(app.id)}
                          title="Pré-remplir le formulaire sur le site entreprise via Playwright (cookies locaux)"
                          className="inline-flex items-center gap-1 rounded-lg border border-blue-500/40 bg-blue-500/15 px-2.5 py-1.5 text-xs font-semibold text-blue-200 hover:bg-blue-500/25 disabled:opacity-50 cursor-pointer"
                        >
                          <Play className="h-3.5 w-3.5" />
                          {busyPortalId === app.id ? "Pré-remplissage..." : "Pré-remplir site"}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => onOpenCoach(app)}
                        className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition cursor-pointer ${
                          app.has_interview_prep
                            ? "border border-emerald-500/50 bg-emerald-500/20 text-emerald-200 hover:bg-emerald-500/30"
                            : "border border-slate-700 bg-slate-800/60 text-slate-300 hover:border-indigo-500/50 hover:text-white"
                        }`}
                      >
                        <GraduationCap className="h-3.5 w-3.5" />
                        {app.has_interview_prep ? "Fiche Entretien" : "Générer Coach"}
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
