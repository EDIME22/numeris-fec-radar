"""
kpi_engine.py — Numeris · Radar d'opportunités FEC
=====================================================

Module Polars réutilisable pour :
  1. Charger un FEC + un référentiel clients (CSV -> Parquet)
  2. Calculer les indicateurs financiers par entreprise (référentiel sémantique KPI_REGISTRY)
  3. Détecter les opportunités de mission à partir de règles métier explicites
  4. Exporter les données au format attendu par le dashboard (dashboard_numeris.html)

Conçu pour être exécuté tel quel dans un notebook (voir 00/01/02_*.ipynb) ou importé :

    from kpi_engine import load_fec, compute_kpis, detect_opportunities

Stack : Python + Polars (API DataFrame/LazyFrame). Aucune dépendance à pandas.
"""

from __future__ import annotations
import polars as pl
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# 1. RÉFÉRENTIEL SÉMANTIQUE DES KPIs
# ---------------------------------------------------------------------------
# Chaque indicateur est documenté une seule fois ici : racine(s) de compte PCG
# utilisée(s), sens du solde (actif/charge = Débit - Crédit ; passif/produit =
# Crédit - Débit) et formule. Ce registre est la source de vérité partagée par
# le calcul des KPIs, la détection des missions et la documentation du
# dashboard — il évite de dupliquer les seuils/comptes à plusieurs endroits.

@dataclass(frozen=True)
class KpiDef:
    code: str
    label: str
    comptes: tuple[str, ...]     # racines de compte PCG (2 premiers chiffres, ou préfixe complet)
    sens: str                    # "actif" (Débit - Crédit) ou "passif" (Crédit - Débit)
    description: str


KPI_REGISTRY: dict[str, KpiDef] = {
    "CA_Annuel": KpiDef(
        "CA_Annuel", "Chiffre d'affaires annuel", ("70",), "passif",
        "Ventes de biens et services (classe 70). Utilisé comme proxy du CA "
        "TTC : la TVA collectée (445) n'est pas isolée, cf. note méthodologique.",
    ),
    "Tresorerie_Totale": KpiDef(
        "Tresorerie_Totale", "Position de trésorerie nette", ("51",), "actif",
        "Comptes financiers (banques). Position cumulée sur l'exercice.",
    ),
    "Creances_Clients": KpiDef(
        "Creances_Clients", "Créances clients", ("41",), "actif",
        "Encours client non soldé, base du calcul du DSO.",
    ),
    "Dettes_Fournisseurs": KpiDef(
        "Dettes_Fournisseurs", "Dettes fournisseurs", ("40",), "passif",
        "Encours fournisseur non soldé.",
    ),
    "Capitaux_Propres": KpiDef(
        "Capitaux_Propres", "Capitaux propres", ("10", "11", "12", "13"), "passif",
        "Capital + réserves/report à nouveau + résultat de l'exercice + "
        "subventions d'investissement.",
    ),
    "Capital_Social": KpiDef(
        "Capital_Social", "Capital social", ("10",), "passif",
        "Utilisé comme dénominateur du test légal de perte de moitié du capital.",
    ),
    "Comptes_Courants_Associes": KpiDef(
        "Comptes_Courants_Associes", "Comptes courants d'associés", ("455",), "passif",
        "Avances/rémunérations laissées en compte courant par les dirigeants.",
    ),
    "Achats": KpiDef(
        "Achats", "Achats", ("60",), "actif",
        "Base d'une marge estimée (CA - Achats) ; ne couvre pas les services "
        "extérieurs (61/62) ni le personnel (64) — indicateur volontairement "
        "simplifié, à ne pas lire comme une marge commerciale exacte.",
    ),
}

# Indicateurs dérivés (non stockés en base de comptes, calculés à partir des KPIs ci-dessus)
DERIVED_KPI_DOC = {
    "BFR": "Creances_Clients - Dettes_Fournisseurs",
    "DSO_Jours": "(Creances_Clients / CA_Annuel) * 365, si CA_Annuel > 0 sinon 0",
    "BFR_sur_CA_pct": "(BFR / CA_Annuel) * 100",
    "Ratio_CP_Capital_pct": "(Capitaux_Propres / Capital_Social) * 100, si Capital_Social > 0",
}


# ---------------------------------------------------------------------------
# 2. INGESTION
# ---------------------------------------------------------------------------

def ingest_to_parquet(csv_path: str | Path, parquet_path: str | Path) -> pl.DataFrame:
    """Lit un CSV FEC et le convertit en Parquet (gain de taille et de vitesse
    documenté dans 00_ingestion_parquet.ipynb : ~x7 en lecture, ~-89% de poids)."""
    df = pl.read_csv(csv_path, infer_schema_length=10_000, ignore_errors=True)
    df.write_parquet(parquet_path)
    return df


def load_fec(parquet_path: str | Path) -> pl.DataFrame:
    """Charge le FEC et ajoute les colonnes techniques RacineCompte / Mois
    utilisées par tous les calculs de KPI."""
    return (
        pl.read_parquet(parquet_path)
        .with_columns(
            pl.col("CompteNum").cast(pl.Utf8).str.slice(0, 2).alias("RacineCompte"),
            pl.col("CompteNum").cast(pl.Utf8).alias("CompteNumStr"),
            pl.col("EcritureDate").cast(pl.Utf8).str.slice(0, 7).alias("Mois"),
        )
    )


# ---------------------------------------------------------------------------
# 3. CALCUL DES KPIs (une seule passe, groupée par siret_anon)
# ---------------------------------------------------------------------------

def _signed_sum(kpi: KpiDef, is_prefix_455: bool = False) -> pl.Expr:
    """Construit l'expression Polars solde signé pour un KpiDef donné."""
    if is_prefix_455:
        cond = pl.col("CompteNumStr").str.starts_with("455")
    else:
        cond = pl.col("RacineCompte").is_in(list(kpi.comptes))
    delta = (pl.col("Debit") - pl.col("Credit")) if kpi.sens == "actif" else (pl.col("Credit") - pl.col("Debit"))
    return pl.when(cond).then(delta).otherwise(0).sum().alias(kpi.code)


def compute_kpis(df_fec: pl.DataFrame, df_clients: pl.DataFrame) -> pl.DataFrame:
    """Calcule tous les indicateurs de KPI_REGISTRY en une seule agrégation
    Polars, joint au référentiel clients, puis dérive BFR / DSO / ratios.

    Les montants du FEC sont en centimes -> conversion en euros (/100).
    """
    base = df_fec.group_by("siret_anon").agg(
        *[
            _signed_sum(k, is_prefix_455=(k.code == "Comptes_Courants_Associes"))
            for k in KPI_REGISTRY.values()
        ],
        pl.len().alias("Nb_Ecritures"),
    )

    money_cols = [k.code for k in KPI_REGISTRY.values()]
    base = base.with_columns([(pl.col(c) / 100.0) for c in money_cols])

    kpi = df_clients.join(base, on="siret_anon", how="inner")
    num_cols = [c for c in kpi.columns if c not in ("name", "forme_juridique", "siret_anon")]
    kpi = kpi.with_columns([pl.col(c).fill_null(0) for c in num_cols])

    kpi = kpi.with_columns(
        (pl.col("Creances_Clients") - pl.col("Dettes_Fournisseurs")).alias("BFR"),
    ).with_columns(
        pl.when(pl.col("CA_Annuel") > 0)
        .then((pl.col("Creances_Clients") / pl.col("CA_Annuel")) * 365)
        .otherwise(0).round(1).alias("DSO_Jours"),
        pl.when(pl.col("CA_Annuel") > 0)
        .then((pl.col("BFR") / pl.col("CA_Annuel")) * 100)
        .otherwise(0).round(1).alias("BFR_sur_CA_pct"),
        pl.when(pl.col("CA_Annuel") > 0)
        .then((pl.col("Creances_Clients") / pl.col("CA_Annuel")) * 100)
        .otherwise(0).round(1).alias("Poids_Creances_CA_pct"),
        pl.when(pl.col("Capital_Social") > 0)
        .then((pl.col("Capitaux_Propres") / pl.col("Capital_Social")) * 100)
        .otherwise(None).round(1).alias("Ratio_CP_Capital_pct"),
    )
    return kpi


def compute_ca_series(df_fec: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """CA mensuel par siret (pour les courbes clients) et CA mensuel global
    (pour la courbe portefeuille) — classe 70, Crédit - Débit."""
    par_client = (
        df_fec.filter(pl.col("RacineCompte") == "70")
        .group_by(["siret_anon", "Mois"])
        .agg((pl.col("Credit") - pl.col("Debit")).sum().alias("CA_Mensuel") / 100.0)
        .sort(["siret_anon", "Mois"])
    )
    global_ = (
        df_fec.filter(pl.col("RacineCompte") == "70")
        .group_by("Mois")
        .agg((pl.col("Credit") - pl.col("Debit")).sum().alias("CA_Total") / 100.0)
        .sort("Mois")
    )
    return par_client, global_


# ---------------------------------------------------------------------------
# 4. RÈGLES DE DÉTECTION DES MISSIONS
# ---------------------------------------------------------------------------
# Chaque règle est indépendante et documentée : signal métier -> seuil -> mission.
# Les seuils ont été calibrés sur la distribution réelle du portefeuille
# (cf. note de synthèse) : ils isolent le dernier quartile / des situations
# structurellement anormales plutôt que le bruit statistique ordinaire.

@dataclass
class MissionRule:
    code: str
    label: str
    weight_fn: callable          # DataFrame Polars-row-like (dict) -> int (score si déclenchée)
    condition: callable          # dict -> bool
    reason_fn: callable          # dict -> str (explication chiffrée, pour l'associé)


def _reason_recouvrement(r):
    return (f"Délai de paiement clients de {r['DSO_Jours']:.0f} jours (seuil 60j) pour "
            f"{r['Creances_Clients']:,.0f} € de créances en cours, soit "
            f"{r['Poids_Creances_CA_pct']:.0f}% du CA annuel.").replace(",", " ")


def _reason_financement(r):
    return (f"Trésorerie nette négative de {r['Tresorerie_Totale']:,.0f} €, "
            f"signe d'une tension de cash à traiter en priorité.").replace(",", " ")


def _reason_bfr(r):
    return (f"BFR de {r['BFR']:,.0f} € représentant {r['BFR_sur_CA_pct']:.0f}% du CA annuel "
            f"(seuil 20%) : cycle d'exploitation à fluidifier.").replace(",", " ")


def _reason_capital(r):
    return (f"Capitaux propres à {r['Ratio_CP_Capital_pct']:.0f}% du capital social "
            f"({r['Capitaux_Propres']:,.0f} € pour {r['Capital_Social']:,.0f} € de capital) : "
            f"risque de perte de la moitié du capital (art. L.223-42 / L.225-248)."
            ).replace(",", " ")


def _reason_structuration(r):
    return (f"CA de {r['CA_Annuel']:,.0f} € avec {r['Tresorerie_Totale']:,.0f} € de trésorerie "
            f"excédentaire : opportunité de structuration (holding, SCI, remontée de "
            f"dividendes).").replace(",", " ")


def _reason_audit(r):
    return (f"Structure importante (CA {r['CA_Annuel']:,.0f} €) avec un DSO de "
            f"{r['DSO_Jours']:.0f} jours : un audit de performance financière est recommandé."
            ).replace(",", " ")


def _reason_remuneration(r):
    return (f"Comptes courants d'associés créditeurs de {r['Comptes_Courants_Associes']:,.0f} € : "
            f"opportunité d'arbitrage rémunération / dividendes / protection sociale du dirigeant."
            ).replace(",", " ")


MISSION_RULES: list[MissionRule] = [
    MissionRule(
        "recouvrement", "Recouvrement clients",
        weight_fn=lambda r: 25 + (15 if r["DSO_Jours"] > 120 else 0),
        condition=lambda r: r["CA_Annuel"] > 10_000 and r["DSO_Jours"] > 60 and r["Creances_Clients"] > 15_000,
        reason_fn=_reason_recouvrement,
    ),
    MissionRule(
        "financement", "Financement & trésorerie",
        weight_fn=lambda r: 35 if r["Tresorerie_Totale"] < -50_000 else 15,
        condition=lambda r: r["Tresorerie_Totale"] < -5_000,
        reason_fn=_reason_financement,
    ),
    MissionRule(
        "bfr", "Optimisation du BFR",
        weight_fn=lambda r: 20,
        condition=lambda r: r["CA_Annuel"] > 10_000 and r["BFR_sur_CA_pct"] > 20 and r["BFR"] > 15_000,
        reason_fn=_reason_bfr,
    ),
    MissionRule(
        "capital", "Prévention perte du capital social",
        weight_fn=lambda r: 40,
        condition=lambda r: r["Capital_Social"] > 500 and r["Ratio_CP_Capital_pct"] is not None and r["Ratio_CP_Capital_pct"] < 50,
        reason_fn=_reason_capital,
    ),
    MissionRule(
        "structuration", "Structuration holding / SCI",
        weight_fn=lambda r: 8,
        condition=lambda r: r["CA_Annuel"] > 300_000 and r["Tresorerie_Totale"] > 150_000,
        reason_fn=_reason_structuration,
    ),
    MissionRule(
        "audit", "Audit performance financière",
        weight_fn=lambda r: 10,
        condition=lambda r: r["CA_Annuel"] > 300_000 and r["DSO_Jours"] > 45,
        reason_fn=_reason_audit,
    ),
    MissionRule(
        "remuneration", "Arbitrage rémunération dirigeant",
        weight_fn=lambda r: 8,
        condition=lambda r: r["Comptes_Courants_Associes"] > 50_000,
        reason_fn=_reason_remuneration,
    ),
]


def detect_opportunities(kpi: pl.DataFrame) -> pl.DataFrame:
    """Applique MISSION_RULES ligne à ligne et retourne un DataFrame Polars
    avec, par client : missions déclenchées (code/label/raison), score et
    priorité (Haute >= 40 pts, Moyenne >= 20, Basse > 0)."""
    out_rows = []
    for r in kpi.iter_rows(named=True):
        missions = []
        for rule in MISSION_RULES:
            try:
                if rule.condition(r):
                    missions.append({
                        "code": rule.code,
                        "label": rule.label,
                        "points": rule.weight_fn(r),
                        "reason": rule.reason_fn(r),
                    })
            except (TypeError, ZeroDivisionError):
                continue
        score = sum(m["points"] for m in missions)
        priority = "Haute" if score >= 40 else "Moyenne" if score >= 20 else ("Basse" if score > 0 else None)
        out_rows.append({**r, "missions": missions, "score": score, "priority": priority})

    return pl.DataFrame(out_rows, infer_schema_length=None)


# ---------------------------------------------------------------------------
# 5. PIPELINE COMPLET
# ---------------------------------------------------------------------------

def run_pipeline(fec_parquet: str | Path, clients_parquet: str | Path):
    """Exécute l'ensemble ingestion -> KPIs -> détection et retourne
    (kpi, opportunites, ca_par_client, ca_global)."""
    df_fec = load_fec(fec_parquet)
    df_clients = pl.read_parquet(clients_parquet)

    kpi = compute_kpis(df_fec, df_clients)
    ca_client, ca_global = compute_ca_series(df_fec)
    opportunites = detect_opportunities(kpi)

    return kpi, opportunites, ca_client, ca_global


if __name__ == "__main__":
    # Exemple d'exécution locale (adapter les chemins à votre arborescence)
    kpi, opp, ca_client, ca_global = run_pipeline(
        "data/processed/fec_final.parquet",
        "data/processed/clients_final.parquet",
    )
    print(f"{kpi.height} entreprises analysées, "
          f"{opp.filter(pl.col('score') > 0).height} opportunités détectées.")
