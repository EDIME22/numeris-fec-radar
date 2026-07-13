# Numeris — Radar d'opportunités FEC 2024

Pipeline Python / Polars qui transforme le Fichier des Écritures Comptables (FEC) d'un
portefeuille clients en indicateurs financiers, puis en missions de conseil actionnables,
restituées dans un dashboard interactif.

> Étude de cas — Stage Data Science / Data Analyse, Numeris Groupe.

---

## Aperçu

- **1 308 620** écritures comptables analysées, sur l'exercice 2024
- **309** entreprises effectivement présentes dans le FEC (sur 3 514 au référentiel)
- **125** opportunités de mission détectées, réparties en 7 types de signaux
- Restitution : dashboard HTML autonome (aucun serveur requis)

## Structure du dépôt

```
numeris-fec-radar/
├── data/
│   ├── raw/                    # CSV bruts (non versionnés — à déposer ici)
│   └── processed/               # Parquet générés par le pipeline (non versionné)
├── notebooks/
│   ├── 00_ingestion_parquet.ipynb   # CSV -> Parquet, gains taille/vitesse
│   ├── 01_exploration.ipynb         # Qualité des données, comptes clés, sens débit/crédit
│   └── 02_indicateurs.ipynb         # KPIs, détection des missions, export
├── src/
│   └── kpi_engine.py            # Référentiel sémantique des KPIs + règles (module importable)
├── exports/
│   ├── liste_opportunites_numeris.csv   # Table des opportunités (livrable associés)
│   └── dashboard_data.json              # Données agrégées consommées par le dashboard
├── dashboard/
│   ├── template.html            # Gabarit HTML/CSS/JS du dashboard (sans données)
│   └── dashboard_numeris.html   # Dashboard final, prêt à ouvrir dans un navigateur
├── scripts/
│   └── build_dashboard.py       # Réinjecte exports/dashboard_data.json dans le template
├── docs/
│   └── note_synthese.md         # Démarche, hypothèses, seuils, limites (1-2 pages)
├── requirements.txt
└── README.md
```

## Démarrage rapide

### 1. Installer les dépendances

```bash
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Déposer les données brutes

Placer les deux fichiers CSV fournis dans `data/raw/` :

```
data/raw/fec_final_anonyme.csv
data/raw/clients_anonymises_final.csv
```

### 3. Exécuter le pipeline

Lancer les notebooks **dans l'ordre**, chacun dépendant des fichiers produits par le précédent :

```bash
jupyter lab notebooks/
```

1. `00_ingestion_parquet.ipynb` → génère `data/processed/*.parquet`
2. `01_exploration.ipynb` → EDA, aucune écriture sur disque
3. `02_indicateurs.ipynb` → génère `exports/liste_opportunites_numeris.csv` et `exports/dashboard_data.json`

### 4. Régénérer le dashboard

```bash
python scripts/build_dashboard.py
```

Puis ouvrir `dashboard/dashboard_numeris.html` dans un navigateur — le fichier est autonome
(données embarquées), il n'y a rien d'autre à lancer.

> Un dashboard déjà généré (snapshot de la dernière exécution) est fourni directement dans le
> dépôt : vous pouvez l'ouvrir sans exécuter le pipeline pour l'évaluer immédiatement.

## Le dashboard

- **Volet A — Vues globales** : évolution mensuelle du CA (portefeuille + top 5 clients
  activables), répartition par forme juridique, distributions du DSO et de la trésorerie,
  répartition des missions détectées.
- **Volet B — Opportunités actionnables** : table triable/filtrable (recherche, priorité,
  type de mission) ; chaque ligne dépliable affiche l'explication chiffrée de chaque
  déclenchement, rédigée pour un associé non technique.

## Logique métier

Le calcul des indicateurs et les règles de détection sont documentés une seule fois, comme
référentiel sémantique, dans [`src/kpi_engine.py`](src/kpi_engine.py) (`KPI_REGISTRY` et
`MISSION_RULES`) — la même logique est reprise pas à pas, commentée, dans
[`notebooks/02_indicateurs.ipynb`](notebooks/02_indicateurs.ipynb).

Résumé des 7 missions détectées :

| Mission | Signal | Seuil |
|---|---|---|
| Recouvrement clients | DSO élevé + encours significatif | DSO > 60j et créances > 15 k€ |
| Financement & trésorerie | Trésorerie nette négative | < −5 k€ (urgence si < −50 k€) |
| Optimisation du BFR | BFR pèse sur le cycle d'exploitation | BFR > 20 % du CA et > 15 k€ |
| Prévention perte du capital social | Capitaux propres dégradés | CP < 50 % du capital social |
| Structuration holding / SCI | Trésorerie excédentaire, grosse structure | CA > 300 k€ et trésorerie > 150 k€ |
| Audit performance financière | Grande structure, paiement structurellement lent | CA > 300 k€ et DSO > 45j |
| Arbitrage rémunération dirigeant | Comptes courants d'associés élevés | > 50 k€ |

Détail des hypothèses, seuils et limites : [`docs/note_synthese.md`](docs/note_synthese.md).

## Stack

Python · Polars · Parquet · HTML/CSS/JS (Chart.js) pour le dashboard — aucune dépendance à
pandas dans le pipeline de calcul (`notebooks/02_indicateurs.ipynb` et `src/kpi_engine.py` sont
en Polars pur).

## Limites connues

- CA utilisé comme proxy du CA TTC (TVA collectée non isolée).
- Marge estimée volontairement écartée des règles de détection (base de coûts trop partielle).
- Analyse restreinte aux 309 sirets effectivement présents dans le FEC.

Voir `docs/note_synthese.md` pour le détail.
