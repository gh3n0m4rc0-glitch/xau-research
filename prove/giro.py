import sys,json,os,time,logging; sys.path.insert(0,'.'); logging.basicConfig(level=logging.INFO,format="%(message)s")
from datetime import datetime,timezone,date
from pathlib import Path
import requests
from xau_macro import quadro,fonti,sources
os.makedirs("prove/dati/barre",exist_ok=True)
def one(s,da):
    try:
        b=fonti.leggi_barre(s,date.fromisoformat(da),date.today()); open(f"prove/dati/barre/{s.strip('@.=')}.csv","w").write("giorno,h,l,c\n"+"".join(f"{k},{v[0]},{v[1]},{v[2]}\n" for k,v in b.items())); print("barre",s,len(b),next(iter(b),None),flush=True)
    except Exception as e: print("barre",s,type(e).__name__,getattr(getattr(e,'response',None),'status_code',''),flush=True)
for s in [".DJI",".NDX","GB2Y-GB","DE2Y-DE","JP2Y-JP","@GC.1","EUR=","GBP=","JPY=","GDX","GLD","HYG","LQD","IEF","KRE","SMH","US2Y","US10YTIP",".VXN",".GVZ",".MOVE","@SI.1","@HG.1",".DXY"]: one(s,"2005-01-01"); time.sleep(.6)
now=datetime.now(timezone.utc); out=Path("prove/out")
cal=sources.fetch_calendar("https://nfs.faireconomy.media/ff_calendar_thisweek.json")
q=quadro.run(out,now,sources.fetch_fred,cal,[],os.environ.get("FRED_API_KEY",""))
json.dump(q,open(out/"quadro.json","w"),ensure_ascii=False,indent=1)
print("secondi",q["secondi"]); print(json.dumps(q["fonti"],ensure_ascii=False)); print(q["sintesi"])
raw=fonti.get("https://naaim.org/programs/naaim-exposure-index/").text; i=raw.find("Exposure Index number"); open("prove/campioni/naaim.txt","w").write(fonti.pulito(raw,60000))
