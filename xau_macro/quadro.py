"""Il quadro: tutte le fonti nuove messe insieme in public/quadro.json (peso zero nei bot).

Ordine del lavoro a ogni giro (15 minuti):
1) quotazioni dal vivo; 2) fonti lente, ognuna col suo ritmo (PIANO), dalla cache quando non tocca a loro;
3) tabella giornaliera con le chiusure di ogni misura; 4) controllo dei numeri con una seconda
fonte; 5) strada della Fed da due mercati; 6) quanto si muovera' ogni mercato; 7) puntini; 8) cosa e' cambiato;
9) pagella automatica delle previsioni.

Gira da solo DOPO il servizio (python -m xau_macro.quadro), quando i file dei bot sono gia' pubblicati: se si rompe o rallenta, loro non se ne accorgono.
Cosa esce in pubblico: solo quadro.json (conti e giudizi nostri, con la fonte) e la pagella. Le serie storiche scaricate restano nel deposito
(.deposito/, la cache di GitHub Actions): molte fonti non vogliono che i loro dati si ripubblichino, e se il deposito sparisce si rifa' da solo.
Regole: non tocca nessun file letto dai bot; se una fonte tace resta l'ultimo valore buono con la sua data; nei file
pubblici non finiscono mai indirizzi, chiavi o testi di errore. Tempo massimo `BUDGET` secondi.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import ampiezza, fonti, puntini

log = logging.getLogger(__name__)
NY = ZoneInfo("America/New_York")
BUDGET = 150
RIGHE = 660                       # giorni tenuti nella tabella: 504 per il "normale" + 126 + margine

# fonte -> (funzione, ogni quante ore si rilegge, dopo quanti giorni il dato e' vecchio)
PIANO: dict[str, tuple[Callable[[], object], float, float]] = {
    "polymarket": (fonti.leggi_poly, 1, 2),
    "politica": (fonti.leggi_politica, 1, 3),
    "riunioni_fed": (fonti.leggi_fomc, 120, 60),
    "fed_new_york": (fonti.leggi_nyfed, 4, 5),
    "banche_centrali": (fonti.leggi_banche, 3, 5),
    "tassi_ufficiali": (fonti.leggi_tassi_ufficiali, 6, 6),
    "cassa_tesoro": (fonti.leggi_tga, 8, 6),
    "stress_ofr": (fonti.leggi_ofr, 8, 7),
    "fuori_borsa": (fonti.leggi_dix, 6, 6),
    "guerra": (fonti.leggi_gpr, 24, 15),
    "incertezza": (fonti.leggi_epu, 24, 10),
    "aste": (fonti.leggi_aste, 12, 5),
}
BARRE = {"xau": "@GC.1", "nas": ".NDX", "dow": ".DJI", "spx": ".SPX", "eur": "EUR=", "gbp": "GBP=", "jpy": "JPY=", "de2": "DE2Y-DE", "jp2": "JP2Y-JP", "gb2": "GB2Y-GB", "vxn": ".VXN", "gvz": ".GVZ"}
SERIE_FRED = {"y2": "DGS2", "y10": "DGS10", "ry": "DFII10", "be": "T10YIE", "vix": "VIXCLS", "vix3m": "VXVCLS", "gvz": "GVZCLS", "baa": "BAA10Y", "tp": "THREEFYTP10",
              "spx": "SP500", "nas": "NASDAQ100", "dow": "DJIA", "nfci": "NFCI", "walcl": "WALCL", "rrp": "RRPONTSYD"}
DAL_VIVO = {"xau": "oro", "nas": "nasdaq", "spx": "sp500", "dow": "dow", "eur": "eurusd", "gbp": "gbpusd", "jpy": "usdjpy", "y2": "us2a", "y10": "us10a", "ry": "us10a_reale",
            "vix": "vix", "vix3m": "vix3m", "gvz": "gvz", "vxn": "vxn", "de2": "de2a", "jp2": "jp2a", "gb2": "gb2a"}
ESCURSIONI = ("xau", "nas", "dow", "eur", "gbp", "jpy")
COLONNE = list(puntini.COLONNE) + ["vxn", "walcl", "rrp", "tga"] + [f"e_{m}" for m in ESCURSIONI]


# ------------------------------------------------------------------ file
def leggi_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def scrivi(p: Path, testo: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_suffix(p.suffix + ".tmp")
    t.write_text(testo, encoding="utf-8")
    os.replace(t, p)


def carica_giorni(p: Path) -> pd.DataFrame:
    try:
        g = pd.read_csv(p, index_col=0, parse_dates=True)
        return g[~g.index.duplicated(keep="last")].sort_index().reindex(columns=COLONNE).astype(float)
    except Exception:
        return pd.DataFrame(columns=COLONNE, dtype=float)


def salva_giorni(p: Path, g: pd.DataFrame) -> None:
    t = g.tail(RIGHE).copy()
    t.index.name = "giorno"
    scrivi(p, t.to_csv(float_format="%.6g", date_format="%Y-%m-%d", lineterminator="\n"))


# ------------------------------------------------------------------ fonti con il loro ritmo
def aggiorna_fonti(cache: dict, now: datetime, piano: dict | None = None, scadenza: float | None = None, lavoratori: int = 8) -> dict[str, dict]:
    """Rilegge solo le fonti scadute, in parallelo. Un errore non cancella mai il dato buono."""
    piano = PIANO if piano is None else piano
    f = cache.setdefault("fonti", {})
    adesso = fonti.iso(now)

    def tocca(nome: str, ore: float) -> bool:
        x = f.get(nome) or {}
        if x.get("stato") == "ok":
            return not x.get("letto") or _eta_ore(x["letto"], now) >= ore - .1
        return not x.get("provato") or _eta_ore(x["provato"], now) >= min(ore, 1) - .1      # dopo un errore si riprova dopo un'ora al massimo
    da_fare = {n: v[0] for n, v in piano.items() if tocca(n, v[1])}
    if not da_fare:
        return f
    ex = ThreadPoolExecutor(lavoratori)
    lavori = {ex.submit(fn): n for n, fn in da_fare.items()}
    try:
        for lav in as_completed(lavori, timeout=max(1.0, (scadenza or time.monotonic() + 90) - time.monotonic())):
            n = lavori[lav]
            x = f.setdefault(n, {})
            x["provato"] = adesso
            try:
                d = lav.result()
                if not d:
                    raise ValueError("vuoto")
                x.update(stato="ok", letto=adesso, dati=d)
            except Exception as e:
                x["stato"] = "errore"
                x["errore"] = _errore(e)
                log.warning("quadro, fonte %s: %s", n, x["errore"])
    except TimeoutError:
        for lav, n in lavori.items():
            if not lav.done():
                f.setdefault(n, {}).update(stato="errore", errore="troppo lenta", provato=adesso)
    ex.shutdown(wait=False, cancel_futures=True)
    return f


def _errore(e: Exception) -> str:
    c = getattr(getattr(e, "response", None), "status_code", None)
    return f"risposta {c}" if c else type(e).__name__


def _eta_ore(t: str, now: datetime) -> float:
    try:
        return (now - datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 3600
    except (ValueError, TypeError):
        return 1e9


def dati(f: dict, nome: str) -> dict | list | None:
    return (f.get(nome) or {}).get("dati")


def stato_fonti(f: dict, now: datetime, piano: dict | None = None) -> list[dict]:
    out = []
    for n, (_, ore, giorni) in (PIANO if piano is None else piano).items():
        x = f.get(n) or {}
        eta = _eta_ore(x.get("letto", ""), now)
        out.append({"fonte": n, "stato": "ok" if x.get("stato") == "ok" and eta <= 24 * giorni else "vecchia" if x.get("dati") else "manca",
                    "letta": x.get("letto", ""), **({"motivo": x["errore"]} if x.get("stato") == "errore" else {})})
    return out


# ------------------------------------------------------------------ tabella giornaliera
def giorno_di_borsa(t: datetime) -> date:
    """La giornata finisce alle 17:00 di New York, come per l'oro e i cambi."""
    n = t.astimezone(NY)
    d = n.date() + timedelta(days=1 if n.hour >= 17 else 0)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _ora_quota(q: dict) -> datetime | None:
    try:
        return datetime.strptime(q["ora"], "%Y-%m-%dT%H:%M:%S.%f%z")
    except (KeyError, TypeError, ValueError):
        return None


def riga_di_oggi(quote: dict, now: datetime) -> dict:
    """Ultimi prezzi ed escursione della giornata in corso; un prezzo fermo da prima dell'inizio non conta."""
    d = giorno_di_borsa(now)
    r: dict = {"giorno": d.isoformat(), "v": {}}
    for c, n in DAL_VIVO.items():
        q = quote.get(n)
        t = _ora_quota(q) if q else None
        if not q or q.get("v") is None or t is None or giorno_di_borsa(t) != d or now - t > timedelta(days=1.2):
            continue
        r["v"][c] = q["v"]
        if c in ESCURSIONI and q.get("alto") and q.get("basso") and 0 < q["basso"] <= q["v"] * 1.0005 and q["alto"] >= q["v"] * .9995 and q["alto"] > q["basso"]:
            h, l = q["alto"], q["basso"]
            if c in ("nas", "dow") and q.get("ieri"):                     # per le borse conta anche il salto di apertura
                h, l = max(h, q["ieri"]), min(l, q["ieri"])
            r["v"][f"e_{c}"] = round(100 * math.log(h / l), 4)
    if "y10" in r["v"] and "ry" in r["v"]:
        r["v"]["be"] = round(r["v"]["y10"] - r["v"]["ry"], 4)
    return r


def aggiorna_giorni(g: pd.DataFrame, cache: dict, quote: dict, f: dict, now: datetime, fred: Callable | None,
                    barre: Callable | None = None) -> tuple[pd.DataFrame, bool]:
    """Restituisce la tabella (con la riga di oggi solo in memoria) e se il file va riscritto."""
    cambiata = False
    g = g.copy()

    def metti(giorno, col, v, sopra=True):
        nonlocal cambiata
        t = pd.Timestamp(giorno)
        if v is None or v != v or t.weekday() >= 5:
            return
        vecchio = g.at[t, col] if t in g.index else np.nan
        if pd.isna(vecchio) or (sopra and abs(vecchio - v) > 1e-4 * max(1, abs(v))):
            g.loc[t, col] = v
            cambiata = True
    oggi = riga_di_oggi(quote, now)
    prima = cache.get("oggi") or {}
    if prima.get("giorno") and prima["giorno"] < oggi["giorno"]:       # la giornata e' finita: i suoi ultimi valori entrano nella tabella
        for c, v in (prima.get("v") or {}).items():
            metti(prima["giorno"], c, v, sopra=False)
    if prima.get("giorno") == oggi["giorno"]:                          # un simbolo che salta un giro non perde il valore di prima
        oggi["v"] = {**(prima.get("v") or {}), **oggi["v"]}
    cache["oggi"] = oggi
    if fred and _eta_ore(cache.get("fred_letto", ""), now) >= 5.9:
        da = (now - timedelta(days=60 if g["y2"].notna().sum() > 500 else 1000)).strftime("%Y-%m-%d")
        buone = 0
        for c, s in SERIE_FRED.items():
            try:
                x = fred(s, da)
                sp = {"nfci": 5, "walcl": 1}.get(c, 0)                 # il dato della settimana esce qualche giorno dopo la sua data
                for t, v in x.items():
                    k = t + pd.Timedelta(days=sp)
                    metti(k if k.weekday() < 5 else k + pd.offsets.BDay(0), c, float(v))
                buone += 1
            except Exception as e:
                log.warning("quadro, FRED %s: %s", s, type(e).__name__)
        if buone >= len(SERIE_FRED) // 2:
            cache["fred_letto"] = fonti.iso(now)
    if barre and _eta_ore(cache.get("barre_lette", ""), now) >= 11.9:   # candele giornaliere: chiusure ed escursioni definitive
        da = (now - timedelta(days=12 if min(g[c].notna().sum() for c in BARRE) > 500 else 1000)).date()      # la prima volta tutta la storia che serve
        buone = 0
        for c, s in BARRE.items():
            try:
                x = barre(s, da, now.date())
                prec = None
                for t, (h, l, z) in sorted(x.items()):
                    if t >= oggi["giorno"]:
                        continue
                    metti(t, c, z)
                    if c in ESCURSIONI and h > l > 0 and (prec or c not in ("nas", "dow")):
                        a, b = (max(h, prec), min(l, prec)) if c in ("nas", "dow") else (h, l)
                        metti(t, f"e_{c}", round(100 * math.log(a / b), 4))
                    prec = z
                buone += 1
            except Exception as e:
                log.warning("quadro, candele %s: %s", c, _errore(e))
        if buone >= len(BARRE) // 2:
            cache["barre_lette"] = fonti.iso(now)
    limite = g.index[-RIGHE] if len(g) >= RIGHE else (g.index[0] if len(g) else pd.Timestamp(now.date()) - pd.Timedelta(days=900))
    for nome, cols in (("fuori_borsa", ("dix", "gex")), ("stress_ofr", ("ofr", "ofr_credito")), ("guerra", ("gpr",)), ("cassa_tesoro", ("tga",))):
        x = dati(f, nome)
        for t, v in ((x or {}).pop("serie", None) or {}).items():      # la serie va nella tabella, non resta nella cache
            if pd.Timestamp(t) >= limite:
                for c, z in zip(cols, v if isinstance(v, list) else [v]):
                    metti(t, c, z)
    g = g.sort_index()
    tot = g.copy()
    if oggi["v"] and pd.Timestamp(oggi["giorno"]).weekday() < 5:
        for c, v in oggi["v"].items():
            tot.loc[pd.Timestamp(oggi["giorno"]), c] = v
    tot = tot.sort_index()
    if len(tot):
        tot = tot.reindex(pd.bdate_range(tot.index[0], tot.index[-1]))
    return completa(tot), cambiata


def completa(g: pd.DataFrame) -> pd.DataFrame:
    """Riempie i buchi corti e calcola la liquidita' netta = attivo Fed - cassa del Tesoro - parcheggio alla Fed (miliardi)."""
    g = g.copy()
    esc = [f"e_{m}" for m in ESCURSIONI]
    altri = [c for c in g.columns if c not in esc and c != "liq"]
    g[altri] = g[altri].ffill(limit=8)
    calc = g["walcl"] / 1000 - g["tga"] - g["rrp"].fillna(0)
    g["liq"] = calc.where(calc.notna(), g["liq"]).ffill(limit=8)
    return g


# ------------------------------------------------------------------ ogni numero da due parti
CONTROLLI = [   # voce, colonna, fonte ufficiale, tolleranza, tipo
    ("Tasso USA a 2 anni", "us2a", "y2", .05, "punti"), ("Tasso USA a 10 anni", "us10a", "y10", .05, "punti"), ("Tasso reale a 10 anni", "us10a_reale", "ry", .06, "punti"),
    ("VIX", "vix", "vix", .6, "punti"), ("VIX a 3 mesi", "vix3m", "vix3m", .6, "punti"), ("Paura sull'oro (GVZ)", "gvz", "gvz", 1.0, "punti"),
    ("S&P 500", "sp500", "spx", .25, "%"), ("Nasdaq 100", "nasdaq", "nas", .25, "%"), ("Dow", "dow", "dow", .25, "%")]


def controlla(quote: dict, g: pd.DataFrame, f: dict, strada: dict) -> dict:
    """Confronta ogni numero dal vivo con una seconda fonte indipendente sulla stessa data."""
    righe = []

    def riga(voce, a, fa, b, fb, tol, tipo, nota=""):
        if a is None or b is None or b != b:
            return
        diff = 100 * (a / b - 1) if tipo == "%" else a - b
        righe.append({"voce": voce, "valore": round(a, 4), "fonte": fa, "secondo_valore": round(float(b), 4), "seconda_fonte": fb, "differenza": round(diff, 3), "unita": tipo,
                      "ok": bool(abs(diff) <= tol), **({"nota": nota} if nota else {})})
    for voce, n, c, tol, tipo in CONTROLLI:
        q = quote.get(n)
        t = _ora_quota(q) if q else None
        if not t or q.get("ieri") is None or c not in g:
            continue
        ieri = pd.Timestamp(t.astimezone(NY).date()) - pd.offsets.BDay(1)
        vicini = [abs(q["ieri"] / v - 1) if tipo == "%" else abs(q["ieri"] - v) for k in (0, 1) if (v := g[c].get(ieri - pd.offsets.BDay(k))) is not None and v == v and v]
        if vicini:       # nei festivi la "chiusura di ieri" e' di due giorni prima: si prende la data che combacia
            k = int(np.argmin(vicini))
            riga(voce, q["ieri"], "CNBC", float(g[c].get(ieri - pd.offsets.BDay(k))), "FRED", tol, tipo)
    o, s = quote.get("oro") or {}, quote.get("oro_spot") or {}
    if o.get("v") and s.get("v"):
        riga("Oro: future contro spot", o["v"], "CNBC, Comex", s["v"], "CNBC, spot", 2.5, "%", "il future vale un po' di piu' dello spot: e' normale")
    uff = dati(f, "tassi_ufficiali") or {}
    if uff.get("cambi_bce"):
        k = pd.Timestamp(uff["cambi_bce"]["data"])
        for n, c, voce in (("eurusd", "eur", "Euro-dollaro"), ("gbpusd", "gbp", "Sterlina-dollaro"), ("usdjpy", "jpy", "Dollaro-yen")):
            v = g[c].get(k)
            riga(voce, None if v is None or v != v else float(v), "CNBC", uff["cambi_bce"].get(n), "BCE, fixing delle 14:15", 1.2, "%", "orari diversi nella stessa giornata")
    if uff.get("giappone_2a") and quote.get("jp2a"):
        riga("Tasso Giappone a 2 anni", quote["jp2a"].get("ieri"), "CNBC", uff["giappone_2a"]["v"], "Ministero delle finanze", .08, "punti")
    if uff.get("area_euro_2a") and quote.get("de2a"):
        riga("Tasso Germania a 2 anni", quote["de2a"].get("ieri"), "CNBC", uff["area_euro_2a"]["v"], "BCE, titoli AAA", .2, "punti", "panieri un po' diversi")
    p = [(k, v) for k, v in (strada.get("prossima") or {}).get("fonti", {}).items()]
    for i in range(1, len(p)):
        riga("Fed, chance di una mossa alla prossima riunione", float(p[0][1]), p[0][0], float(p[i][1]), p[i][0], 12, "punti")
    no = [r for r in righe if not r["ok"]]
    return {"controllati": len(righe), "discordi": len(no), "righe": righe,
            "testo": f"{len(righe)} numeri controllati con una seconda fonte: " + ("tutti d'accordo." if not no else f"{len(no)} da guardare ({', '.join(sorted({r['voce'] for r in no}))}).")}


# ------------------------------------------------------------------ strada della Fed
def strada_fed(quote: dict, f: dict, now: datetime) -> dict:
    """La stessa domanda a due mercati diversi: i future sui Fed funds (conto del CME) e le scommesse di Polymarket."""
    ny = dati(f, "fed_new_york") or {}
    p = ((dati(f, "polymarket") or {}).get("banche") or {}).get("fed") or []
    oggi = now.astimezone(NY).date()
    riunioni = [date.fromisoformat(r) for r in ((dati(f, "riunioni_fed") or {}).get("riunioni") or fonti.FOMC_RISERVA)]
    out: dict = {"tasso_oggi": ny.get("effr"), "forchetta": ny.get("forchetta_fed"), "riunioni": []}
    fut = fonti.strada_futures(quote.get("_ff") or {}, riunioni, ny["effr"], oggi) if ny.get("effr") and riunioni else []
    for r in riunioni:
        if r < oggi:
            continue
        x: dict = {"riunione": r.isoformat()}
        a = next((q for q in fut if q["riunione"] == r.isoformat()), None)
        c = next((q for q in p if q.get("riunione") and abs((date.fromisoformat(q["riunione"]) - r).days) <= 2), None)
        if a:
            x["future"] = {z: a[z] for z in ("tasso_atteso", "mossa_pb", "chance_mossa_pct", "verso")}
        if c:
            x["polymarket"] = {z: c[z] for z in ("rialzo", "ferma", "taglio")}
        if len(x) > 1:
            out["riunioni"].append(x)
    if not out["riunioni"]:
        return out
    x = out["riunioni"][0]
    ch = {n: (100 - x[n]["ferma"]) for n in ("polymarket",) if n in x}
    if "future" in x:
        ch = {"future": x["future"]["chance_mossa_pct"], **ch}
    sal = [v["rialzo"] - v["taglio"] for n, v in x.items() if n == "polymarket"]
    verso = "rialzo" if (sum(sal) if sal else x.get("future", {}).get("mossa_pb", 0)) > 0 else "taglio"
    media = round(sum(ch.values()) / len(ch)) if ch else None
    out["prossima"] = {"riunione": x["riunione"], "verso": verso, "chance_mossa_pct": media, "fonti": ch, "distanza_fra_fonti": max(ch.values()) - min(ch.values()) if ch else None}
    if fut:
        out["fine_strada"] = {"riunione": fut[-1]["riunione"], "tasso_atteso": fut[-1]["tasso_atteso"], "mosse_da_25": round((fut[-1]["tasso_atteso"] - ny["effr"]) / .25, 1)}
    d = date.fromisoformat(x["riunione"])
    if media is not None:
        nomi = {"future": "future", "polymarket": "scommesse"}
        out["testo"] = (f"Prossima Fed il {d.day}/{d.month}: {verso} dato {al(media)} (" + ", ".join(f"{nomi[n]} {v}%" for n, v in ch.items()) + ")"
                        + (f"; entro il {_gm(fut[-1]['riunione'])} il mercato vede il tasso al {fut[-1]['tasso_atteso']:.2f}%".replace(".", ",") if len(fut) > 1 else "") + ".")
    return out


def al(n) -> str:
    """al 27%, all'87%, all'8%"""
    n = int(round(n))
    return f"all'{n}%" if n in (8, 11) or 80 <= n <= 89 else f"al {n}%"


def _gm(t: str) -> str:
    d = date.fromisoformat(t[:10])
    return f"{d.day}/{d.month}/{d.year % 100:02d}"


# ------------------------------------------------------------------ soldi nel sistema, chi compra
def soldi(g: pd.DataFrame, f: dict) -> dict:
    ny, tg = dati(f, "fed_new_york") or {}, dati(f, "cassa_tesoro") or {}
    out: dict = {}
    l = g["liq"].dropna()
    if len(l) > 70:
        v20, v65 = l.iloc[-1] - l.iloc[-21], l.iloc[-1] - l.iloc[-66]
        out.update(liquidita_netta_mld=round(l.iloc[-1]), var_20g_mld=round(v20), var_65g_mld=round(v65), verso="crescono" if v65 > 60 else "calano" if v65 < -60 else "sono fermi")
    out.update(cassa_tesoro_mld=tg.get("mld"), cassa_tesoro_var_20g=tg.get("var_20g_mld"), sofr=ny.get("sofr"), effr=ny.get("effr"), prestiti_urgenza_mld=ny.get("prestiti_urgenza_mld"),
               parcheggio_fed_mld=ny.get("parcheggio_fed_mld"), dollari_a_banche_estere_mln=ny.get("dollari_a_banche_estere_mln"))
    fo = ny.get("forchetta_fed") or [None, None]
    tesi = []
    if ny.get("sofr") and fo[1] and ny["sofr"] > fo[1] + .02:
        tesi.append(f"i prestiti di una notte costano {ny['sofr']:.2f}%, sopra il tetto della Fed ({fo[1]:.2f}%)".replace(".", ","))
    if (ny.get("prestiti_urgenza_mld") or 0) >= 10:
        tesi.append(f"le banche hanno chiesto {ny['prestiti_urgenza_mld']:.0f} miliardi allo sportello della Fed")
    if (ny.get("dollari_a_banche_estere_mln") or 0) >= 5000:
        tesi.append("le banche estere chiedono dollari alla Fed")
    out["tensioni"] = tesi
    if "verso" in out:
        out["testo"] = f"I soldi nel sistema {out['verso']} ({_mld(out['var_65g_mld'])} in tre mesi, {_mld(out['var_20g_mld'])} nell'ultimo). " + ("Tensione: " + "; ".join(tesi) + "." if tesi else "Nessuna tensione nei prestiti di una notte.")
    return out


def _mld(v: float) -> str:
    return f"{v:+,.0f} miliardi".replace(",", ".")


def chi_compra(f: dict) -> dict:
    i, d = dati(f, "dirigenti") or {}, dati(f, "fuori_borsa") or {}
    out: dict = {"nota": "solo dati pubblici: acquisti dichiarati per legge dai dirigenti, scambi fuori borsa, posizioni dichiarate"}
    frasi = []
    if i and i.get("moduli_letti_pct", 0) >= 90:                         # la prima lettura della SEC dura qualche ora: prima di allora il conto sarebbe basso
        out["dirigenti"] = {**i, **giudizio_dirigenti(i)}
        q = out["dirigenti"].get("percentile_storico")
        gr = ", ".join(x["azienda"] for x in i.get("a_gruppi", [])[:2])
        frasi.append(f"I dirigenti USA in {i['giorni']} giorni hanno fatto {i['acquisti']} acquisti da oltre 25 mila dollari in {i['aziende']} aziende"
                     + (f", {'molti' if q >= 80 else 'pochi' if q <= 20 else 'nella norma'} per questo periodo dell'anno ({q}° posto su 100 dal 2006)" if q is not None else "") + (f"; a gruppi in {gr}" if gr else ""))
    if d:
        out["fuori_borsa"] = d
        p = d["percentile_2anni"]
        frasi.append(f"Fuori borsa si compra {'molto' if p >= 80 else 'poco' if p <= 20 else 'come al solito'} ({p}° posto su 100 in due anni)")
        z = d["freno_percentile_2anni"]
        frasi.append("Le opzioni " + ("frenano la borsa: giornate piu' strette" if z >= 80 else "non frenano la borsa: giornate piu' larghe" if z <= 20 else "frenano la borsa come al solito"))
    out["testo"] = (". ".join(frasi) + ".") if frasi else ""
    return out


def giudizio_dirigenti(i: dict, now: datetime | None = None) -> dict:
    """Posto del numero di aziende con acquisti contro lo stesso periodo dell'anno dal 2006 (dirigenti_storia.json).

    Il periodo conta: prima dei conti trimestrali i dirigenti non possono comprare, dopo comprano tutti insieme.
    """
    try:
        s = json.loads(Path(__file__).with_name("dirigenti_storia.json").read_text(encoding="utf-8"))
        d = (now or datetime.now(timezone.utc)).date()
        v = s["mezzo_mese"][str(2 * (d.month - 1) + (d.day > 15))]
        return {"percentile_storico": int(round(float(np.interp(i["aziende"], v, s["percentili"])))), "di_solito": v[len(v) // 2]} if i.get("giorni") == s["giorni"] else {}
    except Exception:
        return {}


# ------------------------------------------------------------------ temi delle notizie
TEMI = {
    "Fed severa": r"\b(hawkish|rate hike|raise[sd]? rates|higher for longer|hike[sd]?)\b", "Fed morbida": r"\b(dovish|rate cut|cut[s]? rates|easing|cuts? interest)\b",
    "inflazione": r"\b(inflation|cpi|pce|consumer prices)\b", "dazi": r"\b(tariff|tariffs|trade war|duties|section 232)\b",
    "guerra": r"\b(war|missile|strike[s]?|attack|troops|ceasefire|invasion|hormuz|nuclear)\b", "banche centrali e oro": r"central bank[s]?.{0,40}gold|gold.{0,40}(reserve|central bank)",
    "banche in difficolta'": r"\b(bank (failure|run|collapse)|bailout|liquidity crisis|credit crunch|default[s]?)\b", "recessione": r"\b(recession|layoffs|jobless|slowdown|contraction)\b",
    "borse e IA": r"\b(ai (stocks|bubble|spending|selloff)|nvidia|nasdaq|tech selloff|stock market)\b", "debito USA": r"\b(treasury (yields|auction)|debt ceiling|deficit|shutdown|downgrade)\b",
    "petrolio": r"\b(oil price[s]?|crude|opec|brent)\b", "oro da record": r"gold.{0,40}(record|all-time high)",
}
FEED_MONDO = ["https://feeds.bbci.co.uk/news/world/rss.xml", "https://www.aljazeera.com/xml/rss/all.xml", "https://www.cnbc.com/id/20910258/device/rss/rss.html"]


def temi_notizie(titoli: list[dict], cache: dict, now: datetime) -> dict:
    """Quanti titoli per tema nelle ultime 24 ore, contro la media dei giorni prima (si costruisce da sola)."""
    visti, n = set(), {k: 0 for k in TEMI}
    esempi: dict[str, str] = {}
    tot = 0
    for t in titoli:
        tit = fonti.pulito(t.get("title") or t.get("titolo") or "", 180)
        ora = fonti.quando(t.get("published") or t.get("ora"))
        if not tit or tit.lower() in visti or (ora and _eta_ore(ora, now) > 24):
            continue
        visti.add(tit.lower())
        tot += 1
        for k, r in TEMI.items():
            if re.search(r, tit, re.I):
                n[k] += 1
                esempi.setdefault(k, tit)
    st = cache.setdefault("temi", {})
    g = now.date().isoformat()
    if tot:
        st.setdefault("giorni", {})[g] = {"tot": tot, **{k: v for k, v in n.items() if v}}
        st["giorni"] = dict(sorted(st["giorni"].items())[-30:])
    prima = [v for k, v in st.get("giorni", {}).items() if k != g]
    out = []
    for k, v in n.items():
        if not v:
            continue
        q = v / tot
        solito = float(np.mean([x.get(k, 0) / max(1, x["tot"]) for x in prima])) if len(prima) >= 5 else None
        out.append({"tema": k, "titoli": v, "quota_pct": round(100 * q), "quota_solita_pct": None if solito is None else round(100 * solito),
                    "in_accelerazione": bool(solito is not None and v >= 5 and q > 1.8 * max(solito, .02)), "esempio": esempi.get(k, "")})
    out.sort(key=lambda x: -x["titoli"])
    return {"titoli_letti": tot, "temi": out[:10], "giorni_di_confronto": len(prima)}


# ------------------------------------------------------------------ vento su ogni mercato
VENTO = {   # misura a 20 giorni in unita' normali, segno per il mercato
    "XAUUSD": {"tassi reali USA": ("ry_20", -1), "dollaro": ("dol_20", -1), "inflazione attesa": ("be_20", 1), "tensioni di guerra": ("gpr_20", 1)},
    "US100": {"tassi a 2 anni": ("y2_20", -1), "premio dei bond aziendali": ("baa_20", -1), "stress finanziario": ("ofr_20", -1), "soldi nel sistema": ("liq_65", 1)},
    "US30": {"tassi a 2 anni": ("y2_20", -1), "premio dei bond aziendali": ("baa_20", -1), "stress finanziario": ("ofr_20", -1), "soldi nel sistema": ("liq_65", 1)},
    "EURUSD": {"differenza dei tassi con gli USA": ("diff_de2_20", -1), "stress finanziario": ("ofr_20", -1)},
    "GBPUSD": {"differenza dei tassi con gli USA": ("diff_gb2_20", -1), "stress finanziario": ("ofr_20", -1)},
    "USDJPY": {"differenza dei tassi col Giappone": ("diff_jp2_20", 1), "stress finanziario": ("ofr_20", -1)},
}


def venti(m: pd.DataFrame) -> dict[str, dict]:
    u = m.iloc[-1]
    out = {}
    for k, voci in VENTO.items():
        p, s = [], []
        for n, (c, segno) in voci.items():
            v = u.get(c)
            if v is None or v != v:
                continue
            x = float(np.clip(v * segno, -2, 2))
            s.append(x)
            p.append({"spinta": n, "verso": 1 if x > .4 else -1 if x < -.4 else 0, "forza": round(x, 2)})
        if len(s) < 2:
            continue
        t = float(np.mean(s))
        su, giu = [q["spinta"] for q in p if q["verso"] > 0], [q["spinta"] for q in p if q["verso"] < 0]
        out[k] = {"punteggio": round(t, 2), "verso": 1 if t > .35 else -1 if t < -.35 else 0, "a_favore": su, "contro": giu,
                  "testo": "Vento " + ("a favore" if t > .35 else "contro" if t < -.35 else "misto") + (f". Aiuta: {', '.join(su)}" if su else "") + (f". Frena: {', '.join(giu)}" if giu else "") + "."}
    return out


# ------------------------------------------------------------------ cosa e' cambiato in un giorno
def foto(quote: dict, strada: dict, f: dict) -> dict:
    v = {k: (quote.get(n) or {}).get("v") for k, n in (("oro", "oro"), ("Nasdaq", "nasdaq"), ("Dow", "dow"), ("euro", "eurusd"), ("sterlina", "gbpusd"), ("dollaro-yen", "usdjpy"), ("tasso USA a 2 anni", "us2a"),
                                                     ("tasso reale a 10 anni", "us10a_reale"), ("VIX", "vix"), ("paura sui bond (MOVE)", "move"), ("petrolio", "petrolio"), ("bitcoin", "bitcoin"),
                                                     ("tasso Germania a 2 anni", "de2a"), ("tasso Giappone a 2 anni", "jp2a"), ("tasso UK a 2 anni", "gb2a"), ("banche regionali USA", "banche_reg"))}
    if (strada.get("prossima") or {}).get("chance_mossa_pct") is not None:
        s = strada["prossima"]
        v["chance Fed"] = s["chance_mossa_pct"] * (1 if s["verso"] == "rialzo" else -1)
        v["_riunione"] = s["riunione"]
    r = (dati(f, "polymarket") or {}).get("recessione", [])
    if r:
        v["chance di recessione USA"] = r[-1]["chance_pct"]
    return {k: x for k, x in v.items() if x is not None}


SOGLIE = {"tasso USA a 2 anni": 6, "tasso reale a 10 anni": 6, "tasso Germania a 2 anni": 6, "tasso Giappone a 2 anni": 5, "tasso UK a 2 anni": 7, "VIX": 2, "paura sui bond (MOVE)": 7,
          "chance Fed": 8, "chance di recessione USA": 4, "oro": 1.2, "Nasdaq": 1.4, "Dow": 1.0, "euro": .6, "sterlina": .7, "dollaro-yen": .8, "petrolio": 3, "bitcoin": 4, "banche regionali USA": 2}


def cambiato(ora: dict, cache: dict, now: datetime, poly: list[dict]) -> list[dict]:
    """Confronto con la foto di circa 24 ore fa, in ordine di importanza (quante volte la soglia normale)."""
    st = [x for x in cache.get("foto", []) if _eta_ore(x["t"], now) <= 100]
    vecchie = [x for x in st if _eta_ore(x["t"], now) >= 20]
    if not st or _eta_ore(st[-1]["t"], now) >= 2.9:
        st.append({"t": fonti.iso(now), "v": ora})
    cache["foto"] = st[-36:]
    if not vecchie:
        return []
    p = min(vecchie, key=lambda x: abs(_eta_ore(x["t"], now) - 24))
    da = _eta_ore(p["t"], now)
    out = []
    for k, s in SOGLIE.items():
        a, b = p["v"].get(k), ora.get(k)
        if a is None or b is None or (k == "chance Fed" and p["v"].get("_riunione") != ora.get("_riunione")):
            continue
        if k.startswith("tasso"):
            d, u = 100 * (b - a), "pb"
        elif k in ("VIX", "paura sui bond (MOVE)", "chance di recessione USA", "chance Fed"):
            d, u = b - a, "punti"
        else:
            d, u = 100 * (b / a - 1), "%"
        if abs(d) >= s:
            nome = "scommessa su un rialzo della Fed" if k == "chance Fed" else k
            out.append({"cosa": nome, "variazione": round(d, 2), "unita": u, "peso": round(abs(d) / s, 1), "testo": f"{nome[0].upper() + nome[1:]} {'+' if d > 0 else ''}{d:.1f}{'' if u == '%' else ' '}{u}".replace(".", ",") + (f" in {da:.0f} ore" if abs(da - 24) > 6 else "")})
    for t in poly or []:
        if abs(t.get("var_24h_pct") or 0) >= 8:
            out.append({"cosa": t["domanda"], "variazione": t["var_24h_pct"], "unita": "punti", "peso": round(abs(t["var_24h_pct"]) / 8, 1), "testo": f"Scommesse: \"{t['domanda']}\" {t['var_24h_pct']:+.0f} punti, ora {t['chance_pct']:.0f}%"})
    return sorted(out, key=lambda x: -x["peso"])[:10]


# ------------------------------------------------------------------ prima dei dati
def prima_dei_dati(calendario: list[dict], uscite: list[dict], now: datetime) -> list[dict]:
    """Prossimi appuntamenti di tutte le valute che contano, con previsione e dato di prima."""
    out = []
    for e in calendario or []:
        val = str(e.get("country") or "").upper()
        if val not in ("USD", "EUR", "GBP", "JPY") or str(e.get("impact", "")).lower() not in ("high", "medium"):
            continue
        t = fonti.quando(str(e.get("date") or ""))
        if not t or _eta_ore(t, now) > 0:
            continue
        x = {"ora_utc": t, "valuta": val, "evento": fonti.pulito(e.get("title"), 80), "peso": "alto" if str(e["impact"]).lower() == "high" else "medio", "previsione": e.get("forecast", ""), "prima": e.get("previous", "")}
        out.append(x)
    out.sort(key=lambda x: x["ora_utc"])
    fine = out[-1]["ora_utc"][:10] if out else now.date().isoformat()
    lunghi = [{"data": u["data"], "evento": u["evento"], "valuta": "USD"} for u in uscite or [] if u["data"] > fine]
    return out[:25] + lunghi[:8]


def eventi_di_oggi(calendario: list[dict], f: dict, now: datetime) -> list[dict]:
    """Anche quelli gia' usciti: l'ampiezza attesa della giornata non cambia dopo il dato."""
    out = [{"ora_utc": t, "valuta": str(e.get("country") or "").upper(), "evento": str(e.get("title") or "")} for e in calendario if (t := fonti.quando(str(e.get("date") or "")))]
    return out + [{"data": u["data"], "valuta": "USD", "evento": {"Lavoro (NFP)": "non-farm employment change", "Inflazione CPI": "cpi", "Inflazione PCE": "core pce price index",
                                                              "Prezzi alla produzione PPI": "ppi", "Vendite al dettaglio": "retail sales"}.get(u["evento"], "")} for u in dati(f, "uscite") or []]


# ------------------------------------------------------------------ pagella
PAG = ["giorno", "mercato", "attesa", "bassa", "alta", "solita", "vera", "vento", "chiusura", "chiusura_5g"]


def pagella(p: Path, g: pd.DataFrame, amp: dict, v: dict, now: datetime) -> dict:
    """Ogni giorno scrive la previsione PRIMA e la confronta DOPO: ampiezza (dentro la fascia?) e vento (verso a 5 giorni)."""
    try:
        t = pd.read_csv(p, dtype={"giorno": str, "mercato": str})
    except Exception:
        t = pd.DataFrame(columns=PAG)
    prima = t.to_csv(index=False)
    oggi = giorno_di_borsa(now).isoformat()
    ora = now.astimezone(NY)
    presto = ora.hour >= 17 or ora.hour < 3                              # la previsione si firma prima che apra Londra
    if presto and amp and not (t["giorno"] == oggi).any():
        t = pd.concat([t, pd.DataFrame([{"giorno": oggi, "mercato": m, "attesa": a["attesa_pct"], "bassa": a["fascia_pct"][0], "alta": a["fascia_pct"][1], "solita": a["solita_pct"], "vento": (v.get(m) or {}).get("verso")}
                                        for m, a in amp.items()], columns=PAG)], ignore_index=True)
    for i, r in t.iterrows():
        c = puntini.MERCATI.get(r["mercato"])
        k = pd.Timestamp(r["giorno"])
        if c is None or r["giorno"] >= oggi or k not in g.index:
            continue
        if pd.isna(r["vera"]) and f"e_{c}" in g and pd.notna(g.at[k, f"e_{c}"]):
            t.at[i, "vera"] = round(float(g.at[k, f"e_{c}"]), 3)
        if pd.isna(r["chiusura"]) and pd.notna(g.at[k, c]):
            t.at[i, "chiusura"] = float(g.at[k, c])
        j = g.index.get_loc(k) + 5
        if pd.isna(r["chiusura_5g"]) and j < len(g) and g.index[j] < pd.Timestamp(oggi) and pd.notna(g[c].iloc[j]):
            t.at[i, "chiusura_5g"] = float(g[c].iloc[j])
    t = t.tail(6 * 400)
    dopo = t.to_csv(index=False)
    if dopo != prima:
        scrivi(p, dopo)
    n = t.dropna(subset=["vera", "attesa"])
    out: dict = {"giorni": int(n["giorno"].nunique())}
    if len(n) >= 30:
        dentro = ((n["vera"] >= n["bassa"]) & (n["vera"] <= n["alta"])).mean()
        e1, e0 = np.log(n["vera"] / n["attesa"]).abs().mean(), np.log(n["vera"] / n["solita"]).abs().mean()
        out.update(ampiezza_dentro_fascia_pct=round(100 * dentro), ampiezza_attesa_dentro_pct=80, errore_contro_solito_pct=round(100 * (e1 / e0 - 1)))
    w = t.dropna(subset=["chiusura", "chiusura_5g", "vento"])
    w = w[w["vento"] != 0]
    if len(w) >= 30:
        ok = (np.sign(w["chiusura_5g"] - w["chiusura"]) == np.sign(w["vento"])).mean()
        out.update(vento_indovina_pct=round(100 * ok), vento_casi=len(w))
    out["testo"] = ("La pagella parte ora: servono almeno 5 giorni di borsa." if len(n) < 30 else
                    f"Ampiezza: {out['ampiezza_dentro_fascia_pct']} volte su 100 dentro la fascia (deve stare vicino a 80), in {out['giorni']} giorni."
                    + (f" Il vento ha indovinato il verso a 5 giorni {out['vento_indovina_pct']} volte su 100 ({out['vento_casi']} casi)." if "vento_indovina_pct" in out else ""))
    return out


# ------------------------------------------------------------------ riassunto
def sintesi(strada: dict, sol: dict, amp: dict, pun: list[dict], camb: list[dict], con: dict) -> str:
    fr = []
    if camb:
        fr.append("Nelle ultime 24 ore: " + "; ".join(x["testo"][0].lower() + x["testo"][1:] for x in camb[:3]))
    if strada.get("prossima", {}).get("chance_mossa_pct") is not None:
        s = strada["prossima"]
        fr.append(f"Fed del {_gm(s['riunione'])}: {s['verso']} {al(s['chance_mossa_pct'])}")
    lar = [f"{x['nome']} {x['livello']}" for x in amp.values() if x["livello"] != "normale"]
    fr.append("Movimento atteso: " + (", ".join(lar) + ", il resto normale" if 0 < len(lar) < len(amp) else ", ".join(lar) if lar else "normale su tutti i mercati"))
    if pun:
        fr.append("Da notare: " + pun[0]["titolo"][0].lower() + pun[0]["titolo"][1:])
    if con.get("discordi"):
        fr.append(con["testo"].rstrip("."))
    return ". ".join(x[0].upper() + x[1:] for x in fr) + "."


# ------------------------------------------------------------------ giro completo
def run(cartella: Path, now: datetime, fred: Callable | None = None, calendario: list[dict] | None = None, titoli: list[dict] | None = None, chiave_fred: str = "",
        leggi_quote: Callable = fonti.leggi_quote, barre: Callable | None = fonti.leggi_barre, piano: dict | None = None, budget: float = BUDGET,
        feed: list[str] | None = None, deposito: Path | None = None, contatto_sec: str = "") -> dict:
    """`cartella` e' pubblica (solo la pagella: roba nostra); in `deposito` restano le serie delle altre fonti, che non si ripubblicano."""
    t0 = time.monotonic()
    cartella, deposito = Path(cartella), Path(deposito or cartella)
    p_cache, p_giorni, p_pag = deposito / "cache.json", deposito / "giorni.csv", cartella / "quadro_pagella.csv"
    cache = leggi_json(p_cache)
    piano = dict(PIANO) if piano is None else piano
    if chiave_fred:
        piano["uscite"] = (lambda: fonti.leggi_uscite(chiave_fred), 24, 10)
    if contatto_sec:
        piano["dirigenti"] = (lambda: fonti.leggi_sec(cache.setdefault("sec", {}), contatto_sec, now), .2, 4)
    try:
        quote = leggi_quote()
    except Exception as e:
        log.warning("quadro, quotazioni: %s", _errore(e))
        quote = {}
    f = aggiorna_fonti(cache, now, piano, t0 + budget * .6)
    mondo = []
    if _eta_ore(cache.get("mondo_letto", ""), now) >= .9 and piano:
        for u in FEED_MONDO if feed is None else feed:
            if time.monotonic() - t0 < budget * .75:
                try:
                    mondo += [{"titolo": x["titolo"], "ora": x["ora"]} for x in fonti.parse_rss(fonti.get(u, timeout=10).content, 40)]
                except Exception as e:
                    log.warning("quadro, notizie dal mondo: %s", _errore(e))
        if mondo:
            cache["mondo"], cache["mondo_letto"] = mondo, fonti.iso(now)
    g0 = carica_giorni(p_giorni)
    presto = time.monotonic() - t0 < budget * .8
    g, cambiata = aggiorna_giorni(g0, cache, quote, f, now, fred if presto else None, barre if presto else None)
    if cambiata:
        salva_giorni(p_giorni, g.drop(index=[x for x in g.index if x >= pd.Timestamp(cache["oggi"]["giorno"])]))
    guasti: list[str] = []

    def sicuro(nome, fn, vuoto):
        """Un pezzo che si rompe resta vuoto e si vede nel file; gli altri vanno avanti."""
        try:
            return fn()
        except Exception as e:
            log.warning("quadro, %s: %s", nome, type(e).__name__)
            guasti.append(nome)
            return vuoto
    lunga = len(g) > 300
    mis = sicuro("misure", lambda: puntini.misure(g), pd.DataFrame()) if lunga else pd.DataFrame()
    strada = sicuro("strada della Fed", lambda: strada_fed(quote, f, now), {"riunioni": []})
    eventi = sicuro("calendario", lambda: prima_dei_dati(calendario or [], dati(f, "uscite") or [], now), [])
    amp = sicuro("ampiezza", lambda: ampiezza.prevedi(g, eventi_di_oggi(calendario or [], f, now), now, quote), {})
    pun = sicuro("puntini", lambda: puntini.leggi(g), []) if lunga else []
    ult = sicuro("puntini passati", lambda: puntini.ultimi(g), []) if lunga else []
    spieg = sicuro("spiegazioni", lambda: puntini.spiega(g), {}) if lunga else {}
    ven = sicuro("vento", lambda: venti(mis), {}) if len(mis) else {}
    con = sicuro("controllo", lambda: controlla(quote, g, f, strada), {})
    sol, chi = sicuro("soldi", lambda: soldi(g, f), {}), sicuro("chi compra", lambda: chi_compra(f), {})
    pol = dati(f, "polymarket") or {}
    camb = sicuro("cambiamenti", lambda: cambiato(foto(quote, strada, f), cache, now, pol.get("temi", [])), [])
    tem = sicuro("temi", lambda: temi_notizie((titoli or []) + cache.get("mondo", []), cache, now), {})
    pag = sicuro("pagella", lambda: pagella(p_pag, g, amp, ven, now), {})
    mercati = {}
    for k, c in puntini.MERCATI.items():
        q = quote.get(DAL_VIVO[c]) or {}
        mercati[k] = {"nome": puntini.NOMI[c], "prezzo": q.get("v"), "var_1g_pct": round(100 * (q["v"] / q["ieri"] - 1), 2) if q.get("v") and q.get("ieri") else None,
                      "ampiezza": amp.get(k), "perche": spieg.get(c), "vento": ven.get(k), "puntini": [x["id"] for x in pun if x["mercato"] == puntini.NOMI[c]]}
    ban = dati(f, "banche_centrali") or {}
    differenze = {n: round(100 * (quote["us2a"]["v"] - quote[c]["v"])) for n, c in (("USA-Germania", "de2a"), ("USA-Regno Unito", "gb2a"), ("USA-Giappone", "jp2a")) if quote.get("us2a") and quote.get(c)}
    gu, ep, po = dati(f, "guerra") or {}, dati(f, "incertezza") or {}, dati(f, "politica") or {}
    out = {
        "versione": 1, "timestamp_utc": fonti.iso(now), "peso_nei_bot": 0, "nota": "informazioni: nessun bot cambia i trade per questo file",
        "sintesi": sintesi(strada, sol, amp, pun, camb, con), "cambiato": camb, "mercati": mercati, "puntini": pun, "puntini_ultimi": ult, "strada_fed": strada,
        "altre_banche": {"scommesse": {b: v[:3] for b, v in (pol.get("banche") or {}).items() if b != "fed"},
                         "differenza_tassi_2a_pb": differenze, "ultime": ban},
        "soldi": sol, "chi_compra": chi, "stress": {k: v for k, v in (dati(f, "stress_ofr") or {}).items() if k != "serie"},
        "politica": {"guerra": gu, "incertezza": ep, "scommesse": pol.get("temi", []), "fonte_scommesse": "Polymarket", **po},
        "recessione": pol.get("recessione", []), "temi": tem, "prima_dei_dati": eventi, "aste": (dati(f, "aste") or {}).get("elenco", []),
        "controllo_numeri": con, "pagella": pag, "fonti": stato_fonti(f, now, piano), "pezzi_guasti": guasti,
    }
    scrivi(p_cache, json.dumps(cache, ensure_ascii=False, separators=(",", ":")))
    out["secondi"] = round(time.monotonic() - t0, 1)
    return pulisci(out)


ACCENTI = {"e'": "è", "piu'": "più", "giu'": "giù", "gia'": "già", "puo'": "può", "cosi'": "così", "perche'": "perché", "ne'": "né", "si'": "sì", "liquidita'": "liquidità", "difficolta'": "difficoltà",
           "volatilita'": "volatilità", "meta'": "metà", "citta'": "città", "velocita'": "velocità", "sara'": "sarà", "finche'": "finché"}
_ACC = re.compile(r"(?<![A-Za-zà-ù])(c')?(" + "|".join(ACCENTI) + r")(?![A-Za-z])", re.I)


def accenti(t: str) -> str:
    def cambia(m):
        v = ACCENTI[m.group(2).lower()]
        return (m.group(1) or "") + (v[0].upper() + v[1:] if m.group(2)[0].isupper() else v)
    return _ACC.sub(cambia, t)


def pulisci(x):
    """Niente NaN nei file (chi legge il JSON non li accetta) e accenti veri nei testi."""
    if isinstance(x, str):
        return accenti(x)
    if isinstance(x, dict):
        return {k: pulisci(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [pulisci(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if not math.isfinite(float(x)) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def main(argv=None) -> int:
    from . import service, sources
    ap = argparse.ArgumentParser(description="Quadro: tutte le fonti insieme, peso zero nei bot")
    ap.add_argument("--config", default=None)
    cfg = service.load_config(ap.parse_args(argv).config)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not cfg.get("quadro_enabled", True):
        return 0
    now, cartella = datetime.now(timezone.utc), Path(cfg["output_dir"]).expanduser()
    giro = leggi_json(service.GIRO)
    if _eta_ore(giro.get("t", ""), now) > .5:
        giro = {}
    calendario = giro.get("calendario") or []
    if not calendario:
        try:
            calendario = sources.fetch_calendar(cfg["calendar_url"])
        except Exception as e:
            log.warning("quadro, calendario: %s", _errore(e))
    titoli = giro.get("titoli") or sources.fetch_headlines(cfg.get("news_feeds", []))
    q = run(cartella, now, sources.fetch_fred, calendario, titoli, os.environ.get("FRED_API_KEY", "").strip(),
            deposito=Path(os.environ.get("QUADRO_DEPOSITO") or service.HERE / ".deposito"), contatto_sec=os.environ.get("SEC_CONTATTO", "").strip())
    scrivi(cartella / "quadro.json", json.dumps(q, ensure_ascii=False, indent=1))
    ok = sum(x["stato"] == "ok" for x in q["fonti"])
    log.info("quadro.json: %d fonti su %d, %d puntini, %s, %.0f secondi", ok, len(q["fonti"]), len(q["puntini"]), q["controllo_numeri"].get("testo", "nessun controllo"), q["secondi"])
    sys.stdout.flush()
    os._exit(0)          # una fonte appesa in un filo a parte non deve tenere fermo il giro


if __name__ == "__main__":
    main()
