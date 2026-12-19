"""Tests automatiques de la partie C (bibliothèque standard unittest).

    py -m unittest discover -s tests -v

Vérifient : le contrat (validation, règles d'état, redémarrage de l'ESP32), le simulateur
(format des messages, comportement de chaque scénario), le mini broker MQTT avec un vrai
client paho-mqtt, et l'API factice (endpoints, CORS, cas « aucune donnée »).
"""
from __future__ import annotations

import json
import socket
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from itertools import groupby
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from commun.contrat import (CAPACITE, CalculateurEtat, etat_salle, topic_capteurs,  # noqa: E402
                            topic_etat, valider_etat, valider_mesure)
from commun.contrat import (
    topic_capteurs,
    topic_etat,
    topic_led
)
from simulateur.modele_salle import SCENARIOS, Salle  # noqa: E402
from simulateur.moteur import Moteur  # noqa: E402

MESURE = {"ts": "2026-12-01T10:15:30Z", "entrees": 12, "sorties": 9, "pir": 1, "bruit": 340,
          "temp": 22.5, "hum": 48.0}


def port_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Collecte:
    def __init__(self):
        self.mesures, self.bruts, self.infos = [], [], []

    def publier(self, mesure, info=None):
        self.mesures.append(mesure)
        self.infos.append(info or {})

    def publier_brut(self, texte):
        self.bruts.append(texte)

    def fermer(self):
        pass


def jouer(nom: str, graine: int = 1) -> Collecte:
    scenario = SCENARIOS[nom]
    salle = Salle(capacite=CAPACITE, graine=graine)
    salle.installer(scenario.presents_initiaux)
    collecte = Collecte()
    Moteur(salle, [collecte], intervalle=3.0, vitesse=0).executer(scenario.phases(CAPACITE))
    return collecte


def etats(mesures) -> list[str]:
    calcul = CalculateurEtat()
    return [calcul.traiter(m)["etat"] for m in mesures]


class TestContrat(unittest.TestCase):
    def test_exemple_du_guide_valide(self):
        self.assertEqual(valider_mesure(MESURE), [])

    def test_mesures_invalides(self):
        self.assertTrue(valider_mesure({k: v for k, v in MESURE.items() if k != "bruit"}))
        self.assertTrue(valider_mesure({**MESURE, "temp": 150.0}))
        self.assertTrue(valider_mesure({**MESURE, "temp": None}))
        self.assertTrue(valider_mesure({**MESURE, "entrees": "trois"}))
        self.assertTrue(valider_mesure({**MESURE, "pir": 2}))
        self.assertTrue(valider_mesure({**MESURE, "pir": True}))
        self.assertTrue(valider_mesure({**MESURE, "ts": "hier"}))
        self.assertTrue(valider_mesure("pas un objet"))
        self.assertEqual(valider_mesure({**MESURE, "champ_en_plus": 1}), [])

    def test_regles_des_led(self):
        self.assertEqual(etat_salle(0, False, 20), "vert")
        self.assertEqual(etat_salle(3, False, 20), "orange")
        self.assertEqual(etat_salle(3, True, 20), "rouge")
        self.assertEqual(etat_salle(0, True, 20), "rouge")
        self.assertEqual(etat_salle(20, False, 20), "rouge")
        self.assertEqual(etat_salle(19, False, 20), "orange")

    def test_compteur_jamais_negatif(self):
        calcul = CalculateurEtat()
        etat = calcul.traiter({**MESURE, "entrees": 2, "sorties": 5})
        self.assertEqual(etat["compteur"], 0)

    def test_format_etat(self):
        etat = CalculateurEtat().traiter(MESURE)
        self.assertEqual(valider_etat(etat), [])
        self.assertEqual(etat, {"ts": MESURE["ts"], "compteur": 3, "capacite": CAPACITE,
                                "bruit_eleve": False, "etat": "orange"})

    def test_redemarrage_esp32_garde_le_compteur(self):
        calcul = CalculateurEtat()
        calcul.traiter({**MESURE, "entrees": 10, "sorties": 0})
        etat = calcul.traiter({**MESURE, "entrees": 0, "sorties": 0})     # cumuls remis à zéro
        self.assertEqual(etat["compteur"], 10)
        etat = calcul.traiter({**MESURE, "entrees": 0, "sorties": 4})
        self.assertEqual(etat["compteur"], 6)
        self.assertEqual(calcul.redemarrages, 1)

    def test_pic_isole_filtre(self):
        calcul = CalculateurEtat(seuil_bruit=500, fenetre=3)
        for bruit in (150, 150):
            calcul.traiter({**MESURE, "bruit": bruit})
        self.assertFalse(calcul.traiter({**MESURE, "bruit": 900})["bruit_eleve"])
        brut = CalculateurEtat(seuil_bruit=500, fenetre=1)
        self.assertTrue(brut.traiter({**MESURE, "bruit": 900})["bruit_eleve"])

    def test_filtre_median(self):
        calcul = CalculateurEtat(seuil_bruit=500, fenetre=5, filtre="mediane")
        for bruit in (150, 160, 2000, 170):               # un pic énorme ne change pas la médiane
            self.assertFalse(calcul.traiter({**MESURE, "bruit": bruit})["bruit_eleve"])
        for bruit in (800, 820, 790):                      # une vraie discussion est détectée
            etat = calcul.traiter({**MESURE, "bruit": bruit})
        self.assertTrue(etat["bruit_eleve"])
        with self.assertRaises(ValueError):
            CalculateurEtat(filtre="autre")

    def test_topics(self):
    self.assertEqual(topic_capteurs("xk92"), "xk92/salle/mesures")
    self.assertEqual(topic_etat("xk92"), "xk92/salle/etat")


class TestSimulateur(unittest.TestCase):
    def test_tous_les_messages_respectent_le_contrat(self):
        for nom in SCENARIOS:
            if nom == "journee":
                continue
            with self.subTest(scenario=nom):
                collecte = jouer(nom)
                self.assertGreater(len(collecte.mesures), 5)
                for m in collecte.mesures:
                    self.assertEqual(valider_mesure(m), [], m)
                    self.assertEqual(list(m), ["ts", "entrees", "sorties", "pir", "bruit", "temp", "hum"])

    def test_intervalle_entre_mesures(self):
        collecte = jouer("arrivee")
        from commun.contrat import lire_horodatage
        instants = [lire_horodatage(m["ts"]) for m, i in zip(collecte.mesures, collecte.infos)
                    if i.get("motif") == "periodique"]
        ecarts = [(b - a).total_seconds() for a, b in zip(instants, instants[1:])]
        self.assertTrue(all(1 <= e <= 5 for e in ecarts), ecarts)

    def test_scenario_demo_parcourt_les_trois_couleurs(self):
        sequence = [k for k, _ in groupby(etats(jouer("demo").mesures))]
        self.assertEqual(sequence[0], "vert")
        self.assertEqual(sequence[-1], "vert")
        self.assertIn("orange", sequence)
        self.assertIn("rouge", sequence)

    def test_scenario_pleine_atteint_la_capacite(self):
        calcul = CalculateurEtat()
        maximum = max(calcul.traiter(m)["compteur"] for m in jouer("pleine").mesures)
        self.assertGreaterEqual(maximum, CAPACITE)

    def test_scenario_depart_finit_vide(self):
        collecte = jouer("depart")
        calcul = CalculateurEtat()
        dernier = [calcul.traiter(m) for m in collecte.mesures][-1]
        self.assertEqual(dernier["compteur"], 0)
        self.assertEqual(dernier["etat"], "vert")

    def test_scenario_pic_bruit_passe_au_rouge_a_cause_du_bruit(self):
        calcul = CalculateurEtat()
        resultats = [calcul.traiter(m) for m in jouer("pic_bruit").mesures]
        rouges = [r for r in resultats if r["etat"] == "rouge"]
        self.assertTrue(rouges)
        self.assertTrue(all(r["bruit_eleve"] and r["compteur"] < CAPACITE for r in rouges))

    def test_scenario_redemarrage(self):
        collecte = jouer("redemarrage")
        entrees = [m["entrees"] for m in collecte.mesures]
        self.assertTrue(any(b < a for a, b in zip(entrees, entrees[1:])), "les cumuls doivent repartir de 0")
        calcul = CalculateurEtat()
        compteurs = [calcul.traiter(m)["compteur"] for m in collecte.mesures]
        self.assertEqual(min(compteurs[:len(compteurs) // 2]), 10)

    def test_scenario_invalide(self):
        collecte = jouer("invalide")
        self.assertGreaterEqual(len(collecte.bruts), 6)
        for texte in collecte.bruts:
            try:
                donnees = json.loads(texte)
            except json.JSONDecodeError:
                continue
            self.assertTrue(valider_mesure(donnees), texte)

    def test_reproductible_avec_une_graine(self):
        self.assertEqual(jouer("arrivee", 5).mesures[-1], jouer("arrivee", 5).mesures[-1])

    def test_vitesse_respectee(self):
        salle = Salle(graine=1)
        collecte = Collecte()
        moteur = Moteur(salle, [collecte], intervalle=3.0, vitesse=60)
        debut = time.monotonic()
        moteur.executer(SCENARIOS["vide"].phases(CAPACITE))        # 120 s simulées -> 2 s réelles
        self.assertAlmostEqual(time.monotonic() - debut, 2.0, delta=0.6)


class TestMQTT(unittest.TestCase):
    """Mini broker + PublieurMQTT + abonné paho : le chemin complet d'un message."""

    @classmethod
    def setUpClass(cls):
        import asyncio

        from outils.mini_broker import Broker

        cls.port = port_libre()
        cls.boucle = asyncio.new_event_loop()
        pret = threading.Event()

        def lancer():
            asyncio.set_event_loop(cls.boucle)
            serveur = cls.boucle.run_until_complete(
                asyncio.start_server(Broker().accueillir, "127.0.0.1", cls.port))
            pret.set()
            cls.boucle.run_forever()
            # Arrêt propre : on ferme le serveur et on termine les connexions encore ouvertes.
            serveur.close()
            taches = asyncio.all_tasks(cls.boucle)
            for tache in taches:
                tache.cancel()
            cls.boucle.run_until_complete(asyncio.gather(*taches, return_exceptions=True))
            cls.boucle.close()

        cls.fil = threading.Thread(target=lancer, daemon=True)
        cls.fil.start()
        pret.wait(5)

    @classmethod
    def tearDownClass(cls):
        cls.boucle.call_soon_threadsafe(cls.boucle.stop)
        cls.fil.join(5)

    def test_publication_recue_et_retain(self):
        import paho.mqtt.client as mqtt

        from simulateur.publieurs import PublieurMQTT

        recus, connecte = [], threading.Event()
        abonne = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        abonne.on_connect = lambda c, u, f, rc, p: (c.subscribe("salle/test/#"), connecte.set())
        abonne.on_message = lambda c, u, msg: recus.append((msg.topic, msg.payload.decode(), msg.retain))
        abonne.connect("127.0.0.1", self.port)
        abonne.loop_start()
        self.assertTrue(connecte.wait(5))
        time.sleep(0.3)

        publieur = PublieurMQTT("127.0.0.1", self.port, "test", log=lambda *_: None)
        publieur.publier(MESURE)
        publieur.client.publish("salle/test/etat", json.dumps({"etat": "vert"}), qos=1, retain=True)
        time.sleep(0.5)
        publieur.fermer()
        self.assertIn(("salle/test/capteurs", json.dumps(MESURE, separators=(",", ":")), False), recus)

        # Un nouvel abonné reçoit immédiatement le dernier état retenu.
        retenus, pret = [], threading.Event()
        second = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        second.on_connect = lambda c, u, f, rc, p: c.subscribe("salle/test/etat")
        second.on_message = lambda c, u, msg: (retenus.append(msg.retain), pret.set())
        second.connect("127.0.0.1", self.port)
        second.loop_start()
        self.assertTrue(pret.wait(5))
        self.assertEqual(retenus, [True])
        for client in (abonne, second):
            client.disconnect()
            client.loop_stop()

    def test_jokers(self):
        from outils.mini_broker import correspond

        self.assertTrue(correspond("salle/+/capteurs", "salle/abc/capteurs"))
        self.assertTrue(correspond("salle/#", "salle/abc/etat"))
        self.assertTrue(correspond("salle/#", "salle"))
        self.assertFalse(correspond("salle/+/etat", "salle/abc/capteurs"))
        self.assertFalse(correspond("#", "$SYS/broker"))


class TestAPIFactice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer

        from outils.api_factice import Magasin, creer_gestionnaire

        cls.magasin = Magasin(CAPACITE, 500, 3)
        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), creer_gestionnaire(cls.magasin))
        cls.base = f"http://127.0.0.1:{cls.serveur.server_address[1]}"
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def lire(self, chemin):
        with urllib.request.urlopen(self.base + chemin, timeout=5) as r:
            return r.status, dict(r.headers), json.load(r)

    def test_1_aucune_donnee(self):
        with self.assertRaises(urllib.error.HTTPError) as erreur:
            self.lire("/etat")
        self.assertEqual(erreur.exception.code, 404)
        erreur.exception.close()
        self.assertEqual(self.lire("/historique")[2], [])

    def test_2_endpoints_du_contrat(self):
        for m in jouer("demo").mesures[:80]:
            self.magasin.ajouter(m)
        self.magasin.ajouter({**MESURE, "temp": 999})                 # ignorée
        statut, entetes, etat = self.lire("/etat")
        self.assertEqual(statut, 200)
        self.assertEqual(entetes.get("Access-Control-Allow-Origin"), "*")
        self.assertEqual(valider_etat(etat["etat"]), [])
        self.assertEqual(valider_mesure(etat["derniere_mesure"]), [])
        historique = self.lire("/historique?limite=10")[2]
        self.assertEqual(len(historique), 10)
        self.assertLessEqual(historique[0]["ts"], historique[-1]["ts"])
        self.assertIn("compteur", historique[0])
        stats = self.lire("/stats")[2]
        self.assertEqual(stats["nb_mesures"], 80)
        self.assertEqual(stats["mesures_invalides"], 1)
        self.assertAlmostEqual(sum(stats["part_etats"].values()), 1.0, places=2)

    def test_3_sert_le_dashboard(self):
        with urllib.request.urlopen(self.base + "/dashboard/", timeout=5) as r:
            self.assertIn(b"Salle d'\xc3\xa9tude intelligente", r.read())
        with self.assertRaises(urllib.error.HTTPError) as erreur:
            urllib.request.urlopen(self.base + "/dashboard/../commun/contrat.py", timeout=5)
        erreur.exception.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
