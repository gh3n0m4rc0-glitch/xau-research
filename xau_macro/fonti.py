"""Fonti nuove del quadro macro (dicembre 2026): tutte gratuite e pubbliche, lette alla sorgente quando si puo'.

Ogni funzione `leggi_*` fa la richiesta e restituisce un dizionario piccolo; ogni `parse_*` lavora sul testo ricevuto,
cosi' si prova senza rete. Chi chiama decide ogni quante ore rileggere (vedi quadro.PIANO). Se una fonte non risponde
resta l'ultimo valore buono con la sua data; nessun testo di errore con indirizzi o chiavi finisce nei file pubblici.

Condizioni d'uso (lette il 23 dicembre 2026): Kalshi e OpenInsider vietano di mostrare i loro dati ad altri, quindi qui non ci
sono. Gli acquisti dei dirigenti arrivano dalla SEC (fonte ufficiale, di dominio pubblico) e solo se c'e' il segreto SEC_CONTATTO,
l'email di contatto che la SEC chiede a chi legge i suoi archivi con un programma.
"""
from __future__ import annotations

import calendar as _cal
import csv
import html as _html
import io
import re
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0 (macro-data-service)", "Accept": "*/*"}
TEMPO = 20
MESI = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def get(url: str, **kw) -> requests.Response:
    r = requests.get(url, headers=kw.pop("headers", UA), timeout=kw.pop("timeout", TEMPO), **kw)
    r.raise_for_status()
    return r


def num(x) -> float | None:
    try:
        v = float(str(x).replace(",", "").replace("%", "").replace("$", "").strip())
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def pulito(t: str, n: int = 160) -> str:
    t = re.sub(r"<[^>]+>", " ", _html.unescape(str(t or "")))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ quotazioni CNBC (una lettura a giro)
QUOTE = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
SIMBOLI = {
    "oro": "@GC.1", "oro_spot": "XAU=", "argento": "XAG=", "platino": "@PL.1", "rame": "@HG.1", "petrolio": "@BZ.1", "wti": "@CL.1", "gas": "@NG.1",
    "nasdaq": ".NDX", "sp500": ".SPX", "dow": ".DJI", "russell": ".RUT", "dax": ".GDAXI", "nikkei": ".N225", "shanghai": ".SSEC",
    "eurusd": "EUR=", "gbpusd": "GBP=", "usdjpy": "JPY=", "usdchf": "CHF=", "audusd": "AUD=", "usdcnh": "CNH=", "dxy": ".DXY",
    "us1m": "US1M", "us3m": "US3M", "us6m": "US6M", "us1a": "US1Y", "us2a": "US2Y", "us5a": "US5Y", "us10a": "US10Y", "us30a": "US30Y", "us10a_reale": "US10YTIP",
    "de2a": "DE2Y-DE", "de10a": "DE10Y-DE", "gb2a": "GB2Y-GB", "gb10a": "GB10Y-GB", "jp2a": "JP2Y-JP", "jp10a": "JP10Y-JP", "it10a": "IT10Y-IT",
    "vix": ".VIX", "vix9g": ".VIX9D", "vix3m": ".VIX3M", "vix6m": ".VIX6M", "vvix": ".VVIX", "vxn": ".VXN", "gvz": ".GVZ", "move": ".MOVE", "ovx": ".OVX",
    "hyg": "HYG", "lqd": "LQD", "ief": "IEF", "tlt": "TLT", "banche_reg": "KRE", "chip": "SMH", "minatori_oro": "GDX", "utility": "XLU", "consumi_extra": "XLY", "consumi_base": "XLP",
    "bitcoin": "BTC.CM=",
}
FF = [f"@FF.{i}" for i in range(1, 13)]


def parse_quote(dati: dict) -> dict[str, dict]:
    out = {}
    for q in ((dati.get("FormattedQuoteResult") or {}).get("FormattedQuote") or []):
        if str(q.get("code", "0")) != "0" or num(q.get("last")) is None:
            continue
        out[q["symbol"]] = {"v": num(q.get("last")), "ieri": num(q.get("previous_day_closing")), "ora": q.get("last_time"),
                            "alto": num(q.get("high")), "basso": num(q.get("low")), "nome": q.get("name", "")}
    return out


def leggi_quote() -> dict[str, dict]:
    tutti = list(SIMBOLI.values()) + FF
    got: dict[str, dict] = {}
    for i in range(0, len(tutti), 25):
        r = get(QUOTE, params={"symbols": "|".join(tutti[i:i + 25]), "requestMethod": "itv", "noform": 1, "partnerId": 2,
                               "fund": 1, "exthrs": 1, "output": "json"})
        got.update(parse_quote(r.json()))
    out = {k: got[s] for k, s in SIMBOLI.items() if s in got}
    out["_ff"] = {s: got[s] for s in FF if s in got}
    return out


BARRE = "https://ts-api.cnbc.com/harmony/app/bars/{s}/1D/{da}000000/{a}000000/adjusted/EST5EDT.json"


def parse_barre(dati: dict) -> dict[str, tuple[float, float, float]]:
    """Candele giornaliere: giorno -> (massimo, minimo, chiusura)."""
    out = {}
    for b in ((dati.get("barData") or {}).get("priceBars")) or []:
        h, l, c = num(b.get("high")), num(b.get("low")), num(b.get("close"))
        t = str(b.get("tradeTime", ""))[:8]
        if c and len(t) == 8:
            out[f"{t[:4]}-{t[4:6]}-{t[6:]}"] = (h or c, l or c, c)
    return out


def leggi_barre(simbolo: str, da: date, a: date) -> dict[str, tuple[float, float, float]]:
    return parse_barre(get(BARRE.format(s=requests.utils.quote(simbolo, safe=".@="), da=da.strftime("%Y%m%d"), a=a.strftime("%Y%m%d")), timeout=15).json())


# ------------------------------------------------------------------ strada della Fed
def mese_contratto(nome: str) -> tuple[int, int] | None:
    """"Fed Funds 30-Day Future (Feb'27)" -> (2027, 2)"""
    m = re.search(r"\((\w{3})'(\d{2})\)", nome or "")
    return (2000 + int(m.group(2)), MESI[m.group(1)]) if m and m.group(1) in MESI else None


def strada_futures(ff: dict[str, dict], riunioni: list[date], effr: float, oggi: date) -> list[dict]:
    """Tasso atteso dopo ogni riunione dai future sui Fed funds, col conto che usa il CME.

    Il contratto del mese vale la media dei giorni: se il mese dopo non ha riunioni, quello e' il tasso dopo la riunione;
    altrimenti si toglie dal mese stesso la parte di giorni prima della decisione.
    """
    medie = {}
    for q in ff.values():
        k = mese_contratto(q.get("nome", ""))
        if k and q.get("v"):
            medie[k] = 100 - q["v"]
    con = {(r.year, r.month) for r in riunioni}
    prima, out = effr, []
    for r in sorted(x for x in riunioni if x >= oggi):
        m, dopo_m = (r.year, r.month), (r.year + (r.month == 12), r.month % 12 + 1)
        n = _cal.monthrange(*m)[1]
        if dopo_m in medie and dopo_m not in con:
            dopo = medie[dopo_m]
        elif m in medie and n - r.day >= 5:
            dopo = (medie[m] * n - prima * r.day) / (n - r.day)
        else:
            break
        out.append({"riunione": r.isoformat(), "tasso_atteso": round(dopo, 3), "mossa_pb": round(100 * (dopo - prima)),
                    "chance_mossa_pct": max(0, min(100, round(100 * abs(dopo - prima) / .25))), "verso": "rialzo" if dopo > prima + .02 else "taglio" if dopo < prima - .02 else "ferma"})
        prima = dopo
    return out


FOMC = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FOMC_RISERVA = ["2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15", "2027-10-27", "2027-11-17", "2028-01-26"]     # pagina della Fed del 9 dicembre 2026
MESI_LUNGHI = {m: i for i, m in enumerate("January February March April May June July August September October November December".split(), 1)}


def parse_fomc(testo: str) -> list[str]:
    """Giorno della decisione (il secondo) di ogni riunione dalla pagina ufficiale, comprese quelle a cavallo di due mesi."""
    out = set()
    pezzi = re.split(r"(\d{4}) FOMC Meetings", testo)
    for anno, t in zip(pezzi[1::2], pezzi[2::2]):
        for mese, giorni in re.findall(r"fomc-meeting__month[^>]*>(.*?)</div>.*?fomc-meeting__date[^>]*>(.*?)</div>", t, re.S):
            m, g = pulito(mese, 40).split("/")[-1].strip(), re.match(r"(\d{1,2})-(\d{1,2})", pulito(giorni, 40))
            n = next((v for k, v in MESI_LUNGHI.items() if k.startswith(m[:3])), None) if m else None
            if g and n:
                out.add(date(int(anno), n, int(g.group(2))).isoformat())
        z = re.search(r"two-day meeting is scheduled for (\w+) \d{1,2}-(\d{1,2}), (\d{4})", pulito(t, 200000))
        if z and z.group(1) in MESI_LUNGHI:
            out.add(date(int(z.group(3)), MESI_LUNGHI[z.group(1)], int(z.group(2))).isoformat())
    return sorted(out)


def leggi_fomc() -> dict:
    d = [x for x in parse_fomc(get(FOMC).text) if x >= date.today().isoformat()]
    if len(d) < 3:
        raise ValueError("date della Fed: pagina cambiata")
    return {"riunioni": d}


POLY = "https://gamma-api.polymarket.com/events"
POLY_BANCHE = {"fed decision in": "fed", "ecb interest rates": "bce", "bank of england": "boe", "bank of japan": "boj"}
POLY_TEMI = ("ceasefire", "invade", "invasion", "strike", "hormuz", "war ", "nato", "nuclear", "regime", "taiwan", "sanction", "blockade", "troops", "recession", "tariff",
             "shutdown", "default", "fed chair", "powell", "supreme court")


def _prezzi_poly(m: dict) -> float | None:
    import json
    try:
        return float(json.loads(m.get("outcomePrices") or "[]")[0])
    except Exception:
        return None


def parse_poly(eventi: list[dict], adesso: str = "") -> dict:
    banche: dict[str, list] = {}
    temi = []
    for e in eventi:
        tit = str(e.get("title") or "")
        low = tit.lower()
        aperti = [m for m in (e.get("markets") or []) if not m.get("closed")]
        banca = next((v for k, v in POLY_BANCHE.items() if k in low), None)
        if banca and any("increase" in str(m.get("groupItemTitle", "")).lower() for m in aperti):
            p = {"rialzo": 0.0, "ferma": 0.0, "taglio": 0.0}
            for m in aperti:
                g, x = str(m.get("groupItemTitle", "")).lower(), _prezzi_poly(m)
                if x is not None:
                    p["rialzo" if "increase" in g else "taglio" if "decrease" in g else "ferma"] += x
            tot = sum(p.values())
            if tot > .6:
                banche.setdefault(banca, []).append({"riunione": str(e.get("endDate") or "")[:10], **{k: round(100 * v / tot) for k, v in p.items()},
                                                     "scambi": round(num(e.get("volume")) or 0)})
            continue
        if any(k in low for k in POLY_TEMI) and (num(e.get("volume24hr")) or 0) >= 5000:
            vivi = [(m, x) for m in aperti if (x := _prezzi_poly(m)) is not None and .02 <= x <= .98 and (not m.get("endDate") or quando(str(m["endDate"])) > adesso)]
            if not vivi:
                continue
            m, x = max(vivi, key=lambda t: num(t[0].get("volume24hr")) or 0)
            q = pulito(m.get("question") or tit, 110)
            temi.append({"domanda": q, "chance_pct": round(100 * x, 1), "scambi_24h": round(num(e.get("volume24hr")) or 0),
                         "var_24h_pct": round(100 * (num(m.get("oneDayPriceChange")) or 0), 1)})
    for v in banche.values():
        v.sort(key=lambda r: r["riunione"])
    rec = [t for t in temi if "recession" in t["domanda"].lower()]
    return {"banche": banche, "recessione": rec[:2], "temi": sorted(temi, key=lambda t: -t["scambi_24h"])[:12]}


def leggi_poly() -> dict:
    ev, visti = [], set()
    for tag in ("economy", "fed", "geopolitics"):
        for e in get(POLY, params={"tag_slug": tag, "active": "true", "closed": "false", "order": "volume24hr", "ascending": "false", "limit": 60}).json():
            if e.get("id") not in visti:
                visti.add(e.get("id"))
                ev.append(e)
    return parse_poly(ev, iso(datetime.now(timezone.utc)))


# ------------------------------------------------------------------ soldi nel sistema
NYF = "https://markets.newyorkfed.org/api"


def leggi_nyfed() -> dict:
    out: dict = {}
    tassi = {r["type"]: r for r in get(f"{NYF}/rates/all/latest.json").json().get("refRates", [])}
    for t in ("EFFR", "SOFR", "OBFR"):
        if t in tassi and num(tassi[t].get("percentRate")) is not None:
            out[t.lower()] = num(tassi[t]["percentRate"])
            out[t.lower() + "_data"] = tassi[t].get("effectiveDate")
    e = tassi.get("EFFR") or {}
    out["forchetta_fed"] = [num(e.get("targetRateFrom")), num(e.get("targetRateTo"))]
    s = tassi.get("SOFR") or {}
    out["sofr_99"] = num(s.get("percentPercentile99"))
    try:
        ops = (get(f"{NYF}/rp/all/all/results/last/12.json").json().get("repo") or {}).get("operations", [])
        rp = [o for o in ops if "reverse" not in str(o.get("operationType", "")).lower()]
        rv = [o for o in ops if "reverse" in str(o.get("operationType", "")).lower()]
        tot = lambda l: round(sum(num(o.get("totalAmtAccepted")) or 0 for o in l) / 1e9, 2)
        if rp:
            g = max(o["operationDate"] for o in rp)
            out["prestiti_urgenza_mld"], out["prestiti_urgenza_data"] = tot([o for o in rp if o["operationDate"] == g]), g
        if rv:
            g = max(o["operationDate"] for o in rv)
            out["parcheggio_fed_mld"], out["parcheggio_fed_data"] = tot([o for o in rv if o["operationDate"] == g]), g
    except Exception:
        pass
    try:
        sw = (get(f"{NYF}/fxs/usdollar/last/10.json").json().get("fxSwaps") or {}).get("operations", [])
        if sw:
            g = max(o["tradeDate"] for o in sw)
            out["dollari_a_banche_estere_mln"] = round(sum(num(o.get("amount")) or 0 for o in sw if o["tradeDate"] == g) / 1e6, 1)
            out["dollari_a_banche_estere_data"] = g
    except Exception:
        pass
    return out


TGA = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"


def parse_tga(righe: list[dict]) -> dict[str, float]:
    """Cassa del Tesoro alla Fed, giorno per giorno, in miliardi."""
    out = {}
    for r in righe:
        if "closing balance" in str(r.get("account_type", "")).lower():
            v = num(r.get("open_today_bal")) if num(r.get("open_today_bal")) is not None else num(r.get("close_today_bal"))
            if v is not None:
                out[r["record_date"]] = round(v / 1000, 1)
    return dict(sorted(out.items()))


def leggi_tga() -> dict:
    da = (date.today() - timedelta(days=1000)).isoformat()             # serve lunga: la liquidita' si confronta col suo solito
    d = parse_tga(get(TGA, params={"filter": f"record_date:gte:{da}", "sort": "-record_date", "page[size]": 9000}, timeout=40).json().get("data", []))
    if not d:
        raise ValueError("cassa del Tesoro: nessuna riga")
    k = list(d)
    return {"data": k[-1], "mld": d[k[-1]], "var_20g_mld": round(d[k[-1]] - d[k[-21]], 1) if len(k) > 21 else None, "serie": d}


OFR = "https://www.financialresearch.gov/financial-stress-index/data/fsi.csv"


def parse_ofr(testo: str, righe: int = 700) -> dict:
    t = pd.read_csv(io.StringIO(testo), index_col=0)
    t.index = pd.to_datetime(t.index).strftime("%Y-%m-%d")
    t = t.dropna(subset=[t.columns[0]]).tail(righe)
    u = t.iloc[-1]
    voci = {"Credit": "credito", "Equity valuation": "azioni", "Safe assets": "beni sicuri", "Funding": "prestiti fra banche", "Volatility": "paura"}
    return {"data": t.index[-1], "indice": round(float(u.iloc[0]), 2), "var_20g": round(float(u.iloc[0] - t.iloc[-21, 0]), 2),
            "percentile_3anni": round(100 * float((t.iloc[:, 0] <= u.iloc[0]).mean())),
            "pezzi": {v: round(float(u[k]), 2) for k, v in voci.items() if k in t},
            "serie": {d: [round(float(a), 3), round(float(b), 3)] for d, a, b in zip(t.index, t.iloc[:, 0], t["Credit"])}}


def leggi_ofr() -> dict:
    return parse_ofr(get(OFR).text)


# ------------------------------------------------------------------ chi compra e chi vende
DIX = "https://squeezemetrics.com/monitor/static/DIX.csv"


def parse_dix(testo: str, righe: int = 700) -> dict:
    t = pd.read_csv(io.StringIO(testo)).dropna().tail(righe)
    u = t.iloc[-1]
    return {"data": u["date"], "quota_acquisti_pct": round(100 * float(u["dix"]), 1), "percentile_2anni": round(100 * float((t["dix"].tail(504) <= u["dix"]).mean())),
            "freno_opzioni_mld": round(float(u["gex"]) / 1e9, 2), "freno_percentile_2anni": round(100 * float((t["gex"].tail(504) <= u["gex"]).mean())),
            "serie": {d: [round(float(a), 4), round(float(b) / 1e9, 3)] for d, a, b in zip(t["date"], t["dix"], t["gex"])}}


def leggi_dix() -> dict:
    return parse_dix(get(DIX).text)


SEC = "https://www.sec.gov/Archives/"
SEC_GIORNI = 14                   # finestra: due settimane di acquisti
SEC_MINIMO = 25_000               # dollari: sotto sono gesti simbolici


def parse_indice_sec(testo: str) -> list[str]:
    """Indirizzi dei moduli 4 depositati in un giorno (ogni modulo compare due volte: azienda e dirigente)."""
    visti = {}
    for r in testo.splitlines():
        if r.startswith("4 "):
            m = re.search(r"(edgar/data/\S+\.txt)\s*$", r)
            if m:
                visti[m.group(1).rsplit("/", 1)[-1]] = m.group(1)
    return list(visti.values())


def parse_modulo4(testo: str) -> dict | None:
    """Un modulo 4: solo acquisti veri sul mercato (codice P) di dirigenti o consiglieri, da SEC_MINIMO in su."""
    m = re.search(r"<ownershipDocument>.*?</ownershipDocument>", testo, re.S)
    if not m:
        return None
    x = m.group(0)

    def uno(tag, dove=x):
        t = re.search(rf"<{tag}>\s*(?:<value>)?\s*([^<]*)", dove)
        return _html.unescape(t.group(1)).strip() if t else ""
    if not any(uno(t).lower() in ("1", "true") for t in ("isDirector", "isOfficer")):
        return None
    valore = 0.0
    for t in re.findall(r"<nonDerivativeTransaction>.*?</nonDerivativeTransaction>", x, re.S):
        if uno("transactionCode", t) == "P" and uno("transactionAcquiredDisposedCode", t) != "D":
            valore += (num(uno("transactionShares", t)) or 0) * (num(uno("transactionPricePerShare", t)) or 0)
    if valore < SEC_MINIMO:
        return None
    return {"sigla": pulito(uno("issuerTradingSymbol"), 12).upper(), "azienda": pulito(uno("issuerName"), 60), "cik": uno("issuerCik").lstrip("0"), "chi": uno("rptOwnerCik").lstrip("0"),
            "capo": bool(re.search(r"CEO|CFO|Chief (Exec|Fin)|President|Chairman", uno("officerTitle"), re.I)), "valore": round(valore)}


def leggi_sec(stato: dict, contatto: str, now: datetime, per_giro: int = 150, secondi: float = 40, chiedi=None) -> dict:
    """Acquisti dei dirigenti dalla fonte ufficiale, un po' per giro e sotto il limite della SEC (10 richieste al secondo).

    `stato` resta nel deposito: per ogni giorno la lista dei moduli ancora da leggere e gli acquisti trovati.
    """
    import time
    if not contatto:
        raise ValueError("manca il contatto per la SEC")
    testa = {"User-Agent": f"macro-data-service {contatto}", "Accept-Encoding": "gzip, deflate"}
    chiedi = chiedi or (lambda u: get(SEC + u, headers=testa, timeout=15).text)
    t0, oggi = time.monotonic(), now.date()
    giorni = stato.setdefault("giorni", {})
    for k in [k for k in giorni if k < (oggi - timedelta(days=SEC_GIORNI + 1)).isoformat()]:
        del giorni[k]
    for i in range(SEC_GIORNI, 0, -1):
        d = oggi - timedelta(days=i)
        k = d.isoformat()
        if d.weekday() >= 5 or k in giorni:
            continue
        try:
            t = chiedi(f"edgar/daily-index/{d.year}/QTR{(d.month + 2) // 3}/form.{d:%Y%m%d}.idx")
        except requests.HTTPError as e:                  # festa o indice non ancora uscito
            if getattr(e.response, "status_code", 0) in (403, 404) and i > 1:
                giorni[k] = {"da_leggere": [], "acquisti": [], "moduli": 0}
            continue
        ind = parse_indice_sec(t)
        giorni[k] = {"da_leggere": ind, "acquisti": [], "moduli": len(ind)}
    if not any(g["moduli"] for g in giorni.values()):    # nemmeno un indice: la SEC non ci fa entrare, non e' una serie di feste
        giorni.clear()
        raise PermissionError("la SEC non risponde")
    letti = 0
    for k in sorted(giorni, reverse=True):               # prima i giorni piu' recenti
        g = giorni[k]
        while g["da_leggere"] and letti < per_giro and time.monotonic() - t0 < secondi:
            u, prima = g["da_leggere"].pop(), time.monotonic()
            letti += 1
            try:
                a = parse_modulo4(chiedi(u))
            except requests.RequestException:
                stato["persi"] = stato.get("persi", 0) + 1
                a = None
            if a:
                g["acquisti"].append(a)
            time.sleep(max(0.0, .13 - (time.monotonic() - prima)))
    tot = sum(g["moduli"] for g in giorni.values())
    manca = sum(len(g["da_leggere"]) for g in giorni.values())
    return riassumi_dirigenti([a for g in giorni.values() for a in g["acquisti"]], tot, manca)


def riassumi_dirigenti(acquisti: list[dict], moduli: int, manca: int) -> dict:
    """Quanti comprano, quante aziende, e dove comprano in tre o piu'."""
    per: dict[str, dict] = {}
    for a in acquisti:
        p = per.setdefault(a["cik"] or a["sigla"], {"sigla": a["sigla"], "azienda": a["azienda"], "chi": set(), "valore": 0.0})
        p["chi"].add(a["chi"])
        p["valore"] += a["valore"]
    gruppi = sorted((p for p in per.values() if len(p["chi"]) >= 3), key=lambda p: -p["valore"])
    return {"giorni": SEC_GIORNI, "acquisti": len(acquisti), "aziende": len(per), "acquisti_dei_capi": sum(a["capo"] for a in acquisti), "aziende_con_3_o_piu_persone": len(gruppi),
            "valore_mln": round(sum(min(a["valore"], 5e7) for a in acquisti) / 1e6, 1), "moduli_letti_pct": round(100 * (1 - manca / moduli)) if moduli else 0,
            "a_gruppi": [{"sigla": p["sigla"], "azienda": p["azienda"], "persone": len(p["chi"]), "valore_mln": round(p["valore"] / 1e6, 2)} for p in gruppi[:6]]}


# ------------------------------------------------------------------ politica, guerra, incertezza
GPR = "https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls"
EPU = "https://www.policyuncertainty.com/media/All_Daily_Policy_Data.csv"


def parse_gpr(t: pd.DataFrame, righe: int = 700) -> dict:
    t = t[pd.to_numeric(t.get("DAY"), errors="coerce").notna()] if "DAY" in t else t
    d = pd.to_datetime(t["DAY"].astype(int).astype(str), format="%Y%m%d") if "DAY" in t else pd.to_datetime(t["date"])
    s = pd.Series(pd.to_numeric(t["GPRD"], errors="coerce").values, index=d).dropna().sort_index()
    m7, anno = float(s.tail(7).mean()), s.tail(365)
    return {"data": s.index[-1].strftime("%Y-%m-%d"), "media_7g": round(m7), "media_anno": round(float(anno.mean())),
            "percentile_anno": round(100 * float((anno.rolling(7).mean().dropna() <= m7).mean())), "serie": {k.strftime("%Y-%m-%d"): round(float(v), 1) for k, v in s.tail(righe).items()}}


def leggi_gpr() -> dict:
    return parse_gpr(pd.read_excel(io.BytesIO(get(GPR, timeout=40).content)))


def parse_epu(testo: str) -> dict:
    t = pd.read_csv(io.StringIO(testo)).dropna()
    s = pd.Series(t.iloc[:, 3].astype(float).values, index=pd.to_datetime(dict(year=t["year"], month=t["month"], day=t["day"]))).sort_index()
    m7, anno = float(s.tail(7).mean()), s.tail(365).rolling(7).mean().dropna()
    return {"data": s.index[-1].strftime("%Y-%m-%d"), "media_7g": round(m7), "media_anno": round(float(s.tail(365).mean())), "percentile_anno": round(100 * float((anno <= m7).mean()))}


def leggi_epu() -> dict:
    return parse_epu(get(EPU, timeout=30).text)


def parse_rss(contenuto: bytes | str, n: int = 40) -> list[dict]:
    import xml.etree.ElementTree as ET
    t = contenuto.decode("utf-8-sig", errors="replace") if isinstance(contenuto, bytes) else contenuto
    t = t.lstrip(chr(0xFEFF)).strip()
    out = []
    for it in ET.fromstring(t.encode("utf-8")).iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        d = {"titolo": "", "ora": "", "testo": "", "link": ""}
        for ch in it:
            k = ch.tag.split("}")[-1]
            if k == "title":
                d["titolo"] = pulito(ch.text, 200)
            elif k in ("pubDate", "published", "updated", "date") and not d["ora"]:
                d["ora"] = quando(ch.text)
            elif k == "link" and not d["link"]:
                d["link"] = (ch.text or ch.get("href") or "").strip()
            elif k in ("description", "summary") and not d["testo"]:
                d["testo"] = pulito(ch.text, 400)
        if d["titolo"] or d["testo"]:
            out.append(d)
    return out[:n]


def quando(t: str | None) -> str:
    t = (t or "").strip()
    try:
        d = parsedate_to_datetime(t)
    except Exception:
        try:
            d = datetime.fromisoformat(t.replace("Z", "+00:00"))
        except ValueError:
            return ""
    return iso(d if d.tzinfo else d.replace(tzinfo=timezone.utc))


PESANTI = re.compile(r"\b(tariff|dut(?:y|ies)|sanction|import|export control|china|iran|russia|ukrain|israel|hormuz|oil|energy|gold|federal reserve|the fed|powell|interest rate|"
                     r"inflation|dollar|treasury|debt|shutdown|war|strike|missile|troops|ceasefire|nato|venezuela|taiwan|canada|mexico|european union)\b", re.I)


def leggi_politica() -> dict:
    out: dict = {}
    dazi = get("https://www.federalregister.gov/api/v1/documents.json", params={"conditions[term]": "tariff OR sanctions OR duties", "conditions[type][]": "PRESDOCU",
                                                                              "order": "newest", "per_page": 12}).json().get("results", [])
    out["atti_firmati"] = [{"data": r["publication_date"], "titolo": pulito(r["title"], 190)} for r in dazi][:8]
    out["casa_bianca"] = [{"ora": r["ora"], "titolo": r["titolo"]} for r in parse_rss(get("https://www.whitehouse.gov/presidential-actions/feed/").content) if PESANTI.search(r["titolo"])][:8]
    try:
        out["presidente"] = filtra_post(parse_rss(get("https://www.trumpstruth.org/feed").content, 100))
    except Exception:
        pass
    return out


def filtra_post(righe: list[dict]) -> list[dict]:
    """Solo i messaggi del presidente che parlano di cose che muovono i mercati."""
    out = []
    for r in righe:
        t = r["testo"] or r["titolo"]
        parole = sorted({m.group().lower() for m in PESANTI.finditer(t)})
        if parole:
            out.append({"ora": r["ora"], "testo": pulito(t, 220), "temi": parole[:5]})
    return out[:10]


# ------------------------------------------------------------------ altre banche centrali
def leggi_banche() -> dict:
    fonti = {"BCE": "https://www.ecb.europa.eu/rss/press.html", "BoE": "https://www.bankofengland.co.uk/rss/news", "BoE_discorsi": "https://www.bankofengland.co.uk/rss/speeches",
             "BoJ": "https://www.boj.or.jp/en/rss/whatsnew.xml"}
    utile = re.compile(r"monetary policy|interest rate|bank rate|speech|minutes|interview|statement|inflation|outlook|summary of opinions|rate |remarks|press conference|"
                       r"Lagarde|Bailey|Ueda|governor|core cpi|tankan|intervention", re.I)
    out, giu = {}, 0
    for k, u in fonti.items():
        try:
            r = [{"ora": x["ora"], "titolo": x["titolo"]} for x in parse_rss(get(u).content, 60) if utile.search(x["titolo"])]
            out.setdefault(k.split("_")[0], []).extend(r[:8])
        except Exception:
            giu += 1
    if giu == len(fonti):
        raise ValueError("banche centrali: nessun feed")
    return {k: sorted(v, key=lambda x: x["ora"], reverse=True)[:6] for k, v in out.items()}


ECB2 = "https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y"
JGB = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"
EXR = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD+JPY+GBP.EUR.SP00.A"


def leggi_tassi_ufficiali() -> dict:
    """Tassi a 2 anni e cambi dalla fonte ufficiale: servono a controllare i numeri dal vivo. Basta che ne risponda una."""
    da = (date.today() - timedelta(days=25)).isoformat()

    def euro():
        t = pd.read_csv(io.StringIO(get(ECB2, params={"format": "csvdata", "startPeriod": da}, timeout=35).text))
        return {"data": str(t["TIME_PERIOD"].iloc[-1]), "v": round(float(t["OBS_VALUE"].iloc[-1]), 3)}

    def cambi():
        e = pd.read_csv(io.StringIO(get(EXR, params={"format": "csvdata", "startPeriod": da}, timeout=35).text))
        p = e.pivot_table(index="TIME_PERIOD", columns="CURRENCY", values="OBS_VALUE", aggfunc="last").dropna()
        u = p.iloc[-1]
        return {"data": str(p.index[-1]), "eurusd": round(float(u["USD"]), 5), "gbpusd": round(float(u["USD"] / u["GBP"]), 5), "usdjpy": round(float(u["JPY"] / u["USD"]), 3)}
    out: dict = {}
    for n, fn in (("giappone_2a", lambda: parse_jgb(get(JGB).content.decode("utf-8", "replace"))), ("cambi_bce", cambi), ("area_euro_2a", euro)):
        try:
            out[n] = fn()
        except Exception:
            continue
    return out


def parse_jgb(testo: str) -> dict:
    v = None
    for r in csv.reader(io.StringIO(testo)):
        if len(r) > 10 and re.match(r"\d{4}/\d{1,2}/\d{1,2}", r[0]) and num(r[2]) is not None:
            v = {"data": datetime.strptime(r[0], "%Y/%m/%d").date().isoformat(), "v": num(r[2]), "v10": num(r[10])}
    if not v:
        raise ValueError("Giappone: nessuna riga")
    return v


# ------------------------------------------------------------------ calendario lungo e aste
USCITE = {10: "Inflazione CPI", 50: "Lavoro (NFP)", 46: "Prezzi alla produzione PPI", 9: "Vendite al dettaglio", 54: "Inflazione PCE", 53: "PIL"}


def leggi_uscite(chiave: str, giorni: int = 45) -> list[dict]:
    """Date ufficiali delle prossime uscite americane (il calendario di ForexFactory copre solo la settimana)."""
    if not chiave:
        raise ValueError("manca la chiave FRED")
    oggi = date.today()
    out = []
    for i, n in USCITE.items():
        r = get("https://api.stlouisfed.org/fred/release/dates", params={"release_id": i, "api_key": chiave, "file_type": "json", "include_release_dates_with_no_data": "true",
                                                                       "sort_order": "asc", "realtime_start": oggi.isoformat(), "realtime_end": "9999-12-31", "limit": 6})
        out += [{"data": x["date"], "evento": n} for x in r.json().get("release_dates", []) if oggi.isoformat() <= x["date"] <= (oggi + timedelta(days=giorni)).isoformat()]
    return sorted(out, key=lambda x: x["data"])


ASTE = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/upcoming_auctions"


def leggi_aste() -> dict:
    """Le prossime aste annunciate. A volte non ce n'e' nessuna di titoli lunghi: non e' un errore."""
    r = get(ASTE, params={"filter": f"auction_date:gte:{date.today().isoformat()}", "sort": "auction_date", "page[size]": 60}).json()
    if not isinstance(r.get("data"), list):
        raise ValueError("aste: risposta diversa dal solito")
    return {"elenco": parse_aste(r["data"], date.today())}


def parse_aste(righe: list[dict], oggi: date) -> list[dict]:
    """Solo i titoli lunghi: sono quelli che muovono tassi e oro."""
    out = []
    for r in righe:
        if r.get("security_type") in ("Note", "Bond", "TIPS", "TIPS Note") and str(r.get("auction_date", "")) >= oggi.isoformat():
            imp = num(r.get("offering_amt"))
            out.append({"data": r["auction_date"], "titolo": f"{r.get('security_term', '')} {r.get('security_type', '')}".strip(), "miliardi": round(imp / (1e9 if imp > 1e6 else 1), 1) if imp else None})
    return out[:12]
