"""Scarica dal Portale delle Vendite Pubbliche (pvp.giustizia.it) gli immobili
in vendita (aste future) e tiene solo quelli in provincia di Reggio Emilia,
qualunque sia il tribunale. Scrive aste.json nella cartella principale.

Gira su GitHub Actions (vedi .github/workflows/aggiorna.yml). Solo libreria standard.
"""
import json
import re
import sys
import time
import unicodedata
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PVP = "https://pvp.giustizia.it"
API = f"{PVP}/ric-496b258c-986a1b71/ric-ms/ricerca/vendite"
PAGE_SIZE = 2000
MAX_PAGES = 40
OUT = Path(__file__).resolve().parent / "aste.json"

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
    OUT.write_text(json.dumps({
        "aggiornato": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "letti": letti, "pagine": pagine, "lotti": lotti,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Letti {letti} lotti in {pagine} pagine; in provincia di Reggio Emilia: {len(lotti)}")


if __name__ == "__main__":
    main()
