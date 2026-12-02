"use client";

import { useState } from "react";
import {
  Building2,
  CheckCircle2,
  ExternalLink,
  Globe,
  Loader2,
  Mail,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  Users,
} from "lucide-react";
import { VERIFICATION_META, type DiscoveredContact } from "@/lib/api";

interface ContactsPanelProps {
  contacts: DiscoveredContact[];
  minEmailConfidence: number;
  busyDiscover: boolean;
  busySendContactId: number | null;
  onDiscoverContacts: (params: {
    company_name?: string;
    explicit_domain?: string;
    max_companies?: number;
  }) => Promise<void>;
  onSendSpontaneous: (contactId: number) => Promise<void>;
}

export function ContactsPanel({
  contacts,
  minEmailConfidence,
  busyDiscover,
  busySendContactId,
  onDiscoverContacts,
  onSendSpontaneous,
}: ContactsPanelProps) {
  const [companyInput, setCompanyInput] = useState("");
  const [domainInput, setDomainInput] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [searchQuery, setSearchQuery] = useState("");

  const handleSubmitCompany = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!companyInput.trim()) return;
    await onDiscoverContacts({
      company_name: companyInput.trim(),
      explicit_domain: domainInput.trim(),
    });
    setCompanyInput("");
    setDomainInput("");
  };

  const filteredContacts = contacts.filter((c) => {
    if (statusFilter !== "ALL" && c.verification_status !== statusFilter) {
      return false;
    }
    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      return (
        c.company_name.toLowerCase().includes(q) ||
        c.full_name.toLowerCase().includes(q) ||
        c.role.toLowerCase().includes(q) ||
        c.email.toLowerCase().includes(q) ||
        c.domain.toLowerCase().includes(q)
      );
    }
    return true;
  });

  const verifiedCount = contacts.filter(
    (c) => c.confidence_score >= minEmailConfidence
  ).length;

  return (
    <section className="space-y-4">
      {/* OSINT Discovery Bar */}
      <div className="rounded-xl border border-slate-800/90 bg-slate-900/70 p-4 shadow-lg space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-indigo-500/40 bg-indigo-500/15 text-indigo-300">
              <Users className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-slate-100">
                Agent_ContactFinder — Découverte OSINT & Vérification DNS/MX
              </h2>
              <p className="text-xs text-slate-400">
                Strictement RGPD : uniquement des adresses professionnelles sur domaine entreprise
                (zéro webmail personnel). Anti-rebond actif : envoi auto autorisé si confiance &ge;{" "}
                <span className="font-semibold text-emerald-300">{minEmailConfidence}%</span>.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <span className="rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1 font-semibold text-emerald-300">
              {verifiedCount} contact(s) fiables (&ge; {minEmailConfidence}%)
            </span>
            <button
              type="button"
              disabled={busyDiscover}
              onClick={() => onDiscoverContacts({ max_companies: 5 })}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/45 bg-indigo-600/25 px-3 py-1.5 text-xs font-semibold text-indigo-100 hover:bg-indigo-600/40 disabled:opacity-50 cursor-pointer transition"
            >
              {busyDiscover ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Search className="h-3.5 w-3.5" />
              )}
              Scanner 5 entreprises IDF
            </button>
          </div>
        </div>

        {/* On-the-fly single company OSINT search */}
        <form
          onSubmit={handleSubmitCompany}
          className="grid grid-cols-1 gap-2.5 sm:grid-cols-12 pt-1"
        >
          <div className="sm:col-span-5">
            <input
              type="text"
              value={companyInput}
              onChange={(e) => setCompanyInput(e.target.value)}
              placeholder="Nom d'une entreprise IDF (ex : Thales, Datadog, Capgemini, Air Liquide...)"
              className="w-full rounded-lg border border-slate-700 bg-slate-950/90 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
            />
          </div>
          <div className="sm:col-span-4">
            <input
              type="text"
              value={domainInput}
              onChange={(e) => setDomainInput(e.target.value)}
              placeholder="Domaine pro optionnel (ex : thalesgroup.com)"
              className="w-full rounded-lg border border-slate-700 bg-slate-950/90 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
            />
          </div>
          <div className="sm:col-span-3">
            <button
              type="submit"
              disabled={busyDiscover || !companyInput.trim()}
              className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white shadow hover:bg-blue-500 disabled:opacity-50 cursor-pointer transition"
            >
              {busyDiscover ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <UserCheck className="h-3.5 w-3.5" />
              )}
              Rechercher des contacts
            </button>
          </div>
        </form>

        {/* Filter bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {["ALL", "VERIFIED", "LIKELY_PATTERN", "GENERIC_HR", "UNVERIFIED"].map((st) => {
              const active = statusFilter === st;
              const label =
                st === "ALL"
                  ? `Tous (${contacts.length})`
                  : VERIFICATION_META[st]?.label || st;
              return (
                <button
                  key={st}
                  type="button"
                  onClick={() => setStatusFilter(st)}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition cursor-pointer ${
                    active
                      ? "bg-blue-600 text-white"
                      : "border border-slate-700/80 bg-slate-800/70 text-slate-300 hover:bg-slate-800"
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>
          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filtrer par entreprise, nom, email..."
              className="w-full rounded-lg border border-slate-700/80 bg-slate-950/80 pl-8 pr-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-blue-500 focus:outline-none"
            />
          </div>
        </div>
      </div>

      {/* Contacts Table */}
      {filteredContacts.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-700/90 bg-slate-900/50 px-6 py-12 text-center">
          <Users className="mx-auto h-10 w-10 text-indigo-400/80" />
          <h3 className="mt-3 text-sm font-semibold text-slate-100">
            {contacts.length === 0
              ? "Aucun contact RH / Manager IT découvert pour le moment"
              : "Aucun contact ne correspond à ce filtre"}
          </h3>
          <p className="mx-auto mt-1.5 max-w-lg text-xs text-slate-400">
            Saisissez le nom d&apos;une entreprise en Île-de-France ci-dessus ou cliquez sur
            « Scanner 5 entreprises IDF » pour lancer Agent_ContactFinder (OSINT public + inférence
            du format d&apos;e-mail + vérification DNS MX).
          </p>
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-slate-800/90 bg-slate-900/60 shadow-lg">
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-800/90 text-left text-sm">
              <thead className="bg-slate-950/80 text-xs uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-4 py-3 font-semibold">Entreprise</th>
                  <th className="px-4 py-3 font-semibold">Nom &amp; Prénom</th>
                  <th className="px-4 py-3 font-semibold">Poste</th>
                  <th className="px-4 py-3 font-semibold">E-mail professionnel</th>
                  <th className="px-4 py-3 font-semibold">Vérification &amp; Confiance</th>
                  <th className="px-4 py-3 font-semibold">Source</th>
                  <th className="px-4 py-3 text-right font-semibold">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {filteredContacts.map((contact) => {
                  const meta = VERIFICATION_META[contact.verification_status] || {
                    label: contact.verification_status,
                    badgeClass: "bg-slate-800 text-slate-300 border border-slate-700",
                  };
                  const meetsThreshold = contact.confidence_score >= minEmailConfidence;
                  const isBusy = busySendContactId === contact.id;

                  return (
                    <tr
                      key={contact.id}
                      className="transition hover:bg-slate-800/40"
                    >
                      {/* Entreprise */}
                      <td className="px-4 py-3 align-top">
                        <div className="flex items-start gap-2">
                          <Building2 className="mt-0.5 h-4 w-4 shrink-0 text-blue-400" />
                          <div>
                            <p className="font-semibold text-slate-100">
                              {contact.company_name}
                            </p>
                            <p className="text-[11px] font-mono text-slate-400">
                              @{contact.domain}
                            </p>
                          </div>
                        </div>
                      </td>

                      {/* Nom & Prénom */}
                      <td className="px-4 py-3 align-top">
                        <p className="font-medium text-slate-100">{contact.full_name}</p>
                        <span className="mt-1 inline-block rounded border border-indigo-500/30 bg-indigo-500/10 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300">
                          {contact.department_target || "RH / Campus"}
                        </span>
                      </td>

                      {/* Poste */}
                      <td className="px-4 py-3 align-top max-w-[220px]">
                        <p className="text-xs text-slate-300 leading-snug">
                          {contact.role || "Recrutement Alternance"}
                        </p>
                      </td>

                      {/* E-mail pro */}
                      <td className="px-4 py-3 align-top whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5 rounded-md border border-slate-700/80 bg-slate-950/70 px-2 py-1 font-mono text-xs text-slate-100">
                          <Mail className="h-3.5 w-3.5 text-cyan-400 shrink-0" />
                          <span>{contact.email}</span>
                        </div>
                      </td>

                      {/* Verification & Confidence */}
                      <td className="px-4 py-3 align-top whitespace-nowrap">
                        <div className="flex flex-col items-start gap-1">
                          <span
                            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${meta.badgeClass}`}
                          >
                            {meetsThreshold ? (
                              <ShieldCheck className="h-3 w-3" />
                            ) : (
                              <ShieldAlert className="h-3 w-3" />
                            )}
                            {meta.label} · {contact.confidence_score}%
                          </span>
                          {!meetsThreshold && (
                            <span className="text-[10px] text-amber-300/90">
                              Sous seuil anti-rebond ({minEmailConfidence}%)
                            </span>
                          )}
                        </div>
                      </td>

                      {/* Source / LinkedIn */}
                      <td className="px-4 py-3 align-top whitespace-nowrap">
                        <div className="flex flex-col gap-1 text-xs">
                          {contact.linkedin_url && (
                            <a
                              href={contact.linkedin_url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 text-sky-400 hover:text-sky-300"
                            >
                              <ExternalLink className="h-3 w-3" />
                              LinkedIn
                            </a>
                          )}
                          {contact.source_url &&
                            contact.source_url !== contact.linkedin_url && (
                              <a
                                href={contact.source_url}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 text-slate-400 hover:text-slate-200"
                              >
                                <Globe className="h-3 w-3" />
                                Source publique
                              </a>
                            )}
                          {!contact.linkedin_url && !contact.source_url && (
                            <span className="text-slate-500 text-[11px]">DNS / Pattern</span>
                          )}
                        </div>
                      </td>

                      {/* Action */}
                      <td className="px-4 py-3 align-top text-right whitespace-nowrap">
                        {contact.used_for_application ? (
                          <span className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1.5 text-xs font-semibold text-emerald-300">
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            Candidature envoyée
                          </span>
                        ) : (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => onSendSpontaneous(contact.id)}
                            title={
                              meetsThreshold
                                ? `Générer CV PDF ESME + envoyer candidature spontanée personnalisée à ${contact.email}`
                                : `Confiance ${contact.confidence_score}% < ${minEmailConfidence}% : préparera un brouillon sécurisé sans envoi auto`
                            }
                            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition cursor-pointer disabled:opacity-50 ${
                              meetsThreshold
                                ? "bg-emerald-600 text-white hover:bg-emerald-500"
                                : "border border-amber-500/40 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25"
                            }`}
                          >
                            {isBusy ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Send className="h-3.5 w-3.5" />
                            )}
                            {isBusy
                              ? "Envoi..."
                              : meetsThreshold
                                ? "Envoyer candidature spontanée"
                                : "Préparer (anti-rebond)"}
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
