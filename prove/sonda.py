"""Sonda delle fonti: chi risponde al computer di GitHub, con che cosa. Solo lettura, una richiesta per fonte."""
import json, sys, time, concurrent.futures as cf
import requests
UA = {"User-Agent": "Mozilla/5.0 (macro-data-service)", "Accept": "*/*"}
SRC = {
 # strada della Fed e soldi nel sistema
 "atlanta_mpt_hist": "https://www.atlantafed.org/-/media/documents/cenfis/market-probability-tracker/mpt_histdata.csv",
 "atlanta_mpt_page": "https://www.atlantafed.org/research-and-data/data/market-probability-tracker",
 "atlanta_gdpnow": "https://www.atlantafed.org/cqer/research/gdpnow",
 "nyfed_rates": "https://markets.newyorkfed.org/api/rates/all/latest.json",
 "nyfed_rrp": "https://markets.newyorkfed.org/api/rp/reverserepo/propositions/search.json?startDate=2026-12-01",
 "nyfed_repo": "https://markets.newyorkfed.org/api/rp/all/all/results/last/10.json",
 "nyfed_swaps": "https://markets.newyorkfed.org/api/fxs/usdollar/last/10.json",
 "nyfed_soma": "https://markets.newyorkfed.org/api/soma/summary.json",
 "nyfed_pd": "https://markets.newyorkfed.org/api/pd/latest/SBN2024.json",
 "tga": "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance?sort=-record_date&page[size]=8",
 "ofr_fsi": "https://www.financialresearch.gov/financial-stress-index/data/fsi.csv",
 "ofr_stfm": "https://data.financialresearch.gov/v1/series/timeseries?mnemonic=REPO-TRI_AR_OO-P&start_date=2026-12-01",
 # chi compra e chi vende
 "sec_current4": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=4&company=&dateb=&owner=include&count=40&output=atom",
 "sec_345_page": "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets",
 "sec_345_zip": "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/2026q3_form345.zip",
 "sec_dailyidx": "https://www.sec.gov/Archives/edgar/daily-index/2026/QTR4/",
 "openinsider": "http://openinsider.com/latest-cluster-buys",
 "openinsider_charts": "http://openinsider.com/charts",
 "dix": "https://squeezemetrics.com/monitor/static/DIX.csv",
 "finra_short": "https://cdn.finra.org/equity/regsho/daily/CNMSshvol20261222.txt",
 "finra_short_2020": "https://cdn.finra.org/equity/regsho/daily/CNMSshvol20200316.txt",
 "finra_margin": "https://www.finra.org/rules-guidance/key-topics/margin-accounts/margin-statistics",
 "cftc_tff": "https://publicreporting.cftc.gov/resource/gpe5-46if.json?$limit=2",
 "naaim": "https://www.naaim.org/programs/naaim-exposure-index/",
 "aaii": "https://www.aaii.com/files/surveys/sentiment.xls",
 "ishares_iau": "https://www.ishares.com/us/products/239561/ishares-gold-trust-fund/1467271812596.ajax?fileType=csv&fileName=IAU_holdings&dataType=fund",
 "spdr_gld": "https://www.spdrgoldshares.com/",
 "lbma_gold_pm": "https://prices.lbma.org.uk/json/gold_pm.json",
 "mof_intervento": "https://www.mof.go.jp/english/policy/international_policy/reference/feio/index.html",
 "mof_flussi": "https://www.mof.go.jp/english/policy/international_policy/reference/itn_transactions_in_securities/week.csv",
 # mercati delle previsioni
 "kalshi_fed": "https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXFEDDECISION&status=open&limit=20",
 "kalshi_fed2": "https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXFED&status=open&limit=20",
 "kalshi_rec": "https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXRECSSNBER&status=open&limit=20",
 "kalshi_cpi": "https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXCPI&status=open&limit=20",
 "polymarket": "https://gamma-api.polymarket.com/events?limit=20&active=true&closed=false&order=volume24hr&ascending=false",
 # politica, guerra, incertezza
 "gpr_daily": "https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls",
 "epu_daily": "https://www.policyuncertainty.com/media/All_Daily_Policy_Data.csv",
 "gdelt_last": "http://data.gdeltproject.org/gdeltv2/lastupdate.txt",
 "gdelt_gcs": "https://storage.googleapis.com/data.gdeltproject.org/gdeltv2/lastupdate.txt",
 "whitehouse": "https://www.whitehouse.gov/presidential-actions/feed/",
 "whitehouse_news": "https://www.whitehouse.gov/news/feed/",
 "fedreg_tariff": "https://www.federalregister.gov/api/v1/documents.json?conditions[term]=tariff&conditions[type][]=PRESDOCU&order=newest&per_page=5",
 "trumpstruth": "https://trumpstruth.org/feed",
 "ustr": "https://ustr.gov/about-us/policy-offices/press-office/press-releases",
 "treasury_press": "https://home.treasury.gov/news/press-releases",
 # banche centrali e uffici statistici, alla fonte
 "ecb_press": "https://www.ecb.europa.eu/rss/press.html",
 "ecb_yc2y": "https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y?format=csvdata&startPeriod=2026-12-01",
 "boe_news": "https://www.bankofengland.co.uk/rss/news",
 "boe_speeches": "https://www.bankofengland.co.uk/rss/speeches",
 "boj_new": "https://www.boj.or.jp/en/rss/whatsnew.xml",
 "jgb": "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv",
 "bls_rss": "https://www.bls.gov/feed/bls_latest.rss",
 "bea_rss": "https://apps.bea.gov/rss/rss.xml",
 "eia_rss": "https://www.eia.gov/rss/press_rss.xml",
 "opec_rss": "https://www.opec.org/opec_web/en/pressreleases.rss",
 "ff_cal": "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
 "ff_next": "https://nfs.faireconomy.media/ff_calendar_nextweek.json",
 "wgc": "https://www.gold.org/goldhub/data/monthly-central-bank-statistics",
 "cme_advisory": "https://www.cmegroup.com/notices/clearing.html",
 "vix_hist": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX3M_History.csv",
 "sf_newssent": "https://www.frbsf.org/wp-content/uploads/news_sentiment_data.xlsx",
 "sf_dailysent_page": "https://www.frbsf.org/research-and-insights/data-and-indicators/daily-news-sentiment-index/",
 "ads_index": "https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/ads",
 "nyfed_nowcast": "https://www.newyorkfed.org/research/policy/nowcast",
}
CNBC = ("@FF.1 @FF.2 @FF.3 @FF.6 @SR3.1 @SR3.2 @SR3.3 @SR3.4 @SQ.1 US1M US3M US6M US1Y US5Y US30Y DE2Y-DE DE10Y-DE GB2Y-GB GB10Y-GB JP2Y-JP JP10Y-JP "
        "IT10Y-IT .SPX .NDX .DJI .GDAXI .RUT .N225 .SSEC @NQ.1 @YM.1 @ES.1 .VIX3M .VIX9D .VIX6M .VVIX .MOVE .GVZ .VXN .OVX .SKEW EUR= GBP= JPY= CHF= AUD= CNH= "
        "HYG LQD KRE XLF TLT IEF SPY QQQ DIA GDX SLV IAU GLDM UUP XLU XLY XLP SMH NVDA BTC.CM= @NG.1 @BZ.1 @PL.1 @PA.1 XAU= XAG=").split()
YAHOO = ["^VIX3M", "^MOVE", "^GVZ", "^SKEW", "GC=F", "KRE", "ZQ=F", "SR3=F", "HYG"]
def one(item):
    k, u = item
    t = time.time()
    try:
        r = requests.get(u, headers=UA, timeout=40, stream=False)
        body = r.content
        txt = body[:900].decode("utf-8", "replace")
        end = body[-300:].decode("utf-8", "replace")
        return k, {"stato": r.status_code, "tipo": r.headers.get("content-type", ""), "byte": len(body), "sec": round(time.time() - t, 1), "url": r.url[:160], "inizio": txt, "fine": end}
    except Exception as e:
        return k, {"stato": "ERR", "err": type(e).__name__ + " " + str(e)[:140], "sec": round(time.time() - t, 1)}
out = {}
with cf.ThreadPoolExecutor(12) as ex:
    for k, v in ex.map(one, SRC.items()):
        out[k] = v
        print(k, v.get("stato"), v.get("byte"), v.get("err", ""))
sys.path.insert(0, ".")
from xau_macro import extra
q = {}
for i in range(0, len(CNBC), 25):
    try:
        r = extra._get(extra.CNBC_QUOTE, params={"symbols": "|".join(CNBC[i:i + 25]), "requestMethod": "itv", "noform": 1, "partnerId": 2, "fund": 1, "exthrs": 1, "output": "json"})
        for x in ((r.json().get("FormattedQuoteResult") or {}).get("FormattedQuote") or []):
            q[x.get("symbol")] = {a: x.get(a) for a in ("code", "name", "last", "previous_day_closing", "last_time")}
    except Exception as e:
        q[f"err{i}"] = str(e)[:120]
out["cnbc"] = q
y = {}
for s in YAHOO:
    try:
        z = extra.fetch_yahoo(s, "5d", "1d"); y[s] = [len(z), str(z.index[-1]), float(z.iloc[-1])]
    except Exception as e:
        y[s] = str(e)[:100]
    time.sleep(1)
out["yahoo"] = y
json.dump(out, open("prove/sonda.json", "w"), ensure_ascii=False, indent=1)
