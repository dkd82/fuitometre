#!/usr/bin/env python3
"""Génère l'image Open Graph 1200 x 630 du site Fuitomètre (nécessite Pillow).

L'image reprend la palette et le symbole de la marque. Elle est écrite dans
``site/assets/og-image.png`` et référencée par les balises Open Graph et Twitter
de la page d'accueil.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "site" / "assets" / "og-image.png"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
REGULIER = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def police(chemin: str, taille: int):
    """Charge une police TrueType locale à la taille demandée."""
    return ImageFont.truetype(chemin, taille)


def melange(a, b, t):
    """Interpole linéairement entre deux couleurs RGB selon le facteur ``t``."""
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def dessiner_logo(draw, x, y, taille):
    """Dessine le symbole du Fuitomètre, jauge dans une chambre de Sas, à la position indiquée."""
    draw.rounded_rectangle((x, y, x + taille, y + taille), radius=int(taille * .25), fill=(18, 48, 45))
    echelle = taille / 64
    cx, cy = x + 32 * echelle, y + 43 * echelle
    r = 20 * echelle
    draw.arc((cx - r, cy - r, cx + r, cy + r), start=180, end=360, fill=(217, 235, 230), width=max(3, int(5 * echelle)))
    draw.line((cx, cy, x + 44 * echelle, y + 26 * echelle), fill=(255, 194, 71), width=max(3, int(4 * echelle)))
    pivot = max(3, int(4 * echelle))
    draw.ellipse((cx - pivot, cy - pivot, cx + pivot, cy + pivot), fill=(255, 194, 71))
    w = max(2, int(2.4 * echelle))
    draw.line((x + 20 * echelle, y + 49 * echelle, x + 29 * echelle, y + 49 * echelle), fill=(170, 200, 193), width=w)
    draw.line((x + 35 * echelle, y + 49 * echelle, x + 44 * echelle, y + 49 * echelle), fill=(170, 200, 193), width=w)


def main() -> None:
    """Compose l'image Open Graph avec le dégradé, le logo, la baseline et la carte de rapport."""
    largeur, hauteur = 1200, 630
    fond = Image.new("RGB", (largeur, hauteur), (12, 36, 33))
    pixels = fond.load()
    for y in range(hauteur):
        for x in range(largeur):
            t = 0.5 * (x / largeur) + 0.5 * (y / hauteur)
            base = melange((24, 66, 60), (8, 25, 23), t)
            halo = max(0.0, 1.0 - math.hypot(x - 1010, y - 70) / 520)
            pixels[x, y] = melange(base, (39, 113, 101), min(0.46, halo * .55))
    image = fond.convert("RGBA")

    grille = Image.new("RGBA", (largeur, hauteur), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grille)
    for x in range(0, largeur, 48):
        gd.line((x, 0, x, hauteur), fill=(217, 235, 230, 15), width=1)
    for y in range(0, hauteur, 48):
        gd.line((0, y, largeur, y), fill=(217, 235, 230, 15), width=1)
    image = Image.alpha_composite(image, grille)
    draw = ImageDraw.Draw(image)

    dessiner_logo(draw, 70, 54, 76)
    draw.text((162, 72), "Fuitomètre", font=police(BOLD, 33), fill=(255, 255, 255))
    draw.text((163, 111), "par Optidata Services", font=police(REGULIER, 14), fill=(150, 185, 178))

    draw.text((70, 180), "La fuite ne se", font=police(BOLD, 64), fill=(255, 255, 255))
    draw.text((70, 252), "suppose pas,", font=police(BOLD, 64), fill=(255, 255, 255))
    draw.text((70, 326), "elle se mesure.", font=police(BOLD, 67), fill=(255, 194, 71))
    draw.text((72, 430), "Mesurez ce que votre pseudonymisation", font=police(REGULIER, 22), fill=(198, 219, 213))
    draw.text((72, 460), "laisse encore passer. Vos documents restent chez vous.", font=police(REGULIER, 22), fill=(198, 219, 213))

    draw.rounded_rectangle((72, 532, 365, 576), radius=22, fill=(24, 68, 62), outline=(64, 128, 117), width=1)
    draw.ellipse((91, 548, 103, 560), fill=(255, 194, 71))
    draw.text((114, 543), "Mesure locale, 0 document envoyé", font=police(BOLD, 14), fill=(217, 235, 230))
    draw.text((72, 590), "fuitometre.optidata-services.com", font=police(REGULIER, 15), fill=(135, 168, 161))

    # Carte rapport
    draw.rounded_rectangle((818, 82, 1136, 552), radius=20, fill=(251, 253, 252))
    draw.rounded_rectangle((835, 98, 963, 122), radius=12, fill=(255, 244, 217), outline=(212, 160, 42), width=1)
    draw.text((846, 102), "EXEMPLE FICTIF", font=police(BOLD, 11), fill=(116, 82, 0))
    dessiner_logo(draw, 840, 140, 38)
    draw.text((886, 145), "RAPPORT DU", font=police(BOLD, 11), fill=(84, 99, 95))
    draw.text((886, 160), "FUITOMÈTRE", font=police(BOLD, 11), fill=(11, 107, 87))

    draw.rounded_rectangle((840, 198, 1114, 350), radius=13, fill=(18, 48, 45))
    draw.text((858, 208), "TAUX DE FUITE", font=police(BOLD, 11), fill=(167, 201, 194))
    draw.text((856, 224), "20 %", font=police(BOLD, 64), fill=(255, 194, 71))
    draw.text((858, 294), "1 document sur 5", font=police(BOLD, 15), fill=(255, 255, 255))
    draw.text((859, 320), "IC 95 % : 3,6 % à 62,5 %", font=police(REGULIER, 12), fill=(185, 212, 206))

    lignes = [
        ("Données non masquées", "1 / 34"),
        ("PDF scanné signalé", "1"),
        ("Valeurs réelles dans le rapport", "0"),
    ]
    y = 370
    for gauche, droite in lignes:
        draw.text((840, y), gauche, font=police(REGULIER, 13), fill=(84, 99, 95))
        boite = draw.textbbox((0, 0), droite, font=police(BOLD, 13))
        draw.text((1114 - (boite[2] - boite[0]), y), droite, font=police(BOLD, 13), fill=(22, 33, 31))
        draw.line((840, y + 27, 1114, y + 27), fill=(226, 234, 232), width=1)
        y += 43
    draw.rounded_rectangle((840, 500, 952, 526), radius=13, fill=(227, 242, 237), outline=(185, 220, 210), width=1)
    draw.text((852, 505), "DOCUMENT AGRÉGÉ", font=police(BOLD, 10), fill=(11, 81, 67))

    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(SORTIE, "PNG", optimize=True)
    print("Image Open Graph écrite :", SORTIE)


if __name__ == "__main__":
    main()
