import sys,json,os,time,logging,re; sys.path.insert(0,'.'); logging.basicConfig(level=logging.INFO,format="%(message)s")
from datetime import datetime,timezone,date
from pathlib import Path
from xau_macro import quadro,fonti,sources
def prendi(u,n):
    try: t=fonti.get(u,timeout=40).text; open("prove/campioni/"+n,"w").write(t); print(u,len(t),flush=True); return t
    except Exception as e: print(u,type(e).__name__,flush=True); return ""
prendi("http://openinsider.com/terms.txt","oi_terms.txt"); j=prendi("http://openinsider.com/js/highstock_instance.js","oi_chart.js")
try:
    b=fonti.leggi_barre("EUR=",date(2005,1,1),date.today()); open("prove/dati/barre/EUR.csv","w").write("giorno,h,l,c\n"+"".join(f"{k},{v[0]},{v[1]},{v[2]}\n" for k,v in b.items())); print("EUR",len(b))
except Exception as e: print("EUR",type(e).__name__)
out=Path("prove/out")
import shutil; shutil.rmtree(out,ignore_errors=True)
cal=sources.fetch_calendar("https://nfs.faireconomy.media/ff_calendar_thisweek.json"); json.dump(cal,open("prove/campioni/calendario.json","w"))
from xau_macro import service
tit=sources.fetch_headlines(service.load_config(None).get("news_feeds",[]))
for g in (1,2):
    now=datetime.now(timezone.utc); q=quadro.run(out,now,sources.fetch_fred,cal,tit,os.environ.get("FRED_API_KEY",""))
    json.dump(q,open(out/f"quadro{g}.json","w"),ensure_ascii=False,indent=1)
    print("giro",g,"secondi",q["secondi"],"guasti",q["pezzi_guasti"]); print(json.dumps(q["fonti"],ensure_ascii=False)); print(q["sintesi"]); time.sleep(5)
