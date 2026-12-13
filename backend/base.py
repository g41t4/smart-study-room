"""Accès à la base SQLite.

SQLite refuse par défaut qu'une connexion soit utilisée depuis un autre
thread que celui qui l'a créée. Ici le client MQTT écrit depuis son propre
thread et l'API lit depuis ceux d'uvicorn : chaque opération ouvre donc sa
propre connexion courte, et un verrou sérialise les écritures.
"""
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

_verrou_ecriture = threading.Lock()
_chemin: Optional[Path] = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS mesures (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT    NOT NULL,          -- ISO 8601 UTC
    entrees   INTEGER NOT NULL,          -- cumul reçu de l'ESP32
    sorties   INTEGER NOT NULL,
    pir       INTEGER NOT NULL,
    bruit     REAL    NOT NULL,          -- valeur brute
    temp      REAL,
    hum       REAL,
    compteur  INTEGER NOT NULL,          -- occupation calculée par le backend
    etat      TEXT    NOT NULL,          -- couleur calculée à la réception
    bruit_filtre REAL NOT NULL           -- bruit filtré (médiane ou moyenne glissante)
);
CREATE INDEX IF NOT EXISTS idx_mesures_ts ON mesures(ts);

CREATE TABLE IF NOT EXISTS etats (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT    NOT NULL,
    compteur    INTEGER NOT NULL,
    capacite    INTEGER NOT NULL,
    bruit_eleve INTEGER NOT NULL,
    etat        TEXT    NOT NULL CHECK (etat IN ('vert','orange','rouge'))
);
CREATE INDEX IF NOT EXISTS idx_etats_ts ON etats(ts);

CREATE TABLE IF NOT EXISTS rejets (       -- messages invalides (proposition P7)
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,                -- heure de réception
    topic   TEXT NOT NULL,
    raison  TEXT NOT NULL,
    contenu TEXT                          -- début du message reçu
);
CREATE INDEX IF NOT EXISTS idx_rejets_ts ON rejets(ts);
"""


def initialiser(chemin: Path) -> None:
    global _chemin
    _chemin = Path(chemin)
    with connexion() as c:
        c.execute("PRAGMA journal_mode=WAL")  # lectures possibles pendant une écriture
        c.executescript(SCHEMA)


@contextmanager
def connexion():
    if _chemin is None:
        raise RuntimeError("base.initialiser() n'a pas été appelé")
    c = sqlite3.connect(_chemin, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def inserer_mesure(m: dict) -> None:
    with _verrou_ecriture, connexion() as c:
        c.execute(
            """INSERT INTO mesures (ts, entrees, sorties, pir, bruit, temp, hum,
                                    compteur, etat, bruit_filtre)
               VALUES (:ts, :entrees, :sorties, :pir, :bruit, :temp, :hum,
                       :compteur, :etat, :bruit_filtre)""",
            m,
        )


def inserer_etat(e: dict) -> None:
    with _verrou_ecriture, connexion() as c:
        c.execute(
            """INSERT INTO etats (ts, compteur, capacite, bruit_eleve, etat)
               VALUES (:ts, :compteur, :capacite, :bruit_eleve, :etat)""",
            {**e, "bruit_eleve": int(e["bruit_eleve"])},
        )


def inserer_rejet(ts: str, topic: str, raison: str, contenu: str) -> None:
    with _verrou_ecriture, connexion() as c:
        c.execute("INSERT INTO rejets (ts, topic, raison, contenu) VALUES (?, ?, ?, ?)",
                  (ts, topic, raison[:500], contenu[:300]))


def nb_rejets(ts_min: Optional[str] = None) -> int:
    with connexion() as c:
        if ts_min:
            return c.execute("SELECT COUNT(*) FROM rejets WHERE ts >= ?", (ts_min,)).fetchone()[0]
        return c.execute("SELECT COUNT(*) FROM rejets").fetchone()[0]


def derniers_rejets(limite: int) -> list[dict]:
    with connexion() as c:
        rows = c.execute("SELECT ts, topic, raison, contenu FROM rejets ORDER BY id DESC LIMIT ?",
                         (limite,)).fetchall()
    return [dict(r) for r in rows]


def _ligne_mesure(r: sqlite3.Row) -> dict:
    return {
        "ts": r["ts"], "entrees": r["entrees"], "sorties": r["sorties"],
        "pir": r["pir"], "bruit": r["bruit"], "temp": r["temp"], "hum": r["hum"],
        "compteur": r["compteur"], "etat": r["etat"], "bruit_filtre": r["bruit_filtre"],
    }


def _ligne_etat(r: sqlite3.Row) -> dict:
    return {
        "ts": r["ts"], "compteur": r["compteur"], "capacite": r["capacite"],
        "bruit_eleve": bool(r["bruit_eleve"]), "etat": r["etat"],
    }


def dernieres_mesures(limite: int) -> list[dict]:
    """Les `limite` dernières mesures, de la plus ancienne à la plus récente
    (ordre pratique pour tracer un graphique)."""
    with connexion() as c:
        rows = c.execute(
            "SELECT * FROM mesures ORDER BY id DESC LIMIT ?", (limite,)
        ).fetchall()
    return [_ligne_mesure(r) for r in reversed(rows)]


def derniere_mesure() -> Optional[dict]:
    m = dernieres_mesures(1)
    return m[0] if m else None


def dernier_etat() -> Optional[dict]:
    with connexion() as c:
        r = c.execute("SELECT * FROM etats ORDER BY id DESC LIMIT 1").fetchone()
    return _ligne_etat(r) if r else None


def dernier_mouvement_ts() -> Optional[str]:
    with connexion() as c:
        r = c.execute(
            "SELECT ts FROM mesures WHERE pir = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return r["ts"] if r else None


def mesures_depuis(ts_min: Optional[str]) -> list[dict]:
    with connexion() as c:
        if ts_min:
            rows = c.execute(
                "SELECT * FROM mesures WHERE ts >= ? ORDER BY id", (ts_min,)
            ).fetchall()
        else:
            rows = c.execute("SELECT * FROM mesures ORDER BY id").fetchall()
    return [_ligne_mesure(r) for r in rows]


def etats_depuis(ts_min: Optional[str]) -> list[dict]:
    with connexion() as c:
        if ts_min:
            # On prend aussi l'état en cours au début de la période.
            avant = c.execute(
                "SELECT * FROM etats WHERE ts < ? ORDER BY id DESC LIMIT 1", (ts_min,)
            ).fetchone()
            rows = c.execute(
                "SELECT * FROM etats WHERE ts >= ? ORDER BY id", (ts_min,)
            ).fetchall()
            rows = ([avant] if avant else []) + rows
        else:
            rows = c.execute("SELECT * FROM etats ORDER BY id").fetchall()
    return [_ligne_etat(r) for r in rows]
