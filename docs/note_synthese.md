# Note de synthèse — Radar d'opportunités FEC 2024

**Numeris Groupe · Étude de cas Data Science / Data Analyse**

---

## 1. Démarche

Le pipeline suit les quatre étapes de l'étude de cas :

1. **Ingestion** — CSV → Parquet (`kpi_engine.ingest_to_parquet`). Sur ce jeu de données (1 308 620 lignes, 19 colonnes), le passage en Parquet réduit le poids du fichier d'environ 89 % et divise le temps de lecture par ~7, conformément aux mesures déjà réalisées dans `00_ingestion_parquet.ipynb`.
2. **Exploration** — vérification de la période couverte (exercice 2024 complet), de la qualité des données (valeurs nulles concentrées sur les colonnes de lettrage, normales pour un FEC) et identification des racines de compte porteuses de signal (10-13, 40, 41, 51, 455, 60, 70).
3. **Indicateurs** — calcul, par entreprise, de : CA annuel, trésorerie nette, créances clients, dettes fournisseurs, capitaux propres, capital social, comptes courants d'associés, BFR, DSO, poids des créances dans le CA, ratio capitaux propres / capital social. Le détail des comptes et du sens débit/crédit utilisés est documenté dans `KPI_REGISTRY` (`kpi_engine.py`) — référentiel sémantique unique, pour éviter que les seuils et comptes soient dupliqués entre le calcul, la détection et le dashboard.
4. **Détection & restitution** — 7 règles métier indépendantes (`MISSION_RULES`), un score de priorité par client, et un dashboard interactif (`dashboard_numeris.html`).

## 2. Périmètre réel des données

Le référentiel clients contient 3 514 entreprises, mais **seules 309** ont des écritures dans le FEC fourni (309 sirets distincts sur 1,3M d'écritures, exercice 2024 complet du 1er janvier au 31 décembre). L'analyse — indicateurs et opportunités — porte donc sur ces 309 entreprises ; les 3 205 autres n'ont, à ce stade, aucune donnée comptable exploitable côté cabinet.

## 3. Hypothèses de calcul

- **CA = proxy du CA TTC.** Le CA est calculé comme le solde créditeur de la classe 70, sans isoler la TVA collectée (compte 445). C'est l'approche la plus rapide à fiabiliser sur un FEC multi-entreprises ; elle sur-évalue légèrement le CA HT réel mais reste cohérente pour un usage comparatif entre clients.
- **Marge estimée** (visible dans le code, non utilisée comme déclencheur de mission) = CA − Achats (classe 60 uniquement). Cet indicateur ignore les services extérieurs (61/62) et les charges de personnel (64) : il est trop partiel pour fonder une règle de détection fiable, donc volontairement écarté des missions retenues.
- **DSO = (Créances clients / CA annuel) × 365.** Volatilité forte pour les très petites structures (CA proche de 0) : les règles de détection imposent donc un CA plancher (10 000 € ou 300 000 € selon la règle) avant d'exploiter le DSO.
- **Perte de la moitié du capital social** est approximée par le ratio Capitaux propres (10+11+12+13) / Capital social (10), sans distinguer le capital social strict des autres comptes de la classe 10 — approximation raisonnable en l'absence de détail infra-compte dans ce FEC anonymisé.
- Les montants du FEC sont fournis en centimes (colonnes `Debit`/`Credit` en entier) ; tous les montants du dashboard sont convertis en euros.

## 4. Missions détectées et seuils retenus

| Mission | Signal déclencheur | Seuil | Logique |
|---|---|---|---|
| Recouvrement clients | DSO élevé + encours significatif | DSO > 60 j et créances > 15 k€ (CA > 10 k€) | Au-delà du 3ᵉ quartile de la distribution du portefeuille |
| Financement & trésorerie | Trésorerie nette négative | < −5 k€ (urgence si < −50 k€) | Tension de cash actionnable à court terme |
| Optimisation du BFR | BFR pèse sur le cycle d'exploitation | BFR > 20 % du CA et > 15 k€ | Seuil usuel de vigilance BFR/CA |
| Prévention perte du capital social | Capitaux propres dégradés | CP < 50 % du capital social | Seuil légal (art. L.223-42 / L.225-248) |
| Structuration holding / SCI | Trésorerie excédentaire sur grosse structure | CA > 300 k€ et trésorerie > 150 k€ | 9ᵉ décile du portefeuille |
| Audit performance financière | Grande structure au paiement structurellement lent | CA > 300 k€ et DSO > 45 j | Distinct de « Recouvrement », vise un diagnostic global |
| Arbitrage rémunération dirigeant | Comptes courants d'associés élevés | > 50 k€ | 9ᵉ décile ; signal d'optimisation rémunération/dividendes |

Sur les 309 entreprises analysées, **125 (40 %)** déclenchent au moins une mission : 45 en priorité Haute, 25 en Moyenne, 55 en Basse. La priorité résulte d'un score pondéré (perte de capital et trésorerie très négative pèsent le plus lourd) plutôt que d'un simple comptage de règles déclenchées.

## 5. Limites & pistes d'amélioration

- **CA TTC vs HT** : isoler la TVA collectée (445) affinerait le CA et donc le DSO.
- **Marge réelle** : nécessiterait d'intégrer les classes 61/62/64 pour un calcul de marge opérationnelle exploitable en détection.
- **Secteur d'activité** absent du référentiel clients : la détection ne peut pas ajuster les seuils par secteur (un DSO de 90 jours n'a pas le même sens en BTP qu'en conseil).
- **Historique limité à un exercice** : impossible de mesurer une tendance (dégradation vs amélioration du DSO/trésorerie d'une année sur l'autre), qui serait un signal plus fort qu'un niveau instantané.
- **Prochaine itération suggérée** : brancher `kpi_engine.py` sur DuckDB/Postgres pour interroger le FEC sans le recharger à chaque run, et exposer les explications de mission via un agent qui rédige directement le mail de proposition au client (référentiel `MISSION_RULES` déjà structuré pour ça).

## 6. Livrables

- `dashboard_numeris.html` — dashboard interactif (vues globales + table d'opportunités filtrable)
- `kpi_engine.py` — module Polars réutilisable (ingestion, KPIs, détection, référentiel sémantique)
- `liste_opportunites_numeris.csv` — export des 125 opportunités avec indicateurs et explications
- Cette note
