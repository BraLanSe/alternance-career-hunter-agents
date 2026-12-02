# Alternance Career Hunter Agents (Production Réelle)

> Plateforme multi-agents autonome 100 % locale (**Python 3.12 + LangGraph + FastAPI + Ollama + Playwright + Next.js 15**) pour automatiser la recherche en direct, les candidatures spontanées ciblées, l'optimisation ATS **sans hallucination** à partir de votre vrai CV et le suivi Gmail d'une **alternance d'ingénieur de 2 à 3 ans (rentrée septembre 2027)** en **Île-de-France (Zéro ESN)**.

---

## Principes Clés (100 % Production, Zéro Donnée Fictive)

1. **Base vide par défaut** : au premier démarrage, `applications.db` et le dashboard Next.js sont **totalement vides** (zéro offre mockée, zéro seeding factice). Le tableau ne se remplit qu'avec de vraies offres en direct ou de vraies candidatures spontanées.
2. **Source unique de vérité (`data/my_cv.pdf` ou `data/my_cv.docx`) + Anti-Hallucination (`fact_check_cv`)** :
   - `backend/app/services/cv_parser.py` extrait vos expériences, entreprises, diplômes, dates et technologies réels via `pypdf` / `python-docx`.
   - `Agent_Tailor` optimise votre CV pour les ATS (verbes d'action, mise en avant des mots-clés vérifiés communs avec l'annonce, réorganisation par pertinence) tout en passant obligatoirement par **`fact_check_cv`**, qui bloque toute technologie, certification, diplôme, date ou entreprise absente de votre CV source.
3. **Critères Métiers Stricts (Hard Constraints)** :
   - **Île-de-France uniquement** : départements **75, 77, 78, 91, 92, 93, 94, 95**. Rejet automatique de toute offre en province ou hors IDF.
   - **ZÉRO ESN** : liste noire évolutive (`data/esn_blacklist.json`) + détection de marqueurs de prestation (*« pour l'un de nos clients grands comptes »*, *« mission chez notre client »*) + classifieur IA local Ollama.
   - **5 domaines cibles** : Cybersécurité, Cloud & Infrastructure Réseau, Systèmes Embarqués, Data Engineering, Énergie / Smart Grids (exclusion du développement web front-end pur).
4. **Offres Live + Candidatures Spontanées (`Agent_Spontaneous`)** :
   - **`Agent_Scout`** interroge en direct les API publiques Greenhouse, Lever, SmartRecruiters et les pages Welcome to the Jungle (JSON-LD).
   - **`Agent_Spontaneous`** cible les grands groupes & clients finaux d'Île-de-France configurés dans `data/target_companies_idf.json` (EDF, RTE, Enedis, Air Liquide, Thales, Safran, Airbus, Dassault Systèmes, RATP, SNCF, ADP, Société Générale, BNP Paribas, Orange, Bouygues Telecom, LVMH, L'Oréal, Schneider Electric, Valeo, Stellantis, Michelin, TotalEnergies, Engie, Datadog, OVHcloud) sans offre ouverte déjà suivie.
5. **Authentification Locale Sécurisée (Zéro Mot de Passe dans le Code)** :
   - **Playwright persistant** : cliquez sur **« Connecter mes comptes (Google / LinkedIn / WTTJ) »** dans le dashboard (ou lancez `python scripts/login_session.py`). Vos cookies de session restent stockés localement dans `browser_profile/` (ignoré par Git).
   - **Gmail OAuth2** : `credentials.json` + `token.json` locaux uniquement (`gmail.readonly` + `gmail.compose`).

---

## Démarrage Rapide

### 1. Déposer votre vrai CV et copier la configuration locale (strictement gitignorés)

```bash
cp .env.example .env
# Copiez votre vrai CV dans :
#   data/my_cv.pdf   (ou data/my_cv.docx)
```

### 2. Lancer le Backend FastAPI + Multi-Agents

```bash
cd backend
python -m venv .venv
# Windows PowerShell : .\.venv\Scripts\Activate.ps1
# Linux / macOS      : source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
uvicorn app.main:app --reload --port 8000
```

### 3. Connecter vos sessions navigateur locales une seule fois (sans mot de passe dans le code)

```bash
python scripts/login_session.py
```
Une fenêtre Chromium s'ouvre sur Google, LinkedIn, Welcome to the Jungle et APEC. Connectez-vous manuellement puis fermez la fenêtre : la session est conservée dans `./browser_profile/` (exclu de `.gitignore`).

### 4. Lancer le Dashboard Next.js 15

```bash
cd frontend
npm install
npm run dev
```
Ouvrez **http://localhost:3000** : le tableau démarre vide et vous invite à lancer une chasse live (`Run Live Scout + Applier`) ou des candidatures spontanées (`Candidatures Spontanées IDF`).

---

## Configurer l'API Gmail OAuth2 en 5 minutes

> **Sécurité stricte :** `.gitignore` exclut `data/my_cv.*`, `browser_profile/`, `*.session`, `.env`, `credentials.json`, `token.json`, `*.db`, `data/master_profile.json` et `output/*.pdf`.

1. Ouvrez [Google Cloud Console](https://console.cloud.google.com/) et créez un projet (ex. `alternance-career-hunter`).
2. Activez **Gmail API** dans **APIs & Services → Library**.
3. Configurez **OAuth consent screen** (External) avec ces 3 scopes :
   - `https://www.googleapis.com/auth/gmail.readonly` (lecture des réponses recruteurs)
   - `https://www.googleapis.com/auth/gmail.compose` (création de brouillons avec CV PDF)
   - `https://www.googleapis.com/auth/gmail.send` (envoi autonome avec `AUTO_SEND_EMAILS=true`, plafond `MAX_DAILY_EMAILS=20` et garde-fou anti-doublon)
   Ajoutez votre adresse Gmail dans **Test users**.
4. Créez un identifiant **OAuth client ID → Desktop app**, téléchargez le JSON et enregistrez-le sous `credentials.json` à la racine du dépôt (ou exécutez `python scripts/setup_gmail_oauth.py`).
5. Si vous aviez déjà généré un ancien `token.json` avant l'ajout du scope `gmail.send`, supprimez `token.json` et relancez `python scripts/setup_gmail_oauth.py` pour ré-autoriser l'envoi.

---

## Exécuter les Tests Unitaires (Pytest)

```bash
cd backend
pytest -v
```

La suite valide :
- `tests/test_cv_factcheck_and_production.py` : démarrage tableau vide par défaut (0 offre mockée), parseur PDF/DOCX (`cv_parser`), contrôleur anti-hallucination (`fact_check_cv`) et `Agent_Spontaneous`.
- `tests/test_anti_esn.py` : blocage des ESN connues et des annonces de prestation.
- `tests/test_geo_filter.py` : validation stricte des 8 départements d'Île-de-France (75, 77, 78, 91, 92, 93, 94, 95).
- `tests/test_mail_classifier.py` : classification Gmail (`ACCUSE_RECEPTION`, `ENTRETIEN_POSITIF`, `REFUS`) et relance automatique à J+14 (`RELANCE_REQUISE`).
- `tests/test_workflow_and_api.py` : filtre de rôle, grille légale alternance, compliance Playwright, pipeline LangGraph et endpoints FastAPI.
