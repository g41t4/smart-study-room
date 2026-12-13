"""Logique d'état de la salle, sans MQTT ni base de données : on peut donc la
tester seule (voir tests/test_logique.py).

Deux règles de couleur sont disponibles (choix du groupe, voir README) :

"fiche" (fiche du projet et guide, avec le bruit) :
    rouge  : bruit filtré au-dessus du seuil, ou compteur >= capacité
    orange : compteur > 0, bruit sous le seuil, salle non pleine
    vert   : compteur = 0 et bruit sous le seuil

"occupation" (contrat docs/contrat.md de la partie A, sans le bruit) :
    vert   : compteur < 80 % de la capacité
    orange : 80 % <= compteur < capacité
    rouge  : compteur >= capacité
"""
import statistics
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Optional


def calculer_couleur(compteur: int, bruit_eleve: bool, capacite: int, regle: str = "fiche") -> str:
    if regle == "occupation":
        if compteur >= capacite:
            return "rouge"
        if compteur >= 0.8 * capacite:
            return "orange"
        return "vert"
    if bruit_eleve or compteur >= capacite:
        return "rouge"
    if compteur > 0:
        return "orange"
    return "vert"


def vers_datetime(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


class Salle:
    """Garde l'état courant de la salle entre deux messages.

    Occupation : l'ESP32 envoie des cumuls (entrées et sorties depuis son
    démarrage). On additionne les DIFFÉRENCES entre deux messages, ce qui :
      - tolère un message perdu (le cumul suivant contient tout) ;
      - tolère un redémarrage de l'ESP32 : si un cumul diminue, l'ESP32 est
        reparti de zéro, on garde l'occupation courante et on ajoute les
        nouveaux cumuls (équivaut à la proposition P5 de la partie C) ;
      - permet de remettre le compteur à zéro la nuit (proposition P6).
    Le compteur ne descend jamais sous 0.
    """

    def __init__(self, capacite: int, seuil_bruit: float, fenetre_bruit: int = 5,
                 filtre_bruit: str = "mediane", regle: str = "fiche",
                 remise_zero_heure: Optional[int] = 3, silence_minutes: int = 30,
                 decalage_heure_locale: float = 1):
        self.capacite = capacite
        self.seuil_bruit = seuil_bruit
        self.filtre_bruit = filtre_bruit
        self.regle = regle
        self.remise_zero_heure = remise_zero_heure
        self.silence = timedelta(minutes=silence_minutes)
        self.decalage = timedelta(hours=decalage_heure_locale)
        self.compteur = 0
        self.dern_entrees: Optional[int] = None
        self.dern_sorties: Optional[int] = None
        self.dern_mouvement: Optional[datetime] = None
        self.historique_bruit: deque = deque(maxlen=max(1, fenetre_bruit))

    def restaurer(self, derniere_mesure: Optional[dict], dernier_mouvement_ts: Optional[str],
                  derniers_bruits: Optional[list] = None) -> None:
        """Reprend l'état après un redémarrage du backend, à partir de la base."""
        if derniere_mesure:
            self.compteur = derniere_mesure["compteur"]
            self.dern_entrees = derniere_mesure["entrees"]
            self.dern_sorties = derniere_mesure["sorties"]
        if dernier_mouvement_ts:
            self.dern_mouvement = vers_datetime(dernier_mouvement_ts)
        for b in derniers_bruits or []:
            self.historique_bruit.append(float(b))

    def _mettre_a_jour_compteur(self, entrees: int, sorties: int) -> bool:
        """Renvoie True si un redémarrage de l'ESP32 a été détecté."""
        if self.dern_entrees is None:
            d_e, d_s, redemarrage = entrees, sorties, False   # toute première mesure
        elif entrees < self.dern_entrees or sorties < self.dern_sorties:
            d_e, d_s, redemarrage = entrees, sorties, True
        else:
            d_e = entrees - self.dern_entrees
            d_s = sorties - self.dern_sorties
            redemarrage = False
        self.compteur = max(0, self.compteur + d_e - d_s)
        self.dern_entrees, self.dern_sorties = entrees, sorties
        return redemarrage

    def _filtrer_bruit(self, bruit: float) -> float:
        # Le KY-038 est instable : on filtre sur les dernières mesures pour qu'un
        # claquement de porte isolé ne fasse pas passer la salle au rouge.
        self.historique_bruit.append(float(bruit))
        if self.filtre_bruit == "mediane":
            return float(statistics.median(self.historique_bruit))
        return sum(self.historique_bruit) / len(self.historique_bruit)

    def _remise_a_zero_nocturne(self, instant: datetime) -> bool:
        if self.remise_zero_heure is None or self.compteur == 0:
            return False
        if (instant + self.decalage).hour != self.remise_zero_heure:
            return False
        if self.dern_mouvement and instant - self.dern_mouvement < self.silence:
            return False
        self.compteur = 0
        return True

    def traiter(self, mesure: dict) -> dict:
        """Prend une mesure validée (avec ts normalisé en UTC) et renvoie :
        {"mesure": ligne à stocker, "etat": état à publier,
         "redemarrage": bool, "remise_a_zero": bool}"""
        ts = mesure["ts"]
        instant = vers_datetime(ts)
        if self.dern_mouvement is None:
            self.dern_mouvement = instant   # démarre le chrono du silence
        if mesure["pir"] == 1:
            self.dern_mouvement = instant

        redemarrage = self._mettre_a_jour_compteur(mesure["entrees"], mesure["sorties"])
        remise = self._remise_a_zero_nocturne(instant)

        bruit_filtre = self._filtrer_bruit(mesure["bruit"])
        bruit_eleve = bruit_filtre > self.seuil_bruit
        couleur = calculer_couleur(self.compteur, bruit_eleve, self.capacite, self.regle)

        etat = {
            "ts": ts,
            "compteur": self.compteur,
            "capacite": self.capacite,
            "bruit_eleve": bruit_eleve,
            "etat": couleur,
        }
        ligne = {
            "ts": ts,
            "entrees": mesure["entrees"],
            "sorties": mesure["sorties"],
            "pir": mesure["pir"],
            "bruit": float(mesure["bruit"]),
            "temp": mesure.get("temp"),
            "hum": mesure.get("hum"),
            "compteur": self.compteur,
            "etat": couleur,
            "bruit_filtre": round(bruit_filtre, 1),
        }
        return {"mesure": ligne, "etat": etat, "redemarrage": redemarrage, "remise_a_zero": remise}
