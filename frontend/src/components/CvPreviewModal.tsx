"use client";

import { useState } from "react";
import { Download, FileText, Mail, Send, ShieldCheck, X } from "lucide-react";
import { api, type ApplicationItem } from "@/lib/api";

interface CvPreviewModalProps {
  application: ApplicationItem | null;
  onClose: () => void;
  onSentSuccess?: () => void;
}

export function CvPreviewModal({ application, onClose, onSentSuccess }: CvPreviewModalProps) {
  const [recipient, setRecipient] = useState("");
  const [sending, setSending] = useState(false);
  const [sendFeedback, setSendFeedback] = useState<string | null>(null);

  if (!application) return null;

  const handleSendGmail = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!recipient.trim()) return;
    setSending(true);
    setSendFeedback(null);
    try {
      await api.sendByGmail(application.id, recipient.trim());
      setSendFeedback(`Email + CV PDF envoyés automatiquement à ${recipient.trim()} !`);
      setRecipient("");
      onSentSuccess?.();
    } catch (err) {
      setSendFeedback(err instanceof Error ? err.message : "Erreur lors de l'envoi Gmail.");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="relative flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl">
        <div className="flex items-start justify-between border-b border-slate-800 bg-slate-950/80 px-6 py-4">
          <div>
            <div className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-blue-400">
              <FileText className="h-4 w-4" />
              Agent_Tailor — Dossier ATS Vérifié Sans Hallucination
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
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <p className="text-sm font-semibold text-slate-100">
                  CV PDF Optimisé ATS ({application.domain})
                </p>
                {application.ats_match_score !== null && (
                  <span className="rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-300">
                    Score ATS {application.ats_match_score}%
                  </span>
                )}
              </div>
              <p className="inline-flex items-center gap-1.5 text-xs text-slate-400">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                {application.fact_check_passed
                  ? "Contrôle fact_check_cv validé : 100 % fidèle à votre CV source (zéro compétence inventée)."
                  : "Corrigé automatiquement par fact_check_cv pour rester fidèle au CV source."}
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

          <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-4 space-y-2.5">
            <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-300">
              <Send className="h-3.5 w-3.5" />
              Envoi direct par Gmail API (avec CV PDF ESME en pièce jointe)
            </h4>
            <p className="text-xs text-slate-400">
              Si vous avez un contact RH / manager (LinkedIn, forum ESME, réseau), saisissez son adresse email pour envoyer immédiatement ce dossier :
            </p>
            <form onSubmit={handleSendGmail} className="flex flex-wrap gap-2">
              <input
                type="email"
                required
                value={recipient}
                onChange={(e) => setRecipient(e.target.value)}
                placeholder="prenom.nom@entreprise.fr"
                className="flex-1 min-w-[220px] rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={sending}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50 cursor-pointer"
              >
                <Send className="h-3.5 w-3.5" />
                {sending ? "Envoi Gmail..." : "Envoyer par Gmail"}
              </button>
            </form>
            {sendFeedback && (
              <p className="text-xs font-medium text-emerald-200">{sendFeedback}</p>
            )}
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
              {application.application_type === "SPONTANEE"
                ? "Message de candidature spontanée personnalisé"
                : "Message de motivation sur mesure"}
            </h4>
            <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-slate-200">
              {application.cover_letter || "Message non généré."}
            </pre>
          </div>

          {application.followup_draft_body && (
            <div className="rounded-xl border border-violet-500/30 bg-violet-950/20 p-4">
              <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-violet-300 mb-2">
                <Mail className="h-3.5 w-3.5" />
                Brouillon Gmail OAuth2 ({application.followup_draft_id ? "créé dans Gmail" : "prêt à copier"})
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
