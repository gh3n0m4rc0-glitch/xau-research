"""Il quadro macro: lettori delle fonti, strada della Fed, tabella giornaliera, controlli, puntini, pagella. Nessuna rete."""
import json
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from xau_macro import ampiezza, fonti, puntini, quadro

ORA = datetime(2026, 12, 23, 15, 30, tzinfo=timezone.utc)          # mercoledi', 10:30 a New York


def quota(v, ieri, ora="2026-12-23T10:26:00.000-0500", alto=None, basso=None, nome=""):
    return {"v": v, "ieri": ieri, "ora": ora, "alto": alto, "basso": basso, "nome": nome}


def tabella(n=620, seme=3) -> pd.DataFrame:
    g = pd.bdate_range(end="2026-12-22", periods=n)
    r = np.random.default_rng(seme)
    d = pd.DataFrame(index=g, columns=quadro.COLONNE, dtype=float)
    dol = r.standard_normal(n) * .4
    ry = r.standard_normal(n) * .04
    d["eur"] = 1.1 * np.exp(np.cumsum(-dol) / 100)
    d["gbp"] = 1.3 * np.exp(np.cumsum(-dol + r.standard_normal(n) * .1) / 100)
    d["jpy"] = 150 * np.exp(np.cumsum(dol) / 100)
    d["xau"] = 3500 * np.exp(np.cumsum(-dol - ry * 8 + r.standard_normal(n) * .4) / 100)
    for c, p in (("nas", 27000), ("spx", 7300), ("dow", 49000)):
        d[c] = p * np.exp(np.cumsum(r.standard_normal(n) * .9 + .03) / 100)
    d["ry"] = 2.5 + np.cumsum(ry) * .3
    d["y2"], d["y10"] = d["ry"] + 1.5, d["ry"] + 2.2
    d["be"] = d["y10"] - d["ry"]
    for c, v, s in (("vix", 17, .05), ("vix3m", 20, .03), ("gvz", 25, .04), ("vxn", 22, .05), ("gpr", 200, .3)):
        d[c] = v * np.exp(pd.Series(r.standard_normal(n) * s, index=g).ewm(span=20).mean() * 3)
    for c, v in (("baa", 1.6), ("ofr", -2), ("ofr_credito", -.7), ("nfci", -.4), ("dix", .43), ("gex", 4), ("tp", .8), ("de2", 3), ("jp2", 1.8), ("gb2", 4.6)):
        d[c] = v + np.cumsum(r.standard_normal(n)) * .01
    d["walcl"], d["rrp"], d["tga"] = 6.7e6 + np.cumsum(r.standard_normal(n)) * 2000, 1.0, 850 + np.cumsum(r.standard_normal(n)) * 3
    for m in quadro.ESCURSIONI:
        d[f"e_{m}"] = np.exp(r.standard_normal(n) * .35) * {"xau": 1.6, "nas": 1.7, "dow": 1.1}.get(m, .6)
    return d


class TestFonti(unittest.TestCase):
    def test_futures_come_il_cme(self):
        """Gennaio ha la riunione il 27 e febbraio no: il contratto di febbraio e' il tasso dopo la riunione."""
        ff = {"@FF.2": quota(95.835, 0, nome="Fed Funds 30-Day Future (Jan'27)"), "@FF.3": quota(95.65, 0, nome="Fed Funds 30-Day Future (Feb'27)")}
        s = fonti.strada_futures(ff, [date(2027, 1, 27)], 4.13, date(2026, 12, 23))
        self.assertEqual(s[0]["verso"], "rialzo")
        self.assertAlmostEqual(s[0]["tasso_atteso"], 4.35)
        self.assertEqual(s[0]["chance_mossa_pct"], 88)

    def test_futures_mese_dopo_con_riunione(self):
        """Marzo con riunione il 17 e aprile pure: si scompone la media di marzo."""
        dopo = 4.25
        media = (4.0 * 17 + dopo * 14) / 31
        ff = {"a": quota(100 - media, 0, nome="x (Mar'27)"), "b": quota(95.7, 0, nome="x (Apr'27)")}
        s = fonti.strada_futures(ff, [date(2027, 3, 17), date(2027, 4, 28)], 4.0, date(2027, 3, 1))
        self.assertAlmostEqual(s[0]["tasso_atteso"], dopo, places=2)

    def test_date_della_fed(self):
        t = "".join(f'<div class="fomc-meeting__month x"><strong>{m}</strong></div><div class="fomc-meeting__date y">{g}</div>' for m, g in (("January", "26-27"), ("March", "16-17*"), ("Apr/May", "30-1"), ("August", "22 (notation vote)")))
        self.assertEqual(fonti.parse_fomc(f"<h4>2027 FOMC Meetings</h4>{t}<p>Note: A two-day meeting is scheduled for January 25-26, 2028.</p>"), ["2027-01-27", "2027-03-17", "2027-05-01", "2028-01-26"])

    def test_polymarket(self):
        ev = [{"title": "Fed Decision in January?", "endDate": "2027-01-27T00:00:00Z", "volume": 9, "markets": [
            {"groupItemTitle": "25 bps increase", "outcomePrices": "[\"0.875\", \"0.125\"]"}, {"groupItemTitle": "No change", "outcomePrices": "[\"0.115\", \"0.885\"]"}]},
              {"title": "US-Iran ceasefire continues through...?", "volume24hr": 90000, "markets": [
                  {"question": "Ceasefire until Jan 31?", "outcomePrices": "[\"0.39\",\"0.61\"]", "volume24hr": 5, "oneDayPriceChange": -.1},
                  {"question": "Vecchio", "closed": True, "outcomePrices": "[\"1\",\"0\"]", "volume24hr": 99}]},
              {"title": "Largest company", "volume24hr": 90000, "markets": []}, {"title": "War over?", "volume24hr": 10, "markets": [{"question": "x", "outcomePrices": "[\"0.5\",\"0.5\"]"}]}]
        r = fonti.parse_poly(ev)
        self.assertEqual(r["banche"]["fed"][0]["rialzo"], 88)
        self.assertEqual([t["chance_pct"] for t in r["temi"]], [39.0])

    @staticmethod
    def modulo(az, chi, codice="P", n=1000, prezzo=50, capo="Chief Executive Officer", dirigente="1"):
        return (f"<SEC-DOCUMENT>\n<ownershipDocument><issuer><issuerCik>000{az}</issuerCik><issuerName>Azienda {az} &amp; Co</issuerName><issuerTradingSymbol>a{az}</issuerTradingSymbol></issuer>"
                f"<reportingOwner><rptOwnerCik>{chi}</rptOwnerCik><isDirector>0</isDirector><isOfficer>{dirigente}</isOfficer><officerTitle>{capo}</officerTitle></reportingOwner>"
                f"<nonDerivativeTable><nonDerivativeTransaction><transactionCoding><transactionCode>{codice}</transactionCode></transactionCoding><transactionAmounts><transactionShares><value>{n}</value></transactionShares>"
                f"<transactionPricePerShare><value>{prezzo}</value></transactionPricePerShare><transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts></nonDerivativeTransaction></nonDerivativeTable></ownershipDocument>")

    def test_modulo_4(self):
        a = fonti.parse_modulo4(self.modulo(7, 11))
        self.assertEqual((a["sigla"], a["azienda"], a["cik"], a["valore"], a["capo"]), ("A7", "Azienda 7 & Co", "7", 50000, True))
        for x in (self.modulo(7, 11, codice="A"), self.modulo(7, 11, n=100), self.modulo(7, 11, dirigente="0"), "<html>niente</html>"):      # azioni regalate, poca roba, socio e basta, altro
            self.assertIsNone(fonti.parse_modulo4(x))

    def test_sec_un_po_per_giro(self):
        import requests
        ind = "Form Type   Company Name\n" + "".join(f"4           NOME {i}   {i}   20261222    edgar/data/{i}/000-26-{i:06d}.txt\n" * 2 for i in range(5)) + "424B2       X   9   20261222    edgar/data/9/000-26-000099.txt\n"
        chieste = []

        def chiedi(u):
            chieste.append(u)
            if u.endswith("20261222.idx"):
                return ind
            if u.endswith(".idx"):
                e = requests.HTTPError("x")
                e.response = type("R", (), {"status_code": 404})()
                raise e
            return self.modulo(1, int(u[-10:-4]))
        st = {}
        r = fonti.leggi_sec(st, "a@b.it", ORA, per_giro=3, chiedi=chiedi)
        self.assertEqual((r["acquisti"], r["moduli_letti_pct"]), (3, 60))
        r = fonti.leggi_sec(json.loads(json.dumps(st)), "a@b.it", ORA, per_giro=3, chiedi=chiedi)
        self.assertEqual((r["acquisti"], r["aziende"], r["aziende_con_3_o_piu_persone"], r["moduli_letti_pct"]), (5, 1, 1, 100))
        self.assertEqual(sum(u.endswith("20261222.idx") for u in chieste), 1)                  # l'indice di un giorno si legge una volta

        def chiusa(u):
            e = requests.HTTPError("x")
            e.response = type("R", (), {"status_code": 403})()
            raise e
        st = {}
        with self.assertRaises(PermissionError):
            fonti.leggi_sec(st, "a@b.it", ORA, chiedi=chiusa)
        self.assertEqual(st["giorni"], {})
        with self.assertRaises(ValueError):
            fonti.leggi_sec({}, "", ORA)

    def test_altri_lettori(self):
        self.assertEqual(fonti.parse_jgb("Interest Rate,,\nDate,1Y,2Y,3Y,4Y,5Y,6Y,7Y,8Y,9Y,10Y\n2026/12/22,1,1.88,1,1,1,1,1,1,1,2.73\n")["v"], 1.88)
        self.assertEqual(fonti.parse_aste([{"security_type": "Note", "security_term": "7-Year", "auction_date": "2026-12-29", "offering_amt": "44000000000"}, {"security_type": "Bill", "auction_date": "2026-12-29"}], date(2026, 12, 23)),
                         [{"data": "2026-12-29", "titolo": "7-Year Note", "miliardi": 44.0}])
        b = fonti.parse_barre({"barData": {"priceBars": [{"close": "3607.3", "high": "3628", "low": "3581", "tradeTime": "20261222000000"}]}})
        self.assertEqual(b, {"2026-12-22": (3628.0, 3581.0, 3607.3)})
        rss = b'\xef\xbb\xbf<rss><channel><item><title>Bank Rate maintained &amp; more</title><pubDate>Thu, 17 Dec 2026 12:00:00 GMT</pubDate></item></channel></rss>'
        self.assertEqual(fonti.parse_rss(rss)[0]["ora"], "2026-12-17T12:00:00Z")
        p = fonti.filtra_post([{"titolo": "", "testo": "Great TARIFF news with China", "ora": "x"}, {"titolo": "Happy birthday", "testo": "", "ora": "y"}])
        self.assertEqual((len(p), p[0]["temi"]), (1, ["china", "tariff"]))


class TestTabella(unittest.TestCase):
    def test_giorno_di_borsa(self):
        self.assertEqual(quadro.giorno_di_borsa(datetime(2026, 12, 23, 21, 59, tzinfo=timezone.utc)), date(2026, 12, 23))
        self.assertEqual(quadro.giorno_di_borsa(datetime(2026, 12, 23, 22, 0, tzinfo=timezone.utc)), date(2026, 12, 24))
        self.assertEqual(quadro.giorno_di_borsa(datetime(2026, 12, 25, 23, 0, tzinfo=timezone.utc)), date(2026, 12, 28))     # venerdi' sera = lunedi'

    def test_riga_di_oggi(self):
        q = {"oro": quota(3590, 3607, alto=3628, basso=3581), "nasdaq": quota(27600, 27528, alto=27714, basso=27600), "eurusd": quota(1.07, 1.069, ora="2026-12-22T10:00:00.000-0500", alto=1.08, basso=1.06)}
        r = quadro.riga_di_oggi(q, ORA)
        self.assertAlmostEqual(r["v"]["e_xau"], 100 * np.log(3628 / 3581), places=3)
        self.assertAlmostEqual(r["v"]["e_nas"], 100 * np.log(27714 / 27528), places=3)        # il salto dalla chiusura di ieri conta
        self.assertNotIn("eur", r["v"])                                                       # prezzo fermo a ieri: non e' di oggi

    def test_giornata_finita_entra_in_tabella(self):
        g, c = tabella(), {}
        q = {"oro": quota(3590, 3607, alto=3628, basso=3581)}
        t, cambiata = quadro.aggiorna_giorni(g, c, q, {}, ORA, None)
        self.assertFalse(cambiata)
        self.assertEqual(t.index[-1], pd.Timestamp("2026-12-23"))
        q2 = {"oro": quota(3600, 3590, ora="2026-12-24T03:00:00.000-0500", alto=3610, basso=3595)}
        t, cambiata = quadro.aggiorna_giorni(g, c, q2, {}, ORA + timedelta(hours=17), None)
        self.assertTrue(cambiata)
        self.assertEqual(t.at[pd.Timestamp("2026-12-23"), "xau"], 3590)
        self.assertEqual(t.at[pd.Timestamp("2026-12-24"), "xau"], 3600)

    def test_serie_e_fred(self):
        g, c = tabella(), {}
        f = {"cassa_tesoro": {"dati": {"mld": 900, "serie": {"2026-12-21": 900.0}}}}
        fred = lambda s, da: pd.Series([9.9], index=[pd.Timestamp("2026-12-21")])
        t, cambiata = quadro.aggiorna_giorni(g, c, {}, f, ORA, fred)
        self.assertTrue(cambiata)
        self.assertEqual((t.at[pd.Timestamp("2026-12-21"), "tga"], t.at[pd.Timestamp("2026-12-21"), "vix"]), (900.0, 9.9))
        self.assertNotIn("serie", f["cassa_tesoro"]["dati"])                                   # la serie non resta nella cache
        k = pd.Timestamp("2026-12-21")
        self.assertAlmostEqual(t.at[k, "liq"], t.at[k, "walcl"] / 1000 - 900 - t.at[k, "rrp"])

    def test_candele(self):
        g, c = tabella(), {}
        b = lambda s, da, a: {"2026-12-18": (110, 100, 100), "2026-12-21": (112, 105, 111), "2026-12-23": (999, 1, 500)}
        t, _ = quadro.aggiorna_giorni(g, c, {}, {}, ORA, None, b)
        self.assertAlmostEqual(t.at[pd.Timestamp("2026-12-21"), "e_xau"], 100 * np.log(112 / 105), places=3)
        self.assertAlmostEqual(t.at[pd.Timestamp("2026-12-21"), "e_nas"], 100 * np.log(112 / 100), places=3)
        self.assertTrue(pd.Timestamp("2026-12-23") not in t.index or t.at[pd.Timestamp("2026-12-23"), "xau"] != 500)       # la candela di oggi non e' finita

    def test_file(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "g.csv"
            g = tabella()
            quadro.salva_giorni(p, g)
            h = quadro.carica_giorni(p)
            self.assertEqual(len(h), 620)
            self.assertAlmostEqual(h["xau"].iloc[-1], g["xau"].iloc[-1], delta=.05)
            self.assertTrue(quadro.carica_giorni(Path(d) / "non_c_e.csv").empty)


class TestQuadro(unittest.TestCase):
    def quote(self):
        q = {"oro": quota(3590, 3607, alto=3628, basso=3581), "oro_spot": quota(3575, 3597), "nasdaq": quota(27600, 27528, alto=27714, basso=27413), "us2a": quota(4.86, 4.843), "vix": quota(17, 17.35),
             "eurusd": quota(1.0669, 1.0698, alto=1.071, basso=1.066), "de2a": quota(3.09, 3.07)}
        q["_ff"] = {"a": quota(95.835, 0, nome="x (Jan'27)"), "b": quota(95.65, 0, nome="x (Feb'27)")}
        return q

    def fonti_ok(self):
        return {"polymarket": {"dati": {"banche": {"fed": [{"riunione": "2027-01-27", "rialzo": 87, "ferma": 12, "taglio": 1, "scambi": 5}]}, "recessione": [{"domanda": "Recessione nel 2027?", "chance_pct": 27.5}], "temi": [{"domanda": "Tregua?", "chance_pct": 39, "scambi_24h": 9, "var_24h_pct": -10}]}},
                "fed_new_york": {"dati": {"effr": 4.13, "sofr": 4.4, "forchetta_fed": [4.0, 4.25], "prestiti_urgenza_mld": 25}}}

    def test_strada_fed(self):
        s = quadro.strada_fed(self.quote(), self.fonti_ok(), ORA)
        self.assertEqual((s["prossima"]["verso"], s["prossima"]["fonti"]), ("rialzo", {"future": 88, "polymarket": 88}))
        self.assertIn("scommesse 88%", s["testo"])
        self.assertEqual(quadro.strada_fed({}, {}, ORA)["riunioni"], [])

    def test_controllo(self):
        g = quadro.completa(tabella())
        g.loc[pd.Timestamp("2026-12-22"), ["y2", "vix"]] = [4.84, 20.0]
        c = quadro.controlla(self.quote(), g, {}, {})
        d = {r["voce"]: r for r in c["righe"]}
        self.assertTrue(d["Tasso USA a 2 anni"]["ok"])
        self.assertTrue(d["Oro: future contro spot"]["ok"])
        self.assertEqual(c["controllati"], len(c["righe"]))

    def test_italiano(self):
        self.assertEqual([quadro.al(x) for x in (8, 11, 27, 87, 90)], ["all'8%", "all'11%", "al 27%", "all'87%", "al 90%"])
        self.assertEqual(ampiezza.numero(12345.678, 1), "12.345,7")
        self.assertEqual(quadro.pulisci(["E' giu', c'e' un po' di piu' liquidita'", "China's 'war' banks' talk"]), ["È giù, c'è un po' di più liquidità", "China's 'war' banks' talk"])

    def test_dirigenti_contro_lo_stesso_periodo(self):
        i = {"aziende": 125, "giorni": 14}
        dic, mar = (quadro.giudizio_dirigenti(i, datetime(2026, m, 23, tzinfo=timezone.utc)) for m in (12, 3))
        self.assertTrue(0 <= mar["percentile_storico"] < dic["percentile_storico"] <= 100)       # a marzo si compra sempre di piu' che a Natale
        self.assertEqual(quadro.giudizio_dirigenti({"aziende": 125, "giorni": 7}), {})

    def test_dirigenti_solo_a_lettura_finita(self):
        i = {"giorni": 14, "acquisti": 90, "aziende": 60, "a_gruppi": [{"azienda": "Alfa"}]}
        self.assertEqual(quadro.chi_compra({"dirigenti": {"dati": {**i, "moduli_letti_pct": 40}}})["testo"], "")
        self.assertIn("90 acquisti", quadro.chi_compra({"dirigenti": {"dati": {**i, "moduli_letti_pct": 100}}})["testo"])

    def test_cambiato(self):
        c = {"foto": [{"t": "2026-12-22T15:30:00Z", "v": {"oro": 3700, "VIX": 17, "tasso USA a 2 anni": 4.7, "chance Fed": 60, "_riunione": "2027-01-27"}}]}
        r = quadro.cambiato({"oro": 3590, "VIX": 17.5, "tasso USA a 2 anni": 4.86, "chance Fed": 88, "_riunione": "2027-01-27"}, c, ORA, [{"domanda": "Tregua?", "chance_pct": 39, "var_24h_pct": -10}])
        self.assertEqual([x["cosa"] for x in r], ["scommessa su un rialzo della Fed", "tasso USA a 2 anni", "oro", "Tregua?"])
        self.assertEqual(len(c["foto"]), 2)
        self.assertEqual(quadro.cambiato({"oro": 1}, {}, ORA, []), [])

    def test_soldi_e_tensioni(self):
        s = quadro.soldi(quadro.completa(tabella()), self.fonti_ok())
        self.assertEqual(len(s["tensioni"]), 2)

    def test_temi(self):
        t = [{"title": f"Tariff news {i}", "published": "Wed, 23 Dec 2026 10:00:00 GMT"} for i in range(6)] + [{"title": "Old war", "published": "Mon, 21 Dec 2026 10:00:00 GMT"}, {"title": "Tariff news 1", "published": ""}]
        c = {"temi": {"giorni": {f"2026-12-{d}": {"tot": 50, "dazi": 2} for d in range(15, 21)}}}
        r = quadro.temi_notizie(t, c, ORA)
        self.assertEqual((r["titoli_letti"], r["temi"][0]["tema"], r["temi"][0]["titoli"], r["temi"][0]["in_accelerazione"]), (6, "dazi", 6, True))

    def test_puntini(self):
        g = quadro.completa(tabella())
        a = puntini.attivi(puntini.misure(g))
        self.assertEqual(a.shape, (len(g), len(puntini.REGOLE)))
        g.loc[g.index[-1], "vix"] = 40                                                         # paura a un mese sopra quella a tre
        r = {x["id"]: x for x in puntini.leggi(g)}
        self.assertEqual(r["paura_adesso"]["da_giorni"], 1)
        self.assertIn("volte dal", r["paura_adesso"]["storia"])
        st = puntini.carica_storia()
        self.assertTrue(set(st) <= {x[0] for x in puntini.REGOLE})
        self.assertGreaterEqual(len(st), 20)

    def test_ultimi_accesi(self):
        g = quadro.completa(tabella())
        g.iloc[-12, g.columns.get_loc("vix")] = 60
        g.iloc[-2:, g.columns.get_loc("vix")] = 60
        r = [x for x in puntini.ultimi(g, quanti=99) if x["id"] == "paura_adesso"]
        self.assertEqual(r[0]["acceso"], g.index[-12].strftime("%Y-%m-%d"))                    # quello ancora acceso non e' "passato"
        self.assertAlmostEqual(r[0]["dopo_5g_pct"], 100 * (g.nas.iloc[-7] / g.nas.iloc[-12] - 1), places=2)

    def test_testo_della_spiegazione(self):
        parti = [{"spinta": "paura in borsa", "su": False, "punti": 4.7}, {"spinta": "tassi USA a 2 anni", "su": True, "punti": -.02}]
        self.assertEqual(puntini._testo("nas", 5.1, parti, .42, 2, 5, .6), "Nasdaq +5,1% in 5 giorni: +4,7 dalla paura in borsa giu', +0,4 da altro.")
        self.assertIn("per conto suo", puntini._testo("xau", -1.3, parti, .42, 2, 5, .1))

    def test_spiega(self):
        s = puntini.spiega(quadro.completa(tabella()))
        self.assertIn("xau", s)
        p = s["xau"]
        self.assertAlmostEqual(p["movimento"], sum(x["punti"] for x in p["da"]) + p["non_spiegato"], delta=.05)
        self.assertGreater(p["quota_spiegata_di_solito"], .3)

    def test_ampiezza(self):
        g = quadro.completa(tabella())
        r = ampiezza.prevedi(g, [], ORA, self.quote())
        self.assertEqual(set(r), set(puntini.MERCATI))
        ev = [{"ora_utc": "2026-12-23T13:30:00Z", "valuta": "USD", "evento": "Non-Farm Employment Change"}]
        s = ampiezza.prevedi(g, ev, ORA, self.quote())
        self.assertGreater(s["XAUUSD"]["attesa_pct"], r["XAUUSD"]["attesa_pct"])               # il giorno dei dati sul lavoro si muove di piu'
        self.assertEqual(s["XAUUSD"]["eventi"], ["dato sul lavoro USA"])
        self.assertLess(r["USDJPY"]["fascia_pct"][0], r["USDJPY"]["attesa_pct"])
        h = g.copy()
        h.loc[h.index[-1], "e_xau"] = 50                                                       # la giornata prevista non usa se stessa ma quella prima si'
        self.assertGreater(ampiezza.prevedi(h, [], ORA)["XAUUSD"]["attesa_pct"], 0)
        g["vix"] = np.nan
        self.assertEqual(ampiezza.prevedi(g, [], ORA), {})
        self.assertEqual(ampiezza.eventi_del_giorno(ev, date(2026, 12, 24)), set())

    def test_pagella(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "p.csv"
            g = quadro.completa(tabella())
            sera = datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc)                          # vale per il 22
            amp = {"XAUUSD": {"attesa_pct": 1.5, "fascia_pct": [1, 2.4], "solita_pct": 1.6}}
            quadro.pagella(p, g, amp, {"XAUUSD": {"verso": 1}}, sera)
            quadro.pagella(p, g, amp, {}, sera + timedelta(minutes=15))                        # non si riscrive la previsione
            t = pd.read_csv(p)
            self.assertEqual((len(t), t["giorno"][0], t["vento"][0]), (1, "2026-12-22", 1))
            self.assertTrue(np.isnan(t["vera"][0]))
            quadro.pagella(p, g, {}, {}, ORA)
            self.assertAlmostEqual(pd.read_csv(p)["vera"][0], round(g["e_xau"].iloc[-1], 3))
            quadro.pagella(Path(d) / "x.csv", g, amp, {}, ORA)                                 # a giornata iniziata non si prevede
            self.assertFalse((Path(d) / "x.csv").exists())

    def test_prima_dei_dati(self):
        cal = [{"title": "Core CPI m/m", "country": "USD", "date": "2026-12-24T08:30:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
               {"title": "Vecchio", "country": "USD", "date": "2026-12-22T08:30:00-05:00", "impact": "High"}, {"title": "Poco", "country": "EUR", "date": "2026-12-24T08:30:00-05:00", "impact": "Low"}]
        r = quadro.prima_dei_dati(cal, [{"data": "2027-01-08", "evento": "Lavoro (NFP)"}, {"data": "2026-12-24", "evento": "gia' in lista"}], ORA)
        self.assertEqual([(x["evento"], x.get("previsione")) for x in r], [("Core CPI m/m", "0.3%"), ("Lavoro (NFP)", None)])


class TestGiro(unittest.TestCase):
    def test_tutto_spento(self):
        """Nessuna fonte risponde: il file esce lo stesso, senza NaN e senza indirizzi."""
        def giu(*a):
            raise ConnectionError("https://segreto.example/?api_key=ABC123")
        with TemporaryDirectory() as d:
            r = quadro.run(Path(d), ORA, giu, [], [], "", giu, giu, {"polymarket": (giu, 1, 2)}, feed=[])
            t = json.dumps(r, allow_nan=False, ensure_ascii=False) + (Path(d) / "cache.json").read_text()
            self.assertNotIn("api_key", t)
            self.assertNotIn("http", t)
            self.assertEqual(r["peso_nei_bot"], 0)
            self.assertEqual(r["fonti"][0]["stato"], "manca")

    def test_giro_e_cache(self):
        n = []
        def buona():
            n.append(1)
            return {"banche": {"fed": [{"riunione": "2027-01-27", "rialzo": 86, "ferma": 13, "taglio": 1, "scambi": 5}]}}
        def rotta():
            raise ValueError("x")
        q = TestQuadro().quote()
        with TemporaryDirectory() as d:
            quadro.salva_giorni(Path(d) / "giorni.csv", tabella())
            r = quadro.run(Path(d), ORA, None, [], [], "", lambda: q, None, {"polymarket": (buona, 1, 2)}, feed=[])
            self.assertEqual(set(r["mercati"]), set(puntini.MERCATI))
            self.assertIsNotNone(r["mercati"]["XAUUSD"]["ampiezza"])
            self.assertIsNotNone(r["mercati"]["XAUUSD"]["perche"])
            self.assertEqual(r["pezzi_guasti"], [])
            quadro.run(Path(d), ORA + timedelta(minutes=15), None, [], [], "", lambda: q, None, {"polymarket": (buona, 1, 2)}, feed=[])
            self.assertEqual(len(n), 1)                                                        # entro l'ora non si rilegge
            r = quadro.run(Path(d), ORA + timedelta(minutes=75), None, [], [], "", lambda: q, None, {"polymarket": (rotta, 1, 2)}, feed=[])
            self.assertEqual(r["strada_fed"]["riunioni"][0]["polymarket"]["rialzo"], 86)            # resta l'ultimo dato buono
            self.assertEqual(r["fonti"][0]["motivo"], "ValueError")
            self.assertEqual(sorted(x.name for x in Path(d).iterdir()), ["cache.json", "giorni.csv"])
            json.dumps(r, allow_nan=False)

    def test_fonte_lenta(self):
        import time
        def lenta():
            time.sleep(2)
            return {"a": 1}
        c = {}
        t = time.monotonic()
        quadro.aggiorna_fonti(c, ORA, {"x": (lenta, 1, 1)}, t + 1.05)
        self.assertLess(time.monotonic() - t, 1.9)
        self.assertEqual(c["fonti"]["x"]["errore"], "troppo lenta")


if __name__ == "__main__":
    unittest.main()
