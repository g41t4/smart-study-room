# Salle d'étude intelligente

Projet IoT de suivi d'une salle d'étude. Le dépôt regroupe trois composants réalisés : une simulation de capteurs ESP32, un backend MQTT avec API et stockage, ainsi qu'un simulateur, un dashboard et des outils d'analyse.

## Fonctionnalités réalisées

- **ESP32 (`esp32/`)** : simulation Wokwi avec deux capteurs HC-SR04 pour compter les entrées et sorties, un capteur PIR, un potentiomètre simulant le bruit et un DHT22. Les mesures sont publiées en MQTT et les commandes reçues pilotent les LEDs.
- **Backend (`backend/`)** : réception et validation des mesures MQTT, calcul de l'état de la salle, stockage SQLite, publication de l'état des LEDs et API REST FastAPI.
- **Partie données et dashboard (`partie-c/`)** : simulateur de capteurs, dashboard web, outils de test MQTT et API, analyse de données et prédiction d'affluence.

## Architecture et messages

```text
ESP32 ou simulateur ── MQTT ──► Backend ──► SQLite
                                      │
                                      ├──► API REST ──► Dashboard
                                      └──► MQTT ──► LEDs ESP32
```

Le contrat MQTT commun est décrit dans [`docs/contrat.md`](docs/contrat.md). Le broker utilisé par défaut est `broker.hivemq.com:1883` :

- Mesures : `xk92/salle/mesures`, au format JSON (`ts`, `entrees`, `sorties`, `pir`, `bruit`, `temp`, `hum`), toutes les 3 secondes.
- Commande LED : `xk92/salle/led`, avec le texte `VERTE`, `ORANGE` ou `ROUGE`.
- État détaillé du backend : `xk92/salle/etat`.

## Démarrer le backend

Prérequis : Python 3.10 ou plus récent.

```bash
cd backend
python -m venv .venv
```

Activez l'environnement virtuel, puis installez les dépendances et lancez le service :

```bash
# Linux / macOS
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

```powershell
# Windows PowerShell
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

L'API est disponible sur <http://localhost:8000> et sa documentation interactive sur <http://localhost:8000/docs>. Les mesures et états sont enregistrés dans `backend/salle.db`.

## Simuler et tester

### Simuler l'ESP32

Ouvrez le [projet Wokwi](https://wokwi.com/projects/482204162585879553) correspondant à `esp32/`. Les messages MQTT apparaissent sur le broker configuré dans [`docs/contrat.md`](docs/contrat.md). Pour les observer, connectez MQTT Explorer à `broker.hivemq.com:1883` et abonnez-vous à `xk92/#`.

### Tester le backend avec des mesures simulées

Avec le backend lancé, ouvrez un second terminal dans `backend/` et exécutez :

```bash
python outils/envoyer_scenario.py tous
```

Pour lancer les tests du backend sans broker MQTT :

```bash
python -m unittest discover tests -v
```

### Lancer la démonstration de la partie C

Pour afficher le dashboard en mode démonstration sans serveur, ouvrez [`partie-c/dashboard/index.html`](partie-c/dashboard/index.html) dans un navigateur.

Pour utiliser l'API factice de la partie C, installez ses dépendances et lancez-la depuis `partie-c/` :

```bash
cd partie-c
python -m pip install -r requirements.txt
python outils/api_factice.py
```

Ouvrez ensuite <http://localhost:8000/dashboard/>. Pour démarrer également le simulateur et les tests MQTT, consultez [`partie-c/README.md`](partie-c/README.md), qui décrit les commandes de démonstration et les options disponibles.

Pour connecter le dashboard au backend réel, lancez le backend puis définissez son URL dans `partie-c/dashboard/config.js` ou dans l'adresse du dashboard, par exemple `index.html?mode=api&api=http://localhost:8000`.

## Tests et documentation

- Backend : `python -m unittest discover tests -v` depuis `backend/`.
- Partie C : `python -m unittest discover -s tests -v` depuis `partie-c/`.
- Détails du backend et de son API : [`backend/README.md`](backend/README.md).
- Simulateur, dashboard, analyse et scénarios de démonstration : [`partie-c/README.md`](partie-c/README.md).
- Format des messages MQTT : [`docs/contrat.md`](docs/contrat.md).
