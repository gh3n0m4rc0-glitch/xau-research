import requests,json,os,re,time
UA={"User-Agent":"Mozilla/5.0 (macro-data-service)"}; K=os.environ.get("FRED_API_KEY","")
def g(u,**k):
    try: r=requests.get(u,headers=UA,timeout=25,**k); return r
    except Exception as e: return type(e).__name__
def out(n,r,c=400): print("##",n,r if isinstance(r,str) else (r.status_code,len(r.content),r.text[:c].replace("\n"," ")),flush=True)
out("robots ts-api",g("https://ts-api.cnbc.com/robots.txt"))
for s in [".NDX","@GC.1","EUR=",".DJI"]:
    out("bars "+s,g(f"https://ts-api.cnbc.com/harmony/app/bars/{s}/1D/20260901000000/20261223000000/adjusted/EST5EDT.json"),700)
    out("chart "+s,g(f"https://ts-api.cnbc.com/harmony/app/charts/1Y.json?symbol={s}"),700)
    time.sleep(1)
q=g("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol",params={"symbols":".NDX|@GC.1|EUR=|XAU=|US2Y","requestMethod":"itv","noform":1,"partnerId":2,"fund":1,"exthrs":1,"output":"json"}); out("quote campi",q,6000)
D={}
for i,n in {10:"CPI",50:"NFP",46:"PPI",9:"Vendite",54:"PCE",53:"PIL",180:"Sussidi"}.items():
    v=[]
    for off in (0,):
        r=g("https://api.stlouisfed.org/fred/release/dates",params={"release_id":i,"api_key":K,"file_type":"json","include_release_dates_with_no_data":"true","limit":10000,"sort_order":"asc","realtime_start":"2005-01-01","realtime_end":"9999-12-31"})
        try: v=[x["date"] for x in r.json()["release_dates"]]
        except Exception as e: print("rel",i,type(e).__name__,r if isinstance(r,str) else r.status_code)
    D[n]=v; print("##",n,len(v),v[:2],v[-6:])
json.dump(D,open("prove/dati/uscite.json","w"))
F={}
for a in range(2006,2021):
    r=g(f"https://www.federalreserve.gov/monetarypolicy/fomchistorical{a}.htm"); F[a]="" if isinstance(r,str) else re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",r.text))[:60000]; time.sleep(.5)
r=g("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"); F["cal"]="" if isinstance(r,str) else re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",r.text))[:120000]
json.dump(F,open("prove/dati/fomc.json","w")); print("fomc",{k:len(v) for k,v in F.items()})
out("aste",g("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/upcoming_auctions?sort=auction_date&page[size]=20"),1500)
out("stooq",g("https://stooq.com/q/d/l/?s=xauusd&i=d&d1=20261101&d2=20261223"),300)
out("mpt pagina",g("https://www.atlantafed.org/research-and-data/data/market-probability-tracker"),200)
for u in ("https://www.cnbc.com/id/100003114/device/rss/rss.html","https://www.cnbc.com/id/20910258/device/rss/rss.html","https://feeds.bbci.co.uk/news/world/rss.xml","https://www.aljazeera.com/xml/rss/all.xml","https://feeds.marketwatch.com/marketwatch/topstories/","https://www.investing.com/rss/news_25.rss","https://www.ft.com/markets?format=rss","https://feeds.a.dj.com/rss/RSSMarketsMain.xml","https://www.forexlive.com/feed/news","https://investinglive.com/feed/news","https://www.imf.org/en/News/RSS?language=eng","https://www.bis.org/list/cbspeeches/index.rss","https://www.gold.org/rss.xml"): out(u,g(u),250)
