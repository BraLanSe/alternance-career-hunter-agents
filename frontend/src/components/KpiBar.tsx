"use client";

import { Award, Euro, Send, TrendingUp } from "lucide-react";
import type { KpiSummary } from "@/lib/api";

interface KpiBarProps {
  kpis: KpiSummary;
}

export function KpiBar({ kpis }: KpiBarProps) {
  const cards = [
    {
      label: "Candidatures envoyées",
      value: `${kpis.total_sent}`,
      sub: `${kpis.action_required_count} en attente validation humaine`,
      icon: Send,
      accent: "text-blue-400 bg-blue-500/10 border-blue-500/25",
    },
    {
      label: "Taux de réponse positive",
      value: `${kpis.positive_rate_pct.toFixed(1)} %`,
      sub: `${kpis.refusals_count} refus · ${kpis.followups_count} relance(s)`,
      icon: TrendingUp,
      accent: "text-emerald-400 bg-emerald-500/10 border-emerald-500/25",
    },
    {
      label: "Entretiens décrochés",
      value: `${kpis.interviews_count}`,
      sub: "Fiches Agent_Coach prêtes",
      icon: Award,
      accent: "text-amber-300 bg-amber-500/10 border-amber-500/25",
    },
    {
      label: "Rémunération moyenne constatée",
      value: `${Math.round(kpis.average_monthly_gross_eur).toLocaleString("fr-FR")} €`,
      sub: "Brut / mois (Île-de-France)",
      icon: Euro,
      accent: "text-cyan-400 bg-cyan-500/10 border-cyan-500/25",
    },
  ];

  return (
    <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {cards.map((card) => {
        const Icon = card.icon;
        return (
          <div
            key={card.label}
            className="rounded-xl border border-slate-800/90 bg-slate-900/70 p-4 shadow-sm backdrop-blur transition hover:border-slate-700"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-slate-400">
                  {card.label}
                </p>
                <p className="mt-2 text-2xl font-bold tracking-tight text-slate-50">
                  {card.value}
                </p>
                <p className="mt-1 text-xs text-slate-400">{card.sub}</p>
              </div>
              <div className={`rounded-lg border p-2.5 ${card.accent}`}>
                <Icon className="h-5 w-5" />
              </div>
            </div>
          </div>
        );
      })}
    </section>
  );
}
