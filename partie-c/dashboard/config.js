// Paramètres du dashboard (partie C).
// Ordre de priorité : paramètres de l'URL  >  panneau ⚙ Réglages (mémorisé)  >  ce fichier.
//   index.html?api=http://192.168.1.20:8000      adresse de l'API du backend (partie B)
//   index.html?mode=demo                          données simulées, sans backend
//   index.html?mode=api&rafraichissement=2        API réelle, mise à jour toutes les 2 s
window.CONFIG_DASHBOARD = {
  api: "http://localhost:8000", // adresse de l'API FastAPI du backend (partie B)
  rafraichissement: 3,          // secondes entre deux mises à jour (contrat : 2 à 5 s)
  limiteHistorique: 100,        // nombre de mesures demandées à GET /historique
  capacite: 20,                 // utilisée seulement si l'API ne la donne pas
  seuilBruit: 500,              // seuil tracé sur le graphique du bruit (si l'API ne le donne pas)
  nomSalle: "Salle d'étude B12",
  alerteImmobilite: 300,        // s sans mouvement PIR, salle occupée, avant d'alerter
  delaiSilence: 20,             // s sans nouvelle mesure avant d'alerter (ESP32 arrêté ?)
};
