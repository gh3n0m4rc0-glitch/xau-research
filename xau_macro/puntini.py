"""Unire i puntini: combinazioni di misure lette insieme, con quello che e' successo le altre volte.

Funziona su una tabella giornaliera (una riga per giorno lavorativo, una colonna per misura) e usa solo il passato
di ogni riga. Le stesse funzioni servono dal vivo e per contare i casi storici (puntini_storia.json), cosi' i conti
del passato valgono davvero per la regola che si legge oggi.

Esame 2005-2026 (23 dic 2026): nessuna di queste combinazioni anticipa il verso in modo affidabile. Servono a capire
che cosa sta succedendo e, alcune, quanto si muovera' il mercato. Peso zero nei bot.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

STORIA = Path(__file__).with_name("puntini_storia.json")
NOMI = {"xau": "oro", "nas": "Nasdaq", "dow": "Dow", "spx": "S&P 500", "eur": "euro", "gbp": "sterlina", "jpy": "dollaro contro yen"}
ARTICOLI = {"oro": "l'oro", "Nasdaq": "il Nasdaq", "Dow": "il Dow", "S&P 500": "l'S&P 500", "euro": "l'euro", "sterlina": "la sterlina", "dollaro contro yen": "il dollaro contro yen"}
MERCATI = {"XAUUSD": "xau", "US100": "nas", "US30": "dow", "EURUSD": "eur", "GBPUSD": "gbp", "USDJPY": "jpy"}
COLONNE = ("xau", "nas", "spx", "dow", "eur", "gbp", "jpy", "y2", "y10", "ry", "be", "vix", "vix3m", "gvz", "baa", "ofr",
           "ofr_credito", "nfci", "liq", "dix", "gex", "de2", "jp2", "gb2", "gpr", "tp")
RITARDO = {"baa": 1, "ofr": 2, "ofr_credito": 2, "gpr": 1, "tp": 3}   # giorni lavorativi prima che il dato sia pubblico


def _z(x: pd.Series, n: int = 504) -> pd.Series:
    r = x.rolling(n, min_periods=200)
    return ((x - r.mean()) / r.std()).clip(-4, 4)


def misure(g: pd.DataFrame) -> pd.DataFrame:
    """Variazioni e livelli in unita' normali (0 = come al solito, 1 = una deviazione standard sugli ultimi due anni)."""
    g = g.reindex(columns=COLONNE).astype(float)
    for c, k in RITARDO.items():
        g[c] = g[c].shift(k)
    f = pd.DataFrame(index=g.index)
    lg = np.log(g[["xau", "nas", "spx", "dow", "eur", "gbp", "jpy", "vix", "gvz"]].where(lambda x: x > 0))
    dol = -.576 * lg.eur.diff() - .119 * lg.gbp.diff() + .136 * lg.jpy.diff()
    for m in ("xau", "nas", "spx", "dow", "eur", "gbp", "jpy"):
        for k in (5, 20):
            f[f"{m}_{k}"] = _z(lg[m].diff(k))
        f[f"{m}_max"] = lg[m] - lg[m].rolling(252, min_periods=120).max()
    f["dol_5"], f["dol_20"] = _z(dol.rolling(5).sum()), _z(dol.rolling(20).sum())
    f["vix_5"], f["gvz_5"] = _z(lg.vix.diff(5)), _z(lg.gvz.diff(5))
    for c in ("ry", "be", "y2", "baa", "ofr", "ofr_credito", "nfci", "tp"):
        for k in (5, 20):
            f[f"{c}_{k}"] = _z(g[c].diff(k))
    f["curva_vix"] = g.vix / g.vix3m
    f["gpr_20"] = _z(np.log(g.gpr.rolling(5).mean()).diff(20))
    f["liq_65"] = _z(g.liq.diff(65))
    f["dix"], f["gex"] = _z(g.dix.rolling(5).mean()), g.gex
    f["gex_pct"] = g.gex.rolling(504, min_periods=200).rank(pct=True)
    for c in ("de2", "jp2", "gb2"):
        f[f"diff_{c}_20"] = _z((g.y2 - g[c]).diff(20))
    return f


# id, mercato, condizione, titolo, cosa vuol dire
REGOLE: list[tuple] = [
    ("oro_compratori", "xau", lambda f: (f.xau_5 > .3) & (f.ry_5 > .3) & (f.dol_5 > .3),
     "L'oro sale anche se tassi reali e dollaro salgono",
     "Di solito quei due lo spingono giu': qualcuno compra per altri motivi (banche centrali, paura, Asia)."),
    ("oro_venditori", "xau", lambda f: (f.xau_5 < -.3) & (f.ry_5 < -.3) & (f.dol_5 < -.3),
     "L'oro scende anche se tassi reali e dollaro scendono",
     "Tassi e dollaro lo aiuterebbero: chi vende lo fa per altri motivi (prese di profitto, bisogno di soldi)."),
    ("oro_vendite_forzate", "xau", lambda f: (f.xau_5 < -.5) & (f.nas_5 < -.7) & (f.vix_5 > .7),
     "Oro giu' insieme alle borse con la paura che sale",
     "E' il quadro delle vendite forzate: si vende quello che si puo' per coprire le perdite."),
    ("oro_rifugio", "xau", lambda f: (f.xau_5 > .5) & (f.nas_5 < -.7) & (f.vix_5 > .7),
     "Oro su mentre le borse scendono e la paura sale",
     "L'oro sta facendo da rifugio."),
    ("oro_paura_sua", "xau", lambda f: (f.gvz_5 > .7) & (f.vix_5 < -.3),
     "Sale la paura sull'oro ma non quella sulle borse",
     "Le opzioni si aspettano movimenti dell'oro per un motivo tutto suo."),
    ("oro_sfiducia_debito", "xau", lambda f: (f.tp_20 > .7) & (f.dol_20 < -.5),
     "Chi presta soldi agli USA chiede di piu' e il dollaro scende",
     "E' il segno della sfiducia nel debito americano: storicamente se ne parla come amico dell'oro."),
    ("oro_guerra_fermo", "xau", lambda f: (f.gpr_20 > 1.2) & (f.xau_5.abs() < .4),
     "Picco di notizie di guerra ma l'oro non si muove",
     "Il mercato aveva gia' messo in conto il rischio, oppure non ci crede."),
    ("borse_credito", "nas", lambda f: (f.nas_max > -.02) & (f.baa_20 > .7),
     "Nasdaq ai massimi mentre il credito peggiora",
     "Chi presta alle aziende si fida meno di chi compra le azioni: uno dei due sbaglia."),
    ("borse_stress", "nas", lambda f: (f.nas_max > -.02) & (f.ofr_20 > .7),
     "Nasdaq ai massimi mentre lo stress finanziario sale",
     "Sotto la superficie qualcosa si tende, i prezzi non lo mostrano ancora."),
    ("nas_calo_vero", "nas", lambda f: (f.nas_5 < -1) & (f.ofr_credito_5 > 1),
     "Nasdaq giu' e anche il credito peggiora",
     "Il calo non e' solo prese di profitto: anche chi presta soldi si preoccupa."),
    ("nas_calo_solo", "nas", lambda f: (f.nas_5 < -1) & (f.ofr_credito_5 < .2),
     "Nasdaq giu' ma credito e stress sono tranquilli",
     "Il calo resta dentro la borsa, il resto del sistema non si spaventa."),
    ("liq_giu_massimi", "nas", lambda f: (f.liq_65 < -.7) & (f.nas_max > -.02),
     "Nasdaq ai massimi mentre i soldi nel sistema calano",
     "La Fed e il Tesoro tolgono liquidita': il rialzo si regge su altro (utili, attese, entusiasmo)."),
    ("liq_su_calo", "nas", lambda f: (f.liq_65 > .7) & (f.nas_max < -.05),
     "Nasdaq sotto i massimi mentre i soldi nel sistema crescono",
     "Arriva liquidita' durante una discesa."),
    ("condizioni_strette", "nas", lambda f: f.nfci_20 > 1,
     "Le condizioni finanziarie si stringono in fretta",
     "Prestiti, credito e mercati diventano piu' cari tutti insieme."),
    ("nascosti_comprano", "spx", lambda f: (f.dix > .7) & (f.spx_5 < -.5),
     "La borsa scende ma fuori borsa si compra",
     "Negli scambi fuori borsa la quota di acquisti e' alta: qualcuno di grosso raccoglie."),
    ("nascosti_vendono", "spx", lambda f: (f.dix < -.7) & (f.spx_5 > .5),
     "La borsa sale ma fuori borsa si compra poco",
     "I grossi non inseguono il rialzo."),
    ("ammortizzatore_via", "spx", lambda f: f.gex_pct < .1,
     "Le opzioni non frenano piu' la borsa",
     "Chi vende opzioni deve inseguire il prezzo invece di frenarlo: i movimenti si allargano nei due versi."),
    ("ammortizzatore_forte", "spx", lambda f: f.gex_pct > .9,
     "Le opzioni frenano la borsa",
     "Chi vende opzioni compra i cali e vende i rialzi: giornate piu' strette."),
    ("paura_adesso", "nas", lambda f: f.curva_vix > 1,
     "La paura a un mese costa piu' di quella a tre mesi",
     "Succede quando il mercato ha paura adesso: movimenti larghi nei giorni dopo."),
    ("yen_contro_tassi_su", "jpy", lambda f: (f.jpy_20 > .5) & (f.diff_jp2_20 < -.5),
     "Dollaro-yen su anche se la differenza dei tassi scende",
     "I tassi direbbero il contrario: lo tengono su i soldi presi in prestito in yen."),
    ("yen_contro_tassi_giu", "jpy", lambda f: (f.jpy_20 < -.5) & (f.diff_jp2_20 > .5),
     "Dollaro-yen giu' anche se la differenza dei tassi sale",
     "I tassi direbbero il contrario: qualcuno compra yen per paura o per un intervento."),
    ("euro_contro_tassi_su", "eur", lambda f: (f.eur_20 > .5) & (f.diff_de2_20 > .5),
     "Euro su anche se i tassi USA salgono piu' di quelli europei",
     "I tassi direbbero il contrario: pesa la fiducia nel dollaro, non il rendimento."),
    ("euro_contro_tassi_giu", "eur", lambda f: (f.eur_20 < -.5) & (f.diff_de2_20 < -.5),
     "Euro giu' anche se i tassi USA scendono piu' di quelli europei",
     "I tassi direbbero il contrario: pesa la paura o la debolezza europea."),
    ("sterlina_contro_tassi_su", "gbp", lambda f: (f.gbp_20 > .5) & (f.diff_gb2_20 > .5),
     "Sterlina su anche se i tassi USA salgono piu' di quelli inglesi",
     "I tassi direbbero il contrario."),
    ("sterlina_contro_tassi_giu", "gbp", lambda f: (f.gbp_20 < -.5) & (f.diff_gb2_20 < -.5),
     "Sterlina giu' anche se i tassi USA scendono piu' di quelli inglesi",
     "I tassi direbbero il contrario: di solito e' sfiducia nei conti inglesi."),
]


def attivi(f: pd.DataFrame) -> pd.DataFrame:
    """Una colonna vera/falsa per regola; dove manca un dato la regola e' falsa."""
    return pd.DataFrame({r[0]: r[2](f).fillna(False).astype(bool) for r in REGOLE}, index=f.index)


def carica_storia(path: Path = STORIA) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def frase_storica(s: dict | None, nome: str) -> str:
    if not s or s.get("volte", 0) < 10:
        return "Pochi casi nel passato per dire altro."
    amp = s["ampiezza_5g"]
    a = "movimenti piu' larghi del solito" if amp >= 1.15 else "movimenti piu' stretti del solito" if amp <= .87 else "movimenti come al solito"
    v = f"dopo 5 giorni {ARTICOLI.get(nome, nome)} era piu' in alto {s['su_5g']} volte su 100 (di solito {s['su_5g_normale']})"
    fine = "nessun vantaggio sul verso" if abs(s.get("t_max", 0)) < 3 else "un indizio sul verso, da confermare"
    return f"{s['volte']} volte dal {s['dal']}: {v}, {a}. {fine[0].upper() + fine[1:]}."


def leggi(g: pd.DataFrame, storia: dict | None = None) -> list[dict]:
    """Le combinazioni accese oggi, da quanti giorni, con i casi del passato."""
    storia = carica_storia() if storia is None else storia
    a = attivi(misure(g))
    if a.empty:
        return []
    out = []
    for rid, m, _, titolo, senso in REGOLE:
        c = a[rid].values
        if not c[-1]:
            continue
        spenti = np.flatnonzero(~c)
        giorni = len(c) - 1 - (int(spenti[-1]) if len(spenti) else -1)
        s = storia.get(rid)
        out.append({"id": rid, "mercato": NOMI[m], "titolo": titolo, "senso": senso, "da_giorni": giorni,
                    "storia": frase_storica(s, NOMI[m]), "numeri": s or {}})
    return out


def ultimi(g: pd.DataFrame, giorni: int = 90, quanti: int = 6) -> list[dict]:
    """Gli ultimi puntini che si sono accesi e poi spenti, e cosa ha fatto davvero il mercato nei 5 giorni dopo."""
    a = attivi(misure(g))
    out = []
    for rid, m, _, titolo, _s in REGOLE:
        c, p = a[rid].values, g[m]
        for i in range(max(1, len(c) - giorni), len(c)):
            if not c[i] or c[i - 1] or c[-1] and c[i:].all():          # solo il primo giorno; quelli ancora accesi stanno gia' in `leggi`
                continue
            j = i + 5
            out.append({"id": rid, "mercato": NOMI[m], "titolo": titolo, "acceso": a.index[i].strftime("%Y-%m-%d"),
                        "dopo_5g_pct": round(float(100 * (p.iloc[j] / p.iloc[i] - 1)), 2) if j < len(p) and p.iloc[i] == p.iloc[i] and p.iloc[j] == p.iloc[j] else None})
    out.sort(key=lambda x: x["acceso"], reverse=True)
    visti, uno = set(), []
    for x in out:                                                      # di ogni regola solo l'ultima volta
        if x["id"] not in visti:
            visti.add(x["id"])
            uno.append(x)
    return uno[:quanti]


# ------------------------------------------------------------------ perche' si e' mosso
SPINTE = {
    "xau": {"dollaro": "dol", "tassi reali": "ry", "inflazione attesa": "be", "paura in borsa": "vix"},
    "eur": {"differenza dei tassi": "d_de2", "borse": "spx", "paura in borsa": "vix", "oro": "xau"},
    "gbp": {"differenza dei tassi": "d_gb2", "borse": "spx", "euro": "eur", "paura in borsa": "vix"},
    "jpy": {"differenza dei tassi": "d_jp2", "tassi USA a 10 anni": "y10", "borse": "spx", "paura in borsa": "vix"},
    "nas": {"paura in borsa": "vix", "tassi USA a 2 anni": "y2", "tassi USA a 10 anni": "y10"},
    "dow": {"paura in borsa": "vix", "tassi USA a 2 anni": "y2", "tassi USA a 10 anni": "y10"},
}


def _spinte_giornaliere(g: pd.DataFrame) -> pd.DataFrame:
    g = g.reindex(columns=COLONNE).astype(float)
    d = pd.DataFrame(index=g.index)
    for c in ("xau", "nas", "dow", "spx", "eur", "gbp", "jpy", "vix"):
        d[c] = 100 * np.log(g[c].where(g[c] > 0)).diff()
    for c in ("ry", "be", "y2", "y10"):
        d[c] = 100 * g[c].diff()
    for c in ("de2", "gb2", "jp2"):
        d["d_" + c] = 100 * (g.y2 - g[c]).diff()
    d["dol"] = (-.576 * d.eur - .119 * d.gbp + .136 * d.jpy) / .831
    return d


def spiega(g: pd.DataFrame, giorni: int = 5, finestra: int = 252) -> dict[str, dict]:
    """Quanto dell'ultimo movimento viene da ogni spinta (regressione sull'ultimo anno, esclusi i giorni spiegati)."""
    d = _spinte_giornaliere(g)
    out = {}
    for m, sp in SPINTE.items():
        cols = [c for c in sp.values() if d[c].tail(finestra).notna().mean() > .8 and d[c].tail(finestra).std() > 1e-9]
        x, y = d[cols].fillna(0.0), d[m]
        prima = slice(-finestra - giorni, -giorni)
        ok = y.iloc[prima].notna()
        if len(cols) < 2 or ok.sum() < 120 or y.tail(giorni).isna().all():
            continue
        a = np.c_[np.ones(int(ok.sum())), x.iloc[prima][ok].values]
        yy = y.iloc[prima][ok].values
        scala = np.r_[0, a[:, 1:].std(axis=0) ** 2 * len(a) * .02]
        b = np.linalg.solve(a.T @ a + np.diag(scala), a.T @ yy)
        r2 = 1 - (yy - a @ b).var() / yy.var()
        ult = x.tail(giorni).sum().values * b[1:]
        tot = float(y.tail(giorni).sum())
        resto = tot - float(ult.sum())
        nomi = {v: k for k, v in sp.items()}
        parti = sorted(({"spinta": nomi[c], "su": bool(z > 0), "punti": round(float(v), 2)} for c, v, z in zip(cols, ult, x.tail(giorni).sum().values)), key=lambda p: -abs(p["punti"]))
        solito = float(y.iloc[prima].std() * giorni ** .5 * max(.1, 1 - r2) ** .5)
        out[m] = {"giorni": giorni, "movimento": round(tot, 2), "da": parti, "non_spiegato": round(resto, 2),
                  "quota_spiegata_di_solito": round(float(r2), 2), "strano": bool(abs(resto) > 1.6 * solito), "testo": _testo(m, tot, parti, resto, solito, giorni, float(r2))}
    return out


def _it(x: float) -> str:
    return f"{x:+.1f}".replace(".", ",")


DA = {"dollaro": "dal dollaro", "tassi reali": "dai tassi reali", "inflazione attesa": "dall'inflazione attesa", "paura in borsa": "dalla paura in borsa", "differenza dei tassi": "dalla differenza dei tassi",
      "borse": "dalle borse", "oro": "dall'oro", "euro": "dall'euro", "tassi USA a 10 anni": "dai tassi USA a 10 anni", "tassi USA a 2 anni": "dai tassi USA a 2 anni"}


def _testo(m: str, tot: float, parti: list[dict], resto: float, solito: float, giorni: int, r2: float) -> str:
    nome = f"{NOMI[m][0].upper() + NOMI[m][1:]} {_it(tot)}% in {giorni} giorni"
    if r2 < .25:
        return f"{nome}: tassi, dollaro e borse di solito spiegano poco dei suoi movimenti ({round(100 * max(0.0, r2))}%), si muove per conto suo."
    forti = [f"{_it(p['punti'])} {DA[p['spinta']]} {'su' if p['su'] else 'giu' + chr(39)}" for p in parti if abs(p["punti"]) >= .1][:3]
    fine = f"{_it(resto)} non si spiega con le solite cause" if abs(resto) > 1.6 * solito else f"{_it(resto)} da altro"
    return f"{nome}: " + ", ".join(forti + [fine]) + "."
