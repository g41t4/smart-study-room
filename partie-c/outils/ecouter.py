"""Écoute les topics du groupe et vérifie que chaque message respecte le contrat.

C'est l'équivalent de « mosquitto_sub -v -t salle/GROUPE/# » avec, en plus :
- la vérification du format des mesures (3.2) et de l'état (3.3) ;
- le calcul de l'état attendu selon les règles 3.4, comparé à celui publié par B ;
- l'intervalle moyen entre deux mesures (le contrat demande 2 à 5 s).
Utile à toute l'équipe : la partie A vérifie son ESP32, B vérifie son état, C son simulateur.

    py outils/ecouter.py
    py outils/ecouter.py --broker test.mosquitto.org --groupe salle-xk92
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from commun.contrat import (BROKER, CAPACITE, GROUPE, PORT, SEUIL_BRUIT,  # noqa: E402
                            CalculateurEtat, lire_horodatage, topic_capteurs, topic_etat,
                            valider_etat, valider_mesure)

VERT, ROUGE, JAUNE, GRIS, RESET = "\033[92m", "\033[91m", "\033[33m", "\033[90m", "\033[0m"


def main(argv=None):
    for flux in (sys.stdout, sys.stderr):
        flux.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Écoute salle/<groupe>/# et vérifie le contrat.")
    p.add_argument("--broker", default=BROKER)
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--groupe", default=GROUPE)
    p.add_argument("--capacite", type=int, default=CAPACITE)
    p.add_argument("--seuil-bruit", type=float, default=SEUIL_BRUIT)
    p.add_argument("--sans-couleur", action="store_true")
    args = p.parse_args(argv)

    couleur = sys.stdout.isatty() and not args.sans_couleur
    if couleur and os.name == "nt":
        os.system("")

    def c(texte, code):
        return f"{code}{texte}{RESET}" if couleur else texte

    import paho.mqtt.client as mqtt

    calcul = CalculateurEtat(args.capacite, args.seuil_bruit)
    stats = {"mesures": 0, "invalides": 0, "etats": 0, "ecarts": 0, "ts": []}
    attendu = {"etat": None}

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print(c(f"Connexion refusée : {reason_code}", ROUGE))
            return
        client.subscribe("xk92/salle/#")
        print(f"✓ Connecté à {args.broker}:{args.port}, écoute de salle/{args.groupe}/#  (Ctrl+C pour arrêter)")

    def on_message(client, userdata, msg):
        heure = time.strftime("%H:%M:%S")
        texte = msg.payload.decode("utf-8", "replace")
        try:
            donnees = json.loads(texte)
        except json.JSONDecodeError:
            donnees = None
        if msg.topic == topic_capteurs(args.groupe):
            erreurs = valider_mesure(donnees) if donnees is not None else ["JSON invalide"]
            if erreurs:
                stats["invalides"] += 1
                print(c(f"{heure} ✗ mesure invalide : {'; '.join(erreurs)}", ROUGE))
                print(c(f"         {texte[:150]}", GRIS))
                return
            stats["mesures"] += 1
            stats["ts"].append(lire_horodatage(donnees["ts"]))
            etat = calcul.traiter(donnees)
            attendu["etat"] = etat["etat"]
            print(f"{heure} {c('✓', VERT)} mesure  E={donnees['entrees']} S={donnees['sorties']} "
                  f"PIR={donnees['pir']} bruit={donnees['bruit']} {donnees['temp']} °C "
                  f"{donnees['hum']} %  → attendu : {etat['etat']} (compteur {etat['compteur']})")
        elif msg.topic == topic_etat(args.groupe):
            erreurs = valider_etat(donnees) if donnees is not None else ["JSON invalide"]
            retenu = " [retain]" if msg.retain else ""
            if erreurs:
                print(c(f"{heure} ✗ état invalide{retenu} : {'; '.join(erreurs)}", ROUGE))
                return
            stats["etats"] += 1
            remarque = ""
            if attendu["etat"] and donnees["etat"] != attendu["etat"]:
                stats["ecarts"] += 1
                remarque = c(f"  ⚠ différent de l'état attendu ({attendu['etat']})", JAUNE)
            print(f"{heure} {c('✓', VERT)} état{retenu} : {donnees['etat']} "
                  f"({donnees['compteur']}/{donnees['capacite']}, bruit élevé : "
                  f"{donnees['bruit_eleve']}){remarque}")
    elif msg.topic == "xk92/salle/led":
            if texte in ("VERTE", "ORANGE", "ROUGE"):
                 print(f"{heure} ✓ Commande LED : {texte}")
    else:
        print(f"{heure} ✗ Commande LED invalide : {texte}")
        else:
            print(c(f"{heure} ? {msg.topic} {texte[:150]}", GRIS))

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect(args.broker, args.port, keepalive=30)
    except OSError as e:
        sys.exit(f"Broker {args.broker}:{args.port} injoignable : {e}")
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        pass
    ts = sorted(stats["ts"])
    ecarts = [(b - a).total_seconds() for a, b in zip(ts, ts[1:])]
    print(f"\nBilan : {stats['mesures']} mesure(s) valide(s), {stats['invalides']} invalide(s), "
          f"{stats['etats']} état(s) reçu(s), {stats['ecarts']} différent(s) de l'attendu.")
    if ecarts:
        print(f"Intervalle moyen entre deux mesures (horodatages) : {sum(ecarts) / len(ecarts):.1f} s")


if __name__ == "__main__":
    main()
