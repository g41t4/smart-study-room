# Projet Systèmes Embarqués et IoT : salle d'étude intelligente

**Partie C : données, dashboard et analyse. Année universitaire 2026-2027**

**Nom et prénom :** EL GHALA Soufiane

**Filière :** 2IA (2ᵉ année Cycle Ingénieur, Intelligence Artificielle)

**Module :** Systèmes Embarqués et IoT

**Groupe :** TOUIL Ghita, EL GHALA Soufiane, TIDILI Sara

**Date :** 6 décembre 2026

---

## Introduction

Le projet consiste à rendre une salle d'étude « intelligente » : un ESP32 compte les
personnes qui entrent et sortent (deux capteurs ultrason HC-SR04 placés l'un derrière
l'autre à la porte), détecte les mouvements (PIR), mesure le bruit (micro KY-038), la
température et l'humidité (DHT22), puis envoie ses mesures en MQTT. Un backend calcule
l'état de la salle et le renvoie à l'ESP32, qui allume une LED :

- **vert** : salle libre et calme ;
- **orange** : salle occupée mais calme ;
- **rouge** : salle bruyante ou pleine.

Un dashboard web permet de consulter l'état de la salle à distance, avant de s'y déplacer.

Le travail est réparti en trois parties :

| Partie | Rôle | Livrables |
|---|---|---|
| A | ESP32 simulé dans Wokwi | montage, programme, publication MQTT des mesures, LED |
| B | backend | réception MQTT, stockage, calcul de l'état, API REST |
| **C** | **données et dashboard** | **simulateur de données, dashboard, analyse et ML, rapport, schémas, vidéo** |

Ce rapport présente **ma partie, la partie C**. Elle a deux rôles : afficher les données
(dashboard), et permettre de tester toute la chaîne sans dépendre des autres parties
(simulateur, outils de test). J'y ai ajouté une analyse des données qui sert à régler
le système (seuil de bruit, comptage) et un modèle qui prévoit l'affluence.

### Conditions de réalisation

Le groupe ne dispose pas du matériel : **tout le projet est réalisé en simulation**.
L'ESP32 et ses capteurs sont simulés dans Wokwi par la partie A. Pour ne pas attendre la
fin des parties A et B, j'ai écrit mes propres outils qui jouent leur rôle et qui
respectent le même contrat.

| Élément | Dans le projet final | Ce que j'ai utilisé pour la partie C | Nature |
|---|---|---|---|
| ESP32 et capteurs | Wokwi (partie A) | mon simulateur Python, mêmes messages | simulé |
| Broker MQTT | Mosquitto ou broker public | mini broker Python, Mosquitto, `test.mosquitto.org` | logiciel réel |
| Backend | partie B (FastAPI) | API factice qui calcule l'état avec les mêmes règles | remplaçant |
| Historique de la salle | base de données de B | 6 semaines générées par le simulateur | simulé |
| Dashboard | partie C | dashboard final | réel |

Tous les chiffres de l'analyse viennent donc de **données simulées**. Ils ne décrivent pas
une vraie salle ; ils servent à valider les méthodes, qui pourront être relancées telles
quelles sur les données réelles du backend (section 5.6).

---

## 1. Architecture et contrat commun

### 1.1 Chaîne de données

![Architecture de la solution et rôle de chaque partie](schemas/architecture.png)

1. L'ESP32 (ou le simulateur) publie une mesure toutes les 3 s, et tout de suite à chaque
   passage, sur `salle/GROUPE/capteurs`.
2. Le backend calcule l'état et le publie sur `salle/GROUPE/etat` avec `retain`, pour que
   l'ESP32 retrouve l'état dès qu'il se reconnecte.
3. Le dashboard interroge l'API REST du backend (`/etat`, `/historique`, `/stats`).
4. L'analyse lit l'historique et produit la prévision affichée par le dashboard.

### 1.2 Le contrat

Les trois parties travaillent en parallèle : elles doivent s'accorder dès le début sur le
format des échanges. Ce contrat est écrit dans [`docs/contrat.md`](contrat.md) et traduit
en code dans `commun/contrat.py` (validation des messages et règles d'état), que le
simulateur, l'API factice, l'écoute et l'analyse utilisent tous.

Message de mesure (ESP32 → backend) :

```json
{"ts": "2026-12-01T10:15:30Z", "entrees": 14, "sorties": 6, "pir": 1, "bruit": 212, "temp": 22.4, "hum": 46.8}
```

Message d'état (backend → ESP32 et dashboard) :

```json
{"ts": "2026-12-01T10:15:30Z", "compteur": 8, "capacite": 20, "bruit_eleve": false, "etat": "orange"}
```

| État | Condition |
|---|---|
| rouge | bruit filtré > seuil (500) **ou** compteur ≥ capacité (20) |
| vert | compteur = 0 et bruit sous le seuil |
| orange | compteur > 0, bruit sous le seuil, salle non pleine |

### 1.3 Précisions que je propose au groupe

En écrivant le dashboard et le simulateur, j'ai rencontré des cas que le contrat initial
ne précise pas. Je les ai ajoutés à `docs/contrat.md` comme propositions, **à valider à
trois** :

| N° | Point | Proposition |
|---|---|---|
| P1 | réponse de `GET /etat` | `{"etat": {...}, "derniere_mesure": {...}, "seuil_bruit": 500}`, code 404 tant qu'il n'y a pas de mesure |
| P2 | `GET /historique` | liste triée de la plus ancienne à la plus récente, mesure + `compteur` + `etat` |
| P3 | `GET /stats` | moyennes, pic d'occupation, durée et part de chaque état, messages invalides |
| P4 | filtre du bruit | médiane sur 5 mesures au lieu de la moyenne sur 3 (section 5.3) |
| P5 | redémarrage de l'ESP32 | garder l'occupation courante comme base quand les cumuls diminuent |
| P6 | dérive du comptage | remise à zéro à 3 h si aucun mouvement depuis 30 min (section 5.4) |
| P7 | messages invalides | rejetés et comptés, sans arrêter le backend |
| P8 | horodatage | UTC avec `Z` ; heure de réception si l'ESP32 n'a pas encore l'heure NTP |
| P9 | QoS | mesures en QoS 0 (PubSubClient), état en QoS 1 avec `retain` |

---

## 2. Le simulateur de capteurs

### 2.1 Pourquoi un simulateur

Le simulateur publie exactement les mêmes messages que l'ESP32. Il sert à :

- développer le dashboard sans attendre les parties A et B ;
- fournir à B un flux de mesures pour tester son backend, avec des cas difficiles
  (redémarrage de l'ESP32, messages mal formés) qu'il est long de provoquer dans Wokwi ;
- rejouer chaque cas de la checklist finale à la demande, de façon reproductible ;
- produire un long historique pour l'analyse (6 semaines, impossible à obtenir à la main).

### 2.2 Modèle de la salle

Pour que les courbes soient crédibles et que le filtrage du backend soit vraiment testé,
le simulateur ne tire pas des valeurs au hasard : il simule ce qui se passe dans la salle,
puis ce que chaque capteur en mesure.

| Grandeur | Modèle | Pourquoi |
|---|---|---|
| passages | nombre de passages suivant une loi de Poisson, orienté vers une occupation cible (au plus 0,5 passage/s à la porte) ; quelques étudiants sortent quelques minutes et reviennent | arrivées irrégulières comme dans une vraie salle |
| comptage | `entrees` et `sorties` sont des cumuls depuis le démarrage de l'ESP32 ; option : un passage sur 50 n'est pas compté | reproduire le format et les défauts des HC-SR04 |
| PIR | probabilité de détecter un mouvement = 1 − 0,7ⁿ pour n présents, 1 après un passage | le PIR voit un mouvement, pas une personne immobile |
| bruit | ambiance 65 + 9 par personne qui révise + 75 par personne qui discute (écart-type en √n) + bruits impulsifs de 200 à 700 (porte, chaise) | même grandeur que l'ESP32 (amplitude max − min sur 100 ms) |
| température | tend vers 21 °C + 0,12 °C par personne avec une constante de temps de 15 min | inertie thermique d'une pièce |
| humidité | tend vers 44 % + 0,45 % par personne (constante de temps 20 min) | vapeur d'eau dégagée par les occupants |

Chaque mesure est ensuite légèrement bruitée (bruit de mesure du DHT22, etc.).

### 2.3 Scénarios

| Scénario | Durée simulée | Ce qui est montré |
|---|---|---|
| `vide` | 2 min | salle vide et calme : vert |
| `arrivee` | 7,5 min | arrivée de 12 étudiants : vert → orange |
| `pic_bruit` | 3,5 min | une discussion éclate puis cesse : orange → rouge → orange |
| `pleine` | 7,5 min | la salle atteint sa capacité : orange → rouge |
| `depart` | 4 min | départ général : orange → vert |
| `demo` | 10,4 min | tous les cas de la checklist à la suite (2 min 36 s avec `--vitesse 4`) |
| `redemarrage` | 3 min | l'ESP32 redémarre avec 10 personnes présentes : le compteur doit rester à 10 |
| `invalide` | 0,8 min | 8 messages mal formés que le backend doit rejeter |
| `journee` | 12 h | journée complète de 8 h à 20 h avec une affluence réaliste |
| `interactif` | sans fin | pilotage au clavier : entrées, sorties, discussion, redémarrage |

Le temps est simulé : `--vitesse 60` joue une heure en une minute, `--vitesse 0` produit
les mesures sans attendre. `--graine` rend une simulation reproductible, `--enregistrer`
et `--rejouer` permettent de rejouer exactement la même séquence.

La console affiche chaque mesure avec **l'état attendu**, ce qui permet de vérifier d'un
coup d'œil que le backend calcule la même chose. Extrait du scénario `pic_bruit` :

```
── Phase 1/3 : Révision calme (60 s simulées, 8 présents visés) ──
09:00:55  présents  8/20  E=8   S=0   PIR=1  bruit= 138  22.0 °C 48.2 %  → état attendu orange (compteur 8)
── Phase 2/3 : Discussion animée (60 s simulées, 8 présents visés) ──
09:01:03  présents  8/20  E=8   S=0   PIR=1  bruit= 834  21.9 °C 48.2 %  → état attendu rouge (compteur 8)
09:01:05  présents  8/20  E=8   S=0   PIR=1  bruit= 857  22.0 °C 48.0 %  → état attendu rouge (compteur 8)
```

### 2.4 Outils de test

| Outil | Rôle |
|---|---|
| `outils/mini_broker.py` | broker MQTT 3.1.1 écrit en Python (asyncio) : messages retenus, jokers `+` et `#` ; remplace Mosquitto sur un PC sans installation |
| `outils/ecouter.py` | s'abonne à `salle/<groupe>/#`, valide chaque message, recalcule l'état attendu et le compare à l'état publié |
| `outils/api_factice.py` | imite le backend B : reçoit les mesures (simulation interne ou MQTT), calcule l'état, le publie avec `retain`, expose `/etat`, `/historique`, `/stats` avec le CORS et sert le dashboard |
| `lancer_demo.ps1` | lance toute la chaîne en une commande et l'arrête avec Entrée |

L'écoute sert aussi aux autres parties : A peut vérifier que ses messages respectent le
contrat, B que l'état publié est le bon. Exemple de réaction de l'API factice au scénario
`invalide` (aucun de ces messages ne change l'état de la salle) :

```
Message ignoré : JSON invalide
Mesure ignorée : champ manquant : bruit
Mesure ignorée : temp = 150.0 hors de la plage [-20.0, 60.0]
Mesure ignorée : entrees doit être un entier (reçu 'trois')
Mesure ignorée : temp doit être un nombre (reçu None)
Mesure ignorée : pir = 2 hors de la plage [0, 1]
Mesure ignorée : bruit = -40 hors de la plage [0, 4095]
```

![Quatre façons de tester la partie C, de la démo seule à l'intégration finale](schemas/modes_de_test.png)

---

## 3. Le dashboard

### 3.1 Choix techniques

- **HTML, CSS et JavaScript sans framework**, avec Chart.js pour les graphiques : aucune
  installation ni compilation, le dashboard s'ouvre d'un double-clic.
- **L'adresse de l'API est un paramètre** (demandé par le guide) : dans `config.js`, dans
  le bouton ⚙ du dashboard (mémorisé dans le navigateur) ou dans l'URL
  (`?api=http://192.168.1.20:8000`).
- **Trois modes** : `api` (fonctionnement normal, interrogation toutes les 3 s), `demo`
  (rejoue un scénario enregistré, sans serveur) et `fichiers` (réponses d'API enregistrées).
- **Mêmes couleurs que les LED** (vert #1f9d55, orange #f08c00, rouge #d64545), affichage
  adapté au téléphone.

### 3.2 Contenu

![Le dashboard dans les quatre situations de la checklist](../captures/mosaique_etats.png)

| Zone | Contenu |
|---|---|
| état de la salle | grand indicateur coloré (LIBRE, OCCUPÉE, BRUYANTE, PLEINE), cause du rouge, durée dans l'état, trois LED virtuelles |
| indicateurs | occupation et places libres, bruit brut et filtré par rapport au seuil, température et humidité avec zone de confort, mouvement PIR |
| graphiques | occupation (couleur = état), bruit brut, bruit filtré et seuil, température et humidité |
| événements | entrées, sorties, passages au rouge, pics de bruit isolés ignorés grâce au filtre, redémarrage de l'ESP32 |
| statistiques | occupation moyenne, pic, bruit moyen, part du temps passée dans chaque état |
| prévision | occupation prévue heure par heure pour le jour suivant (section 5.5) |

Les événements ne sont pas envoyés par le backend : le dashboard les déduit de
l'historique (un cumul d'entrées qui augmente = une entrée, des cumuls qui diminuent = un
redémarrage de l'ESP32).

![Dashboard, salle occupée et calme (capture en taille réelle)](../captures/dashboard_orange.png)

### 3.3 Robustesse

Le dashboard doit rester lisible même quand quelque chose ne va pas :

- **API injoignable** : un bandeau rouge l'indique, les dernières valeurs restent affichées,
  et un bouton permet de passer en mode démo ;
- **plus aucune mesure depuis 20 s** : un avertissement demande si l'ESP32 est arrêté ;
- **compteur > 0 mais aucun mouvement depuis 5 min** : alerte « comptage à vérifier »
  (personnes comptées en trop, voir la section 5.4) ;
- **404 sur `/etat`** (backend démarré mais pas encore de mesure) : « En attente des
  premières mesures » au lieu d'une erreur ;
- **réponses de formes différentes** : le dashboard accepte l'objet proposé au contrat,
  un objet « à plat », ou une liste encapsulée, et calcule lui-même ce qui manque
  (compteur, bruit filtré, état, statistiques).

![Bandeau affiché quand l'API ne répond pas](../captures/dashboard_api_injoignable.png)

![Affichage sur un téléphone (390 px de large)](../captures/dashboard_mobile_ecran.png)

---

## 4. Tests et validation

### 4.1 Tests automatiques

```
py -m unittest discover -s tests
Ran 24 tests in 3.909s
OK
```

| Groupe | Tests | Ce qui est vérifié |
|---|---|---|
| contrat | 9 | message du guide valide, messages invalides refusés, règles des LED, compteur jamais négatif, redémarrage, pic de bruit isolé filtré, filtre médian, topics |
| simulateur | 10 | tous les messages conformes, intervalle de 3 s, chaque scénario donne les couleurs attendues, reproductibilité, respect de la vitesse |
| MQTT | 2 | publication reçue par un abonné à travers le mini broker, message d'état retenu, jokers |
| API factice | 3 | 404 sans données, format des trois endpoints, CORS, service du dashboard, refus de `../` |

### 4.2 Checklist de la démonstration

Chaque cas a été vérifié sur toute la chaîne (simulateur → broker → API factice →
dashboard, avec l'écoute en parallèle) :

| Cas | Comment | Résultat |
|---|---|---|
| salle vide et calme | scénario `demo`, début | vert |
| arrivée d'étudiants | scénario `demo`, phase 2 | compteur qui monte, orange |
| discussion | scénario `demo`, phase 4 | rouge, cause « bruit au-dessus du seuil » |
| claquement de porte isolé | pics de bruit aléatoires | ignoré grâce au filtre, l'état reste orange |
| salle pleine | scénario `demo`, phase 6 | rouge à 20/20, cause « salle pleine » |
| départ | scénario `demo`, phase 8 | orange puis vert |
| redémarrage de l'ESP32 | scénario `redemarrage` | compteur gardé à 10, événement « redémarrage » |
| messages invalides | scénario `invalide` | 8 messages rejetés, comptés dans `/stats`, état inchangé |
| état retenu | abonné qui se connecte après la publication | reçoit tout de suite le dernier état |
| backend arrêté | arrêt de l'API factice | bandeau « API injoignable », pas de plantage |

Le déroulé de la vidéo qui montre ces cas est dans [`docs/scenario_demo.md`](scenario_demo.md).

---

## 5. Analyse des données et apprentissage automatique

### 5.1 Les données

`analyse/generer_historique.py` simule **6 semaines** de fonctionnement (du lundi
26 octobre au dimanche 6 décembre 2026), avec une mesure par minute : **66 731 mesures**.
L'affluence suit un profil horaire (creux à midi, pic l'après-midi), dépend du jour
(salle fermée le dimanche, ouverte le matin seulement le samedi) et augmente au fil des
semaines à l'approche des examens. Le simulateur garde aussi la « vérité terrain »
(nombre réel de présents, discussion ou non), ce qui permet de mesurer les erreurs des
capteurs, impossible avec de vraies données.

Les scripts `analyse.py` et `prediction.py` lisent soit ce fichier, soit directement
l'API du backend (`--source http://localhost:8000`).

### 5.2 Analyse exploratoire

![Une journée type : occupation, bruit et température](../analyse/figures/01_journee_type.png)

![Occupation moyenne par jour et par heure](../analyse/figures/02_heatmap_occupation.png)

- L'heure de pointe est **15 h** (16 personnes en moyenne), l'heure creuse **19 h** ; le
  **mardi** est le jour le plus chargé, le samedi le moins chargé. Aux heures d'ouverture,
  la salle accueille **10,1 personnes** en moyenne.

![Bruit mesuré selon l'occupation](../analyse/figures/03_bruit_vs_occupation.png)

- Le bruit augmente avec l'occupation : environ **15 points par personne** (63 pour une
  salle vide). La corrélation de Spearman (0,85) est bien plus forte que celle de Pearson
  (0,54), car les discussions et les bruits impulsifs créent des valeurs extrêmes :
  **le bruit brut ne suffit pas à compter les personnes**, et il doit être filtré.

![Température selon l'occupation](../analyse/figures/04_temperature_vs_occupation.png)

- La température suit l'occupation (r = 0,89), avec environ **15 minutes de retard**
  (inertie de la salle). Elle reste dans la zone de confort 99 % du temps.

![Part du temps passée dans chaque état, selon l'heure](../analyse/figures/05_etats_par_heure.png)

- Aux heures d'ouverture, la salle est verte 1,9 % du temps, orange 92,1 % et rouge 6,0 %.
  Le rouge vient pour **36 %** d'une salle pleine et pour le reste du bruit ; il se
  concentre entre 14 h et 16 h. Pour un étudiant, le bon moment pour trouver une salle
  calme est le début de matinée ou la fin de journée.

![Évolution de l'occupation au fil des semaines](../analyse/figures/06_evolution_semaines.png)

- L'occupation moyenne passe de 8,3 personnes la première semaine à **12,0** la dernière,
  où la salle est pleine 3,4 % du temps : c'est cette tendance que le modèle de
  prédiction devra suivre.

### 5.3 Calibration du filtre et du seuil de bruit

Le contrat compare au seuil de 500 la moyenne des 3 dernières mesures. Avec le KY-038,
un seul bruit fort (porte, chaise) peut suffire à faire passer cette moyenne au-dessus du
seuil : la salle passerait au rouge sans raison. J'ai donc simulé 3 jours à une mesure
toutes les 3 s (comme l'ESP32), soit 36 heures de salle occupée, et compté pour chaque
filtre et chaque seuil :

- les **fausses alertes** : passages au rouge « bruit » alors que personne ne discute ;
- le **taux de détection** : part du temps de vraie discussion où la salle est rouge.

![Fausses alertes et détection selon le filtre et le seuil](../analyse/figures/07_calibration_bruit.png)

| Filtre (seuil 500) | Délai | Fausses alertes par heure | Discussions détectées |
|---|---|---|---|
| aucun | 3 s | 44,1 | 99,5 % |
| moyenne sur 3 (contrat) | 9 s | 9,1 | 99,9 % |
| moyenne sur 5 | 15 s | 2,5 | 99,8 % |
| médiane sur 3 | 9 s | 4,0 | 99,8 % |
| **médiane sur 5** | **15 s** | **0,75** | **99,5 %** |
| médiane sur 7 | 21 s | 0,14 | 99,3 % |

Avec le filtre du contrat, la salle passerait au rouge à tort **9 fois par heure**. La
médiane ignore un pic isolé (il faut 3 valeurs fortes sur 5), alors que la moyenne
l'étale sur plusieurs mesures. **La médiane sur 5 mesures divise les fausses alertes par
12** pour un délai de réaction de 15 s seulement et presque la même détection. Monter le
seuil serait une mauvaise idée : au-delà de 600, on rate des discussions (courbe de
droite).

**Proposition au groupe (P4) : médiane sur 5 mesures, seuil 500 inchangé.** Le code de la
partie C garde la moyenne sur 3 tant que ce n'est pas validé ; il suffit de changer deux
constantes dans `commun/contrat.py`.

### 5.4 Dérive du comptage

Deux personnes qui passent la porte presque ensemble ne sont comptées qu'une fois. J'ai
simulé 5 jours avec **2 % de passages manqués** :

![Compteur estimé et vraie occupation, avec et sans remise à zéro nocturne](../analyse/figures/08_derive_comptage.png)

Sans correction, l'erreur s'accumule : jusqu'à **4 personnes d'écart**, et le compteur
reste à 4 pendant la nuit, alors que la salle est vide (elle ne repasse jamais au vert).
Avec une **remise à zéro à 3 h** quand le PIR n'a vu aucun mouvement depuis 30 minutes,
les nuits reviennent à 0 et l'erreur maximale tombe à 3 (proposition P6). L'alerte
« aucun mouvement alors que le compteur est positif » du dashboard signale aussi ce cas
pendant la journée.

### 5.5 Prédiction de l'affluence

**Objectif** : prévoir, pour chaque créneau de 15 minutes du jour suivant, combien de
personnes seront dans la salle, pour conseiller les meilleurs moments aux étudiants.

**Données** : l'occupation moyenne par créneau de 15 min, aux heures d'ouverture.
Variables d'entrée :

| Variable | Signification |
|---|---|
| `heure` | heure du créneau (8,00 ; 8,25 ; ...) |
| `jour` | jour de la semaine |
| `veille` | occupation au même créneau la veille (0 si la salle était fermée) |
| `semaine_derniere` | occupation au même créneau une semaine avant |
| `moyenne_7j` | moyenne des 7 jours précédents à ce créneau |

**Découpage chronologique** : on ne mélange pas les jours au hasard, sinon le modèle
« verrait le futur ». La première semaine sert seulement d'historique pour les variables
de retard ; apprentissage du 2 au 28 novembre (1 040 créneaux) ; test sur la dernière
semaine, du 30 novembre au 5 décembre (260 créneaux jamais vus).

**Modèles comparés** : deux références simples, une régression linéaire régularisée
(Ridge), une forêt aléatoire et un gradient boosting.

![Comparaison des modèles sur la semaine de test](../analyse/figures/09_comparaison_modeles.png)

| Modèle | Erreur moyenne (personnes) | RMSE | R² | Niveau juste* | Salle pleine détectée |
|---|---|---|---|---|---|
| référence : même créneau la semaine précédente | 1,21 | 1,60 | 0,919 | 81,5 % | 55,6 % |
| référence : moyenne par jour et par heure | 1,97 | 2,40 | 0,817 | 70,4 % | 8,9 % |
| **régression linéaire (Ridge)** | **1,03** | **1,31** | **0,946** | **82,7 %** | **57,8 %** |
| forêt aléatoire | 1,05 | 1,36 | 0,941 | 79,2 % | 31,1 % |
| gradient boosting | 1,14 | 1,43 | 0,936 | 78,1 % | 37,8 % |

\* niveau prévu correct parmi calme (< 50 % de la capacité), chargée (50 à 90 %) et
pleine (≥ 90 %).

![Occupation réelle et prévue pendant la semaine de test](../analyse/figures/10_prevision_semaine_test.png)

La régression Ridge est la meilleure : **1,03 personne d'erreur en moyenne** et
R² = 0,946. Elle fait mieux que la référence « semaine précédente » de 15 %. Les modèles
à base d'arbres sont un peu moins bons, et surtout ils détectent mal les salles pleines :
un arbre ne peut pas prévoir une valeur plus haute que celles vues à l'apprentissage,
alors que la dernière semaine (examens) est la plus chargée. La régression linéaire, elle,
suit la tendance à travers les variables de retard.

![Importance des variables (forêt aléatoire)](../analyse/figures/11_importance_variables.png)

La variable la plus utile est de loin l'occupation au même créneau la semaine précédente :
l'emploi du temps des étudiants se répète d'une semaine à l'autre.

**Utilisation** : le modèle est enregistré (`modele_affluence.joblib`), et la prévision
du jour suivant est exportée vers `dashboard/data/prediction.js`, affichée dans le
panneau « Prévision d'affluence » du dashboard :

![Prévision pour le lundi 7 décembre 2026](../analyse/figures/12_prevision_prochain_jour.png)

> Créneaux les plus calmes : 8 h, 18 h, 19 h. Salle probablement pleine vers 15 h.

### 5.6 Limites

- Les données sont simulées : le modèle de la salle reprend des hypothèses raisonnables,
  mais seule une vraie salle dira si le bruit par personne ou l'inertie thermique sont
  justes. Les scripts acceptent `--source http://<backend>:8000` pour refaire toute
  l'analyse sur les données réelles de B, sans rien changer.
- Six semaines, c'est peu pour un modèle : il ne connaît ni les vacances ni les jours
  fériés. Il faudrait le réentraîner chaque semaine.
- Le seuil de 500 reste à vérifier avec un vrai KY-038, dont la réponse varie d'un module
  à l'autre et selon sa place dans la salle : la méthode de calibration (section 5.3) est
  prête pour cela.

---

## 6. Intégration avec les parties A et B

Le dashboard et les outils ne dépendent que du contrat : pour l'intégration, il suffit de
remplacer les éléments simulés par ceux des autres parties.

| Étape | Action | Vérification |
|---|---|---|
| 1 | fixer ensemble le préfixe du groupe et le broker (`commun/contrat.py`, `config.js`, programme de A, backend de B) | les trois parties utilisent les mêmes topics |
| 2 | A publie depuis Wokwi sur le broker public | `py outils/ecouter.py --broker test.mosquitto.org` : `✓` pour chaque mesure |
| 3 | B lance son backend sur ce broker, en parallèle de mon simulateur | l'écoute affiche `✓` pour chaque état publié par B |
| 4 | régler l'adresse de l'API de B dans le dashboard (⚙) | le dashboard passe « En direct » |
| 5 | jouer la checklist avec l'ESP32 de Wokwi | la LED de Wokwi et le dashboard ont la même couleur |

Si Wokwi ou le backend posent problème le jour de la démonstration, le simulateur ou
l'API factice peuvent prendre leur place sans rien changer d'autre.

---

## 7. Difficultés rencontrées

| Problème | Cause | Solution |
|---|---|---|
| le simulateur dépassait la capacité (28 personnes pour 20 places) | les allers-retours aléatoires (sortie puis retour) n'étaient pas appariés | chaque sortie temporaire programme le retour de la même personne, et l'occupation visée en tient compte |
| l'état clignotait entre orange et rouge pendant la démo | allers-retours aléatoires et bruit trop variable | démo sans allers-retours ; bruit des voix modélisé avec un écart-type en √n |
| le scénario `journee` restait vide | il utilisait la date du jour, un dimanche (salle fermée) | le scénario simule un mardi et commence à 8 h |
| un bandeau orange vide restait visible | `display: flex` dans le CSS annulait l'attribut `hidden` | règle `[hidden] { display: none !important; }` |
| capture « téléphone » coupée | le navigateur sans fenêtre impose une largeur minimale | page de 390 px affichée dans une iframe, puis recadrée |
| la prédiction utilisait une journée incomplète | le dernier jour de l'historique n'était pas terminé | les jours incomplets en fin d'historique sont retirés avant l'apprentissage |
| messages « déconnecté du broker » à la fin normale du simulateur | la déconnexion volontaire était traitée comme une panne | un indicateur distingue l'arrêt normal d'une vraie coupure |

---

## Conclusion

La partie C est complète et fonctionne sans matériel ni attente des autres parties : le
simulateur produit les mêmes messages que l'ESP32 pour tous les cas de la checklist, le
dashboard affiche l'état de la salle avec les couleurs des LED et reste lisible quand le
backend ne répond pas, et les outils (mini broker, écoute, API factice) permettent de
vérifier chaque élément de la chaîne. Les 24 tests automatiques passent.

L'analyse des données a eu un intérêt concret pour le groupe : elle montre que le filtre
de bruit prévu ferait passer la salle au rouge à tort 9 fois par heure, et qu'une médiane
sur 5 mesures règle le problème ; elle montre aussi que le compteur dérive sans remise à
zéro nocturne. Le modèle de prédiction prévoit l'affluence avec environ une personne
d'erreur et donne aux étudiants les meilleurs créneaux.

Ce projet m'a appris l'importance d'un contrat écrit tôt et vérifié par des outils quand
plusieurs personnes travaillent en parallèle, et à tester un système IoT sans matériel
grâce à la simulation. Pour aller plus loin : valider les propositions P1 à P9 avec A et
B, refaire la calibration et l'apprentissage sur les données réelles du backend,
réentraîner le modèle chaque semaine et étendre le dashboard à plusieurs salles.

---

## Annexe : arborescence et commandes

```
commun/contrat.py          contrat en code : validation, règles d'état, filtre du bruit
simulateur/                simulateur de capteurs (scénarios, vitesse, rejeu, mode interactif)
dashboard/                 dashboard web (index.html, app.js, style.css, config.js)
outils/                    mini broker, écoute du contrat, API factice, captures
analyse/                   historique simulé, analyse, prédiction, figures et résultats
tests/test_partie_c.py     24 tests automatiques
docs/                      contrat, déroulé de la vidéo, schémas, ce rapport
lancer_demo.ps1            lance toute la chaîne de démonstration
```

| Action | Commande |
|---|---|
| installer | `py -m pip install -r requirements.txt` |
| démo sans serveur | ouvrir `dashboard/index.html` |
| chaîne complète | `powershell -ExecutionPolicy Bypass -File lancer_demo.ps1` |
| un scénario | `py simulateur/simulateur.py --scenario pic_bruit --vitesse 2` |
| vérifier le contrat | `py outils/ecouter.py` |
| analyse et prédiction | `py analyse/generer_historique.py`, `py analyse/analyse.py`, `py analyse/prediction.py` |
| tests | `py -m unittest discover -s tests` |
| ce rapport | `py docs/generer_rapport.py` |
