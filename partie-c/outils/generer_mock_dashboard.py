"""Génère les données fictives du dashboard à partir du simulateur.

    py outils/generer_mock_dashboard.py

Écrit dans dashboard/mock/ :
- etat.json, historique.json, stats.json : exemples de réponses de l'API, conformes au
  contrat (3.3 et 3.5). Ils servent de maquette (mode « fichiers ») et de référence pour B ;
- demo.js : le scénario « demo » complet (vert -> orange -> rouge -> vert), rejoué en
  boucle par le dashboard en mode démo, même ouvert directement depuis le disque.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from commun.contrat import CAPACITE, FENETRE_BRUIT, SEUIL_BRUIT, CalculateurEtat  # noqa: E402
from outils.api_factice import Magasin  # noqa: E402
from simulateur.modele_salle import SCENARIOS, Salle  # noqa: E402
from simulateur.moteur import Moteur  # noqa: E402
from simulateur.publieurs import PublieurRappel  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

DOSSIER = RACINE / "dashboard" / "mock"
GRAINE = 11
DEBUT = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)      # mardi 1er décembre, 10 h 30 locales


def simuler() -> list[dict]:
    mesures = []
    scenario = SCENARIOS["demo"]
    salle = Salle(capacite=CAPACITE, graine=GRAINE)
    salle.installer(scenario.presents_initiaux)
    moteur = Moteur(salle, [PublieurRappel(mesures.append)], intervalle=3.0, vitesse=0, debut=DEBUT)
    moteur.executer(scenario.phases(CAPACITE))
    calcul = CalculateurEtat(CAPACITE, SEUIL_BRUIT, FENETRE_BRUIT)
    points = []
    for m in mesures:
        etat = calcul.traiter(m)
        points.append({**m, "compteur": etat["compteur"], "etat": etat["etat"],
                       "bruit_eleve": etat["bruit_eleve"], "bruit_filtre": round(calcul.bruit_filtre, 1)})
    return mesures, points


def ecrire_json(nom: str, donnees):
    (DOSSIER / nom).write_text(json.dumps(donnees, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    DOSSIER.mkdir(parents=True, exist_ok=True)
    mesures, points = simuler()

    # Exemple statique : un instant « orange » avec quelques personnes, et l'historique avant lui.
    k = next(i for i, p in enumerate(points) if p["etat"] == "orange" and p["compteur"] >= 6 and i >= 60)
    magasin = Magasin(CAPACITE, SEUIL_BRUIT, FENETRE_BRUIT)
    for m in mesures[max(0, k - 99):k + 1]:
        magasin.ajouter(m)
    ecrire_json("etat.json", magasin.etat())
    ecrire_json("historique.json", magasin.historique(100))
    ecrire_json("stats.json", magasin.stats())

    demo = {"scenario": "demo", "graine": GRAINE, "capacite": CAPACITE, "seuil_bruit": SEUIL_BRUIT,
            "intervalle": 3, "mesures": points}
    (DOSSIER / "demo.js").write_text(
        "// Généré par outils/generer_mock_dashboard.py : scénario « demo » du simulateur.\n"
        "window.DONNEES_DEMO = " + json.dumps(demo, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8")
    etats = [p["etat"] for p in points]
    print(f"{len(points)} points de démo ({etats.count('vert')} vert, {etats.count('orange')} orange, "
          f"{etats.count('rouge')} rouge) et 3 fichiers JSON d'exemple écrits dans {DOSSIER}")


if __name__ == "__main__":
    main()
