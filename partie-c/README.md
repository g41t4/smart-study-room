# Salle d'étude intelligente : partie C (données et dashboard)

Projet de groupe du module **Systèmes Embarqués et IoT** (filière 2IA, 2026-2027).

| Groupe | Parties |
|---|---|
| TOUIL Ghita, EL GHALA Soufiane, TIDILI Sara | A : ESP32 simulé (Wokwi) · B : backend et API · **C : données et dashboard (EL GHALA Soufiane)** |

Le projet n'utilise **aucun matériel** : l'ESP32 et ses capteurs sont simulés dans Wokwi
(partie A), et la partie C fournit en plus son propre simulateur Python. Tout ce dossier
fonctionne donc sur un simple PC, sans attendre les autres parties.

La partie C fournit :

- un **simulateur de capteurs** qui publie en MQTT exactement les messages de l'ESP32
  (format du contrat), avec des scénarios pour chaque cas de la checklist ;
- un **dashboard web** (HTML/JS/Chart.js) qui affiche l'état de la salle avec les mêmes
  couleurs que les LED ; l'adresse de l'API est un paramètre ;
- des **outils de test** : mini broker MQTT, écoute qui vérifie le contrat, API factice
  qui imite le backend B ;
- une **analyse des données et un modèle de prédiction d'affluence** (pandas, scikit-learn) ;
- le **rapport**, les **schémas** et le **script de la vidéo de démonstration**.

![Architecture](docs/schemas/architecture.png)

> **Compatibilité avec le contrat du dépôt.** La partie C a été développée à partir du
> guide du projet, avant la publication du contrat de la partie A (`docs/contrat.md` à la
> racine du dépôt). Les mesures ont exactement les mêmes 7 champs, mais quelques points
> diffèrent et sont à trancher ensemble (section 0 ci-dessous).

## 0. Écarts avec le contrat de la partie A (à décider à trois)

| Point | Contrat du dépôt (partie A, `esp32/`) | Partie C (guide du projet) | Ce qu'il faut faire |
|---|---|---|---|
| broker | `broker.hivemq.com:1883` | `localhost` par défaut | rien : option `--broker broker.hivemq.com` |
| topic des mesures | `xk92/salle/mesures` | `salle/<groupe>/capteurs` | changer `topic_capteurs()` dans `commun/contrat.py` |
| commande des LED | `xk92/salle/led`, texte `VERTE` / `ORANGE` / `ROUGE` | `salle/<groupe>/etat`, JSON (format 3.3) | publier le texte dans `outils/api_factice.py` et l'accepter dans `outils/ecouter.py` |
| libellés de l'état | `VERTE`, `ORANGE`, `ROUGE` | `vert`, `orange`, `rouge` | rien : le dashboard accepte les deux |
| horodatage `ts` | heure locale, sans fuseau | UTC avec `Z` | rien : la partie C accepte les deux |
| plage de `temp` | -40 à 80 °C | -20 à 60 °C | élargir `LIMITES` dans `commun/contrat.py` |
| règle des LED | occupation seule : VERTE < 80 % de la capacité, ORANGE de 80 à 100 %, ROUGE ≥ 100 % | bruit + occupation : vert = vide et calme, orange = occupée et calme, rouge = bruyante ou pleine | **choix du groupe** (le guide inclut le bruit) |
| capacité | à définir | 20 places | **choix du groupe** |

Le dashboard affiche l'état que lui donne l'API du backend : il suivra la règle que la
partie B implémentera, sans modification. Seuls le simulateur, l'écoute et l'API factice
(les outils de test de C) sont à aligner une fois ces points décidés.

---

## 1. Contenu du dossier

```
projet-salle-etude/
├── commun/contrat.py          topics, format des messages, règles vert/orange/rouge (référence Python)
├── simulateur/
│   ├── simulateur.py          ligne de commande (scénarios, vitesse, enregistrement, rejeu)
│   ├── modele_salle.py        modèle physique de la salle (passages, PIR, bruit, température)
│   ├── moteur.py              horloge simulée, scénarios, mode interactif, rejeu
│   └── publieurs.py           sorties : MQTT, console JSON, fichier JSONL, CSV
├── dashboard/
│   ├── index.html, style.css, app.js
│   ├── config.js              adresse de l'API, capacité, seuil, rafraîchissement
│   ├── mock/                  données de démonstration (mode démo et mode fichiers)
│   └── data/prediction.js     prévision d'affluence produite par l'analyse
├── outils/
│   ├── mini_broker.py         broker MQTT 3.1.1 en Python (remplace Mosquitto en local)
│   ├── ecouter.py             écoute salle/<groupe>/# et vérifie chaque message
│   ├── api_factice.py         imite le backend B : /etat, /historique, /stats (CORS)
│   ├── generer_mock_dashboard.py, captures_dashboard.py
├── analyse/
│   ├── generer_historique.py  6 semaines de mesures simulées
│   ├── analyse.py             analyse exploratoire, calibration du seuil de bruit, dérive du comptage
│   ├── prediction.py          prédiction de l'affluence (scikit-learn)
│   ├── figures/               figures 01 à 12
│   └── resultats/             analyse.json, prediction.json, modèle entraîné
├── tests/test_partie_c.py     24 tests (contrat, simulateur, MQTT, API factice)
├── captures/                  captures d'écran du dashboard
├── docs/
│   ├── contrat.md             contrat commun + précisions proposées par C
│   ├── scenario_demo.md       déroulé de la vidéo de démonstration
│   ├── rapport_partie_C.md / .pdf / .docx
│   └── schemas/               schémas d'architecture
├── lancer_demo.ps1            lance toute la chaîne de démonstration en une commande
└── requirements.txt
```

## 2. Installation

Python 3.10 ou plus récent :

```powershell
py -m pip install -r requirements.txt
```

Le dashboard n'a besoin d'aucune installation. Il charge Chart.js depuis un CDN ; sans
Internet, copiez `chart.umd.min.js` (Chart.js 4.4.1) dans `dashboard/vendor/`.

Les paramètres communs (préfixe du groupe, broker, capacité, seuil de bruit) sont dans
[`commun/contrat.py`](commun/contrat.py) et [`dashboard/config.js`](dashboard/config.js).
**Le préfixe `salle-xk92` est un exemple : il faut le remplacer par celui choisi par le
groupe.**

## 3. Démarrage rapide : quatre façons de tester

![Modes de test](docs/schemas/modes_de_test.png)

### 3.1 Démo, sans rien installer

Double-cliquer sur `dashboard/index.html`. Ouvert depuis le disque, le dashboard passe
en mode démo : il rejoue un scénario enregistré qui montre les trois états (vert,
orange, rouge par le bruit, rouge salle pleine, retour au vert).

### 3.2 Sans broker : API factice

```powershell
py outils/api_factice.py
```

puis ouvrir <http://localhost:8000/dashboard/>. L'API factice fait tourner le simulateur
en interne et expose `/etat`, `/historique?limite=100` et `/stats` comme le backend B.

### 3.3 Chaîne MQTT complète (comme en intégration)

Dans quatre terminaux :

```powershell
py outils/mini_broker.py
```

```powershell
py outils/api_factice.py --source mqtt --publier-etat
```

```powershell
py outils/ecouter.py
```

```powershell
py simulateur/simulateur.py --scenario demo --vitesse 4
```

Ou tout en une fois (ouvre aussi le dashboard) :

```powershell
powershell -ExecutionPolicy Bypass -File lancer_demo.ps1
```

Le mini broker peut être remplacé par Mosquitto ou par un broker public
(`--broker test.mosquitto.org` sur chaque commande).

### 3.4 Intégration finale avec A et B

| Élément | Remplacé par |
|---|---|
| simulateur | ESP32 de Wokwi (partie A), ou le simulateur si Wokwi n'est pas disponible |
| mini broker | Mosquitto ou le broker public choisi par le groupe |
| API factice | backend de la partie B (`uvicorn ...` sur le port 8000) |
| dashboard | inchangé : seule l'adresse de l'API change |

L'adresse de l'API se règle dans `dashboard/config.js`, dans le bouton ⚙ du dashboard,
ou dans l'URL : `index.html?mode=api&api=http://192.168.1.20:8000`.

## 4. Le simulateur

```powershell
py simulateur/simulateur.py --liste
```

| Scénario | Durée simulée | Ce qui est montré |
|---|---|---|
| `vide` | 2 min | salle vide et calme : vert |
| `arrivee` | 7,5 min | arrivée de 12 étudiants : vert → orange |
| `pic_bruit` | 3,5 min | une discussion éclate puis cesse : orange → rouge → orange |
| `pleine` | 7,5 min | la salle atteint sa capacité : orange → rouge |
| `depart` | 4 min | départ général : orange → vert |
| `demo` | 10,4 min | tous les cas de la checklist (≈ 2 min 30 avec `--vitesse 4`) |
| `redemarrage` | 3 min | l'ESP32 redémarre (cumuls à 0) : le backend doit garder compteur = 10 |
| `invalide` | 0,8 min | messages mal formés : le backend doit les rejeter |
| `journee` | 12 h | journée réaliste 8 h - 20 h (`--vitesse 120` : 6 min) |
| `interactif` | ∞ | pilotage au clavier : `e 5` 5 entrées, `s 2` 2 sorties, `b` discussion on/off, `r` redémarrage, `i` messages invalides, `q` quitter |

Options utiles : `--vitesse` (1 = temps réel, 0 = sans attendre), `--sortie console`
(JSON à l'écran, sans broker), `--graine` (simulation reproductible),
`--erreur-comptage 0.02` (passages manqués par les capteurs ultrason),
`--enregistrer` / `--rejouer` (fichier JSON par ligne), `--boucle`.

Chaque mesure publiée respecte le contrat :

```json
{"ts": "2026-12-01T10:15:30Z", "entrees": 14, "sorties": 6, "pir": 1, "bruit": 212, "temp": 22.4, "hum": 46.8}
```

La console affiche aussi l'**état attendu** (vert/orange/rouge), ce qui permet de
vérifier d'un coup d'œil que le backend B calcule le même.

## 5. Le dashboard

| Mode | Source | Usage |
|---|---|---|
| `api` | `GET /etat`, `/historique`, `/stats` toutes les 3 s | fonctionnement normal |
| `demo` | `mock/demo.js` | présentation sans serveur (`?etape=80` pour figer une étape) |
| `fichiers` | `mock/*.json` | tester le rendu avec des réponses d'API enregistrées |

Il affiche : l'état de la salle (avec trois LED virtuelles), l'occupation, le bruit brut
et filtré avec le seuil, la température et l'humidité, la présence PIR, les derniers
événements (entrées, sorties, pics de bruit, redémarrage de l'ESP32), les statistiques
et la prévision d'affluence du lendemain. Si l'API ne répond plus, un bandeau
l'indique et propose de basculer sur la démo ; si aucune mesure n'arrive depuis 20 s,
un avertissement s'affiche.

![Dashboard](captures/dashboard_orange.png)

## 6. Analyse et prédiction

```powershell
py analyse/generer_historique.py
```

```powershell
py analyse/analyse.py
```

```powershell
py analyse/prediction.py
```

`analyse.py` et `prediction.py` acceptent aussi `--source http://localhost:8000` pour
travailler sur les vraies données du backend B au lieu de l'historique simulé.

Principaux résultats (6 semaines simulées, 66 731 mesures) :

- heure de pointe à 15 h, mardi le jour le plus chargé, 10,1 personnes en moyenne aux
  heures d'ouverture ;
- le bruit suit l'occupation (Spearman 0,85, environ 15 points par personne) ; la
  température aussi (r = 0,89, avec 15 min de retard) ;
- **seuil de bruit** : avec la moyenne sur 3 mesures prévue au contrat, la salle passe au
  rouge à tort 9,1 fois par heure ; une **médiane sur 5 mesures** ramène ce chiffre à
  0,75 par heure en détectant toujours 99,5 % des vraies discussions ;
- **dérive du comptage** : avec 2 % de passages manqués, le compteur garde jusqu'à
  4 personnes fantômes la nuit ; une remise à zéro nocturne (pas de mouvement PIR
  pendant 30 min) corrige le problème ;
- **prédiction** : une régression Ridge prévoit l'occupation par créneau de 15 min avec
  une erreur moyenne de 1,03 personne (R² = 0,946), mieux que les modèles de référence
  et que les forêts aléatoires.

## 7. Tests

```powershell
py -m unittest discover -s tests -v
```

Les 24 tests vérifient le contrat (validation, règles des LED, redémarrage, filtres du
bruit), le simulateur (messages conformes, intervalle, couleur attendue pour chaque
scénario, reproductibilité, vitesse), un aller-retour MQTT réel (mini broker +
paho-mqtt, message retenu, jokers `+` et `#`) et l'API factice (404 sans données,
endpoints, CORS, service du dashboard).

## 8. Points à valider avec A et B

Voir [`docs/contrat.md`](docs/contrat.md), section « Précisions proposées par la partie C » :

1. le préfixe du groupe et le broker utilisés ;
2. le format exact de la réponse de `GET /etat` et de `GET /stats` ;
3. le filtre du bruit (médiane sur 5 mesures recommandée par l'analyse) ;
4. la gestion du redémarrage de l'ESP32 et la remise à zéro nocturne du compteur.

## 9. Documents

- [Rapport de la partie C](docs/rapport_partie_C.pdf) (version Word : `docs/rapport_partie_C.docx`,
  régénérés par `py docs/generer_rapport.py`)
- [Contrat commun](docs/contrat.md)
- [Déroulé de la vidéo de démonstration](docs/scenario_demo.md)
