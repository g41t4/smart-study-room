"""Prend les captures d'écran du dashboard (pour le rapport) avec Edge ou Chrome sans fenêtre.

    py outils/captures_dashboard.py

Le dashboard est ouvert en mode démo à différentes étapes du scénario (vert, orange,
rouge bruit, rouge plein), puis en mode API sans backend (bandeau d'erreur), puis en
largeur de téléphone. Les images vont dans captures/.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
DASHBOARD = (RACINE / "dashboard" / "index.html").as_uri()
SORTIE = RACINE / "captures"
NAVIGATEURS = [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
               Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
               Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")]

LARGEUR_MIN = 520          # largeur minimale d'une fenêtre Edge/Chrome sans affichage
CAPTURES = [
    ("dashboard_vert.png", "?mode=demo&etape=12", (1440, 1270)),
    ("dashboard_orange.png", "?mode=demo&etape=66", (1440, 1270)),
    ("dashboard_rouge_bruit.png", "?mode=demo&etape=80", (1440, 1270)),
    ("dashboard_rouge_pleine.png", "?mode=demo&etape=172", (1440, 1270)),
    ("dashboard_api_injoignable.png", "?mode=api&api=http://127.0.0.1:9", (1440, 900)),
    ("dashboard_mobile.png", "?mode=demo&etape=66", (390, 2950)),
]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    navigateur = next((n for n in NAVIGATEURS if n.exists()), None)
    if navigateur is None:
        raise SystemExit("Ni Edge ni Chrome trouvé : faites les captures à la main.")
    SORTIE.mkdir(exist_ok=True)
    for nom, parametres, (largeur, hauteur) in CAPTURES:
        with tempfile.TemporaryDirectory() as dossier:
            url = DASHBOARD + parametres
            fenetre = largeur
            if largeur < LARGEUR_MIN:
                # Le navigateur sans fenêtre impose une largeur minimale : on affiche le
                # dashboard dans une iframe de la largeur d'un téléphone, puis on recadre.
                cadre = Path(dossier) / "telephone.html"
                cadre.write_text(f'<body style="margin:0"><iframe src="{url}" width="{largeur}" '
                                 f'height="{hauteur}" style="border:0;display:block"></iframe></body>',
                                 encoding="utf-8")
                url, fenetre = cadre.as_uri(), LARGEUR_MIN
            subprocess.run([str(navigateur), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                            "--force-device-scale-factor=1", f"--user-data-dir={Path(dossier) / 'profil'}",
                            f"--window-size={fenetre},{hauteur}", "--virtual-time-budget=7000",
                            f"--screenshot={SORTIE / nom}", url],
                           check=True, capture_output=True, timeout=90)
        if largeur < LARGEUR_MIN:
            from PIL import Image
            with Image.open(SORTIE / nom) as image:
                image.crop((0, 0, largeur, hauteur)).save(SORTIE / nom)
        print(f"captures/{nom}")
    mosaique()


def mosaique():
    """Pour le rapport : les quatre états côte à côte, et le haut de l'écran du téléphone."""
    from PIL import Image, ImageDraw, ImageFont

    vignettes = [("1. Salle vide et calme : vert", "dashboard_vert.png"),
                 ("2. Salle occupée et calme : orange", "dashboard_orange.png"),
                 ("3. Discussion : rouge (bruit)", "dashboard_rouge_bruit.png"),
                 ("4. Salle pleine : rouge (capacité)", "dashboard_rouge_pleine.png")]
    largeur, hauteur, titre, marge = 720, 635, 46, 16
    image = Image.new("RGB", (2 * largeur + 3 * marge, 2 * (hauteur + titre) + 3 * marge), "white")
    dessin = ImageDraw.Draw(image)
    try:
        police = ImageFont.truetype("segoeuib.ttf", 24)
    except OSError:
        police = ImageFont.load_default()
    for i, (texte, nom) in enumerate(vignettes):
        x = marge + (i % 2) * (largeur + marge)
        y = marge + (i // 2) * (hauteur + titre + marge)
        dessin.text((x + 4, y + 8), texte, fill="#1d2633", font=police)
        with Image.open(SORTIE / nom) as capture:
            vignette = capture.convert("RGB").resize((largeur, hauteur), Image.LANCZOS)
        image.paste(vignette, (x, y + titre))
        dessin.rectangle((x - 1, y + titre - 1, x + largeur, y + titre + hauteur), outline="#c9d1dc")
    image.save(SORTIE / "mosaique_etats.png")
    print("captures/mosaique_etats.png")

    with Image.open(SORTIE / "dashboard_mobile.png") as capture:
        capture.crop((0, 0, 390, 844)).save(SORTIE / "dashboard_mobile_ecran.png")
    print("captures/dashboard_mobile_ecran.png")


if __name__ == "__main__":
    main()
