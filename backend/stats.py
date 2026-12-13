"""Calcul des statistiques pour GET /stats (format P3 proposé par la partie C)."""
from datetime import datetime, timezone
from typing import Optional


def _dt(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def _moyenne(valeurs) -> Optional[float]:
    v = [x for x in valeurs if x is not None]
    return round(sum(v) / len(v), 2) if v else None


def calculer(mesures: list[dict], etats: list[dict], debut: Optional[str], fin: str,
             capacite: int, nb_invalides: int) -> dict:
    compteur_moyen = _moyenne(m["compteur"] for m in mesures)
    res = {
        "nb_mesures": len(mesures),
        "depuis": debut or (mesures[0]["ts"] if mesures else None),
        "jusqua": fin,
        "capacite": capacite,
        "compteur_moyen": compteur_moyen,
        "taux_occupation_moyen": round(compteur_moyen / capacite, 3) if compteur_moyen is not None and capacite else None,
        "pic_occupation": None,
        "bruit_moyen": _moyenne(m["bruit"] for m in mesures),
        "bruit_max": max((m["bruit"] for m in mesures), default=None),
        "temp_moyenne": _moyenne(m["temp"] for m in mesures),
        "hum_moyenne": _moyenne(m["hum"] for m in mesures),
        "duree_etats_s": {"vert": 0, "orange": 0, "rouge": 0},
        "part_etats": {"vert": 0.0, "orange": 0.0, "rouge": 0.0},
        "temps_confort_pourcent": None,   # % des mesures entre 20 et 25 °C
        "mesures_invalides": nb_invalides,
    }
    if mesures:
        pic = max(mesures, key=lambda m: m["compteur"])
        res["pic_occupation"] = {"compteur": pic["compteur"], "ts": pic["ts"]}
        temps = [m["temp"] for m in mesures if m["temp"] is not None]
        if temps:
            ok = sum(1 for t in temps if 20 <= t <= 25)
            res["temps_confort_pourcent"] = round(100 * ok / len(temps), 1)

    # Durée de chaque état : de chaque changement d'état au suivant (ou à la fin).
    t_fin = _dt(fin)
    t_debut = _dt(debut) if debut else None
    for i, e in enumerate(etats):
        t0 = _dt(e["ts"])
        if t_debut and t0 < t_debut:
            t0 = t_debut
        t1 = _dt(etats[i + 1]["ts"]) if i + 1 < len(etats) else t_fin
        if t1 > t0:
            res["duree_etats_s"][e["etat"]] += int((t1 - t0).total_seconds())
    total = sum(res["duree_etats_s"].values())
    if total:
        res["part_etats"] = {k: round(v / total, 3) for k, v in res["duree_etats_s"].items()}
    return res
