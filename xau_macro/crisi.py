"""Indice di crisi (0-100), stato ALLARME e bussola macro per i quattro bot e per il terminale.

Tutto e' calcolato da formule fisse, provate settimana per settimana dal 1990 (indice) e trade per trade dal 2005 (bot):

  INDICE    = 100 * media di 4 blocchi; ogni blocco = media dei percentili storici delle sue misure
              TENDENZA: S&P 500 sotto la media di 40 settimane, calo dal massimo di 52, sotto la media di 10
              PAURA:    VIX, VIX / VIX a 3 mesi, MOVE (paura sui bond), volatilita' dello S&P su 13 settimane
              CREDITO:  premio dei bond aziendali Baa sul 10 anni: livello, distanza dal minimo di 52 settimane, variazione su 13
              TASSI:    variazione su 26 settimane della curva 10 anni - 3 mesi, curva invertita nelle ultime 104
  CHANCE    P(S&P -10% entro 13 settimane) = 1 / (1 + exp(2,461 - 0,827 * z)),  z = (indice - 50) / 15
            P(S&P -5% entro 4 settimane)   = 1 / (1 + exp(2,230 - 0,639 * z))
            (stimate solo sul passato e controllate fuori campione: "detto 23%" -> vero 33%, "detto 41%" -> vero 44%)
  ALLARME   si accende con S&P 500 ad almeno -5% dal massimo storico e indice >= 70; si spegne con indice < 50
  BUSSOLA   borsa = Nasdaq 100 contro la sua media di 50 sedute (73 giorni di calendario; borsa200: 200 sedute, 290 giorni);
            tassi = rendimento USA a 2 anni meno quello di 60 giorni prima (su / giu' oltre 0,20 punti, altrimenti fermi)

L'indice NON annuncia il massimo della borsa (ai massimi era fra 27 e 59): dice se un calo gia' partito somiglia
a quelli che sono diventati crisi. Una fonte che manca non ferma nulla: finisce in "mancanti".
"""
from __future__ import annotations

import json
import logging
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

log = logging.getLogger("xau_macro")
NY = ZoneInfo("America/New_York")
TABELLE = Path(__file__).with_name("crisi_tabelle.json")
BLOCCHI = {
    "tendenza": ("sotto_media_40s", "calo_massimo_52s", "sotto_media_10s"),
    "paura": ("vix", "vix_su_vix3m", "move", "vol_13s"),
    "credito": ("credito_baa", "credito_sul_minimo", "credito_var_13s"),
    "tassi": ("curva_var_26s", "curva_invertita_104s"),
}
NOMI = {
    "sotto_media_40s": "S&P 500 sotto la media di 40 settimane", "calo_massimo_52s": "Calo dal massimo di 52 settimane",
    "sotto_media_10s": "S&P 500 sotto la media di 10 settimane", "vix": "VIX", "vix_su_vix3m": "VIX contro VIX a 3 mesi",
    "move": "MOVE, la paura sui bond", "vol_13s": "Volatilita' dell'S&P 500 su 13 settimane",
    "credito_baa": "Premio dei bond aziendali Baa", "credito_sul_minimo": "Premio Baa sopra il minimo dell'anno",
    "credito_var_13s": "Premio Baa, variazione su 13 settimane", "curva_var_26s": "Curva 10 anni meno 3 mesi, variazione su 26 settimane",
    "curva_invertita_104s": "Curva invertita negli ultimi 2 anni",
}
SERIE_FRED = {"spx": "SP500", "vix": "VIXCLS", "vix3m": "VXVCLS", "baa": "BAA10Y", "curva": "T10Y3M", "ndx": "NASDAQ100", "y2": "DGS2"}
SERIE_CNBC = {"spx": ".SPX", "ndx": ".NDX", "vix": ".VIX", "vix3m": ".VIX3M", "move": ".MOVE", "y2": "US2Y"}
CALO_ALLARME, SOGLIA_SU, SOGLIA_GIU = -0.05, 70.0, 50.0
SOGLIA_TASSI, GIORNI_TASSI, GIORNI_MEDIA, GIORNI_MEDIA200 = 0.20, 60, 73, 290
LOGIT_10, LOGIT_5 = (-2.461, 0.827), (-2.230, 0.639)
INIZIO_STATO = "2024-01-02"          # l'ALLARME del 2023 era finito il 16 novembre: da qui si parte da "spento"
AMPIEZZA = ((35, 2.0), (50, 2.5), (65, 3.9), (80, 4.7), (101, 6.3))   # escursione media dell'S&P in 4 settimane, per fascia
ATTESE = {
    "CALMA": "Mercato tranquillo: nelle 13 settimane dopo l'S&P e' sceso del 10% solo nel 4% dei casi.",
    "TENSIONE": "Rischio in salita ma borsa ancora vicina ai massimi: una volta su quattro in 13 settimane si e' arrivati all'allarme.",
    "CORREZIONE": "Calo in corso che per ora somiglia a una correzione: 15 volte su 18 non e' diventata una crisi.",
    "ALLARME": "Il calo somiglia a quelli diventati crisi (7 su 8 oltre il 10%): movimenti doppi, rimbalzi violenti, bot nel modo ALLARME.",
}
BUSSOLA_TESTO = {
    (1, 1): "borsa su, tassi su", (1, 0): "borsa su, tassi fermi", (1, -1): "borsa su, tassi giu'",
    (-1, 1): "borsa giu', tassi su: stretta, i SELL sugli indici rendono di piu'",
    (-1, 0): "borsa giu', tassi fermi: correzione, i cali degli indici si comprano",
    (-1, -1): "borsa giu', tassi giu': paura di recessione, oro forte e yen forte",
}


# ------------------------------------------------------------------ formule
def carica_tabelle(path: Path = TABELLE) -> dict[str, np.ndarray]:
    return {k: np.array(v, dtype=float) for k, v in json.loads(path.read_text(encoding="utf-8"))["tabelle"].items()}


def percentile(tab: np.ndarray, v: float) -> float:
    """Posizione di v nella storia, 0-1: interpolata fra i 201 punti; a pari merito vale la meta' del gradino."""
    n = len(tab) - 1
    lo, hi = int(np.searchsorted(tab, v, "left")), int(np.searchsorted(tab, v, "right"))
    if hi > lo:
        return (lo + min(hi - 1, n)) / 2 / n
    if lo == 0:
        return 0.0
    if lo > n:
        return 1.0
    return (lo - 1 + (v - tab[lo - 1]) / (tab[lo] - tab[lo - 1])) / n


def logistica(indice: float, coeff: tuple[float, float]) -> float:
    return 1.0 / (1.0 + math.exp(-(coeff[0] + coeff[1] * (indice - 50.0) / 15.0)))


def calendario(s: pd.Series, fine: pd.Timestamp, limite: int = 10) -> pd.Series:
    """Serie su ogni giorno di calendario, col valore piu' recente (al massimo `limite` giorni vecchio)."""
    s = s.dropna()
    if s.empty:
        return s
    s = s[~s.index.duplicated(keep="last")].sort_index()
    s = s[s.index <= fine]
    if s.empty:
        return s
    return s.reindex(pd.date_range(s.index[0], fine)).ffill(limit=limite)


def _finestra(s: pd.Series, k: int, f: Callable, minimo: int) -> pd.Series:
    """f sui k campioni settimanali (oggi, 7 giorni fa, 14 giorni fa...) che finiscono in ogni giorno."""
    m = np.column_stack([s.shift(7 * i).to_numpy(dtype=float) for i in range(k)])
    ok = np.isfinite(m).sum(axis=1) >= minimo
    out = np.full(len(s), np.nan)
    if ok.any():
        out[ok] = f(m[ok], axis=1)
    return pd.Series(out, index=s.index)


def misure(ser: dict[str, pd.Series], fine: pd.Timestamp) -> pd.DataFrame:
    """Le 12 misure per ogni giorno di calendario. Le serie che mancano danno colonne vuote."""
    c = {k: calendario(v, fine) for k, v in ser.items() if v is not None and len(v)}
    if "spx" not in c or c["spx"].empty:
        raise RuntimeError("manca l'S&P 500")
    idx = c["spx"].index
    x = pd.DataFrame(index=idx)
    vuota = pd.Series(np.nan, index=idx)
    g = lambda k: c[k].reindex(idx) if k in c else vuota
    s, baa, cur = g("spx"), g("baa"), g("curva")
    x["sotto_media_40s"] = -(s / _finestra(s, 40, np.nanmean, 40) - 1)
    x["calo_massimo_52s"] = -(s / _finestra(s, 52, np.nanmax, 20) - 1)
    x["sotto_media_10s"] = -(s / _finestra(s, 10, np.nanmean, 10) - 1)
    x["vix"] = g("vix")
    if "vix" in ser and "vix3m" in ser and ser["vix"] is not None and ser["vix3m"] is not None:
        r = (ser["vix"] / ser["vix3m"]).dropna()     # solo nei giorni con tutti e due: mai un VIX nuovo su un 3 mesi vecchio
        x["vix_su_vix3m"] = calendario(r, fine).reindex(idx) if len(r) else np.nan
    else:
        x["vix_su_vix3m"] = np.nan
    x["move"] = g("move")
    x["vol_13s"] = _finestra(np.log(s / s.shift(7)), 13, lambda m, axis: np.nanstd(m, axis=axis, ddof=1), 13)
    x["credito_baa"] = baa
    x["credito_sul_minimo"] = baa - _finestra(baa, 52, np.nanmin, 20)
    x["credito_var_13s"] = baa - baa.shift(91)
    x["curva_var_26s"] = cur - cur.shift(182)
    x["curva_invertita_104s"] = _finestra((cur < 0).where(cur.notna()).astype(float), 104, np.nanmax, 52)
    return x


def indice(x: pd.DataFrame, tab: dict[str, np.ndarray]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(percentili 0-1 di ogni misura, blocchi 0-100 con la colonna 'indice'). Un blocco vuoto rende vuoto l'indice."""
    q = pd.DataFrame({k: [percentile(tab[k], v) if v == v else np.nan for v in x[k]] for b in BLOCCHI.values() for k in b}, index=x.index)
    b = pd.DataFrame({n: q[list(k)].mean(axis=1) * 100 for n, k in BLOCCHI.items()})
    b["indice"] = b[list(BLOCCHI)].mean(axis=1, skipna=False)
    return q, b


def stato_allarme(ind: pd.Series, spx: pd.Series) -> tuple[pd.Series, pd.Series]:
    """(1 = ALLARME acceso, calo dal massimo storico) per ogni giorno di borsa."""
    calo = spx / spx.cummax() - 1
    acceso, out = False, {}
    for t, v in ind.items():
        if v == v and t in calo.index:
            if not acceso and calo[t] <= CALO_ALLARME and v >= SOGLIA_SU:
                acceso = True
            elif acceso and v < SOGLIA_GIU:
                acceso = False
        out[t] = int(acceso)
    return pd.Series(out, dtype=int), calo


def fase(allarme: int, calo: float, ind: float) -> str:
    if allarme:
        return "ALLARME"
    if calo <= CALO_ALLARME:
        return "CORREZIONE"
    return "TENSIONE" if ind >= SOGLIA_GIU else "CALMA"


def bussola(ndx: pd.Series, y2: pd.Series, giorno: pd.Timestamp) -> dict:
    """Bussola valida per la seduta dopo `giorno`: come nella prova, i valori sono quelli del giorno di calendario prima."""
    dopo = giorno + pd.Timedelta(days=1)
    while dopo.dayofweek > 4:
        dopo += pd.Timedelta(days=1)
    rif = dopo - pd.Timedelta(days=1)
    n, y = calendario(ndx, rif), calendario(y2, rif)
    out = {"bussola_borsa": 0, "bussola_borsa200": 0, "bussola_tassi": 0, "bussola_ok": 0, "bussola_testo": "bussola non calcolata"}
    if len(n) >= GIORNI_MEDIA200 and n.iloc[-1] == n.iloc[-1]:      # la borsa serve anche quando mancano i tassi
        out["bussola_borsa"] = -1 if n.iloc[-1] < n.iloc[-GIORNI_MEDIA:].mean() else 1
        out["bussola_borsa200"] = -1 if n.iloc[-1] < n.iloc[-GIORNI_MEDIA200:].mean() else 1
    if not out["bussola_borsa"] or len(y) <= GIORNI_TASSI or y.iloc[-1] != y.iloc[-1]:
        return out
    media, d = float(n.iloc[-GIORNI_MEDIA:].mean()), float(y.iloc[-1] - y.iloc[-1 - GIORNI_TASSI])
    if d != d:
        return out
    borsa = out["bussola_borsa"]
    tassi = -1 if d < -SOGLIA_TASSI else 1 if d > SOGLIA_TASSI else 0
    return {"bussola_borsa": borsa, "bussola_borsa200": out["bussola_borsa200"], "bussola_tassi": tassi, "bussola_ok": 1, "bussola_testo": BUSSOLA_TESTO[(borsa, tassi)],
            "nasdaq_su_media50_pct": round(100 * (float(n.iloc[-1]) / media - 1), 2), "tasso_2y": round(float(y.iloc[-1]), 3),
            "tasso_2y_var_60g": round(d, 3)}


# ------------------------------------------------------------------ dati
def ultima_seduta_chiusa(now: datetime) -> date:
    """Ultimo giorno feriale con la borsa di New York gia' chiusa (16:15). Le feste le scopre dai dati."""
    t = now.astimezone(NY)
    g = t.date() if (t.hour, t.minute) >= (16, 15) else t.date() - timedelta(days=1)
    while g.weekday() > 4:
        g -= timedelta(days=1)
    return g


def chiusure_cnbc(cnbc_fetch: Callable | None, vecchie: dict, now: datetime) -> tuple[dict, list[str]]:
    """Chiusura dell'ultima seduta da CNBC, tenuta 12 giorni finche' FRED non la pubblica.
    Quota con la data dell'ultima seduta chiusa: vale l'ultimo prezzo. Quota piu' nuova (borsa aperta): vale la chiusura di ieri."""
    limite, chiusa = (now - timedelta(days=12)).date().isoformat(), ultima_seduta_chiusa(now).isoformat()
    ok = {k: {g: v for g, v in (vecchie.get(k) or {}).items() if g >= limite} for k in SERIE_CNBC}
    if not cnbc_fetch:
        return ok, []
    try:
        q = cnbc_fetch(list(SERIE_CNBC.values()))
    except Exception as e:
        return ok, [f"CNBC: {type(e).__name__}"]
    for k, sym in SERIE_CNBC.items():
        r = q.get(sym) or {}
        g = str(r.get("time") or "")[:10]
        v = r.get("last") if g == chiusa else r.get("prev") if g > chiusa else None
        if v:
            ok[k][chiusa] = float(v)
    log.info("indice di crisi, chiusure CNBC del %s: %s", chiusa, ", ".join(f"{k} {d[chiusa]}" for k, d in ok.items() if chiusa in d) or "nessuna")
    return ok, []


def raccogli(fred_fetch: Callable, yahoo_fetch: Callable | None, inizio: str) -> tuple[dict[str, pd.Series], list[str]]:
    ser, mancanti = {}, []
    for k, sid in SERIE_FRED.items():
        try:
            ser[k] = fred_fetch(sid, inizio)
        except Exception as e:     # mai il testo dell'errore: contiene l'indirizzo con la chiave
            mancanti.append(f"{sid}: {type(e).__name__}")
    try:
        m = yahoo_fetch("^MOVE", rng="5y", interval="1d") if yahoo_fetch else None
        if m is not None and len(m):
            ix = pd.DatetimeIndex(m.index)
            m.index = (ix.tz_convert("UTC").tz_localize(None) if ix.tz is not None else ix).normalize()
            ser["move"] = m[~m.index.duplicated(keep="last")]
        else:
            mancanti.append("MOVE")
    except Exception as e:
        mancanti.append(f"MOVE: {type(e).__name__}")
    return ser, mancanti


def unisci(ser: dict[str, pd.Series], cnbc: dict) -> dict[str, pd.Series]:
    """FRED comanda; CNBC riempie solo i giorni dopo l'ultimo di FRED, se il prezzo e' in scala."""
    out = dict(ser)
    for k, d in cnbc.items():
        base = out.get(k)
        if base is None or not len(base):
            if k == "move" and d:        # del MOVE serve solo il livello: bastano le chiusure salvate
                out[k] = pd.Series({pd.Timestamp(g): v for g, v in d.items() if 20 < v < 400}, dtype=float).sort_index()
            continue
        ult = float(base.iloc[-1])
        nuovi = {pd.Timestamp(g): v for g, v in d.items() if pd.Timestamp(g) > base.index[-1]
                 and (abs(v - ult) < 1.0 if k == "y2" else 0.4 < v / ult < 3.0)}
        if nuovi:
            out[k] = pd.concat([base, pd.Series(nuovi)]).sort_index()
    return out


# ------------------------------------------------------------------ risultato
def calcola(ser: dict[str, pd.Series], now: datetime, mancanti: list[str] | None = None, tab: dict | None = None) -> dict:
    tab = tab or carica_tabelle()
    mancanti = list(mancanti or [])
    lim = pd.Timestamp(ultima_seduta_chiusa(now))
    spx = ser.get("spx")
    if spx is None or not len(spx):
        raise RuntimeError("manca l'S&P 500")
    spx = spx.dropna().sort_index()
    spx = spx[spx.index <= lim]
    giorno = spx.index[-1]
    inizio = max(pd.Timestamp(INIZIO_STATO), spx.index[0])
    x = misure(ser, giorno)
    x = x[x.index >= inizio]
    x = x[x.index.isin(spx.index)]
    q, b = indice(x, tab)
    acceso, calo = stato_allarme(b["indice"], spx)
    ind = float(b["indice"].iloc[-1])
    if ind != ind:
        raise RuntimeError("indice non calcolabile: " + ", ".join(k for k in BLOCCHI if b[k].iloc[-1] != b[k].iloc[-1]))
    al, dd = int(acceso.iloc[-1]), float(calo.iloc[-1])
    da = ""
    if al:
        spenti = acceso[acceso == 0]
        da = (acceso[acceso.index > spenti.index[-1]] if len(spenti) else acceso).index[0].strftime("%Y-%m-%d")
    f = fase(al, dd, ind)
    for k in x.columns:
        if x[k].iloc[-1] != x[k].iloc[-1]:
            mancanti.append(f"misura {k}")
    ven = b["indice"].dropna()
    ven = ven.groupby(ven.index.to_period("W-FRI")).tail(1).iloc[-104:]
    prima = b["indice"][b.index <= giorno - pd.Timedelta(days=28)].dropna()
    out = {
        "versione": 1,
        "timestamp_utc": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "giorno": giorno.strftime("%Y-%m-%d"),
        "indice_crisi": round(ind, 1),
        "indice_4_settimane_fa": round(float(prima.iloc[-1]), 1) if len(prima) else None,
        "fase": f,
        "allarme": al,
        "allarme_da": da,
        "calo_dal_massimo_pct": round(100 * dd, 2),
        "chance_meno10_13s_pct": round(100 * logistica(ind, LOGIT_10)),
        "chance_meno5_4s_pct": round(100 * logistica(ind, LOGIT_5)),
        "ampiezza_4s_pct": next(a for s, a in AMPIEZZA if ind < s),
        "attese": ATTESE[f],
        "blocco_tendenza": round(float(b["tendenza"].iloc[-1])),
        "blocco_paura": round(float(b["paura"].iloc[-1])),
        "blocco_credito": round(float(b["credito"].iloc[-1])),
        "blocco_tassi": round(float(b["tassi"].iloc[-1])),
    }
    vuota = pd.Series(dtype=float)
    out.update(bussola(ser.get("ndx", vuota), ser.get("y2", vuota), giorno))
    out["misure"] = [{"blocco": n, "nome": NOMI[k], "valore": round(float(x[k].iloc[-1]), 4), "percentile": round(100 * float(q[k].iloc[-1]))}
                     for n, ks in BLOCCHI.items() for k in ks if x[k].iloc[-1] == x[k].iloc[-1]]
    out["storia"] = [[t.strftime("%Y-%m-%d"), round(float(v), 1), int(acceso[t])] for t, v in ven.items()]
    out["mancanti"] = mancanti
    return out


def run(out_path: Path, now: datetime, fred_fetch: Callable, yahoo_fetch: Callable | None = None,
        cnbc_fetch: Callable | None = None) -> dict:
    """Legge l'ultimo file (per le chiusure CNBC), raccoglie i dati e restituisce il nuovo contenuto di crisi.json."""
    try:
        vecchio = json.loads(Path(out_path).read_text(encoding="utf-8"))
    except Exception:
        vecchio = {}
    inizio = (now - timedelta(days=3640)).strftime("%Y-%m-%d")
    ser, mancanti = raccogli(fred_fetch, yahoo_fetch, inizio)
    cnbc, m2 = chiusure_cnbc(cnbc_fetch, vecchio.get("chiusure_cnbc") or {}, now)
    tutte = unisci(ser, cnbc)
    if "move" in tutte:                      # Yahoo ha detto di no ma la quota CNBC c'e'
        mancanti = [m for m in mancanti if not m.startswith("MOVE")]
    out = calcola(tutte, now, mancanti + m2)
    out["chiusure_cnbc"] = cnbc
    return out
