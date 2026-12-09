"""Simulateur de capteurs de la salle d'étude (partie C).

Publie de fausses mesures conformes au contrat (paragraphe 3.2) sur le topic
salle/<GROUPE>/capteurs, exactement comme le ferait l'ESP32 de la partie A. Il permet
à la partie B (backend) de travailler dès le premier jour, et au dashboard d'avoir
des données réalistes.

Exemples (Windows : « py », Linux : « python3 ») :
    py simulateur/simulateur.py --liste
    py simulateur/simulateur.py --scenario demo --vitesse 4
    py simulateur/simulateur.py --scenario arrivee --sortie console
    py simulateur/simulateur.py --scenario interactif
    py simulateur/simulateur.py --scenario journee --vitesse 120 --broker test.mosquitto.org --groupe salle-xk92
    py simulateur/simulateur.py --scenario demo --enregistrer enregistrements/demo.jsonl
    py simulateur/simulateur.py --rejouer enregistrements/demo.jsonl --vitesse 2
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

from commun.contrat import (BROKER, CAPACITE, FENETRE_BRUIT, GROUPE, PORT, SEUIL_BRUIT,  # noqa: E402
                            lire_horodatage, topic_capteurs)
from simulateur.modele_salle import SCENARIOS, Salle  # noqa: E402
from simulateur.moteur import Moteur, rejouer  # noqa: E402
from simulateur.publieurs import PublieurJSONL, PublieurMQTT  # noqa: E402


def lister_scenarios(capacite: int):
    print("Scénarios disponibles (durées simulées, à diviser par --vitesse) :\n")
    for nom, sc in SCENARIOS.items():
        duree = sc.duree(capacite)
        print(f"  {nom:<12} {duree / 60:5.1f} min  {sc.description}")
        if sc.conseil:
            print(f"  {'':<12} {'':>9}  conseil : {sc.conseil}")
    print(f"  {'interactif':<12} {'∞':>5}      vous pilotez au clavier (entrées, sorties, bruit...)")


def preparer_console() -> bool:
    """UTF-8 sur la console Windows et couleurs ANSI si possible."""
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if not sys.stdout.isatty():
        return False
    if os.name == "nt":
        os.system("")                     # active les séquences ANSI de la console Windows
    return True


def analyser_arguments(argv=None):
    p = argparse.ArgumentParser(
        description="Simulateur des capteurs de la salle d'étude (publie en MQTT au format du contrat).",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("Exemples")[1])
    p.add_argument("-s", "--scenario", default="demo", choices=list(SCENARIOS) + ["interactif"],
                   help="scénario à jouer (défaut : demo ; --liste pour le détail)")
    p.add_argument("--liste", action="store_true", help="affiche les scénarios et quitte")
    p.add_argument("--broker", default=BROKER, help=f"adresse du broker MQTT (défaut : {BROKER})")
    p.add_argument("--port", type=int, default=PORT, help=f"port du broker (défaut : {PORT})")
    p.add_argument("--groupe", default=GROUPE, help=f"préfixe de topic du groupe (défaut : {GROUPE})")
    p.add_argument("--qos", type=int, choices=[0, 1], default=0, help="QoS MQTT (défaut : 0, comme PubSubClient)")
    p.add_argument("--sortie", choices=["mqtt", "console", "aucune"], default="mqtt",
                   help="mqtt : publie sur le broker ; console : JSON sur la sortie standard")
    p.add_argument("--vitesse", type=float, default=1.0,
                   help="accélération du temps (1 = temps réel, 60 = 1 h par minute, 0 = sans attendre)")
    p.add_argument("--intervalle", type=float, default=3.0,
                   help="secondes simulées entre deux mesures périodiques (contrat : 2 à 5 s)")
    p.add_argument("--capacite", type=int, default=CAPACITE, help=f"capacité de la salle (défaut : {CAPACITE})")
    p.add_argument("--seuil-bruit", type=float, default=SEUIL_BRUIT,
                   help="seuil utilisé pour afficher l'état attendu (le vrai calcul est fait par B)")
    p.add_argument("--erreur-comptage", type=float, default=0.0,
                   help="probabilité qu'un passage ne soit pas compté (teste la cohérence avec le PIR)")
    p.add_argument("--graine", type=int, help="graine aléatoire (rend la simulation reproductible)")
    p.add_argument("--boucle", action="store_true", help="rejoue le scénario en boucle")
    p.add_argument("--debut", help="horodatage simulé de départ, ISO 8601 (défaut : maintenant)")
    p.add_argument("--enregistrer", metavar="FICHIER", help="enregistre aussi les mesures (JSON par ligne)")
    p.add_argument("--rejouer", metavar="FICHIER", help="rejoue un fichier enregistré au lieu d'un scénario")
    p.add_argument("--garder-ts", action="store_true", help="avec --rejouer : garde les horodatages d'origine")
    p.add_argument("--sans-couleur", action="store_true", help="désactive les couleurs dans la console")
    p.add_argument("-q", "--silencieux", action="store_true", help="n'affiche pas chaque mesure")
    args = p.parse_args(argv)
    if args.vitesse < 0:
        p.error("--vitesse doit être positive (0 = sans attendre)")
    if not 0.5 <= args.intervalle <= 3600:
        p.error("--intervalle doit être compris entre 0,5 et 3600 s")
    if not 0 <= args.erreur_comptage < 1:
        p.error("--erreur-comptage doit être entre 0 et 1")
    return args


def main(argv=None) -> int:
    couleurs = preparer_console()
    args = analyser_arguments(argv)
    if args.liste:
        lister_scenarios(args.capacite)
        return 0

    # Les messages humains vont sur stderr quand le JSON occupe la sortie standard.
    flux_journal = sys.stderr if args.sortie == "console" else sys.stdout

    def journal(texte):
        print(texte, file=flux_journal, flush=True)

    if args.silencieux:
        journal = None                                        # noqa: F811

    def info(texte):
        print(texte, file=flux_journal, flush=True)

    publieurs = []
    if args.sortie == "mqtt":
        info(f"Broker {args.broker}:{args.port}  topic {topic_capteurs(args.groupe)}")
        publieurs.append(PublieurMQTT(args.broker, args.port, args.groupe, args.qos, log=info))
    elif args.sortie == "console":
        publieurs.append(PublieurJSONL("-"))
    if args.enregistrer:
        publieurs.append(PublieurJSONL(args.enregistrer))
        info(f"Enregistrement dans {args.enregistrer}")

    if args.rejouer:
        info(f"Relecture de {args.rejouer} (vitesse ×{args.vitesse:g})")
        try:
            nb = rejouer(args.rejouer, publieurs, args.vitesse, args.garder_ts, journal)
            info(f"{nb} mesure(s) rejouée(s).")
        except KeyboardInterrupt:
            info("\nArrêt demandé.")
        finally:
            for p in publieurs:
                p.fermer()
        return 0

    salle = Salle(capacite=args.capacite, graine=args.graine, erreur_comptage=args.erreur_comptage)
    debut = lire_horodatage(args.debut) if args.debut else None
    scenario = SCENARIOS.get(args.scenario)
    if scenario and debut is None and scenario.heure_depart is not None:
        local = datetime.now().astimezone()
        h = scenario.heure_depart
        debut = local.replace(hour=int(h), minute=int(h * 60) % 60, second=0, microsecond=0)
        debut = debut.astimezone(timezone.utc)
    moteur = Moteur(salle, publieurs, intervalle=args.intervalle, vitesse=args.vitesse,
                    debut=debut, journal=journal, couleurs=couleurs and not args.sans_couleur,
                    seuil_bruit=args.seuil_bruit, fenetre=FENETRE_BRUIT)

    try:
        if args.scenario == "interactif":
            moteur.executer_interactif()
        else:
            phases = scenario.phases(args.capacite)
            salle.installer(scenario.presents_initiaux)
            info(f"Scénario « {scenario.nom} » : {scenario.description}")
            info(f"Durée simulée {scenario.duree(args.capacite) / 60:.1f} min, vitesse ×{args.vitesse:g}"
                 + (", en boucle" if args.boucle else "") + "  (Ctrl+C pour arrêter)")
            moteur.executer(phases, boucle=args.boucle)
    except KeyboardInterrupt:
        info("\nArrêt demandé.")
    finally:
        moteur.fermer()
    info(f"Terminé : {moteur.nb_mesures} mesure(s), {salle.presents} personne(s) dans la salle, "
         f"cumuls E={salle.entrees} S={salle.sorties}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
