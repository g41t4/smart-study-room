"""Mini broker MQTT 3.1.1 en Python pur, pour tester sans installer Mosquitto.

À utiliser seulement en développement, sur un seul PC : il gère CONNECT, PUBLISH
(QoS 0, 1 et 2 en entrée, redistribué en QoS 0), SUBSCRIBE avec jokers + et #,
messages retenus (retain), PING et messages de dernière volonté. Pas de
persistance, pas d'authentification, pas de TLS : pour l'intégration, utilisez
Mosquitto (partie B) ou un broker public.

    py outils/mini_broker.py              # écoute sur le port 1883
    py outils/mini_broker.py -v           # affiche chaque message publié
    py outils/mini_broker.py --port 1884
"""
from __future__ import annotations

import argparse
import asyncio
import struct
import sys
from datetime import datetime

CONNECT, CONNACK, PUBLISH, PUBACK, PUBREC, PUBREL, PUBCOMP = 1, 2, 3, 4, 5, 6, 7
SUBSCRIBE, SUBACK, UNSUBSCRIBE, UNSUBACK, PINGREQ, PINGRESP, DISCONNECT = 8, 9, 10, 11, 12, 13, 14


def correspond(filtre: str, topic: str) -> bool:
    """Vrai si le topic correspond au filtre d'abonnement (jokers + et #)."""
    if topic.startswith("$") and not filtre.startswith("$"):
        return False
    f, t = filtre.split("/"), topic.split("/")
    for i, niveau in enumerate(f):
        if niveau == "#":
            return True
        if i >= len(t) or (niveau != "+" and niveau != t[i]):
            return False
    return len(f) == len(t)


def encoder_longueur(n: int) -> bytes:
    sortie = bytearray()
    while True:
        octet, n = n % 128, n // 128
        sortie.append(octet | (0x80 if n else 0))
        if not n:
            return bytes(sortie)


def chaine(texte: str) -> bytes:
    donnees = texte.encode("utf-8")
    return struct.pack("!H", len(donnees)) + donnees


def paquet_publish(topic: str, contenu: bytes, retain: bool = False) -> bytes:
    corps = chaine(topic) + contenu
    return bytes([(PUBLISH << 4) | (1 if retain else 0)]) + encoder_longueur(len(corps)) + corps


class Client:
    def __init__(self, broker: "Broker", lecteur, ecrivain):
        self.broker, self.lecteur, self.ecrivain = broker, lecteur, ecrivain
        self.id = "?"
        self.abonnements: set[str] = set()
        self.volonte = None
        self.propre = False

    def envoyer(self, donnees: bytes):
        if not self.ecrivain.is_closing():
            self.ecrivain.write(donnees)

    async def lire_paquet(self):
        entete = await self.lecteur.readexactly(1)
        longueur, multiplicateur = 0, 1
        for _ in range(4):
            octet = (await self.lecteur.readexactly(1))[0]
            longueur += (octet & 0x7F) * multiplicateur
            if not octet & 0x80:
                break
            multiplicateur *= 128
        corps = await self.lecteur.readexactly(longueur) if longueur else b""
        return entete[0] >> 4, entete[0] & 0x0F, corps

    async def servir(self):
        try:
            type_, _, corps = await asyncio.wait_for(self.lire_paquet(), 10)
            if type_ != CONNECT or not self.connecter(corps):
                return
            while True:
                type_, drapeaux, corps = await self.lire_paquet()
                if type_ == PUBLISH:
                    self.recevoir_publish(drapeaux, corps)
                elif type_ == PUBREL:
                    self.envoyer(bytes([PUBCOMP << 4, 2]) + corps[:2])
                elif type_ == SUBSCRIBE:
                    self.abonner(corps)
                elif type_ == UNSUBSCRIBE:
                    self.desabonner(corps)
                elif type_ == PINGREQ:
                    self.envoyer(bytes([PINGRESP << 4, 0]))
                elif type_ == DISCONNECT:
                    self.propre = True
                    return
                await self.ecrivain.drain()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, OSError):
            pass
        finally:
            self.broker.deconnecter(self)

    def connecter(self, corps: bytes) -> bool:
        pos = 2 + struct.unpack("!H", corps[:2])[0]
        niveau, drapeaux = corps[pos], corps[pos + 1]
        pos += 4                                          # niveau, drapeaux, keepalive
        if niveau not in (3, 4):                          # MQTT 3.1 et 3.1.1 seulement
            self.envoyer(bytes([CONNACK << 4, 2, 0, 1]))
            return False

        def lire():
            nonlocal pos
            n = struct.unpack("!H", corps[pos:pos + 2])[0]
            valeur = corps[pos + 2:pos + 2 + n]
            pos += 2 + n
            return valeur

        self.id = lire().decode("utf-8", "replace") or f"anonyme-{id(self):x}"
        if drapeaux & 0x04:                               # message de dernière volonté
            topic = lire().decode("utf-8", "replace")
            self.volonte = (topic, lire(), bool(drapeaux & 0x20))
        self.envoyer(bytes([CONNACK << 4, 2, 0, 0]))
        self.broker.journal(f"+ connexion de {self.id}")
        return True

    def recevoir_publish(self, drapeaux: int, corps: bytes):
        qos, retain = (drapeaux >> 1) & 3, bool(drapeaux & 1)
        n = struct.unpack("!H", corps[:2])[0]
        topic = corps[2:2 + n].decode("utf-8", "replace")
        pos = 2 + n
        if qos:
            ident = corps[pos:pos + 2]
            pos += 2
            self.envoyer(bytes([(PUBACK if qos == 1 else PUBREC) << 4, 2]) + ident)
        self.broker.distribuer(topic, corps[pos:], retain, self.id)

    def abonner(self, corps: bytes):
        ident, pos, nouveaux = corps[:2], 2, []
        while pos < len(corps):
            n = struct.unpack("!H", corps[pos:pos + 2])[0]
            nouveaux.append(corps[pos + 2:pos + 2 + n].decode("utf-8", "replace"))
            pos += 3 + n                                  # longueur + filtre + octet de QoS
        self.abonnements.update(nouveaux)
        self.broker.journal(f"  {self.id} s'abonne à {', '.join(nouveaux)}")
        accordes = bytes(len(nouveaux))                   # QoS 0 accordée pour chaque filtre
        self.envoyer(bytes([SUBACK << 4]) + encoder_longueur(2 + len(accordes)) + ident + accordes)
        for topic, contenu in list(self.broker.retenus.items()):   # messages retenus
            if any(correspond(f, topic) for f in nouveaux):
                self.envoyer(paquet_publish(topic, contenu, retain=True))

    def desabonner(self, corps: bytes):
        ident, pos = corps[:2], 2
        while pos < len(corps):
            n = struct.unpack("!H", corps[pos:pos + 2])[0]
            self.abonnements.discard(corps[pos + 2:pos + 2 + n].decode("utf-8", "replace"))
            pos += 2 + n
        self.envoyer(bytes([UNSUBACK << 4, 2]) + ident)


class Broker:
    def __init__(self, verbeux: bool = False):
        self.clients: set[Client] = set()
        self.retenus: dict[str, bytes] = {}
        self.verbeux = verbeux
        self.nb_messages = 0

    def journal(self, texte: str):
        print(f"{datetime.now():%H:%M:%S} {texte}", flush=True)

    async def accueillir(self, lecteur, ecrivain):
        client = Client(self, lecteur, ecrivain)
        self.clients.add(client)
        await client.servir()

    def distribuer(self, topic: str, contenu: bytes, retain: bool, emetteur: str = ""):
        self.nb_messages += 1
        if retain:
            if contenu:
                self.retenus[topic] = contenu
            else:
                self.retenus.pop(topic, None)            # contenu vide = efface le message retenu
        if self.verbeux:
            apercu = contenu[:160].decode("utf-8", "replace")
            self.journal(f"  {topic}{' [retain]' if retain else ''} {apercu}")
        paquet = paquet_publish(topic, contenu)
        for client in list(self.clients):
            if any(correspond(f, topic) for f in client.abonnements):
                client.envoyer(paquet)

    def deconnecter(self, client: Client):
        if client not in self.clients:
            return
        self.clients.discard(client)
        if client.volonte and not client.propre:
            self.distribuer(*client.volonte)
        client.ecrivain.close()
        self.journal(f"- déconnexion de {client.id}")


async def lancer(hote: str, port: int, verbeux: bool):
    broker = Broker(verbeux)
    serveur = await asyncio.start_server(broker.accueillir, hote, port)
    broker.journal(f"Mini broker MQTT à l'écoute sur {hote}:{port} (Ctrl+C pour arrêter)")
    async with serveur:
        await serveur.serve_forever()


def main(argv=None):
    for flux in (sys.stdout, sys.stderr):
        flux.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Mini broker MQTT de développement (remplace Mosquitto en local).")
    p.add_argument("--hote", default="0.0.0.0", help="interface d'écoute (défaut : toutes)")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("-v", "--verbeux", action="store_true", help="affiche chaque message")
    args = p.parse_args(argv)
    try:
        asyncio.run(lancer(args.hote, args.port, args.verbeux))
    except KeyboardInterrupt:
        print("Arrêt du mini broker.")
    except OSError as e:
        sys.exit(f"Impossible d'écouter sur le port {args.port} ({e}). Mosquitto tourne déjà ? "
                 f"Essayez --port 1884.")


if __name__ == "__main__":
    main()
