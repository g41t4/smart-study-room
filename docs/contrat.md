# Contrat MQTT — Salle d'étude intelligente

## Broker MQTT

- **Host** : `broker.hivemq.com`
- **Port** : `1883` (non chiffré, pas d'authentification)
- **Protocole** : MQTT v3.1.1

## Préfixe commun

Tous les topics commencent par `xk92` pour éviter les collisions avec d'autres projets sur le broker public.

## Topics

### 1. Capteurs → Backend/Dashboard (Partie A → Parties B/C)

- **Topic** : `xk92/salle/mesures`
- **Direction** : publication depuis l'ESP32
- **Fréquence** : 1 message toutes les 3 secondes
- **Payload** : JSON

### 2. Backend → ESP32 (Parties B/C → Partie A)

- **Topic** : `xk92/salle/led`
- **Direction** : l'ESP32 est abonné (subscribe)
- **Payload** : texte brut, valeurs possibles :
  - `ROUGE` → salle fermée ou pleine
  - `ORANGE` → salle presque pleine
  - `VERTE` → salle libre
- **Persistance** : il est conseillé d'utiliser le flag `retained` pour que l'ESP32 reçoive le dernier état connu au redémarrage

## Format JSON des mesures

```json
{
  "ts": "2026-12-01T14:32:17",
  "entrees": 12,
  "sorties": 9,
  "pir": 1,
  "bruit": 340,
  "temp": 22.5,
  "hum": 48.0
}
```

### Description des champs

| Champ     | Type   | Unité         | Plage       | Description                               |
|-----------|--------|---------------|-------------|-------------------------------------------|
| `ts`      | string | ISO 8601      | —           | Horodatage (`YYYY-MM-DDTHH:MM:SS`)        |
| `entrees` | int    | personnes     | 0 → +∞      | Cumul des entrées depuis le démarrage     |
| `sorties` | int    | personnes     | 0 → +∞      | Cumul des sorties depuis le démarrage     |
| `pir`     | int    | booléen       | 0 ou 1      | Présence détectée (1) ou non (0)          |
| `bruit`   | int    | ADC (12 bits) | 0 → 4095    | Niveau sonore simulé                      |
| `temp`    | float  | °C            | -40 → 80    | Température (DHT22)                       |
| `hum`     | float  | %             | 0 → 100     | Humidité (DHT22)                          |

## Seuils et constantes (partie A)

| Constante               | Valeur  | Description                                          |
|-------------------------|---------|------------------------------------------------------|
| Distance seuil HC-SR04  | 50 cm   | Une personne est détectée si distance < 50 cm        |
| Délai max A↔B           | 2000 ms | Temps max entre les capteurs A et B pour un passage valide |
| Intervalle publication  | 3000 ms | Fréquence d'envoi MQTT                               |
| Intervalle DHT22        | 2000 ms | Délai minimum entre 2 lectures du capteur            |

## Calculs utiles pour les parties B/C

```
Occupation actuelle = entrees - sorties
Taux d'occupation   = (entrees - sorties) / capacité_max × 100
```

**LED à afficher :**

| Condition                                              | LED      |
|--------------------------------------------------------|----------|
| `occupation < capacité_max × 0.8` (inclut occupation = 0) | `VERTE`  |
| `capacité_max × 0.8 ≤ occupation < capacité_max`       | `ORANGE` |
| `occupation ≥ capacité_max`                            | `ROUGE`  |

## Note technique (Wokwi)

- Ponts diviseurs 5V→3.3V retirés en simulation Wokwi pour la lisibilité.
- À remettre sur un ESP32 réel (1 kΩ + 2 kΩ sur chaque broche ECHO).
- Le potentiomètre simule le capteur KY-038 (absent de Wokwi).
