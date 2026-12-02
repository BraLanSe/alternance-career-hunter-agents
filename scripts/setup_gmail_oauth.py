#!/usr/bin/env python3
"""
Assistant automatique Gmail OAuth2 (zéro renommage manuel, zéro mot de passe dans le code).

- Ignore les anciens fichiers `client_secret*.json` déjà présents dans Téléchargements
  (évite l'erreur 401 `deleted_client` d'un vieux projet supprimé).
- Ouvre Google Cloud Console dans votre navigateur normal et attend le NOUVEAU fichier JSON
  que vous venez de télécharger.
- Copie automatiquement le nouveau fichier vers `credentials.json` et génère `token.json`.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
import webbrowser
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CREDENTIALS_PATH = PROJECT_ROOT / "credentials.json"
TOKEN_PATH = PROJECT_ROOT / "token.json"
DOWNLOADS_DIR = Path.home() / "Downloads"

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.send",
]


def _snapshot_downloads() -> dict[Path, float]:
    if not DOWNLOADS_DIR.exists():
        return {}
    return {p: p.stat().st_mtime for p in DOWNLOADS_DIR.glob("client_secret*.json")}


def ensure_credentials_json(force_fresh: bool = False) -> Path:
    if force_fresh:
        for old in (CREDENTIALS_PATH, TOKEN_PATH):
            if old.exists():
                old.unlink()
                print(f"[NETTOYAGE] Ancien fichier supprimé : {old.name}")

    if CREDENTIALS_PATH.exists():
        print(f"[OK] credentials.json présent : {CREDENTIALS_PATH}")
        return CREDENTIALS_PATH

    before = _snapshot_downloads()
    if before:
        print(
            f"[INFO] {len(before)} ancien(s) fichier(s) client_secret*.json ignoré(s) dans Téléchargements "
            "(pour éviter l'erreur 401 deleted_client)."
        )

    print("=" * 74)
    print("ASSISTANT GMAIL OAUTH2 — 4 CLICS DANS VOTRE NAVIGATEUR")
    print("=" * 74)
    print("1. Sélectionnez ou créez un projet Google Cloud :")
    print("   https://console.cloud.google.com/projectcreate")
    print("2. Activez l'API Gmail (bouton ACTIVER / ENABLE) :")
    print("   https://console.cloud.google.com/apis/library/gmail.googleapis.com")
    print("3. Écran de consentement OAuth -> Externe -> ajoutez votre Gmail dans 'Utilisateurs test' :")
    print("   https://console.cloud.google.com/apis/credentials/consent")
    print("4. Créez un NOUVEL ID client OAuth -> Type : 'Application de bureau' (Desktop app)")
    print("   -> Créer -> cliquez sur 'TÉLÉCHARGER LE FICHIER JSON' :")
    print("   https://console.cloud.google.com/apis/credentials/oauthclient")
    print("=" * 74)

    webbrowser.open("https://console.cloud.google.com/apis/library/gmail.googleapis.com")
    time.sleep(1)
    webbrowser.open("https://console.cloud.google.com/apis/credentials/oauthclient")

    print(f"\nEn attente d'un NOUVEAU fichier 'client_secret*.json' dans {DOWNLOADS_DIR}...")
    print("(Téléchargez le JSON du NOUVEL ID client OAuth ; Ctrl+C pour annuler)\n")

    while True:
        current = _snapshot_downloads()
        new_files = [
            p for p, mtime in current.items() if p not in before or mtime > before[p]
        ]
        if new_files:
            newest = max(new_files, key=lambda p: p.stat().st_mtime)
            time.sleep(0.5)
            shutil.copy2(newest, CREDENTIALS_PATH)
            print(f"[OK] Nouveau JSON détecté : {newest.name} -> copié vers {CREDENTIALS_PATH}")
            return CREDENTIALS_PATH
        time.sleep(1.5)


def authorize_gmail() -> None:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise SystemExit(
            "Dépendances Google manquantes. Lancez ce script avec le venv du backend :\n"
            "  .\\backend\\.venv\\Scripts\\python.exe scripts\\setup_gmail_oauth.py"
        ) from exc

    creds = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), GMAIL_SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            print("\nOuverture de votre navigateur pour autoriser l'accès Gmail (lecture + brouillons)...")
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), GMAIL_SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")

    service = build("gmail", "v1", credentials=creds)
    profile = service.users().getProfile(userId="me").execute()
    print("\n" + "=" * 74)
    print(f"[SUCCÈS] Gmail OAuth2 connecté pour : {profile.get('emailAddress')}")
    print(f"Jeton sauvegardé localement (gitignored) : {TOKEN_PATH}")
    print("Vous pouvez maintenant cliquer sur 'Sync Mail Tracker (Gmail)' dans le dashboard !")
    print("=" * 74)


def main() -> None:
    parser = argparse.ArgumentParser(description="Assistant Gmail OAuth2")
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Supprime credentials.json et token.json existants et attend un nouveau JSON.",
    )
    args = parser.parse_args()
    ensure_credentials_json(force_fresh=args.fresh)
    authorize_gmail()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nOpération annulée.")
        sys.exit(0)
