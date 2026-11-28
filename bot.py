#!/usr/bin/env python3
"""Bot bozze.

Ogni giorno sceglie alcuni locali da locali.csv, prepara la bozza di sito
(nella cartella docs/) e scrive i messaggi da inviare A MANO in DA_INVIARE.md.
Il bot NON invia nessun messaggio: l'invio lo fai tu.
"""

import csv
import hashlib
import html
import json
import os
import re
import unicodedata
from datetime import date
from pathlib import Path
import urllib.parse
import urllib.request
from urllib.parse import quote

RADICE = Path(__file__).resolve().parent
PER_GIORNO = int(os.environ.get("PER_GIORNO", "3"))

# Ordine delle colonne se il file locali.csv non ha la riga di intestazione.
COLONNE_VECCHIE = [
    "name", "amenity", "shop", "craft", "phone",
    "contact:phone", "email", "addr:street", "addr:housenumber",
]

# Nomi troppo generici: non si può preparare una bozza seria.
NOMI_GENERICI = {
    "pizza", "pizzeria", "kebab", "bar", "pub", "edicola",
    "tavola calda", "poster", "uomo - donna", "sun",
}

MESSAGGI = {
    "pizzeria": "dove mostrare menu, orari e come ordinare",
    "pub": "dove mostrare menu, serate ed eventi",
    "parrucchiere": "dove mostrare servizi, orari e prezzi",
    "ristorante": "dove mostrare menu, orari e come prenotare",
    "bar": "dove mostrare menu, orari e novità",
    "negozio": "dove mostrare prodotti, orari e contatti",
}

# Catene e grandi marchi: non sono clienti adatti.
CATENE = (
    "eurospin", "conad", "pam ", "todis", "unieuro", "tagliatella",
    "coop", "lidl", "despar", "brums",
)
# Tipi di negozio per cui abbiamo il modello "negozio".
NEGOZI = {
    "clothes", "bakery", "butcher", "florist", "books", "gift", "greengrocer",
    "hardware", "doityourself", "shoes", "jewelry", "optician", "stationery",
    "pet", "furniture", "car_repair", "radiotechnics",
}


def esc(testo):
    return html.escape(testo, quote=True)


def leggi_locali():
    percorso = RADICE / "locali.csv"
    with open(percorso, encoding="utf-8-sig", newline="") as f:
        righe = list(csv.reader(f, delimiter=";"))
    if not righe:
        return []
    if righe[0] and righe[0][0].strip().lower() == "name":
        intestazione = [c.strip() for c in righe[0]]
        dati = righe[1:]
    else:
        intestazione = COLONNE_VECCHIE
        dati = righe
    locali = []
    for riga in dati:
        if not any(c.strip() for c in riga):
            continue
        locali.append({
            col: (riga[i].strip() if i < len(riga) else "")
            for i, col in enumerate(intestazione)
        })
    return locali


def categoria(r):
    nome = r.get("name", "").lower()
    if any(c in nome for c in CATENE):
        return None
    negozio = r.get("shop", "")
    locale = r.get("amenity", "")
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
    if negozio in NEGOZI:
        return "negozio"
    return None


def slug_base(nome):
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:40].strip("-") or "locale"


def chiave(r):
    grezzo = r.get("name", "") + r.get("addr:street", "") + r.get("addr:housenumber", "")
    return slug_base(r.get("name", "")) + "-" + hashlib.md5(grezzo.encode()).hexdigest()[:4]


def telefono(r):
    return r.get("phone") or r.get("contact:phone") or ""


def tel_href(numero):
    cifre = re.sub(r"[^\d+]", "", numero)
    if not cifre:
        return "#contatti"
    if cifre.startswith("+"):
        return "tel:" + cifre
    if cifre.startswith("00"):
        return "tel:+" + cifre[2:]
    return "tel:+39" + cifre


def parte_indirizzo(r):
    return (r.get("addr:street", "") + " " + r.get("addr:housenumber", "")).strip()


def social(r):
    link = []
    for chiave_csv, etichetta in (
        ("contact:facebook", "Pagina Facebook"),
        ("contact:instagram", "Instagram"),
    ):
        valore = r.get(chiave_csv, "")
        if valore.startswith("http"):
            link.append('<a class="link" href="%s">%s</a>' % (esc(valore), etichetta))
    return " · ".join(link) if link else "<span>da confermare</span>"


def carica_stato():
    percorso = RADICE / "stato.json"
    if percorso.exists():
        stato = json.loads(percorso.read_text(encoding="utf-8"))
    else:
        stato = {}
    stato.setdefault("fatti", {})
    stato.setdefault("saltati", [])
    return stato


def salva_stato(stato):
    (RADICE / "stato.json").write_text(
        json.dumps(stato, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def scegli(locali, stato):
    candidati = []
    visti = set()
    for r in locali:
        nome = r.get("name", "").strip()
        if len(nome) < 4 or nome.lower() in NOMI_GENERICI:
            continue
        cat = categoria(r)
        if not cat:
            continue
        k = chiave(r)
        base = slug_base(nome)
        if k in stato["fatti"] or base in stato["saltati"] or base in visti:
            continue
        visti.add(base)
        candidati.append((r, cat, k))
    # Prima quelli con un numero di telefono (si possono contattare meglio).
    candidati.sort(key=lambda c: 0 if telefono(c[0]) else 1)
    return candidati[:PER_GIORNO]


def crea_sito(r, cat, k):
    modello = (RADICE / "templates" / (cat + ".html")).read_text(encoding="utf-8")
    nome = r["name"]
    numero = telefono(r)
    parte = parte_indirizzo(r)
    maps = "https://www.google.com/maps/search/?api=1&query=" + quote(
        "%s %s Perugia" % (nome, parte)
    )
    indirizzo_html = "%s<br>Perugia (PG)" % esc(parte or "indirizzo da confermare")
    una_riga = "%s, Perugia (PG)" % parte if parte else "indirizzo da confermare"
    sostituzioni = {
        "{{NOME}}": esc(nome),
        "{{TEL_HREF}}": esc(tel_href(numero)),
        "{{TEL_VIS}}": esc(numero or "da confermare"),
        "{{INDIRIZZO}}": indirizzo_html,
        "{{INDIRIZZO_UNA_RIGA}}": esc(una_riga),
        "{{MAPS_URL}}": esc(maps),
        "{{SOCIAL}}": social(r),
    }
    for segnaposto, valore in sostituzioni.items():
        modello = modello.replace(segnaposto, valore)
    cartella = RADICE / "docs" / k
    cartella.mkdir(parents=True, exist_ok=True)
    (cartella / "index.html").write_text(modello, encoding="utf-8")


def prepara_docs():
    docs = RADICE / "docs"
    docs.mkdir(exist_ok=True)
    (docs / ".nojekyll").write_text("", encoding="utf-8")
    indice = docs / "index.html"
    if not indice.exists():
        indice.write_text(
            '<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">'
            '<meta name="robots" content="noindex"><title>Bozze</title></head>'
            "<body><p>Bozze di siti non ufficiali.</p></body></html>\n",
            encoding="utf-8",
        )


def url_base():
    repo = os.environ.get("GITHUB_REPOSITORY", "lorenzorugini-creator/locali-bot")
    proprietario, nome_repo = repo.split("/", 1)
    return "https://%s.github.io/%s/" % (proprietario, nome_repo)


def messaggio(r, cat, k):
    return (
        "Buongiorno, sono Lorenzo e realizzo piccoli siti web per attività di Perugia. "
        "Ho cercato %s online e non ho trovato un sito suo, %s. "
        "Ho preparato per voi, gratis e senza impegno, una bozza di sito:\n\n%s\n\n"
        "È solo una proposta: se vi piace la completiamo con i vostri dati reali, "
        "se no nessun problema e la cancello. "
        "Se preferite non essere contattati, scrivetemelo e non vi disturberò più. "
        "Grazie e buona giornata!"
    ) % (r["name"], MESSAGGI[cat], url_base() + k + "/")


def sezione(r, cat, k):
    numero = telefono(r) or "non indicato"
    return (
        "### %s (%s)\n\n"
        "- Telefono: %s\n"
        "- Anteprima: %s\n"
        "- Prima di inviare: cerca \"%s Perugia\" su Google. Se ha già un sito suo, NON inviare.\n"
        "- Dove inviare: la sua pagina Facebook o Instagram, oppure una telefonata.\n\n"
        "Messaggio da copiare:\n\n"
        "```text\n%s\n```\n"
    ) % (r["name"], cat, numero, url_base() + k + "/", r["name"], messaggio(r, cat, k))


def testo_telegram(r, cat, k):
    return (
        "Bozza pronta: %s (%s)\nTelefono: %s\nAnteprima: %s\n\n"
        "Prima di inviare: cerca \"%s Perugia\" su Google. "
        "Se ha già un sito suo, NON inviare.\n\nMessaggio da copiare:\n\n%s"
    ) % (
        r["name"], cat, telefono(r) or "non indicato",
        url_base() + k + "/", r["name"], messaggio(r, cat, k),
    )


def invia_telegram(testi):
    """Manda i messaggi a te su Telegram. Token e chat arrivano dai Secrets di GitHub."""
    token = os.environ.get("TELEGRAM_TOKEN", "")
    chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        print("Telegram non configurato: salto l'invio.")
        return
    for testo in testi:
        dati = urllib.parse.urlencode({"chat_id": chat, "text": testo[:4000]}).encode()
        try:
            urllib.request.urlopen(
                "https://api.telegram.org/bot%s/sendMessage" % token, data=dati, timeout=20
            )
        except Exception as errore:
            print("Invio Telegram non riuscito:", type(errore).__name__, getattr(errore, "code", ""))
            return
    print("Inviati %d messaggi su Telegram." % len(testi))


def aggiorna_da_inviare(blocchi):
    percorso = RADICE / "DA_INVIARE.md"
    vecchio = ""
    if percorso.exists():
        vecchio = percorso.read_text(encoding="utf-8")
        vecchio = re.sub(r"^# Messaggi da inviare\s*", "", vecchio)
    nuovo = "# Messaggi da inviare\n\n## %s\n\n%s\n%s" % (
        date.today().isoformat(), "\n".join(blocchi), vecchio
    )
    percorso.write_text(nuovo, encoding="utf-8")


def main():
    locali = leggi_locali()
    stato = carica_stato()
    scelti = scegli(locali, stato)
    if not scelti:
        print("Nessun locale nuovo da preparare.")
        return
    prepara_docs()
    blocchi = []
    testi = []
    for r, cat, k in scelti:
        crea_sito(r, cat, k)
        blocchi.append(sezione(r, cat, k))
        testi.append(testo_telegram(r, cat, k))
        stato["fatti"][k] = {"nome": r["name"], "data": date.today().isoformat()}
        print("Preparata la bozza per: %s (%s)" % (r["name"], cat))
    aggiorna_da_inviare(blocchi)
    salva_stato(stato)
    invia_telegram(testi)


if __name__ == "__main__":
    main()
