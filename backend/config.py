"""Chargement de la configuration du backend.

Les valeurs viennent de config.json. Chacune peut être remplacée par une
variable d'environnement en MAJUSCULES (ex. BROKER_HOTE=localhost), pratique
pour basculer entre le broker public et un Mosquitto local sans modifier le
fichier. Pour une liste (topics_mesures), séparez les valeurs par des virgules.
"""
import json
import os
from pathlib import Path

DOSSIER = Path(__file__).resolve().parent

_DEFAUTS = {
    "broker_hote": "broker.hivemq.com",
    "broker_port": 1883,
    "topics_mesures": ["xk92/salle/mesures"],
    "topic_led": "xk92/salle/led",
    "topic_etat": "xk92/salle/etat",
    "capacite": 20,
    "regle_couleur": "fiche",
    "seuil_bruit": 500,
    "filtre_bruit": "mediane",
    "fenetre_bruit": 5,
    "remise_zero_heure": 3,
    "remise_zero_silence_minutes": 30,
    "decalage_heure_locale": 1,
    "chemin_base": "salle.db",
    "api_port": 8000,
}


def _convertir(texte: str, modele):
    if isinstance(modele, list):
        return [t.strip() for t in texte.split(",") if t.strip()]
    if isinstance(modele, bool):
        return texte.lower() in ("1", "true", "oui", "yes")
    if isinstance(modele, int):
        return int(texte)
    if isinstance(modele, float):
        return float(texte)
    return texte


def _charger() -> dict:
    conf = dict(_DEFAUTS)
    fichier = DOSSIER / "config.json"
    if fichier.exists():
        conf.update(json.loads(fichier.read_text(encoding="utf-8")))
    for cle, valeur in list(conf.items()):
        env = os.environ.get(cle.upper())
        if env is not None:
            conf[cle] = _convertir(env, valeur)
    return conf


CONF = _charger()

BROKER_HOTE: str = CONF["broker_hote"]
BROKER_PORT: int = int(CONF["broker_port"])
TOPICS_MESURES: list = CONF["topics_mesures"] if isinstance(CONF["topics_mesures"], list) else [CONF["topics_mesures"]]
TOPIC_LED: str = CONF["topic_led"] or ""
TOPIC_ETAT: str = CONF["topic_etat"] or ""

CAPACITE: int = int(CONF["capacite"])
REGLE_COULEUR: str = CONF["regle_couleur"]
SEUIL_BRUIT: float = float(CONF["seuil_bruit"])
FILTRE_BRUIT: str = CONF["filtre_bruit"]
FENETRE_BRUIT: int = max(1, int(CONF["fenetre_bruit"]))

# None ou -1 : pas de remise à zéro nocturne
_h = CONF["remise_zero_heure"]
REMISE_ZERO_HEURE = None if _h is None or int(_h) < 0 else int(_h)
REMISE_ZERO_SILENCE_MINUTES: int = int(CONF["remise_zero_silence_minutes"])
DECALAGE_HEURE_LOCALE: float = float(CONF["decalage_heure_locale"])

API_PORT: int = int(CONF["api_port"])
_chemin = Path(CONF["chemin_base"])
CHEMIN_BASE: Path = _chemin if _chemin.is_absolute() else DOSSIER / _chemin

if REGLE_COULEUR not in ("fiche", "occupation"):
    raise ValueError("regle_couleur doit valoir 'fiche' ou 'occupation'")
if FILTRE_BRUIT not in ("moyenne", "mediane"):
    raise ValueError("filtre_bruit doit valoir 'moyenne' ou 'mediane'")
