"""Moteur de simulation : fait vivre la salle dans le temps et publie les mesures.

Comme l'ESP32 de la partie A, le moteur publie :
- une mesure périodique toutes les `intervalle` secondes (2 à 5 s dans le contrat) ;
- une mesure immédiatement après chaque entrée ou sortie.

Le temps est simulé : avec --vitesse 60, une heure simulée dure une minute réelle et
les horodatages avancent 60 fois plus vite (utile pour générer un long historique).
Avec --vitesse 0, tout est calculé sans attendre.
"""
from __future__ import annotations

import json
import math
import queue
import random
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from commun.contrat import (CalculateurEtat, FENETRE_BRUIT, SEUIL_BRUIT, horodatage,
                            lire_horodatage)
from simulateur.modele_salle import Phase, Salle
from simulateur.publieurs import en_json

DEBIT_PORTE = 0.5          # au plus une personne toutes les 2 s à la porte
VA_ET_VIENT = 0.00015      # probabilité par seconde et par présent de faire une pause
PAUSE = (60, 600)          # durée d'une pause (s) : la personne sort puis revient

COULEURS = {"vert": "\033[92m", "orange": "\033[33m", "rouge": "\033[91m"}
GRAS, RESET = "\033[1m", "\033[0m"

AIDE_INTERACTIF = """
Mode interactif : tapez une commande puis Entrée
  e [n]  entrée de n personnes (A puis B)      s [n]  sortie de n personnes (B puis A)
  b      active / coupe une discussion bruyante  r      redémarrage de l'ESP32
  i      envoie des messages invalides           q      quitter
"""


def poisson(rng: random.Random, lam: float) -> int:
    """Tirage d'une loi de Poisson de moyenne lam (nombre d'événements)."""
    if lam <= 0:
        return 0
    if lam > 30:
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    seuil, k, produit = math.exp(-lam), 0, rng.random()
    while produit > seuil:
        k += 1
        produit *= rng.random()
    return k


class Moteur:
    def __init__(self, salle: Salle, publieurs: list, intervalle: float = 3.0,
                 vitesse: float = 1.0, debut: datetime | None = None, journal=None,
                 couleurs: bool = False, seuil_bruit: float = SEUIL_BRUIT,
                 fenetre: int = FENETRE_BRUIT):
        self.salle = salle
        self.publieurs = publieurs
        self.intervalle = intervalle
        self.vitesse = vitesse
        self.debut = debut or datetime.now(timezone.utc).replace(microsecond=0)
        self.journal = journal
        self.couleurs = couleurs
        self.rng = random.Random(salle.rng.random())
        self.attendu = CalculateurEtat(salle.capacite, seuil_bruit, fenetre)
        self.arret = threading.Event()
        self.t = 0.0                     # secondes simulées depuis le début
        self.phase: Phase | None = None
        self.nb_mesures = 0
        self._t0_reel = None
        self._dernier_log = 0.0
        self._retours: list[float] = []  # instants de retour des personnes en pause

    # ------------------------------------------------------------------ temps
    def instant(self) -> datetime:
        return self.debut + timedelta(seconds=self.t)

    def _avancer(self, t_cible: float):
        self.salle.evoluer(t_cible - self.t)
        self.t = t_cible
        if self.vitesse <= 0:
            return
        if self._t0_reel is None:
            self._t0_reel = time.monotonic() - self.t / self.vitesse
        delai = self._t0_reel + self.t / self.vitesse - time.monotonic()
        while delai > 0 and not self.arret.is_set():      # attente interruptible
            time.sleep(min(delai, 0.2))
            delai = self._t0_reel + self.t / self.vitesse - time.monotonic()

    # ------------------------------------------------------------- déroulement
    def executer(self, phases: list[Phase], boucle: bool = False):
        self.phase = phases[0] if phases else None
        self._publier("demarrage")
        tour = 0
        while not self.arret.is_set():
            tour += 1
            if boucle and tour > 1:
                self._log(f"\n↻ Le scénario recommence (tour {tour})")
            for numero, phase in enumerate(phases, 1):
                if self.arret.is_set():
                    break
                self._jouer(phase, numero, len(phases))
            if not boucle:
                break

    def _jouer(self, phase: Phase, numero: int, total: int):
        self.phase = phase
        cible = "" if phase.cible is None else f", {phase.cible} présents visés"
        self._log(f"\n── Phase {numero}/{total} : {phase.nom} ({phase.duree:.0f} s simulées{cible}) ──")
        if phase.temp_base is not None:
            self.salle.temp_base = phase.temp_base
        self.salle.bavardage = phase.bavardage
        if phase.action == "redemarrage_esp32":
            self.redemarrer_esp32()
        elif phase.action == "messages_invalides":
            self.envoyer_messages_invalides()

        fin = self.t + phase.duree
        while self.t < fin - 1e-6 and not self.arret.is_set():
            pas = min(self.intervalle * self.rng.uniform(0.85, 1.15), fin - self.t)
            if fin - (self.t + pas) < self.intervalle / 2:   # pas de mesure trop rapprochée
                pas = fin - self.t
            depart = self.t
            for decalage, sens in self._passages(phase, fin - self.t, pas):
                self._avancer(depart + decalage)
                if sens == "entree":
                    self.salle.entree()
                elif not self.salle.sortie():
                    continue
                self._publier(sens)                 # publication immédiate, comme l'ESP32
            self._avancer(depart + pas)
            self._publier("periodique")

    def _passages(self, phase: Phase, restant: float, pas: float) -> list[tuple[float, str]]:
        """Entrées et sorties pendant `pas` secondes, pour tendre vers la cible."""
        if phase.cible is None:
            return []
        s, r = self.salle, self.rng
        entrees = sorties = 0
        ecart = phase.cible - (s.presents + len(self._retours))   # places des gens en pause gardées
        if ecart:
            debit = min(DEBIT_PORTE, abs(ecart) / max(restant, pas) * 2.5)
            n = min(abs(ecart), poisson(r, debit * pas))
            if ecart > 0:
                entrees += n
            else:
                sorties += n
        evenements = ([(r.uniform(0, pas), "entree") for _ in range(entrees)]
                      + [(r.uniform(0, pas), "sortie") for _ in range(sorties)])
        # pauses (appel, café...) : la personne sort puis revient quelques minutes après
        if phase.cible == 0:
            self._retours.clear()                     # à la fermeture, personne ne revient
        else:
            if phase.va_et_vient:
                for _ in range(poisson(r, VA_ET_VIENT * s.presents * pas)):
                    instant = r.uniform(0, pas)
                    evenements.append((instant, "sortie"))
                    self._retours.append(self.t + instant + r.uniform(*PAUSE))
            fin_pas = self.t + pas
            evenements += [(x - self.t, "entree") for x in self._retours if x < fin_pas]
            self._retours = [x for x in self._retours if x >= fin_pas]
        return sorted(evenements)

    # --------------------------------------------------------------- actions
    def redemarrer_esp32(self):
        self.salle.redemarrer_esp32()
        self._log(f"⟳ Redémarrage simulé de l'ESP32 : cumuls remis à 0 alors que "
                  f"{self.salle.presents} personnes sont présentes")
        self._publier("redemarrage")

    def envoyer_messages_invalides(self):
        base = {"ts": horodatage(self.instant()), **self.salle.mesurer()}
        cas = [
            ("JSON mal formé (message coupé)", en_json(base)[:-15]),
            ("champ manquant : bruit", en_json({k: v for k, v in base.items() if k != "bruit"})),
            ("température absurde : 150 °C", en_json({**base, "temp": 150.0})),
            ("type incorrect : entrees en texte", en_json({**base, "entrees": "trois"})),
            ("DHT en échec : temp = null", en_json({**base, "temp": None})),
            ("PIR hors domaine : pir = 2", en_json({**base, "pir": 2})),
            ("bruit négatif : -40", en_json({**base, "bruit": -40})),
            ("pas du JSON du tout", "bonjour"),
        ]
        for description, texte in cas:
            self._avancer(self.t + 1)
            for p in self.publieurs:
                p.publier_brut(texte)
            self._log(f"  ✗ message invalide envoyé : {description}")

    # ----------------------------------------------------------- publication
    def _publier(self, motif: str) -> dict:
        mesure = {"ts": horodatage(self.instant()), **self.salle.mesurer()}
        info = {"presents": self.salle.presents, "bavardage": self.salle.bavardage,
                "motif": motif, "phase": self.phase.nom if self.phase else ""}
        for p in self.publieurs:
            p.publier(mesure, info)
        self.nb_mesures += 1
        etat = self.attendu.traiter(mesure)
        if self.journal:
            self._log_mesure(mesure, etat, motif)
        return mesure

    def _log(self, texte: str):
        if self.journal:
            self.journal(texte)

    def _log_mesure(self, m: dict, etat: dict, motif: str):
        evenement = motif in ("entree", "sortie", "redemarrage")
        maintenant = time.monotonic()
        if not evenement and self.vitesse > 4 and maintenant - self._dernier_log < 0.5:
            return                              # à grande vitesse, on n'affiche pas tout
        self._dernier_log = maintenant
        heure = self.instant().astimezone().strftime("%H:%M:%S")
        couleur = etat["etat"]
        if self.couleurs:
            couleur = f"{COULEURS[couleur]}{GRAS}{couleur:<6}{RESET}"
        marque = {"entree": "▲ entrée (A puis B)", "sortie": "▼ sortie (B puis A)",
                  "redemarrage": "⟳ après redémarrage", "demarrage": "premier message"}.get(motif, "")
        self.journal(
            f"{heure}  présents {self.salle.presents:2d}/{self.salle.capacite}  "
            f"E={m['entrees']:<3d} S={m['sorties']:<3d} PIR={m['pir']}  "
            f"bruit={m['bruit']:4d}  {m['temp']:4.1f} °C {m['hum']:4.1f} %  "
            f"→ état attendu {couleur} (compteur {etat['compteur']})  {marque}")

    def fermer(self):
        for p in self.publieurs:
            p.fermer()

    # ------------------------------------------------------------ interactif
    def executer_interactif(self):
        commandes: queue.Queue = queue.Queue()

        def lire_clavier():
            while True:
                try:
                    ligne = input()
                except (EOFError, KeyboardInterrupt):
                    commandes.put("q")
                    return
                commandes.put(ligne.strip().lower())

        threading.Thread(target=lire_clavier, daemon=True).start()
        self._log(AIDE_INTERACTIF)
        self.phase = Phase("Mode interactif", math.inf, None)
        self.salle.bavardage = 0.02
        facteur = self.vitesse if self.vitesse > 0 else 1.0
        t0 = time.monotonic()
        self._publier("demarrage")
        prochaine = self.intervalle
        while not self.arret.is_set():
            try:
                commande = commandes.get(timeout=0.2)
            except queue.Empty:
                commande = None
            maintenant = (time.monotonic() - t0) * facteur
            self.salle.evoluer(maintenant - self.t)
            self.t = maintenant
            if commande is not None and not self._commande(commande):
                break
            if self.t >= prochaine:
                self._publier("periodique")
                prochaine = self.t + self.intervalle

    def _commande(self, commande: str) -> bool:
        morceaux = commande.replace("+", "e ").replace("-", "s ").split()
        if not morceaux:
            self._log(AIDE_INTERACTIF)
            return True
        action = morceaux[0][0]
        n = int(morceaux[1]) if len(morceaux) > 1 and morceaux[1].isdigit() else 1
        if action == "q":
            return False
        if action == "e":
            for _ in range(n):
                self.salle.entree()
                self._publier("entree")
        elif action == "s":
            for _ in range(n):
                if self.salle.sortie():
                    self._publier("sortie")
        elif action == "b":
            self.salle.bavardage = 0.02 if self.salle.bavardage > 0.5 else 1.0
            self._log("Discussion bruyante " + ("ACTIVÉE" if self.salle.bavardage > 0.5 else "arrêtée"))
        elif action == "r":
            self.redemarrer_esp32()
        elif action == "i":
            self.envoyer_messages_invalides()
        else:
            self._log(AIDE_INTERACTIF)
        return True


def rejouer(chemin, publieurs: list, vitesse: float = 1.0, garder_ts: bool = False,
            journal=None, arret: threading.Event | None = None) -> int:
    """Rejoue un fichier enregistré avec --enregistrer (une mesure JSON par ligne).

    Les écarts entre horodatages sont respectés (divisés par la vitesse). Par défaut
    les horodatages sont décalés pour commencer maintenant ; --garder-ts les conserve.
    """
    arret = arret or threading.Event()
    maintenant = datetime.now(timezone.utc).replace(microsecond=0)
    debut_reel, premier, nb = time.monotonic(), None, 0
    for ligne in Path(chemin).read_text(encoding="utf-8").splitlines():
        if arret.is_set():
            break
        if not ligne.strip():
            continue
        try:
            mesure = json.loads(ligne)
            instant = lire_horodatage(mesure["ts"])
        except (ValueError, TypeError, KeyError):
            for p in publieurs:                 # message invalide enregistré : renvoyé tel quel
                p.publier_brut(ligne)
            continue
        premier = premier or instant
        ecart = (instant - premier).total_seconds()
        if vitesse > 0:
            delai = debut_reel + ecart / vitesse - time.monotonic()
            while delai > 0 and not arret.is_set():
                time.sleep(min(delai, 0.2))
                delai = debut_reel + ecart / vitesse - time.monotonic()
        if not garder_ts:
            mesure["ts"] = horodatage(maintenant + (instant - premier))
        for p in publieurs:
            p.publier(mesure, {})
        nb += 1
        if journal:
            journal(f"↻ {en_json(mesure)}")
    return nb
