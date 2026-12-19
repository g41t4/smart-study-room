"""API factice : imite le backend (partie B) pour développer le dashboard sans lui.

Expose les endpoints du contrat (paragraphe 3.5) avec le CORS activé :
    GET /etat                 dernier état (format 3.3) + dernière mesure
    GET /historique?limite=N  dernières mesures (format 3.2 + compteur + etat)
    GET /stats                moyennes, pic d'occupation, durée de chaque état
et sert le dashboard sur http://localhost:8000/dashboard/ (aucun problème de CORS).

Deux sources de données :
    --source interne (défaut)  le simulateur tourne dans l'API : rien d'autre à lancer
    --source mqtt              écoute le vrai topic (simulateur, ESP32 Wokwi...) ;
                               avec --publier-etat, publie aussi l'état (retain) pour les LED

    py outils/api_factice.py
    py outils/api_factice.py --scenario journee --vitesse 60
    py outils/api_factice.py --source mqtt --broker localhost --publier-etat
Seule la bibliothèque standard est utilisée (plus paho-mqtt en mode mqtt).
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import threading
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from commun.contrat import (BROKER, CAPACITE, ETATS, FENETRE_BRUIT, FILTRE_BRUIT, GROUPE, PORT,  # noqa: E402
                            SEUIL_BRUIT, CalculateurEtat, lire_horodatage, topic_capteurs,
                            topic_etat, valider_mesure)

DOSSIER_DASHBOARD = RACINE / "dashboard"
TAILLE_MAX = 20000


class Magasin:
    """Garde les mesures reçues en mémoire et calcule l'état comme le ferait B."""

    def __init__(self, capacite: int, seuil_bruit: float, fenetre: int, filtre: str = FILTRE_BRUIT):
        self.calcul = CalculateurEtat(capacite, seuil_bruit, fenetre, filtre)
        self.points: deque = deque(maxlen=TAILLE_MAX)
        self.dernier_etat = None
        self.verrou = threading.Lock()
        self.invalides = 0
        self.seuil_bruit = seuil_bruit

    def ajouter(self, mesure: dict) -> dict | None:
        erreurs = valider_mesure(mesure)
        if erreurs:
            self.invalides += 1
            print(f"Mesure ignorée : {'; '.join(erreurs)}", flush=True)
            return None
        with self.verrou:
            etat = self.calcul.traiter(mesure)
            point = {k: mesure[k] for k in ("ts", "entrees", "sorties", "pir", "bruit", "temp", "hum")}
            point.update(compteur=etat["compteur"], etat=etat["etat"],
                         bruit_filtre=round(self.calcul.bruit_filtre, 1))
            self.points.append(point)
            self.dernier_etat = etat
        return etat

    def etat(self):
        with self.verrou:
            if not self.dernier_etat:
                return None
            return {"etat": dict(self.dernier_etat), "derniere_mesure": dict(self.points[-1]),
                    "seuil_bruit": self.seuil_bruit}

    def historique(self, limite: int) -> list:
        with self.verrou:
            return list(self.points)[-limite:]

    def stats(self) -> dict:
        with self.verrou:
            points = list(self.points)
        if not points:
            return {"nb_mesures": 0}
        n = len(points)
        capacite = self.calcul.capacite
        pic = max(points, key=lambda p: p["compteur"])
        durees = dict.fromkeys(ETATS, 0.0)
        instants = [lire_horodatage(p["ts"]) for p in points]
        for p, debut, fin in zip(points, instants, instants[1:]):
            durees[p["etat"]] += max(0.0, (fin - debut).total_seconds())
        total = sum(durees.values()) or 1.0
        return {
            "nb_mesures": n,
            "depuis": points[0]["ts"],
            "jusqua": points[-1]["ts"],
            "capacite": capacite,
            "compteur_moyen": round(sum(p["compteur"] for p in points) / n, 2),
            "taux_occupation_moyen": round(sum(p["compteur"] for p in points) / n / capacite, 3),
            "pic_occupation": {"compteur": pic["compteur"], "ts": pic["ts"]},
            "bruit_moyen": round(sum(p["bruit"] for p in points) / n, 1),
            "bruit_max": max(p["bruit"] for p in points),
            "temp_moyenne": round(sum(p["temp"] for p in points) / n, 2),
            "hum_moyenne": round(sum(p["hum"] for p in points) / n, 1),
            "duree_etats_s": {k: round(v) for k, v in durees.items()},
            "part_etats": {k: round(v / total, 3) for k, v in durees.items()},
            "mesures_invalides": self.invalides,
        }


def creer_gestionnaire(magasin: Magasin):
    class Gestionnaire(BaseHTTPRequestHandler):
        server_version = "APIFactice/1.0"

        def log_message(self, format, *args):        # journal discret
            pass

        def _entetes_cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")

        def _json(self, code: int, donnees):
            corps = json.dumps(donnees, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(corps)))
            self.send_header("Cache-Control", "no-store")
            self._entetes_cors()
            self.end_headers()
            self.wfile.write(corps)

        def do_OPTIONS(self):
            self.send_response(204)
            self._entetes_cors()
            self.end_headers()

        def do_GET(self):
            url = urlparse(self.path)
            chemin = url.path.rstrip("/") or "/"
            if chemin == "/etat":
                etat = magasin.etat()
                if etat is None:
                    return self._json(404, {"detail": "Aucune mesure reçue pour l'instant"})
                return self._json(200, etat)
            if chemin == "/historique":
                try:
                    limite = int(parse_qs(url.query).get("limite", ["100"])[0])
                except ValueError:
                    return self._json(422, {"detail": "limite doit être un entier"})
                return self._json(200, magasin.historique(max(1, min(limite, TAILLE_MAX))))
            if chemin == "/stats":
                return self._json(200, magasin.stats())
            if chemin == "/":
                return self._json(200, {
                    "service": "API factice de la partie C (imite le backend B)",
                    "endpoints": ["/etat", "/historique?limite=100", "/stats"],
                    "dashboard": "/dashboard/"})
            if chemin == "/dashboard" or chemin.startswith("/dashboard/"):
                return self._fichier(url.path[len("/dashboard"):].lstrip("/") or "index.html")
            return self._json(404, {"detail": "Endpoint inconnu"})

        def _fichier(self, relatif: str):
            fichier = (DOSSIER_DASHBOARD / relatif).resolve()
            if DOSSIER_DASHBOARD.resolve() not in fichier.parents or not fichier.is_file():
                return self._json(404, {"detail": "Fichier introuvable"})
            contenu = fichier.read_bytes()
            type_mime = mimetypes.guess_type(fichier.name)[0] or "application/octet-stream"
            if type_mime.startswith("text/") or type_mime.endswith("javascript"):
                type_mime += "; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", type_mime)
            self.send_header("Content-Length", str(len(contenu)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(contenu)

    return Gestionnaire


def demarrer_simulation(magasin: Magasin, args) -> threading.Event:
    """Fait tourner le simulateur dans un thread, en boucle, sans broker."""
    from simulateur.modele_salle import SCENARIOS, Salle
    from simulateur.moteur import Moteur
    from simulateur.publieurs import PublieurRappel

    scenario = SCENARIOS[args.scenario]
    salle = Salle(capacite=args.capacite, graine=args.graine)
    salle.installer(scenario.presents_initiaux)
    moteur = Moteur(salle, [PublieurRappel(magasin.ajouter)], intervalle=args.intervalle,
                    vitesse=args.vitesse)
    threading.Thread(target=moteur.executer, args=(scenario.phases(args.capacite), True),
                     daemon=True).start()
    print(f"Simulation interne : scénario « {args.scenario} » en boucle, vitesse ×{args.vitesse:g}")
    return moteur.arret


def demarrer_mqtt(magasin: Magasin, args):
    import paho.mqtt.client as mqtt

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print(f"Connexion MQTT refusée : {reason_code}")
            return
        client.subscribe(topic_capteurs(args.groupe))
        print(f"✓ MQTT : écoute de {topic_capteurs(args.groupe)}"
              + (f", publication de l'état sur {topic_etat(args.groupe)}" if args.publier_etat else ""))

    def on_message(client, userdata, msg):
        try:
            mesure = json.loads(msg.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            magasin.invalides += 1
            print("Message ignoré : JSON invalide", flush=True)
            return
        etat = magasin.ajouter(mesure)
        if etat and args.publier_etat:
            client.publish(topic_etat(args.groupe), json.dumps(etat), qos=1, retain=True)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(1, 10)
    client.connect_async(args.broker, args.port, keepalive=30)
    client.loop_start()
    return client


def main(argv=None):
    for flux in (sys.stdout, sys.stderr):
        flux.reconfigure(encoding="utf-8", errors="replace")
    from simulateur.modele_salle import SCENARIOS

    p = argparse.ArgumentParser(description="API factice (imite le backend B) pour tester le dashboard.")
    p.add_argument("--port-http", type=int, default=8000, help="port de l'API (défaut : 8000)")
    p.add_argument("--hote", default="0.0.0.0", help="interface d'écoute (défaut : toutes)")
    p.add_argument("--source", choices=["interne", "mqtt"], default="interne")
    p.add_argument("--scenario", choices=list(SCENARIOS), default="demo", help="source interne : scénario joué en boucle")
    p.add_argument("--vitesse", type=float, default=2.0, help="source interne : accélération du temps")
    p.add_argument("--intervalle", type=float, default=3.0)
    p.add_argument("--graine", type=int)
    p.add_argument("--broker", default=BROKER)
    p.add_argument("--port", type=int, default=PORT, help="port du broker MQTT")
    p.add_argument("--groupe", default=GROUPE)
    p.add_argument("--publier-etat", action="store_true", help="source mqtt : publie l'état calculé (retain)")
    p.add_argument("--capacite", type=int, default=CAPACITE)
    p.add_argument("--seuil-bruit", type=float, default=SEUIL_BRUIT)
    p.add_argument("--fenetre", type=int, default=FENETRE_BRUIT, help="filtrage du bruit : nombre de mesures")
    p.add_argument("--filtre", choices=["moyenne", "mediane"], default=FILTRE_BRUIT,
                   help="filtrage du bruit : moyenne ou médiane glissante")
    args = p.parse_args(argv)
    if args.vitesse <= 0:
        p.error("--vitesse doit être strictement positive pour l'API")

    magasin = Magasin(args.capacite, args.seuil_bruit, args.fenetre, args.filtre)
    if args.source == "interne":
        demarrer_simulation(magasin, args)
    else:
        demarrer_mqtt(magasin, args)

    try:
        serveur = ThreadingHTTPServer((args.hote, args.port_http), creer_gestionnaire(magasin))
    except OSError as e:
        sys.exit(f"Port {args.port_http} indisponible ({e}) : essayez --port-http 8001.")
    print(f"API factice : http://localhost:{args.port_http}/etat  |  "
          f"dashboard : http://localhost:{args.port_http}/dashboard/  (Ctrl+C pour arrêter)", flush=True)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        print("Arrêt de l'API factice.")
    finally:
        serveur.server_close()


if __name__ == "__main__":
    main()
