#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>
#include <ArduinoJson.h>
#include <time.h>

// ============ CONFIGURATION WIFI ==========
const char* WIFI_SSID     = "Wokwi-GUEST";
const char* WIFI_PASSWORD = "";

// ============ CONFIGURATION MQTT ==========
const char* MQTT_BROKER   = "broker.hivemq.com";
const int   MQTT_PORT     = 1883;
const char* PREFIXE       = "xk92";
const char* TOPIC_MESURES = "xk92/salle/mesures";
const char* TOPIC_LED     = "xk92/salle/led";

// ============ BROCHES ============
#define TRIG_A   5
#define ECHO_A   18
#define TRIG_B   19
#define ECHO_B   21
#define PIR_PIN  22
#define SON_PIN  34
#define DHT_PIN  23
#define DHT_TYPE DHT22
#define LED_ROUGE   25
#define LED_ORANGE  26
#define LED_VERTE   27

// ============ CONSTANTES ============
const float DISTANCE_SEUIL  = 50.0;
const long  DELAI_MAX_AB     = 2000;
const long  INTERVALLE_PUB   = 3000;
const long  INTERVALLE_DHT   = 2000;

// ============ ÉTATS DE LA PORTE ============
enum EtatPorte { LIBRE, A_PUIS, B_PUIS, TERMINE };
volatile EtatPorte etat = LIBRE;
unsigned long horodatageA = 0;
unsigned long horodatageB = 0;
volatile int entrees = 0;
volatile int sorties = 0;

// ============ OBJETS ============
WiFiClient net;
PubSubClient client(net);
DHT dht(DHT_PIN, DHT_TYPE);
unsigned long dernierePub = 0;
unsigned long derniereDHT = 0;
float temperature = 0.0, humidite = 0.0;

// ============ LECTURE DISTANCE ============
float mesurerDistance(int trigPin, int echoPin) {
  digitalWrite(trigPin, LOW);
  delayMicroseconds(2);
  digitalWrite(trigPin, HIGH);
  delayMicroseconds(10);
  digitalWrite(trigPin, LOW);
  long duree = pulseIn(echoPin, HIGH, 30000);
  if (duree == 0) return 999.0;
  return duree * 0.0343 / 2.0;
}

bool capteurAActif() { return mesurerDistance(TRIG_A, ECHO_A) < DISTANCE_SEUIL; }
bool capteurBActif() { return mesurerDistance(TRIG_B, ECHO_B) < DISTANCE_SEUIL; }

// ============ MACHINE À ÉTATS — COMPTAGE ============
void mettreAJourComptage() {
  bool a = capteurAActif();
  bool b = capteurBActif();

  switch (etat) {
    case LIBRE:
      if (a) { etat = A_PUIS; horodatageA = millis(); }
      else if (b) { etat = B_PUIS; horodatageB = millis(); }
      break;

    case A_PUIS:
      if (b) { etat = TERMINE; horodatageB = millis(); entrees++; }
      else if (millis() - horodatageA > DELAI_MAX_AB) etat = LIBRE;
      break;

    case B_PUIS:
      if (a) { etat = TERMINE; horodatageA = millis(); sorties++; }
      else if (millis() - horodatageB > DELAI_MAX_AB) etat = LIBRE;
      break;

    case TERMINE:
      if (!a && !b) etat = LIBRE;
      break;
  }
}

// ============ BRUIT (potentiomètre) ============
int mesurerBruit() {
  return analogRead(SON_PIN);
}

// ============ DHT22 ============
void lireDHTSiNecessaire() {
  if (millis() - derniereDHT < INTERVALLE_DHT) return;
  derniereDHT = millis();
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (!isnan(t)) temperature = t;
  if (!isnan(h)) humidite = h;
}

// ============ HORODATAGE ISO 8601 ============
String getISOTime() {
  time_t now = time(nullptr);
  struct tm* t = localtime(&now);
  char buf[30];
  strftime(buf, sizeof(buf), "%Y-%m-%dT%H:%M:%S", t);
  return String(buf);
}

// ============ CONSTRUCTION DU JSON ============
String construireJSON() {
  StaticJsonDocument<256> doc;
  doc["ts"]      = getISOTime();
  doc["entrees"] = entrees;
  doc["sorties"] = sorties;
  doc["pir"]     = digitalRead(PIR_PIN);
  doc["bruit"]   = mesurerBruit();
  doc["temp"]    = temperature;
  doc["hum"]     = humidite;
  String sortie;
  serializeJson(doc, sortie);
  return sortie;
}

// ============ PUBLICATION MQTT ============
void publierMesures() {
  if (millis() - dernierePub < INTERVALLE_PUB) return;
  dernierePub = millis();
  String payload = construireJSON();
  client.publish(TOPIC_MESURES, payload.c_str());
  Serial.println("MQTT publié : " + payload);
}

// ============ CALLBACK — COMMANDE LED ============
void callbackMQTT(char* topic, byte* payload, unsigned int len) {
  String msg;
  for (unsigned int i = 0; i < len; i++) msg += (char)payload[i];
  Serial.println("Reçu sur " + String(topic) + " : " + msg);

  if (msg == "ROUGE") {
    digitalWrite(LED_ROUGE, HIGH);
    digitalWrite(LED_ORANGE, LOW);
    digitalWrite(LED_VERTE, LOW);
  } else if (msg == "ORANGE") {
    digitalWrite(LED_ROUGE, LOW);
    digitalWrite(LED_ORANGE, HIGH);
    digitalWrite(LED_VERTE, LOW);
  } else if (msg == "VERTE") {
    digitalWrite(LED_ROUGE, LOW);
    digitalWrite(LED_ORANGE, LOW);
    digitalWrite(LED_VERTE, HIGH);
  }
}

// ============ CONNEXIONS ============
void connecterWiFi() {
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Connexion WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(200);
    Serial.print(".");
  }
  Serial.println("\nWiFi OK — IP : " + WiFi.localIP().toString());
}

void connecterMQTT() {
  while (!client.connected()) {
    Serial.print("Connexion MQTT...");
    String clientId = "esp32A-" + String(random(1000, 9999));
    if (client.connect(clientId.c_str())) {
      Serial.println(" OK");
      client.subscribe(TOPIC_LED);
    } else {
      Serial.print(" échec rc=");
      Serial.print(client.state());
      delay(2000);
    }
  }
}

// ============ SETUP ============
void setup() {
  Serial.begin(115200);
  dht.begin();

  pinMode(TRIG_A, OUTPUT); pinMode(ECHO_A, INPUT);
  pinMode(TRIG_B, OUTPUT); pinMode(ECHO_B, INPUT);
  pinMode(PIR_PIN, INPUT);
  pinMode(SON_PIN, INPUT);
  pinMode(LED_ROUGE, OUTPUT);
  pinMode(LED_ORANGE, OUTPUT);
  pinMode(LED_VERTE, OUTPUT);

  connecterWiFi();

  configTzTime("CET-1CEST,M3.5.0,M10.5.0/3", "pool.ntp.org");

  client.setServer(MQTT_BROKER, MQTT_PORT);
  client.setCallback(callbackMQTT);
  client.setBufferSize(512);

  digitalWrite(LED_VERTE, HIGH);
}

// ============ LOOP ============
void loop() {
  if (!client.connected()) connecterMQTT();
  client.loop();

  mettreAJourComptage();
  lireDHTSiNecessaire();
  publierMesures();

  delay(50);
}
