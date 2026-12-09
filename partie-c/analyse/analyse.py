"""Analyse exploratoire des données de la salle d'étude (partie C).

    py analyse/analyse.py                                  # historique simulé (CSV)
    py analyse/analyse.py --source http://localhost:8000   # vraies données du backend (GET /historique)

Produit les figures dans analyse/figures/ et les chiffres clés dans
analyse/resultats/analyse.json. Questions étudiées :
 1. À quelles heures et quels jours la salle est-elle la plus occupée ?
 2. Le bruit dépend-il de l'occupation ? La température ?
 3. Quelle part du temps la salle est-elle verte, orange, rouge ?
 4. Quel seuil de bruit et quelle moyenne glissante choisir (calibration) ?
 5. Le comptage par ultrasons dérive-t-il, et comment le corriger ?
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from commun.contrat import (CAPACITE, DECALAGE_HEURE_LOCALE, FENETRE_BRUIT, SEUIL_BRUIT,  # noqa: E402
                            CalculateurEtat)
from simulateur.modele_salle import Salle, debut_utc, phases_journee  # noqa: E402
from simulateur.moteur import Moteur  # noqa: E402

DONNEES = RACINE / "analyse" / "donnees" / "historique.csv"
FIGURES = RACINE / "analyse" / "figures"
RESULTATS = RACINE / "analyse" / "resultats"
COULEURS = {"vert": "#1f9d55", "orange": "#f08c00", "rouge": "#d64545"}
JOURS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]

plt.rcParams.update({"figure.dpi": 110, "savefig.dpi": 150, "font.size": 10,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "axes.titleweight": "bold", "axes.titlesize": 11})


# ------------------------------------------------------------------------- données
def charger_donnees(source: str = str(DONNEES)) -> pd.DataFrame:
    """Charge l'historique (CSV du simulateur ou API du backend) et ajoute l'heure locale."""
    if source.startswith("http"):
        with urllib.request.urlopen(f"{source.rstrip('/')}/historique?limite=1000000", timeout=30) as r:
            brut = json.load(r)
        df = pd.DataFrame(brut if isinstance(brut, list) else brut.get("mesures", []))
    else:
        df = pd.read_csv(source)
    if df.empty:
        raise SystemExit("Aucune donnée à analyser.")
    df["ts"] = pd.to_datetime(df["ts"], utc=True, format="ISO8601")
    df = df.sort_values("ts").reset_index(drop=True)
    if "etat" not in df or "compteur" not in df:                  # recalcul selon le contrat
        calcul = CalculateurEtat()
        etats = [calcul.traiter(m) for m in df.to_dict("records")]
        df["compteur"] = [e["compteur"] for e in etats]
        df["bruit_eleve"] = [int(e["bruit_eleve"]) for e in etats]
        df["etat"] = [e["etat"] for e in etats]
    df["local"] = (df["ts"] + pd.Timedelta(hours=DECALAGE_HEURE_LOCALE)).dt.tz_localize(None)
    df["heure"] = df["local"].dt.hour + df["local"].dt.minute / 60
    df["jour"] = df["local"].dt.dayofweek
    df["date"] = df["local"].dt.normalize()
    return df


def ouverture(df: pd.DataFrame) -> pd.Series:
    """Masque des heures d'ouverture (8 h - 20 h en semaine, 9 h - 14 h le samedi)."""
    semaine = (df["jour"] < 5) & (df["heure"] >= 8) & (df["heure"] < 20)
    samedi = (df["jour"] == 5) & (df["heure"] >= 9) & (df["heure"] < 14)
    return semaine | samedi


def creneaux(df: pd.DataFrame, pas: str = "15min") -> pd.DataFrame:
    """Moyennes par créneau de temps (heure locale)."""
    d = df.assign(rouge=(df["etat"] == "rouge").astype(float),
                  plein=(df["compteur"] >= CAPACITE).astype(float))
    c = (d.set_index("local")[["compteur", "bruit", "temp", "hum", "pir", "rouge", "plein"]]
         .resample(pas).mean().dropna())
    c["heure"] = c.index.hour + c.index.minute / 60
    c["jour"] = c.index.dayofweek
    return c


def sauver(fig, nom: str):
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / nom, bbox_inches="tight")
    plt.close(fig)
    print(f"  figure : analyse/figures/{nom}")


# ------------------------------------------------------------------------- figures
def fig_journee_type(df: pd.DataFrame) -> dict:
    mardis = sorted(df.loc[df["jour"] == 1, "date"].unique())
    jour = mardis[-1]
    d = df[(df["date"] == jour) & (df["heure"] >= 7) & (df["heure"] < 21)]
    fig, axes = plt.subplots(3, 1, figsize=(11, 7.2), sharex=True, gridspec_kw={"height_ratios": [1.3, 1, 0.9]})
    ax = axes[0]
    for etat, couleur in COULEURS.items():
        masque = (d["etat"] == etat).to_numpy()
        ax.fill_between(d["local"], 0, CAPACITE + 2, where=masque, color=couleur, alpha=0.14, step="post", lw=0)
    ax.step(d["local"], d["compteur"], where="post", color="#1d2633", lw=1.6, label="présents (compteur)")
    ax.axhline(CAPACITE, color=COULEURS["rouge"], ls="--", lw=1, label=f"capacité ({CAPACITE})")
    ax.set_ylim(0, CAPACITE + 2)
    ax.set_ylabel("personnes")
    ax.set_title(f"Une journée type : mardi {pd.Timestamp(jour):%d/%m/%Y} (fond = état de la salle)")
    ax.legend(loc="upper left", frameon=False)
    ax = axes[1]
    ax.plot(d["local"], d["bruit"], color="#b4bccb", lw=0.7, label="bruit brut")
    ax.plot(d["local"], d["bruit"].rolling(FENETRE_BRUIT, min_periods=1).mean(), color="#7048c8", lw=1.4,
            label=f"moyenne glissante ({FENETRE_BRUIT} mesures)")
    ax.axhline(SEUIL_BRUIT, color=COULEURS["rouge"], ls="--", lw=1, label=f"seuil ({SEUIL_BRUIT})")
    ax.set_ylabel("amplitude (ADC)")
    ax.legend(loc="upper left", frameon=False, ncols=3)
    ax = axes[2]
    ax.plot(d["local"], d["temp"], color="#e8590c", lw=1.3, label="température (°C)")
    ax.set_ylabel("°C", color="#e8590c")
    ax2 = ax.twinx()
    ax2.plot(d["local"], d["hum"], color="#1c7ed6", lw=1.1, label="humidité (%)")
    ax2.set_ylabel("%", color="#1c7ed6")
    ax2.spines["right"].set_visible(True)
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%Hh"))
    fig.align_ylabels(axes)
    sauver(fig, "01_journee_type.png")
    return {"jour": str(pd.Timestamp(jour).date()), "pic": int(d["compteur"].max())}


def fig_heatmap(df: pd.DataFrame) -> dict:
    d = df[ouverture(df)]
    table = d.pivot_table(index="jour", columns=d["local"].dt.hour, values="compteur", aggfunc="mean")
    table = table.reindex(index=range(6), columns=range(8, 20))
    fig, ax = plt.subplots(figsize=(10, 3.9))
    image = ax.imshow(table.to_numpy(), cmap="YlOrRd", vmin=0, vmax=CAPACITE, aspect="auto")
    for (i, j), v in np.ndenumerate(table.to_numpy()):
        if not np.isnan(v):
            ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=8.5,
                    color="white" if v > 12 else "#1d2633")
    ax.set_xticks(range(12), [f"{h}h" for h in range(8, 20)])
    ax.set_yticks(range(6), JOURS[:6])
    ax.set_title("Occupation moyenne (personnes) par jour et par heure, heures d'ouverture")
    fig.colorbar(image, ax=ax, label="présents en moyenne", shrink=0.9)
    sauver(fig, "02_heatmap_occupation.png")
    par_heure = d[d["jour"] < 5].groupby(d["local"].dt.hour)["compteur"].mean()
    par_jour = d.groupby("jour")["compteur"].mean()
    return {"heure_pointe": int(par_heure.idxmax()), "occupation_heure_pointe": round(float(par_heure.max()), 1),
            "heure_creuse": int(par_heure.idxmin()),
            "jour_le_plus_charge": JOURS[int(par_jour.idxmax())], "jour_le_moins_charge": JOURS[int(par_jour.idxmin())],
            "occupation_moyenne_ouverture": round(float(d["compteur"].mean()), 2)}


def fig_bruit_occupation(df: pd.DataFrame) -> dict:
    d = df[ouverture(df)]
    classes = pd.cut(d["compteur"], bins=[-0.5, 0.5, 5.5, 10.5, 15.5, 100], labels=["0", "1-5", "6-10", "11-15", "16-20"])
    groupes = [d.loc[classes == c, "bruit"].to_numpy() for c in classes.cat.categories]
    c15 = creneaux(df)[lambda x: x["compteur"] > 0]
    pearson = float(c15["compteur"].corr(c15["bruit"]))
    spearman = float(c15["compteur"].corr(c15["bruit"], method="spearman"))
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), gridspec_kw={"width_ratios": [1.1, 1]})
    ax = axes[0]
    ax.boxplot(groupes, tick_labels=list(classes.cat.categories), showfliers=False, patch_artist=True,
               boxprops={"facecolor": "#e7e0f7", "edgecolor": "#7048c8"}, medianprops={"color": "#7048c8"})
    ax.axhline(SEUIL_BRUIT, color=COULEURS["rouge"], ls="--", lw=1, label="seuil")
    ax.set_xlabel("nombre de présents")
    ax.set_ylabel("bruit brut (amplitude ADC)")
    ax.set_title("Bruit selon l'occupation (mesures brutes)")
    ax.legend(frameon=False)
    ax = axes[1]
    ax.scatter(c15["compteur"], c15["bruit"], s=9, alpha=0.35, color="#7048c8", lw=0)
    pente, origine = np.polyfit(c15["compteur"], c15["bruit"], 1)
    x = np.linspace(0, CAPACITE, 10)
    ax.plot(x, pente * x + origine, color="#1d2633", lw=1.2, label=f"tendance : {pente:.1f} par personne")
    ax.set_xlabel("présents (moyenne sur 15 min)")
    ax.set_ylabel("bruit moyen sur 15 min")
    ax.set_title(f"Corrélation : Pearson {pearson:.2f}, Spearman {spearman:.2f}")
    ax.legend(frameon=False)
    sauver(fig, "03_bruit_vs_occupation.png")
    return {"correlation_pearson_bruit_occupation": round(pearson, 3),
            "correlation_spearman_bruit_occupation": round(spearman, 3),
            "bruit_par_personne": round(float(pente), 1), "bruit_salle_vide_mediane": float(np.median(groupes[0]))}


def fig_temperature(df: pd.DataFrame) -> dict:
    c5 = creneaux(df, "5min")
    decalages = list(range(0, 19))                       # 0 à 90 min par pas de 5 min
    correlations = [float(c5["compteur"].corr(c5["temp"].shift(-k))) for k in decalages]
    meilleur = int(np.argmax(correlations))
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.9))
    ax = axes[0]
    ax.scatter(c5["compteur"], c5["temp"], s=5, alpha=0.25, color="#e8590c", lw=0)
    ax.set_xlabel("présents (moyenne sur 5 min)")
    ax.set_ylabel("température (°C)")
    ax.set_title(f"Température et occupation (r = {correlations[0]:.2f})")
    ax = axes[1]
    ax.bar([k * 5 for k in decalages], correlations, width=4, color="#e8590c", alpha=0.8)
    ax.bar(meilleur * 5, correlations[meilleur], width=4, color="#1d2633")
    ax.set_xlabel("décalage de la température (minutes)")
    ax.set_ylabel("corrélation avec l'occupation")
    ax.set_title(f"Inertie thermique : corrélation maximale à +{meilleur * 5} min")
    sauver(fig, "04_temperature_vs_occupation.png")
    d = df[ouverture(df)]
    return {"correlation_temp_occupation": round(correlations[0], 3),
            "retard_thermique_min": meilleur * 5, "correlation_temp_max": round(correlations[meilleur], 3),
            "part_temps_hors_confort": round(float(((d["temp"] < 20) | (d["temp"] > 25)).mean()), 3)}


def fig_etats(df: pd.DataFrame) -> dict:
    d = df[ouverture(df) & (df["jour"] < 5)]
    parts = (d.groupby([d["local"].dt.hour, "etat"]).size().unstack(fill_value=0)
             .reindex(columns=list(COULEURS), fill_value=0))
    parts = parts.div(parts.sum(axis=1), axis=0)
    fig, ax = plt.subplots(figsize=(10, 3.6))
    bas = np.zeros(len(parts))
    for etat, couleur in COULEURS.items():
        ax.bar(parts.index, parts[etat], bottom=bas, color=couleur, label=etat, width=0.8)
        bas += parts[etat].to_numpy()
    ax.set_xticks(parts.index, [f"{h}h" for h in parts.index])
    ax.set_ylabel("part du temps")
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
    ax.set_title("État de la salle selon l'heure (jours de semaine, heures d'ouverture)")
    ax.legend(ncols=3, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.12))
    sauver(fig, "05_etats_par_heure.png")
    total = d["etat"].value_counts(normalize=True)
    cause = d[d["etat"] == "rouge"]
    return {"part_vert": round(float(total.get("vert", 0)), 3), "part_orange": round(float(total.get("orange", 0)), 3),
            "part_rouge": round(float(total.get("rouge", 0)), 3),
            "rouge_car_pleine": round(float((cause["compteur"] >= CAPACITE).mean()), 3) if len(cause) else 0.0}


def fig_evolution(df: pd.DataFrame) -> dict:
    d = df[ouverture(df)]
    par_jour = d.groupby("date").agg(compteur=("compteur", "mean"), plein=("compteur", lambda s: (s >= CAPACITE).mean()))
    par_jour["jour"] = par_jour.index.dayofweek
    semaine = d.groupby(d["local"].dt.isocalendar().week)["compteur"].mean()
    fig, ax = plt.subplots(figsize=(11, 3.6))
    couleurs = [plt.cm.Blues(0.35 + 0.1 * j) if j < 5 else "#c9ced6" for j in par_jour["jour"]]
    ax.bar(par_jour.index, par_jour["compteur"], color=couleurs, width=0.8)
    for numero, (sem, val) in enumerate(semaine.items()):
        debut = par_jour.index[(par_jour.index.isocalendar().week == sem).to_numpy()]
        ax.hlines(val, debut.min() - pd.Timedelta(hours=10), debut.max() + pd.Timedelta(hours=10),
                  color="#1d2633", lw=2, label="moyenne de la semaine" if numero == 0 else None)
    ax.set_ylabel("présents en moyenne")
    ax.set_title("Occupation moyenne par jour d'ouverture : l'affluence augmente à l'approche des examens")
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d/%m"))
    ax.legend(frameon=False)
    sauver(fig, "06_evolution_semaines.png")
    return {"occupation_premiere_semaine": round(float(semaine.iloc[0]), 2),
            "occupation_derniere_semaine": round(float(semaine.iloc[-1]), 2),
            "part_temps_pleine_derniere_semaine": round(float(par_jour["plein"].iloc[-7:].mean()), 3)}


# ------------------------------------------------------------------ calibration du bruit
def simuler_haute_frequence(jours: int = 3, graine: int = 7) -> pd.DataFrame:
    """Simule quelques journées avec une mesure toutes les 3 s (cadence réelle de l'ESP32)."""
    lignes = []

    class Collecte:
        def publier(self, m, info):
            lignes.append({**m, "presents": info["presents"], "bavardage": info["bavardage"]})

        def publier_brut(self, t):
            pass

        def fermer(self):
            pass

    rng = random.Random(graine)
    phases = []
    for j in range(jours):                       # mardi, mercredi, jeudi, heures d'ouverture
        phases += phases_journee(1 + j % 3, CAPACITE, rng, facteur=1.1, ouverture_seule=True)
    salle = Salle(capacite=CAPACITE, graine=graine)
    Moteur(salle, [Collecte()], intervalle=3.0, vitesse=0,
           debut=debut_utc(date(2026, 12, 1), DECALAGE_HEURE_LOCALE)).executer(phases)
    return pd.DataFrame(lignes)


def calibrer_bruit() -> dict:
    """Compare plusieurs filtres et seuils sur des données à la cadence réelle (3 s).

    Vérité terrain du simulateur : une discussion est en cours si au moins la moitié des
    présents parlent. Une fausse alerte = la salle passe au rouge « bruit » sans discussion
    (chaise qui tombe, porte, chuchotements nombreux) ; on les compte par heure d'occupation.
    """
    d = simuler_haute_frequence()
    occupe = d[d["presents"] > 0].reset_index(drop=True)
    verite = (occupe["bavardage"] >= 0.5).to_numpy()
    heures = len(occupe) * 3 / 3600
    filtres = [("moyenne", 1), ("moyenne", 3), ("moyenne", 5), ("mediane", 3), ("mediane", 5), ("mediane", 7)]
    seuils = np.arange(250, 1001, 25)
    resultats = {}
    for genre, w in filtres:
        glissant = occupe["bruit"].rolling(w, min_periods=1)
        filtre = (glissant.mean() if genre == "moyenne" else glissant.median()).to_numpy()
        fausses, detections = [], []
        for s in seuils:
            alerte = filtre > s
            debut_alerte = alerte & ~np.r_[False, alerte[:-1]]
            fausses.append(float((debut_alerte & ~verite).sum() / heures))
            detections.append(float(alerte[verite].mean()) if verite.any() else 0.0)
        resultats[(genre, w)] = (np.array(fausses), np.array(detections))

    i_contrat = int(np.where(seuils == SEUIL_BRUIT)[0][0])

    def bilan(genre, w, i):
        fausses, detections = resultats[(genre, w)]
        return {"filtre": genre, "fenetre": w, "delai_s": w * 3, "seuil": int(seuils[i]),
                "fausses_alertes_par_heure": round(float(fausses[i]), 2),
                "taux_detection": round(float(detections[i]), 3)}

    # Recommandation : garder le seuil du contrat si possible (rien à changer pour A et B),
    # avec le filtre le plus court qui donne < 1 fausse alerte/h et >= 99 % de détection.
    recommandation = None
    for genre, w in sorted(filtres, key=lambda f: f[1]):
        b = bilan(genre, w, i_contrat)
        if b["fausses_alertes_par_heure"] < 1 and b["taux_detection"] >= 0.99:
            recommandation = b
            break

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    couleurs = {("moyenne", 1): "#9aa3b2", ("moyenne", 3): "#3b5bdb", ("moyenne", 5): "#1098ad",
                ("mediane", 3): "#f59f00", ("mediane", 5): "#e8590c", ("mediane", 7): "#c2255c"}
    for (genre, w), (fausses, detections) in resultats.items():
        label = "sans filtrage" if w == 1 else f"{'moyenne' if genre == 'moyenne' else 'médiane'} sur {w} ({w * 3} s)"
        style = {"color": couleurs[(genre, w)], "lw": 1.8, "ls": "-" if genre == "moyenne" else "--", "label": label}
        axes[0].plot(seuils, fausses, **style)
        axes[1].plot(seuils, detections, **style)
    for ax in axes:
        ax.axvline(SEUIL_BRUIT, color=COULEURS["rouge"], ls=":", lw=1.2)
        ax.set_xlabel("seuil de bruit")
    axes[0].set_ylabel("fausses alertes par heure (échelle log)")
    axes[0].set_yscale("symlog", linthresh=1)
    axes[0].set_ylim(bottom=0)
    axes[0].yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    axes[0].set_title("Fausses alertes : rouge « bruit » sans discussion")
    axes[0].legend(frameon=False, fontsize=8.5)
    axes[1].set_ylabel("part du temps de discussion détectée")
    axes[1].set_title("Détection des vraies discussions")
    axes[1].yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1))
    sauver(fig, "07_calibration_bruit.png")

    return {
        "heures_simulees_occupees": round(heures, 1),
        "au_seuil_du_contrat": [bilan(g, w, i_contrat) for g, w in filtres],
        "contrat_actuel": bilan("moyenne", FENETRE_BRUIT, i_contrat),
        "recommandation": recommandation,
    }


# ------------------------------------------------------------------ dérive du comptage
def derive_comptage(erreur: float = 0.02, jours: int = 5, graine: int = 3) -> dict:
    """Avec quelques passages manqués, le compteur dérive. Correction proposée : remise à
    zéro la nuit si le PIR n'a rien détecté depuis 30 min (salle fermée)."""
    lignes = []

    class Collecte:
        def publier(self, m, info):
            lignes.append({**m, "presents": info["presents"]})

        def publier_brut(self, t):
            pass

        def fermer(self):
            pass

    rng = random.Random(graine)
    phases = []
    for j in range(jours):
        phases += phases_journee(j % 5, CAPACITE, rng, facteur=1.1)
    salle = Salle(capacite=CAPACITE, graine=graine, erreur_comptage=erreur)
    Moteur(salle, [Collecte()], intervalle=60, vitesse=0,
           debut=debut_utc(date(2026, 11, 30), DECALAGE_HEURE_LOCALE)).executer(phases)
    d = pd.DataFrame(lignes)
    d["local"] = pd.to_datetime(d["ts"], utc=True).dt.tz_convert(None) + pd.Timedelta(hours=DECALAGE_HEURE_LOCALE)
    d["brut"] = (d["entrees"] - d["sorties"]).clip(lower=0)

    # correction : à 3 h du matin, si aucun mouvement depuis 30 min, le compteur repart de 0
    base, corrige, dernier_mouvement, remis = 0, [], None, set()
    for ligne in d.itertuples():
        if ligne.pir:
            dernier_mouvement = ligne.local
        calme = dernier_mouvement is None or (ligne.local - dernier_mouvement) > pd.Timedelta(minutes=30)
        if ligne.local.hour == 3 and ligne.local.date() not in remis and calme:
            base = ligne.entrees - ligne.sorties
            remis.add(ligne.local.date())
        corrige.append(max(0, ligne.entrees - ligne.sorties - base))
    d["corrige"] = corrige

    fig, ax = plt.subplots(figsize=(11, 3.6))
    ax.plot(d["local"], d["presents"], color="#1d2633", lw=1, label="présents réels")
    ax.plot(d["local"], d["brut"], color=COULEURS["rouge"], lw=1.2, label="compteur sans correction")
    ax.plot(d["local"], d["corrige"], color=COULEURS["vert"], lw=1.2, ls="--", label="compteur avec remise à zéro nocturne")
    ax.set_ylabel("personnes")
    ax.set_title(f"Dérive du comptage avec {erreur:.0%} de passages manqués, et correction proposée")
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda x, _: f"{JOURS[matplotlib.dates.num2date(x).weekday()][:3]} {matplotlib.dates.num2date(x):%d}"))
    ax.legend(frameon=False, ncols=3, loc="upper left")
    sauver(fig, "08_derive_comptage.png")
    nuit = d[d["local"].dt.hour == 2]
    return {"erreur_comptage": erreur, "jours": jours,
            "ecart_max_sans_correction": int((d["brut"] - d["presents"]).abs().max()),
            "compteur_la_nuit_sans_correction": int(nuit["brut"].max()),
            "ecart_max_avec_correction": int((d["corrige"] - d["presents"]).abs().max())}


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Analyse exploratoire de l'historique de la salle.")
    p.add_argument("--source", default=str(DONNEES), help="fichier CSV ou adresse de l'API du backend")
    args = p.parse_args(argv)

    print(f"Chargement de {args.source}")
    df = charger_donnees(args.source)
    print(f"  {len(df)} mesures du {df['local'].min():%d/%m/%Y} au {df['local'].max():%d/%m/%Y}")
    resultats = {"source": args.source, "nb_mesures": len(df),
                 "periode": [str(df["local"].min().date()), str(df["local"].max().date())],
                 "genere_le": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    for nom, fonction in [("journee_type", fig_journee_type), ("occupation", fig_heatmap),
                          ("bruit", fig_bruit_occupation), ("temperature", fig_temperature),
                          ("etats", fig_etats), ("evolution", fig_evolution)]:
        resultats[nom] = fonction(df)
    print("Calibration du seuil de bruit (simulation à 3 s)...")
    resultats["calibration_bruit"] = calibrer_bruit()
    print("Dérive du comptage...")
    resultats["derive_comptage"] = derive_comptage()

    RESULTATS.mkdir(parents=True, exist_ok=True)
    (RESULTATS / "analyse.json").write_text(json.dumps(resultats, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nChiffres clés (analyse/resultats/analyse.json) :")
    print(json.dumps({k: v for k, v in resultats.items() if isinstance(v, dict)}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
