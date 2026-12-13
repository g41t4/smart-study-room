"""API REST du backend (contrat 3.5).

Lancement (depuis le dossier backend/, venv activé) :
    python main.py
ou  uvicorn main:app --host 0.0.0.0 --port 8000

Documentation interactive : http://localhost:8000/docs
"""
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

import base
import config
import stats
from client_mqtt import ClientBackend
from logique import Salle
from modeles import Mesure, maintenant_iso

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
)
log = logging.getLogger("api")

mqtt_client: Optional[ClientBackend] = None


@asynccontextmanager
async def cycle_de_vie(app: FastAPI):
    global mqtt_client
    base.initialiser(config.CHEMIN_BASE)
    salle = Salle(
        capacite=config.CAPACITE, seuil_bruit=config.SEUIL_BRUIT,
        fenetre_bruit=config.FENETRE_BRUIT, filtre_bruit=config.FILTRE_BRUIT,
        regle=config.REGLE_COULEUR, remise_zero_heure=config.REMISE_ZERO_HEURE,
        silence_minutes=config.REMISE_ZERO_SILENCE_MINUTES,
        decalage_heure_locale=config.DECALAGE_HEURE_LOCALE,
    )
    salle.restaurer(base.derniere_mesure(), base.dernier_mouvement_ts(),
                    [m["bruit"] for m in base.dernieres_mesures(config.FENETRE_BRUIT)])
    log.info("Base : %s | compteur restauré : %d", config.CHEMIN_BASE, salle.compteur)
    log.info("Règle : %s | bruit : %s sur %d mesures, seuil %s",
             config.REGLE_COULEUR, config.FILTRE_BRUIT, config.FENETRE_BRUIT, config.SEUIL_BRUIT)
    log.info("Mesures : %s | LED : %s | état JSON : %s",
             ", ".join(config.TOPICS_MESURES), config.TOPIC_LED, config.TOPIC_ETAT)
    mqtt_client = ClientBackend(salle)
    mqtt_client.demarrer()          # le client MQTT tourne en tâche de fond
    yield
    mqtt_client.arreter()


app = FastAPI(
    title="Salle d'étude intelligente - Backend",
    description="Partie B : réception MQTT (xk92/salle/mesures), stockage SQLite, "
                "état de la salle, commande des LED (xk92/salle/led).",
    version="1.0",
    lifespan=cycle_de_vie,
)

# CORS : permet au dashboard (autre port ou fichier local) d'appeler l'API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/etat")
def get_etat():
    """Dernier état (format 3.3), dernière mesure et seuil de bruit (format P1)."""
    etat = base.dernier_etat()
    if etat is None:
        raise HTTPException(404, "Aucune mesure reçue pour l'instant")
    return {"etat": etat, "derniere_mesure": base.derniere_mesure(),
            "seuil_bruit": config.SEUIL_BRUIT}


@app.get("/historique")
def get_historique(limite: int = Query(100, ge=1, le=5000)):
    """Dernières mesures (+ compteur, etat, bruit_filtre), de la plus ancienne à la plus récente.
    Liste vide s'il n'y a pas encore de données."""
    return base.dernieres_mesures(limite)


@app.get("/stats")
def get_stats(heures: Optional[float] = Query(None, gt=0, description="Période en heures (vide = tout l'historique)")):
    """Moyennes, pic d'occupation, durée et part de chaque état, mesures invalides (format P3)."""
    fin = maintenant_iso()
    debut = None
    if heures:
        debut = (datetime.now(timezone.utc) - timedelta(hours=heures)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return stats.calculer(base.mesures_depuis(debut), base.etats_depuis(debut), debut, fin,
                          config.CAPACITE, base.nb_rejets(debut))


@app.get("/sante")
def get_sante():
    """Pour vérifier que le backend tourne et est connecté au broker."""
    return {
        "mqtt_connecte": bool(mqtt_client and mqtt_client.connecte),
        "broker": f"{config.BROKER_HOTE}:{config.BROKER_PORT}",
        "topics_mesures": config.TOPICS_MESURES,
        "topic_led": config.TOPIC_LED,
        "topic_etat": config.TOPIC_ETAT,
        "regle_couleur": config.REGLE_COULEUR,
        "messages_recus_depuis_demarrage": mqtt_client.nb_recus if mqtt_client else 0,
        "messages_rejetes_total": base.nb_rejets(),
        "derniers_rejets": base.derniers_rejets(5),
    }


@app.post("/test/mesure")
def post_mesure_test(mesure: Mesure):
    """Injecte une mesure comme si elle venait de l'ESP32 (pour tester sans broker).
    L'état calculé est aussi publié sur MQTT si le broker est connecté."""
    return mqtt_client.traiter(mesure)


if __name__ == "__main__":
    import uvicorn
    # 0.0.0.0 : accessible depuis les autres PC du réseau (collègues, dashboard).
    uvicorn.run(app, host="0.0.0.0", port=config.API_PORT)
