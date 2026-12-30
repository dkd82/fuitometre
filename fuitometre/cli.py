"""Ligne de commande de Fuitomètre, entièrement locale.

Chaque sous-commande manipule un espace de travail sur le disque et n'effectue
aucun appel réseau : ``importer``, ``annoter``, ``exporter``, ``rapport``,
``demo`` et ``purger``. Les fonctions ``_commande_*`` renvoient le code de sortie
du processus et écrivent les messages destinés à l'utilisateur.

Exemple :
    >>> python -m fuitometre importer --source ./documents --espace ./espace-fuitometre
    >>> python -m fuitometre annoter --espace ./espace-fuitometre
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter

from .espace import (
    AucunDocumentImportable,
    ErreurMesure,
    EspaceOccupe,
    ExportIncomplet,
    exporter_jsonl,
    importer_dossier,
    lire_manifeste,
    purger_espace,
)
from .rapport import generer_rapport

ESPACE_DEFAUT = "espace-fuitometre"
DEMO_DEFAUT = "demo-fuitometre"


def construire_parseur() -> argparse.ArgumentParser:
    """Construit le parseur ``argparse`` avec toutes les sous-commandes.

    Retours :
        Parseur configuré pour ``importer``, ``annoter``, ``exporter``,
        ``rapport``, ``demo`` et ``purger``, avec leurs alias.
    """
    p = argparse.ArgumentParser(
        prog="python -m fuitometre",
        description=(
            "Fuitomètre : mesure locale des fuites du Sas sur des documents réels. "
            "Aucun appel réseau : import, annotation, export, rapport et purge restent sur cette machine."
        ),
    )
    sous = p.add_subparsers(dest="commande", required=True)

    imp = sous.add_parser("importer", aliases=["import"], help="Importer TXT, DOCX, PDF texte et EML d'un dossier local")
    imp.add_argument("--source", required=True, help="Dossier local contenant les documents à mesurer")
    imp.add_argument("--espace", default=ESPACE_DEFAUT, help="Espace de travail local (défaut : espace-fuitometre)")
    imp.add_argument("--pack", default="rh", help="Pack de détection du Sas (défaut : rh)")
    imp.add_argument("--remplacer", action="store_true", help="Remplacer un import existant dans cet espace")

    ann = sous.add_parser("annoter", aliases=["annotate"], help="Ouvrir la page locale d'annotation")
    ann.add_argument("--espace", default=ESPACE_DEFAUT)
    ann.add_argument("--port", type=int, default=8765, help="Port local sur 127.0.0.1 (défaut : 8765)")
    ann.add_argument("--ouvrir", action="store_true", help="Ouvrir le navigateur sur la page locale")

    exp = sous.add_parser("exporter", aliases=["export"], help="Exporter les annotations au format JSONL du banc")
    exp.add_argument("--espace", default=ESPACE_DEFAUT)
    exp.add_argument("--sortie", default=None, help="Fichier JSONL (défaut : <espace>/donnees/export/annotes.jsonl)")
    exp.add_argument("--partiel", action="store_true", help="Exporter seulement les documents déjà relus")

    rap = sous.add_parser("rapport", aliases=["report"], help="Écrire le rapport agrégé DSI/DPO, sans valeur réelle")
    rap.add_argument("--espace", default=ESPACE_DEFAUT)
    rap.add_argument("--sortie", default=None, help="Fichier HTML (défaut : <espace>/rapports/rapport-fuitometre.html)")
    rap.add_argument("--pack", default=None, help="Pack de détection (défaut : celui de l'import)")
    rap.add_argument("--partiel", action="store_true", help="Accepter un rapport sur les seuls documents relus")

    dem = sous.add_parser(
        "demo",
        aliases=["démo"],
        help="Générer et mesurer une démo fictive complète en une commande",
    )
    dem.add_argument("--espace", default=DEMO_DEFAUT, help="Espace de démonstration (défaut : demo-fuitometre)")
    dem.add_argument("--pack", default="rh", help="Pack de détection (défaut : rh)")

    pur = sous.add_parser(
        "purger",
        aliases=["purge", "supprimer", "nettoyer", "clean"],
        help="Supprimer documents importés, annotations et exports locaux",
    )
    pur.add_argument("--espace", default=ESPACE_DEFAUT)
    pur.add_argument("--oui", "--force", dest="oui", action="store_true", help="Confirmer la suppression sans question")
    pur.add_argument("--tout", action="store_true", help="Supprimer aussi le dossier des rapports agrégés")
    return p


def _imprimer_import(manifeste: dict, espace: str) -> None:
    """Affiche le bilan d'un import et les points signalés dans le manifeste."""
    docs = manifeste["documents"]
    formats = Counter(d["format"] for d in docs)
    detail = ", ".join(f"{fmt} {n}" for fmt, n in sorted(formats.items()))
    print(f"Import terminé : {len(docs)} document(s) importé(s)" + (f" ({detail})" if detail else ""))
    print(f"Propositions du Sas à relire : {sum(d['nb_propositions'] for d in docs)}")
    for d in docs:
        for avert in d.get("avertissements") or []:
            print(f"  Avertissement [{d['id']}] {d['source']} : {avert}")

    scannes = manifeste.get("scannes") or []
    if scannes:
        print(f"PDF probablement scannés, NON importés (OCR nécessaire) : {len(scannes)}")
        for s in scannes:
            print(f"  - {s['source']} : {s['raison']}")
    vides = manifeste.get("vides") or []
    if vides:
        print(f"Fichiers sans texte, non importés : {len(vides)}")
        for v in vides:
            print(f"  - {v['source']} : {v['raison']}")
    erreurs = manifeste.get("erreurs") or []
    if erreurs:
        print(f"Erreurs d'extraction : {len(erreurs)}")
        for e in erreurs:
            print(f"  - {e['source']} : {e['raison']}")
    ignores = manifeste.get("ignores") or []
    if ignores:
        print(f"Fichiers ignorés (format non pris en charge) : {len(ignores)}")
        for i in ignores[:20]:
            print(f"  - {i['source']}")
        if len(ignores) > 20:
            print(f"  ... et {len(ignores) - 20} autre(s).")

    if docs:
        print(f"Espace local : {espace}")
        print(f"Étape suivante : python -m fuitometre annoter --espace {espace}")
    else:
        print("Aucun document texte n'a pu être importé. Corrigez les points ci-dessus puis relancez l'import.")


def _commande_importer(o) -> int:
    """Exécute ``importer`` et renvoie 0 si au moins un document a été importé."""
    try:
        manifeste = importer_dossier(o.source, o.espace, pack=o.pack, remplacer=o.remplacer)
    except EspaceOccupe as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2
    except AucunDocumentImportable as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2
    _imprimer_import(manifeste, o.espace)
    return 0 if manifeste["documents"] else 1


def _commande_annoter(o) -> int:
    """Exécute ``annoter`` et bloque le processus sur le serveur local."""
    from .web import lancer_annotation

    lire_manifeste(o.espace)
    print(f"Page locale d'annotation : http://127.0.0.1:{o.port}/")
    print("Tout reste sur cette machine. Ctrl+C pour arrêter le serveur local.")
    lancer_annotation(o.espace, port=o.port, ouvrir=o.ouvrir)
    return 0


def _commande_exporter(o) -> int:
    """Exécute ``exporter`` et affiche le chemin du JSONL produit."""
    try:
        resultat = exporter_jsonl(o.espace, sortie=o.sortie, partiel=o.partiel)
    except ExportIncomplet as e:
        print(f"Export refusé : {e}", file=sys.stderr)
        print(f"Terminez la relecture : python -m fuitometre annoter --espace {o.espace}", file=sys.stderr)
        return 2
    except AucunDocumentImportable as e:
        print(f"Export refusé : {e}", file=sys.stderr)
        return 2
    print(f"Export JSONL : {resultat['sortie']}")
    print(f"Documents exportés : {resultat['documents']}")
    if resultat["partiel"]:
        print(f"ATTENTION : export partiel, {resultat['restants']} document(s) non relu(s) exclu(s).")
    print("Ce fichier contient les textes réels : conservez-le localement et supprimez-le après usage.")
    print(f"Banc : python -m sas.banc --docs {resultat['sortie']}")
    return 0


def _commande_rapport(o) -> int:
    """Exécute ``rapport`` et résume le taux de fuite calculé."""
    try:
        resultat = generer_rapport(o.espace, sortie=o.sortie, pack=o.pack, partiel=o.partiel)
    except ExportIncomplet as e:
        print(f"Rapport refusé : {e}", file=sys.stderr)
        print(
            f"Terminez la relecture, ou assumez un rapport partiel avec --partiel : "
            f"python -m fuitometre annoter --espace {o.espace}",
            file=sys.stderr,
        )
        return 2
    except AucunDocumentImportable as e:
        print(f"Rapport refusé : {e}", file=sys.stderr)
        return 2
    stats = resultat["statistiques"]
    t = stats["taux_fuite"]
    print(f"Rapport Fuitomètre DSI/DPO : {resultat['html']}")
    print(f"Agrégats JSON : {resultat['json']}")
    print(
        f"Taux de fuite : {t['taux_pourcent']:.1f} % (IC 95 % : "
        f"{t['ic95_pourcent'][0]:.1f} à {t['ic95_pourcent'][1]:.1f} %), "
        f"{t['documents_avec_fuite']} document(s) sur {t['documents']}."
    )
    if stats["partiel"]:
        print(f"ATTENTION : rapport partiel, {stats['documents']['non_relus']} document(s) non relu(s) exclu(s).")
    print("Aucune valeur réelle ne figure dans le rapport : seuls des agrégats y sont écrits.")
    return 0


def _commande_demo(o) -> int:
    """Exécute la démo fictive complète dans l'espace demandé."""
    from .demo import executer_demo

    resultat = executer_demo(o.espace, pack=o.pack)
    stats = resultat["statistiques"]
    t = stats["taux_fuite"]
    print("Démo fictive Fuitomètre terminée : aucun document réel n'a été utilisé.")
    print(f"Espace de démonstration : {resultat['espace']}")
    print(f"Export JSONL fictif : {resultat['jsonl']}")
    print(f"Rapport DSI/DPO : {resultat['html']}")
    print(
        f"Exemple de résultat : {t['taux_pourcent']:.1f} % de documents avec fuite "
        f"({t['documents_avec_fuite']} sur {t['documents']}, IC 95 % : "
        f"{t['ic95_pourcent'][0]:.1f} à {t['ic95_pourcent'][1]:.1f} %)."
    )
    print(f"PDF scanné signalé et exclu : {stats['documents']['scannes_exclus']}.")
    print(f"Pour explorer la page locale : python -m fuitometre annoter --espace {resultat['espace']}")
    print(f"Pour supprimer la démo : python -m fuitometre purger --espace {resultat['espace']} --oui --tout")
    return 0


def _commande_purger(o) -> int:
    """Exécute ``purger`` après confirmation explicite de l'utilisateur."""
    if not o.oui:
        if not sys.stdin.isatty():
            print("Confirmation requise : ajoutez --oui pour supprimer les données locales.", file=sys.stderr)
            return 2
        print("Cette commande va supprimer les documents importés, les annotations et les exports locaux.")
        if o.tout:
            print("--tout supprimera aussi les rapports agrégés.")
        try:
            saisie = input("Tapez SUPPRIMER pour confirmer : ")
        except EOFError:
            saisie = ""
        if saisie.strip().upper() != "SUPPRIMER":
            print("Purge annulée.", file=sys.stderr)
            return 2
    resultat = purger_espace(o.espace, tout=o.tout, confirme=True)
    print(f"Purge terminée dans {resultat['espace']} : {resultat['fichiers_supprimes']} fichier(s) supprimé(s).")
    for chemin in resultat["supprimes"]:
        print(f"  - supprimé : {chemin}")
    if resultat["rapports_conserves"]:
        print("Rapports agrégés conservés (aucune valeur réelle) : " + ", ".join(resultat["rapports_conserves"]))
    if resultat["reste"]:
        print("Éléments restants dans l'espace : " + ", ".join(resultat["reste"]))
    if not o.tout:
        print("Les exports enregistrés hors de l'espace de travail doivent être supprimés séparément.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée de la CLI.

    Arguments :
        argv: Liste d'arguments à analyser, ou ``None`` pour utiliser ``sys.argv``.

    Retours :
        Code de sortie : 0 en cas de succès, 1 si aucun document texte n'a été
        importé, 2 pour une erreur fonctionnelle ou une purge non confirmée.
    """
    parseur = construire_parseur()
    o = parseur.parse_args(argv)
    o.commande = {
        "import": "importer",
        "annotate": "annoter",
        "export": "exporter",
        "report": "rapport",
        "purge": "purger",
        "supprimer": "purger",
        "nettoyer": "purger",
        "clean": "purger",
    }.get(o.commande, o.commande)
    try:
        if o.commande == "importer":
            return _commande_importer(o)
        if o.commande == "annoter":
            return _commande_annoter(o)
        if o.commande == "exporter":
            return _commande_exporter(o)
        if o.commande == "rapport":
            return _commande_rapport(o)
        if o.commande in ("demo", "démo"):
            return _commande_demo(o)
        if o.commande == "purger":
            return _commande_purger(o)
    except ErreurMesure as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        print(f"Erreur : fichier introuvable ({e.filename or e}).", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"Erreur système : {e}", file=sys.stderr)
        return 2
    parseur.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
