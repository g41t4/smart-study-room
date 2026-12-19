"""Envoie de fausses mesures au broker pour tester le backend sans l'ESP32.

Exemples (depuis backend/, venv activé) :
    python outils/envoyer_scenario.py tous
    python outils/envoyer_scenario.py entree
    python outils/envoyer_scenario.py bruit --broker broker.hivemq.com

Scénarios : vide, entree, bruit, pleine, sortie, redemarrage, invalide, tous
Ouvrez en parallèle MQTT Explorer sur xk92/# pour voir xk92/salle/led
(VERTE / ORANGE / ROUGE) et xk92/salle/etat changer.

ATTENTION : sur le broker public, arrêtez la simulation Wokwi pendant ces
tests, sinon ses mesures se mélangent aux fausses mesures.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import paho.mqtt.client as mqtt  # noqa: E402
import config  # noqa: E402

TOPIC = config.TOPICS_MESURES[0]

# Cumuls simulés de l'ESP32
cumul = {"entrees": 0, "sorties": 0}


def mesure(pir=0, bruit=100, temp=22.5, hum=48.0):
    # ts au format de l'ESP32 de la partie A (heure locale, sans fuseau)
    return {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "entrees": cumul["entrees"], "sorties": cumul["sorties"],
            "pir": pir, "bruit": bruit, "temp": temp, "hum": hum}


def envoyer(client, donnees, attendu):
    texte = donnees if isinstance(donnees, str) else json.dumps(donnees)
    client.publish(TOPIC, texte, qos=1).wait_for_publish()
    print(f"  -> {texte}\n     attendu : {attendu}")
    time.sleep(1.5)


def sc_vide(c):
    print("Salle vide, bruit faible")
    envoyer(c, mesure(), "vert")


def sc_entree(c):
    print("Une personne entre")
    cumul["entrees"] += 1
    envoyer(c, mesure(pir=1), ("orange" if config.REGLE_COULEUR == "fiche" else "vert") + " (compteur +1)")


def sc_bruit(c):
    print("Bruit au-dessus du seuil (plusieurs mesures à cause du filtre)")
    if config.REGLE_COULEUR == "occupation":
        print("  (règle 'occupation' : le bruit ne change pas la couleur)")
    for _ in range(config.FENETRE_BRUIT):
        envoyer(c, mesure(pir=1, bruit=config.SEUIL_BRUIT + 1000), "rouge à la fin")
    print("Retour au calme")
    for _ in range(config.FENETRE_BRUIT):
        envoyer(c, mesure(pir=1, bruit=100), "plus rouge à la fin")


def sc_pleine(c):
    print(f"Remplissage jusqu'à la capacité ({config.CAPACITE})")
    while cumul["entrees"] - cumul["sorties"] < config.CAPACITE:
        cumul["entrees"] += 1
        client_pub(c, mesure(pir=1))
    envoyer(c, mesure(pir=1), "rouge (salle pleine)")


def sc_sortie(c):
    print("Tout le monde sort")
    while cumul["entrees"] - cumul["sorties"] > 0:
        cumul["sorties"] += 1
        client_pub(c, mesure(pir=1))
    envoyer(c, mesure(), "vert")


def sc_redemarrage(c):
    print("Redémarrage de l'ESP32 : 2 entrées, puis les cumuls repartent de zéro")
    cumul["entrees"] += 2
    envoyer(c, mesure(pir=1), "compteur +2")
    cumul["entrees"], cumul["sorties"] = 1, 0
    envoyer(c, mesure(pir=1), "compteur +1 (pas de chute à 1)")


def sc_invalide(c):
    print("Messages invalides (doivent être ignorés, voir le log du backend)")
    envoyer(c, "pas du json", "ignoré")
    envoyer(c, {"entrees": 1}, "ignoré (champs manquants)")
    envoyer(c, {**mesure(), "pir": 5}, "ignoré (pir doit valoir 0 ou 1)")
    envoyer(c, {**mesure(), "bruit": "fort"}, "ignoré (bruit doit être un nombre)")


def client_pub(c, donnees):
    c.publish(TOPIC, json.dumps(donnees), qos=1).wait_for_publish()
    time.sleep(0.2)


SCENARIOS = {
    "vide": [sc_vide], "entree": [sc_entree], "bruit": [sc_bruit],
    "pleine": [sc_pleine], "sortie": [sc_sortie], "redemarrage": [sc_redemarrage],
    "invalide": [sc_invalide],
    "tous": [sc_vide, sc_entree, sc_bruit, sc_pleine, sc_sortie, sc_invalide],
}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("scenario", choices=SCENARIOS)
    p.add_argument("--broker", default=config.BROKER_HOTE)
    p.add_argument("--port", type=int, default=config.BROKER_PORT)
    a = p.parse_args()

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    c.connect(a.broker, a.port)
    c.loop_start()
    print(f"Broker {a.broker}:{a.port}, topic {TOPIC}")
    print("ATTENTION : les cumuls simulés partent de 0, comme un ESP32 qui démarre.\n")
    for f in SCENARIOS[a.scenario]:
        f(c)
    c.loop_stop()
    c.disconnect()


if __name__ == "__main__":
    main()
