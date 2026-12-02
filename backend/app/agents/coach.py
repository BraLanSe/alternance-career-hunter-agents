"""Agent_Coach: Generates a complete interview preparation brief whenever a candidate reaches ENTRETIEN_POSITIF."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings, get_settings, load_esme_school_info, load_master_profile
from app.database import Application, log_agent_event
from app.llm import LocalLLMClient

DOMAIN_TECHNICAL_QA: dict[str, list[dict[str, str]]] = {
    "Cybersécurité": [
        {
            "question": "Comment priorisez-vous et qualifiez-vous une alerte critique dans un SIEM (ex. élévation de privilèges Active Directory) ?",
            "expected_answer": "Vérifier l'authenticité (vrai vs faux positif) via corrélation de logs (Event ID 4624/4672/4728), identifier le compte/machine source, évaluer le périmètre d'impact, isoler l'hôte si compromission avérée et documenter dans l'ITSM/SOAR.",
        },
        {
            "question": "Quelle différence faites-vous entre défense en profondeur, moindre privilège et Zero Trust ?",
            "expected_answer": "La défense en profondeur empile plusieurs barrières indépendantes ; le moindre privilège restreint les droits au strict nécessaire (IAM/AD) ; Zero Trust impose une vérification continue de l'identité, du poste et du contexte réseau à chaque accès.",
        },
        {
            "question": "Comment durcir un serveur Linux exposé en entreprise selon les recommandations ANSSI ?",
            "expected_answer": "Désactiver SSH root et l'auth par mot de passe (clés Ed25519), pare-feu nftables/UFW restrictif, mises à jour automatiques de sécurité, séparation des partitions, journalisation centralisée (syslog/auditd) et principes AppArmor/SELinux.",
        },
        {
            "question": "Quelles sont les vulnérabilités majeures du Top 10 OWASP et comment les prévenir dans une API Java/Spring Boot ?",
            "expected_answer": "Broken Access Control, Injection SQL, Cryptographic Failures, SSRF. Prévention : requêtes paramétrées JPA/PostgreSQL, contrôle d'accès par rôle (Spring Security/JWT), validation stricte des entrées et gestion sécurisée des secrets.",
        },
        {
            "question": "Comment sécurisez-vous un environnement industriel (OT / SCADA / OIV) face au réseau IT ?",
            "expected_answer": "Segmentation réseau stricte (DMZ industrielle, modèle Purdue, VLAN dédiés, diodes de données si critique), durcissement des postes d'administration, gestion des supports amovibles et supervision passive des protocoles industriels.",
        },
        {
            "question": "Qu'apporte l'automatisation PowerShell / Python dans un contexte SOC ou MCO site critique ?",
            "expected_answer": "Réduction du MTTR via collecte automatisée d'artefacts (processus, connexions réseau, tâches planifiées), enrichissement d'IOC, contrôle continu de conformité AD et reproductibilité sans erreur humaine.",
        },
        {
            "question": "Expliquez le fonctionnement d'un tunnel VPN WireGuard / IPsec et d'une PKI interne.",
            "expected_answer": "Chiffrement authentifié de bout en bout (échange de clés asymétriques puis chiffrement symétrique rapide). La PKI délivre, renouvelle et révoque (CRL/OCSP) les certificats X.509 garantissant l'identité des machines et services.",
        },
        {
            "question": "Comment détecter un mouvement latéral dans un réseau Windows / Active Directory ?",
            "expected_answer": "Surveiller les connexions RDP/WinRM/SMB inhabituelles, les attaques Pass-the-Hash/Kerberoasting (Event ID 4769/4624 type 3), les accès anormaux aux comptes de service et déployer le modèle de tiering AD.",
        },
        {
            "question": "Comment sécurisez-vous des conteneurs Docker en production ?",
            "expected_answer": "Images minimales signées et scannées (Trivy), exécution non-root, système de fichiers en lecture seule, suppression des capabilities Linux inutiles (`--cap-drop=ALL`), gestion des secrets hors image et isolation réseau.",
        },
        {
            "question": "Quelle a été votre expérience la plus formatrice en gestion d'incident sur site critique ?",
            "expected_answer": "Appuyez-vous sur votre expérience IT N1/On-Field (méthode STAR) : diagnostic rapide sous contrainte SLA, communication claire avec les équipes terrain et SOC, contournement sécurisé puis rédaction d'une fiche post-mortem.",
        },
    ],
    "Cloud & Infrastructure Réseau": [
        {
            "question": "Expliquez précisément ce qui se passe au niveau réseau lorsqu'une requête HTTPS atteint un service hébergé sur Kubernetes.",
            "expected_answer": "Résolution DNS -> routage TCP/IP (SYN/SYN-ACK/ACK) -> handshake TLS -> LoadBalancer/Ingress Controller -> Service ClusterIP (kube-proxy/eBPF) -> Pod cible sur son conteneur.",
        },
        {
            "question": "Quelle différence entre VM, conteneur Docker et Pod Kubernetes ?",
            "expected_answer": "La VM virtualise le matériel avec un noyau complet ; le conteneur partage le noyau Linux via namespaces et cgroups ; un Pod Kubernetes regroupe un ou plusieurs conteneurs partageant réseau (IP) et volumes.",
        },
        {
            "question": "Comment concevez-vous une architecture haute disponibilité (HA) et résiliente ?",
            "expected_answer": "Élimination des SPOF, déploiement multi-AZ, load balancing avec health checks, réplication base de données (PostgreSQL primary/standby), sauvegardes testées (RPO/RTO définis) et déploiements progressifs (rolling/canary).",
        },
        {
            "question": "Pourquoi utiliser l'Infrastructure as Code (Terraform / Ansible) plutôt que la configuration manuelle ?",
            "expected_answer": "Idempotence, reproductibilité entre dev/staging/prod, versioning Git avec revue de code, auditabilité des changements et prévention du configuration drift.",
        },
        {
            "question": "Comment diagnostiquez-vous une perte de connectivité ou une latence anormale sur un serveur Linux ?",
            "expected_answer": "Approche couche par couche : `ip a`/`ip r`, `ping`, `traceroute`/`mtr`, `dig`, `ss -tulpn`, `tcpdump`, vérification pare-feu (`nft`/`iptables`), puis ressources locales (`top`, `iostat`, `dmesg`, `journalctl`).",
        },
        {
            "question": "Quel est le rôle des VLAN, du routage inter-VLAN et du protocole BGP dans un réseau d'entreprise ?",
            "expected_answer": "Les VLAN segmentent les domaines de broadcast au niveau L2 pour isoler les flux ; le routage L3/pare-feu filtre les échanges inter-VLAN ; BGP gère le routage dynamique entre systèmes autonomes et redondance opérateurs.",
        },
        {
            "question": "Comment mettre en place l'observabilité complète d'une plateforme (logs, métriques, traces) ?",
            "expected_answer": "Métriques Prometheus + tableaux de bord Grafana (SLI/SLO, Golden Signals : latence, trafic, erreurs, saturation), logs structurés centralisés (Loki/ELK) et alerting pertinent évitant l'alert fatigue.",
        },
        {
            "question": "Comment optimiser un Dockerfile pour la sécurité et la taille de l'image ?",
            "expected_answer": "Build multi-stage, image de base slim/distroless, ordre des couches favorisant le cache, `.dockerignore`, utilisateur non-root et scan CVE automatisé dans la CI/CD.",
        },
        {
            "question": "Comment utilisez-vous Python / Bash / PowerShell pour automatiser l'exploitation quotidienne ?",
            "expected_answer": "Scripts idempotents de provisioning, vérifications d'état de santé, rotation/nettoyage sécurisé, rapports d'inventaire Active Directory/Linux et intégration aux pipelines GitLab CI / GitHub Actions.",
        },
        {
            "question": "En quoi votre expérience de support On-Field sur site critique vous aide-t-elle en ingénierie Cloud/SRE ?",
            "expected_answer": "Compréhension concrète des contraintes terrain, sang-froid en gestion d'incident P1, respect des SLA, culture de la documentation runbook et pont efficace entre exploitation et ingénierie.",
        },
    ],
    "Data Engineering": [
        {
            "question": "Quelle est la différence entre ETL et ELT, et quand choisir l'un ou l'autre ?",
            "expected_answer": "ETL transforme avant chargement (utile pour données sensibles/on-prem ou schémas stricts) ; ELT charge en brut dans un lakehouse/warehouse (Snowflake/BigQuery/Databricks) puis transforme en SQL/dbt pour profiter de la puissance élastique.",
        },
        {
            "question": "Comment garantissez-vous l'idempotence et la fiabilité d'un pipeline de données quotidien ?",
            "expected_answer": "Partitionnement par date logique, opérations atomiques (upsert/overwrite par partition), retries contrôlés sous Airflow, tests de qualité de données (schéma, unicité, nullité, fraîcheur) et alerting.",
        },
        {
            "question": "Comment optimisez-vous une requête SQL lente sur PostgreSQL ?",
            "expected_answer": "Analyser le plan d'exécution (`EXPLAIN ANALYZE`), créer les index B-Tree/GIN adaptés, éviter `SELECT *` et les fonctions non-sargables dans `WHERE`, partitionner les grandes tables et surveiller `VACUUM`/statistiques.",
        },
        {
            "question": "Expliquez le principe de fonctionnement d'Apache Spark et les causes fréquentes de lenteur.",
            "expected_answer": "Traitement distribué en mémoire via DAG (transformations lazy, actions). Goulots fréquents : data skew (partitions déséquilibrées), shuffles excessifs, trop de petits fichiers (Parquet) et mauvaise taille de broadcast join.",
        },
        {
            "question": "Pourquoi privilégier le format Parquet par rapport au CSV ou JSON dans un Data Lake ?",
            "expected_answer": "Stockage colonnaire avec forte compression, préservation stricte du schéma typé, predicate pushdown et lecture sélective des colonnes — drastiquement plus rapide et économique en I/O.",
        },
        {
            "question": "Comment concevez-vous un modèle en étoile (Star Schema) pour l'analytique ?",
            "expected_answer": "Tables de faits contenant les mesures quantitatives et clés étrangères, entourées de tables de dimensions descriptives dénormalisées (temps, client, produit) facilitant des agrégations rapides et lisibles.",
        },
        {
            "question": "Quelle place pour Docker et CI/CD dans un projet Data Engineering ?",
            "expected_answer": "Environnements reproductibles pour jobs Python/Spark/Airflow, tests unitaires automatisés sur les transformations (pytest), linting SQL/Python et déploiement fiable sans écart dev/prod.",
        },
        {
            "question": "Comment gérez-vous les données personnelles (RGPD) et la gouvernance dans une plateforme Data bancaire ou industrielle ?",
            "expected_answer": "Classification des données, pseudonymisation/anonymisation dès l'ingestion, contrôle d'accès fin (RBAC), chiffrement au repos/en transit, traçabilité (data lineage) et durées de rétention automatisées.",
        },
        {
            "question": "Batch vs Streaming (Kafka) : quels critères guident le choix d'architecture ?",
            "expected_answer": "Latence métier requise (temps réel fraude/télémétrie vs reporting J+1), complexité opérationnelle, gestion des événements hors ordre et coûts d'infrastructure.",
        },
        {
            "question": "Comment votre stage backend Java/Spring Boot/PostgreSQL renforce-t-il votre profil Data Engineer ?",
            "expected_answer": "Maîtrise des APIs sources, modélisation relationnelle rigoureuse, performances SQL, bonnes pratiques génie logiciel (tests, Git, Docker) indispensables pour industrialiser des pipelines data.",
        },
    ],
    "Systèmes Embarqués": [
        {
            "question": "Quelles sont les différences clés entre un OS temps réel (RTOS) et un Linux Embarqué (Yocto/Buildroot) ?",
            "expected_answer": "Un RTOS (FreeRTOS/VxWorks) garantit un déterminisme strict (latence d'interruption prédictible, faible empreinte RAM/Flash) ; Linux Embarqué offre une pile réseau/sécurité/drivers riche avec temps réel souple ou PREEMPT_RT.",
        },
        {
            "question": "Comment gérez-vous la mémoire et la robustesse en C/C++ sur cible embarquée contrainte ?",
            "expected_answer": "Éviter l'allocation dynamique non bornée (`malloc`) en boucle critique, pré-allouer statiquement, analyser les débordements de pile, utiliser l'analyse statique (MISRA-C, clang-tidy) et le watchdog matériel.",
        },
        {
            "question": "Expliquez le principe des interruptions matérielles (ISR) et les bonnes pratiques associées.",
            "expected_answer": "Une ISR doit être ultra-courte, non bloquante et réentrante : acquitter l'interruption, pousser l'événement dans une file/sémaphore et déléguer le traitement lourd à une tâche dédiée.",
        },
        {
            "question": "Comparez les protocoles embarqués/industriels courants : UART, SPI, I2C, CAN, Modbus TCP et MQTT.",
            "expected_answer": "UART/SPI/I2C sont des bus carte-à-carte (vitesse/fils/adressage) ; CAN est robuste et déterministe pour l'automobile/avionique ; Modbus TCP et MQTT servent la télémétrie industrielle et passerelles IoT.",
        },
        {
            "question": "Comment mettre en place une chaîne CI/CD avec cross-compilation pour une cible ARM sous Docker ?",
            "expected_answer": "Conteneur Docker embarquant la toolchain cross-compile (GCC ARM / SDK Yocto), compilation reproductible à chaque commit, tests unitaires sur hôte (mocks HAL) et tests HIL (Hardware-in-the-Loop).",
        },
        {
            "question": "Comment sécuriser un équipement embarqué ou une passerelle IoT (Secure Boot, OTA) ?",
            "expected_answer": "Chaîne de confiance matérielle (Secure Boot vérifiant les signatures cryptographiques), partitions A/B pour rollback sécurisé des mises à jour OTA, chiffrement TLS mutuel et désactivation des ports JTAG/debug en prod.",
        },
        {
            "question": "Qu'est-ce qu'une inversion de priorité sur un RTOS et comment la résoudre ?",
            "expected_answer": "Une tâche haute priorité attend un mutex détenu par une tâche basse priorité préemptée par une moyenne. Résolution : héritage de priorité (Priority Inheritance) ou plafond de priorité.",
        },
        {
            "question": "Comment déboguez-vous un blocage ou un crash sur un système Linux embarqué distant ?",
            "expected_answer": "Console série/JTAG, analyse des logs noyau (`dmesg`), core dumps avec `gdb-multiarch`, profiling CPU/mémoire et mécanisme de watchdog avec journalisation persistante.",
        },
        {
            "question": "Comment assurer la fiabilité de la collecte télémétrique lorsque la connexion réseau tombe ?",
            "expected_answer": "Mise en tampon locale persistante (SQLite/ring buffer sur Flash avec protection usure), horodatage NTP/RTC fiable, reprise automatique avec QoS MQTT (QoS 1/2) et déduplication côté serveur.",
        },
        {
            "question": "Pourquoi rejoindre un grand groupe industriel client final en alternance ingénieur embarqué ?",
            "expected_answer": "Travailler sur le cycle de vie complet de produits critiques réels (conception, intégration, qualification, maintien en condition opérationnelle) avec une exigence qualité et sécurité de haut niveau.",
        },
    ],
    "Énergie / Smart Grids": [
        {
            "question": "Qu'est-ce qu'un Smart Grid et quels sont les défis techniques liés à l'intégration des énergies renouvelables ?",
            "expected_answer": "Un réseau électrique instrumenté et piloté numériquement en temps réel. Les EnR (solaire/éolien) sont intermittentes et décentralisées : il faut équilibrer offre/demande à 50 Hz, prévoir la production et gérer les flux bidirectionnels.",
        },
        {
            "question": "Quel est le rôle d'un système SCADA / téléconduite dans un réseau électrique ?",
            "expected_answer": "Superviser en temps réel l'état des postes sources/transformateurs (télémesures, télésignalisations), détecter les défauts et exécuter des télécommandes sécurisées pour garantir la continuité d'alimentation.",
        },
        {
            "question": "Quelles sont les exigences cybersécurité spécifiques d'un Opérateur d'Importance Vitale (OIV) dans l'énergie ?",
            "expected_answer": "Conformité LPM/NIS2 et normes IEC 62443 : cloisonnement strict IT/OT, disponibilité prioritaire (CIA -> AIC en OT), homologation des systèmes critiques, détection d'anomalies et plans de continuité d'activité.",
        },
        {
            "question": "Comment collecter, stocker et analyser des séries temporelles haute fréquence issues de capteurs réseau ?",
            "expected_answer": "Ingestion via MQTT/Kafka ou protocoles industriels (IEC 61850 / Modbus), stockage en base time-series (TimescaleDB/PostgreSQL, InfluxDB), agrégations fenêtrées et tableaux de bord Grafana avec détection de dérives.",
        },
        {
            "question": "Comment garantissez-vous la haute disponibilité des outils informatiques de conduite réseau ?",
            "expected_answer": "Architectures redondées actif/actif ou actif/passif sur sites distants, réseaux télécoms secourus, supervision proactive, tests réguliers de bascule (PRA/PCA) et MCO rigoureux.",
        },
        {
            "question": "Quels protocoles de communication retrouve-t-on entre postes électriques, compteurs et systèmes centraux ?",
            "expected_answer": "IEC 61850 (automatisation des postes), IEC 60870-5-104, Modbus TCP, CPL/radio pour compteurs communicants, et MQTT/HTTPS sur les couches IoT/Edge modernes.",
        },
        {
            "question": "Comment Python et Docker peuvent-ils accélérer l'ingénierie des données énergétiques ?",
            "expected_answer": "Pipelines Python reproductibles (Pandas, FastAPI, ML léger) conteneurisés sous Docker pour simuler des charges réseau, détecter des anomalies de consommation et automatiser les contrôles qualité.",
        },
        {
            "question": "Comment concilier innovation IA/Data et contraintes réglementaires sur les données de consommation ?",
            "expected_answer": "Agrégation/anonymisation par maille géographique, minimisation des données, hébergement souverain sécurisé, auditabilité des modèles et respect des directives CNIL/CRE.",
        },
        {
            "question": "En quoi votre expérience de support On-Field sur site critique résonne-t-elle avec le secteur de l'énergie ?",
            "expected_answer": "Habitude des environnements critiques à forte exigence sécurité/disponibilité, sens des responsabilités face aux incidents impactant la production et aisance à collaborer avec des équipes terrain et ingénierie.",
        },
        {
            "question": "Comment vous projetez-vous sur une alternance de 2 à 3 ans à partir de septembre 2027 chez nous ?",
            "expected_answer": "Montée en compétence progressive : appropriation des architectures critiques en année 1, autonomie sur des lots techniques/sécurité/data en année 2, puis pilotage d'un projet ingénieur complet en année 3.",
        },
    ],
}


class AgentCoach:
    """Builds a comprehensive, tailored interview preparation sheet for ENTRETIEN_POSITIF applications."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LocalLLMClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or LocalLLMClient(self.settings)

    def generate_prep(self, db: Session, application: Application) -> dict[str, Any]:
        profile = load_master_profile(self.settings)
        prep = self._try_generate_with_ollama(application, profile)
        if prep is None:
            prep = self._build_deterministic_prep(application, profile)

        application.interview_prep_json = json.dumps(prep, ensure_ascii=False)
        db.commit()
        db.refresh(application)

        log_agent_event(
            db,
            "Agent_Coach",
            f"Fiche de préparation entretien générée pour {application.company} ({application.domain}) : 10 Q&R techniques + questions recruteur.",
            level="SUCCESS",
        )
        return prep

    def _try_generate_with_ollama(
        self, application: Application, profile: dict[str, Any]
    ) -> dict[str, Any] | None:
        if not self.llm.is_available():
            return None
        prompt = (
            "Tu es un coach entretien ingénieur senior. Génère une fiche de préparation complète en JSON strict "
            "avec exactement les clés : company_overview (str), role_technical_stakes (list[str] de 4 points), "
            "pitch_30s (str), technical_questions (list de 10 objets {\"question\": str, \"expected_answer\": str}), "
            "recruiter_questions (list[str] de 5 questions pertinentes).\n\n"
            f"Client final : {application.company} (secteur {application.sector})\n"
            f"Poste : {application.title} ({application.domain}, {application.city} {application.department_code})\n"
            f"Description : {application.description}\n"
            f"Profil candidat : {profile.get('summary', '')}"
        )
        data = self.llm.generate_json(prompt=prompt, temperature=0.25)
        if not data:
            return None
        tqs = data.get("technical_questions")
        if isinstance(tqs, list) and len(tqs) >= 8:
            data.setdefault("generated_by", f"Ollama ({self.llm.model})")
            return data
        return None

    def _build_deterministic_prep(
        self, application: Application, profile: dict[str, Any]
    ) -> dict[str, Any]:
        domain_qa = DOMAIN_TECHNICAL_QA.get(
            application.domain, DOMAIN_TECHNICAL_QA["Cloud & Infrastructure Réseau"]
        )
        esme = load_esme_school_info(self.settings)
        cal = esme.get("calendar_3_years", {})
        a1 = cal.get("A1", {})
        a2 = cal.get("A2", {})
        a3 = cal.get("A3", {})

        candidate_name = profile.get("identity", {}).get("full_name", "le candidat")
        verified_summary = (profile.get("summary") or "").strip()
        verified_techs = profile.get("verified_entities", {}).get("technologies", [])
        tech_clause = (
            f" ({', '.join(verified_techs[:6])})"
            if verified_techs
            else ""
        )

        esme_rhythm_summary = (
            f"{esme.get('school_name', 'ESME')} ({esme.get('accreditation', 'CTI')}) : "
            f"A1 = {a1.get('semester_1', {}).get('company_weeks', 11)} sem. S1 + "
            f"{a1.get('semester_2', {}).get('company_weeks', 9)} sem. S2 + "
            f"{a1.get('semester_2', {}).get('international_company_weeks', 12)} sem. à l'international ; "
            f"A2 = {a2.get('semester_3', {}).get('company_weeks', 17)} sem. S3 + "
            f"{a2.get('semester_4', {}).get('company_weeks', 18)} sem. S4 (études & projets) ; "
            f"A3 = {a3.get('semester_5', {}).get('company_weeks', 16)} sem. S5 + "
            f"{a3.get('semester_6', {}).get('company_weeks', 22)} sem. S6 (gestion de projet). "
            f"{esme.get('funding', 'Financement OPCO')}."
        )

        return {
            "generated_by": "Agent_Coach (Moteur Expert Métier — Ancré sur le CV réel & ESME)",
            "esme_rhythm_summary": esme_rhythm_summary,
            "company_overview": (
                f"{application.company} ({application.company_badge}) évolue dans le secteur « {application.sector} », "
                f"en Île-de-France ({application.city}, {application.department_code} — {application.department_name}). "
                f"L'enjeu de l'entretien est de montrer votre capacité à monter en autonomie sur 3 ans grâce au rythme progressif de l'ESME."
            ),
            "role_technical_stakes": [
                f"Maîtrise opérationnelle des enjeux {application.domain} : {application.title}.",
                "Fiabilité, sécurité et maintenabilité sur des environnements critiques en production (MCO/MCS).",
                "Automatisation et diagnostic rigoureux sur systèmes réels.",
                f"Montée en responsabilité progressive sur 3 ans (ESME 2027–2030) : {esme.get('recruiter_value_proposition', '')}",
            ],
            "pitch_30s": (
                f"Bonjour, je suis {candidate_name}. Diplômé d'un BUT Informatique, j'intègre le cycle ingénieur "
                f"en apprentissage de l'{esme.get('short_name', 'ESME')} à la rentrée de septembre 2027 pour 3 ans "
                f"(spécialisation {esme.get('specialization', 'SI, Cloud, Data, Cybersécurité et Réseau')}). "
                f"{verified_summary} Je souhaite m'investir sur le long terme chez {application.company} en {application.domain}{tech_clause}."
            ).strip(),
            "technical_questions": domain_qa[:10],
            "recruiter_questions": [
                f"Quels seront les grands chantiers techniques prioritaires de l'équipe {application.domain} sur la période 2027-2030 ?",
                "Comment s'organise la montée en autonomie d'un apprenti ingénieur ESME entre la 1re année opérationnelle et la 3e année (gestion de projet) ?",
                "Quels outils de supervision, d'automatisation et de sécurité l'équipe utilise-t-elle au quotidien ?",
                "Avez-vous des filiales ou équipes partenaires à l'étranger pouvant accueillir le séjour entreprise de 12 semaines prévu en fin de 1re année ESME ?",
                "Quelles sont les perspectives d'embauche en CDI à l'issue des 3 ans d'apprentissage chez " + application.company + " ?",
            ],
        }
