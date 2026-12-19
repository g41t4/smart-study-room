"""Prédiction d'affluence : combien de personnes dans la salle à telle heure, demain ?

    py analyse/prediction.py
    py analyse/prediction.py --source http://localhost:8000     # données réelles du backend

Démarche (scikit-learn) :
 1. l'historique est agrégé en créneaux de 15 min (occupation moyenne), heures d'ouverture ;
 2. variables explicatives connues la veille : heure, jour de la semaine, occupation du même
    créneau la veille et la semaine précédente, moyenne des 7 derniers jours à cette heure ;
 3. découpage chronologique : on apprend sur les premières semaines et on teste sur la
    dernière (jamais de mélange passé/futur) ;
 4. comparaison de deux références simples et de trois modèles (régression linéaire,
    random forest, gradient boosting) avec MAE, RMSE et R² ;
 5. le meilleur modèle est réentraîné sur tout l'historique et prévoit le prochain jour
    d'ouverture ; la prévision est écrite pour le dashboard (dashboard/data/prediction.js).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor  # noqa: E402
from sklearn.linear_model import Ridge  # noqa: E402
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import OneHotEncoder  # noqa: E402
from sklearn.compose import ColumnTransformer  # noqa: E402

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from analyse.analyse import COULEURS, DONNEES, FIGURES, JOURS, RESULTATS, charger_donnees, sauver  # noqa: E402
from commun.contrat import CAPACITE  # noqa: E402

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
        "octobre", "novembre", "décembre"]
HORAIRES = {0: (8, 20), 1: (8, 20), 2: (8, 20), 3: (8, 20), 4: (8, 20), 5: (9, 14), 6: None}
VARIABLES = ["heure", "jour", "veille", "semaine_derniere", "moyenne_7j"]
SORTIE_DASHBOARD = RACINE / "dashboard" / "data" / "prediction.js"


# ------------------------------------------------------------------------- préparation
def grille_creneaux(debut: pd.Timestamp, fin: pd.Timestamp) -> pd.DataFrame:
    """Tous les créneaux de 15 min (heure locale) entre deux dates, jours fermés compris."""
    index = pd.date_range(debut.normalize(), fin.normalize() + pd.Timedelta(days=1), freq="15min", inclusive="left")
    return pd.DataFrame(index=index)


def est_ouvert(index: pd.DatetimeIndex) -> np.ndarray:
    heures = index.hour + index.minute / 60
    ouvert = np.zeros(len(index), dtype=bool)
    for jour, horaires in HORAIRES.items():
        if horaires:
            ouvert |= (index.dayofweek == jour) & (heures >= horaires[0]) & (heures < horaires[1])
    return ouvert


def ajouter_variables(c: pd.DataFrame) -> pd.DataFrame:
    """Variables connues la veille au soir pour chaque créneau (pas de fuite du futur)."""
    c = c.copy()
    c["heure"] = c.index.hour + c.index.minute / 60
    c["jour"] = c.index.dayofweek
    par_jour = 96                                            # créneaux de 15 min par jour
    c["veille"] = c["occupation"].shift(par_jour)
    c["semaine_derniere"] = c["occupation"].shift(7 * par_jour)
    decales = pd.concat([c["occupation"].shift(k * par_jour) for k in range(1, 8)], axis=1)
    c["moyenne_7j"] = decales.mean(axis=1)                   # même heure, 7 jours précédents
    return c


def preparer(df: pd.DataFrame) -> pd.DataFrame:
    # On ne garde que des journées complètes à la fin (un jour commencé fausserait les décalages).
    while True:
        dernier = df["date"].max()
        jour = df.loc[df["date"] == dernier, "local"]
        if jour.max() - jour.min() >= pd.Timedelta(hours=23):
            break
        df = df[df["date"] < dernier]
    occupation = df.set_index("local")["compteur"].resample("15min").mean()
    c = grille_creneaux(occupation.index.min(), occupation.index.max())
    c["occupation"] = occupation.reindex(c.index).fillna(0.0)
    c = ajouter_variables(c)
    c["ouvert"] = est_ouvert(c.index)
    return c


# ------------------------------------------------------------------------- modèles
def modeles() -> dict:
    lineaire = make_pipeline(
        ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore"), ["heure", "jour"])],
                          remainder="passthrough"),
        Ridge(alpha=1.0))
    return {
        "Régression linéaire (Ridge)": lineaire,
        "Random forest": RandomForestRegressor(n_estimators=300, min_samples_leaf=3, random_state=0, n_jobs=-1),
        "Gradient boosting": HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, random_state=0),
    }


def niveau(compteur: float) -> str:
    taux = compteur / CAPACITE
    return "pleine" if taux >= 0.9 else "chargée" if taux >= 0.5 else "calme"


def scores(y_vrai, y_prevu) -> dict:
    vrai_niv = [niveau(v) for v in y_vrai]
    prevu_niv = [niveau(v) for v in y_prevu]
    pleine_vraie = np.array([v == "pleine" for v in vrai_niv])
    pleine_prevue = np.array([v == "pleine" for v in prevu_niv])
    return {
        "MAE": round(float(mean_absolute_error(y_vrai, y_prevu)), 3),
        "RMSE": round(float(np.sqrt(mean_squared_error(y_vrai, y_prevu))), 3),
        "R2": round(float(r2_score(y_vrai, y_prevu)), 3),
        "niveau_juste": round(float(np.mean([a == b for a, b in zip(vrai_niv, prevu_niv)])), 3),
        "rappel_salle_pleine": round(float(pleine_prevue[pleine_vraie].mean()), 3) if pleine_vraie.any() else None,
    }


def evaluer(c: pd.DataFrame):
    donnees = c[c["ouvert"]].dropna(subset=VARIABLES)
    fin_apprentissage = donnees.index.max().normalize() - pd.Timedelta(days=6)   # dernière semaine = test
    app = donnees[donnees.index < fin_apprentissage]
    test = donnees[donnees.index >= fin_apprentissage]
    X_app, y_app, X_test, y_test = app[VARIABLES], app["occupation"], test[VARIABLES], test["occupation"]

    resultats, predictions = {}, {}
    # Référence 1 : même créneau la semaine précédente
    predictions["Référence : semaine précédente"] = X_test["semaine_derniere"].to_numpy()
    # Référence 2 : moyenne de l'apprentissage par jour et par créneau
    moyenne = app.groupby(["jour", "heure"])["occupation"].mean()
    predictions["Référence : moyenne par jour et heure"] = np.array(
        [moyenne.get((j, h), y_app.mean()) for j, h in zip(X_test["jour"], X_test["heure"])])
    entraines = {}
    for nom, modele in modeles().items():
        modele.fit(X_app, y_app)
        predictions[nom] = np.clip(modele.predict(X_test), 0, CAPACITE)
        entraines[nom] = modele
    for nom, y_prevu in predictions.items():
        resultats[nom] = scores(y_test.to_numpy(), y_prevu)
        print(f"  {nom:<40} MAE {resultats[nom]['MAE']:.2f}  RMSE {resultats[nom]['RMSE']:.2f}  "
              f"R² {resultats[nom]['R2']:.3f}  niveau juste {resultats[nom]['niveau_juste']:.0%}")
    meilleur = min(entraines, key=lambda n: resultats[n]["MAE"])
    periode = {"apprentissage": [str(app.index.min().date()), str(app.index.max().date())],
               "test": [str(test.index.min().date()), str(test.index.max().date())],
               "creneaux_apprentissage": len(app), "creneaux_test": len(test)}
    return resultats, predictions, entraines, meilleur, test, periode


# ------------------------------------------------------------------------- figures
def fig_comparaison(resultats: dict, meilleur: str):
    noms = list(resultats)
    mae = [resultats[n]["MAE"] for n in noms]
    fig, ax = plt.subplots(figsize=(9, 3.4))
    couleurs = ["#c9ced6" if n.startswith("Référence") else "#7048c8" if n == meilleur else "#a993dd" for n in noms]
    barres = ax.barh(noms, mae, color=couleurs)
    ax.bar_label(barres, labels=[f"{v:.2f}" for v in mae], padding=4)
    ax.invert_yaxis()
    ax.set_xlabel("erreur absolue moyenne (personnes) sur la semaine de test")
    ax.set_title("Comparaison des modèles (plus petit = meilleur)")
    ax.set_xlim(0, max(mae) * 1.18)
    sauver(fig, "09_comparaison_modeles.png")


def fig_test(test: pd.DataFrame, predictions: dict, meilleur: str):
    fig, ax = plt.subplots(figsize=(11, 3.8))
    ordre = np.arange(len(test))
    ax.plot(ordre, test["occupation"].to_numpy(), color="#1d2633", lw=1.3, label="occupation réelle")
    ax.plot(ordre, predictions[meilleur], color="#7048c8", lw=1.5, label=f"prévision : {meilleur}")
    ax.plot(ordre, predictions["Référence : semaine précédente"], color="#b4bccb", lw=1, ls="--",
            label="référence : semaine précédente")
    ax.axhline(CAPACITE, color=COULEURS["rouge"], ls=":", lw=1)
    jours = test.index.normalize()
    reperes = [i for i in range(len(test)) if i == 0 or jours[i] != jours[i - 1]]
    ax.set_xticks(reperes, [f"{JOURS[jours[i].dayofweek][:3]} {jours[i]:%d/%m}" for i in reperes])
    for r in reperes[1:]:
        ax.axvline(r - 0.5, color="#e2e6ee", lw=1)
    ax.set_ylabel("présents (moyenne sur 15 min)")
    ax.set_title("Semaine de test (jamais vue à l'apprentissage) : réel et prévu, heures d'ouverture")
    ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.5, -0.1))
    sauver(fig, "10_prevision_semaine_test.png")


def fig_importance(modele, nom: str):
    if not hasattr(modele, "feature_importances_"):
        return
    importances = pd.Series(modele.feature_importances_, index=VARIABLES).sort_values()
    libelles = {"heure": "heure de la journée", "jour": "jour de la semaine", "veille": "même créneau la veille",
                "semaine_derniere": "même créneau la semaine précédente", "moyenne_7j": "moyenne des 7 derniers jours à cette heure"}
    fig, ax = plt.subplots(figsize=(8, 3))
    ax.barh([libelles[v] for v in importances.index], importances.to_numpy(), color="#7048c8")
    ax.set_xlabel("importance (réduction moyenne de l'erreur)")
    ax.set_title(f"Ce qui compte pour le modèle ({nom})")
    sauver(fig, "11_importance_variables.png")


# ------------------------------------------------------------------------- prévision
def prevoir_prochain_jour(c: pd.DataFrame, modele, nom: str, mae: float) -> dict:
    """Prévision du prochain jour d'ouverture après la fin de l'historique."""
    jour = c.index.max().normalize() + pd.Timedelta(days=1)
    while HORAIRES[jour.dayofweek] is None:
        jour += pd.Timedelta(days=1)
    futur = grille_creneaux(jour, jour)
    etendu = pd.concat([c[["occupation"]], futur])
    etendu = etendu[~etendu.index.duplicated(keep="first")].asfreq("15min")
    etendu = ajouter_variables(etendu).loc[futur.index]
    etendu = etendu[est_ouvert(etendu.index)]
    prevu = np.clip(modele.predict(etendu[VARIABLES].fillna(0.0)), 0, CAPACITE)
    par_heure = pd.Series(prevu, index=etendu.index).groupby(etendu.index.hour).mean()
    heures = [{"heure": int(h), "compteur": round(float(v), 1), "taux": round(float(v) / CAPACITE, 3),
               "niveau": niveau(float(v))} for h, v in par_heure.items()]
    calmes = sorted(heures, key=lambda h: h["compteur"])[:3]
    pleines = [h["heure"] for h in heures if h["niveau"] == "pleine"]
    conseil = "Créneaux les plus calmes : " + ", ".join(f"{h['heure']}h" for h in sorted(calmes, key=lambda h: h["heure"]))
    conseil += (". Salle probablement pleine vers " + ", ".join(f"{h}h" for h in pleines) + "." if pleines
                else ". Pas de saturation prévue.")
    libelle = f"{JOURS[jour.dayofweek].lower()} {jour.day} {MOIS[jour.month - 1]} {jour.year}"
    return {"jour": str(jour.date()), "jour_libelle": libelle, "modele": nom, "mae": round(mae, 2),
            "capacite": CAPACITE, "heures": heures, "conseil": conseil,
            "genere_le": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def fig_prevision(prevision: dict):
    heures = prevision["heures"]
    couleurs = [COULEURS["rouge"] if h["niveau"] == "pleine" else COULEURS["orange"] if h["niveau"] == "chargée"
                else COULEURS["vert"] for h in heures]
    fig, ax = plt.subplots(figsize=(9, 3.3))
    ax.bar([f"{h['heure']}h" for h in heures], [h["compteur"] for h in heures], color=couleurs)
    ax.axhline(CAPACITE, color=COULEURS["rouge"], ls="--", lw=1, label="capacité")
    ax.set_ylabel("présents prévus")
    ax.set_title(f"Prévision pour {prevision['jour_libelle']} ({prevision['modele']})")
    ax.legend(frameon=False)
    sauver(fig, "12_prevision_prochain_jour.png")


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Entraîne et évalue le modèle de prédiction d'affluence.")
    p.add_argument("--source", default=str(DONNEES), help="fichier CSV ou adresse de l'API du backend")
    args = p.parse_args(argv)

    df = charger_donnees(args.source)
    c = preparer(df)
    print(f"{int(c['ouvert'].sum())} créneaux de 15 min pendant les heures d'ouverture")
    print("Évaluation sur la dernière semaine (apprentissage sur les précédentes) :")
    resultats, predictions, entraines, meilleur, test, periode = evaluer(c)
    print(f"Meilleur modèle : {meilleur}")
    fig_comparaison(resultats, meilleur)
    fig_test(test, predictions, meilleur)
    fig_importance(entraines["Random forest"], "random forest")

    # Réentraînement sur tout l'historique, puis prévision du prochain jour d'ouverture.
    tout = c[c["ouvert"]].dropna(subset=VARIABLES)
    final = modeles()[meilleur].fit(tout[VARIABLES], tout["occupation"])
    RESULTATS.mkdir(parents=True, exist_ok=True)
    joblib.dump({"modele": final, "variables": VARIABLES, "nom": meilleur}, RESULTATS / "modele_affluence.joblib")
    prevision = prevoir_prochain_jour(c, final, meilleur, resultats[meilleur]["MAE"])
    fig_prevision(prevision)

    SORTIE_DASHBOARD.parent.mkdir(parents=True, exist_ok=True)
    SORTIE_DASHBOARD.write_text(
        "// Généré par analyse/prediction.py : prévision d'affluence affichée par le dashboard.\n"
        "window.PREDICTION = " + json.dumps(prevision, ensure_ascii=False, indent=1) + ";\n", encoding="utf-8")
    bilan = {"periode": periode, "variables": VARIABLES, "resultats": resultats, "meilleur": meilleur,
             "prevision": prevision}
    (RESULTATS / "prediction.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Prévision pour {prevision['jour_libelle']} : {prevision['conseil']}")
    print("Écrit : dashboard/data/prediction.js, analyse/resultats/prediction.json, modele_affluence.joblib")


if __name__ == "__main__":
    main()
