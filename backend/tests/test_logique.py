"""Tests de la logique d'état et de la base, sans broker ni API.
Lancement (depuis backend/) :  python -m unittest discover tests -v
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import base  # noqa: E402
import stats  # noqa: E402
from logique import Salle, calculer_couleur  # noqa: E402
from modeles import Mesure, normaliser_ts  # noqa: E402


def m(e, s, pir=0, bruit=100, ts="2026-12-01T10:00:00Z", temp=22.0, hum=45.0):
    return {"ts": ts, "entrees": e, "sorties": s, "pir": pir, "bruit": bruit,
            "temp": temp, "hum": hum}


def salle(**kw):
    defauts = dict(capacite=3, seuil_bruit=500, fenetre_bruit=1, filtre_bruit="moyenne",
                   regle="fiche", remise_zero_heure=None)
    defauts.update(kw)
    return Salle(**defauts)


class TestCouleur(unittest.TestCase):
    def test_regle_fiche(self):
        self.assertEqual(calculer_couleur(0, False, 20), "vert")
        self.assertEqual(calculer_couleur(3, False, 20), "orange")
        self.assertEqual(calculer_couleur(0, True, 20), "rouge")
        self.assertEqual(calculer_couleur(20, False, 20), "rouge")

    def test_regle_occupation(self):
        self.assertEqual(calculer_couleur(0, True, 20, "occupation"), "vert")   # bruit ignoré
        self.assertEqual(calculer_couleur(15, False, 20, "occupation"), "vert")
        self.assertEqual(calculer_couleur(16, False, 20, "occupation"), "orange")
        self.assertEqual(calculer_couleur(20, False, 20, "occupation"), "rouge")


class TestSalle(unittest.TestCase):
    def test_checklist(self):
        s = salle()
        self.assertEqual(s.traiter(m(0, 0))["etat"]["etat"], "vert")
        r = s.traiter(m(1, 0, pir=1))
        self.assertEqual((r["etat"]["compteur"], r["etat"]["etat"]), (1, "orange"))
        self.assertEqual(s.traiter(m(1, 0, bruit=2000))["etat"]["etat"], "rouge")
        self.assertEqual(s.traiter(m(3, 0))["etat"]["etat"], "rouge")   # pleine
        self.assertEqual(s.traiter(m(3, 1))["etat"]["etat"], "orange")
        self.assertEqual(s.traiter(m(3, 3))["etat"]["etat"], "vert")

    def test_jamais_negatif(self):
        self.assertEqual(salle().traiter(m(0, 4))["etat"]["compteur"], 0)

    def test_message_perdu(self):
        s = salle()
        s.traiter(m(1, 0))
        self.assertEqual(s.traiter(m(4, 1))["etat"]["compteur"], 3)

    def test_redemarrage_esp32(self):
        s = salle(capacite=20)
        s.traiter(m(14, 4))                       # 10 personnes (scénario P5 de C)
        r = s.traiter(m(0, 0))                    # l'ESP32 redémarre
        self.assertTrue(r["redemarrage"])
        self.assertEqual(r["etat"]["compteur"], 10)
        self.assertEqual(s.traiter(m(1, 0))["etat"]["compteur"], 11)

    def test_mediane_ignore_pic_isole(self):
        s = salle(capacite=20, fenetre_bruit=5, filtre_bruit="mediane")
        for b in (100, 100, 100, 100):
            s.traiter(m(0, 0, bruit=b))
        r = s.traiter(m(0, 0, bruit=4000))        # claquement de porte
        self.assertFalse(r["etat"]["bruit_eleve"])
        s.traiter(m(0, 0, bruit=900))
        r = s.traiter(m(0, 0, bruit=900))         # 3 valeurs hautes sur 5
        self.assertTrue(r["etat"]["bruit_eleve"])
        self.assertEqual(r["mesure"]["bruit_filtre"], 900.0)

    def test_remise_a_zero_nocturne(self):
        # 3 h locale = 2 h UTC avec un décalage de +1 h
        s = salle(capacite=20, remise_zero_heure=3, silence_minutes=30, decalage_heure_locale=1)
        s.traiter(m(4, 0, pir=1, ts="2026-12-01T22:00:00Z"))
        r = s.traiter(m(4, 0, ts="2026-12-02T01:59:00Z"))     # 2 h 59 locale
        self.assertEqual(r["etat"]["compteur"], 4)
        r = s.traiter(m(4, 0, ts="2026-12-02T02:00:00Z"))     # 3 h locale, silence
        self.assertTrue(r["remise_a_zero"])
        self.assertEqual(r["etat"]["compteur"], 0)
        # les cumuls de l'ESP32 n'ont pas bougé : le compteur reste à 0
        self.assertEqual(s.traiter(m(5, 0, ts="2026-12-02T07:00:00Z"))["etat"]["compteur"], 1)

    def test_pas_de_remise_si_mouvement(self):
        s = salle(capacite=20, remise_zero_heure=3, silence_minutes=30, decalage_heure_locale=1)
        s.traiter(m(4, 0, pir=1, ts="2026-12-02T01:50:00Z"))
        r = s.traiter(m(4, 0, ts="2026-12-02T02:05:00Z"))
        self.assertEqual(r["etat"]["compteur"], 4)


class TestValidation(unittest.TestCase):
    def test_message_esp32(self):
        # Exactement ce que publie le sketch de la partie A
        x = Mesure.model_validate({"ts": "2026-12-01T14:32:17", "entrees": 12, "sorties": 9,
                                   "pir": 1, "bruit": 340, "temp": 22.5, "hum": 48.0})
        self.assertEqual(x.bruit, 340)

    def test_champs_en_plus_ignores(self):
        Mesure.model_validate({"entrees": 1, "sorties": 0, "pir": 1, "bruit": 3, "rssi": -60})

    def test_invalides(self):
        for d in [{"entrees": 1}, {"entrees": -1, "sorties": 0, "pir": 0, "bruit": 1},
                  {"entrees": 1, "sorties": 0, "pir": 3, "bruit": 1},
                  {"entrees": 1, "sorties": 0, "pir": 0, "bruit": "fort"},
                  {"entrees": 1, "sorties": 0, "pir": 0, "bruit": 1, "hum": 150}]:
            with self.assertRaises(Exception):
                Mesure.model_validate(d)

    def test_nan_et_null(self):
        x = Mesure.model_validate({"entrees": 0, "sorties": 0, "pir": 0, "bruit": 1,
                                   "temp": float("nan"), "hum": None})
        self.assertIsNone(x.temp)

    def test_ts(self):
        self.assertEqual(normaliser_ts("2026-12-01T11:15:30+01:00"), "2026-12-01T10:15:30Z")
        self.assertEqual(normaliser_ts("2026-12-01T10:15:30Z"), "2026-12-01T10:15:30Z")
        # Sans fuseau (ESP32 de la partie A) ou en 1970 : heure de réception
        self.assertNotEqual(normaliser_ts("2026-12-01T14:32:17"), "2026-12-01T14:32:17Z")
        self.assertFalse(normaliser_ts("1970-01-01T00:00:10Z").startswith("1970"))
        self.assertTrue(normaliser_ts(None).endswith("Z"))


class TestBase(unittest.TestCase):
    def test_persistance_et_stats(self):
        with tempfile.TemporaryDirectory() as d:
            base.initialiser(Path(d) / "t.db")
            s = salle(capacite=20)
            for i, (e, so) in enumerate([(0, 0), (2, 0), (3, 1), (3, 3)]):
                r = s.traiter(m(e, so, pir=1, ts=f"2026-12-01T10:0{i}:00Z"))
                base.inserer_mesure(r["mesure"])
                base.inserer_etat(r["etat"])
            base.inserer_rejet("2026-12-01T10:00:30Z", "xk92/salle/mesures", "pir: trop grand", "{}")

            hist = base.dernieres_mesures(100)
            self.assertEqual(len(hist), 4)
            self.assertEqual(set(hist[0]), {"ts", "entrees", "sorties", "pir", "bruit", "temp",
                                            "hum", "compteur", "etat", "bruit_filtre"})
            self.assertEqual(base.dernieres_mesures(2)[-1]["ts"], "2026-12-01T10:03:00Z")
            self.assertEqual(base.dernier_etat()["etat"], "vert")

            # « Redémarrage du backend » : nouvel objet restauré depuis la base
            s2 = salle(capacite=20)
            s2.restaurer(base.derniere_mesure(), base.dernier_mouvement_ts())
            self.assertEqual(s2.traiter(m(4, 3))["etat"]["compteur"], 1)

            st = stats.calculer(base.mesures_depuis(None), base.etats_depuis(None),
                                None, "2026-12-01T10:05:00Z", 20, base.nb_rejets())
            self.assertEqual(st["pic_occupation"]["compteur"], 2)
            self.assertEqual(st["duree_etats_s"], {"vert": 60 + 120, "orange": 120, "rouge": 0})
            self.assertEqual(st["part_etats"]["orange"], 0.4)
            self.assertEqual(st["mesures_invalides"], 1)
            self.assertEqual(st["taux_occupation_moyen"], 0.05)


if __name__ == "__main__":
    unittest.main()
