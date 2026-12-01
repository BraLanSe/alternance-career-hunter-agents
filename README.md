# Alternance Career Hunter Agents

> Plateforme multi-agents autonome orchestrée en local (**Python 3.12 + LangGraph + FastAPI + Ollama + Playwright + Next.js 15**) pour automatiser la recherche, le ciblage strict **Île-de-France / Zéro ESN**, la candidature et le suivi Gmail d'une **alternance d'ingénieur de 2 à 3 ans (rentrée septembre 2027)**.

---

## Critères Métiers Stricts (Hard Constraints)

1. **Localisation Île-de-France uniquement** : accepte exclusivement les départements **75 (Paris), 77 (Seine-et-Marne), 78 (Yvelines), 91 (Essonne), 92 (Hauts-de-Seine), 93 (Seine-Saint-Denis), 94 (Val-de-Marne), 95 (Val-d'Oise)**. Rejette toute offre en province ou 100 % hors IDF.
2. **ZÉRO ESN / Clients finaux uniquement** : cible exclusivement les grands groupes, ETI et clients finaux (Énergie, Défense/Aéro, Banque/Finance, Transport, Industrie, Tech Produit, Luxe, Télécoms). Combine :
   - Une **liste noire évolutive** (`data/esn_blacklist.json`, éditable depuis le dashboard) bloquant Capgemini, Alten, Sopra Steria, Atos, Accenture, Devoteam, CGI, Aubay, Wavestone, Akkodis, Astek, etc.
   - Un **détecteur de marqueurs de prestation** (*« pour l'un de nos clients grands comptes »*, *« mission chez notre client »*, *« en régie »*, etc.).
   - Un **classifieur IA local Ollama** (`llama3.2` / `mistral`) pour les entreprises inconnues.
3. **Exclusion de rôles & 5 domaines cibles** : rejette le développement web pur (front-end / intégrateur / WordPress) et classe les offres dans :
   - **Cybersécurité**
   - **Cloud & Infrastructure Réseau**
   - **Systèmes Embarqués**
   - **Data Engineering**
   - **Énergie / Smart Grids**

---

## Architecture Multi-Agents

```mermaid
flowchart LR
    Scout["1. Agent_Scout<br/>Collecte + Filtre IDF + Anti-ESN + Grille Salaire"] --> DB[(applications.db)]
    DB --> Tailor["2. Agent_Tailor<br/>CV PDF ReportLab + Lettre sur mesure"]
    Tailor --> Applier["3. Agent_Applier<br/>Playwright ATS + Mode ACTION_REQUIRED"]
    Applier --> DB
    Gmail["Gmail API OAuth2"] --> Mail["4. Agent_MailTracker<br/>Classifieur + Relance J+14"]
    Mail --> DB
    Mail -- "ENTRETIEN_POSITIF" --> Coach["5. Agent_Coach<br/>Fiche Entretien + 10 Q&R Techniques"]
    Coach --> DB
    DB <--> API["FastAPI + APScheduler"]
    API <--> UI["Dashboard Next.js 15 + Tailwind"]
    Ollama["Ollama Local (llama3.2 / mistral)"] -.-> Scout
    Ollama -.-> Tailor
    Ollama -.-> Mail
    Ollama -.-> Coach
```

### Les 5 Agents Spécialisés

| Agent | Rôle | Technologie |
|---|---|---|
| **`Agent_Scout`** | Interroge les portails (WTTJ, APEC, HelloWork, Greenhouse, SmartRecruiters, Workday), estime la rémunération (grille légale alternance + convention collective si absente) et applique les 3 filtres éliminatoires. | `httpx`, `IDFGeoFilter`, `AntiESNFilter`, `RoleFilter` |
| **`Agent_Tailor`** | Lit `data/master_profile.json` et génère pour chaque offre un **CV PDF A4 ciblé** (`output/CV_*.pdf`) et un message de motivation concis aligné sur les mots-clés de l'offre. | `ReportLab`, `Ollama` (fallback local) |
| **`Agent_Applier`** | Pré-remplit les ATS standards (Greenhouse, Lever, SmartRecruiters, Workday, WTTJ) via **Playwright**. **Mode Sécurité & Conformité** : si un portail demande une création de compte avec mot de passe, une 2FA ou un CAPTCHA, il passe en `ACTION_REQUIRED`, n'essaie jamais de contourner la sécurité, et laisse la validation finale en 1 clic à l'utilisateur. | `Playwright` (`headless=False` en validation humaine) |
| **`Agent_MailTracker`** | Surveille Gmail via OAuth2, classe chaque email (`ACCUSE_RECEPTION`, `ENTRETIEN_POSITIF`, `REFUS`, `RELANCE_REQUISE`), déclenche une alerte prioritaire sur entretien et crée automatiquement un **brouillon Gmail de relance après 14 jours** sans réponse. | `Google Gmail API`, `EmailResponseClassifier` |
| **`Agent_Coach`** | Déclenché automatiquement dès qu'une candidature passe en `ENTRETIEN_POSITIF` : génère la fiche de préparation complète (présentation du client final, enjeux techniques, pitch 30s, **10 questions techniques avec réponses attendues** et 5 questions pertinentes pour le recruteur). | `LangGraph`, `Ollama` (fallback expert métier) |

---

## Démarrage Rapide

### Option A — Lancer en local (Développement / Démo immédiate)

1. **Préparer votre configuration personnelle (jamais commitée)** :
   ```bash
   cp .env.example .env
   cp data/master_profile.example.json data/master_profile.json
   # Modifiez data/master_profile.json avec vos vraies coordonnées et expériences
   ```

2. **Démarrer le Backend FastAPI + Multi-Agents** :
   ```bash
   cd backend
   python -m venv .venv
   # Windows PowerShell : .\.venv\Scripts\Activate.ps1
   # Linux / macOS      : source .venv/bin/activate
   pip install -r requirements.txt
   playwright install chromium
   uvicorn app.main:app --reload --port 8000
   ```
   > En `APP_MODE=demo` (par défaut), un premier cycle complet (`Scout -> Tailor -> Applier -> MailTracker -> Coach`) est exécuté automatiquement au premier démarrage si `applications.db` est vide, afin que le dashboard soit immédiatement exploitable.

3. **Démarrer le Dashboard Next.js 15** :
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   Ouvrez **http://localhost:3000** dans votre navigateur.

### Option B — Lancer toute la stack avec Docker Compose (Backend + Frontend + Ollama)

```bash
cp .env.example .env
cp data/master_profile.example.json data/master_profile.json
docker compose up --build -d

# Télécharger le modèle local Ollama dans le conteneur (une seule fois)
docker exec -it ach-ollama ollama pull llama3.2
```

- Dashboard Web : **http://localhost:3000**
- API FastAPI (Swagger) : **http://localhost:8000/docs**
- Ollama API : **http://localhost:11434**

---

## Configurer l'API Gmail OAuth2 en 5 minutes

> **Sécurité stricte :** `credentials.json`, `token.json`, `.env`, `*.db`, `data/master_profile.json` et `output/*.pdf` sont **exclus dans `.gitignore`** et ne doivent **jamais** être poussés sur GitHub.

1. Rendez-vous sur [Google Cloud Console](https://console.cloud.google.com/) et créez un nouveau projet (ex. `alternance-career-hunter`).
2. Dans **APIs & Services → Library**, recherchez **Gmail API** et cliquez sur **Enable**.
3. Dans **APIs & Services → OAuth consent screen** :
   - Choisissez **External**, renseignez un nom d'application et votre adresse email.
   - Dans **Scopes**, ajoutez uniquement les 2 permissions minimales :
     - `https://www.googleapis.com/auth/gmail.readonly` (lecture des réponses recruteurs)
     - `https://www.googleapis.com/auth/gmail.compose` (création des brouillons de relance J+14, sans envoi automatique)
   - Dans **Test users**, ajoutez votre propre adresse Gmail.
4. Dans **APIs & Services → Credentials → Create Credentials → OAuth client ID** :
   - Type d'application : **Desktop app**.
   - Téléchargez le fichier JSON généré et renommez-le `credentials.json` à la racine du dépôt (voir `credentials.example.json` pour le format attendu).
5. Passez `APP_MODE=live` dans `.env`, puis cliquez sur **Sync Mail Tracker** dans le dashboard : une fenêtre d'autorisation Google s'ouvrira une seule fois et enregistrera votre jeton local dans `token.json` (gitignored).

---

## Exécuter les Tests Unitaires (Pytest)

```bash
cd backend
pytest -v
```

La suite valide automatiquement :
- `tests/test_anti_esn.py` : rejet des ESN connues (Capgemini, Alten, Sopra Steria, Devoteam, etc.), détection des annonces de prestation (*« pour l'un de nos clients grands comptes »*, *« mission chez notre client »*), acceptation des clients finaux (RTE, EDF, Thales, Datadog, Safran, BNP Paribas...).
- `tests/test_geo_filter.py` : validation stricte des 8 départements Île-de-France (`75, 77, 78, 91, 92, 93, 94, 95`) et rejet de la province (Lyon 69, Toulouse 31, Nantes 44, Lille 59, Bordeaux 33...) ou du full-remote hors IDF.
- `tests/test_mail_classifier.py` : classification exacte entre `ACCUSE_RECEPTION`, `ENTRETIEN_POSITIF`, `REFUS` et détection de `RELANCE_REQUISE` après 14 jours.
- `tests/test_workflow_and_api.py` : exclusion des postes front-end/web pur, estimation grille légale alternance, génération CV PDF ReportLab, pipeline LangGraph complet et endpoints FastAPI.

---

## Structure du Projet

```text
alternance-career-hunter-agents/
├── .env.example
├── .gitignore
├── credentials.example.json
├── docker-compose.yml
├── README.md
├── data/
│   ├── esn_blacklist.json
│   └── master_profile.example.json
├── output/
│   └── .gitkeep
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── app/
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── llm.py
│   │   ├── main.py
│   │   ├── scheduler.py
│   │   ├── filters/
│   │   │   ├── anti_esn.py
│   │   │   ├── geo_filter.py
│   │   │   └── role_filter.py
│   │   └── agents/
│   │       ├── state.py
│   │       ├── scout.py
│   │       ├── tailor.py
│   │       ├── applier.py
│   │       ├── mail_tracker.py
│   │       ├── coach.py
│   │       └── graph.py
│   └── tests/
│       ├── test_anti_esn.py
│       ├── test_geo_filter.py
│       ├── test_mail_classifier.py
│       └── test_workflow_and_api.py
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── next.config.ts
    └── src/
        ├── app/
        ├── components/
        └── lib/
```
