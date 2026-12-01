"use client";

import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  ExternalLink,
  FileText,
  GraduationCap,
  MapPin,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { STATUS_META, type ApplicationItem } from "@/lib/api";

interface ApplicationsTableProps {
  applications: ApplicationItem[];
  loading: boolean;
  onOpenCv: (app: ApplicationItem) => void;
  onOpenCoach: (app: ApplicationItem) => void;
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
  onOpenCv,
  onOpenCoach,
  onConfirmManual,
}: ApplicationsTableProps) {
  if (loading) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-10 text-center text-sm text-slate-400">
        Chargement des candidatures clients finaux Île-de-France...
      </div>
    );
  }

  if (applications.length === 0) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-10 text-center">
        <p className="text-sm font-medium text-slate-300">
          Aucune candidature ne correspond aux filtres sélectionnés.
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Lancez un cycle <span className="text-blue-400 font-semibold">Run Scout + Applier</span> dans le panneau des agents.
        </p>
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-800/90 bg-slate-900/60 shadow-lg">
      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-800/90 text-left text-sm">
          <thead className="bg-slate-950/80 text-xs uppercase tracking-wider text-slate-400">
            <tr>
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

              return (
                <tr
                  key={app.id}
                  className={`transition hover:bg-slate-800/40 ${
                    app.priority_alert ? "bg-emerald-950/20" : ""
                  }`}
                >
                  {/* Entreprise + Badge Client Final */}
                  <td className="px-4 py-3.5 align-top">
                    <div className="flex items-start gap-2">
                      <Building2 className="mt-0.5 h-4 w-4 shrink-0 text-blue-400" />
                      <div>
                        <p className="font-semibold text-slate-100">{app.company}</p>
                        <span className="mt-1 inline-flex items-center gap-1 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[11px] font-medium text-emerald-300">
                          <ShieldCheck className="h-3 w-3" />
                          {app.company_badge || "Client Final / Grand Groupe"}
                        </span>
                        <p className="mt-0.5 text-[11px] text-slate-500">{app.sector}</p>
                      </div>
                    </div>
                  </td>

                  {/* Intitulé + Domaine */}
                  <td className="px-4 py-3.5 align-top max-w-[270px]">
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
                          {app.action_required_reason || "Validation 2FA / compte requise"}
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
                  <td className="px-4 py-3.5 align-top max-w-[250px]">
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
                          title="Voir le CV PDF généré & la lettre de motivation"
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:border-blue-500/50 hover:bg-slate-800 cursor-pointer"
                        >
                          <FileText className="h-3.5 w-3.5 text-blue-400" />
                          CV
                        </button>
                        <a
                          href={app.offer_url}
                          target="_blank"
                          rel="noreferrer"
                          title="Ouvrir l'offre originale"
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:border-cyan-500/50 hover:bg-slate-800"
                        >
                          <ExternalLink className="h-3.5 w-3.5 text-cyan-400" />
                          Offre
                        </a>
                      </div>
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
