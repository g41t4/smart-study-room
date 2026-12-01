# Partie A — ESP32 (simulation Wokwi)

## Lancer la simulation

1. Aller sur https://wokwi.com
2. Créer un nouveau projet ESP32
3. Remplacer le contenu de `sketch.ino` par le fichier fourni
4. Remplacer le contenu de `diagram.json` par le fichier fourni
5. Créer un fichier `libraries.txt` avec les 4 bibliothèques listées
6. Cliquer sur ▶ Start Simulation

## Tester avec MQTT Explorer

1. Installer MQTT Explorer (https://mqtt-explorer.com/)
2. Se connecter à `broker.hivemq.com:1883` (sans mot de passe)
3. S'abonner à `xk92/#`
4. Voir les messages arriver toutes les 3 secondes sur `xk92/salle/mesures`
5. Pour tester les LEDs : publier `ROUGE`, `ORANGE` ou `VERTE` sur `xk92/salle/led`

## Architecture

- ESP32 DevKit v1 (simulation Wokwi)
- WiFi : réseau simulé `Wokwi-GUEST`
- MQTT : broker public `broker.hivemq.com:1883`
- Capteurs : 2× HC-SR04, 1× DHT22, 1× PIR, 1× potentiomètre (bruit)
- Actionneurs : 3 LEDs (rouge / orange / verte)

## Notes techniques

- Ponts diviseurs 5V→3.3V retirés en simulation (à remettre sur montage réel)
- Le potentiomètre simule le capteur KY-038 (non disponible dans Wokwi)
- Pull-up 10 kΩ obligatoire sur DATA du DHT22 (même en simulation)

## Contrat MQTT

Voir [`docs/contrat.md`](docs/contrat.md).
