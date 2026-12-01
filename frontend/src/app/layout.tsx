import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Alternance Career Hunter — Multi-Agents IDF (Zéro ESN)",
  description:
    "Plateforme multi-agents autonome de recherche, ciblage, candidature et suivi d'alternance ingénieur 2027 en Île-de-France (Clients finaux uniquement).",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="fr" className="dark">
      <body className="min-h-screen antialiased selection:bg-blue-500/30 selection:text-blue-100">
        {children}
      </body>
    </html>
  );
}
