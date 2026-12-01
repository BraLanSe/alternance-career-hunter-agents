"use client";

import { Download, FileText, Mail, X } from "lucide-react";
import { api, type ApplicationItem } from "@/lib/api";

interface CvPreviewModalProps {
  application: ApplicationItem | null;
  onClose: () => void;
}

export function CvPreviewModal({ application, onClose }: CvPreviewModalProps) {
  if (!application) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="relative flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl">
        <div className="flex items-start justify-between border-b border-slate-800 bg-slate-950/80 px-6 py-4">
          <div>
            <div className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-blue-400">
              <FileText className="h-4 w-4" />
              Agent_Tailor — Dossier de Candidature Sur Mesure
            </div>
            <h3 className="mt-1 text-lg font-bold text-slate-50">
              {application.company} — {application.title}
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="overflow-y-auto p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-blue-500/30 bg-blue-950/25 p-4">
            <div>
              <p className="text-sm font-semibold text-slate-100">
                CV PDF Ciblé ({application.domain})
              </p>
              <p className="text-xs text-slate-400">
                Généré depuis master_profile.json avec priorisation des compétences de l&apos;offre.
              </p>
            </div>
            <a
              href={api.getCvDownloadUrl(application.id)}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-500"
            >
              <Download className="h-4 w-4" />
              Télécharger / Ouvrir le CV PDF
            </a>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
              Message de motivation sur mesure
            </h4>
            <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-slate-200">
              {application.cover_letter || "Lettre non générée."}
            </pre>
          </div>

          {application.followup_draft_body && (
            <div className="rounded-xl border border-violet-500/30 bg-violet-950/20 p-4">
              <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-violet-300 mb-2">
                <Mail className="h-3.5 w-3.5" />
                Brouillon de relance Gmail (J+14)
              </h4>
              <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-violet-100">
                {application.followup_draft_body}
              </pre>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
