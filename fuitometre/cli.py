"""Fuitomètre command line, entirely local.

Each subcommand operates on a workspace on disk and makes no network call:
``importer``, ``annoter``, ``exporter``, ``rapport``, ``fuites``, ``accord``, ``comparer``, ``demo`` and ``purger``.
The ``_commande_*`` functions return the process exit code and write the
messages intended for the user.

Example:
    >>> python -m fuitometre importer --source ./documents --espace ./espace-fuitometre
    >>> python -m fuitometre annoter --espace ./espace-fuitometre
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

from sas.detection import modele_disponible

from .accord import calculer_accord
from .comparaison import AttestationRefusee, RapportInvalide, comparer_fichiers, rendre_texte
from .connecteurs import ErreurConnecteur, creer_connecteur
from .espace import (
    ECHANTILLONS,
    AucunDocumentImportable,
    ErreurMesure,
    EspaceOccupe,
    ExportIncomplet,
    _ecrire_json,
    annotateurs_actifs,
    avertissement_synchronisation,
    exporter_jsonl,
    importer_dossier,
    lire_manifeste,
    purger_espace,
)
from .fuites import archiver_ancienne_liste, lister_fuites
from .ocr import OcrIndisponible
from .ocr import verifier_disponible as verifier_ocr
from .rapport import archiver_ancien_rapport, chemin_rapport_html, generer_rapport
from .rapport_pdf import PdfIndisponible

ESPACE_DEFAUT = "espace-fuitometre"
DEMO_DEFAUT = "demo-fuitometre"


def construire_parseur() -> argparse.ArgumentParser:
    """Build the ``argparse`` parser with all subcommands.

    Returns:
        Parser configured for ``importer``, ``annoter``, ``exporter``,
        ``rapport``, ``demo`` and ``purger``, with their aliases.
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
    imp.add_argument(
        "--sans-propositions", action="store_true",
        help="Ne montrer aucune proposition aux annotateurs (recommandé quand l'outil mesuré est le Sas)",
    )
    imp.add_argument(
        "--echantillon", choices=ECHANTILLONS, default="inconnu",
        help="Comment l'échantillon a été choisi : aleatoire, choisi (par une personne) ou inconnu (défaut), indiqué dans le rapport",
    )
    imp.add_argument("--remplacer", action="store_true", help="Remplacer un import existant dans cet espace")
    imp.add_argument(
        "--ocr", action="store_true",
        help="Lire localement les PDF scannés avec Tesseract (pip install \"fuitometre[ocr]\")",
    )

    ann = sous.add_parser("annoter", aliases=["annotate"], help="Ouvrir la page locale d'annotation")
    ann.add_argument("--espace", default=ESPACE_DEFAUT)
    ann.add_argument("--port", type=int, default=8765, help="Port local sur 127.0.0.1 (défaut : 8765)")
    ann.add_argument("--ouvrir", action="store_true", help="Ouvrir le navigateur sur la page locale")
    ann.add_argument("--annotateur", default=None, help="Nom de l'annotateur (plusieurs personnes peuvent relire le même échantillon)")
    ann.add_argument(
        "--hote", default="127.0.0.1",
        help="Interface d'écoute (défaut : 127.0.0.1). 0.0.0.0 uniquement dans un conteneur dont le port est publié sur 127.0.0.1",
    )

    exp = sous.add_parser("exporter", aliases=["export"], help="Exporter les annotations au format JSONL du banc")
    exp.add_argument("--espace", default=ESPACE_DEFAUT)
    exp.add_argument("--sortie", default=None, help="Fichier JSONL (défaut : <espace>/donnees/export/annotes.jsonl)")
    exp.add_argument("--partiel", action="store_true", help="Exporter seulement les documents déjà relus")
    exp.add_argument("--reference", default=None, help="Annotateur de référence, union ou intersection (si plusieurs ont relu)")

    rap = sous.add_parser("rapport", aliases=["report"], help="Écrire le rapport agrégé DSI/DPO, sans valeur réelle")
    rap.add_argument("--espace", default=ESPACE_DEFAUT)
    rap.add_argument("--sortie", default=None, help="Fichier HTML (défaut : <espace>/rapports/rapport-fuitometre.html)")
    rap.add_argument("--pack", default=None, help="Pack de détection (défaut : celui de l'import)")
    rap.add_argument("--partiel", action="store_true", help="Accepter un rapport sur les seuls documents relus")
    rap.add_argument("--reference", default=None, help="Annotateur de référence, union ou intersection (si plusieurs ont relu)")
    rap.add_argument(
        "--connecteur", default="sas",
        help="Outil de masquage à mesurer : sas (défaut), cmd:<commande> ou py:<module>:<fonction>",
    )
    rap.add_argument("--delai", type=float, default=60.0, help="Délai maximal par document pour cmd: (secondes, défaut : 60)")
    rap.add_argument("--pdf", action="store_true", help="Écrire aussi le rapport en PDF (pip install \"fuitometre[pdf]\")")
    rap.add_argument("--dpia", action="store_true", help="Écrire aussi l'annexe pré-remplie pour l'AIPD (Markdown)")

    fui = sous.add_parser("fuites", aliases=["leaks"], help="Lister en local les valeurs non masquées (fichier contenant des valeurs réelles)")
    fui.add_argument("--espace", default=ESPACE_DEFAUT)
    fui.add_argument("--pack", default=None, help="Pack de détection (défaut : celui de l'import)")
    fui.add_argument("--partiel", action="store_true", help="Accepter une liste sur les seuls documents relus")
    fui.add_argument("--reference", default=None, help="Annotateur de référence, union ou intersection (si plusieurs ont relu)")
    fui.add_argument(
        "--connecteur", default="sas",
        help="Outil de masquage à mesurer : sas (défaut), cmd:<commande> ou py:<module>:<fonction>",
    )
    fui.add_argument("--delai", type=float, default=60.0, help="Délai maximal par document pour cmd: (secondes, défaut : 60)")

    acc = sous.add_parser("accord", aliases=["agreement"], help="Mesurer l'accord entre deux annotateurs")
    acc.add_argument("--espace", default=ESPACE_DEFAUT)
    acc.add_argument("--a", default=None, help="Premier annotateur (défaut : le premier ayant relu)")
    acc.add_argument("--b", default=None, help="Second annotateur (défaut : le second ayant relu)")
    acc.add_argument("--sortie", default=None, help="Écrire aussi l'accord au format JSON")

    cmp_ = sous.add_parser("comparer", aliases=["compare"], help="Comparer deux rapports JSON agrégés dans le temps")
    cmp_.add_argument("--avant", required=True, help="Rapport JSON de la mesure précédente")
    cmp_.add_argument("--apres", required=True, help="Rapport JSON de la mesure récente")
    cmp_.add_argument("--sortie", default=None, help="Écrire aussi la comparaison au format JSON")
    cmp_.add_argument(
        "--nouvel-echantillon", action="store_true",
        help="Déclarer qu'aucun document de la mesure récente n'a servi à corriger l'outil (déclaration non vérifiée, refusée si l'empreinte est identique)",
    )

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


def _avertir_sans_modele() -> None:
    """Warn when the French language model is missing, because it changes the measured detector."""
    if not modele_disponible():
        print(
            "ATTENTION : modèle de langue français absent, la détection des noms repose sur les règles seules. "
            "Le taux mesuré concerne ce mode. Pour le modèle : pip install \"fuitometre[nlp]\".",
            file=sys.stderr,
        )


def _imprimer_import(manifeste: dict, espace: str) -> None:
    """Print the summary of an import and the items flagged in the manifest."""
    docs = manifeste["documents"]
    formats = Counter(d["format"] for d in docs)
    detail = ", ".join(f"{fmt} {n}" for fmt, n in sorted(formats.items()))
    print(f"Import terminé : {len(docs)} document(s) importé(s)" + (f" ({detail})" if detail else ""))
    print(f"Propositions du Sas à relire : {sum(d['nb_propositions'] for d in docs)}")
    for d in docs:
        for avert in d.get("avertissements") or []:
            print(f"  Avertissement [{d['id']}] {d['source']} : {avert}")

    nb_ocr = sum(1 for d in docs if d.get("ocr"))
    if nb_ocr:
        print(f"Documents lus par OCR : {nb_ocr} (relire avec attention : des erreurs de lecture sont possibles)")
    scannes = manifeste.get("scannes") or []
    if scannes:
        print(f"PDF probablement scannés, NON importés (OCR nécessaire, option --ocr) : {len(scannes)}")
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


def _avertir_synchronisation(espace) -> None:
    """Print a warning when the workspace is in a folder synchronized with a cloud service."""
    message = avertissement_synchronisation(espace)
    if message:
        print(message, file=sys.stderr)


def _commande_importer(o) -> int:
    """Run ``importer`` and return 0 if at least one document was imported."""
    _avertir_synchronisation(o.espace)
    try:
        if o.ocr:
            verifier_ocr()
        manifeste = importer_dossier(
            o.source, o.espace, pack=o.pack, remplacer=o.remplacer, ocr=o.ocr,
            propositions=not o.sans_propositions, echantillon=o.echantillon,
        )
    except EspaceOccupe as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2
    except AucunDocumentImportable as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2
    except OcrIndisponible as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2
    _imprimer_import(manifeste, o.espace)
    if not o.sans_propositions:
        print(
            "Conseil : si l'outil mesuré est le Sas, relisez sans propositions (--sans-propositions) : "
            "les propositions viennent du Sas lui-même et orientent la relecture."
        )
    _avertir_sans_modele()
    return 0 if manifeste["documents"] else 1


def _commande_annoter(o) -> int:
    """Run ``annoter`` and block the process on the local server."""
    from .web import lancer_annotation

    lire_manifeste(o.espace)
    _avertir_synchronisation(o.espace)
    if o.hote not in ("127.0.0.1", "localhost", "::1"):
        print(
            f"ATTENTION : écoute sur {o.hote}. N'utilisez cette option que dans un conteneur dont le port "
            "est publié sur 127.0.0.1 de la machine hôte.",
            file=sys.stderr,
        )
    if o.annotateur:
        print(f"Annotateur : {o.annotateur}")
    print("Page locale d'annotation, réservée à cette machine.")
    print("Tout reste sur cette machine. Ctrl+C pour arrêter le serveur local.")
    lancer_annotation(o.espace, port=o.port, ouvrir=o.ouvrir, hote=o.hote, annotateur=o.annotateur)
    return 0


def _commande_exporter(o) -> int:
    """Run ``exporter`` and print the path of the produced JSONL."""
    try:
        resultat = exporter_jsonl(o.espace, sortie=o.sortie, partiel=o.partiel, reference=o.reference)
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


def _connecteur(o):
    """Build the connector requested on the command line, or ``None`` for the Sas."""
    if o.connecteur in (None, "sas"):
        return None
    return creer_connecteur(o.connecteur, delai=o.delai)


DETAIL_MASQUE = "Le détail n'est pas affiché : il pourrait contenir du texte des documents."


def _signaler_archives(erreur: Exception, objet: str = "rapport") -> None:
    """Say that the report (or the list of leaks) of an earlier run was renamed because this run was refused."""
    archives = getattr(erreur, "archives", [])
    if not archives:
        return
    if objet == "liste":
        print(
            "L'ancienne liste des fuites a été renommée : elle ne correspond plus à l'état actuel de l'espace et ne doit pas être "
            "utilisée comme le résultat de cette mesure (elle contient toujours des valeurs réelles : supprimez-la avec « purger »).",
            file=sys.stderr,
        )
    else:
        print(
            "L'ancien rapport a été renommé : il ne correspond plus à l'état actuel de l'espace et ne doit pas être "
            "présenté comme le résultat de cette mesure.",
            file=sys.stderr,
        )
    for chemin in archives:
        print(f"  {chemin}", file=sys.stderr)


def _commande_rapport(o) -> int:
    """Run ``rapport`` and summarize the computed leak rate."""
    try:
        try:
            connecteur = _connecteur(o)
        except ErreurConnecteur as e:
            # The tool cannot even be loaded: the previous report no longer matches, it is renamed too.
            e.archives = archiver_ancien_rapport(chemin_rapport_html(o.espace, o.sortie))
            raise
        resultat = generer_rapport(
            o.espace, sortie=o.sortie, pack=o.pack, partiel=o.partiel, pdf=o.pdf, dpia=o.dpia,
            connecteur=connecteur, reference=o.reference,
        )
    except ExportIncomplet as e:
        print(f"Rapport refusé : {e}", file=sys.stderr)
        _signaler_archives(e)
        print(
            f"Terminez la relecture, ou assumez un rapport partiel avec --partiel : "
            f"python -m fuitometre annoter --espace {o.espace}",
            file=sys.stderr,
        )
        return 2
    except AucunDocumentImportable as e:
        print(f"Rapport refusé : {e}", file=sys.stderr)
        _signaler_archives(e)
        return 2
    except (PdfIndisponible, ErreurConnecteur) as e:
        print(f"Rapport refusé : {e}", file=sys.stderr)
        _signaler_archives(e)
        return 2
    except Exception as e:  # noqa: BLE001 - the detail of an unexpected error may quote a document
        print(f"Rapport refusé : erreur inattendue ({type(e).__name__}). {DETAIL_MASQUE}", file=sys.stderr)
        _signaler_archives(e)
        return 2
    stats = resultat["statistiques"]
    t = stats["taux_fuite"]
    _avertir_sans_modele()
    print(f"Rapport Fuitomètre DSI/DPO : {resultat['html']}")
    print(f"Agrégats JSON : {resultat['json']}")
    if "pdf" in resultat:
        print(f"Rapport PDF : {resultat['pdf']}")
    if "dpia" in resultat:
        print(f"Annexe AIPD à compléter : {resultat['dpia']}")
    print(
        f"Taux de fuite : {t['taux_pourcent']:.1f} % (IC 95 % : "
        f"{t['ic95_pourcent'][0]:.1f} à {t['ic95_pourcent'][1]:.1f} %), "
        f"{t['documents_avec_fuite']} document(s) sur {t['documents']}."
    )
    manquantes = stats["annotation"]["valeurs_non_annotees"]
    if manquantes["occurrences"]:
        print(
            f"ATTENTION : {manquantes['occurrences']} occurrence(s) d'une valeur annotée ailleurs ne sont pas annotées "
            f"({manquantes['documents']} document(s)) : la référence est probablement incomplète."
        )
    if stats["partiel"]:
        print(f"ATTENTION : rapport partiel, {stats['documents']['non_relus']} document(s) non relu(s) exclu(s).")
    print("Aucune valeur réelle ne figure dans le rapport : seuls des agrégats y sont écrits.")
    return 0


def _commande_fuites(o) -> int:
    """Run ``fuites``: write the local list of unmasked values and print counters only."""
    try:
        try:
            connecteur = _connecteur(o)
        except ErreurConnecteur as e:
            e.archives = archiver_ancienne_liste(o.espace)
            raise
        liste = lister_fuites(o.espace, pack=o.pack, partiel=o.partiel, connecteur=connecteur, reference=o.reference)
    except (ExportIncomplet, AucunDocumentImportable, PdfIndisponible, ErreurConnecteur, ErreurMesure) as e:
        print(f"Liste refusée : {e}", file=sys.stderr)
        _signaler_archives(e, "liste")
        return 2
    except Exception as e:  # noqa: BLE001 - the detail of an unexpected error may quote a document
        print(f"Liste refusée : erreur inattendue ({type(e).__name__}). {DETAIL_MASQUE}", file=sys.stderr)
        _signaler_archives(e, "liste")
        return 2
    _avertir_sans_modele()
    print(
        f"{liste['valeurs_non_masquees']} valeur(s) non masquée(s) dans {liste['documents_avec_fuite']} "
        f"document(s) sur {liste['documents']} (même règle que le rapport)."
    )
    for typ, n in sorted(liste["par_type"].items(), key=lambda x: (-x[1], x[0])):
        print(f"  {typ.lower().replace('_', ' ')} : {n}")
    print(f"{len(liste['groupes'])} groupe(s) de cas semblables, avec une piste générique pour chacun.")
    print(f"Liste détaillée : {liste['fichier_md']}")
    print("ATTENTION : ce fichier contient des valeurs réelles. Il reste dans donnees/ et est supprimé par « purger ».")
    if os.name == "nt":
        print("Sous Windows, ce fichier n'est pas forcément réservé à votre compte : il hérite des droits du dossier parent.")
    return 0


def _commande_accord(o) -> int:
    """Run ``accord`` and print the agreement between two annotators."""
    actifs = annotateurs_actifs(o.espace)
    a, b = o.a, o.b
    if a is None or b is None:
        if len(actifs) != 2:
            print("Précisez --a et --b : il faut exactement deux annotateurs ayant relu des documents "
                  f"(trouvés : {', '.join(actifs) or 'aucun'}).", file=sys.stderr)
            return 2
        a, b = actifs
    resultat = calculer_accord(o.espace, a, b)
    kappa = "sans objet" if resultat["kappa"] is None else f"{resultat['kappa']:.2f}".replace(".", ",")
    ent = resultat["entites"]

    def pc(v):
        return "sans objet" if v is None else f"{100 * v:.1f} %".replace(".", ",")

    print(f"Accord entre {resultat['annotateurs'][0]} et {resultat['annotateurs'][1]} sur "
          f"{resultat['documents_compares']} document(s) relus par les deux "
          f"({resultat['documents_identiques']} identique(s)).")
    print(f"Kappa de Cohen (mots) : {kappa} ({resultat['interpretation']}).")
    print(f"Entités : {ent['annotateur_a']} contre {ent['annotateur_b']} ; F1 exact {pc(ent['f1_exact'])}, "
          f"F1 avec recouvrement {pc(ent['f1_recouvrement'])}.")
    for t in resultat["par_type"]:
        print(f"  {t['type'].lower().replace('_', ' ')} : {t['annotateur_a']} contre {t['annotateur_b']}, "
              f"F1 {pc(t['f1_recouvrement'])}")
    if o.sortie:
        chemin = Path(o.sortie).expanduser()
        _ecrire_json(chemin, resultat)
        print(f"Accord JSON : {chemin}")
    return 0


def _commande_comparer(o) -> int:
    """Run ``comparer`` on two aggregated JSON reports."""
    try:
        resultat = comparer_fichiers(o.avant, o.apres, nouvel_echantillon=o.nouvel_echantillon)
    except (RapportInvalide, AttestationRefusee) as e:
        print(f"Comparaison refusée : {e}", file=sys.stderr)
        return 2
    print(rendre_texte(resultat))
    if o.sortie:
        chemin = Path(o.sortie).expanduser()
        _ecrire_json(chemin, resultat)
        print(f"Comparaison JSON : {chemin}")
    return 0


def _commande_demo(o) -> int:
    """Run the full fictitious demo in the requested workspace."""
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
    """Run ``purger`` after explicit confirmation from the user."""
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
    print(
        "La purge ne supprime ni les sauvegardes de cette machine, ni les copies synchronisées (OneDrive, Dropbox, "
        "iCloud...), ni les exports enregistrés hors de l'espace de travail : supprimez-les séparément."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Command line entry point.

    Arguments:
        argv: List of arguments to parse, or ``None`` to use ``sys.argv``.

    Returns:
        Exit code: 0 on success, 1 if no text document was imported, 2 for a
        functional error or an unconfirmed purge.
    """
    parseur = construire_parseur()
    o = parseur.parse_args(argv)
    o.commande = {
        "import": "importer",
        "annotate": "annoter",
        "export": "exporter",
        "report": "rapport",
        "compare": "comparer",
        "leaks": "fuites",
        "agreement": "accord",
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
        if o.commande == "accord":
            return _commande_accord(o)
        if o.commande == "fuites":
            return _commande_fuites(o)
        if o.commande == "comparer":
            return _commande_comparer(o)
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
