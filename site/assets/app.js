/*
 * Interactivité du site vitrine Fuitomètre.
 *
 * Le script gère l'en-tête au défilement, le menu mobile, les onglets de la
 * démo et la copie de la commande d'essai. Il n'effectue aucun appel réseau et
 * ne dépose aucun cookie.
 */
"use strict";

(function () {
  const entete = document.querySelector(".site-entete");
  const boutonMenu = document.querySelector(".bouton-menu");
  const navigation = document.querySelector("#navigation");

  /** Ajoute une classe à l'en-tête dès que la page est défilée. */
  function majEntete() {
    if (!entete) return;
    entete.classList.toggle("scrolled", window.scrollY > 8);
  }
  majEntete();
  window.addEventListener("scroll", majEntete, { passive: true });

  /** Referme le menu de navigation mobile et remet son bouton en état fermé. */
  function fermerMenu() {
    if (!boutonMenu || !navigation) return;
    navigation.classList.remove("ouvert");
    boutonMenu.setAttribute("aria-expanded", "false");
    boutonMenu.setAttribute("aria-label", "Ouvrir le menu");
  }

  if (boutonMenu && navigation) {
    boutonMenu.addEventListener("click", function () {
      const ouvert = navigation.classList.toggle("ouvert");
      boutonMenu.setAttribute("aria-expanded", String(ouvert));
      boutonMenu.setAttribute("aria-label", ouvert ? "Fermer le menu" : "Ouvrir le menu");
    });
    navigation.addEventListener("click", function (evenement) {
      if (evenement.target.closest("a")) fermerMenu();
    });
    document.addEventListener("keydown", function (evenement) {
      if (evenement.key === "Escape") fermerMenu();
    });
    document.addEventListener("click", function (evenement) {
      if (!navigation.classList.contains("ouvert")) return;
      if (navigation.contains(evenement.target) || boutonMenu.contains(evenement.target)) return;
      fermerMenu();
    });
  }

  const onglets = Array.from(document.querySelectorAll("[role='tab']"));
  const panneaux = onglets
    .map(function (onglet) { return document.getElementById(onglet.getAttribute("aria-controls")); })
    .filter(Boolean);

  /** Active un onglet de la démo, masque les autres panneaux et gère le focus clavier. */
  function activerOnglet(onglet, focus) {
    onglets.forEach(function (autre) {
      const actif = autre === onglet;
      autre.classList.toggle("actif", actif);
      autre.setAttribute("aria-selected", String(actif));
      autre.tabIndex = actif ? 0 : -1;
    });
    panneaux.forEach(function (panneau) {
      panneau.hidden = panneau.id !== onglet.getAttribute("aria-controls");
    });
    if (focus) onglet.focus();
  }

  onglets.forEach(function (onglet, index) {
    onglet.addEventListener("click", function () { activerOnglet(onglet, false); });
    onglet.addEventListener("keydown", function (evenement) {
      let cible = null;
      if (evenement.key === "ArrowRight") cible = onglets[(index + 1) % onglets.length];
      if (evenement.key === "ArrowLeft") cible = onglets[(index - 1 + onglets.length) % onglets.length];
      if (evenement.key === "Home") cible = onglets[0];
      if (evenement.key === "End") cible = onglets[onglets.length - 1];
      if (!cible) return;
      evenement.preventDefault();
      activerOnglet(cible, true);
    });
  });

  document.querySelectorAll("[data-copier]").forEach(function (bouton) {
    bouton.addEventListener("click", async function () {
      const cible = document.getElementById(bouton.getAttribute("data-copier"));
      if (!cible) return;
      const texte = cible.textContent.trim();
      const libelle = bouton.textContent;
      let copie = false;
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(texte);
          copie = true;
        }
      } catch (_) {
        copie = false;
      }
      if (!copie) {
        const selection = window.getSelection();
        const plage = document.createRange();
        plage.selectNodeContents(cible);
        selection.removeAllRanges();
        selection.addRange(plage);
        try { copie = document.execCommand("copy"); } catch (_) { copie = false; }
        selection.removeAllRanges();
      }
      bouton.textContent = copie ? "Copié" : "Sélectionné";
      window.setTimeout(function () { bouton.textContent = libelle; }, 1800);
    });
  });

  const annee = document.getElementById("annee");
  if (annee) annee.textContent = String(new Date().getFullYear());
})();
