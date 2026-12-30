/*
 * Page locale d'annotation de Fuitomètre.
 *
 * Le script gère les deux étapes imposées : relecture intégrale du texte brut,
 * puis correction des propositions du Sas. Toutes les requêtes restent sur
 * 127.0.0.1 et les positions sont exprimées en caractères, fin exclue.
 */
"use strict";

const $ = (id) => document.getElementById(id);

const etat = {
  resume: null,
  docs: [],
  doc: null,
  entites: [],
  selection: null,
  texteSelection: null,
  etape: 1,
  modifie: false,
  enregistrement: false,
};

/** Appelle une route JSON locale et remonte le message d'erreur du serveur. */
async function appelJson(url, options) {
  const reponse = await fetch(url, options);
  let corps = null;
  try {
    corps = await reponse.json();
  } catch (_) {
    corps = null;
  }
  if (!reponse.ok) {
    let detail = "Erreur locale";
    if (corps && typeof corps.detail === "string") detail = corps.detail;
    throw new Error(detail);
  }
  return corps;
}

/** Tronque un texte à la longueur demandée pour les aperçus. */
function extrait(texte, max) {
  const propre = String(texte || "").replace(/\s+/g, " ").trim();
  if (propre.length <= max) return propre;
  return propre.slice(0, max - 1) + "...";
}

/** Transforme un type technique (DATE_NAISSANCE) en libellé lisible. */
function libelleType(typ) {
  return String(typ).replaceAll("_", " ");
}

/** Affiche un message dans la zone de statut avec une classe éventuelle. */
function afficherMessage(texte, classe) {
  const zone = $("message");
  zone.textContent = texte || "";
  zone.className = "message" + (classe ? " " + classe : "");
}

/** Trie les entités par position, puis par type. */
function trierEntites() {
  etat.entites.sort((a, b) => a.debut - b.debut || a.fin - b.fin || a.type.localeCompare(b.type));
}

/** Retourne les types disponibles pour le document courant, triés alphabétiquement. */
function typesDisponibles() {
  const types = new Set();
  if (etat.resume && Array.isArray(etat.resume.types)) {
    etat.resume.types.forEach((t) => types.add(t));
  }
  if (etat.doc) {
    (etat.doc.propositions || []).forEach((e) => types.add(e.type));
    etat.entites.forEach((e) => types.add(e.type));
  }
  return [...types].sort();
}

/** Remplit une liste déroulante de types en conservant la valeur précédemment choisie. */
function remplirSelect(select, valeurs, valeurChoisie) {
  const precedente = select.value;
  select.replaceChildren();
  valeurs.forEach((valeur) => {
    const option = document.createElement("option");
    option.value = valeur;
    option.textContent = libelleType(valeur);
    select.append(option);
  });
  if (valeurChoisie && valeurs.includes(valeurChoisie)) {
    select.value = valeurChoisie;
  } else if (precedente && valeurs.includes(precedente)) {
    select.value = precedente;
  } else if (valeurs.includes("PERSONNE")) {
    select.value = "PERSONNE";
  }
}

/** Met à jour le compteur de progression et le nombre de documents restants. */
function majProgression() {
  const total = etat.docs.length;
  const relus = etat.docs.filter((d) => d.relu).length;
  $("progres-texte").textContent = relus + " / " + total + " relus";
  $("progres-barre").max = Math.max(1, total);
  $("progres-barre").value = relus;
  const restants = total - relus;
  $("compteur-liste").textContent = restants ? restants + " à relire" : (total ? "terminé" : "");
}

/** Affiche les PDF scannés, fichiers vides, erreurs et formats ignorés signalés à l'import. */
function majAlertes() {
  const zone = $("alertes");
  const elements = [];
  if (!etat.resume) return;
  (etat.resume.scannes || []).forEach((s) => {
    elements.push("PDF probablement scanné, non importé (OCR nécessaire) : " + s.source);
  });
  (etat.resume.vides || []).forEach((v) => {
    elements.push("Fichier sans texte, non importé : " + v.source);
  });
  (etat.resume.erreurs || []).forEach((e) => {
    elements.push("Extraction impossible : " + e.source + " : " + e.raison);
  });
  if ((etat.resume.ignores || []).length) {
    elements.push(etat.resume.ignores.length + " fichier(s) ignoré(s) : format non pris en charge.");
  }
  if (!elements.length) {
    zone.hidden = true;
    zone.replaceChildren();
    return;
  }
  const titre = document.createElement("h2");
  titre.textContent = "Points à connaître avant de commencer";
  const liste = document.createElement("ul");
  elements.forEach((texte) => {
    const li = document.createElement("li");
    li.textContent = texte;
    liste.append(li);
  });
  zone.replaceChildren(titre, liste);
  zone.hidden = false;
}

/** Reconstruit la liste latérale des documents et leur statut de relecture. */
function majListe() {
  const liste = $("liste-documents");
  liste.replaceChildren();
  const docs = etat.docs;
  if (!docs.length) {
    $("liste-vide").hidden = false;
    return;
  }
  $("liste-vide").hidden = true;
  docs.forEach((doc, index) => {
    const li = document.createElement("li");
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = (doc.relu ? "relu" : "a-relire") + (etat.doc && etat.doc.id === doc.id ? " active" : "");
    if (etat.doc && etat.doc.id === doc.id) bouton.setAttribute("aria-current", "true");

    const titre = document.createElement("span");
    titre.className = "item-titre";
    titre.textContent = "Document " + (index + 1);
    const source = document.createElement("span");
    source.className = "item-source";
    source.textContent = String(doc.source || "").split("/").pop() || doc.id;
    const meta = document.createElement("span");
    meta.className = "item-meta";
    meta.textContent = doc.format + " / " + (doc.relu ? "relu" : "à relire") + " / " + doc.nb_entites + " passage(s)";
    bouton.append(titre, source, meta);
    bouton.addEventListener("click", () => demanderOuverture(doc.id));
    li.append(bouton);
    liste.append(li);
  });
}

/** Indique si une entité provient telle quelle des propositions du Sas. */
function estProposition(entite) {
  return (etat.doc.propositions || []).some(
    (p) => p.type === entite.type && p.debut === entite.debut && p.fin === entite.fin
  );
}

/** Réaffiche le texte annoté avec les passages surlignés et conserve le défilement. */
function renderZone() {
  if (!etat.doc) return;
  const zone = $("zone-texte");
  const defilement = zone.scrollTop;
  zone.replaceChildren();
  trierEntites();
  const texte = etat.doc.texte;
  let curseur = 0;
  etat.entites.forEach((entite, index) => {
    if (entite.debut > curseur) {
      zone.append(document.createTextNode(texte.slice(curseur, entite.debut)));
    }
    const marque = document.createElement("mark");
    marque.className = "passage" + (estProposition(entite) ? "" : " ajout") + (etat.selection === index ? " choisi" : "");
    marque.textContent = texte.slice(entite.debut, entite.fin);
    marque.dataset.index = String(index);
    marque.tabIndex = 0;
    marque.setAttribute("role", "button");
    marque.title = entite.type + " : caractères " + entite.debut + " à " + entite.fin + " (fin exclue). Cliquer pour sélectionner.";
    zone.append(marque);
    curseur = entite.fin;
  });
  if (curseur < texte.length) zone.append(document.createTextNode(texte.slice(curseur)));
  zone.scrollTop = defilement;
}

/** Convertit la sélection du navigateur en positions dans le texte du document. */
function lireSelectionTexte() {
  const zone = $("zone-texte");
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0 || selection.isCollapsed) return null;
  const plage = selection.getRangeAt(0);
  if (!zone.contains(plage.startContainer) || !zone.contains(plage.endContainer)) return null;
  const avant = document.createRange();
  avant.selectNodeContents(zone);
  avant.setEnd(plage.startContainer, plage.startOffset);
  const debutBrut = avant.toString().length;
  const brut = plage.toString();
  const gauche = brut.length - brut.trimStart().length;
  const droite = brut.length - brut.trimEnd().length;
  const taille = brut.length - gauche - droite;
  if (taille <= 0) return null;
  const debut = debutBrut + gauche;
  const fin = debut + taille;
  if (debut < 0 || fin > etat.doc.texte.length) return null;
  return { debut: debut, fin: fin };
}

/** Active ou désactive les boutons d'action selon le passage sélectionné. */
function majBoutonsSelection() {
  if (etat.etape !== 2 || !etat.doc) return;
  const entites = etat.entites;
  if (etat.selection !== null && etat.selection >= 0 && etat.selection < entites.length) {
    const entite = entites[etat.selection];
    const selectType = $("type-selection");
    remplirSelect(selectType, typesDisponibles(), entite.type);
    selectType.disabled = false;
    $("retirer").disabled = false;
    $("changer-type").disabled = false;
    $("info-selection").textContent =
      "Passage sélectionné (" + libelleType(entite.type) + ", caractères " + entite.debut + " à " + entite.fin + ") : « " +
      extrait(etat.doc.texte.slice(entite.debut, entite.fin), 90) + " ». Retirez-le ou changez son type.";
    $("ajouter").disabled = true;
    return;
  }
  $("type-selection").disabled = true;
  $("retirer").disabled = true;
  $("changer-type").disabled = true;
  if (etat.texteSelection) {
    const s = etat.texteSelection;
    $("ajouter").disabled = false;
    $("info-selection").textContent =
      "Passage sélectionné pour ajout : « " + extrait(etat.doc.texte.slice(s.debut, s.fin), 90) + " ».";
  } else {
    $("ajouter").disabled = true;
    $("info-selection").textContent = "Sélectionnez un passage dans le texte avec la souris pour l'ajouter.";
  }
}

/** Réagit au changement de sélection du navigateur dans la zone de texte. */
function surSelectionChange() {
  if (etat.etape !== 2 || !etat.doc) return;
  const selection = lireSelectionTexte();
  if (selection) {
    if (etat.selection !== null) {
      etat.selection = null;
      $("zone-texte").querySelectorAll("mark.choisi").forEach((m) => m.classList.remove("choisi"));
    }
    etat.texteSelection = selection;
    majBoutonsSelection();
  } else {
    etat.texteSelection = null;
    if (etat.selection === null) majBoutonsSelection();
  }
}

/** Sélectionne une entité existante par son index dans la liste courante. */
function choisirPassage(index) {
  if (!Number.isInteger(index) || index < 0 || index >= etat.entites.length) return;
  etat.selection = index;
  etat.texteSelection = null;
  const selection = window.getSelection();
  if (selection) selection.removeAllRanges();
  renderZone();
  majBoutonsSelection();
}

/** Signale une modification et impose de reconfirmer la relecture avant l'enregistrement. */
function marquerModifie(texte) {
  etat.modifie = true;
  $("confirme").checked = false;
  $("suivant").hidden = true;
  afficherMessage(texte + " Modifications non enregistrées : pensez à enregistrer.", "");
}

/** Bascule entre l'étape de lecture du texte brut et l'étape de correction. */
function afficherEtape(numero) {
  etat.etape = numero;
  $("etape-lecture").hidden = numero !== 1;
  $("etape-annotation").hidden = numero !== 2;
  $("indicateur-1").className = numero === 1 ? "active" : "";
  $("indicateur-2").className = numero === 2 ? "active" : "";
  if (numero === 1) {
    $("texte-brut").textContent = etat.doc.texte;
  } else {
    renderZone();
    majBoutonsSelection();
  }
}

/** Met à jour l'en-tête du document : format, source, pages et statut. */
function majEnteteDoc() {
  const index = etat.docs.findIndex((d) => d.id === etat.doc.id);
  $("doc-titre").textContent = "Document " + (index >= 0 ? index + 1 : "");
  $("doc-format").textContent = etat.doc.format;
  $("doc-source").textContent = "Source locale : " + etat.doc.source + (etat.doc.pages ? ", " + etat.doc.pages + " page(s)" : "");
  const statut = $("doc-statut");
  statut.textContent = etat.doc.relu ? "Relu" : "À relire";
  statut.className = "statut" + (etat.doc.relu ? " relu" : "");
}

/** Charge un document et affiche l'étape adaptée à son statut de relecture. */
async function ouvrirDocument(id) {
  const doc = await appelJson("/api/documents/" + encodeURIComponent(id));
  etat.doc = doc;
  etat.entites = (doc.entites || []).map((e) => ({ type: e.type, debut: e.debut, fin: e.fin }));
  etat.selection = null;
  etat.texteSelection = null;
  etat.modifie = false;
  etat.enregistrement = false;

  $("accueil").hidden = true;
  $("document").hidden = false;
  $("message").textContent = "";
  $("message").className = "message";
  $("suivant").hidden = true;
  $("lu-brut").checked = false;
  $("vers-annotation").disabled = true;
  $("confirme").checked = Boolean(doc.relu);
  $("texte-brut").scrollTop = 0;
  $("zone-texte").scrollTop = 0;

  majEnteteDoc();
  remplirSelect($("type-ajout"), typesDisponibles(), null);
  remplirSelect($("type-selection"), typesDisponibles(), null);
  afficherEtape(doc.relu ? 2 : 1);
  majListe();
}

/** Demande confirmation si besoin avant de changer de document. */
async function demanderOuverture(id) {
  if (etat.doc && etat.doc.id === id) return;
  if (etat.modifie) {
    const accord = window.confirm("Des modifications ne sont pas enregistrées et seront perdues. Continuer ?");
    if (!accord) return;
  }
  try {
    await ouvrirDocument(id);
  } catch (erreur) {
    afficherMessage("Ouverture impossible : " + erreur.message, "erreur");
  }
}

/** Charge l'état de la relecture, la liste des documents et ouvre le premier à relire. */
async function initialiser() {
  const [resume, liste] = await Promise.all([
    appelJson("/api/etat"),
    appelJson("/api/documents"),
  ]);
  etat.resume = resume;
  etat.docs = liste.documents || [];
  majProgression();
  majAlertes();
  majListe();
  const premier = etat.docs.find((d) => !d.relu) || etat.docs[0];
  if (premier) await ouvrirDocument(premier.id);
}

$("lu-brut").addEventListener("change", () => {
  $("vers-annotation").disabled = !$("lu-brut").checked;
});

$("vers-annotation").addEventListener("click", () => {
  if (!$("lu-brut").checked) return;
  afficherEtape(2);
  $("confirme").checked = Boolean(etat.doc && etat.doc.relu);
  $("message").textContent = "";
  $("message").className = "message";
});

$("retour-lecture").addEventListener("click", () => {
  $("lu-brut").checked = true;
  $("vers-annotation").disabled = false;
  etat.selection = null;
  etat.texteSelection = null;
  afficherEtape(1);
});

document.addEventListener("selectionchange", surSelectionChange);

$("zone-texte").addEventListener("click", (evenement) => {
  const cible = evenement.target;
  if (cible && cible.closest) {
    const marque = cible.closest("mark.passage");
    if (marque && $("zone-texte").contains(marque)) {
      choisirPassage(Number(marque.dataset.index));
    }
  }
});

$("zone-texte").addEventListener("keydown", (evenement) => {
  if (evenement.key !== "Enter" && evenement.key !== " ") return;
  const cible = evenement.target;
  if (cible && cible.closest) {
    const marque = cible.closest("mark.passage");
    if (marque && $("zone-texte").contains(marque)) {
      evenement.preventDefault();
      choisirPassage(Number(marque.dataset.index));
    }
  }
});

$("ajouter").addEventListener("mousedown", (evenement) => {
  evenement.preventDefault();
});

$("ajouter").addEventListener("click", () => {
  if (!etat.doc) return;
  const selection = lireSelectionTexte() || etat.texteSelection;
  if (!selection) {
    afficherMessage("Sélectionnez d'abord un passage dans le texte.", "erreur");
    return;
  }
  const chevauche = etat.entites.some((e) => selection.debut < e.fin && e.debut < selection.fin);
  if (chevauche) {
    afficherMessage("Ce passage chevauche un passage déjà retenu. Retirez ou modifiez d'abord le passage existant.", "erreur");
    return;
  }
  etat.entites.push({
    type: $("type-ajout").value,
    debut: selection.debut,
    fin: selection.fin,
  });
  trierEntites();
  etat.selection = null;
  etat.texteSelection = null;
  const selectionNavigateur = window.getSelection();
  if (selectionNavigateur) selectionNavigateur.removeAllRanges();
  renderZone();
  majBoutonsSelection();
  marquerModifie("Passage ajouté.");
});

$("retirer").addEventListener("click", () => {
  if (etat.selection === null || etat.selection >= etat.entites.length) return;
  etat.entites.splice(etat.selection, 1);
  etat.selection = null;
  etat.texteSelection = null;
  renderZone();
  majBoutonsSelection();
  marquerModifie("Passage retiré.");
});

$("changer-type").addEventListener("click", () => {
  if (etat.selection === null || etat.selection >= etat.entites.length) return;
  const nouveauType = $("type-selection").value;
  if (!nouveauType) return;
  etat.entites[etat.selection].type = nouveauType;
  etat.selection = null;
  etat.texteSelection = null;
  renderZone();
  majBoutonsSelection();
  marquerModifie("Type du passage changé.");
});

$("enregistrer").addEventListener("click", async () => {
  if (!etat.doc || etat.enregistrement) return;
  if (!$("confirme").checked) {
    afficherMessage("Cochez la confirmation de relecture complète avant d'enregistrer.", "erreur");
    return;
  }
  etat.enregistrement = true;
  const bouton = $("enregistrer");
  bouton.disabled = true;
  bouton.textContent = "Enregistrement...";
  try {
    const maj = await appelJson("/api/documents/" + encodeURIComponent(etat.doc.id), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entites: etat.entites, relu: true }),
    });
    etat.doc = maj;
    etat.entites = (maj.entites || []).map((e) => ({ type: e.type, debut: e.debut, fin: e.fin }));
    etat.modifie = false;
    etat.selection = null;
    const index = etat.docs.findIndex((d) => d.id === maj.id);
    if (index >= 0) {
      etat.docs[index] = Object.assign({}, etat.docs[index], {
        relu: true,
        nb_entites: etat.entites.length,
        modifie: maj.modifie,
      });
    }
    $("confirme").checked = true;
    majEnteteDoc();
    majListe();
    majProgression();
    renderZone();
    majBoutonsSelection();
    afficherMessage("Document enregistré et marqué relu.", "ok");
    const suivant = etat.docs.find((d) => !d.relu);
    if (suivant) {
      $("suivant").hidden = false;
      $("suivant").dataset.id = suivant.id;
    } else {
      $("suivant").hidden = true;
    }
  } catch (erreur) {
    afficherMessage("Enregistrement impossible : " + erreur.message, "erreur");
  } finally {
    etat.enregistrement = false;
    bouton.disabled = false;
    bouton.textContent = "Enregistrer et marquer relu";
  }
});

$("suivant").addEventListener("click", () => {
  const id = $("suivant").dataset.id;
  if (id) demanderOuverture(id);
});

window.addEventListener("beforeunload", (evenement) => {
  if (!etat.modifie) return;
  evenement.preventDefault();
  evenement.returnValue = "";
});

initialiser().catch((erreur) => {
  const zone = $("alertes");
  zone.hidden = false;
  zone.replaceChildren();
  const titre = document.createElement("h2");
  titre.textContent = "Impossible de charger les documents";
  const p = document.createElement("p");
  p.textContent = erreur.message;
  zone.append(titre, p);
});
