#!/usr/bin/env python3
"""
Assistant automatique Gmail OAuth2 (zéro renommage manuel, zéro mot de passe dans le code).

1. Vérifie si `credentials.json` existe déjà à la racine du projet (ou si un fichier
   `client_secret_*.json` vient d'être téléchargé dans votre dossier Téléchargements).
2. Sinon, ouvre directement les bonnes pages Google Cloud Console dans votre navigateur
   normal (Chrome/Edge) et surveille automatiquement votre dossier Téléchargements.
3. Dès que vous cliquez sur "Télécharger le fichier JSON" dans Google Cloud Console,
   le script le copie en `credentials.json`, lance l'autorisation OAuth2 officielle et
   crée `token.json` (strictement ignorés par Git).
"""

from __future__ import annotations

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
]


def find_latest_client_secret() -> Path | None:
    if not DOWNLOADS_DIR.exists():
        return None
    matches = sorted(
        DOWNLOADS_DIR.glob("client_secret*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return matches[0] if matches else None


def ensure_credentials_json() -> Path:
    if CREDENTIALS_PATH.exists():
        print(f"[OK] credentials.json déjà présent : {CREDENTIALS_PATH}")
        return CREDENTIALS_PATH

    existing_dl = find_latest_client_secret()
    if existing_dl is not None:
        shutil.copy2(existing_dl, CREDENTIALS_PATH)
        print(f"[OK] Fichier détecté dans Téléchargements ({existing_dl.name}) -> copié vers credentials.json !")
        return CREDENTIALS_PATH

    print("=" * 74)
    print("ASSISTANT GMAIL OAUTH2 — 4 CLICS DANS VOTRE NAVIGATEUR")
    print("=" * 74)
    print("1. Créez un projet Google Cloud (nom : alternance-career-hunter) puis sélectionnez-le :")
    print("   https://console.cloud.google.com/projectcreate")
    print("2. Activez l'API Gmail (cliquez sur 'ACTIVER' / 'ENABLE') :")
    print("   https://console.cloud.google.com/apis/library/gmail.googleapis.com")
    print("3. Écran de consentement OAuth -> Externe -> ajoutez votre Gmail en 'Utilisateur test' :")
    print("   https://console.cloud.google.com/apis/credentials/consent")
    print("4. Créez un ID client OAuth -> Type : 'Application de bureau' (Desktop app)")
    print("   puis cliquez sur 'TÉLÉCHARGER LE FICHIER JSON' :")
    print("   https://console.cloud.google.com/apis/credentials/oauthclient")
    print("=" * 74)

    webbrowser.open("https://console.cloud.google.com/apis/library/gmail.googleapis.com")
    time.sleep(1)
    webbrowser.open("https://console.cloud.google.com/apis/credentials/oauthclient")

    print(f"\nEn attente automatique d'un fichier 'client_secret*.json' dans {DOWNLOADS_DIR}...")
    print("(Appuyez sur Ctrl+C pour annuler)\n")

    while True:
        found = find_latest_client_secret()
        if found is not None:
            time.sleep(0.5)
            shutil.copy2(found, CREDENTIALS_PATH)
            print(f"[OK] Détecté automatiquement : {found.name} -> copié vers {CREDENTIALS_PATH}")
            return CREDENTIALS_PATH
        time.sleep(2)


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
    ensure_credentials_json()
    authorize_gmail()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nOpération annulée.")
        sys.exit(0)
