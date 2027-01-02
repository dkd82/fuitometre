# Guide de l'annotateur de Fuitomètre

**À lire avant de commencer.** Vous relisez des documents et marquez les données personnelles ou confidentielles qu'ils contiennent. Ces marques servent de référence pour mesurer ce que le Sas laisse passer. **Le Sas propose des passages, mais il peut se tromper et surtout oublier.** Votre relecture du texte entier est donc indispensable. Fuitomètre transforme ensuite votre travail en taux de fuite, intervalle de confiance et rapport pour la DSI et le DPO.

## Avant de commencer

- L'outil tourne uniquement sur cette machine : aucun document n'est envoyé sur Internet.
- Documents et annotations restent dans l'espace de travail local. Ne les copiez pas ailleurs.
- L'export JSONL contient les textes réels : ne le transmettez pas. Seul le rapport DSI/DPO, agrégé, peut être partagé.
- Travaillez uniquement dans la page locale fournie, sans ouvrir les documents par un autre moyen.

## Ce qu'il faut marquer

Marquez chaque occurrence, même partielle :

| Type | Exemples |
|---|---|
| PERSONNE | nom, prénom, nom seul, initiales, « Mme Durand », signature |
| EMAIL, TELEPHONE | adresses électroniques, numéros de téléphone |
| ADRESSE, VILLE | adresse postale, code postal et ville |
| DATE_NAISSANCE | date de naissance |
| NIR, IBAN, SIRET, CARTE | numéros administratifs, bancaires ou professionnels |
| MATRICULE, PROJET, CLIENT | identifiants internes, noms de projets ou de clients |
| AUTRE | autre donnée directement identifiante prévue par le responsable |

Ne marquez pas les mots ordinaires (« bonjour », « contrat », « service »), les dates sans lien avec une personne, ni les données indirectes (salaire, fonction, santé, motif d'absence). En cas de doute sur un mot réellement identifiant, marquez-le et signalez-le au responsable ; sur un mot ordinaire, ne le marquez pas.

## Déroulé sur la page locale

1. **Relire le texte brut.** À l'ouverture, la page affiche **tout le texte sans surlignage**. Lisez-le ligne par ligne, y compris les lignes qui ne semblent pas contenir de données. Cochez « J'ai relu tout le texte », puis cliquez sur « Continuer vers les propositions du Sas ».
2. **Corriger les propositions.** Le texte complet réapparaît avec les passages proposés :
   - **Retirer** : cliquez sur le passage surligné, puis « Retirer ».
   - **Changer de type** : cliquez sur le passage, choisissez le type, puis « Changer le type ».
   - **Ajouter un oubli** : choisissez d'abord le type dans « Type pour un ajout », sélectionnez le passage à la souris, puis cliquez sur « Ajouter la sélection ». En cas de chevauchement, retirez d'abord l'ancien passage.
3. **Confirmer et enregistrer.** Cochez « Je confirme avoir relu tout le texte et vérifié chaque passage », puis « Enregistrer et marquer relu ». Toute modification décoche la confirmation : relisez et reconfirmez. Un document non marqué « Relu » n'est pas compté.
4. **Continuer** jusqu'à ce que tous les documents soient relus. Les PDF signalés comme probablement scannés n'apparaissent pas : l'administrateur doit les traiter par OCR puis les réimporter.

## Points de vigilance

- **Ne vous limitez pas aux passages surlignés** : un nom, un e-mail ou un numéro peut se trouver dans une phrase non proposée. C'est précisément ce que la mesure cherche à compter.
- Marquez **toutes** les occurrences d'une même donnée, pas seulement la première.
- Vérifiez les bords : un prénom seul, un nom seul ou une adresse sur deux lignes comptent.
- Ne modifiez pas le texte : la page ne le permet pas ; les positions sont enregistrées en caractères.
- En cas d'erreur, ne fermez pas l'onglet avant d'avoir noté le message et prévenu le responsable.

## Après une correction

`fuitometre fuites --espace …` (avec le même `--connecteur` que `rapport`) écrit en local la liste des valeurs non masquées, avec un court contexte et une piste générique pour le technicien. Elle contient des valeurs réelles : gardez-la sur ce poste, la purge la supprime. Sous Windows, les droits réservés au propriétaire (mode 600) ne s'appliquent pas : le fichier peut ne pas être protégé des autres comptes ; gardez l'espace dans votre profil utilisateur. Une fois l'outil corrigé :

1. **Même échantillon** : mesurer de nouveau pour vérifier que les fuites connues sont corrigées. Cela ne prouve pas que le taux a baissé en général, puisque l'outil a été réglé sur ces documents.
2. **Nouvel échantillon, jamais utilisé pour corriger l'outil** : le mesurer pour estimer le nouveau taux. Fuitomètre ne peut pas vérifier que l'échantillon est vraiment nouveau : des empreintes différentes disent seulement que quelque chose diffère (document ajouté ou retiré, annotation corrigée). Par défaut `comparer` indique « échantillons différents, recouvrement inconnu ». Avec `comparer --nouvel-echantillon`, vous déclarez qu'aucun document n'a servi à corriger l'outil ; le résultat précise que c'est une déclaration non vérifiée, et l'option est refusée si les empreintes sont identiques.

`comparer` dit ce que chaque cas permet de conclure.

## À la fin

Le responsable exporte le JSONL, produit le rapport DSI/DPO, puis lance la commande de purge du README pour supprimer documents importés, annotations et exports locaux. Le rapport agrégé peut être conservé : il ne contient aucune valeur réelle.
