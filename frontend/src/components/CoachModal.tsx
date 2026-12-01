"use client";

import { GraduationCap, HelpCircle, MessageSquareQuote, Sparkles, Target, X } from "lucide-react";
import type { ApplicationItem } from "@/lib/api";

interface CoachModalProps {
  application: ApplicationItem | null;
  loading: boolean;
  onClose: () => void;
}

export function CoachModal({ application, loading, onClose }: CoachModalProps) {
  if (!application) return null;
  const prep = application.interview_prep;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="relative flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl">
        <div className="flex items-start justify-between border-b border-slate-800 bg-slate-950/80 px-6 py-4">
          <div>
            <div className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-emerald-400">
              <GraduationCap className="h-4 w-4" />
              Agent_Coach — Fiche de Préparation Entretien
            </div>
            <h3 className="mt-1 text-lg font-bold text-slate-50">
              {application.company} — {application.title}
            </h3>
            <p className="text-xs text-slate-400">
              {application.domain} · {application.city} ({application.department_code})
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="overflow-y-auto p-6 space-y-6">
          {loading || !prep ? (
            <div className="py-12 text-center text-sm text-slate-400">
              Génération de la fiche de préparation entretien par Agent_Coach...
            </div>
          ) : (
            <>
              {/* Company overview */}
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <h4 className="flex items-center gap-2 text-sm font-semibold text-blue-300">
                  <Sparkles className="h-4 w-4" />
                  Présentation du Client Final
                </h4>
                <p className="mt-2 text-sm leading-relaxed text-slate-300">
                  {prep.company_overview}
                </p>
              </div>

              {/* 30s Pitch */}
              {prep.pitch_30s && (
                <div className="rounded-xl border border-emerald-500/25 bg-emerald-950/20 p-4">
                  <h4 className="flex items-center gap-2 text-sm font-semibold text-emerald-300">
                    <MessageSquareQuote className="h-4 w-4" />
                    Pitch d&apos;ouverture (30 secondes — Rentrée Septembre 2027)
                  </h4>
                  <p className="mt-2 text-sm italic leading-relaxed text-emerald-100/90">
                    « {prep.pitch_30s} »
                  </p>
                </div>
              )}

              {/* Technical stakes */}
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <h4 className="flex items-center gap-2 text-sm font-semibold text-indigo-300">
                  <Target className="h-4 w-4" />
                  Enjeux Techniques du Poste
                </h4>
                <ul className="mt-2 space-y-1.5 text-sm text-slate-300 list-disc pl-5">
                  {prep.role_technical_stakes.map((stake, idx) => (
                    <li key={idx}>{stake}</li>
                  ))}
                </ul>
              </div>

              {/* 10 Technical Q&A */}
              <div>
                <h4 className="text-sm font-semibold uppercase tracking-wider text-slate-200 mb-3">
                  10 Questions Techniques Probables & Réponses Attendues
                </h4>
                <div className="space-y-3">
                  {prep.technical_questions.map((qa, idx) => (
                    <div
                      key={idx}
                      className="rounded-xl border border-slate-800 bg-slate-950/70 p-4"
                    >
                      <p className="text-sm font-semibold text-slate-100">
                        {idx + 1}. {qa.question}
                      </p>
                      <p className="mt-2 text-xs leading-relaxed text-slate-300 border-l-2 border-emerald-500/60 pl-3">
                        <span className="font-semibold text-emerald-300">Réponse attendue : </span>
                        {qa.expected_answer}
                      </p>
                    </div>
                  ))}
                </div>
              </div>

              {/* Recruiter Questions */}
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <h4 className="flex items-center gap-2 text-sm font-semibold text-amber-300">
                  <HelpCircle className="h-4 w-4" />
                  Questions Pertinentes à Poser au Recruteur / Tech Lead
                </h4>
                <ul className="mt-2 space-y-1.5 text-sm text-slate-300 list-disc pl-5">
                  {prep.recruiter_questions.map((q, idx) => (
                    <li key={idx}>{q}</li>
                  ))}
                </ul>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
