"""Scarica dal Portale delle Vendite Pubbliche (pvp.giustizia.it) gli immobili
in vendita (aste future) e tiene solo quelli in provincia di Reggio Emilia,
qualunque sia il tribunale. Scrive aste.json nella cartella principale.

Gira su GitHub Actions (vedi .github/workflows/aggiorna.yml). Solo libreria standard.
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PVP = "https://pvp.giustizia.it"
API = f"{PVP}/ric-496b258c-986a1b71/ric-ms/ricerca/vendite"
DETTAGLIO = f"{PVP}/ve-3f723b85-986a1b71/ve-ms/vendite/{{}}/restricted"
FILES = "https://resource-pvp.giustizia.it"
APP_URL = "https://pignedolidaniele-gif.github.io/aste-reggio/"
PAGE_SIZE = 2000
MAX_PAGES = 40
OUT = Path(__file__).resolve().parent / "aste.json"
GEOCACHE = Path(__file__).resolve().parent / "geocache.json"

COMUNI_RE = """Albinea|Bagnolo in Piano|Baiso|Bibbiano|Boretto|Brescello|Cadelbosco di Sopra|
Campagnola Emilia|Campegine|Canossa|Carpineti|Casalgrande|Casina|Castellarano|Castelnovo di Sotto|
Castelnovo ne' Monti|Cavriago|Correggio|Fabbrico|Gattatico|Gualtieri|Guastalla|Luzzara|
Montecchio Emilia|Novellara|Poviglio|Quattro Castella|Reggio nell'Emilia|Reggiolo|Rio Saliceto|Rolo|
Rubiera|San Martino in Rio|San Polo d'Enza|Sant'Ilario d'Enza|Scandiano|Toano|Ventasso|Vetto|
Vezzano sul Crostolo|Viano|Villa Minozzo"""

# Comuni confluiti in Ventasso / Canossa: possono comparire con il vecchio nome.
EX_COMUNI = "Busana|Collagna|Ligonchio|Ramiseto|Ciano d'Enza"


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", s.lower())


COMUNI = {norm(c) for c in (COMUNI_RE + "|" + EX_COMUNI).replace("\n", "").split("|")}
COMUNI.add(norm("Reggio Emilia"))


def in_provincia(ind):
    prov = norm(ind.get("provincia") or ind.get("siglaProvincia"))
    if prov:
        return prov == "re" or ("reggio" in prov and "emilia" in prov)
    # Provincia mancante: si guarda il comune (nessun omonimo fuori provincia).
    return norm(ind.get("citta") or ind.get("comune")) in COMUNI


def fetch(page):
    body = json.dumps({"tipoLotto": "IMMOBILI", "filtroAnnunci": 1}).encode()
    req = urllib.request.Request(
        f"{API}?page={page}&size={PAGE_SIZE}", data=body, method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "User-Agent": "Mozilla/5.0 (aste-reggio-emilia; uso personale)",
                 "Origin": PVP, "Referer": f"{PVP}/pvp/it/lista_annunci.page"})
    for tentativo in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return (json.load(r) or {}).get("body") or {}
        except Exception as e:  # rete instabile: riprova
            print(f"pagina {page}, tentativo {tentativo + 1}: {e}", file=sys.stderr)
            time.sleep(10 * (tentativo + 1))
    raise SystemExit(f"Impossibile leggere la pagina {page} del PVP")


def lotto(l):
    ind = l.get("indirizzo") or {}
    coord = ind.get("coordinate") or {}
    lid = l.get("id")
    via = " ".join(str(ind.get(k) or "").strip() for k in ("via", "indirizzo", "civico")).strip()
    return {
        "id": lid,
        "desc": re.sub(r"\s+", " ", l.get("descLotto") or "").strip(),
        "categoria": l.get("categoriaLotto"),
        "beni": l.get("categoriaBene"),
        "comune": ind.get("citta") or ind.get("comune"),
        "via": via or None,
        "lat": coord.get("latitudine"),
        "lon": coord.get("longitudine"),
        "prezzo": l.get("prezzoBaseAsta"),
        "offertaMin": l.get("offertaMinima"),
        "dataVendita": l.get("dataOraVendita") or l.get("dataVendita"),
        "termineOfferte": l.get("terminePresentazioneOfferte") or l.get("dataTerminePresentazioneOfferte"),
        "tribunale": l.get("tribunale"),
        "procedura": l.get("procedura"),
        "anno": l.get("annoProcedura") or l.get("anno"),
        "lottoN": l.get("numeroLotto"),
        "disponibilita": l.get("disponibilita"),
        "modalita": l.get("modalitaVendita") or l.get("tipoVendita"),
        "url": f"{PVP}/pvp/it/detail_annuncio.page?idAnnuncio={lid}",
    }


def perizia(lid):
    """Link al PDF della perizia tra gli allegati dell'annuncio (None se non c'è)."""
    req = urllib.request.Request(DETTAGLIO.format(lid), headers={
        "Accept": "application/json", "User-Agent": "Mozilla/5.0 (aste-reggio-emilia; uso personale)",
        "Referer": f"{PVP}/pvp/it/detail_annuncio.page?idAnnuncio={lid}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            allegati = ((json.load(r) or {}).get("body") or {}).get("allegati") or []
    except Exception as e:
        print(f"dettaglio {lid} non letto: {e}", file=sys.stderr)
        return None

    def rank(a):
        cod, link = a.get("codiceTipoAllegato"), a.get("linkAllegato") or ""
        nome = urllib.parse.unquote(link.rsplit("/", 1)[-1])
        if cod == "PERIZ":
            return 1 if re.search(r"integrativ", nome, re.I) else 0
        if cod == "STIMA":
            return 3
        return 2 if re.search(r"perizi|relazione|\bctu\b|stima", nome, re.I) else None
    buoni = sorted((rank(a), i, a["linkAllegato"]) for i, a in enumerate(allegati)
                   if a.get("linkAllegato") and rank(a) is not None)
    if not buoni:
        return None
    link = buoni[0][2]
    link = urllib.parse.quote(link, safe="/:?=&%")
    return link if link.startswith("http") else FILES + link


def geocodifica(lotti):
    """Coordinate mancanti: indirizzo cercato su OpenStreetMap (Nominatim, max 1 richiesta/s),
    con memoria in geocache.json; se l'indirizzo non si trova si usa il centro del comune."""
    try:
        cache = json.loads(GEOCACHE.read_text(encoding="utf-8"))
    except Exception:
        cache = {}

    def cerca(q):
        if q in cache:
            return cache[q]
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": q, "format": "json", "limit": 1, "countrycodes": "it"})
        req = urllib.request.Request(url, headers={"User-Agent": "aste-reggio (GitHub Pages, uso personale)"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.load(r)
            cache[q] = [float(res[0]["lat"]), float(res[0]["lon"])] if res else None
        except Exception as e:
            print(f"geocodifica non riuscita per {q}: {e}", file=sys.stderr)
            return None
        time.sleep(1.1)
        return cache[q]

    for x in lotti:
        if x["lat"] and x["lon"] or not x["comune"]:
            continue
        comune = f"{x['comune']}, Reggio Emilia, Italia"
        pos = cerca(f"{x['via']}, {comune}") if x["via"] else None
        if pos:
            x["lat"], x["lon"] = pos
        else:
            pos = cerca(comune)
            if pos:
                x["lat"], x["lon"], x["approssimato"] = pos[0], pos[1], True
    GEOCACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=0), encoding="utf-8")


def notifica(nuovi):
    """Notifica sul telefono tramite ntfy (app gratuita) per gli immobili comparsi oggi.
    Il canale è nel secret NTFY_TOPIC del repository; se manca non si invia nulla."""
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic or not nuovi:
        return
    def riga(x):
        prezzo = f"{x['prezzo']:,.0f} €".replace(",", ".") if x.get("prezzo") else "prezzo n.d."
        data = (x.get("dataVendita") or "")[:10]
        if data:
            data = "asta " + "/".join(reversed(data.split("-")))
        return " · ".join(p for p in [(x.get("comune") or "").title(), prezzo, data] if p)
    righe = [riga(x) for x in nuovi[:8]] + ([f"…e altri {len(nuovi) - 8}"] if len(nuovi) > 8 else [])
    msg = {"topic": topic, "tags": ["house"], "message": "\n".join(righe),
           "title": "1 nuovo immobile all'asta" if len(nuovi) == 1 else f"{len(nuovi)} nuovi immobili all'asta",
           "click": APP_URL}
    req = urllib.request.Request("https://ntfy.sh", data=json.dumps(msg).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=30).read()
        print(f"Notifica inviata: {len(nuovi)} nuovi")
    except Exception as e:
        print(f"notifica non inviata: {e}", file=sys.stderr)


def main():
    tenuti, letti, pagine = [], 0, 0
    for page in range(MAX_PAGES):
        body = fetch(page)
        pagine += 1
        content = body.get("content") or []
        letti += len(content)
        tenuti += [lotto(l) for l in content if l.get("id") and in_provincia(l.get("indirizzo") or {})]
        if body.get("last", True) or page + 1 >= (body.get("totalPages") or 0):
            break
        time.sleep(2)
    if letti == 0:
        raise SystemExit("Il PVP non ha restituito annunci: file precedente lasciato com'è")
    visti = {}
    for x in tenuti:
        visti[x["id"]] = x
    lotti = sorted(visti.values(), key=lambda x: x["dataVendita"] or "9999")
    geocodifica(lotti)
    for x in lotti:
        x["perizia"] = perizia(x["id"])
        time.sleep(1)
    try:
        prima = {x["id"] for x in json.loads(OUT.read_text(encoding="utf-8"))["lotti"]}
    except Exception:
        prima = None  # primo giro: niente notifica
    nuovi = [x for x in lotti if prima is not None and x["id"] not in prima]
    for x in nuovi:
        x["nuovoDal"] = datetime.now(timezone.utc).date().isoformat()
    if prima is not None:  # conserva la data di comparsa degli annunci già visti
        try:
            vecchi = {x["id"]: x.get("nuovoDal") for x in json.loads(OUT.read_text(encoding="utf-8"))["lotti"]}
            for x in lotti:
                if x["id"] in vecchi and vecchi[x["id"]]:
                    x["nuovoDal"] = vecchi[x["id"]]
        except Exception:
            pass
    OUT.write_text(json.dumps({
        "aggiornato": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "letti": letti, "pagine": pagine, "lotti": lotti,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    notifica(nuovi)
    print(f"Letti {letti} lotti in {pagine} pagine; in provincia di Reggio Emilia: {len(lotti)}")


if __name__ == "__main__":
    main()
