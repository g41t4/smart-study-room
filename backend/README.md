# Partie B — Backend (MQTT, Python, SQLite, FastAPI)

Le backend reçoit les mesures de l'ESP32 par MQTT, les stocke dans SQLite,
calcule l'état de la salle (vert / orange / rouge), envoie la couleur aux LED
de l'ESP32 et expose les données au dashboard via une API REST.

```
ESP32 (Wokwi) --xk92/salle/mesures--> broker.hivemq.com --> backend --> SQLite
ESP32 (LED)  <--xk92/salle/led  (VERTE/ORANGE/ROUGE, retain)--+  |
outils/tests <--xk92/salle/etat (JSON format 3.3, retain)------+  +--> API REST --> dashboard (C)
```

Compatible avec :
- le contrat du dépôt `docs/contrat.md` (partie A) : topics `xk92/salle/...`,
  LED en texte brut, `ts` en heure locale sans fuseau ;
- les formats d'API proposés par la partie C (`partie-c/docs/contrat.md`, P1 à P3, P5, P7).

## Contenu du dossier

| Fichier | Rôle |
|---|---|
| `config.json` | Broker, topics, capacité, règle de couleur, seuil de bruit… |
| `main.py` | API FastAPI + démarrage du client MQTT en tâche de fond |
| `client_mqtt.py` | Abonné MQTT : validation, stockage, publication LED et état |
| `logique.py` | Calcul du compteur et de la couleur (testable seul) |
| `modeles.py` | Formats JSON, validés avec pydantic |
| `base.py` | Schéma et accès SQLite |
| `stats.py` | Calculs de `/stats` |
| `mosquitto.conf` | Configuration pour un Mosquitto local (facultatif) |
| `outils/envoyer_scenario.py` | Envoie de fausses mesures pour tester |
| `tests/test_logique.py` | Tests automatiques (sans broker) |

---

## 1. Installation

### Windows
1. **Python 3.10+** : https://www.python.org/downloads/ → cochez *« Add python.exe to PATH »*.
2. **MQTT Explorer** : https://mqtt-explorer.com → version Windows.
3. **Mosquitto** (facultatif, seulement pour travailler hors ligne) :
   https://mosquitto.org/download/ → installeur Windows 64 bits.
4. **Environnement Python** (dans le dossier `backend/`) :
   ```powershell
   py -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```
   Si PowerShell refuse `activate` : `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, puis réessayez.

### Linux (Ubuntu / Debian)
```bash
sudo apt install python3 python3-venv mosquitto mosquitto-clients
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```
MQTT Explorer : `sudo snap install mqtt-explorer` ou l'AppImage de mqtt-explorer.com.

---

## 2. Configuration (`config.json`)

| Clé | Valeur par défaut | Signification |
|---|---|---|
| `broker_hote` | `broker.hivemq.com` | Broker de l'équipe (Wokwi ne peut joindre qu'un broker public) |
| `topics_mesures` | `["xk92/salle/mesures"]` | Topic(s) où arrivent les mesures. On peut en ajouter un 2e, ex. celui du simulateur de C |
| `topic_led` | `xk92/salle/led` | Texte `VERTE` / `ORANGE` / `ROUGE` pour l'ESP32 |
| `topic_etat` | `xk92/salle/etat` | État complet en JSON (mettre `""` pour ne pas le publier) |
| `capacite` | `20` | Nombre de places (**à décider à trois**) |
| `regle_couleur` | `fiche` | `fiche` (avec le bruit) ou `occupation` (règle 80 % du contrat de A), voir section 7 |
| `seuil_bruit` | `500` | Au-dessus (bruit filtré) → salle bruyante (règle `fiche`) |
| `filtre_bruit` / `fenetre_bruit` | `mediane` / `5` | Filtre du bruit (proposition P4 de C) |
| `remise_zero_heure` | `3` | Heure locale de la remise à zéro nocturne (`-1` pour désactiver) |
| `remise_zero_silence_minutes` | `30` | …seulement si aucun mouvement PIR depuis ce délai |
| `decalage_heure_locale` | `1` | Heure locale = UTC + 1 h (Maroc) |

Chaque valeur peut être changée sans modifier le fichier, par variable
d'environnement en majuscules :
```powershell
$env:BROKER_HOTE="localhost"; py main.py          # Windows PowerShell
```
```bash
BROKER_HOTE=localhost python main.py              # Linux
```

---

## 3. Lancement

Dans le dossier `backend/`, venv activé :
```bash
python main.py          # Windows : py main.py
```
Vous devez voir `Connecté. Abonnement à xk92/salle/mesures`.

- API : http://localhost:8000
- Documentation interactive : **http://localhost:8000/docs**
- État de la connexion : http://localhost:8000/sante

Pour que le dashboard d'un collègue appelle votre API : même WiFi, adresse IP
de votre PC (`ipconfig` sous Windows, `ip a` sous Linux), ex.
`http://192.168.1.20:8000`, et autorisez le port 8000 dans le pare-feu
(Windows, PowerShell administrateur) :
```powershell
netsh advfirewall firewall add rule name="API backend 8000" dir=in action=allow protocol=TCP localport=8000
```

### Travailler hors ligne avec un Mosquitto local (facultatif)
```powershell
"C:\Program Files\mosquitto\mosquitto.exe" -c mosquitto.conf -v     # Windows, terminal 1
```
```bash
sudo systemctl stop mosquitto && mosquitto -c mosquitto.conf -v     # Linux, terminal 1
```
puis lancez le backend avec `BROKER_HOTE=localhost`. L'ESP32 Wokwi, lui, ne
verra pas ce broker : c'est uniquement pour tester avec les fausses mesures.

---

## 4. Tester

**Tests automatiques** (aucun broker nécessaire) :
```bash
python -m unittest discover tests -v
```

**Voir les messages** : MQTT Explorer → Host `broker.hivemq.com`, Port `1883`,
Connect. Dans l'arborescence, ouvrez `xk92` → `salle`.

**Fausses mesures** (backend lancé, 2e terminal avec le venv) :
```bash
python outils/envoyer_scenario.py tous
```
Scénarios : `vide`, `entree`, `bruit`, `pleine`, `sortie`, `redemarrage`, `invalide`, `tous`.
Arrêtez la simulation Wokwi pendant ce test, sinon ses mesures se mélangent aux fausses.

**Avec le vrai ESP32 simulé** : lancez le projet Wokwi de la partie A
(lien dans `esp32/wokwi-project.txt`) et le backend. Déplacez les curseurs
des capteurs : la LED doit changer en quelques secondes.

**Sans broker** : dans http://localhost:8000/docs → `POST /test/mesure` →
*Try it out* → envoyez
`{"entrees": 1, "sorties": 0, "pir": 1, "bruit": 340, "temp": 22.5, "hum": 48}`.

**Base** : ouvrez `salle.db` avec DB Browser for SQLite (https://sqlitebrowser.org).

### Checklist
- [ ] Salle vide, bruit faible → LED `VERTE`
- [ ] Une entrée → compteur 1, `ORANGE` (règle `fiche`)
- [ ] Bruit au-dessus du seuil → `ROUGE` (règle `fiche`)
- [ ] Compteur = capacité → `ROUGE`
- [ ] Sorties → retour `ORANGE` puis `VERTE`
- [ ] Message invalide → ignoré, compté dans `/stats` (`mesures_invalides`)
- [ ] Relance de `main.py` → les données sont toujours là, le compteur repart de la bonne valeur
- [ ] Redémarrage de la simulation Wokwi → l'occupation est conservée

---

## 5. API

| Endpoint | Réponse |
|---|---|
| `GET /etat` | `{"etat": {…}, "derniere_mesure": {…}, "seuil_bruit": 500}` — **404** `{"detail": "Aucune mesure reçue pour l'instant"}` tant que rien n'est arrivé |
| `GET /historique?limite=100` | Liste des dernières mesures, de la plus ancienne à la plus récente (`[]` si vide) |
| `GET /stats?heures=24` | Format P3 de la partie C. Sans `heures` : tout l'historique |
| `GET /sante` | Connexion au broker, topics, règle, derniers messages rejetés |
| `POST /test/mesure` | Injecte une mesure à la main (tests) |

Exemple de mesure dans `/historique` et `derniere_mesure` :
```json
{"ts": "2026-12-01T10:15:30Z", "entrees": 12, "sorties": 9, "pir": 1, "bruit": 340.0,
 "temp": 22.5, "hum": 48.0, "compteur": 3, "etat": "orange", "bruit_filtre": 322.0}
```
Exemple de `/stats` :
```json
{"nb_mesures": 1840, "depuis": "…", "jusqua": "…", "capacite": 20,
 "compteur_moyen": 9.4, "taux_occupation_moyen": 0.47,
 "pic_occupation": {"compteur": 20, "ts": "…"},
 "bruit_moyen": 231.5, "bruit_max": 1210.0, "temp_moyenne": 22.6, "hum_moyenne": 47.1,
 "duree_etats_s": {"vert": 310, "orange": 4620, "rouge": 590},
 "part_etats": {"vert": 0.056, "orange": 0.836, "rouge": 0.107},
 "temps_confort_pourcent": 92.0, "mesures_invalides": 3}
```
CORS est activé pour toutes les origines.

---

## 6. Base SQLite

```sql
mesures(id, ts, entrees, sorties, pir, bruit, temp, hum, compteur, etat, bruit_filtre)
etats  (id, ts, compteur, capacite, bruit_eleve, etat)      -- une ligne à chaque changement
rejets (id, ts, topic, raison, contenu)                      -- messages invalides
```
Index sur `ts` dans les trois tables. Tous les `ts` sont en UTC avec `Z`.

---

## 7. Choix techniques (à expliquer à l'oral)

- **Compteur à partir des cumuls** : on additionne la différence entre deux
  messages. Un message perdu ne fausse rien, et si un cumul diminue, l'ESP32 a
  redémarré : on garde l'occupation au lieu de retomber à 0. Jamais négatif.
- **Filtre du bruit** : médiane des 5 dernières mesures (étude de la partie C :
  un claquement de porte isolé ne fait plus passer la salle au rouge).
- **Remise à zéro nocturne** : à 3 h, si aucun mouvement depuis 30 min, le
  compteur revient à 0 (les ultrasons ratent quelques passages dans la journée).
- **LED en texte, état en JSON** : l'ESP32 de A attend `VERTE`/`ORANGE`/`ROUGE` ;
  le JSON complet reste publié à part pour les outils de C. Les deux avec
  `retain`, et republiés au démarrage du backend.
- **Horodatage** : l'ESP32 envoie l'heure locale sans fuseau. Le backend la
  remplace par l'heure de réception en UTC (écart ≤ 3 s), ce qui évite toute
  erreur de fuseau. Un `ts` avec fuseau (simulateur de C) est conservé.
- **Validation** : pydantic rejette les champs manquants, les mauvais types et
  les valeurs hors plage ; les champs en plus sont ignorés. Les rejets sont
  enregistrés et comptés, l'état publié ne change pas.
- **SQLite multi-thread** : une connexion courte par opération et un verrou
  pour les écritures (le thread MQTT écrit, les threads de l'API lisent).
- **Reconnexion** : paho-mqtt se reconnecte seul (1 à 30 s) et se réabonne
  dans `on_connect`.

## 8. À décider à trois (puis noter dans `docs/contrat.md`)

1. **Règle des LED.** Le contrat de A dit : vert < 80 % de la capacité, orange
   de 80 à 100 %, rouge ≥ 100 %, sans le bruit. La fiche du projet dit : vert =
   vide et calme, orange = occupée et calme, rouge = bruyante ou pleine. Le
   backend fait les deux (`regle_couleur`), `fiche` par défaut.
2. **Capacité** (20 par défaut) et **seuil de bruit** (500). Attention : dans
   Wokwi, `bruit` est la position du potentiomètre, pas une amplitude.
3. **Médiane sur 5** (P4) et **remise à zéro à 3 h** (P6), proposés par C.
4. Le **topic du simulateur de C** (`salle/salle-xk92/capteurs`) diffère de
   celui de l'ESP32 : soit C passe à `xk92/salle/mesures`, soit on ajoute son
   topic dans `topics_mesures`.
