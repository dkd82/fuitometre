"""Coffre : table de correspondance d'une seule requête, gardée en mémoire puis jetée.

Le coffre attribue des jetons stables (par exemple ``[PERSONNE_1]``) aux valeurs
détectées, remplace ces valeurs dans les textes envoyés au modèle, puis restaure
les valeurs d'origine dans la réponse. Deux passages contrôlent que rien ne
subsiste : propagation d'une valeur connue aux autres messages et vérification
finale des formats à clé vérifiable.

Exemple :
    >>> coffre = Coffre(Detecteur("rh"))
    >>> masque = coffre.masque(["Bonjour Marie Dupont"])[0]
    >>> coffre.restaure(masque) == "Bonjour Marie Dupont"
    True
"""
from __future__ import annotations

import json
import re

from .detection import Detecteur, Entite

# Tolère les petites déformations des LLM : [personne 1], [ PERSONNE-1 ], **[PERSONNE\_1]**
JETON = re.compile(r"\[\s*([A-Za-zÀ-ÿ]+(?:(?:\\?_|[\s\-])[A-Za-zÀ-ÿ]+)*)\s*(?:\\?_|[\s\-])\s*(\d+)((?:(?:\\?_|[\s\-])(?:NOM|PRENOM|PRÉNOM|V\d+))*)\s*\]", re.I)
LONGUEUR_MAX = 60


class FuiteDetectee(Exception):
    """Une donnée d'origine subsiste dans le texte masqué : rien ne doit partir."""

    def __init__(self, types):
        """Mémorise les types de données encore visibles dans le texte masqué."""
        self.types = sorted(types)
        super().__init__(", ".join(self.types))


def _canon(m: re.Match) -> str:
    """Normalise un jeton reconnu : casse, séparateurs et suffixe ``PRENOM``/``NOM``."""
    base = re.sub(r"\\?_|[\s\-]+", "_", m.group(1)).upper()
    suffixe = re.sub(r"\\?_|[\s\-]+", "_", m.group(3)).upper().replace("É", "E")
    return f"[{base}_{int(m.group(2))}{suffixe}]"


class Coffre:
    """Table de correspondance réversible valable pour une seule requête.

    Arguments :
        detecteur: Détecteur chargé de repérer les données à masquer.
        termes: Termes supplémentaires à masquer où ils apparaissent.
    """

    def __init__(self, detecteur: Detecteur, termes: list[str] = ()):
        """Prépare les compteurs, les réserves de jetons et le motif des termes imposés."""
        self.det = detecteur
        propres = sorted({t.strip() for t in termes if t.strip()}, key=len, reverse=True)
        self.termes = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, propres))})(?!\w)", re.I) if propres else None
        self.jeton_de: dict[tuple[str, str], str] = {}
        self.valeur_de: dict[str, str] = {}
        self.compteurs: dict[str, int] = {}
        self.personnes: list[tuple[int, list[str]]] = []  # (numéro, mots du nom)
        self.reserves: set[str] = set()

    # --- attribution des jetons ---
    def _numero(self, typ: str) -> int:
        """Renvoie le prochain numéro libre pour un type de jeton donné."""
        while True:
            self.compteurs[typ] = n = self.compteurs.get(typ, 0) + 1
            if f"[{typ}_{n}]" not in self.reserves:
                return n

    def _enregistre(self, typ: str, valeur: str, jeton: str) -> str:
        """Associe une valeur à un jeton en évitant les collisions avec le texte source."""
        libre, v = jeton, 2
        while libre in self.valeur_de or libre in self.reserves:
            libre = f"{jeton[:-1]}_V{v}]"
            v += 1
        self.jeton_de[typ, valeur] = libre
        self.valeur_de[libre] = valeur
        return libre

    def _jeton(self, typ: str, valeur: str) -> str:
        """Renvoie le jeton d'une valeur, en rattachant les noms seuls aux personnes connues."""
        if (typ, valeur) in self.jeton_de:
            return self.jeton_de[typ, valeur]
        if typ != "PERSONNE":
            return self._enregistre(typ, valeur, f"[{typ}_{self._numero(typ)}]")
        mots = [w.casefold() for w in re.split(r"[ \u00a0]+", valeur)]
        # « Dupont » après « Marie Dupont » : même personne, seulement s'il n'y a pas d'ambiguïté.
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

    # --- aller ---
    def masque(self, textes: list[str]) -> list[str]:
        """Masque plusieurs textes avec une table commune, puis contrôle le résultat.

        Arguments :
            textes: Textes d'une même requête qui doivent partager les mêmes jetons.

        Retours :
            Textes masqués dans le même ordre. Une même valeur reçoit le même jeton
            d'un texte à l'autre.

        Lève :
            FuiteDetectee: Si un format à clé vérifiable subsiste après contrôle.
        """
        for t in textes:
            self.reserves |= {_canon(m) for m in JETON.finditer(t)}
        entites = [self._avec_termes(t, self.det.detecte(t)) for t in textes]
        # Noms complets d'abord, pour rattacher ensuite les noms seuls.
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
        """Ajoute les termes désignés par l'utilisateur, là où rien n'est déjà masqué."""
        if not self.termes:
            return entites
        ajouts = [Entite(*m.span(), "MASQUE", 120) for m in self.termes.finditer(texte)
                  if not any(m.start() < e.fin and e.debut < m.end() for e in entites)]
        return sorted(entites + ajouts, key=lambda e: e.debut)

    def _second_passage(self, sorties: list[str]) -> list[str]:
        """Une valeur vue dans un message est masquée dans tous les autres, puis on contrôle."""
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
        """Dernier barrage : les formats à clé vérifiable ne doivent plus apparaître."""
        restes = {e.type for t in textes for e in self.det.structurees(t) if e.priorite >= 90}
        if restes:
            raise FuiteDetectee(restes)

    # --- retour ---
    def restaure(self, texte: str, json_: bool = False) -> str:
        """Remplace chaque jeton par sa valeur d'origine dans un texte.

        Arguments :
            texte: Réponse du modèle contenant éventuellement des jetons.
            json_: Échappe la valeur pour une insertion dans une chaîne JSON.

        Retours :
            Texte restauré ; les crochets non reconnus restent inchangés.
        """

        def remplace(m):
            """Restaure un jeton reconnu et laisse les autres crochets intacts."""
            valeur = self.valeur_de.get(_canon(m))
            if valeur is None:
                return m.group()
            return json.dumps(valeur, ensure_ascii=False)[1:-1] if json_ else valeur
        return JETON.sub(remplace, texte)


class RestaurationFlux:
    """Restaure une réponse reçue par morceaux, même si un jeton est coupé en deux.

    Arguments :
        coffre: Coffre contenant la correspondance de la requête.
        json_: Indique si les valeurs restaurées sont à échapper pour du JSON.
    """

    def __init__(self, coffre: Coffre, json_: bool = False):
        """Initialise le tampon de texte en attente d'un jeton complet."""
        self.coffre, self.json_, self.tampon = coffre, json_, ""

    def ajoute(self, morceau: str) -> str:
        """Ajoute un morceau de réponse et restaure la partie qui ne coupe aucun jeton."""
        self.tampon += morceau
        i = self.tampon.rfind("[")
        coupe = i if i >= 0 and "]" not in self.tampon[i:] and len(self.tampon) - i <= LONGUEUR_MAX else len(self.tampon)
        pret, self.tampon = self.tampon[:coupe], self.tampon[coupe:]
        return self.coffre.restaure(pret, self.json_)

    def termine(self) -> str:
        """Vide le tampon restant à la fin du flux."""
        reste, self.tampon = self.tampon, ""
        return self.coffre.restaure(reste, self.json_)
