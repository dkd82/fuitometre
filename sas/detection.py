"""Détection des données à masquer : règles vérifiables et modèle de langue français.

Le détecteur combine des expressions régulières à clé vérifiable (NIR, IBAN,
Luhn), un pack de dictionnaires et de motifs YAML, des règles de repérage des
personnes adaptées au français et, s'il est installé, le modèle spaCy
``fr_core_news_md``. Les entités retenues sont ordonnées par priorité puis
fusionnées pour éviter les chevauchements.

Exemple :
    >>> detecteur = Detecteur("rh")
    >>> detecteur.detecte("Bonjour Marie Dupont")
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from .lexique import est_prenom, frequence

PACKS = Path(__file__).parent / "packs"


@dataclass(frozen=True)
class Entite:
    """Portion de texte reconnue comme donnée à masquer.

    Attributes :
        debut: Position de départ en caractères, incluse.
        fin: Position de fin en caractères, exclue.
        type: Type d'entité (``PERSONNE``, ``EMAIL``, ``IBAN``, etc.).
        priorite: Priorité de la règle ; plus elle est haute, plus la détection est sûre.
    """

    debut: int
    fin: int
    type: str
    priorite: int  # plus grand = plus sûr


# --- Contrôles de clé : ils évitent de masquer n'importe quelle suite de chiffres ---

def _chiffres(s: str) -> str:
    """Ne conserve que les chiffres d'une chaîne."""
    return re.sub(r"\D", "", s)


def nir_valide(s: str) -> bool:
    """Vérifie la longueur et la clé de contrôle d'un numéro de sécurité sociale."""
    b = re.sub(r"[\s.\-]", "", s).upper()
    if len(b) != 15:
        return False
    corps = b[:13].replace("2A", "19").replace("2B", "18")
    return corps.isdigit() and b[13:].isdigit() and 97 - int(corps) % 97 == int(b[13:])


def iban_valide(s: str) -> bool:
    """Vérifie la clé de contrôle modulo 97 d'un IBAN."""
    b = re.sub(r"\s", "", s).upper()
    if not 15 <= len(b) <= 34:
        return False
    return int("".join(str(int(c, 36)) for c in b[4:] + b[:4])) % 97 == 1


def luhn(s: str) -> bool:
    """Vérifie la somme de contrôle de Luhn, utilisée pour les SIRET et les cartes."""
    total = 0
    for i, c in enumerate(reversed(_chiffres(s))):
        n = int(c) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


MOIS = r"(?:janvier|février|fevrier|mars|avril|mai|juin|juillet|août|aout|septembre|octobre|novembre|décembre|decembre)"
DATE = rf"(?:\d{{1,2}}\s*[/.\-]\s*\d{{1,2}}\s*[/.\-]\s*\d{{2,4}}|\d{{1,2}}(?:er)?\s+{MOIS}\s+\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}})"
S = r"[ \u00a0\u202f.\-]?"

# (type, motif, contrôle, priorité). Si le motif a un groupe, seul le groupe est masqué.
REGLES = [
    ("EMAIL", re.compile(r"[\w.+\-]+\s?@\s?[\w\-]+(?:\.[\w\-]+)+"), None, 100),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:[ \u00a0]?[A-Z0-9]){11,30}\b"), iban_valide, 100),
    ("NIR", re.compile(rf"\b[12]{S}\d{{2}}{S}\d{{2}}{S}(?:\d{{2}}|2[AB]){S}\d{{3}}{S}\d{{3}}{S}\d{{2}}\b"), nir_valide, 100),
    # Numéro annoncé comme NIR mais clé fausse ou absente : on masque quand même.
    ("NIR", re.compile(r"(?i:s[ée]curit[ée] sociale|\bNIR|n° ?s[ée]cu)[^\d\n]{0,20}([12][\d \u00a0.\-]{11,24}\d)"), None, 99),
    ("TELEPHONE", re.compile(r"(?<![\d+])(?:(?:\+|00)\s?33\s?(?:\(0\)\s?)?|0)[1-9](?:[ \u00a0\u202f.\-/]?\d{2}){4}(?!\d)"), None, 90),
    ("SIRET", re.compile(r"\b\d{3}[ \u00a0]?\d{3}[ \u00a0]?\d{3}[ \u00a0]?\d{5}\b"), luhn, 80),
    ("CARTE", re.compile(r"\b(?:\d{4}[ \-]?){3}\d{4}\b"), luhn, 85),
    ("DATE_NAISSANCE", re.compile(rf"(?i:\bn[ée](?:\(e\)|e)?\s+le|date de naissance|naissance)\s*:?\s*(?:le\s+)?({DATE})", re.I), None, 95),
    ("ADRESSE", re.compile(
        r"\b\d{1,4}(?:\s?(?:bis|ter|quater))?\s*,?\s+(?i:rue|avenue|av\.|boulevard|bd|bld|place|chemin|allée|allee|impasse|route|quai|cours|square|passage|sentier|résidence|lotissement)\b[^\n,;.]{2,60}?"
        r"(?:\s*[,\n\-–]?\s*\d{5}\s+[A-ZÀ-Ý][\w'’À-ÿ]*(?:[ \-](?:[A-ZÀ-Ý][\w'’À-ÿ]*|sur|sous|en|lès|les|aux|la|le|de|du|\d{1,2}))*|(?=[\n,;.]|\s+(?:et|depuis|à|avec|pour|est)\b|$))"), None, 88),
    ("VILLE", re.compile(r"\b(\d{5}\s+[A-ZÀ-Ý][\w'’À-ÿ]+(?:[ \-](?:[A-ZÀ-Ý][\w'’À-ÿ]*|sur|sous|en|lès|les|aux|la|le|de|du))*)"), None, 60),
]

MAJ, MIN = "A-ZÀ-ÖØ-Þ", "a-zß-öø-ÿ"
MOT = rf"(?:[{MAJ}dl]['’])?[{MAJ}](?:[{MAJ}]+|[{MIN}]+(?:[{MAJ}][{MIN}]+)?)(?:[\-'’][{MAJ}]?[{MAJ}{MIN}]+)*"
PART = r"(?:de la|de|du|des|le|la|el|al|ben|ould|van|von|der|di|da|dos|d['’])"
ESP = r"[ \u00a0]"
NOM = rf"{MOT}(?:{ESP}(?:{PART}{ESP})?{MOT}){{0,3}}"
TITRE = re.compile(rf"\b(?:M\.|MM\.|Mr\.?|Mme\.?|Mlle\.?|Monsieur|Madame|Mademoiselle|Dr\.?|Docteur|Me|Maître){ESP}+((?:[{MAJ}]\.{ESP}?)?(?:{PART}{ESP})?{NOM})")
ETIQUETTE = re.compile(rf"(?i:\b(?:nom(?: et prénom| de naissance| d['’]usage| complet)?|prénoms?|salariée?|collaborat(?:eur|rice)|candidate?|manager|responsable(?: hiérarchique)?|signataire|destinataire|contact|interlocut(?:eur|rice)|remplaçante?|tutrice|tuteur|nom prénom))(?:\(e\))?{ESP}*[:=]{ESP}*((?:{PART}{ESP})?{NOM})")
SOUSSIGNE = re.compile(rf"(?i:soussignée?(?:\(e\))?)\s*,?\s*((?:{PART}{ESP})?{NOM})")
SALUTATION = re.compile(rf"(?i:\b(?:bonjour|bonsoir|salut|hello|coucou|chère?|merci)){ESP}+((?:{PART}{ESP})?{NOM})")
SIGNATURE = re.compile(rf"(?im:^{ESP}*(?:(?:bien |très )?cordialement|merci[^\n]{{0,30}}|cdt|bien à (?:vous|toi)|à bientôt|bonne (?:journée|soirée)|salutations[^\n]{{0,30}}|sincèrement)[,.! \u00a0]*\n\s*)((?:{PART}{ESP})?{NOM}){ESP}*(?:\n|$)")
LIGNE_FINALE = re.compile(rf"\n[ \u00a0]*\n[ \u00a0]*((?:{PART}{ESP})?{NOM})\s*$")
PARTICULE = {"le", "la", "de", "du", "des", "da", "di", "dos", "van", "von", "der", "el", "al", "ben", "ait", "aït", "ould", "d", "l"}
INITIALE = re.compile(rf"\b((?:[{MAJ}]\.[\- \u00a0]?){{1,2}}(?:{PART}{ESP})?{NOM})")
ENTETE_MAIL = re.compile(rf"(?im)^[ \u00a0>]*(?:de|à|a|cci?|from|to|expéditeur|destinataires?){ESP}*:{ESP}*([^\n<@;,\d]{{3,60}}?)[ \u00a0]*(?=<|;|,|$)")
APRES_DEUX_POINTS = re.compile(rf":{ESP}*((?:{PART}{ESP})?{NOM})")
COLONNE = re.compile(r"(?i)^(?:nom|prénom|prenom|salarié|collaborat|candidat|manager|responsable|signataire|contact)")
MOT_MIN = re.compile(rf"(?<![\w@.'’\-])[{MIN}][{MIN}\-'’]+(?![\w@])")
VOISIN = re.compile(rf"(?:,|{ESP}et|{ESP}ou){ESP}((?:{PART}{ESP})?{NOM})")
SALUT_MIN = re.compile(rf"(?i:\b(?:bonjour|bonsoir|salut|hello|coucou)){ESP}+([{MIN}][{MIN}\-]{{2,}})")
SUITE = re.compile(rf"(?:{ESP}(?:{PART}{ESP})?{MOT}){{1,3}}")

PRENOMS = set("""Marie Jean Pierre Michel André Philippe Alain Bernard Jacques Daniel Patrick Nicolas Christophe Laurent
Christine Monique Catherine Nathalie Isabelle Sylvie Françoise Martine Valérie Sandrine Stéphanie Véronique Sophie Céline
Julie Aurélie Émilie Camille Léa Manon Chloé Emma Inès Jade Louise Alice Lucie Clara Sarah Laura Pauline Marion Mathilde
Thomas Julien Alexandre Maxime Antoine Kevin Romain Guillaume Clément Lucas Hugo Louis Arthur Paul Victor Théo Nathan
Mohamed Ahmed Ali Karim Fatima Fatou Khadija Yasmine Aïcha Samira Nadia Leïla Omar Youssef Mehdi Rachid Moussa Mamadou
Amadou Ibrahima Aminata Mariama Awa David Olivier François Éric Frédéric Sébastien Stéphane Vincent Jérôme Fabrice Franck
Bruno Thierry Didier Pascal Gilles Yves Denis Serge Claude Dominique Hélène Anne Claire Caroline Élodie Delphine Virginie
Audrey Laetitia Mélanie Amandine Charlotte Juliette Margaux Eva Zoé Lina Benoît Cédric Damien Fabien Florian Gaël Grégory
Jérémy Jonathan Ludovic Mathieu Matthieu Quentin Rémi Simon Tristan Xavier Yann Brigitte Annie Jacqueline Colette""".split())

# Prénoms qui sont aussi des mots : ignorés quand ils sont écrits en minuscules.
AMBIGUS = {"Marie", "Pierre", "Claire", "Jade", "Eva", "Victor", "Marin", "Ali", "Awa"}

FONCTIONS = {"directeur", "directrice", "responsable", "service", "société", "contrat", "salarié", "salariée", "président",
             "présidente", "article", "objet", "entretien", "poste", "date", "adresse", "le", "la", "les", "un", "une", "ce",
             "cette", "vous", "nous", "votre", "notre", "il", "elle", "madame", "monsieur", "drh", "rh", "cdi", "cdd", "nom",
             "prénom", "service", "projet", "compte", "suite", "merci", "tél", "tel", "mail", "email", "iban", "nir", "bilan",
             "m", "mr", "mm", "mme", "mlle", "mademoiselle", "dr", "docteur", "me", "maître", "bonjour", "cher", "chère", "né", "née", "personne", "siret", "salaire", "fait",
             "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"}


@lru_cache(maxsize=1)
def _modele():
    """Charge spaCy s'il est installé. Sans lui, seules les règles s'appliquent."""
    try:
        import spacy
        return spacy.load("fr_core_news_md", disable=["parser", "lemmatizer", "attribute_ruler"])
    except (ImportError, OSError):
        return None


class Detecteur:
    """Détecteur de données personnelles chargé depuis un pack YAML.

    Arguments :
        pack: Nom du pack dans ``sas/packs`` ou chemin d'un fichier YAML.
        modele: Active le modèle spaCy s'il est installé.
    """

    def __init__(self, pack: str = "rh", modele: bool = True):
        """Charge le pack, compile ses motifs et initialise le modèle si disponible."""
        chemin = Path(pack) if pack.endswith((".yaml", ".yml")) else PACKS / f"{pack}.yaml"
        conf = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
        self.pack = conf.get("nom", pack)
        self.exclus = {x.casefold() for x in conf.get("jamais_masquer") or []}
        self.regles = list(REGLES)
        for typ, termes in (conf.get("dictionnaire") or {}).items():
            for t in termes:
                self.regles.append((typ, re.compile(rf"(?<!\w){re.escape(t)}(?!\w)", re.I), None, 110))
        for typ, motifs in (conf.get("motifs") or {}).items():
            for m in motifs:
                self.regles.append((typ, re.compile(m), None, 97))
        self.nlp = _modele() if modele else None

    @property
    def mode(self) -> str:
        """Description lisible du mode de détection actif."""
        return "règles + modèle français" if self.nlp else "règles seules"

    # --- personnes ---
    def _nettoie(self, texte: str, d: int, f: int, sur: bool = False):
        """Retire des bords les mots qui ne sont pas des noms."""
        mots = [(m.start() + d, m.end() + d) for m in re.finditer(r"[^\s,;:()]+", texte[d:f])]

        def inutile(a, b):
            """Indique si un mot aux bords n'a pas sa place dans un nom de personne."""
            w = texte[a:b].strip(".").casefold()
            if sur and w in PARTICULE and len(mots) > 1:
                return False
            return w in FONCTIONS or w in self.exclus or not texte[a:b][0].isalpha()
        minuscules = texte[d:f].islower()

        def bas(m):
            """Indique si un mot est en minuscules alors que le texte d'origine est en majuscules."""
            return not minuscules and not re.search(rf"[{MAJ}]", texte[slice(*m)])
        while mots and (inutile(*mots[0]) or bas(mots[0]) and len(mots) == 1):
            mots.pop(0)
        while mots and (inutile(*mots[-1]) or bas(mots[-1])):
            mots.pop()
        if not mots:
            return None
        d, f = mots[0][0], mots[-1][1]
        while f > d and not texte[f - 1].isalnum():
            f -= 1
        if f - d < 2 or texte[d:f].casefold() in self.exclus or any(c.isdigit() for c in texte[d:f]):
            return None
        return d, f

    def _personnes(self, texte: str) -> list[Entite]:
        """Repère les noms de personnes par règles contextuelles, prénoms connus et modèle spaCy."""
        spans: list[tuple[int, int, int]] = []
        for motif, prio in ((TITRE, 75), (ETIQUETTE, 74), (SOUSSIGNE, 74), (SALUTATION, 72), (SIGNATURE, 72), (LIGNE_FINALE, 71)):
            spans += [(*m.span(1), prio) for m in motif.finditer(texte)]
        spans += [(*m.span(1), 73) for m in INITIALE.finditer(texte)]
        spans += self._colonnes(texte)
        for m in ENTETE_MAIL.finditer(texte):
            if len(m.group(1).split()) <= 4 and all(frequence(w) < 5.5 for w in m.group(1).split() if w.casefold() not in PARTICULE):
                spans.append((*m.span(1), 73))
        # Prénom connu : « Fleur Boucher », ou « Fleur » avec majuscule en milieu de phrase.
        for m in re.finditer(rf"(?<![\w@.]){NOM}", texte):
            mots = re.split(r"[ \u00a0]", m.group())
            noms = [w for w in mots if est_prenom(w) and w.casefold() not in FONCTIONS | self.exclus]
            if not noms:
                continue
            milieu = re.search(rf"(?:[{MIN},:][ \u00a0]+|\()$", texte[max(0, m.start() - 3):m.start()])
            sur = any(w in PRENOMS or w.capitalize() in PRENOMS or frequence(w) < 3.5 for w in noms)
            if sur or milieu or (len(mots) > 1 and any(frequence(w) < 4.5 for w in mots)):
                spans.append((*m.span(), 70))
        # Libellé quelconque suivi d'un nom : « Convoqué : LORIS BERGER ».
        for m in APRES_DEUX_POINTS.finditer(texte):
            mots = [w for w in re.split(r"[ \u00a0]", m.group(1)) if w.casefold() not in PARTICULE]
            if mots and min(map(frequence, mots)) < (3.3 if len(mots) > 1 else 2.6) and not any(w.casefold() in self.exclus for w in mots):
                spans.append((*m.span(1), 69))
        spans += self._minuscules(texte)
        if self.nlp:
            for e in self.nlp(texte).ents:
                if e.label_ == "PER":
                    spans.append((e.start_char, e.end_char, 50))
        res = []
        for d, f, p in spans:
            for a, b in self._coupe_lignes(texte, d, f):
                if p == 50 and not self._plausible(texte, a, b):
                    continue
                if (n := self._nettoie(texte, a, b, p >= 70)):
                    a, b = n
                    # Le nom continue souvent après ce que le modèle a vu : « Karim » + « Le Goff ».
                    if p < 70 and (m := SUITE.match(texte, b)):
                        a, b = self._nettoie(texte, a, m.end(), True) or n
                    res.append(Entite(a, b, "PERSONNE", p))
        # Énumérations : « Rose, Sékou et Okafor ».
        for e in res:  # la liste s'allonge pendant le parcours, pour suivre toute l'énumération
            if (m := VOISIN.match(texte, e.fin)) and (n := self._nettoie(texte, *m.span(1), True)):
                if min(map(frequence, texte[slice(*n)].split())) < 3.6 and not any(x.debut <= n[0] and n[1] <= x.fin for x in res):
                    res.append(Entite(*n, "PERSONNE", 60))
        return res

    def _plausible(self, texte: str, d: int, f: int) -> bool:
        """Écarte les mots courants pris pour des noms, comme « Candidature » en début de ligne."""
        mots = [w for w in re.findall(r"[\w'’\-]+", texte[d:f]) if w.casefold() not in PARTICULE]
        if any(est_prenom(w) for w in mots):
            return True
        if len(mots) > 1:
            return min(map(frequence, mots)) < 3.3
        debut_phrase = not re.search(r"[\w,][ \u00a0]+$", texte[max(0, d - 3):d])
        return bool(mots) and frequence(mots[0]) < (2.0 if debut_phrase else 3.6)

    @staticmethod
    def _colonnes(texte: str) -> list[tuple[int, int, int]]:
        """Tableaux : masque les colonnes dont l'en-tête annonce un nom."""
        res, pos, cols, sep = [], 0, [], ""
        for ligne in texte.split("\n"):
            if cols and ligne.count(sep) >= max(cols):
                p = pos
                for i, c in enumerate(ligne.split(sep)):
                    if i in cols and re.search(rf"[{MAJ}{MIN}]{{2}}", c):
                        a = p + len(c) - len(c.lstrip())
                        res.append((a, a + len(c.strip()), 74))
                    p += len(c) + 1
            else:
                cols = []
                for s in ";|\t":
                    cases = [c.strip() for c in ligne.split(s)]
                    if len(cases) > 1 and (cols := [i for i, c in enumerate(cases) if COLONNE.match(c)]):
                        sep = s
                        break
            pos += len(ligne) + 1
        return res

    @staticmethod
    def _minuscules(texte: str) -> list[tuple[int, int, int]]:
        """Messages écrits sans majuscules : « salut loris, vu avec sékou koné »."""
        res = []
        mots = list(MOT_MIN.finditer(texte))
        for i, m in enumerate(mots):
            w = m.group()
            nom_suit = i + 1 < len(mots) and frequence(mots[i + 1].group()) < 3.0 and texte[m.end():mots[i + 1].start()] == " " \
                or i + 2 < len(mots) and mots[i + 1].group() in PARTICULE and frequence(mots[i + 2].group()) < 3.6
            if est_prenom(w) and (frequence(w) < 3.0 or nom_suit and frequence(w) < 5 or w.capitalize() in PRENOMS and w.capitalize() not in AMBIGUS):
                f = m.end()
                for s in mots[i + 1:i + 4]:
                    if not re.fullmatch(rf"{ESP}(?:{PART}{ESP})?", texte[f:s.start()]) or frequence(s.group()) >= 3.6 and s.group() not in PARTICULE:
                        break
                    f = s.end()
                res.append((m.start(), f, 65))
        res += [(*m.span(1), 72) for m in SALUT_MIN.finditer(texte) if est_prenom(m.group(1)) and frequence(m.group(1)) < 5.5]
        return res

    @staticmethod
    def _coupe_lignes(texte, d, f):
        """Découpe un intervalle aux séparateurs de lignes, de colonnes et de parenthèses."""
        return [(m.start() + d, m.end() + d) for m in re.finditer(r"[^\n:;|()<>/]+", texte[d:f])]

    def _propage(self, texte: str, personnes: list[Entite]) -> list[Entite]:
        """Un nom repéré une fois est masqué partout, même seul ou en majuscules."""
        parties, courts = set(), set()
        for e in personnes:
            mots = re.split(r"[ \u00a0]", texte[e.debut:e.fin])
            parties |= {" ".join(mots[i:]) for i, w in enumerate(mots[:-1]) if w.casefold() in PARTICULE}
            for w in mots:
                if len(w) >= 3 and (w[0].isupper() or frequence(w) < 3.6) and w.casefold() not in FONCTIONS | self.exclus:
                    parties.add(w)
                elif len(w) == 2 and len(mots) > 1 and w[0].isupper() and w.casefold() not in PARTICULE | FONCTIONS:
                    courts |= {w.capitalize(), w.upper()}
        for m in re.finditer(r"([\w\-]+)\.([\w\-]+)@", texte):  # prenom.nom@...
            parties |= {w for w in m.groups() if len(w) >= 3 and w.isalpha() and w.casefold() not in FONCTIONS}
        res = []
        if parties:
            alt = "|".join(re.escape(p) for p in sorted(parties, key=len, reverse=True))
            res = [Entite(*m.span(), "PERSONNE", 76 if " " in m.group() else 40) for m in re.finditer(rf"(?<![\w@])(?:{alt})(?![\w@])", texte, re.I)
                   if m.group()[0].isupper() or " " in m.group() or frequence(m.group()) < 3.6]
        if courts:  # « Li », « Bo » : casse exacte, pour ne pas toucher aux mots ordinaires
            res += [Entite(*m.span(), "PERSONNE", 40) for m in re.finditer(rf"(?<![\w@])(?:{'|'.join(courts)})(?![\w@'’])", texte)]
        return res

    # --- ensemble ---
    def structurees(self, texte: str) -> list[Entite]:
        """Applique les règles structurées (e-mail, IBAN, NIR, téléphone, adresse, etc.)."""
        res = []
        for typ, motif, controle, prio in self.regles:
            for m in motif.finditer(texte):
                g = 1 if motif.groups else 0
                if m.group(g) and (controle is None or controle(m.group(g))):
                    res.append(Entite(*m.span(g), typ, prio))
        return res

    def doutes(self, masque: str) -> list[str]:
        """Mots restés en clair qui pourraient être des noms : prénoms possibles et mots très rares."""
        reste = re.sub(r"\[[^\[\]\n]{1,60}\]", " ", masque)
        vus = {}
        for m in re.finditer(rf"(?<![\w@.])[{MAJ}{MIN}][{MAJ}{MIN}'’\-]{{2,}}(?![\w@])", reste):
            w = m.group()
            if w.casefold() in FONCTIONS or any(w.casefold() in x.split() for x in self.exclus):
                continue
            f, avant = frequence(w), reste[max(0, m.start() - 12):m.start()]
            if w[0].isupper():
                # Majuscule en milieu de phrase, ou seul mot d'une case de tableau ou d'une ligne de liste.
                milieu = re.search(rf"[{MIN},][ \u00a0]+$", avant)
                isole = re.search(r"(?:^|[:;|(\n\-\t])[ \u00a0]*$", avant) and re.match(rf"[ \u00a0]*(?:$|[;|(\n\t,.])", reste[m.end():])
                suspect = est_prenom(w) or f < (4.4 if milieu or isole else 2.4)
            else:
                # Nom sans article après une préposition : « vu avec perle ».
                direct = re.search(r"(?i)(?:\b(?:avec|salut|hello|bonjour|chez|voir|merci))[ \u00a0]+$", avant)
                suspect = est_prenom(w) and f < 5 or f < (4.6 if direct else 2.0)
            if suspect:
                vus.setdefault(w.casefold(), w)
        return list(vus.values())

    def detecte(self, texte: str) -> list[Entite]:
        """Détecte toutes les entités d'un texte, sans chevauchement.

        Les règles structurées et les personnes sont fusionnées par priorité,
        les chevauchements sont résolus en conservant la couverture la plus large,
        puis les noms adjacents sont réunis en une seule entité.

        Arguments :
            texte: Texte brut à analyser.

        Retours :
            Entités triées par position croissante.
        """
        pers = self._personnes(texte)
        toutes = self.structurees(texte) + pers + self._propage(texte, pers)
        toutes.sort(key=lambda e: (-e.priorite, -(e.fin - e.debut), e.debut))
        gardees: list[Entite] = []
        for e in toutes:
            conflits = [g for g in gardees if e.debut < g.fin and g.debut < e.fin]
            if not conflits:
                gardees.append(e)
                continue
            # Chevauchement : on masque aussi ce qui dépasse, jamais l'inverse.
            pos = e.debut
            for g in sorted(conflits, key=lambda x: x.debut) + [Entite(e.fin, e.fin, "", 0)]:
                a, b = pos, min(g.debut, e.fin)
                pos = max(pos, g.fin)
                while a < b and not texte[a].isalnum():
                    a += 1
                while b > a and not texte[b - 1].isalnum():
                    b -= 1
                if e.type == "PERSONNE" and e.priorite <= 70 and not self._plausible(texte, a, b):
                    continue
                if b - a >= 2 and any(c.isupper() for c in texte[a:b]):
                    gardees.append(Entite(a, b, e.type, e.priorite))
        gardees.sort(key=lambda e: e.debut)
        fusion: list[Entite] = []  # « Aïssatou » + « N'Diaye » = une seule personne
        for e in gardees:
            p = fusion[-1] if fusion else None
            if p and p.type == e.type == "PERSONNE" and texte[p.fin:e.debut] in (" ", "\u00a0"):
                fusion[-1] = Entite(p.debut, e.fin, "PERSONNE", max(p.priorite, e.priorite))
            else:
                fusion.append(e)
        return fusion
