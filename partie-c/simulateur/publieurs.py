"""Destinations des mesures simulées : broker MQTT, console, fichier JSONL, CSV, rappel.

Chaque publieur a la même interface :
    publier(mesure: dict, info: dict)   mesure au format 3.2 du contrat
    publier_brut(texte: str)            message tel quel (tests de messages invalides)
    fermer()
`info` contient la vérité terrain du simulateur (présents réels, phase...), utile
pour l'analyse mais jamais envoyée sur le réseau.
"""
from __future__ import annotations

import csv
import json
import secrets
import sys
import threading
import time
from pathlib import Path

from commun.contrat import CalculateurEtat, topic_capteurs


def en_json(mesure: dict) -> str:
    return json.dumps(mesure, ensure_ascii=False, separators=(",", ":"))


class PublieurMQTT:
    """Publie sur salle/<groupe>/capteurs avec paho-mqtt 2.x (reconnexion automatique)."""

    def __init__(self, broker: str, port: int, groupe: str, qos: int = 0, log=print,
                 attente_connexion: float = 5.0):
        import paho.mqtt.client as mqtt

        self.mqtt = mqtt
        self.topic = topic_capteurs(groupe)
        self.qos = qos
        self.log = log
        self.envoyes = 0
        self.perdus = 0
        self._connecte = threading.Event()
        self._fermeture = False
        self.client =mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=f"simulateur-C-{secrets.token_hex(3)}")
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.reconnect_delay_set(min_delay=1, max_delay=10)
        self.client.connect_async(broker, port, keepalive=30)
        self.client.loop_start()
        if not self._connecte.wait(attente_connexion):
            log(f"⚠ Broker {broker}:{port} injoignable pour l'instant (Mosquitto lancé ? "
                f"pare-feu ?). Nouvelle tentative en continu ; les mesures sont perdues "
                f"tant que la connexion n'est pas établie.")

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.log(f"⚠ Connexion MQTT refusée : {reason_code}")
            return
        self.log(f"✓ Connecté au broker, publication sur « {self.topic} »")
        self._connecte.set()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        if self._connecte.is_set() and not self._fermeture:
            self.log(f"⚠ Déconnecté du broker ({reason_code}) : reconnexion automatique...")
        self._connecte.clear()

    def _envoyer(self, texte: str):
        info = self.client.publish(self.topic, texte, qos=self.qos)
        if info.rc == self.mqtt.MQTT_ERR_SUCCESS:
            self.envoyes += 1
        else:
            self.perdus += 1

    def publier(self, mesure: dict, info: dict | None = None):
        self._envoyer(en_json(mesure))

    def publier_brut(self, texte: str):
        self._envoyer(texte)

    def fermer(self):
        time.sleep(0.3)                     # laisse partir les derniers messages
        self._fermeture = True
        self.client.disconnect()
        self.client.loop_stop()
        self.log(f"MQTT : {self.envoyes} message(s) publié(s), {self.perdus} perdu(s).")


class PublieurJSONL:
    """Une mesure JSON par ligne, sur un flux (sys.stdout) ou dans un fichier.

    Sert à enregistrer un scénario (--enregistrer) pour le rejouer à l'identique.
    """

    def __init__(self, destination=None):
        if destination is None or destination == "-":
            self.flux, self._a_fermer = sys.stdout, False
        else:
            Path(destination).parent.mkdir(parents=True, exist_ok=True)
            self.flux, self._a_fermer = open(destination, "w", encoding="utf-8"), True

    def publier(self, mesure: dict, info: dict | None = None):
        self.flux.write(en_json(mesure) + "\n")
        self.flux.flush()

    def publier_brut(self, texte: str):
        self.flux.write(texte + "\n")
        self.flux.flush()

    def fermer(self):
        if self._a_fermer:
            self.flux.close()


class PublieurCSV:
    """Écrit l'historique pour l'analyse : mesure + état calculé comme le backend
    (compteur, bruit_eleve, etat) + vérité terrain du simulateur."""

    COLONNES = ["ts", "entrees", "sorties", "pir", "bruit", "temp", "hum",
                "compteur", "bruit_eleve", "etat",
                "presents_reels", "bavardage_reel", "motif", "phase"]

    def __init__(self, chemin, capacite: int, seuil_bruit: float, fenetre: int):
        Path(chemin).parent.mkdir(parents=True, exist_ok=True)
        self.fichier = open(chemin, "w", encoding="utf-8", newline="")
        self.ecrivain = csv.writer(self.fichier)
        self.ecrivain.writerow(self.COLONNES)
        self.calcul = CalculateurEtat(capacite, seuil_bruit, fenetre)
        self.lignes = 0

    def publier(self, mesure: dict, info: dict | None = None):
        info = info or {}
        etat = self.calcul.traiter(mesure)
        self.ecrivain.writerow([
            mesure["ts"], mesure["entrees"], mesure["sorties"], mesure["pir"],
            mesure["bruit"], mesure["temp"], mesure["hum"],
            etat["compteur"], int(etat["bruit_eleve"]), etat["etat"],
            info.get("presents"), round(info.get("bavardage", 0.0), 2),
            info.get("motif"), info.get("phase")])
        self.lignes += 1

    def publier_brut(self, texte: str):
        pass                                    # les messages invalides ne sont pas stockés

    def fermer(self):
        self.fichier.close()


class PublieurRappel:
    """Appelle une fonction pour chaque mesure (utilisé par l'API factice)."""

    def __init__(self, fonction):
        self.fonction = fonction

    def publier(self, mesure: dict, info: dict | None = None):
        self.fonction(mesure)

    def publier_brut(self, texte: str):
        pass

    def fermer(self):
        pass
