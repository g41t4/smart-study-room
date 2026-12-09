"""Contrat commun du projet « Salle d'étude intelligente » (référence Python).

Ce module traduit en code le fichier docs/contrat.md : topics MQTT, format des
messages, règles de calcul de l'état (vert / orange / rouge). Il est utilisé par le
simulateur, l'API factice et l'analyse de la partie C, et peut servir de référence à
la partie B. Toute modification doit être validée par les trois membres du groupe.
"""
from __future__ import annotations

import math
import statistics
from collections import deque
from datetime import datetime, timezone

# --- Paramètres partagés (à figer ensemble en séance 0) ----------------------------
GROUPE = "salle-xk92"   # préfixe unique du groupe : à remplacer par la valeur choisie
BROKER = "localhost"    # "broker.hivemq.com" ou "test.mosquitto.org" en intégration
PORT = 1883
CAPACITE = 20           # nombre de places de la salle
SEUIL_BRUIT = 500       # amplitude max - min du KY-038 sur 100 ms (ADC 12 bits, 0-4095)
FENETRE_BRUIT = 3       # filtrage sur les 3 dernières mesures
FILTRE_BRUIT = "moyenne"  # "moyenne" (proposition initiale) ou "mediane" (recommandé par l'analyse)
DECALAGE_HEURE_LOCALE = 1   # heure locale = UTC + 1 h (à adapter) ; les ts restent en UTC

ETATS = ("vert", "orange", "rouge")
LIBELLES = {
    "vert": "Libre et calme",
    "orange": "Occupée mais calme",
    "rouge": "Bruyante ou pleine",
}

# Champs du message de mesure (paragraphe 3.2 du contrat), dans l'ordre d'envoi.
CHAMPS_ENTIERS = ("entrees", "sorties", "pir", "bruit")
CHAMPS_REELS = ("temp", "hum")
CHAMPS_MESURE = ("ts",) + CHAMPS_ENTIERS + CHAMPS_REELS
LIMITES = {
    "entrees": (0, 10**7), "sorties": (0, 10**7), "pir": (0, 1), "bruit": (0, 4095),
    "temp": (-20.0, 60.0), "hum": (0.0, 100.0),
}


def topic_capteurs(groupe: str = GROUPE) -> str:
    """Topic sur lequel l'ESP32 (ou le simulateur) publie les mesures."""
    return f"salle/{groupe}/capteurs"


def topic_etat(groupe: str = GROUPE) -> str:
    """Topic sur lequel le backend publie l'état calculé (retain activé)."""
    return f"salle/{groupe}/etat"


def horodatage(instant: datetime | None = None) -> str:
    """Horodatage ISO 8601 en UTC, à la seconde : 2026-12-01T10:15:30Z."""
    instant = instant or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lire_horodatage(texte: str) -> datetime:
    """Inverse de horodatage() ; une date sans fuseau est considérée en UTC."""
    instant = datetime.fromisoformat(texte.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(timezone.utc)


def valider_mesure(mesure) -> list[str]:
    """Vérifie qu'un message respecte le format 3.2. Renvoie la liste des erreurs.

    Les champs en plus sont tolérés (ils sont ignorés). Une liste vide = message valide.
    """
    if not isinstance(mesure, dict):
        return ["le message n'est pas un objet JSON"]
    erreurs = [f"champ manquant : {c}" for c in CHAMPS_MESURE if c not in mesure]

    if "ts" in mesure:
        try:
            if not isinstance(mesure["ts"], str):
                raise ValueError
            lire_horodatage(mesure["ts"])
        except ValueError:
            erreurs.append("ts doit être une date ISO 8601 (ex. 2026-12-01T10:15:30Z)")

    for champ in CHAMPS_ENTIERS + CHAMPS_REELS:
        if champ not in mesure:
            continue
        valeur = mesure[champ]
        entier = champ in CHAMPS_ENTIERS
        if isinstance(valeur, bool) or not isinstance(valeur, int if entier else (int, float)):
            erreurs.append(f"{champ} doit être un {'entier' if entier else 'nombre'} (reçu {valeur!r})")
            continue
        if not math.isfinite(valeur):
            erreurs.append(f"{champ} n'est pas un nombre fini")
            continue
        bas, haut = LIMITES[champ]
        if not bas <= valeur <= haut:
            erreurs.append(f"{champ} = {valeur} hors de la plage [{bas}, {haut}]")
    return erreurs


def valider_etat(etat) -> list[str]:
    """Vérifie qu'un message d'état (backend -> ESP32 / dashboard) respecte le format 3.3."""
    if not isinstance(etat, dict):
        return ["l'état n'est pas un objet JSON"]
    erreurs = [f"champ manquant : {c}" for c in ("ts", "compteur", "capacite", "bruit_eleve", "etat")
               if c not in etat]
    if "etat" in etat and etat["etat"] not in ETATS:
        erreurs.append(f"etat doit valoir {' | '.join(ETATS)} (reçu {etat['etat']!r})")
    if "bruit_eleve" in etat and not isinstance(etat["bruit_eleve"], bool):
        erreurs.append("bruit_eleve doit être true ou false")
    for champ in ("compteur", "capacite"):
        valeur = etat.get(champ)
        if champ in etat and (isinstance(valeur, bool) or not isinstance(valeur, int) or valeur < 0):
            erreurs.append(f"{champ} doit être un entier positif (reçu {valeur!r})")
    return erreurs


def etat_salle(compteur: int, bruit_eleve: bool, capacite: int = CAPACITE) -> str:
    """Règles du paragraphe 3.4 (identiques au guide des LED de la fiche).

    rouge  : bruit au-dessus du seuil, ou compteur >= capacité
    vert   : compteur = 0 et bruit sous le seuil
    orange : compteur > 0, bruit sous le seuil, salle non pleine
    """
    if bruit_eleve or compteur >= capacite:
        return "rouge"
    return "vert" if compteur == 0 else "orange"


class CalculateurEtat:
    """Calcule l'état (format 3.3) à partir des mesures successives (format 3.2).

    - compteur = max(0, entrees - sorties), en tolérant un redémarrage de l'ESP32 : si
      les cumuls diminuent, ils sont repartis de zéro, donc l'occupation d'avant le
      redémarrage est gardée comme base ;
    - le bruit est filtré sur les `fenetre` dernières mesures (moyenne ou médiane
      glissante), car le KY-038 donne des valeurs très instables si on les lit brutes
      (un claquement de porte isolé ne doit pas faire passer la salle au rouge).
    """

    def __init__(self, capacite: int = CAPACITE, seuil_bruit: float = SEUIL_BRUIT,
                 fenetre: int = FENETRE_BRUIT, filtre: str = FILTRE_BRUIT):
        if filtre not in ("moyenne", "mediane"):
            raise ValueError("filtre doit valoir 'moyenne' ou 'mediane'")
        self.capacite = capacite
        self.seuil_bruit = seuil_bruit
        self.filtre = filtre
        self._bruits = deque(maxlen=max(1, fenetre))
        self._base = 0
        self._derniers_cumuls = None
        self.compteur = 0
        self.bruit_filtre = 0.0
        self.redemarrages = 0

    def traiter(self, mesure: dict) -> dict:
        entrees, sorties = mesure["entrees"], mesure["sorties"]
        if self._derniers_cumuls and (entrees < self._derniers_cumuls[0]
                                      or sorties < self._derniers_cumuls[1]):
            self._base = self.compteur          # l'ESP32 a redémarré
            self.redemarrages += 1
        self._derniers_cumuls = (entrees, sorties)
        self.compteur = max(0, self._base + entrees - sorties)

        self._bruits.append(mesure["bruit"])
        if self.filtre == "mediane":
            self.bruit_filtre = float(statistics.median(self._bruits))
        else:
            self.bruit_filtre = sum(self._bruits) / len(self._bruits)
        bruit_eleve = self.bruit_filtre > self.seuil_bruit
        return {
            "ts": mesure["ts"],
            "compteur": self.compteur,
            "capacite": self.capacite,
            "bruit_eleve": bruit_eleve,
            "etat": etat_salle(self.compteur, bruit_eleve, self.capacite),
        }
