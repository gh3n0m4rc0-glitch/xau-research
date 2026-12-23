"""FINRA (scambi fuori borsa, chi compra di nascosto) per i fondi che contano, MPT della Fed di Atlanta, ADS, margini. Poche richieste in parallelo."""
import io, json, re, sys, time, concurrent.futures as cf
import pandas as pd, requests
UA = {"User-Agent": "Mozilla/5.0 (macro-data-service)", "Accept": "*/*"}
S = set("GLD IAU GLDM SGOL GDX GDXJ NEM SLV SPY QQQ DIA IWM TQQQ SQQQ TLT IEF SHY HYG LQD UUP FXE FXY FXB EWG USO XLF KRE SMH NVDA AAPL MSFT VXX UVXY".split())
ses = requests.Session()
def giorno(d):
    for k in range(3):
        try:
            r = ses.get(f"https://cdn.finra.org/equity/regsho/daily/CNMSshvol{d:%Y%m%d}.txt", headers=UA, timeout=40)
            if r.status_code in (403, 404): return []
            r.raise_for_status(); break
        except Exception:
            time.sleep(2)
    else: return []
    out, ts, tv = [], 0.0, 0.0
    for l in r.text.splitlines()[1:]:
        p = l.split("|")
        if len(p) < 6: continue
        try: a, b = float(p[2]), float(p[4])
        except ValueError: continue
        ts += a; tv += b
        if p[1] in S: out.append((f"{d:%Y-%m-%d}", p[1], round(a), round(b)))
    out.append((f"{d:%Y-%m-%d}", "TUTTI", round(ts), round(tv))); return out
t0 = time.time(); R = []
with cf.ThreadPoolExecutor(4) as ex:
    for x in ex.map(giorno, pd.bdate_range("2018-08-01", "2026-12-22")): R += x
D = pd.DataFrame(R, columns="data simbolo short totale".split()); D.to_csv("prove/dati/finra.csv.xz", index=False); print("finra", len(D), D.data.nunique(), round(time.time() - t0))
def x(n, u):
    try:
        b = ses.get(u, headers=UA, timeout=90); b.raise_for_status(); f = pd.read_excel(io.BytesIO(b.content), sheet_name=None)
        for k, v in f.items(): print(n, k, v.shape, list(v.columns)[:9])
        k = max(f, key=lambda z: len(f[z])); f[k].to_csv(f"prove/dati/{n}.csv.xz", index=False)
    except Exception as e: print(n, "ERR", type(e).__name__, str(e)[:120])
x("mpt", "https://www.atlantafed.org/-/media/Project/Atlanta/FRBA/Documents/research-and-data/data/market-probability-tracker/mpt_histdata.xlsx")
x("margini", "https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx")
x("ads", "https://www.philadelphiafed.org/-/media/FRBP/Assets/Surveys-And-Data/ads/ADS_Index_Most_Current_Vintage.xlsx?sc_lang=en")
