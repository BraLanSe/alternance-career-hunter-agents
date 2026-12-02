#!/usr/bin/env python3
"""
Interactive one-time login utility for Alternance Career Hunter Agents.

Opens a visible Chromium window backed by a persistent local profile (`./browser_profile/`,
strictly gitignored). Log in manually once to Google, LinkedIn, Welcome to the Jungle, and APEC,
then close the browser window. `Agent_Applier` will reuse those local session cookies automatically
without ever storing plaintext passwords in code or `.env`.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROFILE_DIR = Path(os.environ.get("BROWSER_PROFILE_DIR", PROJECT_ROOT / "browser_profile")).resolve()

LOGIN_URLS = [
    "https://www.welcometothejungle.com/fr/signin",
    "https://www.hellowork.com/fr-fr/candidat/connexion-inscription.html",
    "https://secure.indeed.com/auth",
    "https://www.linkedin.com/login",
    "https://www.apec.fr/",
]


def main() -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise SystemExit(
            "Playwright n'est pas installé dans cet environnement. "
            "Exécutez : pip install playwright && playwright install chromium"
        ) from exc

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 72)
    print("Alternance Career Hunter — Connexion sécurisée par cookies locaux")
    print(f"Profil persistant local (gitignored) : {PROFILE_DIR}")
    print("1. Connectez-vous sur WTTJ, HelloWork, Indeed, LinkedIn et APEC via email/mot de passe")
    print("   ou lien magique (Google bloque volontairement 'Connexion avec Google' dans Chromium automatisé).")
    print("   Pour Gmail, utilisez l'API officielle Gmail OAuth2 (credentials.json — voir README.md).")
    print("2. Fermez la fenêtre Chromium lorsque vous avez terminé.")
    print("   Aucun mot de passe n'est enregistré dans le code ni dans .env.")
    print("=" * 72)

    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            locale="fr-FR",
            viewport={"width": 1360, "height": 860},
        )
        first_page = context.pages[0] if context.pages else context.new_page()
        first_page.goto(LOGIN_URLS[0], wait_until="domcontentloaded")
        for url in LOGIN_URLS[1:]:
            tab = context.new_page()
            try:
                tab.goto(url, wait_until="domcontentloaded", timeout=15000)
            except Exception:
                pass

        # Wait until user closes all tabs / the browser window
        try:
            while len(context.pages) > 0:
                context.pages[0].wait_for_timeout(1000)
        except Exception:
            pass
        finally:
            try:
                context.close()
            except Exception:
                pass

    print("Session locale sauvegardée dans browser_profile/. Vous pouvez lancer Agent_Applier.")


if __name__ == "__main__":
    main()
