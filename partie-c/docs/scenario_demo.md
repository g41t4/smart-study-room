# Vidéo de démonstration : déroulé

Deux vidéos sont prévues :

1. **la vidéo de la partie C** (environ 5 min), tournée dès maintenant sans attendre A et B :
   le simulateur remplace l'ESP32 et l'API factice remplace le backend ;
2. **la vidéo du scénario complet** du groupe (section 4), avec l'ESP32 de Wokwi et le
   backend B ; le dashboard et le déroulé restent les mêmes.

## 1. Préparation (5 minutes avant de filmer)

1. Installer les dépendances : `py -m pip install -r requirements.txt`.
2. Vérifier que tout marche : `py -m unittest discover -s tests` doit afficher `OK`.
3. Fermer les fenêtres inutiles, désactiver les notifications (mode « Ne pas déranger »).
4. Disposition de l'écran : navigateur (dashboard) sur les deux tiers gauches, fenêtre du
   simulateur sur le tiers droit (`Win + ←` et `Win + →`).
5. Enregistrement de l'écran :
   - **Outil Capture d'écran de Windows 11** : `Win + Maj + R`, sélectionner tout l'écran
     (enregistre plusieurs fenêtres à la fois) ;
   - ou **OBS Studio** (source « Capture d'écran ») si on veut aussi la webcam ou le micro
     réglé finement ;
   - la Xbox Game Bar (`Win + Alt + R`) n'enregistre qu'une seule fenêtre : à éviter ici.

## 2. Vidéo de la partie C (≈ 5 min)

| Temps | À l'écran | À dire (idées) |
|---|---|---|
| 0:00 - 0:30 | `docs/schemas/architecture.png` | Le groupe, le sujet, ma partie : données et dashboard. Pas de matériel : tout est simulé. Les messages suivent le contrat commun. |
| 0:30 - 0:50 | lancer `lancer_demo.ps1` | Une commande lance le broker, l'API factice (qui joue le rôle du backend), l'écoute du contrat, le dashboard et le simulateur. |
| 0:50 - 3:30 | dashboard + console du simulateur | Le scénario `demo` (tableau 2.1) : commenter chaque changement de couleur au moment où il arrive. |
| 3:30 - 4:00 | console : `py simulateur/simulateur.py -s redemarrage --vitesse 4` | L'ESP32 redémarre, ses cumuls repartent de 0, mais le compteur reste à 10 : le backend garde l'occupation. |
| 4:00 - 4:15 | console : `py simulateur/simulateur.py -s invalide --vitesse 4` | 8 messages mal formés : l'écoute les signale, l'API les ignore, `mesures_invalides` augmente dans `/stats`. |
| 4:15 - 4:25 | fermer la fenêtre de l'API factice | Le dashboard affiche « API injoignable » et propose la démo : il ne plante jamais. |
| 4:25 - 4:55 | figures 07 et 10, panneau « Prévision » | La calibration du bruit (médiane sur 5 mesures : 12 fois moins de fausses alertes) et la prédiction d'affluence (1 personne d'erreur en moyenne). |
| 4:55 - 5:00 | dashboard | Conclusion : tout est prêt pour brancher l'ESP32 de A et le backend de B. |

### 2.1 Le scénario `demo` minute par minute

Lancé avec `--vitesse 4` (10 min 25 s simulées, 2 min 36 s réelles). Les temps sont
comptés depuis le démarrage du simulateur ; les couleurs changent quelques secondes après
l'événement, à cause du filtrage du bruit et de la période d'envoi de 3 s.

| Temps réel | Phase | Dashboard attendu | Cas de la checklist |
|---|---|---|---|
| 0:00 - 0:11 | salle vide | **vert**, 0 / 20, PIR inactif | salle vide et calme → LED verte |
| 0:11 - 0:34 | arrivée de 8 étudiants | **orange**, le compteur monte, événements « entrée » | arrivée détectée par les deux HC-SR04 |
| 0:34 - 0:45 | révision calme | **orange**, bruit bas, PIR actif | salle occupée et calme → LED orange |
| 0:45 - 0:55 | discussion animée | **rouge** « BRUYANTE », cause : bruit au-dessus du seuil | salle bruyante → LED rouge |
| 0:55 - 1:05 | retour au calme | retour à l'**orange** | le filtre évite le clignotement |
| 1:05 - 1:42 | remplissage | **orange** puis **rouge** à 20 / 20 | salle pleine → LED rouge |
| 1:42 - 1:58 | salle pleine | **rouge** « PLEINE », cause : salle pleine (20/20), « Complet » | |
| 1:58 - 2:25 | départ général | **orange**, événements « sortie », le compteur descend | sorties détectées |
| 2:25 - 2:36 | salle vide | **vert**, 0 / 20 | retour à l'état initial |

Pendant ce temps, la fenêtre « écoute » affiche chaque message et `✓` quand l'état publié
correspond à l'état attendu.

### 2.2 Variante en direct (soutenance)

Pour répondre aux questions pendant une présentation, le mode interactif permet de
provoquer chaque cas au clavier :

```powershell
py simulateur/simulateur.py --scenario interactif
```

`e 5` (5 entrées) → orange ; `b` (discussion) → rouge, `b` à nouveau → orange ;
`e 15` → salle pleine, rouge ; `s 20` → vert ; `r` → redémarrage de l'ESP32 ;
`i` → messages invalides ; `q` → quitter.

## 3. Si quelque chose ne marche pas pendant le tournage

| Problème | Solution |
|---|---|
| port 1883 déjà utilisé | Mosquitto est déjà lancé : le script l'utilise tel quel |
| port 8000 déjà utilisé | `lancer_demo.ps1 -PortHttp 8001` |
| graphiques vides, message Chart.js | pas d'Internet : copier `chart.umd.min.js` dans `dashboard/vendor/` |
| le dashboard reste « En attente des premières mesures » | le simulateur n'est pas lancé ou n'utilise pas le même broker / groupe |
| scénario trop rapide à commenter | `lancer_demo.ps1 -Vitesse 2` (5 min 12 s) |

## 4. Vidéo du scénario complet (intégration A + B + C)

Même déroulé, avec :

| Partie C seule | Intégration |
|---|---|
| simulateur | ESP32 de Wokwi (A) : on agit sur les capteurs dans Wokwi (distance des HC-SR04, PIR, potentiomètre du micro) |
| mini broker | broker commun (`test.mosquitto.org` ou Mosquitto) |
| API factice | backend B (`uvicorn`), port 8000 |
| dashboard | le même, `?mode=api&api=http://localhost:8000` |

Points à montrer en plus :

- la **LED de Wokwi** et la **couleur du dashboard** changent en même temps (même état,
  publié avec `retain` sur `salle/GROUPE/etat`) ;
- l'écoute (`py outils/ecouter.py --broker test.mosquitto.org`) affiche `✓` pour chaque
  état publié par B ;
- si Wokwi pose problème le jour du tournage, le simulateur peut prendre sa place sans
  rien changer d'autre (même topic, même JSON).
