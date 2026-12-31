"""Vérifie des agences avec Serper /places, en alternant entre plusieurs clés."""
import csv, json, os, sys, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

URL = os.getenv("SERPER_URL", "https://google.serper.dev/places")
ENTREE, SORTIE = "a_verifier.csv", "resultats.csv"
CHAMPS = ["siren", "nom", "code_postal", "ville", "rang", "titre", "categorie",
          "adresse", "telephone", "site", "note", "nb_avis", "cid"]
MAX = int(os.getenv("MAX_REQUETES") or 20)
DUREE_MAX = 5 * 3600  # arrêt propre avant la limite de 6 h de GitHub
PARALLELE = 5  # recherches simultanées ; baissez à 2 ou 3 si "Erreur 429"

# Un seul secret : clés séparées par des virgules, espaces ou retours à la ligne
brut = os.getenv("SERPER_KEYS", "").replace(",", " ").replace(";", " ").split()
cles = list(enumerate(dict.fromkeys(brut), 1))
if not cles:
    sys.exit("Aucune clé : ajoutez le secret SERPER_KEYS.")

tour = 0
verrou = threading.Lock()  # protège la liste des clés

def chercher(q):
    """Renvoie la liste des lieux, ou None si la requête a échoué."""
    global tour
    echecs = 0
    while echecs < 8:
        with verrou:
            if not cles:
                return None
            num, cle = cles[tour % len(cles)]
            tour += 1
        req = urllib.request.Request(
            URL, data=json.dumps({"q": q, "gl": "fr", "hl": "fr"}).encode(),
            headers={"X-API-KEY": cle, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r).get("places", [])
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:200]
            if e.code in (401, 402, 403) or "credit" in msg.lower():
                with verrou:
                    if (num, cle) in cles:
                        print(f"Clé {num} retirée ({e.code}) : {msg}")
                        cles.remove((num, cle))
                continue
            print(f"Erreur {e.code} (clé {num}) : {msg}")
            if e.code == 400:
                return None
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
            print(f"Erreur réseau : {e}")
        echecs += 1
        time.sleep(min(2 ** echecs, 30))
    return None

faits = set()
if os.path.exists(SORTIE):
    with open(SORTIE, encoding="utf-8") as f:
        faits = {l["siren"] for l in csv.DictReader(f)}

with open(ENTREE, encoding="utf-8") as f:
    reste = [l for l in csv.DictReader(f) if l["siren"] not in faits]
print(f"{len(faits)} déjà faites, {len(reste)} restantes, {len(cles)} clés")

nouveau = not os.path.exists(SORTIE)
debut, n, erreurs = time.time(), 0, 0
with open(SORTIE, "a", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, CHAMPS)
    if nouveau:
        w.writeheader()
    with ThreadPoolExecutor(PARALLELE) as pool:
        i = 0
        while i < len(reste) and n < MAX and cles and erreurs < 20 and time.time() - debut < DUREE_MAX:
            lot = reste[i:i + min(50, MAX - n)]
            i += len(lot)
            n += len(lot)
            requetes = [f'{a["nom"]} {a["code_postal"]} {a["ville"]}' for a in lot]
            for a, lieux in zip(lot, pool.map(chercher, requetes)):
                if lieux is None:  # non enregistrée : sera retentée au prochain lancement
                    erreurs += 1
                    continue
                erreurs = 0
                base = {k: a[k] for k in ("siren", "nom", "code_postal", "ville")}
                for rang, p in enumerate(lieux[:3], 1):
                    site = p.get("website") or ""
                    if "google.com/goto" in site:  # lien inutilisable
                        site = ""
                    w.writerow({**base, "rang": rang, "titre": p.get("title"),
                                "categorie": p.get("category") or p.get("type"),
                                "adresse": p.get("address"), "telephone": p.get("phoneNumber"),
                                "site": site, "note": p.get("rating"),
                                "nb_avis": p.get("ratingCount"), "cid": p.get("cid")})
                if not lieux:
                    w.writerow({**base, "rang": 0})
            f.flush()
            print(f"{n} traitées")
print(f"{n} agences traitées, {len(cles)} clés encore actives")
