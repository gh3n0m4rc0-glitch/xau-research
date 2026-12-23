"""Quanto si muovera' oggi ogni mercato: escursione attesa fra massimo e minimo della giornata, in % e in punti.

E' la parte della macro che si riesce davvero a prevedere (il verso no). Formula: logaritmo dell'escursione spiegato da
ultimo giorno, ultima settimana, ultimo mese, paura dalle opzioni (VIX, VXN, GVZ), curva del VIX, freno delle opzioni
(GEX) e dati in uscita oggi. Coefficienti in ampiezza_coeff.json, stimati sul 2010-2026 e provati anno per anno solo col
passato (la qualita' vera e' scritta nel file, voce "prova"). Oro e cambi: 24 ore. Nasdaq e Dow: borsa aperta, salto di
apertura compreso.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import puntini

COEFF = Path(__file__).with_name("ampiezza_coeff.json")
PAURA = {"xau": ("gvz", "vix"), "nas": ("vxn", "vix"), "dow": ("vix",), "eur": ("vix",), "gbp": ("vix",), "jpy": ("vix",)}
EVENTI = {   # categoria -> (valuta, titolo nel calendario)
    "NFP": ("USD", r"non-farm employment change|nonfarm payrolls"), "CPI": ("USD", r"\bcpi\b"), "Fed": ("USD", r"federal funds rate|fomc statement"), "PCE": ("USD", r"core pce price index"),
    "PPI": ("USD", r"\bppi\b"), "Vendite": ("USD", r"retail sales"), "BCE": ("EUR", r"main refinancing rate|deposit facility"), "BoE": ("GBP", r"official bank rate"), "BoJ": ("JPY", r"boj policy rate")}
CIFRE = {"xau": (1, "$", 0), "nas": (1, "punti", 0), "dow": (1, "punti", 0), "eur": (1e4, "pip", 0), "gbp": (1e4, "pip", 0), "jpy": (1e2, "pip", 0)}
NOME_EV = {"NFP": "dato sul lavoro USA", "CPI": "inflazione USA", "Fed": "decisione della Fed", "PCE": "inflazione PCE", "PPI": "prezzi alla produzione USA", "Vendite": "vendite al dettaglio USA",
           "BCE": "decisione della BCE", "BoE": "decisione della Banca d'Inghilterra", "BoJ": "decisione della Banca del Giappone"}


def carica(p: Path = COEFF) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def eventi_del_giorno(eventi: list[dict], giorno) -> set[str]:
    """Categorie in uscita nella giornata di borsa (dalle 17:00 di New York alle 17:00 del giorno dopo)."""
    from .quadro import giorno_di_borsa
    out = set()
    for e in eventi or []:
        if "ora_utc" in e:
            d = giorno_di_borsa(datetime.fromisoformat(e["ora_utc"].replace("Z", "+00:00")))
        else:
            d = pd.Timestamp(e.get("data")).date()
        if d != giorno:
            continue
        low = str(e.get("evento", "")).lower()
        out |= {k for k, (v, r) in EVENTI.items() if e.get("valuta") == v and re.search(r, low)}
    return out


def fattori(prima: pd.DataFrame, m: str, ev: set[str], giorno) -> dict[str, float] | None:
    """Le misure che servono, tutte note prima che la giornata cominci."""
    e = prima.get(f"e_{m}")
    if e is None:
        return None
    e = e.where(e > 0).dropna()
    e = np.log(e[(e > .3 * e.rolling(60, min_periods=20).median().shift(1)) | (e.expanding().count() <= 20)])       # giornate rotte o quasi ferme (feste)
    if len(e) < 15 or (pd.Timestamp(giorno) - e.index[-1]).days > 7:
        return None
    x = {"g1": float(e.iloc[-1]), "g5": float(e.tail(5).mean()), "g22": float(e.tail(22).mean())}
    u = prima.ffill(limit=6).iloc[-1]
    for c in PAURA[m]:
        if not u.get(c, np.nan) > 0:
            return None
        x["iv_" + c] = float(np.log(u[c]))
    x["curva"] = float(np.log(u["vix"] / u["vix3m"])) if u.get("vix3m", np.nan) > 0 else float("nan")
    x["gex"] = float(np.clip(u["gex"], -3, 15) / 10) if pd.notna(u.get("gex", np.nan)) else float("nan")
    wd = pd.Timestamp(giorno).weekday()
    x["lun"], x["ven"] = float(wd == 0), float(wd == 4)
    x.update({"ev_" + k: float(k in ev) for k in EVENTI})
    return x


def prevedi(g: pd.DataFrame, eventi: list[dict], now: datetime, quote: dict | None = None, coeff: dict | None = None) -> dict[str, dict]:
    from .quadro import DAL_VIVO, giorno_di_borsa
    k = carica() if coeff is None else coeff
    if not k or g.empty:
        return {}
    oggi = giorno_di_borsa(now)
    prima = g[g.index < pd.Timestamp(oggi)]
    ev = eventi_del_giorno(eventi, oggi)
    out = {}
    for nome, m in puntini.MERCATI.items():
        c = k.get(m)
        x = fattori(prima, m, ev, oggi) if c else None
        if not x:
            continue
        val = {n: (x[n] if n in x and x[n] == x[n] else c["medie"].get(n, 0.0)) for n in c["b"]}      # se manca una misura vale la sua media
        log_att = c["a"] + sum(c["b"][n] * v for n, v in val.items())
        att = float(np.exp(log_att))
        solita = float(prima[f"e_{m}"].dropna().tail(60).median())
        lo, hi = att * c["fascia"][0], att * c["fascia"][1]
        rap = att / solita
        liv = "molto piu' largo del solito" if rap >= 1.45 else "piu' largo del solito" if rap >= 1.18 else "piu' stretto del solito" if rap <= .82 else "normale"
        pr = ((quote or {}).get(DAL_VIVO[m]) or {}).get("v") or float(prima[m].dropna().iloc[-1])
        s, un, dec = CIFRE[m]
        fatto = g[f"e_{m}"].get(pd.Timestamp(oggi)) if pd.Timestamp(oggi) in g.index else None
        fatto = None if fatto is None or fatto != fatto else round(float(fatto), 2)
        mot = [NOME_EV[e] for e in sorted(ev) if c["b"].get("ev_" + e, 0) >= .05]
        r = {"nome": puntini.NOMI[m], "giorno": oggi.isoformat(), "attesa_pct": round(att, 2), "attesa_punti": round(pr * att / 100 * s, dec), "unita": un, "fascia_pct": [round(lo, 2), round(hi, 2)],
             "fascia_punti": [round(pr * lo / 100 * s, dec), round(pr * hi / 100 * s, dec)], "solita_pct": round(solita, 2), "livello": liv, "fatta_finora_pct": fatto, "eventi": mot}
        n0, n2 = (lambda v: numero(v, 0)), (lambda v: numero(v, 2))
        r["testo"] = (f"{r['nome'][0].upper() + r['nome'][1:]}: attesi circa {n0(r['attesa_punti'])} {un} fra massimo e minimo ({n2(r['attesa_pct'])}%), 8 volte su 10 fra {n0(r['fascia_punti'][0])} e "
                      f"{n0(r['fascia_punti'][1])}; {liv}" + (f"; oggi c'e' {', '.join(mot)}" if mot else "") + (f"; gia' fatto {n2(fatto)}%" if fatto else "") + ".")
        out[nome] = r
    return out


def numero(v: float, dec: int = 0) -> str:
    """1234.5 -> 1.234,5"""
    return f"{v:,.{dec}f}".replace(",", "_").replace(".", ",").replace("_", ".")
