"""Storici delle fonti nuove, compatti: servono al servizio come termine di paragone (percentili) e alle prove."""
import io, json, os, re, sys, time, concurrent.futures as cf
import pandas as pd, requests
sys.path.insert(0, ".")
from xau_macro import sources
UA = {"User-Agent": "Mozilla/5.0 (macro-data-service)", "Accept": "*/*"}
os.makedirs("prove/dati", exist_ok=True); os.makedirs("prove/campioni", exist_ok=True)
esito = {}
def get(u, **k):
    r = requests.get(u, headers=UA, timeout=k.pop("timeout", 60), **k); r.raise_for_status(); return r
def salva(n, f):
    t = time.time()
    try:
        x = f(); esito[n] = [str(x), round(time.time() - t, 1)]
    except Exception as e:
        esito[n] = ["ERR " + type(e).__name__ + " " + re.sub(r"api_key=\w+", "api_key=***", str(e))[:160], round(time.time() - t, 1)]
    print(n, esito[n], flush=True)
def w(n, df, **k):
    df.to_csv(f"prove/dati/{n}.csv.xz", **k); return f"{len(df)} righe, {df.index[0]} -> {df.index[-1]}"
def testo(n, u):
    def f():
        t = get(u).text; open(f"prove/dati/{n}.csv", "w").write(t); return len(t)
    return f
def gpr():
    d = pd.read_excel(io.BytesIO(get("https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls").content))
    c = [x for x in d.columns if x in ("date", "GPRD", "GPRD_ACT", "GPRD_THREAT")]
    return w("gpr", d[c].set_index("date"))
def epu():
    d = pd.read_csv(io.StringIO(get("https://www.policyuncertainty.com/media/All_Daily_Policy_Data.csv").text))
    d.index = pd.to_datetime(d[["year", "month", "day"]]); return w("epu", d[["daily_policy_index"]])
def sf():
    x = pd.read_excel(io.BytesIO(get("https://www.frbsf.org/wp-content/uploads/news_sentiment_data.xlsx").content), sheet_name=None)
    n = [k for k in x if "data" in k.lower()] or list(x); d = x[n[-1]]; return w("sf_sentiment", d.set_index(d.columns[0])) + " fogli " + str(list(x))
def tga():
    base = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"
    out = []
    for p in range(1, 4):
        j = get(base, params={"fields": "record_date,account_type,close_today_bal,open_today_bal", "sort": "record_date", "page[size]": 10000, "page[number]": p}).json()["data"]
        out += j
        if len(j) < 10000: break
    return w("tga", pd.DataFrame(out).set_index("record_date"))
def soma():
    d = pd.DataFrame(get("https://markets.newyorkfed.org/api/soma/summary.json").json()["soma"]["summary"]); return w("soma", d.set_index("asOfDate")[["total"]])
FRED = ("GVZCLS OVXCLS VXNCLS VXDCLS VIXCLS VXVCLS WALCL WTREGEN RRPONTSYD SOFR DFF DGS3MO DGS1 DGS2 DGS5 DGS10 DGS30 DFII10 DFII5 T10YIE T5YIFR BAMLH0A0HYM2 BAMLC0A0CM "
        "BAA10Y STLFSI4 NFCI ANFCI ICSA CCSA WEI GDPNOW DTWEXBGS DEXJPUS DEXUSEU DEXUSUK DEXCHUS DCOILWTICO DCOILBRENTEU SP500 NASDAQ100 NASDAQCOM DJIA THREEFYTP10 "
        "SOFR30DAYAVG IORB WRESBAL MMMFFAQ027S RRPONTTLD TOTRESNS DPCREDIT H41RESPPALDKNWW SWPT WLCFLPCL IRSTCI01JPM156N SAHMREALTIME").split()
def fred(s):
    x = sources.fetch_fred(s, "1998-01-01"); x.to_frame(s).to_csv(f"prove/dati/fred_{s}.csv"); return f"{len(x)} {x.index[0].date()} -> {x.index[-1].date()}"
def jgb():
    t = get("https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/historical/jgbcme_all.csv").text; open("prove/dati/jgb.csv", "w").write(t); return len(t)
def ecb2():
    t = get("https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y?format=csvdata", timeout=120).text
    d = pd.read_csv(io.StringIO(t)); return w("ecb2y", d.set_index("TIME_PERIOD")[["OBS_VALUE"]])
def mpt():
    t = get("https://www.atlantafed.org/research-and-data/data/market-probability-tracker").text
    l = sorted(set(re.findall(r'["\'(]([^"\'()\s]+\.(?:csv|xlsx|xls|json)[^"\'()\s]*)', t))); return l[:20]
def link(u):
    def f():
        t = get(u).text; return sorted(set(re.findall(r'["\'(]([^"\'()\s]+\.(?:csv|xlsx|xls|txt)[^"\'()\s]*)', t)))[:14]
    return f
def campione(n, u, k=60000):
    def f():
        r = get(u); open(f"prove/campioni/{n}", "wb").write(r.content[:k]); return len(r.content)
    return f
def dataverse():
    j = get("https://dataverse.harvard.edu/api/datasets/:persistentId/?persistentId=doi:10.7910/DVN/VH6GVH").json()
    return [(f["dataFile"]["filename"], f["dataFile"]["filesize"], f["dataFile"]["id"]) for f in j["data"]["latestVersion"]["files"]][:60]
lavori = {"dix": testo("dix", "https://squeezemetrics.com/monitor/static/DIX.csv"), "ofr_fsi": testo("ofr_fsi", "https://www.financialresearch.gov/financial-stress-index/data/fsi.csv"),
 "gpr": gpr, "epu": epu, "sf": sf, "tga": tga, "soma": soma, "jgb": jgb, "ecb2": ecb2, "mpt": mpt,
 "link_naaim": link("https://www.naaim.org/programs/naaim-exposure-index/"), "link_margin": link("https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics"),
 "link_ads": link("https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/ads"), "link_mof": link("https://www.mof.go.jp/english/policy/international_policy/reference/feio/index.html"),
 "link_nowcast": link("https://www.newyorkfed.org/research/policy/nowcast"), "link_gld": link("https://www.spdrgoldshares.com/"), "link_gdpnow": link("https://www.atlantafed.org/cqer/research/gdpnow"),
 "dataverse": dataverse,
 "c_oi_robots": campione("openinsider_robots.txt", "http://openinsider.com/robots.txt"), "c_oi": campione("openinsider.html", "http://openinsider.com/latest-cluster-buys", 40000), "c_oi_charts": campione("openinsider_charts.html", "http://openinsider.com/charts"),
 "c_dix_robots": campione("squeeze_robots.txt", "https://squeezemetrics.com/robots.txt"), "c_truth_robots": campione("truth_robots.txt", "https://trumpstruth.org/robots.txt"),
 "c_truth": campione("truth.xml", "https://trumpstruth.org/feed", 25000), "c_wh": campione("wh.xml", "https://www.whitehouse.gov/presidential-actions/feed/", 25000),
 "c_kalshi_fed": campione("kalshi_fed.json", "https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXFEDDECISION&status=open&limit=200", 400000),
 "c_kalshi_rec": campione("kalshi_rec.json", "https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXRECSSNBER&status=open&limit=20", 60000),
 "c_kalshi_series": campione("kalshi_series.json", "https://api.elections.kalshi.com/trade-api/v2/series?category=Economics", 900000),
 "c_poly": campione("poly.json", "https://gamma-api.polymarket.com/events?limit=60&active=true&closed=false&order=volume24hr&ascending=false&tag_slug=economy", 900000),
 "c_poly_geo": campione("poly_geo.json", "https://gamma-api.polymarket.com/events?limit=30&active=true&closed=false&order=volume24hr&ascending=false&tag_slug=geopolitics", 900000),
 "c_fedreg": campione("fedreg.json", "https://www.federalregister.gov/api/v1/documents.json?conditions[term]=tariff&conditions[type][]=PRESDOCU&order=newest&per_page=10"),
 "c_boj": campione("boj.xml", "https://www.boj.or.jp/en/rss/whatsnew.xml"), "c_boe": campione("boe.xml", "https://www.bankofengland.co.uk/rss/news"),
 "c_mof": campione("mof.html", "https://www.mof.go.jp/english/policy/international_policy/reference/feio/index.html"),
 "finra_2010": lambda: len(get("https://cdn.finra.org/equity/regsho/daily/CNMSshvol20100315.txt").content), "finra_2014": lambda: len(get("https://cdn.finra.org/equity/regsho/daily/CNMSshvol20140317.txt").content),
 "finra_2018": lambda: len(get("https://cdn.finra.org/equity/regsho/daily/CNMSshvol20180606.txt").content), "finra_2018b": lambda: len(get("https://cdn.finra.org/equity/regsho/daily/CNMSshvol20180810.txt").content)}
with cf.ThreadPoolExecutor(6) as ex:
    list(ex.map(lambda kv: salva(*kv), lavori.items()))
for s in FRED: salva("fred_" + s, lambda s=s: fred(s))
json.dump(esito, open("prove/storici.json", "w"), ensure_ascii=False, indent=1)
