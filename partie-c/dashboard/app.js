/* Dashboard de la salle d'étude intelligente (partie C).
 *
 * Deux sources de données, même affichage :
 *  - "api"  : interroge l'API du backend (GET /etat, /historique, /stats) toutes les 2 à 5 s ;
 *  - "demo" : rejoue un scénario simulé enregistré (mock/demo.js), sans aucun serveur.
 * Les formats suivent le contrat commun (docs/contrat.md, paragraphes 3.2, 3.3 et 3.5). Le code
 * accepte aussi quelques variantes de réponse, pour que le branchement avec la partie B soit simple.
 */
"use strict";

const COULEURS = { vert: "#1f9d55", orange: "#f08c00", rouge: "#d64545" };
const TITRES = { vert: "Libre et calme", orange: "Occupée mais calme", rouge: "Bruyante ou pleine" };
const ETATS = ["vert", "orange", "rouge"];

// ------------------------------------------------------------------ configuration
const defaut = window.CONFIG_DASHBOARD || {};
const params = new URLSearchParams(location.search);
let memo = {};
try { memo = JSON.parse(localStorage.getItem("dashboard-salle") || "{}"); } catch (e) { memo = {}; }

const cfg = {
  api: (params.get("api") || memo.api || defaut.api || "http://localhost:8000").replace(/\/+$/, ""),
  mode: params.get("mode") || memo.mode || (location.protocol === "file:" ? "demo" : "api"),
  rafraichissement: Number(params.get("rafraichissement") || memo.rafraichissement || defaut.rafraichissement || 3),
  limite: defaut.limiteHistorique || 100,
  capacite: defaut.capacite || 20,
  seuilBruit: Number(params.get("seuil") || defaut.seuilBruit || 500),
  nomSalle: params.get("salle") || defaut.nomSalle || "Salle d'étude",
  alerteImmobilite: defaut.alerteImmobilite || 300,
  delaiSilence: defaut.delaiSilence || 20,
};
cfg.rafraichissement = Math.min(10, Math.max(1, cfg.rafraichissement || 3));

// ------------------------------------------------------------------ utilitaires
const $ = (id) => document.getElementById(id);
const nombre = (x) => typeof x === "number" && Number.isFinite(x);
const fmt = (x, d = 0) => (nombre(x) ? x.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d }) : "–");
const heure = (ts) => new Date(ts).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const heureCourte = (ts) => new Date(ts).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
const echapper = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function duree(secondes) {
  const s = Math.max(0, Math.round(secondes));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min${s % 60 && m < 10 ? ` ${s % 60} s` : ""}`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`;
}

/** Règles du contrat (3.4), utilisées seulement si l'API ne donne pas l'état d'un point. */
/** Accepte aussi les libellés des LED de la partie A : "VERTE", "ORANGE", "ROUGE". */
function couleur(x) {
  const c = String(x == null ? "" : x).trim().toLowerCase();
  return c === "verte" ? "vert" : c;
}

function etatDe(compteur, bruitEleve, capacite) {
  if (bruitEleve || compteur >= capacite) return "rouge";
  return compteur === 0 ? "vert" : "orange";
}

// ------------------------------------------------------------------ normalisation
/** Accepte {etat:{...3.3}, derniere_mesure:{...}} (proposé au contrat) ou un objet à plat. */
function normaliserEtat(r) {
  if (!r || typeof r !== "object") return null;
  let etat, mesure;
  if (r.etat && typeof r.etat === "object") {
    etat = r.etat;
    mesure = r.derniere_mesure || r.mesure || r.mesures || r.derniere || null;
    if (Array.isArray(mesure)) mesure = mesure[mesure.length - 1] || null;
  } else if (typeof r.etat === "string") {
    etat = r;
    mesure = nombre(r.bruit) ? r : r.derniere_mesure || r.mesure || null;
  } else return null;
  etat = { ...etat, etat: couleur(etat.etat) };
  if (!ETATS.includes(etat.etat)) return null;
  return { etat, mesure, seuil: nombre(r.seuil_bruit) ? r.seuil_bruit : null };
}

/** Accepte une liste ou {mesures|historique|data: [...]} ; trie du plus ancien au plus récent. */
function normaliserHistorique(r, capacite, seuil) {
  const liste = Array.isArray(r) ? r : (r && (r.mesures || r.historique || r.data)) || [];
  const points = liste.filter((p) => p && p.ts && nombre(Date.parse(p.ts)))
    .map((p) => ({ ...p }))
    .sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts));
  const fenetre = [];
  for (const p of points) {
    if (!nombre(p.compteur)) p.compteur = Math.max(0, (p.entrees || 0) - (p.sorties || 0));
    fenetre.push(p.bruit);
    if (fenetre.length > 3) fenetre.shift();
    if (!nombre(p.bruit_filtre)) p.bruit_filtre = fenetre.reduce((a, b) => a + b, 0) / fenetre.length;
    if (p.etat != null) p.etat = couleur(p.etat);
    if (!ETATS.includes(p.etat)) p.etat = etatDe(p.compteur, p.bruit_filtre > seuil, capacite);
  }
  return points;
}

// ------------------------------------------------------------------ sources de données
class ErreurAPI extends Error {
  constructor(message, genre) { super(message); this.genre = genre; }
}

async function lireJSON(url) {
  const controle = new AbortController();
  const minuterie = setTimeout(() => controle.abort(), 4000);
  let reponse;
  try {
    reponse = await fetch(url, { signal: controle.signal, cache: "no-store" });
  } catch (e) {
    throw new ErreurAPI(`API injoignable (${url})`, "reseau");
  } finally {
    clearTimeout(minuterie);
  }
  if (reponse.status === 404) return null;              // pas encore de données
  if (!reponse.ok) throw new ErreurAPI(`Erreur HTTP ${reponse.status} sur ${url}`, "http");
  try { return await reponse.json(); } catch (e) { throw new ErreurAPI(`Réponse non JSON sur ${url}`, "format"); }
}

class SourceAPI {
  constructor(base) { this.base = base; this.nom = "api"; }
  async lire(limite) {
    const [etat, hist, stats] = await Promise.allSettled([
      lireJSON(`${this.base}/etat`),
      lireJSON(`${this.base}/historique?limite=${limite}`),
      lireJSON(`${this.base}/stats`),
    ]);
    if (etat.status === "rejected") throw etat.reason;
    return {
      etat: normaliserEtat(etat.value),
      historique: hist.status === "fulfilled" ? hist.value : [],
      stats: stats.status === "fulfilled" ? stats.value : null,
    };
  }
}

/** Maquette sur les fichiers JSON d'exemple (mock/*.json), servis en HTTP (?mode=fichiers). */
class SourceFichiers extends SourceAPI {
  constructor() { super("mock"); this.nom = "fichiers"; }
  async lire() {
    const [etat, hist, stats] = await Promise.all(["etat", "historique", "stats"].map((n) => lireJSON(`mock/${n}.json`)));
    return { etat: normaliserEtat(etat), historique: hist || [], stats };
  }
}

class SourceDemo {
  constructor(donnees) {
    this.d = donnees;
    this.nom = "demo";
    const n = donnees.mesures.length;
    this.i = Math.min(n - 1, Math.max(0, Number(params.get("etape") || 40)));
    this.pas = Math.max(1, Number(params.get("vitesse") || 1));
  }
  async lire(limite) {
    const points = this.d.mesures;
    const i = this.i;
    this.i = (this.i + this.pas) % points.length;
    // Décale les horodatages pour que le dernier point soit « maintenant ».
    const decalage = Date.now() - Date.parse(points[i].ts);
    const fenetre = points.slice(Math.max(0, i - limite + 1), i + 1)
      .map((p) => ({ ...p, ts: new Date(Date.parse(p.ts) + decalage).toISOString() }));
    const dernier = fenetre[fenetre.length - 1];
    return {
      etat: {
        etat: { ts: dernier.ts, compteur: dernier.compteur, capacite: this.d.capacite,
          bruit_eleve: !!dernier.bruit_eleve, etat: dernier.etat },
        mesure: dernier,
        seuil: this.d.seuil_bruit,
      },
      historique: fenetre,
      stats: null,
    };
  }
}

// ------------------------------------------------------------------ graphiques
const graphiques = {};
const grapheDispo = typeof window.Chart !== "undefined";

function creerGraphiques() {
  if (!grapheDispo) {
    for (const id of ["g-occupation", "g-bruit", "g-climat", "g-prevision"]) {
      $(id).parentElement.innerHTML = '<div class="sans-graphique">Graphiques indisponibles : Chart.js n\'a pas pu être chargé<br>(pas d\'Internet ? copiez chart.umd.min.js dans dashboard/vendor/)</div>';
    }
    return;
  }
  Chart.defaults.font.family = '"Segoe UI", system-ui, Roboto, Arial, sans-serif';
  Chart.defaults.color = "#687385";
  const base = (extra = {}) => ({
    animation: false, responsive: true, maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    plugins: { legend: { labels: { boxWidth: 12, usePointStyle: true } } },
    scales: { x: { ticks: { maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } } },
    ...extra,
  });
  graphiques.etats = [];
  graphiques.occupation = new Chart($("g-occupation"), {
    type: "line",
    data: { labels: [], datasets: [
      { label: "Présents", data: [], stepped: true, borderWidth: 3, pointRadius: 0, fill: { target: "origin" },
        backgroundColor: "rgba(51,102,204,.08)",
        segment: { borderColor: (c) => COULEURS[graphiques.etats[c.p1DataIndex]] || "#3366cc" } },
      { label: "Capacité", data: [], borderColor: COULEURS.rouge, borderDash: [6, 5], borderWidth: 1.5, pointRadius: 0 },
    ] },
    options: base({ scales: { x: { ticks: { maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } },
      y: { beginAtZero: true, suggestedMax: cfg.capacite + 2, ticks: { precision: 0 } } } }),
  });
  graphiques.bruit = new Chart($("g-bruit"), {
    type: "line",
    data: { labels: [], datasets: [
      { label: "Brut", data: [], borderColor: "#b4bccb", borderWidth: 1, pointRadius: 0 },
      { label: "Filtré (moyenne glissante)", data: [], borderColor: "#7048c8", borderWidth: 2.5, pointRadius: 0 },
      { label: "Seuil", data: [], borderColor: COULEURS.rouge, borderDash: [6, 5], borderWidth: 1.5, pointRadius: 0 },
    ] },
    options: base({ scales: { x: { ticks: { maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } },
      y: { beginAtZero: true } } }),
  });
  graphiques.climat = new Chart($("g-climat"), {
    type: "line",
    data: { labels: [], datasets: [
      { label: "Température (°C)", data: [], borderColor: "#e8590c", borderWidth: 2, pointRadius: 0, yAxisID: "t" },
      { label: "Humidité (%)", data: [], borderColor: "#1c7ed6", borderWidth: 2, pointRadius: 0, yAxisID: "h" },
    ] },
    options: base({ scales: {
      x: { ticks: { maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } },
      t: { position: "left", title: { display: true, text: "°C" }, suggestedMin: 19, suggestedMax: 25 },
      h: { position: "right", title: { display: true, text: "%" }, grid: { display: false }, suggestedMin: 35, suggestedMax: 60 },
    } }),
  });
}

function majGraphiques(points, capacite, seuil) {
  if (!grapheDispo) return;
  const labels = points.map((p) => heure(p.ts));
  graphiques.etats = points.map((p) => p.etat);
  const g1 = graphiques.occupation;
  g1.data.labels = labels;
  g1.data.datasets[0].data = points.map((p) => p.compteur);
  g1.data.datasets[1].data = points.map(() => capacite);
  g1.options.scales.y.suggestedMax = capacite + 2;
  g1.update("none");
  const g2 = graphiques.bruit;
  g2.data.labels = labels;
  g2.data.datasets[0].data = points.map((p) => p.bruit);
  g2.data.datasets[1].data = points.map((p) => Math.round(p.bruit_filtre));
  g2.data.datasets[2].data = points.map(() => seuil);
  g2.update("none");
  const g3 = graphiques.climat;
  g3.data.labels = labels;
  g3.data.datasets[0].data = points.map((p) => p.temp);
  g3.data.datasets[1].data = points.map((p) => p.hum);
  g3.update("none");
}

// ------------------------------------------------------------------ affichage
const memoire = { dernierTs: null, depuisReel: Date.now(), dernierMouvement: null };

function allumer(etat) {
  for (const e of ETATS) $(`led-${e}`).classList.toggle("allumee", e === etat);
  const ind = $("indicateur");
  ind.className = `indicateur ${etat || "attente"}`;
}

function rendre(donnees) {
  const capaciteAPI = donnees.etat && nombre(donnees.etat.etat.capacite) ? donnees.etat.etat.capacite : null;
  const capacite = capaciteAPI || cfg.capacite;
  const seuil = (donnees.etat && donnees.etat.seuil) || cfg.seuilBruit;
  const points = normaliserHistorique(donnees.historique, capacite, seuil);

  if (!donnees.etat) {
    allumer(null);
    $("indicateur-texte").textContent = "…";
    $("etat-titre").textContent = "En attente des premières mesures";
    $("etat-raison").textContent = "L'API répond, mais aucune mesure n'a encore été reçue.";
    $("etat-depuis").textContent = "Le simulateur ou l'ESP32 publie-t-il sur le bon topic ?";
    bandeau("info", "Aucune donnée pour l'instant : en attente des premières mesures.");
    majGraphiques(points, capacite, seuil);
    return;
  }

  const { etat: e } = donnees.etat;
  const m = donnees.etat.mesure || points[points.length - 1] || {};
  const pleine = e.compteur >= capacite;

  // --- carte d'état
  allumer(e.etat);
  $("indicateur-texte").textContent = { vert: "LIBRE", orange: "OCCUPÉE", rouge: pleine ? "PLEINE" : "BRUYANTE" }[e.etat];
  $("etat-titre").textContent = TITRES[e.etat];
  const raisons = [];
  if (pleine) raisons.push(`salle pleine (${e.compteur}/${capacite})`);
  if (e.bruit_eleve) raisons.push("bruit au-dessus du seuil");
  $("etat-raison").textContent = e.etat === "rouge"
    ? `Cause : ${raisons.join(" et ")}.`
    : e.etat === "orange"
      ? `${e.compteur} personne${e.compteur > 1 ? "s" : ""} présente${e.compteur > 1 ? "s" : ""}, ambiance calme : ${capacite - e.compteur} place${capacite - e.compteur > 1 ? "s" : ""} libre${capacite - e.compteur > 1 ? "s" : ""}.`
      : "Personne dans la salle et ambiance calme : idéal pour réviser.";
  $("etat-depuis").textContent = texteDepuis(points, e.etat);

  // --- indicateurs
  $("v-compteur").textContent = e.compteur;
  $("v-capacite").textContent = capacite;
  const taux = e.compteur / capacite;
  const jo = $("j-occupation");
  jo.style.width = `${Math.min(100, taux * 100)}%`;
  jo.style.background = taux >= 1 ? COULEURS.rouge : taux >= 0.75 ? COULEURS.orange : COULEURS.vert;
  $("d-occupation").textContent = pleine ? "Complet" : `${capacite - e.compteur} place${capacite - e.compteur > 1 ? "s" : ""} libre${capacite - e.compteur > 1 ? "s" : ""} · ${Math.round(taux * 100)} %`;

  const filtre = nombre(m.bruit_filtre) ? m.bruit_filtre : (points.length ? points[points.length - 1].bruit_filtre : m.bruit);
  $("v-bruit").textContent = fmt(m.bruit);
  const jb = $("j-bruit");
  jb.style.width = `${Math.min(100, (filtre / (2 * seuil)) * 100)}%`;
  jb.style.background = e.bruit_eleve ? COULEURS.rouge : filtre > 0.7 * seuil ? COULEURS.orange : COULEURS.vert;
  $("d-bruit").textContent = `${e.bruit_eleve ? "Bruyant" : "Calme"} · filtré ${fmt(filtre)} · seuil ${fmt(seuil)}`;

  $("v-temp").textContent = fmt(m.temp, 1);
  $("t-temp").textContent = tendance(points, "temp", 0.2);
  puce("c-temp", !nombre(m.temp) ? null : m.temp < 20 ? ["attention", "Un peu frais (< 20 °C)"]
    : m.temp > 25 ? ["mauvais", "Trop chaud (> 25 °C)"] : ["ok", "Confortable (20 à 25 °C)"]);
  $("v-hum").textContent = fmt(m.hum, 0);
  $("t-hum").textContent = tendance(points, "hum", 1);
  puce("c-hum", !nombre(m.hum) ? null : m.hum < 30 ? ["attention", "Air sec"]
    : m.hum > 60 ? ["attention", "Air humide"] : ["ok", "Confortable (30 à 60 %)"]);

  majPIR(m, points, e.compteur);
  majGraphiques(points, capacite, seuil);
  majEvenements(points, capacite, seuil);
  majStats(donnees.stats, points, capacite);
  surveillerSilence(e.ts);
}

function texteDepuis(points, etat) {
  if (points.length < 2) return "";
  const fin = Date.parse(points[points.length - 1].ts);
  let i = points.length - 1;
  while (i > 0 && points[i - 1].etat === etat) i--;
  const ecoule = (fin - Date.parse(points[i].ts)) / 1000;
  return i === 0 ? `Dans cet état depuis au moins ${duree(ecoule)}` : `Dans cet état depuis ${duree(ecoule)}`;
}

function tendance(points, champ, seuil) {
  if (points.length < 10) return "";
  const recents = points.slice(-5).map((p) => p[champ]);
  const anciens = points.slice(0, 5).map((p) => p[champ]);
  const ecart = recents.reduce((a, b) => a + b, 0) / 5 - anciens.reduce((a, b) => a + b, 0) / 5;
  return ecart > seuil ? "↗" : ecart < -seuil ? "↘" : "→";
}

function puce(id, valeur) {
  const el = $(id);
  if (!valeur) { el.textContent = ""; el.className = "puce"; return; }
  el.className = `puce ${valeur[0]}`;
  el.textContent = valeur[1];
}

function majPIR(m, points, compteur) {
  for (const p of points) if (p.pir === 1 && (!memoire.dernierMouvement || p.ts > memoire.dernierMouvement)) memoire.dernierMouvement = p.ts;
  $("v-pir").textContent = m.pir === 1 ? "🟢 Mouvement détecté" : "⚪ Aucun mouvement";
  const dernierTs = points.length ? points[points.length - 1].ts : m.ts;
  let detail = "Le PIR détecte un mouvement, pas une présence immobile.";
  let alerte = "";
  if (memoire.dernierMouvement && dernierTs) {
    const ecoule = (Date.parse(dernierTs) - Date.parse(memoire.dernierMouvement)) / 1000;
    detail = ecoule < 1 ? "Mouvement à l'instant" : `Dernier mouvement il y a ${duree(ecoule)}`;
    if (compteur > 0 && ecoule > cfg.alerteImmobilite) {
      alerte = `⚠ Aucun mouvement depuis ${duree(ecoule)} alors que le compteur vaut ${compteur} : comptage à vérifier.`;
    }
  }
  $("d-pir").textContent = detail;
  $("a-pir").hidden = !alerte;
  $("a-pir").textContent = alerte;
}

function majEvenements(points, capacite, seuil) {
  const liste = [];
  const ajouter = (ts, genre, texte, detail) => liste.push({ ts, genre, texte, detail });
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1], b = points[i];
    if (b.entrees < a.entrees || b.sorties < a.sorties) {
      ajouter(b.ts, "redemarrage", "Redémarrage de l'ESP32", `cumuls remis à zéro, compteur conservé (${b.compteur})`);
    } else {
      const de = b.entrees - a.entrees, ds = b.sorties - a.sorties;
      if (de > 0) ajouter(b.ts, "entree", de > 1 ? `${de} entrées` : "Entrée", `capteur A puis B · ${b.compteur}/${capacite} présents`);
      if (ds > 0) ajouter(b.ts, "sortie", ds > 1 ? `${ds} sorties` : "Sortie", `capteur B puis A · ${b.compteur}/${capacite} présents`);
    }
    if (b.etat !== a.etat) {
      const cause = b.etat === "rouge" ? (b.compteur >= capacite ? "salle pleine" : "bruit au-dessus du seuil")
        : b.etat === "orange" ? "occupée, calme" : "vide et calme";
      ajouter(b.ts, b.etat, `Passage au ${b.etat}`, cause);
    } else if (b.bruit > seuil && b.etat !== "rouge") {
      ajouter(b.ts, "bruit", "Pic de bruit isolé", `${b.bruit} brut, ${Math.round(b.bruit_filtre)} après filtrage : ignoré`);
    }
  }
  const derniers = liste.reverse().slice(0, 10);
  $("evenements").innerHTML = derniers.length
    ? derniers.map((ev) => `<tr><td>${heure(ev.ts)}</td><td><span class="pastille ${ev.genre}"></span>${echapper(ev.texte)}</td><td>${echapper(ev.detail)}</td></tr>`).join("")
    : '<tr><td colspan="3" class="discret">Aucun événement sur la période affichée</td></tr>';
}

function majStats(stats, points, capacite) {
  let s;
  if (stats && nombre(stats.nb_mesures) && stats.nb_mesures > 0) {
    s = {
      moyen: stats.compteur_moyen, pic: stats.pic_occupation && stats.pic_occupation.compteur,
      picTs: stats.pic_occupation && stats.pic_occupation.ts, bruit: stats.bruit_moyen,
      temp: stats.temp_moyenne, parts: stats.part_etats,
      periode: stats.depuis ? `depuis ${heureCourte(stats.depuis)} · ${stats.nb_mesures} mesures` : `${stats.nb_mesures} mesures`,
    };
  } else if (points.length) {
    const n = points.length;
    const pic = points.reduce((a, b) => (b.compteur > a.compteur ? b : a));
    const parts = { vert: 0, orange: 0, rouge: 0 };
    for (const p of points) parts[p.etat] += 1 / n;
    s = {
      moyen: points.reduce((a, p) => a + p.compteur, 0) / n, pic: pic.compteur, picTs: pic.ts,
      bruit: points.reduce((a, p) => a + p.bruit, 0) / n, temp: points.reduce((a, p) => a + p.temp, 0) / n,
      parts, periode: `sur les ${n} dernières mesures`,
    };
  } else {
    $("stats").innerHTML = '<p class="discret">Pas encore de statistiques</p>';
    return;
  }
  $("stats-periode").textContent = s.periode;
  $("stats").innerHTML = `
    <div><b>${fmt(s.moyen, 1)}</b><span>présents en moyenne (${fmt((s.moyen / capacite) * 100)} %)</span></div>
    <div><b>${fmt(s.pic)}</b><span>pic d'occupation${s.picTs ? ` à ${heureCourte(s.picTs)}` : ""}</span></div>
    <div><b>${fmt(s.bruit)}</b><span>bruit moyen (brut)</span></div>
    <div><b>${fmt(s.temp, 1)} °C</b><span>température moyenne</span></div>`;
  const parts = s.parts || {};
  $("repartition").innerHTML = ETATS.map((e) => `<div style="width:${(parts[e] || 0) * 100}%;background:${COULEURS[e]}" title="${e}"></div>`).join("");
  $("repartition-legende").innerHTML = "Part du temps : " + ETATS.map((e) => `<b style="color:${COULEURS[e]}">${e} ${fmt((parts[e] || 0) * 100)} %</b>`).join(" · ");
}

function surveillerSilence(ts) {
  if (source.nom !== "api") return;
  if (ts !== memoire.dernierTs) {
    memoire.dernierTs = ts;
    memoire.depuisReel = Date.now();
    bandeau(null);
    return;
  }
  const silence = (Date.now() - memoire.depuisReel) / 1000;
  if (silence > cfg.delaiSilence) {
    bandeau("attention", `Aucune nouvelle mesure depuis ${duree(silence)} : l'ESP32 (ou le simulateur) est-il arrêté ou déconnecté du broker ?`);
  }
}

function bandeau(genre, texte, action) {
  const el = $("bandeau");
  if (!genre) { el.hidden = true; return; }
  el.hidden = false;
  el.className = `bandeau ${genre}`;
  $("bandeau-texte").textContent = texte;
  const bouton = $("bandeau-action");
  bouton.hidden = !action;
  if (action) { bouton.textContent = action[0]; bouton.onclick = action[1]; }
}

function badge(genre, texte) {
  const el = $("badge");
  el.className = `badge ${genre}`;
  el.textContent = texte;
}

// ------------------------------------------------------------------ prévision (analyse / ML)
function afficherPrevision() {
  const p = window.PREDICTION;
  if (!p || !Array.isArray(p.heures) || !p.heures.length) return;
  $("carte-prevision").hidden = false;
  $("prevision-jour").textContent = p.jour_libelle || p.jour || "";
  $("prevision-conseil").textContent = p.conseil || "";
  $("prevision-modele").textContent = p.modele ? `Modèle : ${p.modele}${nombre(p.mae) ? ` · erreur moyenne ± ${fmt(p.mae, 1)} personne` : ""}` : "";
  if (!grapheDispo) return;
  const couleur = (h) => (h.taux >= 0.9 ? COULEURS.rouge : h.taux >= 0.5 ? COULEURS.orange : COULEURS.vert);
  new Chart($("g-prevision"), {
    type: "bar",
    data: {
      labels: p.heures.map((h) => `${h.heure}h`),
      datasets: [{ label: "Présents prévus", data: p.heures.map((h) => h.compteur), backgroundColor: p.heures.map(couleur), borderRadius: 4 }],
    },
    options: {
      animation: false, responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${fmt(c.parsed.y, 1)} présents prévus` } } },
      scales: { x: { grid: { display: false } }, y: { beginAtZero: true, suggestedMax: p.capacite || cfg.capacite, ticks: { precision: 0 } } },
    },
  });
}

// ------------------------------------------------------------------ réglages
function ouvrirReglages() {
  $("r-mode").value = cfg.mode;
  $("r-api").value = cfg.api;
  $("r-rafraichissement").value = String(cfg.rafraichissement);
  $("reglages").showModal();
}

function brancherReglages() {
  $("btn-reglages").addEventListener("click", ouvrirReglages);
  $("r-defaut").addEventListener("click", () => {
    $("r-mode").value = location.protocol === "file:" ? "demo" : "api";
    $("r-api").value = defaut.api || "http://localhost:8000";
    $("r-rafraichissement").value = String(defaut.rafraichissement || 3);
  });
  $("reglages").addEventListener("close", () => {
    if ($("reglages").returnValue !== "ok") return;
    const valeurs = { mode: $("r-mode").value, api: $("r-api").value.trim() || defaut.api, rafraichissement: Number($("r-rafraichissement").value) };
    try { localStorage.setItem("dashboard-salle", JSON.stringify(valeurs)); } catch (e) { /* stockage refusé */ }
    location.href = location.pathname;          // recharge sans les paramètres d'URL
  });
}

function passerEnDemo() {
  const url = new URL(location.href);
  url.searchParams.set("mode", "demo");
  location.href = url.toString();
}

// ------------------------------------------------------------------ boucle principale
let source;

async function boucle() {
  try {
    const donnees = await source.lire(cfg.limite);
    $("contenu").classList.remove("perime");
    if (source.nom === "api") badge("direct", "En direct");
    $("maj").textContent = `Mis à jour à ${new Date().toLocaleTimeString("fr-FR")}`;
    rendre(donnees);
  } catch (e) {
    console.warn(e);
    badge("erreur", "Hors ligne");
    $("contenu").classList.add("perime");
    const aide = e.genre === "reseau"
      ? "backend arrêté, mauvaise adresse, ou CORS non activé côté backend."
      : "réponse inattendue du backend (voir la console du navigateur).";
    bandeau("erreur", `${e.message} : ${aide} Nouvelle tentative dans ${cfg.rafraichissement} s.`,
      ["Voir la démo", passerEnDemo]);
  } finally {
    setTimeout(boucle, cfg.rafraichissement * 1000);
  }
}

function demarrer() {
  brancherReglages();
  creerGraphiques();
  afficherPrevision();
  if (cfg.mode === "demo") {
    if (!window.DONNEES_DEMO) {
      bandeau("erreur", "Données de démonstration introuvables (mock/demo.js) : lancez outils/generer_mock_dashboard.py.");
      return;
    }
    source = new SourceDemo(window.DONNEES_DEMO);
    badge("demo", "Démo · données simulées");
    $("pied-source").textContent = `données : scénario « ${window.DONNEES_DEMO.scenario} » du simulateur (rejoué en boucle)`;
  } else if (cfg.mode === "fichiers") {
    source = new SourceFichiers();
    badge("demo", "Maquette · fichiers JSON");
    $("pied-source").textContent = "données : fichiers d'exemple mock/etat.json, historique.json, stats.json";
  } else {
    source = new SourceAPI(cfg.api);
    badge("", "Connexion…");
    $("pied-source").textContent = `données : API ${cfg.api}`;
  }
  $("sous-titre").textContent = `${cfg.nomSalle} · mise à jour toutes les ${cfg.rafraichissement} s`;
  boucle();
}

demarrer();
