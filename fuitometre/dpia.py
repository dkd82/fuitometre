"""Annex for a data protection impact assessment (DPIA), pre-filled from the aggregates.

The annex is a Markdown file the DPO can paste into the DPIA file. It fills in
what the measurement establishes (scope, leak rate, residual risk by data
type, technical measures of the tool) and leaves explicit ``[À COMPLÉTER]``
fields for what only the controller can state. It is a working document, not
legal advice, and it does not establish compliance.

Example:
    >>> from fuitometre.dpia import rendre_annexe_dpia
    >>> texte = rendre_annexe_dpia(stats)
"""
from __future__ import annotations

from .rapport import textes_limites


def _pc(valeur: float | None) -> str:
    """Format a percentage with one decimal, French style."""
    return "sans objet" if valeur is None else f"{valeur:.1f} %".replace(".", ",")


def _texte_propositions(stats: dict) -> str:
    """Say whether the annotators saw the Sas proposals."""
    if (stats.get("annotation") or {}).get("propositions", True):
        return "oui, celles du Sas"
    return "non (relecture à l'aveugle)"


def _texte_echantillon(stats: dict) -> str:
    """Say how the sample was chosen."""
    return {"aleatoire": "tiré au hasard", "choisi": "choisi par une personne, non aléatoire"}.get(
        (stats.get("annotation") or {}).get("echantillon"), "inconnu")


def _texte_annotation(stats: dict) -> str:
    """Describe how many annotators reviewed and how much they agree."""
    annotation = stats.get("annotation") or {}
    accords = annotation.get("accords") or []
    if not accords:
        return "un annotateur"
    morceaux = []
    for a in accords:
        kappa = "sans objet" if a["kappa"] is None else f"{a['kappa']:.2f}".replace(".", ",")
        morceaux.append(f"{a['annotateurs'][0]} et {a['annotateurs'][1]} : kappa {kappa} ({a['interpretation']})")
    reference = {"union": "union des annotations", "intersection": "intersection des annotations"}.get(
        annotation.get("reference"), "annotations d'un annotateur")
    return f"{annotation['annotateurs_actifs']} annotateurs, référence : {reference} ; " + " ; ".join(morceaux)


def rendre_annexe_dpia(stats: dict) -> str:
    """Build the DPIA annex from the report aggregates.

    Arguments:
        stats: Dictionary returned by ``construire_statistiques``.

    Returns:
        Markdown text containing no real value and no document identifier.
    """
    t = stats["taux_fuite"]
    d = stats["documents"]
    trace = stats["tracabilite"]
    lignes_types = "\n".join(
        f"| {x['type'].lower().replace('_', ' ')} | {x['presentes']} | {x['non_masquees']} | {_pc(x['taux_fuite_pourcent'])} |"
        for x in stats["par_type"]
    ) or "| Aucune donnée annotée | | | |"
    recos = "\n".join(
        f"- **Priorité {r['priorite']}** : {r['sujet']}. {r['action']}" for r in stats["recommandations"]
    )
    limites = "\n".join(f"- {x}" for x in textes_limites(stats))
    avertissement_fictif = (
        "> **Exemple fictif** : mesure réalisée sur des documents fictifs, sans valeur pour un dossier réel.\n\n"
        if stats.get("fictif") else ""
    )
    return f"""# Annexe à l'analyse d'impact (AIPD) : mesure du risque résiduel de fuite

{avertissement_fictif}Annexe de travail générée par Fuitomètre le {stats['date']}, à joindre à l'analyse d'impact relative à la protection des données (art. 35 du RGPD). Les champs `[À COMPLÉTER]` ne peuvent être renseignés que par le responsable de traitement ou son DPO. Ce document n'est pas un avis juridique et n'établit pas, à lui seul, la conformité d'un traitement.

## 1. Objet

Documenter, par une mesure chiffrée, la part de documents qui laissent encore passer au moins une donnée personnelle après pseudonymisation. Cette mesure alimente l'évaluation du risque résiduel et le choix des mesures techniques (art. 25 et 32 du RGPD).

- Traitement évalué : [À COMPLÉTER : nom du traitement et du dispositif de pseudonymisation mesuré]
- Responsable de traitement : [À COMPLÉTER]
- DPO : [À COMPLÉTER]

## 2. Description de la mesure

| Élément | Valeur |
|---|---|
| Date du rapport | {stats['date']} |
| Documents importés | {d['importes']} |
| Documents relus et analysés | {t['documents']} |
| Formats | {', '.join(f"{k} : {v}" for k, v in d['formats'].items()) or 'aucun'} |
| PDF scannés exclus | {d['scannes_exclus']} |
| Pack et détection | {stats['pack']} : {stats['mode_detection']} |
| Annotation | {_texte_annotation(stats)} |
| Propositions montrées aux annotateurs | {_texte_propositions(stats)} |
| Choix de l'échantillon | {_texte_echantillon(stats)} |
| Version de l'outil | {trace['version_outil']} |
| Empreinte {trace['empreinte_algorithme']} du jeu mesuré | `{trace['empreinte_jeu_mesure']}` |

Les documents mesurés peuvent contenir des données personnelles. Ils sont traités localement, relus intégralement par une personne habilitée, puis supprimés après la mesure.

- Personnes habilitées à relire : [À COMPLÉTER]
- Finalité et base légale de la mesure : [À COMPLÉTER]
- Lieu de stockage pendant la mesure : [À COMPLÉTER]

## 3. Résultat

- Taux de fuite : **{_pc(t['taux_pourcent'])}** ({t['documents_avec_fuite']} document(s) sur {t['documents']}).
- Intervalle de confiance à 95 % (Wilson) : {_pc(t['ic95_pourcent'][0])} à {_pc(t['ic95_pourcent'][1])}.

### Risque résiduel par type de donnée

| Type | Occurrences présentes | Non masquées | Taux de fuite |
|---|---|---|---|
{lignes_types}

Niveau de risque retenu après mesure (vraisemblance, gravité) : [À COMPLÉTER]

## 4. Mesures prévues par l'outil de mesure

- Traitement exclusivement local : aucun document n'est envoyé et l'outil n'effectue aucun appel réseau.
- Page d'annotation accessible uniquement depuis la machine (`127.0.0.1`).
- Rapport agrégé : comptes et taux uniquement, sans valeur réelle, sans nom de fichier ni identifiant de document.
- Purge explicite des documents importés, des annotations et des exports (`fuitometre purger`).
- Empreinte du jeu mesuré, qui permet de comparer deux mesures sans conserver de contenu.

Mesures organisationnelles complémentaires (habilitations, poste dédié, chiffrement du disque, confirmation de la purge) : [À COMPLÉTER]

- Date effective de la purge : [À COMPLÉTER]
- Export JSONL éventuellement copié hors de l'espace de travail, supprimé le : [À COMPLÉTER]

## 5. Plan d'actions proposé par la mesure

{recos}

Décision du responsable de traitement et du DPO sur ces actions, échéances et responsables : [À COMPLÉTER]

## 6. Limites de la mesure

{limites}

## 7. Validation

- Avis du DPO : [À COMPLÉTER]
- Date et signature : [À COMPLÉTER]
"""
