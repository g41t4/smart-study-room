"""Client MQTT du backend (paho-mqtt 2.x).

- Reçoit les mesures sur xk92/salle/mesures (et éventuellement d'autres
  topics listés dans config.json, ex. celui du simulateur de la partie C).
- Les valide, les stocke, calcule l'état.
- Publie pour l'ESP32 le texte VERTE / ORANGE / ROUGE sur xk92/salle/led
  (retain : l'ESP32 reçoit la dernière couleur dès qu'il se connecte).
- Publie l'état complet en JSON sur xk92/salle/etat (retain), pour les
  outils de test et le dashboard.
"""
import json
import logging
import threading
import uuid
from typing import Optional

import paho.mqtt.client as mqtt
from pydantic import ValidationError

import base
import config
from logique import Salle
from modeles import TEXTE_LED, Etat, Mesure, maintenant_iso, normaliser_ts

log = logging.getLogger("mqtt")


class ClientBackend:
    def __init__(self, salle: Salle):
        self.salle = salle
        self.connecte = False
        self.nb_recus = 0
        self._verrou = threading.Lock()
        self._dernier_etat_stocke: Optional[tuple] = None
        etat = base.dernier_etat()
        if etat:
            self._dernier_etat_stocke = self._cle(etat)

        # paho-mqtt 2.x : la version de l'API de callbacks est obligatoire.
        # L'identifiant doit être unique sur le broker public.
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"backend-xk92-{uuid.uuid4().hex[:8]}",
        )
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)

    @staticmethod
    def _cle(etat: dict) -> tuple:
        return (etat["etat"], etat["compteur"], bool(etat["bruit_eleve"]))

    # ---------- cycle de vie ----------
    def demarrer(self) -> None:
        log.info("Connexion au broker %s:%s", config.BROKER_HOTE, config.BROKER_PORT)
        # connect_async + loop_start : ne bloque pas si le broker est absent,
        # et paho se reconnecte tout seul en cas de coupure.
        self.client.connect_async(config.BROKER_HOTE, config.BROKER_PORT, keepalive=30)
        self.client.loop_start()

    def arreter(self) -> None:
        self.client.disconnect()
        self.client.loop_stop()

    # ---------- callbacks ----------
    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Connexion refusée par le broker : %s", reason_code)
            return
        self.connecte = True
        # On s'abonne dans on_connect pour se réabonner après chaque reconnexion.
        for topic in config.TOPICS_MESURES:
            log.info("Connecté. Abonnement à %s", topic)
            client.subscribe(topic, qos=0)
        # Republie le dernier état connu (utile après un redémarrage du backend).
        etat = base.dernier_etat()
        if etat:
            self._publier_etat(etat)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.connecte = False
        log.warning("Déconnecté du broker (%s), reconnexion automatique…", reason_code)

    def _on_message(self, client, userdata, msg):
        self.nb_recus += 1
        texte = msg.payload.decode("utf-8", errors="replace")
        try:
            mesure = Mesure.model_validate(json.loads(texte))
        except json.JSONDecodeError as e:
            self._rejeter(msg.topic, f"JSON illisible : {e}", texte)
            return
        except ValidationError as e:
            raison = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'message'}: {err['msg']}"
                               for err in e.errors())
            self._rejeter(msg.topic, raison, texte)
            return

        try:
            self.traiter(mesure)
        except Exception:
            log.exception("Erreur pendant le traitement d'une mesure")

    def _rejeter(self, topic: str, raison: str, texte: str) -> None:
        # Message invalide : on le note, on ne change pas l'état publié.
        log.warning("Message ignoré sur %s (%s)", topic, raison)
        try:
            base.inserer_rejet(maintenant_iso(), topic, raison, texte)
        except Exception:
            log.exception("Impossible d'enregistrer le rejet")

    # ---------- traitement ----------
    def traiter(self, mesure: Mesure) -> dict:
        donnees = mesure.model_dump()
        donnees["ts"] = normaliser_ts(donnees.get("ts"))
        with self._verrou:
            resultat = self.salle.traiter(donnees)
            if resultat["redemarrage"]:
                log.info("Redémarrage de l'ESP32 détecté : occupation conservée (%d)",
                         resultat["etat"]["compteur"])
            if resultat["remise_a_zero"]:
                log.info("Remise à zéro nocturne du compteur (aucun mouvement)")
            base.inserer_mesure(resultat["mesure"])
            etat = Etat(**resultat["etat"]).model_dump()
            # On ne stocke un état que s'il change, pour calculer les durées.
            cle = self._cle(etat)
            if cle != self._dernier_etat_stocke:
                base.inserer_etat(etat)
                self._dernier_etat_stocke = cle
        self._publier_etat(etat)
        return etat

    def _publier_etat(self, etat: dict) -> None:
        if not self.connecte:
            return
        if config.TOPIC_LED:
            self.client.publish(config.TOPIC_LED, TEXTE_LED[etat["etat"]], qos=1, retain=True)
        if config.TOPIC_ETAT:
            self.client.publish(config.TOPIC_ETAT, json.dumps(etat), qos=1, retain=True)
