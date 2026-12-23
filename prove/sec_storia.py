"""Una volta sola: quante aziende hanno avuto acquisti dei dirigenti in ogni finestra di 14 giorni dal 2006.

Dati ufficiali SEC (Form 3/4/5, pubblico dominio), un pacchetto a trimestre. Stesso filtro del servizio: modulo 4, dirigente o
consigliere, acquisti sul mercato (codice P) da almeno 25 mila dollari. Scrive i conti di ogni giorno, non i nomi.
"""
import io, os, re, sys, time, zipfile
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests

PAGINA = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"
CONTATTO = os.environ.get("SEC_CONTATTO", "").strip()
MINIMO = 25_000


def filtra(z: zipfile.ZipFile) -> pd.DataFrame:
    nomi = {n.split("/")[-1].upper(): n for n in z.namelist()}
    leggi = lambda n, col: pd.read_csv(z.open(nomi[n]), sep="\t", dtype=str, usecols=lambda c: c in col, on_bad_lines="skip", quoting=3)
    s = leggi("SUBMISSION.TSV", ("ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK"))
    s = s[s["DOCUMENT_TYPE"].str.strip() == "4"]
    o = leggi("REPORTINGOWNER.TSV", ("ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNER_RELATIONSHIP"))
    o = o[o["RPTOWNER_RELATIONSHIP"].fillna("").str.contains("Director|Officer", case=False)]
    t = leggi("NONDERIV_TRANS.TSV", ("ACCESSION_NUMBER", "TRANS_CODE", "TRANS_SHARES", "TRANS_PRICEPERSHARE", "TRANS_ACQUIRED_DISP_CD"))
    v = pd.to_numeric(t["TRANS_SHARES"], errors="coerce").fillna(0) * pd.to_numeric(t["TRANS_PRICEPERSHARE"], errors="coerce").fillna(0)
    c = t["TRANS_CODE"].fillna("").str.strip()
    vend = v[(c == "S")].groupby(t["ACCESSION_NUMBER"]).sum().rename("venduto")
    comp = v[(c == "P") & (t["TRANS_ACQUIRED_DISP_CD"].fillna("").str.strip() != "D")].groupby(t["ACCESSION_NUMBER"]).sum().rename("comprato")
    x = s[s["ACCESSION_NUMBER"].isin(o["ACCESSION_NUMBER"])].set_index("ACCESSION_NUMBER").join(comp).join(vend).fillna({"comprato": 0, "venduto": 0})
    x = x[(x["comprato"] >= MINIMO) | (x["venduto"] >= MINIMO)]
    x["giorno"] = pd.to_datetime(x["FILING_DATE"], format="mixed", dayfirst=False)
    x["azienda"] = x["ISSUERCIK"].str.lstrip("0")
    return x[["giorno", "azienda", "comprato", "venduto"]].reset_index(drop=True)


def chiedi(u: str):
    return requests.get(u, headers={"User-Agent": f"macro-data-service {CONTATTO}"}, timeout=90)


def scarica(u: str) -> pd.DataFrame | None:
    q = u.rsplit("/", 1)[-1][:6]
    for prova in range(3):
        r = chiedi(u)
        if r.status_code == 404:
            break
        if r.ok:
            x = filtra(zipfile.ZipFile(io.BytesIO(r.content)))
            print(q, len(r.content) // 10**6, "MB", len(x), flush=True)
            return x
        time.sleep(5 * (prova + 1))
    print(q, "NO", r.status_code, flush=True)
    return None


def conti(x: pd.DataFrame, giorni: int = 14) -> pd.DataFrame:
    """Per ogni giorno: aziende diverse con acquisti (e con vendite) nei `giorni` di calendario prima, oggi escluso."""
    g = pd.date_range(x["giorno"].min(), x["giorno"].max() + pd.Timedelta(days=1), freq="D")
    out = {}
    for nome in ("comprato", "venduto"):
        s = x[x[nome] >= MINIMO].groupby("giorno")["azienda"].agg(set)
        out[nome] = [len(set().union(*[s[d - pd.Timedelta(days=i)] for i in range(1, giorni + 1) if d - pd.Timedelta(days=i) in s.index])) for d in g]
    return pd.DataFrame(out, index=g).iloc[giorni:]


if __name__ == "__main__":
    if not CONTATTO:
        sys.exit("manca SEC_CONTATTO")
    r = chiedi(PAGINA)
    trimestri = sorted({"https://www.sec.gov" + u if u.startswith("/") else u for u in re.findall(r'href="([^"]+_form345\.zip)"', r.text)}, key=lambda u: u.rsplit("/", 1)[-1])
    print("pagina", r.status_code, len(trimestri), "pacchetti", trimestri[:1], trimestri[-1:], flush=True)
    if len(trimestri) < 40:
        sys.exit("elenco non trovato")
    with ThreadPoolExecutor(3) as e:
        pezzi = [p for p in e.map(scarica, trimestri) if p is not None]
    x = pd.concat(pezzi, ignore_index=True)
    c = conti(x)
    os.makedirs("prove", exist_ok=True)
    c.to_csv("prove/sec_conti.csv", index_label="giorno")
    print(len(pezzi), "trimestri su", len(trimestri), "|", len(x), "moduli |", len(c), "giorni"); print(c.describe().round(0).to_string())
