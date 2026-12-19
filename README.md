# Salle d'étude intelligente

Projet en 3 parties qui communiquent via MQTT :

| Partie | Dossier       | Rôle                                         | Statut        |
|--------|---------------|----------------------------------------------|---------------|
| A      | `esp32/`      | Capteurs + LEDs (ESP32 simulé sur Wokwi)     | Terminée      |
| B      | `backend/`    | Backend : reçoit les mesures, calcule l'état | À faire       |
| C      | `partie-c/`   | Dashboard, simulateur, analyse des données   | Terminée (intégration à valider) |

> **Commencez par lire [`docs/contrat.md`](docs/contrat.md)** : c'est le document qui définit comment les 3 parties communiquent.

## Ce qui a été fait (partie A)

Une simulation Wokwi d'un ESP32 qui :

1. **Compte les personnes** qui entrent et sortent de la salle avec 2 capteurs de distance HC-SR04 (une personne est détectée à moins de 50 cm ; les deux capteurs doivent déclencher à moins de 2 s d'intervalle pour valider un passage).
2. **Détecte la présence** avec un capteur PIR.
3. **Mesure le bruit** (un potentiomètre simule le capteur KY-038, absent de Wokwi), la **température** et l'**humidité** (DHT22).
4. **Publie toutes les 3 secondes** un message JSON sur le broker MQTT public.
5. **Écoute un topic** pour allumer la LED rouge, orange ou verte selon ce que le backend lui envoie.

## Schéma de fonctionnement

```
ESP32 ──publie──► xk92/salle/mesures ──► Backend (B) / Dashboard (C)
ESP32 ◄─écoute─── xk92/salle/led     ◄── Backend (B)
        (broker.hivemq.com:1883)
```

## Contenu du dépôt

| Fichier / dossier       | Contenu                                                                                          | Pour qui           |
|-------------------------|--------------------------------------------------------------------------------------------------|--------------------|
| `docs/contrat.md`       | **Le contrat MQTT** : broker, topics, format JSON, description des champs, seuils, calcul de l'occupation et règle des LEDs | B et C (essentiel) |
| `esp32/sketch.ino`      | Code Arduino de l'ESP32 (lecture des capteurs, WiFi, MQTT, LEDs)                                 | A                  |
| `esp32/diagram.json`    | Schéma du circuit Wokwi (composants et câblage)                                                  | A                  |
| `esp32/libraries.txt`   | Bibliothèques Arduino nécessaires : PubSubClient, DHT sensor library, Adafruit Unified Sensor, ArduinoJson | A       |
| `esp32/README.md`       | Comment lancer la simulation Wokwi et tester avec MQTT Explorer                                  | Tous               |
| `esp32/EXPLICATIONS.md` | Explication détaillée du code : câblage, comptage entrées/sorties, messages MQTT, limites connues | Tous (à lire)      |
| `backend/`              | Vide pour l'instant (partie B)                                                                   | B                  |
| `partie-c/`             | Partie C : dashboard web, simulateur de capteurs, outils de test, analyse et prédiction, rapport. Voir [`partie-c/README.md`](partie-c/README.md) (section 0 : écarts avec le contrat) | C |

## Ce qu'il faut savoir pour développer B et C

- **Broker** : `broker.hivemq.com`, port `1883`, sans authentification (broker public : tout le monde peut lire vos messages).
- **Préfixe** : tous les topics commencent par `xk92`.
- **À écouter** : `xk92/salle/mesures` (JSON, 1 message / 3 s) avec les champs `ts`, `entrees`, `sorties`, `pir`, `bruit`, `temp`, `hum`.
- **À publier** : `xk92/salle/led` avec le texte brut `VERTE`, `ORANGE` ou `ROUGE` (de préférence avec le flag `retained`).
- **Calculs** : `occupation = entrees - sorties` ; `VERTE` si occupation < 80 % de la capacité, `ORANGE` entre 80 % et 100 %, `ROUGE` à partir de 100 %. La capacité maximale est à définir ensemble.

## Tester rapidement

1. Installer [MQTT Explorer](https://mqtt-explorer.com/).
2. Se connecter à `broker.hivemq.com:1883`, s'abonner à `xk92/#`.
3. Lancer la simulation Wokwi (voir `esp32/README.md`) : les messages arrivent toutes les 3 secondes.
4. Publier `ROUGE`, `ORANGE` ou `VERTE` sur `xk92/salle/led` pour tester les LEDs.

## Points à valider ensemble avant de coder

- Le préfixe `xk92` et le format JSON vous conviennent-ils ? Faut-il d'autres champs (`capacite_max`, `occupation`, `etat_led`) ?
- La fréquence de 3 s est-elle adaptée ?
- Faut-il un message `HELLO` publié au démarrage de l'ESP32 ?
- Faut-il un message immédiat à chaque entrée/sortie, en plus du message périodique ?

Tout changement du contrat doit être fait **avant** que B et C ne codent, puis reporté dans `docs/contrat.md`.
