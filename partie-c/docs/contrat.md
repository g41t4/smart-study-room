# Contrat commun : salle d'étude intelligente

> **Statut : proposition de la partie C, à valider à trois** (A : ESP32 simulé, B : backend,
> C : données et dashboard). Les paragraphes 3.1 à 3.5 reprennent le contrat du guide ; la
> section 4 regroupe les précisions que la partie C propose d'ajouter. Rien ne doit être
> changé ici sans l'accord des trois membres.
>
> Traduction en code : [`commun/contrat.py`](../commun/contrat.py) (validation des messages
> et calcul de l'état), utilisable aussi comme référence par la partie B.
>
> **Dans le dépôt de l'équipe, le contrat de référence est `docs/contrat.md` à la racine**
> (écrit par la partie A : broker HiveMQ, topics `xk92/salle/...`, LED en texte). Les
> écarts entre les deux documents sont listés dans le README de la partie C (section 0) ;
> ce document-ci reste une proposition, en particulier pour l'API REST (section 4).

## 1. Paramètres partagés

| Paramètre | Valeur proposée | Remarque |
|---|---|---|
| Préfixe du groupe `GROUPE` | `salle-xk92` | à remplacer par la valeur choisie en séance 0 ; doit être unique sur un broker public |
| Broker MQTT | `localhost:1883` en développement | `test.mosquitto.org` ou `broker.hivemq.com` en intégration (Wokwi ne voit pas `localhost`) |
| Capacité de la salle | 20 places | |
| Seuil de bruit | 500 | amplitude max - min du KY-038 sur 100 ms (ADC 12 bits, 0 à 4095) |
| Période d'envoi des mesures | 3 s (entre 2 et 5 s) | plus un envoi immédiat à chaque passage |
| Heure | UTC, ISO 8601 avec `Z` | l'affichage en heure locale est fait par le dashboard |

## 3.1 Topics MQTT

| Topic | Publié par | Lu par | QoS | Retain |
|---|---|---|---|---|
| `salle/GROUPE/capteurs` | ESP32 (A) ou simulateur (C) | backend (B) | 0 | non |
| `salle/GROUPE/etat` | backend (B) | ESP32 (LED), outils de test | 1 | **oui** |

Avec `retain`, l'ESP32 reçoit le dernier état dès qu'il se (re)connecte : les LED ne
restent jamais éteintes en attendant la mesure suivante.

## 3.2 Message de mesure (ESP32 → backend)

```json
{"ts": "2026-12-01T10:15:30Z", "entrees": 14, "sorties": 6, "pir": 1, "bruit": 212, "temp": 22.4, "hum": 46.8}
```

| Champ | Type | Plage | Signification |
|---|---|---|---|
| `ts` | texte | ISO 8601 | instant de la mesure, en UTC |
| `entrees` | entier | ≥ 0 | nombre cumulé d'entrées depuis le démarrage de l'ESP32 (HC-SR04 n° 1 puis n° 2) |
| `sorties` | entier | ≥ 0 | nombre cumulé de sorties depuis le démarrage (HC-SR04 n° 2 puis n° 1) |
| `pir` | entier | 0 ou 1 | mouvement détecté par le PIR |
| `bruit` | entier | 0 à 4095 | amplitude max - min du KY-038 sur une fenêtre de 100 ms |
| `temp` | réel | -20 à 60 | température du DHT22 (°C) |
| `hum` | réel | 0 à 100 | humidité du DHT22 (%) |

Les champs en plus sont tolérés (ignorés). Un message auquel il manque un champ, ou dont
un champ a le mauvais type ou sort de sa plage, est rejeté.

## 3.3 Message d'état (backend → ESP32 et dashboard)

```json
{"ts": "2026-12-01T10:15:30Z", "compteur": 8, "capacite": 20, "bruit_eleve": false, "etat": "orange"}
```

| Champ | Type | Signification |
|---|---|---|
| `ts` | texte | horodatage de la mesure qui a produit cet état |
| `compteur` | entier ≥ 0 | personnes présentes = `entrees - sorties` (jamais négatif) |
| `capacite` | entier | capacité de la salle |
| `bruit_eleve` | booléen | bruit filtré au-dessus du seuil |
| `etat` | `"vert"`, `"orange"` ou `"rouge"` | état de la salle (règles 3.4) |

## 3.4 Règles de calcul de l'état

| État | Condition | LED |
|---|---|---|
| rouge | bruit filtré > seuil **ou** compteur ≥ capacité | rouge |
| vert | compteur = 0 et bruit sous le seuil | verte |
| orange | compteur > 0, bruit sous le seuil, salle non pleine | orange |

```python
def etat_salle(compteur, bruit_eleve, capacite):
    if bruit_eleve or compteur >= capacite:
        return "rouge"
    return "vert" if compteur == 0 else "orange"
```

Le bruit est filtré sur les dernières mesures avant d'être comparé au seuil, pour qu'un
claquement de porte isolé ne fasse pas passer la salle au rouge (voir la précision P4).

## 3.5 API REST du backend (B → dashboard)

| Endpoint | Réponse |
|---|---|
| `GET /etat` | dernier état (3.3) et dernière mesure (3.2) |
| `GET /historique?limite=100` | les `limite` dernières mesures, de la plus ancienne à la plus récente |
| `GET /stats` | moyennes, pic d'occupation, durée passée dans chaque état |

Le **CORS doit être activé** (`Access-Control-Allow-Origin: *`) : le dashboard peut être
ouvert depuis un fichier local ou un autre port. Avec FastAPI :

```python
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])
```

## 4. Précisions proposées par la partie C

Chaque point indique ce que le dashboard attend. Le dashboard accepte aussi quelques
variantes (objet « à plat », liste encapsulée dans `{"mesures": [...]}`) pour que le
branchement avec B soit simple, mais un format unique évite les surprises.

### P1. Format de `GET /etat`

```json
{
  "etat": {"ts": "2026-12-01T10:15:30Z", "compteur": 8, "capacite": 20, "bruit_eleve": false, "etat": "orange"},
  "derniere_mesure": {"ts": "2026-12-01T10:15:30Z", "entrees": 14, "sorties": 6, "pir": 1, "bruit": 212, "temp": 22.4, "hum": 46.8},
  "seuil_bruit": 500
}
```

Tant qu'aucune mesure n'a été reçue : code **404** avec `{"detail": "Aucune mesure reçue pour l'instant"}`
(le dashboard affiche alors « En attente des premières mesures » au lieu d'une erreur).

### P2. Format de `GET /historique?limite=N`

Une liste JSON triée de la plus ancienne à la plus récente. Chaque élément est une mesure
3.2 à laquelle on ajoute `compteur` et `etat` calculés au moment de la réception
(et, si possible, `bruit_filtre`). Liste vide `[]` s'il n'y a pas encore de données.

```json
[{"ts": "2026-12-01T10:15:27Z", "entrees": 14, "sorties": 6, "pir": 1, "bruit": 198, "temp": 22.4, "hum": 46.8,
  "compteur": 8, "etat": "orange", "bruit_filtre": 205.3}]
```

### P3. Format de `GET /stats`

```json
{
  "nb_mesures": 1840, "depuis": "2026-12-01T08:00:02Z", "jusqua": "2026-12-01T09:32:00Z", "capacite": 20,
  "compteur_moyen": 9.4, "taux_occupation_moyen": 0.47,
  "pic_occupation": {"compteur": 20, "ts": "2026-12-01T09:05:12Z"},
  "bruit_moyen": 231.5, "bruit_max": 1210, "temp_moyenne": 22.6, "hum_moyenne": 47.1,
  "duree_etats_s": {"vert": 310, "orange": 4620, "rouge": 590},
  "part_etats": {"vert": 0.056, "orange": 0.836, "rouge": 0.107},
  "mesures_invalides": 3
}
```

Tous les champs sont facultatifs : le dashboard calcule lui-même, à partir de
l'historique, ceux qui manquent.

### P4. Filtre du bruit : médiane sur 5 mesures

Le contrat initial propose une moyenne sur 3 mesures. L'analyse (rapport de la partie C,
section 5.3) montre, sur 36 heures de salle occupée simulées à 3 s par mesure et au seuil
de 500 :

| Filtre | Délai de réaction | Passages au rouge à tort par heure | Discussions détectées |
|---|---|---|---|
| aucun | 3 s | 44,1 | 99,5 % |
| moyenne sur 3 (contrat initial) | 9 s | 9,1 | 99,9 % |
| moyenne sur 5 | 15 s | 2,5 | 99,8 % |
| **médiane sur 5 (proposé)** | **15 s** | **0,75** | **99,5 %** |
| médiane sur 7 | 21 s | 0,14 | 99,3 % |

La médiane ignore les pics isolés (porte, chaise), alors que la moyenne les étale sur
plusieurs mesures. **Proposition : médiane sur les 5 dernières mesures, seuil 500
inchangé.** Dans `commun/contrat.py` : `FILTRE_BRUIT = "mediane"` et `FENETRE_BRUIT = 5`.
Tant que ce point n'est pas validé, le code de C garde la moyenne sur 3.

### P5. Redémarrage de l'ESP32

`entrees` et `sorties` sont des cumuls remis à zéro quand l'ESP32 redémarre. Si le backend
calculait simplement `entrees - sorties`, la salle passerait d'un coup à 0 personne.
Proposition : quand un cumul diminue, le backend garde l'occupation courante comme base :

```
compteur = max(0, base + entrees - sorties)      # base = compteur juste avant le redémarrage
```

Le scénario `redemarrage` du simulateur vérifie ce cas (10 personnes présentes, compteur
attendu = 10 après le redémarrage).

### P6. Remise à zéro nocturne du compteur

Les capteurs ultrason ratent quelques passages (deux personnes qui se suivent de près).
Avec 2 % de passages manqués, l'analyse montre jusqu'à 4 personnes « fantômes » encore
comptées la nuit. Proposition : remettre le compteur à 0 à 3 h si le PIR n'a détecté
aucun mouvement depuis 30 minutes (l'erreur maximale passe à 3 et les nuits reviennent
à 0).

### P7. Messages invalides

Le backend rejette les messages mal formés (JSON invalide, champ manquant, mauvais type,
valeur hors plage) sans s'arrêter, les compte (`mesures_invalides` dans `/stats`) et ne
change pas l'état publié. Le scénario `invalide` du simulateur envoie 8 cas différents.

### P8. Horodatage

`ts` est toujours en UTC avec `Z`. L'ESP32 de Wokwi a l'heure par NTP
(`configTime(0, 0, "pool.ntp.org")`) ; s'il n'a pas encore l'heure, le backend peut
remplacer `ts` par l'heure de réception.

### P9. Qualité de service

Mesures en QoS 0 (la bibliothèque PubSubClient de l'ESP32 ne publie qu'en QoS 0 ; une
mesure perdue est remplacée 3 s plus tard). État en QoS 1 avec `retain` (le dernier état
compte pour les LED).

## 5. Vérifier qu'un composant respecte le contrat

```powershell
py outils/ecouter.py --broker test.mosquitto.org --groupe salle-xk92
```

L'écoute valide chaque message reçu sur `salle/<groupe>/#`, recalcule l'état attendu à
partir des mesures et le compare à l'état publié par le backend. Elle sert à A (format
des mesures de l'ESP32) comme à B (état publié).

## 6. Validation

| Partie | Responsable | Accord (date) | Remarques |
|---|---|---|---|
| A : ESP32 simulé | | | |
| B : backend et API | | | |
| C : données et dashboard | EL GHALA Soufiane | proposé le 6 décembre 2026 | |
