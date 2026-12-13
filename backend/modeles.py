"""Formats JSON du contrat commun (docs/contrat.md), validés avec pydantic.
Un message qui ne respecte pas ce format est rejeté (et compté)."""
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


def maintenant_iso() -> str:
    """Horodatage ISO 8601 en UTC, format unique côté backend."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normaliser_ts(ts: Optional[str]) -> str:
    """Ramène l'horodatage reçu en UTC avec 'Z'.

    - ts avec fuseau (« ...Z » ou « +01:00 ») : converti en UTC ;
    - ts SANS fuseau (cas de l'ESP32 de la partie A, heure locale) : on ne
      peut pas savoir de quel fuseau il s'agit, on prend l'heure de réception
      (au plus 3 s d'écart) ;
    - ts absent, illisible ou en 1970 (horloge NTP pas encore à l'heure) :
      heure de réception.
    """
    if not ts:
        return maintenant_iso()
    try:
        d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return maintenant_iso()
    if d.tzinfo is None or d.year < 2020:
        return maintenant_iso()
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Mesure(BaseModel):
    """Message publié par l'ESP32 sur xk92/salle/mesures (contrat, « Format JSON des mesures »).
    Les champs en plus sont ignorés."""
    model_config = ConfigDict(extra="ignore")

    ts: Optional[str] = None
    entrees: int = Field(ge=0, le=10_000_000)   # cumulés depuis le démarrage
    sorties: int = Field(ge=0, le=10_000_000)
    pir: int = Field(ge=0, le=1)
    bruit: float = Field(ge=0, le=4095)          # ADC 12 bits de l'ESP32
    temp: Optional[float] = Field(default=None, ge=-40, le=80)
    hum: Optional[float] = Field(default=None, ge=0, le=100)

    @field_validator("temp", "hum", mode="before")
    @classmethod
    def nan_vers_none(cls, v):
        # Le DHT renvoie NaN en cas d'échec de lecture : on le traite comme absent.
        if isinstance(v, float) and v != v:
            return None
        return v


class Etat(BaseModel):
    """État calculé par le backend (format 3.3), publié en JSON sur xk92/salle/etat
    et renvoyé par l'API. L'ESP32 reçoit, lui, le texte VERTE/ORANGE/ROUGE."""
    ts: str
    compteur: int
    capacite: int
    bruit_eleve: bool
    etat: Literal["vert", "orange", "rouge"]


TEXTE_LED = {"vert": "VERTE", "orange": "ORANGE", "rouge": "ROUGE"}
