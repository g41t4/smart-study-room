"""Modèle simplifié d'une salle d'étude et scénarios de simulation.

Le modèle produit les mêmes grandeurs que les capteurs de la partie A :

- passages à la porte (2 × HC-SR04)  -> compteurs cumulés d'entrées et de sorties ;
- mouvement (PIR HC-SR501)           -> 0 ou 1, peu fiable pour une personne immobile ;
- bruit (KY-038)                     -> amplitude max - min sur 100 ms (ADC 0 à 4095) ;
- température / humidité (DHT22)     -> évoluent lentement avec l'occupation.

Toutes les valeurs sont bruitées (bruit de mesure + événements aléatoires) pour que
les graphiques soient crédibles et pour tester le filtrage côté backend.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

# ------------------------------------------------------------------------------------
# Modèle physique de la salle
# ------------------------------------------------------------------------------------
BRUIT_AMBIANT = 65          # ventilation, couloir (amplitude moyenne salle vide)
BRUIT_PAR_PERSONNE = 9      # pages, claviers, chaises (personne qui révise)
BRUIT_PAR_PARLEUR = 75      # personne qui discute
TAU_TEMPERATURE = 900       # constante de temps thermique de la salle (s)
TAU_HUMIDITE = 1200


@dataclass
class Salle:
    capacite: int = 20
    graine: int | None = None
    erreur_comptage: float = 0.0   # probabilité qu'un passage ne soit pas compté
    temp_base: float = 21.0        # température de la salle vide (°C)
    hum_base: float = 44.0         # humidité de la salle vide (%)

    def __post_init__(self):
        self.rng = random.Random(self.graine)
        self.presents = 0          # personnes réellement présentes (vérité terrain)
        self.entrees = 0           # cumuls comptés par l'ESP32 depuis son démarrage
        self.sorties = 0
        self.bavardage = 0.0       # 0 = silence, 1 = tout le monde discute
        self.temp = self.temp_base
        self.hum = self.hum_base
        self._passage_recent = False

    # --- passages à la porte ----------------------------------------------------
    def installer(self, presents: int):
        """Place `presents` personnes dans la salle (déjà entrées et comptées)."""
        self.presents = self.entrees = presents
        self.sorties = 0
        self.temp = self.temp_base + 0.12 * presents
        self.hum = self.hum_base + 0.45 * presents

    def entree(self):
        self.presents += 1
        self._passage_recent = True
        if self.rng.random() >= self.erreur_comptage:
            self.entrees += 1

    def sortie(self) -> bool:
        if self.presents == 0:
            return False
        self.presents -= 1
        self._passage_recent = True
        if self.rng.random() >= self.erreur_comptage:
            self.sorties += 1
        return True

    def redemarrer_esp32(self):
        """Simule un redémarrage de l'ESP32 : les cumuls repartent de zéro."""
        self.entrees = self.sorties = 0

    # --- évolution lente ------------------------------------------------------------
    def evoluer(self, dt: float):
        """Fait évoluer température et humidité pendant dt secondes.

        Chaque occupant dégage environ 100 W et de la vapeur d'eau : la salle tend vers
        une température d'équilibre qui monte avec l'occupation (≈ +0,12 °C/personne),
        avec l'inertie d'une pièce (constante de temps ≈ 15 min).
        """
        if dt <= 0:
            return
        r = self.rng
        cible_t = self.temp_base + 0.12 * self.presents
        cible_h = self.hum_base + 0.45 * self.presents
        echelle = math.sqrt(min(dt, 120) / 3)
        self.temp += (cible_t - self.temp) * (1 - math.exp(-dt / TAU_TEMPERATURE))
        self.temp += r.gauss(0, 0.015) * echelle
        self.hum += (cible_h - self.hum) * (1 - math.exp(-dt / TAU_HUMIDITE))
        self.hum += r.gauss(0, 0.06) * echelle

    # --- lecture des capteurs -----------------------------------------------------
    def mesurer(self) -> dict:
        """Une lecture de tous les capteurs (sans l'horodatage)."""
        return {
            "entrees": self.entrees,
            "sorties": self.sorties,
            "pir": self._lire_pir(),
            "bruit": self._lire_bruit(),
            "temp": round(self.temp + self.rng.gauss(0, 0.05), 1),
            "hum": round(min(100.0, max(0.0, self.hum + self.rng.gauss(0, 0.3))), 1),
        }

    def _lire_pir(self) -> int:
        """Le PIR détecte un mouvement, pas une présence : une personne qui révise sans
        bouger n'est pas vue. Plus il y a de monde, plus un mouvement est probable."""
        if self._passage_recent:
            self._passage_recent = False
            return 1
        if self.presents == 0:
            return 1 if self.rng.random() < 0.005 else 0      # rare fausse détection
        p = 1 - (1 - 0.30) ** self.presents
        if self.bavardage > 0.5:
            p = max(p, 0.9)
        return 1 if self.rng.random() < p else 0

    def _lire_bruit(self) -> int:
        """Amplitude max - min sur 100 ms, comme la partie A la calcule sur l'ESP32."""
        r = self.rng
        bruit = r.gauss(BRUIT_AMBIANT, 12)
        if self.presents:
            bruit += self.presents * max(0.0, r.gauss(BRUIT_PAR_PERSONNE, 3))
            parleurs = self.presents * self.bavardage      # voix indépendantes : l'écart-type
            if parleurs > 0:                              # croît comme la racine du nombre
                bruit += max(0.0, r.gauss(BRUIT_PAR_PARLEUR * parleurs, 25 * math.sqrt(parleurs)))
        # bruits impulsifs (chaise, porte, objet qui tombe) : le KY-038 y est très sensible
        if r.random() < 0.008 + 0.003 * self.presents:
            bruit += r.uniform(200, 700)
        return int(min(4095, max(0, round(bruit))))


# ------------------------------------------------------------------------------------
# Scénarios : une suite de phases
# ------------------------------------------------------------------------------------
@dataclass
class Phase:
    nom: str
    duree: float                    # durée simulée (s)
    cible: int | None = None        # présents visés en fin de phase (None : pas de passage)
    bavardage: float = 0.0          # part des présents qui discutent (0 à 1)
    action: str | None = None       # "redemarrage_esp32" ou "messages_invalides"
    temp_base: float | None = None  # température de la salle vide pendant la phase
    va_et_vient: bool = True        # pauses aléatoires (désactivées pour une démo nette)


@dataclass
class Scenario:
    nom: str
    description: str
    construire: object               # fonction capacite -> liste de Phase
    presents_initiaux: int = 0
    conseil: str = ""
    heure_depart: float | None = None  # heure locale de début (None : maintenant)

    def phases(self, capacite: int) -> list[Phase]:
        return self.construire(capacite)

    def duree(self, capacite: int) -> float:
        return sum(p.duree for p in self.phases(capacite))


def _demo(c):
    stable = {"va_et_vient": False}          # démonstration lisible : pas de pauses au hasard
    return [
        Phase("Salle vide", 45, 0),
        Phase("Arrivée des premiers étudiants", 90, 8, 0.05, **stable),
        Phase("Révision calme", 45, 8, 0.02, **stable),
        Phase("Discussion animée (pic de bruit)", 40, 8, 1.0, **stable),
        Phase("Retour au calme", 40, 8, 0.02, **stable),
        Phase("Remplissage jusqu'à la capacité", 150, c, 0.05, **stable),
        Phase("Salle pleine", 60, c, 0.05, **stable),
        Phase("Départ général", 110, 0, 0.12, **stable),
        Phase("Salle vide", 45, 0),
    ]


SCENARIOS: dict[str, Scenario] = {
    "vide": Scenario(
        "vide", "Salle vide et calme : LED verte attendue",
        lambda c: [Phase("Salle vide", 120, 0)]),
    "arrivee": Scenario(
        "arrivee", "Arrivée progressive de 12 étudiants, puis révision calme : vert -> orange",
        lambda c: [Phase("Salle vide", 30, 0),
                   Phase("Arrivée progressive", 300, 12, 0.05),
                   Phase("Révision calme", 120, 12, 0.02)]),
    "pic_bruit": Scenario(
        "pic_bruit", "8 étudiants calmes, une discussion éclate puis le calme revient : orange -> rouge -> orange",
        lambda c: [Phase("Révision calme", 60, 8, 0.02),
                   Phase("Discussion animée", 60, 8, 1.0),
                   Phase("Retour au calme", 90, 8, 0.02)],
        presents_initiaux=8),
    "pleine": Scenario(
        "pleine", "La salle se remplit jusqu'à la capacité : orange -> rouge",
        lambda c: [Phase("Remplissage", 240, c, 0.05),
                   Phase("Salle pleine", 120, c, 0.05, va_et_vient=False),
                   Phase("Quelques départs", 90, c - 3, 0.05)],
        presents_initiaux=5),
    "depart": Scenario(
        "depart", "Départ général d'une salle occupée : orange -> vert",
        lambda c: [Phase("Salle occupée", 60, 10, 0.03),
                   Phase("Départ général", 120, 0, 0.3),
                   Phase("Salle vide", 60, 0)],
        presents_initiaux=10),
    "demo": Scenario(
        "demo", "Enchaîne tous les cas de la checklist finale (vert, orange, rouge bruit, "
                "rouge plein, retour au vert)", _demo,
        conseil="--vitesse 4 : environ 2 min 30 de démonstration"),
    "redemarrage": Scenario(
        "redemarrage", "L'ESP32 redémarre (cumuls remis à 0) alors que 10 personnes sont "
                       "là : le backend doit garder compteur = 10",
        lambda c: [Phase("Salle occupée", 45, 10, 0.03),
                   Phase("Redémarrage de l'ESP32", 45, 10, 0.03, action="redemarrage_esp32"),
                   Phase("Quelques sorties après redémarrage", 90, 6, 0.03)],
        presents_initiaux=10),
    "invalide": Scenario(
        "invalide", "Envoie des messages mal formés (test de la validation pydantic du backend)",
        lambda c: [Phase("Messages valides", 15, 3),
                   Phase("Messages invalides", 15, 3, action="messages_invalides"),
                   Phase("Messages valides", 15, 3)],
        presents_initiaux=3),
    "journee": Scenario(
        "journee", "Une journée complète 8 h - 20 h avec une affluence réaliste",
        lambda c: phases_journee(1, c, random.Random(7), ouverture_seule=True),
        conseil="--vitesse 120 : 12 h en 6 min", heure_depart=8.0),
}


# ------------------------------------------------------------------------------------
# Profil d'affluence réaliste (journée type, historique de plusieurs semaines)
# ------------------------------------------------------------------------------------
# Taux d'occupation moyen (part de la capacité) selon l'heure locale, un jour de semaine.
PROFIL_HORAIRE = [(8.0, 0.05), (8.5, 0.15), (9.5, 0.50), (10.5, 0.80), (11.5, 0.85),
                  (12.25, 0.45), (13.5, 0.50), (14.25, 0.90), (15.5, 1.00), (16.5, 0.90),
                  (17.5, 0.65), (18.5, 0.40), (19.5, 0.15), (20.0, 0.0)]
FACTEUR_JOUR = [0.85, 1.00, 0.75, 0.95, 0.65, 0.45, 0.0]        # lundi ... dimanche
HORAIRES = {0: (8, 20), 1: (8, 20), 2: (8, 20), 3: (8, 20), 4: (8, 20), 5: (9, 14), 6: None}
CRENEAU = 15 * 60       # une phase par quart d'heure


def taux_affluence(heure: float, jour_semaine: int) -> float:
    """Taux d'occupation attendu (0 à 1+) à une heure locale donnée."""
    horaires = HORAIRES[jour_semaine]
    if horaires is None or not horaires[0] <= heure < horaires[1]:
        return 0.0
    points = PROFIL_HORAIRE
    if heure <= points[0][0]:
        taux = points[0][1]
    else:
        taux = points[-1][1]
        for (h1, t1), (h2, t2) in zip(points, points[1:]):
            if h1 <= heure < h2:
                taux = t1 + (t2 - t1) * (heure - h1) / (h2 - h1)
                break
    fermeture = horaires[1]
    if fermeture - heure < 0.75:                  # la salle se vide avant la fermeture
        taux *= max(0.0, (fermeture - heure) / 0.75)
    return taux * FACTEUR_JOUR[jour_semaine]


def temperature_base(heure: float) -> float:
    """Température de la salle vide : chauffage la journée, plus frais la nuit."""
    if 7 <= heure <= 21:
        return 19.8 + 1.4 * math.sin(math.pi * (heure - 7) / 14)
    return 19.2


def phases_journee(jour_semaine: int, capacite: int, rng: random.Random,
                   facteur: float = 1.0, ouverture_seule: bool = False) -> list[Phase]:
    """Phases d'un quart d'heure pour une journée (heure locale).

    jour_semaine : 0 = lundi ... 6 = dimanche (le scénario « journee » prend un mardi).
    facteur : affluence générale (ex. 1.2 en période d'examens).
    ouverture_seule : ne garde que 8 h - 20 h (scénario « journee » de démonstration).
    """
    phases = []
    facteur_jour = facteur * max(0.5, rng.gauss(1.0, 0.10))     # variation d'un jour à l'autre
    for q in range(24 * 4):
        heure = q / 4
        if ouverture_seule and not 8 <= heure < 20:
            continue
        taux = taux_affluence(heure + 0.125, jour_semaine) * facteur_jour
        cible = 0 if taux == 0 else int(round(capacite * taux * max(0.0, rng.gauss(1.0, 0.08))))
        cible = min(capacite, cible)
        bavardage = 0.0
        if cible:
            bavardage = 0.04 + (0.10 if 12 <= heure < 14 else 0.0)
            if rng.random() < 0.045:                     # un groupe se met à discuter
                bavardage = rng.uniform(0.6, 1.0)
        nom = f"{int(heure):02d}h{int(heure * 60) % 60:02d} : {cible} personnes visées"
        phases.append(Phase(nom, CRENEAU, cible, bavardage, temp_base=temperature_base(heure)))
    return phases


def phases_historique(premier_jour: date, semaines: int, capacite: int,
                      rng: random.Random) -> list[Phase]:
    """Plusieurs semaines de fonctionnement, avec une affluence qui augmente à
    l'approche des examens (facteur 0,85 la 1re semaine -> 1,3 la dernière)."""
    phases = []
    for j in range(semaines * 7):
        semaine = j // 7
        facteur = 0.85 + (0.45 * semaine / max(1, semaines - 1))
        jour_semaine = (premier_jour + timedelta(days=j)).weekday()
        phases += phases_journee(jour_semaine, capacite, rng, facteur)
    return phases


def debut_utc(jour: date, decalage_heures: int) -> datetime:
    """Minuit heure locale du jour donné, exprimé en UTC."""
    minuit = datetime(jour.year, jour.month, jour.day, tzinfo=timezone.utc)
    return minuit - timedelta(hours=decalage_heures)
