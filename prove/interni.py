"""Acquisti degli amministratori (Form 4) da OpenInsider: solo acquisti oltre 25.000 $, una richiesta ogni 2 secondi."""
import re, sys, time, html
import pandas as pd, requests
UA = {"User-Agent": "Mozilla/5.0 (macro-data-service)"}
URL = ("http://openinsider.com/screener?s=&o=&pl=&ph=&ll=&lh=&fd=-1&fdr={a}+-+{b}&td=0&tdr=&fdlyl=&fdlyh=&daysago=&{tipo}=1&vl={vl}&vh=&ocl=&och=&sic1=-1&sicl=100&sich=9999"
       "&isofficer=1&isdirector=1&grp=0&nfl=&nfh=&nil=&nih=&nol=&noh=&v2l=&v2h=&oc2l=&oc2h=&sortcol=0&cnt=1000&page={p}")
def righe(t):
    i = t.find('class="tinytable"', t.find("</thead><tbody></tbody>")); j = t.find("</table>", i); out = []
    for r in re.findall(r"<tr.*?</tr>", t[i:j], flags=re.S):
        c = [html.unescape(re.sub(r"<[^>]+>", "", x.rsplit("UnTip()\">", 1)[-1])).strip() for x in re.findall(r"<td.*?</td>", r, flags=re.S)]
        if len(c) >= 12: out.append(c[:13])
    return out
def f(d): return d.strftime("%m/%d/%Y").replace("/", "%2F")
tipo, vl, da, al, nome = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
R, t0 = [], time.time()
for m in pd.period_range(da, al, freq="M")[::-1]:
    a, b = m.start_time, m.end_time
    for p in range(1, 9):
        try: t = requests.get(URL.format(a=f(a), b=f(b), p=p, tipo=tipo, vl=vl), headers=UA, timeout=60); t.raise_for_status(); x = righe(t.text)
        except Exception as e: print(m, p, type(e).__name__, str(e)[:100], flush=True); x = []
        R += x; time.sleep(1)
        if len(x) < 1000: break
    if m.month % 6 == 0: pd.DataFrame(R).to_csv(f'prove/dati/{nome}.csv.xz', index=False, header=False); print(m, len(R), round(time.time() - t0), flush=True)
    if time.time() - t0 > 5000: print("tempo finito a", m); break
D = pd.DataFrame(R); D.to_csv(f"prove/dati/{nome}.csv.xz", index=False, header=False); print(nome, D.shape); print(D.head(2).to_string())
