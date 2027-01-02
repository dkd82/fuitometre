"""Connectors: measure the leaks of any masking tool, not only the Sas.

A connector turns a text into its masked version. Three kinds exist:

* ``sas`` (default): the Sas of this repository, replayed with its pack.
* ``cmd:<command>``: an external program that reads the text on its standard
  input and writes the masked text on its standard output. It is started
  without a shell, once per document.
* ``py:<module>:<function>``: a Python function ``f(texte: str) -> str``.

Fuitomètre never sends anything itself. An external connector is code the
operator chooses, so it must also run locally: a connector that calls a remote
service would send the documents to it.

Example:
    >>> from fuitometre.connecteurs import creer_connecteur
    >>> connecteur = creer_connecteur("cmd:python masque.py")
    >>> connecteur.masque("Bonjour Marie")
"""
from __future__ import annotations

import importlib
import os
import shlex
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from sas.banc import analyse_sortie, evaluable

DELAI_DEFAUT = 60.0


class ErreurConnecteur(RuntimeError):
    """Raised when a connector cannot be created or fails on a document.

    Messages never contain document text, since they may be printed or logged. For a Python connector,
    an exception of the customer's function is replaced by the name of the function and the type of
    the error: its own message and trace are dropped.
    """


class MesureInvalide(ErreurConnecteur):
    """Raised when the output of a tool is not the masked text of its input.

    An empty output, an error message or an unrelated text would otherwise read as
    "no leak". No rate is drawn from it.
    """


@dataclass
class Connecteur:
    """An external masking tool seen as a text-to-text function.

    Attributes:
        type: ``commande`` or ``python``.
        nom: Short label shown in the report, without any path or argument.
        masque: Function returning the masked version of a text.
    """

    type: str
    nom: str
    masque: Callable[[str], str]

    @property
    def mode(self) -> str:
        """Human-readable description for the report."""
        return f"outil externe ({'commande' if self.type == 'commande' else 'fonction Python'})"


def _connecteur_commande(commande: str, delai: float) -> Connecteur:
    """Build a connector that runs a program once per document."""
    try:
        argv = shlex.split(commande, posix=os.name != "nt")
    except ValueError as e:
        raise ErreurConnecteur(f"Commande de connecteur invalide : {e}") from e
    if os.name == "nt":  # non-POSIX splitting keeps the quotes around a path with spaces
        argv = [a[1:-1] if len(a) > 1 and a[0] == a[-1] == '"' else a for a in argv]
    if not argv:
        raise ErreurConnecteur("Commande de connecteur vide.")

    def masque(texte: str) -> str:
        try:
            fini = subprocess.run(
                argv, input=texte.encode("utf-8"), capture_output=True, timeout=delai, check=False,
            )
        except FileNotFoundError as e:
            raise ErreurConnecteur(f"Programme introuvable : {argv[0]}") from e
        except subprocess.TimeoutExpired as e:
            raise ErreurConnecteur(f"Le connecteur a dépassé {delai:g} s sur un document.") from e
        if fini.returncode != 0:
            raise ErreurConnecteur(f"Le connecteur a échoué (code {fini.returncode}) sur un document.")
        try:
            return fini.stdout.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ErreurConnecteur("La sortie du connecteur n'est pas en UTF-8.") from e

    nom = os.path.basename(argv[0]) or argv[0]
    if nom.lower().startswith("python") and len(argv) > 1 and not argv[1].startswith("-"):
        nom = os.path.basename(argv[1]) or nom  # name the script rather than the interpreter
    return Connecteur("commande", nom, masque)


def _connecteur_python(cible: str) -> Connecteur:
    """Build a connector from ``module:function``."""
    module, _, fonction = cible.partition(":")
    if not module or not fonction:
        raise ErreurConnecteur("Connecteur Python attendu sous la forme py:module:fonction.")
    try:
        rappel = getattr(importlib.import_module(module), fonction)
    except (ImportError, AttributeError):
        raise ErreurConnecteur(f"Fonction introuvable : {module}:{fonction}") from None
    except (Exception, SystemExit) as e:  # noqa: BLE001
        # Any other failure while loading the customer's module: its message may quote a document.
        raise ErreurConnecteur(f"Le module {module} n'a pas pu être chargé ({type(e).__name__}).") from None
    if not callable(rappel):
        raise ErreurConnecteur(f"{module}:{fonction} n'est pas appelable.")

    def masque(texte: str) -> str:
        try:
            resultat = rappel(texte)
        except (Exception, SystemExit) as e:  # noqa: BLE001
            # Only the name of the function and the type of the error: the message, the trace and the
            # text are never shown, since the message of the customer's function may quote the document.
            raise ErreurConnecteur(f"La fonction {module}:{fonction} a levé {type(e).__name__} sur un document.") from None
        if not isinstance(resultat, str):
            raise ErreurConnecteur("La fonction du connecteur doit renvoyer une chaîne de caractères.")
        return resultat

    return Connecteur("python", f"{module}:{fonction}", masque)


def creer_connecteur(spec: str, delai: float = DELAI_DEFAUT) -> Connecteur:
    """Create a connector from its specification.

    Arguments:
        spec: ``cmd:<command line>`` or ``py:<module>:<function>``.
        delai: Time limit, in seconds, for each document with a command connector.

    Returns:
        The connector.

    Raises:
        ErreurConnecteur: If the specification is invalid or cannot be loaded.
    """
    genre, _, reste = spec.partition(":")
    if genre == "cmd":
        return _connecteur_commande(reste, delai)
    if genre == "py":
        if "" not in sys.path:
            sys.path.insert(0, "")
        return _connecteur_python(reste)
    raise ErreurConnecteur("Connecteur attendu sous la forme sas, cmd:<commande> ou py:<module>:<fonction>.")


def evalue_connecteur(docs: list[dict], connecteur: Connecteur) -> dict:
    """Measure residual leaks left by an external masking tool.

    The leak rule is the one used for the Sas: an annotated value leaks as soon
    as one of its words stays readable. Indicators that depend on the Sas
    (useless maskings, exact restoration, blocked documents, alerts) do not
    exist for an external tool and are reported as zero.

    Arguments:
        docs: Reviewed documents ``{"id", "texte", "format", "entites"}``.
        connecteur: The masking tool to measure.

    Returns:
        Counters in the same shape as ``sas.banc.evalue``.

    Raises:
        ErreurConnecteur: If the tool fails on a document.
    """
    total, rates, fuites = Counter(), Counter(), []
    formats, touches = Counter(), Counter()
    invalides, non_annotes, conserves, details, non_evaluables = [], 0, 0, [], 0
    for doc in docs:
        texte, ents = doc["texte"], sorted(doc["entites"], key=lambda e: e["debut"])
        non_evaluables += sum(not evaluable(texte, e) for e in ents)
        formats[doc.get("format", "")] += 1
        for e in ents:
            total[e["type"]] += 1
        analyse = analyse_sortie(texte, ents, connecteur.masque(texte))
        if not analyse["valide"]:
            invalides.append(doc["id"])
            continue
        non_annotes += analyse["non_annotes"]
        conserves += analyse["conserves"]
        for typ, _valeur in analyse["fuites"]:
            rates[typ] += 1
        details += [{**d, "doc": doc["id"], "couverture": None} for d in analyse["details"]]
        if analyse["fuites"]:
            fuites.append((doc["id"], analyse["fuites"]))
            touches[doc.get("format", "")] += 1
    return {
        "docs": len(docs), "fuites": fuites, "total": total, "rates": rates, "exacts": 0, "bloques": 0,
        "trop": 0, "formats": formats, "signales": 0, "alertes": 0, "mots_doute": 0, "touches": touches,
        "jetons": 0, "ms": 0, "invalides": invalides, "mots_non_annotes": non_annotes, "mots_conserves": conserves,
        "details": details, "non_evaluables": non_evaluables,
    }
