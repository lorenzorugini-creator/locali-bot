#!/usr/bin/env python3
"""Sito premium per un cliente vero.

Uso:  python premium.py nome-cartella-cliente
Legge clienti/<nome>/cliente.json (e il logo e le foto nella stessa cartella)
e crea il sito in docs/<nome>/index.html.
"""

import colorsys
import html
import json
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import quote

RADICE = Path(__file__).resolve().parent
GIORNI = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"]


def esc(t):
    return html.escape(str(t), quote=True)


# ---------- colori ----------
def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_hex(r, g, b):
    return "#%02x%02x%02x" % (int(r), int(g), int(b))


def luminanza(h):
    def c(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = hex_rgb(h)
    return 0.2126 * c(r) + 0.7152 * c(g) + 0.0722 * c(b)


def testo_su(h):
    return "#ffffff" if luminanza(h) < 0.4 else "#111111"


def scurisci(h, f=0.6):
    r, g, b = hex_rgb(h)
    return rgb_hex(r * f, g * f, b * f)


def colori_dal_logo(percorso):
    """Cerca i due colori più presenti nel logo (ignora bianco, nero e grigi)."""
    try:
        from PIL import Image
    except ImportError:
        return None
    img = Image.open(percorso).convert("RGBA").resize((96, 96))
    conta = {}
    for r, g, b, a in img.getdata():
        if a < 200:
            continue
        _, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if s < 0.28 or v < 0.2 or v > 0.97:
            continue
        k = (r // 32 * 32 + 16, g // 32 * 32 + 16, b // 32 * 32 + 16)
        conta[k] = conta.get(k, 0) + 1
    if not conta:
        return None
    ordine = sorted(conta, key=conta.get, reverse=True)
    primo = ordine[0]
    secondo = next(
        (c for c in ordine[1:] if sum(abs(a - b) for a, b in zip(c, primo)) > 120), None
    )
    return rgb_hex(*primo), rgb_hex(*secondo) if secondo else None


def css_colori(cfg, cartella):
    brand = cfg.get("colore_principale")
    accent = cfg.get("colore_secondario")
    logo = cfg.get("logo")
    if (not brand) and logo and (cartella / logo).exists():
        trovati = colori_dal_logo(cartella / logo)
        if trovati:
            brand, accent = trovati[0], accent or trovati[1]
    brand = brand or "#1f3a5f"
    if not accent:
        r, g, b = hex_rgb(brand)
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        accent = rgb_hex(*[x * 255 for x in colorsys.hsv_to_rgb((h + 0.08) % 1, min(s, 0.7), 0.95)])
    righe = [
        "--brand:%s;" % brand,
        "--brand-dark:%s;" % scurisci(brand),
        "--on-brand:%s;" % testo_su(scurisci(brand, 0.8)),
        "--accent:%s;" % accent,
        "--on-accent:%s;" % testo_su(accent),
    ]
    return "  " + "\n  ".join(righe)


# ---------- blocchi HTML ----------
def servizi_html(lista):
    out = []
    for i, s in enumerate(lista, 1):
        out.append(
            '<div class="card reveal" style="--d:%.2fs"><div class="n">%d</div>'
            "<h3>%s</h3><p>%s</p></div>"
            % (0.08 * (i - 1), i, esc(s.get("titolo", "")), esc(s.get("testo", "")))
        )
    return "\n".join(out)


def galleria_html(foto, copiate):
    figure = []
    for f in foto:
        if f.get("file") in copiate:
            figure.append(
                '<figure class="reveal"><img src="%s" alt="%s" loading="lazy"></figure>'
                % (esc(f["file"]), esc(f.get("alt", "")))
            )
    if not figure:
        return ""
    return (
        '<section id="lavori"><div class="wrap"><div class="kicker reveal">Galleria</div>'
        '<h2 class="reveal" style="--d:.08s">I nostri lavori</h2>'
        '<div class="gallery" style="margin-top:36px">%s</div></div></section>' % "\n".join(figure)
    )


def recensioni_html(lista):
    """Solo recensioni vere, fornite dal cliente con il consenso di chi le ha scritte."""
    blocchi = [
        '<blockquote class="reveal" style="--d:%.2fs">%s<cite>%s</cite></blockquote>'
        % (0.1 * i, esc(r.get("testo", "")), esc(r.get("autore", "")))
        for i, r in enumerate(lista)
        if r.get("testo")
    ]
    if not blocchi:
        return ""
    return (
        '<section class="quotes" id="recensioni"><div class="wrap">'
        '<div class="kicker reveal">Dicono di noi</div><h2 class="reveal" style="--d:.08s">Recensioni</h2>'
        '<div class="q" style="margin-top:36px">%s</div></div></section>' % "\n".join(blocchi)
    )


def orari_html(orari):
    mappa = {g: "da confermare" for g in GIORNI}
    for giorno, valore in orari:
        mappa[giorno] = valore
    return "\n".join("<div><span>%s</span><span>%s</span></div>" % (g, esc(mappa[g])) for g in GIORNI)


def social_html(social):
    nomi = {"facebook": "Facebook", "instagram": "Instagram"}
    link = [
        '<a class="link" href="%s">%s</a>' % (esc(url), nomi[k])
        for k, url in social.items()
        if k in nomi and str(url).startswith("http")
    ]
    return " · ".join(link)


def tel_href(numero):
    cifre = re.sub(r"[^\d+]", "", numero)
    if not cifre:
        return "#contatti"
    if cifre.startswith("+"):
        return "tel:" + cifre
    if cifre.startswith("00"):
        return "tel:+" + cifre[2:]
    return "tel:+39" + cifre


def costruisci(cfg, cartella, uscita, bozza=False):
    """Crea la pagina in uscita/index.html. bozza=True: avviso, niente motori di ricerca."""
    uscita.mkdir(parents=True, exist_ok=True)
    nome = cfg["nome"]
    logo = cfg.get("logo", "")
    copiate = set()
    for f in [logo] + [x.get("file", "") for x in cfg.get("foto", [])]:
        if f and (cartella / f).is_file() and "/" not in f:
            shutil.copy(cartella / f, uscita / f)
            copiate.add(f)
        elif f:
            print("ATTENZIONE: file non trovato:", f)
    logo_header = '<img src="%s" alt="Logo di %s">' % (esc(logo), esc(nome)) if logo in copiate else esc(nome)
    parole = cfg.get("slogan", "").split()
    slogan_anim = " ".join('<span style="--i:%d">%s</span>' % (i, esc(p)) for i, p in enumerate(parole))
    nav = ['<a href="#servizi">Servizi</a>']
    galleria = galleria_html(cfg.get("foto", []), copiate)
    recensioni = recensioni_html(cfg.get("recensioni", []))
    if galleria:
        nav.append('<a href="#lavori">Lavori</a>')
    if recensioni:
        nav.append('<a href="#recensioni">Recensioni</a>')
    nav.append('<a href="#contatti">Contatti</a>')
    indirizzo, citta, numero = cfg.get("indirizzo", ""), cfg.get("citta", ""), cfg.get("telefono", "")
    legale = "%s · P.IVA %s<br>Sede: %s, %s" % (
        esc(cfg.get("ragione_sociale", nome)), esc(cfg.get("piva", "[da completare]")), esc(indirizzo), esc(citta))
    v = cfg.get("valutazione")
    valutazione = (
        '<p class="rate">★ %s su Google · %s recensioni</p>' % (str(v["voto"]).replace(".", ","), v["recensioni"])
        if v else ""
    )
    banner = (
        '<div class="bozza">Bozza non ufficiale preparata per %s: testi, menu, orari e prezzi sono esempi da verificare con il locale.</div>'
        % esc(nome) if bozza else ""
    )
    dati = json.dumps({"@context": "https://schema.org", "@type": "LocalBusiness", "name": nome,
                       "telephone": numero, "address": "%s, %s" % (indirizzo, citta)}, ensure_ascii=False)
    sostituzioni = {
        "{{TITOLO}}": esc("%s – %s" % (nome, cfg.get("slogan", ""))),
        "{{DESCRIZIONE_META}}": esc(cfg.get("descrizione", "")),
        "{{ROBOTS}}": '<meta name="robots" content="noindex">' if bozza else "",
        "{{JSONLD}}": "" if bozza else '<script type="application/ld+json">%s</script>' % dati.replace("<", "\\u003c"),
        "{{BANNER}}": banner,
        "{{VALUTAZIONE}}": valutazione,
        "{{COLORI}}": css_colori(cfg, cartella),
        "{{LOGO_HEADER}}": logo_header,
        "{{NAV}}": "".join(nav),
        "{{NOME}}": esc(nome),
        "{{SLOGAN_ANIM}}": slogan_anim,
        "{{INTRO}}": esc(cfg.get("descrizione", "")),
        "{{TEL_HREF}}": esc(tel_href(numero)),
        "{{TEL_VIS}}": esc(numero or "da confermare"),
        "{{SERVIZI}}": servizi_html(cfg.get("servizi", [])),
        "{{SEZIONE_GALLERIA}}": galleria,
        "{{SEZIONE_RECENSIONI}}": recensioni,
        "{{ORARI}}": orari_html(cfg.get("orari", [])),
        "{{INDIRIZZO}}": "%s<br>%s" % (esc(indirizzo), esc(citta)),
        "{{MAPS_URL}}": esc("https://www.google.com/maps/search/?api=1&query=" + quote("%s %s %s" % (nome, indirizzo, citta))),
        "{{SOCIAL}}": social_html(cfg.get("social", {})),
        "{{LEGALE}}": legale,
    }
    pagina = (RADICE / "templates" / "premium.html").read_text(encoding="utf-8")
    for segnaposto, valore in sostituzioni.items():
        pagina = pagina.replace(segnaposto, valore)
    if "{{" in pagina:
        raise ValueError("Segnaposto non sostituito nella pagina di " + nome)
    (uscita / "index.html").write_text(pagina, encoding="utf-8")
    (uscita / ".nojekyll").write_text("", encoding="utf-8")


def main():
    if len(sys.argv) < 2 or not re.fullmatch(r"[a-z0-9-]+", sys.argv[1]):
        sys.exit("Scrivi il nome della cartella del cliente (solo lettere minuscole, numeri e trattini).")
    cartella = RADICE / "clienti" / sys.argv[1]
    cfg = json.loads((cartella / "cliente.json").read_text(encoding="utf-8"))
    costruisci(cfg, cartella, RADICE / "docs" / sys.argv[1])
    print("Sito creato in docs/%s/" % sys.argv[1])


if __name__ == "__main__":
    main()
