"""Génère un long historique avec le simulateur, pour l'analyse et le ML.

    py analyse/generer_historique.py                    # 6 semaines, une mesure par minute
    py analyse/generer_historique.py --semaines 8 --intervalle 30

Le simulateur joue des journées réalistes (8 h - 20 h en semaine, 9 h - 14 h le samedi,
fermé le dimanche), avec une affluence qui augmente à l'approche des examens. Le temps
n'est pas attendu (vitesse 0) : six semaines sont générées en quelques secondes.

Le CSV contient, pour chaque message :
- la mesure au format du contrat (ts, entrees, sorties, pir, bruit, temp, hum) ;
- l'état calculé comme le ferait le backend (compteur, bruit_eleve, etat) ;
- la vérité terrain du simulateur (presents_reels, bavardage_reel, phase), qui n'existe
  pas avec de vrais capteurs mais permet d'évaluer les choix (seuil, filtrage).
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from datetime import date, timedelta
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from commun.contrat import CAPACITE, DECALAGE_HEURE_LOCALE, FENETRE_BRUIT, SEUIL_BRUIT  # noqa: E402
from simulateur.modele_salle import Salle, debut_utc, phases_historique  # noqa: E402
from simulateur.moteur import Moteur  # noqa: E402
from simulateur.publieurs import PublieurCSV  # noqa: E402

SORTIE = RACINE / "analyse" / "donnees" / "historique.csv"


def generer(chemin: Path, semaines: int, intervalle: float, graine: int, fin: date,
            erreur_comptage: float = 0.0) -> dict:
    premier_jour = fin - timedelta(days=7 * semaines - 1)
    rng = random.Random(graine)
    salle = Salle(capacite=CAPACITE, graine=graine, erreur_comptage=erreur_comptage)
    csv = PublieurCSV(chemin, CAPACITE, SEUIL_BRUIT, FENETRE_BRUIT)
    moteur = Moteur(salle, [csv], intervalle=intervalle, vitesse=0,
                    debut=debut_utc(premier_jour, DECALAGE_HEURE_LOCALE))
    moteur.executer(phases_historique(premier_jour, semaines, CAPACITE, rng))
    moteur.fermer()
    return {"premier_jour": premier_jour.isoformat(), "dernier_jour": fin.isoformat(),
            "semaines": semaines, "intervalle_s": intervalle, "graine": graine,
            "lignes": csv.lignes, "capacite": CAPACITE, "seuil_bruit": SEUIL_BRUIT,
            "fenetre_bruit": FENETRE_BRUIT, "decalage_heure_locale": DECALAGE_HEURE_LOCALE}


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Génère un historique long avec le simulateur.")
    p.add_argument("--semaines", type=int, default=6)
    p.add_argument("--intervalle", type=float, default=60.0, help="secondes entre deux mesures périodiques")
    p.add_argument("--graine", type=int, default=42)
    p.add_argument("--fin", default="2026-12-06",
                   help="dernier jour simulé (AAAA-MM-JJ) ; défaut : dimanche 6 décembre 2026, "
                        "soit 6 semaines complètes à partir du lundi 26 octobre")
    p.add_argument("--sortie", default=str(SORTIE))
    args = p.parse_args(argv)

    debut = time.perf_counter()
    infos = generer(Path(args.sortie), args.semaines, args.intervalle, args.graine,
                    date.fromisoformat(args.fin))
    Path(args.sortie).with_suffix(".json").write_text(json.dumps(infos, indent=2), encoding="utf-8")
    print(f"{infos['lignes']} mesures du {infos['premier_jour']} au {infos['dernier_jour']} "
          f"écrites dans {args.sortie} en {time.perf_counter() - debut:.1f} s")


if __name__ == "__main__":
    main()
