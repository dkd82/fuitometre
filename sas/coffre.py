"""Vault: single-request mapping table, kept in memory and then discarded.

The vault assigns stable tokens (for example ``[PERSONNE_1]``) to detected
values, replaces those values in the texts sent to the model, then restores
the original values in the response. Two passes check that nothing remains:
propagation of a known value to the other messages and a final check of
verifiable-key formats.

Example:
    >>> coffre = Coffre(Detecteur("rh"))
    >>> masque = coffre.masque(["Bonjour Marie Dupont"])[0]
    >>> coffre.restaure(masque) == "Bonjour Marie Dupont"
    True
"""
from __future__ import annotations

import json
import re

from .detection import Detecteur, Entite

# Tolerates minor LLM deformations: [personne 1], [ PERSONNE-1 ], **[PERSONNE\_1]**
JETON = re.compile(r"\[\s*([A-Za-zÀ-ÿ]+(?:(?:\\?_|[\s\-])[A-Za-zÀ-ÿ]+)*)\s*(?:\\?_|[\s\-])\s*(\d+)((?:(?:\\?_|[\s\-])(?:NOM|PRENOM|PRÉNOM|V\d+))*)\s*\]", re.I)
LONGUEUR_MAX = 60


class FuiteDetectee(Exception):
    """An original value remains in the masked text: nothing must be sent."""

    def __init__(self, types):
        """Records the data types still visible in the masked text."""
        self.types = sorted(types)
        super().__init__(", ".join(self.types))


def _canon(m: re.Match) -> str:
    """Normalizes a recognized token: case, separators, and ``PRENOM``/``NOM`` suffix."""
    base = re.sub(r"\\?_|[\s\-]+", "_", m.group(1)).upper()
    suffixe = re.sub(r"\\?_|[\s\-]+", "_", m.group(3)).upper().replace("É", "E")
    return f"[{base}_{int(m.group(2))}{suffixe}]"


class Coffre:
    """Reversible mapping table valid for a single request.

    Arguments:
        detecteur: Detector responsible for locating the data to mask.
        termes: Additional terms to mask wherever they appear.
    """

    def __init__(self, detecteur: Detecteur, termes: list[str] = ()):
        """Prepares the counters, token reserves, and pattern for imposed terms."""
        self.det = detecteur
        propres = sorted({t.strip() for t in termes if t.strip()}, key=len, reverse=True)
        self.termes = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, propres))})(?!\w)", re.I) if propres else None
        self.jeton_de: dict[tuple[str, str], str] = {}
        self.valeur_de: dict[str, str] = {}
        self.compteurs: dict[str, int] = {}
        self.personnes: list[tuple[int, list[str]]] = []  # (number, name words)
        self.reserves: set[str] = set()

    # --- token assignment ---
    def _numero(self, typ: str) -> int:
        """Returns the next free number for a given token type."""
        while True:
            self.compteurs[typ] = n = self.compteurs.get(typ, 0) + 1
            if f"[{typ}_{n}]" not in self.reserves:
                return n

    def _enregistre(self, typ: str, valeur: str, jeton: str) -> str:
        """Associates a value with a token while avoiding collisions with the source text."""
        libre, v = jeton, 2
        while libre in self.valeur_de or libre in self.reserves:
            libre = f"{jeton[:-1]}_V{v}]"
            v += 1
        self.jeton_de[typ, valeur] = libre
        self.valeur_de[libre] = valeur
        return libre

    def _jeton(self, typ: str, valeur: str) -> str:
        """Returns the token for a value, attaching bare names to known persons."""
        if (typ, valeur) in self.jeton_de:
            return self.jeton_de[typ, valeur]
        if typ != "PERSONNE":
            return self._enregistre(typ, valeur, f"[{typ}_{self._numero(typ)}]")
        mots = [w.casefold() for w in re.split(r"[ \u00a0]+", valeur)]
        # "Dupont" after "Marie Dupont": same person, only if there is no ambiguity.
        proches = [(n, m) for n, m in self.personnes if set(mots) <= set(m)]
        if len(proches) == 1:
            n, m = proches[0]
            if len(mots) == len(m):
                suffixe = ""
            else:
                suffixe = "_PRENOM" if mots[0] == m[0] else "_NOM"
            return self._enregistre(typ, valeur, f"[PERSONNE_{n}{suffixe}]")
        n = self._numero(typ)
        self.personnes.append((n, mots))
        return self._enregistre(typ, valeur, f"[PERSONNE_{n}]")

    # --- forward pass ---
    def masque(self, textes: list[str]) -> list[str]:
        """Masks several texts with a shared table, then checks the result.

        Arguments:
            textes: Texts of the same request that must share the same tokens.

        Returns:
            Masked texts in the same order. The same value receives the same token
            from one text to another.

        Raises:
            FuiteDetectee: If a verifiable-key format remains after the check.
        """
        for t in textes:
            self.reserves |= {_canon(m) for m in JETON.finditer(t)}
        entites = [self._avec_termes(t, self.det.detecte(t)) for t in textes]
        # Full names first, so that bare names can be attached afterward.
        noms = {t[e.debut:e.fin] for t, es in zip(textes, entites) for e in es if e.type == "PERSONNE"}
        ordre = sorted(noms, key=lambda v: (-len(v.split()), min((t.find(v) + i * 10**7) for i, t in enumerate(textes) if v in t)))
        for v in ordre:
            self._jeton("PERSONNE", v)
        sorties = []
        for t, es in zip(textes, entites):
            morceaux, pos = [], 0
            for e in es:
                morceaux += [t[pos:e.debut], self._jeton(e.type, t[e.debut:e.fin])]
                pos = e.fin
            sorties.append("".join(morceaux) + t[pos:])
        return self._second_passage(sorties)

    def _avec_termes(self, texte: str, entites: list[Entite]) -> list[Entite]:
        """Adds the terms designated by the user, where nothing is already masked."""
        if not self.termes:
            return entites
        ajouts = [Entite(*m.span(), "MASQUE", 120) for m in self.termes.finditer(texte)
                  if not any(m.start() < e.fin and e.debut < m.end() for e in entites)]
        return sorted(entites + ajouts, key=lambda e: e.debut)

    def _second_passage(self, sorties: list[str]) -> list[str]:
        """A value seen in one message is masked in all the others, then we check."""
        valeurs = sorted(((v, j) for j, v in self.valeur_de.items() if len(v) >= 3), key=lambda x: -len(x[0]))
        res = []
        for t in sorties:
            parts = re.split(r"(\[[^\[\]]{1,60}\])", t)
            for i in range(0, len(parts), 2):
                for v, j in valeurs:
                    if v in parts[i]:
                        sous = re.split(r"(\[[^\[\]]{1,60}\])", parts[i])
                        sous[::2] = [re.sub(rf"(?<!\w){re.escape(v)}(?!\w)", lambda _: j, s) for s in sous[::2]]
                        parts[i] = "".join(sous)
            res.append("".join(parts))
        self.controle(res)
        return res

    def controle(self, textes: list[str]) -> None:
        """Final barrier: verifiable-key formats must no longer appear."""
        restes = {e.type for t in textes for e in self.det.structurees(t) if e.priorite >= 90}
        if restes:
            raise FuiteDetectee(restes)

    # --- return pass ---
    def restaure(self, texte: str, json_: bool = False) -> str:
        """Replaces each token with its original value in a text.

        Arguments:
            texte: Model response possibly containing tokens.
            json_: Escapes the value for insertion into a JSON string.

        Returns:
            Restored text; unrecognized brackets remain unchanged.
        """

        def remplace(m):
            """Restores a recognized token and leaves other brackets intact."""
            valeur = self.valeur_de.get(_canon(m))
            if valeur is None:
                return m.group()
            return json.dumps(valeur, ensure_ascii=False)[1:-1] if json_ else valeur
        return JETON.sub(remplace, texte)


class RestaurationFlux:
    """Restores a response received in chunks, even if a token is split in two.

    Arguments:
        coffre: Vault containing the request mapping.
        json_: Indicates whether restored values must be escaped for JSON.
    """

    def __init__(self, coffre: Coffre, json_: bool = False):
        """Initializes the buffer of text waiting for a complete token."""
        self.coffre, self.json_, self.tampon = coffre, json_, ""

    def ajoute(self, morceau: str) -> str:
        """Adds a response chunk and restores the part that splits no token."""
        self.tampon += morceau
        i = self.tampon.rfind("[")
        coupe = i if i >= 0 and "]" not in self.tampon[i:] and len(self.tampon) - i <= LONGUEUR_MAX else len(self.tampon)
        pret, self.tampon = self.tampon[:coupe], self.tampon[coupe:]
        return self.coffre.restaure(pret, self.json_)

    def termine(self) -> str:
        """Flushes the remaining buffer at the end of the stream."""
        reste, self.tampon = self.tampon, ""
        return self.coffre.restaure(reste, self.json_)
