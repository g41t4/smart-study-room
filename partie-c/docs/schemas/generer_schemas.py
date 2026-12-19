"""Dessine les schémas du rapport (architecture et modes de test de la partie C).

    py docs/schemas/generer_schemas.py
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

DOSSIER = Path(__file__).resolve().parent
PARTIES = {"A": ("#e7f0ff", "#3366cc", "Partie A : ESP32 simulé"),
           "B": ("#e5f6ec", "#1f9d55", "Partie B : backend"),
           "C": ("#f1ebfc", "#7048c8", "Partie C : données et dashboard"),
           "commun": ("#f3f4f7", "#687385", "Infrastructure")}


def boite(ax, x, y, l, h, titre, detail, partie):
    fond, bord, _ = PARTIES[partie]
    ax.add_patch(FancyBboxPatch((x, y), l, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                                fc=fond, ec=bord, lw=1.8))
    ax.text(x + l / 2, y + h * 0.64, titre, ha="center", va="center", fontsize=10.5, weight="bold", color="#1d2633")
    ax.text(x + l / 2, y + h * 0.3, detail, ha="center", va="center", fontsize=8.3, color="#4a5568")


def fleche(ax, depart, arrivee, texte="", decalage=(0, 0.14), courbe=0.0, couleur="#1d2633", style="-|>"):
    ax.annotate("", xy=arrivee, xytext=depart,
                arrowprops={"arrowstyle": style, "color": couleur, "lw": 1.5, "shrinkA": 2, "shrinkB": 2,
                            "connectionstyle": f"arc3,rad={courbe}"})
    if texte:
        mx, my = (depart[0] + arrivee[0]) / 2 + decalage[0], (depart[1] + arrivee[1]) / 2 + decalage[1]
        ax.text(mx, my, texte, ha="center", va="center", fontsize=8, color=couleur,
                bbox={"fc": "white", "ec": "none", "pad": 1.2})


def legende(ax, x, y):
    for i, (fond, bord, nom) in enumerate(PARTIES.values()):
        ax.add_patch(FancyBboxPatch((x + i * 3.05, y), 0.32, 0.22, boxstyle="round,pad=0.01", fc=fond, ec=bord, lw=1.5))
        ax.text(x + i * 3.05 + 0.45, y + 0.11, nom, va="center", fontsize=8.5, color="#1d2633")


def architecture():
    fig, ax = plt.subplots(figsize=(12.5, 6.6))
    ax.set_xlim(0, 12.5)
    ax.set_ylim(0, 6.6)
    ax.axis("off")
    boite(ax, 0.2, 4.6, 2.7, 1.15, "ESP32 simulé (Wokwi)", "HC-SR04 ×2, PIR, KY-038, DHT22\n3 LED vert / orange / rouge", "A")
    boite(ax, 0.2, 2.6, 2.7, 1.15, "Simulateur Python", "scénarios, vitesse, rejeu\nmêmes messages que l'ESP32", "C")
    boite(ax, 5.0, 4.3, 2.4, 1.15, "Broker MQTT", "Mosquitto (local)\nou broker public", "commun")
    boite(ax, 9.0, 4.3, 3.3, 1.15, "Backend Python", "paho-mqtt, SQLite, logique d'état\nAPI FastAPI (CORS)", "B")
    boite(ax, 9.0, 1.05, 3.3, 1.25, "Dashboard web", "HTML / JS / Chart.js\nmêmes couleurs que les LED", "C")
    boite(ax, 5.0, 0.6, 2.4, 1.25, "Analyse et ML", "pandas, scikit-learn\ncalibration, prédiction", "C")

    fleche(ax, (2.9, 5.25), (5.0, 5.25), "salle/GROUPE/capteurs", (0, 0.17))
    fleche(ax, (5.0, 4.85), (2.9, 4.85), "salle/GROUPE/etat → LED", (0, -0.17), couleur="#1f9d55")
    fleche(ax, (2.9, 3.4), (5.0, 4.4), "même topic, même JSON", (0.25, -0.42))
    fleche(ax, (7.4, 5.1), (9.0, 5.1), "mesures (3.2)", (0, 0.17))
    fleche(ax, (9.0, 4.7), (7.4, 4.7), "état (3.3), retain", (0, -0.17), couleur="#1f9d55")
    fleche(ax, (10.65, 4.3), (10.65, 2.3), "API REST\n/etat  /historique  /stats", (0.95, 0))
    fleche(ax, (9.0, 4.4), (7.2, 1.85), "historique", (-0.1, 0.1), couleur="#7048c8")
    fleche(ax, (7.4, 1.25), (9.0, 1.6), "prévision\n(prediction.js)", (0, -0.4), couleur="#7048c8")
    ax.text(6.25, 6.25, "Chaîne de données de la salle d'étude intelligente", ha="center", fontsize=13, weight="bold", color="#1d2633")
    legende(ax, 0.45, 0.08)
    fig.savefig(DOSSIER / "architecture.png", dpi=160, bbox_inches="tight")
    plt.close(fig)


def modes_de_test():
    fig, ax = plt.subplots(figsize=(13.2, 6.4))
    ax.set_xlim(0, 13.2)
    ax.set_ylim(0, 6.4)
    ax.axis("off")
    lignes = [
        ("1. Démo, sans rien installer", [("Dashboard", "mode démo\nmock/demo.js", "C")], []),
        ("2. Sans broker", [("API factice", "simulation interne\n(imite le backend)", "C"),
                             ("Dashboard", "mode API", "C")], ["REST"]),
        ("3. Chaîne MQTT complète", [("Simulateur", "scénario au choix", "C"),
                                     ("Mini broker", "ou Mosquitto", "commun"),
                                     ("API factice", "--source mqtt\n--publier-etat", "C"),
                                     ("Dashboard", "mode API", "C")], ["capteurs", "capteurs", "REST"]),
        ("4. Intégration finale", [("ESP32 Wokwi", "ou simulateur", "A"), ("Mosquitto", "broker commun", "commun"),
                                   ("Backend", "partie B", "B"), ("Dashboard", "mode API", "C")],
         ["capteurs", "capteurs", "REST"]),
    ]
    y = 5.0
    for titre, boites, liens in lignes:
        ax.text(0.15, y + 0.42, titre, fontsize=10, weight="bold", color="#1d2633", va="center")
        x = 3.3
        for i, (nom, detail, partie) in enumerate(boites):
            boite(ax, x, y, 2.05, 0.85, nom, detail, partie)
            if i < len(liens):
                fleche(ax, (x + 2.05, y + 0.42), (x + 2.45, y + 0.42))
            x += 2.45
        y -= 1.35
    ax.text(0.15, 0.25, "outils/ecouter.py vérifie à tout moment que les messages du broker respectent le contrat "
            "(utile aussi aux parties A et B).", fontsize=9, color="#4a5568")
    ax.text(6.6, 6.15, "Tester la partie C sans attendre les autres", ha="center", fontsize=13, weight="bold", color="#1d2633")
    fig.savefig(DOSSIER / "modes_de_test.png", dpi=160, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    architecture()
    modes_de_test()
    print("Schémas écrits dans", DOSSIER)
