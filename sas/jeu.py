"""Documents RH fictifs, annotés automatiquement.

Chaque jeu est construit à partir de modèles de courriers, de messages et de
tableaux, où les données personnelles sont remplacées par des valeurs générées.
Les positions des entités sont calculées pendant le remplissage, puis légèrement
bruitées pour imiter une saisie rapide.

« mise_au_point », « controle » (ancien contrôle de la 0.1) et « difficile »
servent au réglage. « controle_2 » a été écrit avant les corrections de la 0.2
et ne sert qu'à mesurer.

Exemple :
    >>> docs = genere("controle_2", 20)
"""
from __future__ import annotations

import random
import re

NOMS = {
    "mise_au_point": (
        ["Marie", "Karim", "Solène", "Thibault", "Aïcha", "Gwenaëlle", "Jean-Marc", "Priya", "Nolwenn", "Bakary", "Élise", "Tomasz"],
        ["Dupont", "Le Goff", "Benali", "Vautrin", "de La Tour", "Nguyen", "Petit", "Garnier-Roux", "Diallo", "Kowalski", "Boulanger", "Da Silva"]),
    "controle": (
        ["Capucine", "Idrissa", "Maëlys", "Anne-Laure", "Ousmane", "Björn", "Hortense", "Tiphaine", "Rayan", "Yusuf", "Léopoldine",
         "Claire", "Philippe", "Nadia", "Zhen", "Côme", "Fleur", "Aymeric", "Oumou", "Ewan"],
        ["Marchand", "Le Bihan", "N'Guessan", "Lefèvre-Morin", "Boucher", "Traoré", "Ait Ahmed", "Blanc", "O'Connor", "Haddad",
         "de Kermadec", "Roussel", "Li", "Ferreira Lopes", "Charpentier", "Van Damme", "Sow", "Tessier", "Fontaine", "Mercier"]),
}

NOMS["difficile"] = (
    ["Rose", "Aurore", "Ibrahim", "Gaëtane", "Loris", "Xiu", "Jean-Yves", "Violette", "Sékou", "Agnieszka", "Marin", "Eulalie"],
    ["Roche", "Leroy", "de Villiers", "Koné", "Le Floch", "Dos Santos", "Berger", "Okafor", "D'Angelo", "Meunier", "Lambert-Diaz", "Tran"])
NOMS["controle_2"] = (
    ["Perle", "Abdoulaye", "Clémence", "Prune", "Marc-Antoine", "Ilyès", "Sixtine", "Olga", "Kévin", "Fanta", "Jade", "Enguerrand",
     "Shirin", "Maïwenn", "Pacôme", "Lucienne", "Dragan", "Olive", "Hamza", "Bérengère", "Mei", "Joël", "Assia", "Tugdual"],
    ["Lebrun", "Le Quéré", "N'Dour", "Chevalier", "du Plessis", "Bensaïd", "Moulin", "Szymanski", "Dos Reis", "Fabre-Lacroix", "Pham",
     "Berthelot", "L'Hermitte", "Camara", "Vidal", "El Mansouri", "Forestier", "Keller", "de Montaigu", "Rey", "Boulay", "Ivanović", "Lacaze", "Prigent"])

MODELES = {
    "difficile": [
        "de: {B.min}\na: {A.min}\n\nsalut {A.pmin}, {C.min} est malade aujourd'hui, tu peux prendre son rdv ? son num {TELEPHONE}\nmerci",
        "Matricule;Nom;Prénom;Email\n{MATRICULE};{A.nom};{A.prenom};{EMAIL}\n;{B.nom};{B.prenom};\n;{C.nom};{C.prenom};",
        "COMPTE RENDU DISCIPLINAIRE\n\nSALARIÉ CONVOQUÉ : {A.maj}\nASSISTÉ PAR : {B.maj}\n\nM. {A.nom} reconnaît les faits. {B.init} demande un délai.",
        "Télétravail : règles applicables\n\nCollaborateurs concernés : tous les salariés en CDI. Demande à déposer dans Teams. Formation obligatoire le lundi. Candidature interne possible.",
        "Planning semaine 12\n- Lundi : {A.prenom} et {B.prenom}\n- Mardi : {C.prenom} (remplace {A.prenom})\n- Mercredi : {B.nom}\n\nValidé par {C.init}",
    ],
    "controle_2": [
        "{A.nom} {A.prenom} et {B.nom} {B.prenom} ont signé l'avenant. {C.nom} {C.prenom} refuse. Prévoir une relance avant la clôture de la paie.",
        "hello {A.pmin}, tu as vu le mail de {B.min} ? elle veut poser 3 semaines en aout. je vois ca avec {C.pmin} et je te rappelle au {TELEPHONE}",
        "Employé | Manager | Échéance\n{A} | {B} | 30/09/2026\n{C} | {B} | 15/10/2026\n\nPériode d'essai : prolonger {C.prenom}, confirmer {A.prenom}.",
        "De : {A} <{EMAIL}>\nÀ : {B}\nCc : {C}\nObjet : Re: mutation\n\n{B.prenom},\n\nJe confirme mon accord pour Lille. Mon adresse actuelle : {ADRESSE}.\n\nBien cordialement,\n{A}",
        "PROCÈS-VERBAL DE CARENCE\n\nSECRÉTAIRE DE SÉANCE : {A.maj}\nABSENTS EXCUSÉS : {B.maj}, {C.maj}\n\nAucun candidat ne s'est présenté au second tour.",
        "Fiche de poste\n\nIntitulé : Technicien de maintenance\nRattachement : Direction industrielle\nMissions : Diagnostic, réparation, reporting. Compétences : Automatisme, Anglais technique. Avantages : Mutuelle, Tickets restaurant.",
        "Enquête interne, témoignage de {A.init}\n\nSelon {A.nom}, les propos visaient {B}. {C}, présent ce jour-là, confirme. {B.prenom} a depuis demandé sa mobilité et consulté le médecin du travail.",
        "Demande d'acompte\n\nBénéficiaire : {A}\nNuméro de sécurité sociale : {NIR}\nCompte à créditer : {IBAN}\nMontant : 400 euros\nAccord de {B.init} le 12/11/2026",
        "Note de service\n\nLes entretiens professionnels se tiendront en janvier. Chaque responsable prépare la grille Compétences et la remet au service Formation. Contact : la boîte générique du service.",
        "Bilan du tutorat. Tuteur : {A}. Alternante : {B}, née le {DATE_NAISSANCE}. Points forts : Rigueur, Autonomie. {B.prenom} souhaite rester ; {A.prenom} y est favorable. Copie à {C}.",
    ],
    "mise_au_point": [
        "Objet : avertissement\n\nMadame, Monsieur {A.nom},\n\nMalgré nos échanges du 12 mai, {A} (matricule {MATRICULE}) a été absent à trois reprises. {A.prenom} n'a pas répondu à nos appels au {TELEPHONE}.\n\n{B}\nResponsable RH",
        "Nom : {A.nom}\nPrénom : {A.prenom}\nNé(e) le : {DATE_NAISSANCE}\nN° sécurité sociale : {NIR}\nAdresse : {ADRESSE}\nTél : {TELEPHONE}\nMail : {EMAIL}\nIBAN : {IBAN}\nPersonne à prévenir : {B}",
        "Bonjour {A.prenom},\n\nPeux-tu envoyer le contrat de {B} avant vendredi ? Son mail : {EMAIL}. Il commence le 3 juin sur Excel et Power BI.\n\nMerci,\n{C.prenom}",
        "Compte rendu du CSE\n\nPrésents : {A}, {B}, {C}.\nM. {B.nom} alerte sur la charge de travail. {A.prenom} propose un audit. Le SIRET de l'établissement est {SIRET}.",
        "CONTRAT DE TRAVAIL\n\nEntre la société et {A}, né le {DATE_NAISSANCE}, demeurant {ADRESSE}, immatriculé à la sécurité sociale sous le numéro {NIR}, il est convenu ce qui suit. Salaire : 38 000 euros bruts.",
    ],
    "controle": [
        "Salut {A.prenom}, j'ai eu {B} au téléphone ce matin. {B.prenom} hésite entre notre offre et celle d'un concurrent. Rappelle au {TELEPHONE} stp, ou écris à {EMAIL}.\n\n{C.prenom}",
        "Évaluation annuelle 2026\n\nCollaboratrice : {A}\nÉvaluateur : {B}\n\n{A.prenom} a dépassé ses objectifs. {B.nom} recommande un passage cadre. À noter : un conflit avec {C}, en cours de médiation.",
        "Attestation\n\nJe soussignée {A}, directrice des ressources humaines, certifie que {B}, née le {DATE_NAISSANCE} et domiciliée {ADRESSE}, est employée depuis le 1er septembre 2019 en CDI.\n\nFait à Nantes, {A}",
        "Changement de RIB\n\nMerci de verser désormais mon salaire sur {IBAN}. Mon ancien compte est clos. Mon numéro de sécu reste {NIR}.\n\n{A}\n{TELEPHONE}",
        "Candidature reçue : {A}\nProfil : 8 ans d'expérience, Java, Kubernetes, anglais courant.\nCoordonnées : {EMAIL} / {TELEPHONE} / {ADRESSE}\nAvis de {B} : très bon échange, mais {A.nom} demande 62 k.\nSuite : entretien avec {C} mardi.",
        "Suite à l'accident du 4 mars, {A} est en arrêt. {B}, qui le remplace, n'a pas l'habilitation. Voir avec {C.prenom} {C.nom} pour la déclaration. Dossier {MATRICULE}.",
        "Liste des participants à la formation Python\n1. {A}\n2. {B}\n3. {C}\n\nConvocations envoyées. {B.prenom} viendra en retard.",
        "Rupture conventionnelle\n\nEntre l'employeur (SIRET {SIRET}) et {A}, matricule {MATRICULE}, né le {DATE_NAISSANCE}. Assistait le salarié : {B}, délégué syndical. L'indemnité est fixée à 14 500 euros.",
    ],
}


FORMATS = {"controle_2": ["Phrase « Nom Prénom »", "Message sans majuscules", "Tableau", "Email avec en-têtes", "Noms en capitales",
                          "Fiche de poste, sans donnée", "Témoignage", "Formulaire", "Note de service, sans donnée", "Bilan rédigé"]}


def _iban(r):
    """Génère un IBAN français fictif avec une clé valide, espacé ou non."""
    bban = "".join(r.choice("0123456789") for _ in range(23))
    cle = 98 - int(bban + "152700") % 97
    brut = f"FR{cle:02d}{bban}"
    return r.choice([brut, " ".join(brut[i:i + 4] for i in range(0, 27, 4))])


def _nir(r):
    """Génère un numéro de sécurité sociale fictif avec une clé valide."""
    c = f"{r.choice('12')}{r.randint(60, 99):02d}{r.randint(1, 12):02d}{r.randint(10, 95):02d}{r.randint(1, 990):03d}{r.randint(1, 999):03d}"
    s = f"{c}{97 - int(c) % 97:02d}"
    return r.choice([s, f"{s[0]} {s[1:3]} {s[3:5]} {s[5:7]} {s[7:10]} {s[10:13]} {s[13:]}"])


def _siret(r):
    """Génère un SIRET fictif dont la clé de Luhn est valide."""
    b = "".join(r.choice("0123456789") for _ in range(13))
    from .detection import luhn
    s = next(b + c for c in "0123456789" if luhn(b + c))
    return r.choice([s, f"{s[:3]} {s[3:6]} {s[6:9]} {s[9:]}"])


def _valeurs(r, jeu):
    """Tire les valeurs fictives d'un document et associe chaque clé de modèle à son type."""
    prenoms, noms = NOMS[jeu]
    v = {}
    for lettre, p, n in zip("ABC", r.sample(prenoms, 3), r.sample(noms, 3)):
        n2 = n.upper() if r.random() < .25 else n
        v |= {lettre: ("PERSONNE", f"{p} {n2}"), f"{lettre}.prenom": ("PERSONNE", p), f"{lettre}.nom": ("PERSONNE", n2),
              f"{lettre}.min": ("PERSONNE", f"{p} {n}".lower()), f"{lettre}.pmin": ("PERSONNE", p.lower()),
              f"{lettre}.maj": ("PERSONNE", f"{p} {n}".upper()), f"{lettre}.init": ("PERSONNE", f"{p[0]}. {n2}")}
    tel = f"0{r.choice('123679')}" + "".join(f"{r.randint(0, 99):02d}" for _ in range(4))
    paires = [tel[i:i + 2] for i in range(0, 10, 2)]
    j, m, a = r.randint(1, 28), r.randint(1, 12), r.randint(1960, 2004)
    mois = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
    mail = re.sub(r"[^a-z.]", "", v["B"][1].lower().replace("é", "e").replace("ï", "i").replace("ë", "e").replace("è", "e").replace(" ", ".", 1))
    v |= {
        "TELEPHONE": ("TELEPHONE", r.choice([tel, " ".join(paires), ".".join(paires), "+33 " + " ".join([paires[0][1]] + paires[1:])])),
        "EMAIL": ("EMAIL", f"{mail}@{r.choice(['exemple.fr', 'courriel.example', 'mail.example.org'])}"),
        "IBAN": ("IBAN", _iban(r)), "NIR": ("NIR", _nir(r)), "SIRET": ("SIRET", _siret(r)),
        "MATRICULE": ("MATRICULE", f"MAT-{r.randint(10000, 99999)}"),
        "DATE_NAISSANCE": ("DATE_NAISSANCE", r.choice([f"{j:02d}/{m:02d}/{a}", f"{j} {mois[m - 1]} {a}"])),
        "ADRESSE": ("ADRESSE", f"{r.randint(1, 180)} {r.choice(['rue Victor Hugo', 'avenue des Tilleuls', 'bis chemin du Moulin', 'place de la Gare', 'allée des Cerisiers'])}, "
                               f"{r.choice(['44000 Nantes', '69003 Lyon', '35400 Saint-Malo', '13100 Aix-en-Provence', '92130 Issy-les-Moulineaux'])}"),
    }
    return v


def _bruite(r, texte, ents):
    """Imite une saisie rapide : espaces insécables et doubles espaces, hors des valeurs.

    Retours :
        Texte bruité et nouvelles positions des entités, inchangées à l'intérieur
        des valeurs générées.
    """
    morceaux, pos, neufs = "", 0, []
    for typ, d, f in ents + [("", len(texte), len(texte))]:
        entre = "".join(c if c != " " or r.random() > .04 else r.choice(["  ", "\u00a0"]) for c in texte[pos:d])
        morceaux += entre
        if typ:
            neufs.append((typ, len(morceaux), len(morceaux) + f - d))
        morceaux += texte[d:f]
        pos = f
    return morceaux, neufs


def genere(jeu: str, n: int, graine: int = 2026) -> list[dict]:
    """Génère un jeu de documents fictifs annotés, reproductible pour une graine donnée.

    Arguments :
        jeu: Nom du jeu (``controle_2``, ``mise_au_point``, ``controle`` ou ``difficile``).
        n: Nombre de documents à générer.
        graine: Graine du générateur aléatoire.

    Retours :
        Liste de documents ``{"id", "format", "texte", "entites"}``.
    """
    r = random.Random(f"{jeu}-{graine}")
    docs = []
    for i in range(n):
        v, modele = _valeurs(r, jeu), MODELES[jeu][i % len(MODELES[jeu])]
        texte, ents, pos = "", [], 0
        for m in re.finditer(r"\{([A-Z_.a-z]+)\}", modele):
            texte += modele[pos:m.start()]
            typ, val = v[m.group(1)]
            ents.append((typ, len(texte), len(texte) + len(val)))
            texte += val
            pos = m.end()
        texte += modele[pos:]
        texte, ents = _bruite(r, texte, ents)
        noms = FORMATS.get(jeu)
        docs.append({"id": f"{jeu}-{i + 1}", "format": noms[i % len(noms)] if noms else "", "texte": texte, "entites": [{"type": t, "debut": d, "fin": f} for t, d, f in ents]})
    return docs
