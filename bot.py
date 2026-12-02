#!/usr/bin/env python3
"""Bot bozze, versione 2.

Ogni giorno: sceglie i locali migliori da locali.csv, controlla su Google Maps se hanno
già un sito, prepara la bozza (stesso motore dei siti premium), scrive i messaggi in
DA_INVIARE.md e te li manda su Telegram. Il bot NON invia nulla ai locali: li mandi tu.
"""

import csv
import hashlib
import json
import math
import os
import re
import unicodedata
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from urllib.parse import quote

import premium

RADICE = Path(__file__).resolve().parent
PER_GIORNO = int(os.environ.get("PER_GIORNO", "3"))
MAX_CONTROLLI = int(os.environ.get("MAX_CONTROLLI", "6"))  # locali controllati al giorno
CREDITI_TOTALI = 2500
COLONNE_VECCHIE = ["name", "amenity", "shop", "craft", "phone", "contact:phone", "email",
                   "addr:street", "addr:housenumber"]
NOMI_GENERICI = {"pizza", "pizzeria", "kebab", "bar", "pub", "edicola", "tavola calda",
                 "poster", "uomo - donna", "sun"}
CATENE = ("eurospin", "conad", "pam ", "todis", "unieuro", "tagliatella", "coop", "lidl",
          "despar", "brums")
NEGOZI = {"clothes", "bakery", "butcher", "florist", "books", "gift", "greengrocer", "hardware",
          "doityourself", "shoes", "jewelry", "optician", "stationery", "pet", "furniture",
          "car_repair", "radiotechnics"}
ELENCHI = ("facebook.", "instagram.", "tiktok.", "youtube.", "linkedin.", "twitter.", "x.com",
           "pinterest.", "tripadvisor.", "google.", "thefork.", "paginegialle.", "virgilio.",
           "sluurpy.", "restaurantguru.", "yelp.", "foursquare.", "mapquest.", "wanderlog.",
           "fresha.", "canva.", "wikipedia.", "booking.", "justeat.", "glovoapp.", "deliveroo.",
           "ubereats.", "mapstr.", "cylex.", "misterimprese.", "infobel.", "europages.",
           "italia.it", "umbria24.", "lanazione.", "ansa.", "comune.perugia.", "airbnb.")
PAROLE_COMUNI = {"pizzeria", "pizza", "pizz", "piz", "bar", "pub", "ristorante", "rist", "osteria",
                 "trattoria", "caffe", "del", "della", "dei", "delle", "dello", "dal", "dalla",
                 "perugia", "centro", "studio", "salone", "acconciature", "parrucchieri",
                 "parrucchiere", "hair", "snc", "srl", "the", "and", "uomo", "donna"}
# Quanto vale (a parità di altro) ogni tipo di locale: i modelli più curati valgono di più.
PESO_CAT = {"pizzeria": 3, "pub": 3, "parrucchiere": 3, "ristorante": 3, "bar": 3, "negozio": 1}

# Contenuti di esempio per ogni tipo di locale (colori, slogan, servizi).
PRESET = {
    "pizzeria": ("#b5321f", "#f2c14e", "Pizza fatta con cura, ogni giorno",
                 "Impasto lievitato, ingredienti scelti e tanta passione: vieni a trovarci o ordina da asporto.",
                 [("Pizze classiche", "Le ricette di sempre, cotte al momento."), ("Pizze speciali", "Gusti della casa e proposte stagionali."),
                  ("Asporto", "Chiami, passi e la trovi pronta."), ("Bevande", "Birre, bibite e acqua.")]),
    "pub": ("#2f4a3f", "#e8a93a", "Birre, buon cibo e serate in compagnia",
            "Vieni a cena con gli amici o passa per una birra. Per prenotare il tavolo basta una chiamata.",
            [("Birre alla spina", "Una selezione sempre fresca."), ("Cucina", "Panini, piatti e taglieri."),
             ("Serate ed eventi", "Musica, partite e serate a tema."), ("Prenotazioni", "Il tuo tavolo con una telefonata.")]),
    "parrucchiere": ("#4f6f63", "#e9b8a6", "Capelli curati, senza fretta",
                     "Taglio, colore e piega con attenzione per ogni cliente. Prenota con una chiamata.",
                     [("Taglio", "Su misura per te."), ("Colore", "Tinte, meches e colpi di sole."),
                      ("Piega", "Per ogni occasione."), ("Trattamenti", "Per capelli sani e luminosi.")]),
    "ristorante": ("#7a2e1d", "#d9a441", "Cucina genuina, tavoli pieni di sapori",
                   "Piatti preparati al momento e un tavolo che ti aspetta. Prenota con una chiamata.",
                   [("Antipasti", "Assaggi della casa."), ("Primi piatti", "Pasta e piatti caldi del giorno."),
                    ("Secondi piatti", "Carne, pesce o verdure."), ("Dolci", "Fatti in casa.")]),
    "bar": ("#5b3a29", "#e0a96d", "Il tuo caffè, ogni giorno",
            "Colazione, pausa pranzo o aperitivo: passa a trovarci, ti aspettiamo.",
            [("Colazioni", "Cornetti e caffè appena fatto."), ("Pausa pranzo", "Panini e piatti veloci."),
             ("Aperitivi", "Drink e stuzzichini."), ("Dolci", "Torte e dolci del giorno.")]),
    "negozio": ("#1f3a5f", "#f0b030", "Il tuo negozio di fiducia",
                "Qualità, cortesia e consigli giusti. Passa a trovarci o chiamaci.",
                [("Prodotti", "Tutto quello che cerchi."), ("Novità", "Gli arrivi del momento."),
                 ("Offerte", "Promozioni da non perdere."), ("Su ordinazione", "Cerchiamo noi quello che ti serve.")]),
}
ESTRAZIONE = {"crediti": 0, "attiva": True}


# ---------- lettura e scelta ----------
def leggi_locali():
    with open(RADICE / "locali.csv", encoding="utf-8-sig", newline="") as f:
        righe = list(csv.reader(f, delimiter=";"))
    if not righe:
        return []
    if righe[0] and righe[0][0].strip().lower() == "name":
        colonne, dati = [c.strip() for c in righe[0]], righe[1:]
    else:
        colonne, dati = COLONNE_VECCHIE, righe
    return [{c: (r[i].strip() if i < len(r) else "") for i, c in enumerate(colonne)}
            for r in dati if any(x.strip() for x in r)]


def categoria(r):
    nome = r.get("name", "").lower()
    if any(c in nome for c in CATENE):
        return None
    negozio, locale = r.get("shop", ""), r.get("amenity", "")
    if negozio == "hairdresser":
        return "parrucchiere"
    if locale == "pub":
        return "pub"
    if re.search(r"\bpiz", nome):
        return "pizzeria"
    if locale == "restaurant":
        return "ristorante"
    if locale in ("bar", "cafe"):
        return "bar"
    return "negozio" if negozio in NEGOZI else None


def normalizza(testo):
    return unicodedata.normalize("NFKD", testo).encode("ascii", "ignore").decode().lower()


def slug_base(nome):
    return re.sub(r"[^a-z0-9]+", "-", normalizza(nome)).strip("-")[:40].strip("-") or "locale"


def chiave(r):
    grezzo = r.get("name", "") + r.get("addr:street", "") + r.get("addr:housenumber", "")
    return slug_base(r.get("name", "")) + "-" + hashlib.md5(grezzo.encode()).hexdigest()[:4]


def telefono(r):
    return r.get("phone") or r.get("contact:phone") or ""


def punteggio_osm(r, cat):
    """Più alto = più facile da contattare e più adatto alla proposta."""
    p = PESO_CAT[cat]
    cifre = re.sub(r"\D", "", telefono(r))
    cifre = cifre[2:] if cifre.startswith("39") else cifre
    if cifre:
        p += 3 if cifre.startswith("3") else 2   # cellulare (WhatsApp) meglio del fisso
    if r.get("contact:facebook") or r.get("contact:instagram"):
        p += 1
    if r.get("addr:street"):
        p += 1
    return p


def scegli(locali, stato):
    visti, candidati = set(), []
    for r in locali:
        nome = r.get("name", "").strip()
        cat = categoria(r)
        if len(nome) < 4 or nome.lower() in NOMI_GENERICI or not cat:
            continue
        k, base = chiave(r), slug_base(nome)
        if k in stato["fatti"] or base in stato["saltati"] or base in visti:
            continue
        visti.add(base)
        candidati.append((punteggio_osm(r, cat), r, cat, k))
    candidati.sort(key=lambda c: -c[0])
    return candidati


# ---------- controllo del sito (Google Maps + ricerca) ----------
def parole_nome(nome):
    return [p for p in re.findall(r"[a-z0-9]+", normalizza(nome)) if len(p) >= 3 and p not in PAROLE_COMUNI]


def dominio(link):
    d = urllib.parse.urlparse(link).netloc.lower()
    return d[4:] if d.startswith("www.") else d


def serper(percorso, corpo, costo):
    chiave_api = os.environ.get("SERPER_API_KEY", "")
    if not chiave_api or not ESTRAZIONE["attiva"]:
        return None
    richiesta = urllib.request.Request(
        "https://google.serper.dev/" + percorso, data=json.dumps(corpo).encode(),
        headers={"X-API-KEY": chiave_api, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(richiesta, timeout=20) as risposta:
            ESTRAZIONE["crediti"] += costo
            return json.loads(risposta.read().decode())
    except Exception as errore:
        print("Ricerca non riuscita:", type(errore).__name__, getattr(errore, "code", ""))
        ESTRAZIONE["attiva"] = False
        return None


def e_sito_vero(link):
    d = dominio(link)
    return bool(d) and not any(e in d for e in ELENCHI)


def controlla(r):
    """None = non eseguito. Altrimenti dict con stato ha_sito / nessuno / errore."""
    if not os.environ.get("SERPER_API_KEY"):
        return None
    nome, parole = r["name"], parole_nome(r["name"])
    base = {"social": [], "voto": None, "recensioni": None, "fonte": ""}
    # 1) Scheda di Google Maps: ha il campo "sito web" e anche voto e recensioni.
    mappe = serper("places", {"q": nome + " Perugia", "gl": "it", "hl": "it"}, 3)
    if mappe is None:
        return dict(base, stato="errore")
    for luogo in mappe.get("places", []):
        compatto = re.sub(r"[^a-z0-9]", "", normalizza(luogo.get("title", "")))
        if parole and not any(p in compatto for p in parole):
            continue
        base.update(voto=luogo.get("rating"), recensioni=luogo.get("ratingCount"), fonte="Google Maps")
        sito = luogo.get("website") or ""
        if sito and e_sito_vero(sito):
            return dict(base, stato="ha_sito", url=sito)
        if sito:
            base["social"].append(sito)
        return dict(base, stato="nessuno")
    # 2) Se Maps non lo trova: ricerca web normale.
    web = serper("search", {"q": nome + " Perugia", "gl": "it", "hl": "it", "num": 10}, 1)
    if web is None:
        return dict(base, stato="errore")
    base["fonte"] = "ricerca Google"
    for voce in web.get("organic", []):
        link, d = voce.get("link", ""), dominio(voce.get("link", ""))
        if "facebook." in d or "instagram." in d:
            if len(base["social"]) < 2:
                base["social"].append(link)
        elif e_sito_vero(link) and parole and any(p in re.sub(r"[^a-z0-9]", "", d) for p in parole):
            return dict(base, stato="ha_sito", url=link)
    return dict(base, stato="nessuno")


def punteggio_finale(pre, ctrl):
    p = pre
    if ctrl and ctrl.get("recensioni"):
        p += min(3, ctrl["recensioni"] / 300)   # attività affermata = cliente migliore
    if ctrl and (ctrl.get("voto") or 0) >= 4.0:
        p += 1
    if ctrl and ctrl.get("social"):
        p += 1
    return p


# ---------- sito e messaggi ----------
def tel_vis(r):
    return telefono(r) or ""


def crea_sito(r, cat, k, ctrl):
    brand, accent, slogan, descrizione, servizi = PRESET[cat]
    via = (r.get("addr:street", "") + " " + r.get("addr:housenumber", "")).strip()
    cfg = {
        "nome": r["name"], "slogan": slogan, "descrizione": descrizione,
        "colore_principale": brand, "colore_secondario": accent,
        "telefono": tel_vis(r), "indirizzo": via or "indirizzo da confermare",
        "citta": "Perugia (PG)", "ragione_sociale": "[da completare]", "piva": "[da completare]",
        "servizi": [{"titolo": t, "testo": x} for t, x in servizi], "orari": [],
        "social": {"facebook": next((s for s in (ctrl or {}).get("social", []) if "facebook." in s), ""),
                   "instagram": next((s for s in (ctrl or {}).get("social", []) if "instagram." in s), "")},
    }
    if ctrl and ctrl.get("voto") and ctrl.get("recensioni"):
        cfg["valutazione"] = {"voto": ctrl["voto"], "recensioni": ctrl["recensioni"]}
    premium.costruisci(cfg, RADICE, RADICE / "docs" / k, bozza=True)


def prepara_docs():
    docs = RADICE / "docs"
    docs.mkdir(exist_ok=True)
    (docs / ".nojekyll").write_text("", encoding="utf-8")
    if not (docs / "index.html").exists():
        (docs / "index.html").write_text(
            '<!DOCTYPE html><html lang="it"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
            "<title>Bozze</title></head><body><p>Bozze di siti non ufficiali.</p></body></html>\n", encoding="utf-8")


def url_base():
    proprietario, nome_repo = os.environ.get("GITHUB_REPOSITORY", "lorenzorugini-creator/locali-bot").split("/", 1)
    return "https://%s.github.io/%s/" % (proprietario, nome_repo)


MOTIVO = {"pizzeria": "menu, orari e come ordinare", "pub": "menu, serate ed eventi",
          "parrucchiere": "servizi, orari e prezzi", "ristorante": "menu, orari e come prenotare",
          "bar": "menu, orari e novità", "negozio": "prodotti, orari e contatti"}


def variante(k):
    return "A" if int(hashlib.md5(k.encode()).hexdigest(), 16) % 2 == 0 else "B"


def messaggio(r, cat, k, ctrl):
    url = url_base() + k + "/"
    nome = r["name"]
    if variante(k) == "A":
        complimento = ""
        if ctrl and (ctrl.get("voto") or 0) >= 4.0 and (ctrl.get("recensioni") or 0) >= 20:
            complimento = "Ho visto che avete %s stelle su Google con %s recensioni: complimenti! " % (
                str(ctrl["voto"]).replace(".", ","), ctrl["recensioni"])
        return ("Buongiorno, sono Lorenzo e realizzo piccoli siti web per attività di Perugia. %s"
                "Ho notato che %s non ha ancora un sito suo, dove mostrare %s. "
                "Ho preparato per voi, gratis e senza impegno, una bozza:\n\n%s\n\n"
                "È solo una proposta: se vi piace la completiamo con i vostri dati reali, "
                "se no nessun problema e la cancello. Se preferite non essere contattati, "
                "scrivetemelo e non vi disturberò più. Grazie e buona giornata!") % (complimento, nome, MOTIVO[cat], url)
    return ("Buongiorno, sono Lorenzo, di Perugia. Ho preparato una bozza di sito gratuita per %s, "
            "con %s:\n\n%s\n\nDateci un'occhiata: se vi piace la completiamo con i vostri dati, "
            "altrimenti la cancello. Per non ricevere altri messaggi basta dirmelo. Grazie!") % (nome, MOTIVO[cat], url)


def righe_controllo(ctrl, nome):
    if ctrl is None or ctrl["stato"] != "nessuno":
        righe = ['Controllo sito: NON eseguito. Cerca "%s Perugia" su Google prima di inviare.' % nome]
    else:
        righe = ["Controllo sito: nessun sito trovato (fonte: %s). Verifica rapida: https://www.google.com/search?q=%s"
                 % (ctrl["fonte"], quote(nome + " Perugia"))]
        if ctrl.get("voto"):
            righe.append("Su Google: %s stelle, %s recensioni" % (str(ctrl["voto"]).replace(".", ","), ctrl.get("recensioni") or "?"))
    if ctrl and ctrl.get("social"):
        righe.append("Pagine social: " + ", ".join(ctrl["social"]))
    return righe


def sezione(r, cat, k, ctrl):
    righe = "".join("- %s\n" % x for x in righe_controllo(ctrl, r["name"]))
    return ("### %s (%s, messaggio %s)\n\n- Telefono: %s\n- Anteprima: %s\n%s\nMessaggio da copiare:\n\n```text\n%s\n```\n"
            % (r["name"], cat, variante(k), telefono(r) or "non indicato", url_base() + k + "/", righe, messaggio(r, cat, k, ctrl)))


def testo_telegram(r, cat, k, ctrl):
    return ("Bozza pronta: %s (%s)\nTelefono: %s\nAnteprima: %s\n%s\n\nMessaggio da copiare:\n\n%s"
            % (r["name"], cat, telefono(r) or "non indicato", url_base() + k + "/",
               "\n".join(righe_controllo(ctrl, r["name"])), messaggio(r, cat, k, ctrl)))


def invia_telegram(testi):
    token, chat = os.environ.get("TELEGRAM_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        print("Telegram non configurato: salto l'invio.")
        return
    for testo in testi:
        dati = urllib.parse.urlencode({"chat_id": chat, "text": testo[:4000]}).encode()
        try:
            urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % token, data=dati, timeout=20)
        except Exception as errore:
            print("Invio Telegram non riuscito:", type(errore).__name__, getattr(errore, "code", ""))
            return
    print("Inviati %d messaggi su Telegram." % len(testi))


# ---------- stato e file ----------
def carica_stato():
    percorso = RADICE / "stato.json"
    stato = json.loads(percorso.read_text(encoding="utf-8")) if percorso.exists() else {}
    for nome, valore in (("fatti", {}), ("saltati", []), ("cache", {}), ("crediti", 0)):
        stato.setdefault(nome, valore)
    return stato


def salva_stato(stato):
    (RADICE / "stato.json").write_text(json.dumps(stato, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def aggiorna_da_inviare(blocchi):
    percorso = RADICE / "DA_INVIARE.md"
    vecchio = re.sub(r"^# Messaggi da inviare\s*", "", percorso.read_text(encoding="utf-8")) if percorso.exists() else ""
    percorso.write_text("# Messaggi da inviare\n\n## %s\n\n%s\n%s" % (date.today().isoformat(), "\n".join(blocchi), vecchio),
                        encoding="utf-8")


def main():
    locali, stato = leggi_locali(), carica_stato()
    candidati = scegli(locali, stato)
    if not candidati:
        print("Nessun locale nuovo da preparare.")
        return
    prepara_docs()
    validi, scartati = [], []
    for pre, r, cat, k in candidati[:MAX_CONTROLLI]:
        ctrl = stato["cache"].get(k)
        if ctrl is None:
            ctrl = controlla(r)
            if ctrl is not None and ctrl["stato"] != "errore":
                stato["cache"][k] = ctrl
        if ctrl and ctrl["stato"] == "ha_sito":
            stato["fatti"][k] = {"nome": r["name"], "data": date.today().isoformat(), "esito": "ha_sito", "sito": ctrl["url"]}
            stato["cache"].pop(k, None)
            scartati.append("%s: %s" % (r["name"], ctrl["url"]))
        else:
            validi.append((punteggio_finale(pre, ctrl), r, cat, k, ctrl))
    validi.sort(key=lambda v: -v[0])
    blocchi, testi = [], []
    for _, r, cat, k, ctrl in validi[:PER_GIORNO]:
        crea_sito(r, cat, k, ctrl)
        blocchi.append(sezione(r, cat, k, ctrl))
        testi.append(testo_telegram(r, cat, k, ctrl))
        stato["fatti"][k] = {"nome": r["name"], "data": date.today().isoformat(), "variante": variante(k)}
        stato["cache"].pop(k, None)
        print("Preparata la bozza per: %s (%s)" % (r["name"], cat))
    if scartati:
        blocchi.append("### Scartati perché hanno già un sito\n\n%s\n" % "\n".join("- " + s for s in scartati))
        testi.append("Scartati oggi perché hanno già un sito:\n" + "\n".join(scartati))
    stato["crediti"] += ESTRAZIONE["crediti"]
    if blocchi:
        riepilogo = "Riepilogo di oggi: %d bozze pronte, %d scartati. Crediti di ricerca usati finora: %d su %d." % (
            len(validi[:PER_GIORNO]), len(scartati), stato["crediti"], CREDITI_TOTALI)
        aggiorna_da_inviare(blocchi)
        invia_telegram([riepilogo] + testi)
    salva_stato(stato)


if __name__ == "__main__":
    try:
        main()
    except Exception as errore:
        invia_telegram(["Errore del bot (%s). Guarda il log in Actions." % type(errore).__name__])
        raise
