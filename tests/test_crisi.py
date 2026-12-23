"""Indice di crisi, stato ALLARME e bussola: formule, bordi, fonti che mancano. Nessuna rete."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from xau_macro import crisi

ORA = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)      # sabato: l'ultima seduta chiusa e' venerdi' 18


def serie(crollo: float = 0.0, giorni_crollo: int = 30) -> dict[str, pd.Series]:
    g = pd.bdate_range("2017-01-02", "2026-12-18")
    n = len(g)
    rng = np.random.default_rng(1)
    p = 3000 * np.exp(np.cumsum(0.0004 + 0.004 * rng.standard_normal(n)))
    k = np.ones(n)
    k[-giorni_crollo:] = np.linspace(1, 1 - crollo, giorni_crollo)
    s = pd.Series(p * k, index=g)
    su = np.zeros(n)
    su[-giorni_crollo:] = np.linspace(0, 1, giorni_crollo) * crollo
    return {"spx": s, "ndx": s * 3, "vix": pd.Series(14 + 200 * su, index=g), "vix3m": pd.Series(17 + 100 * su, index=g),
            "move": pd.Series(70 + 400 * su, index=g), "baa": pd.Series(1.7 + 12 * su, index=g),
            "curva": pd.Series(1.0 + 2 * su, index=g), "y2": pd.Series(4.0 - 5 * su, index=g)}


class TestFormule(unittest.TestCase):
    def test_percentile(self):
        t = np.linspace(0, 200, 201)
        self.assertAlmostEqual(crisi.percentile(t, 100.0), 0.5)
        self.assertAlmostEqual(crisi.percentile(t, 100.5), 0.5025)
        self.assertEqual(crisi.percentile(t, -5), 0.0)
        self.assertEqual(crisi.percentile(t, 999), 1.0)
        z = np.r_[np.zeros(101), np.ones(100)]              # misura si'/no: vale la meta' del gradino
        self.assertAlmostEqual(crisi.percentile(z, 0.0), 0.25)
        self.assertAlmostEqual(crisi.percentile(z, 1.0), 0.7525, places=3)

    def test_tabelle(self):
        t = crisi.carica_tabelle()
        self.assertEqual(set(t), {k for b in crisi.BLOCCHI.values() for k in b})
        for k, v in t.items():
            self.assertEqual(len(v), 201, k)
            self.assertTrue((np.diff(v) >= 0).all(), k)

    def test_logistica_sale(self):
        v = [crisi.logistica(i, crisi.LOGIT_10) for i in (20, 50, 70, 90)]
        self.assertEqual(v, sorted(v))
        self.assertAlmostEqual(v[1], 1 / (1 + np.exp(2.461)))

    def test_stato(self):
        g = pd.bdate_range("2025-01-01", periods=6)
        spx = pd.Series([100, 96, 94, 94, 99, 90], index=g, dtype=float)
        ind = pd.Series([80, 80, 80, 55, 49, 69], index=g, dtype=float)   # -4% non basta; si accende a -6%; resta a 55; si spegne a 49
        a, _ = crisi.stato_allarme(ind, spx)
        self.assertEqual(a.tolist(), [0, 0, 1, 1, 0, 0])

    def test_fase(self):
        self.assertEqual(crisi.fase(1, 0.0, 60), "ALLARME")
        self.assertEqual(crisi.fase(0, -0.06, 40), "CORREZIONE")
        self.assertEqual(crisi.fase(0, -0.02, 55), "TENSIONE")
        self.assertEqual(crisi.fase(0, -0.02, 30), "CALMA")
        self.assertEqual(set(crisi.ATTESE), {"ALLARME", "CORREZIONE", "TENSIONE", "CALMA"})


class TestCalcola(unittest.TestCase):
    def test_calma_e_crisi(self):
        a = crisi.calcola(serie(), ORA)
        b = crisi.calcola(serie(0.25), ORA)
        self.assertEqual(a["giorno"], "2026-12-18")
        self.assertEqual((a["allarme"], b["allarme"], b["fase"]), (0, 1, "ALLARME"))
        self.assertGreater(b["indice_crisi"], a["indice_crisi"] + 20)
        self.assertTrue(b["allarme_da"].startswith("2026-1"))
        self.assertEqual((b["bussola_borsa"], b["bussola_tassi"], b["bussola_ok"]), (-1, -1, 1))
        json.dumps(b)

    def test_manca_una_misura(self):
        s = serie()
        del s["move"], s["vix3m"]
        r = crisi.calcola(s, ORA)
        self.assertIn("misura move", r["mancanti"])
        self.assertTrue(0 <= r["indice_crisi"] <= 100)

    def test_manca_un_blocco(self):
        s = serie()
        del s["baa"]
        with self.assertRaises(RuntimeError):
            crisi.calcola(s, ORA)

    def test_bussola_senza_tassi(self):
        s = serie()
        del s["y2"]
        r = crisi.calcola(s, ORA)
        self.assertEqual((r["bussola_ok"], r["bussola_tassi"]), (0, 0))
        self.assertIn(r["bussola_borsa"], (-1, 1))

    def test_non_guarda_avanti(self):
        """Il numero di un giorno non cambia aggiungendo i giorni dopo."""
        s = serie(0.25)
        ieri = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        intero, tagliato = crisi.calcola(s, ieri), crisi.calcola({k: v[:"2026-12-10"] for k, v in s.items()}, ieri)
        self.assertEqual(intero["indice_crisi"], tagliato["indice_crisi"])
        self.assertEqual(intero["giorno"], "2026-12-10")


class TestDati(unittest.TestCase):
    def test_seduta_chiusa(self):
        f = lambda *a: crisi.ultima_seduta_chiusa(datetime(*a, tzinfo=timezone.utc)).isoformat()
        self.assertEqual(f(2026, 12, 23, 20), "2026-12-22")      # 15:00 a New York: oggi non vale ancora
        self.assertEqual(f(2026, 12, 23, 21, 20), "2026-12-23")  # 16:20
        self.assertEqual(f(2026, 12, 21, 12), "2026-12-18")      # lunedi' mattina: venerdi'

    def test_chiusure_cnbc(self):
        q = lambda s: {".SPX": {"last": 7000.0, "prev": 6990.0, "time": "2026-12-23T11:00:00.000-0500"},
                       ".VIX": {"last": 17.0, "prev": 16.0, "time": "2026-12-22T16:10:00"}, ".NDX": {"last": 1.0, "time": "2026-12-18"}}
        aperta, _ = crisi.chiusure_cnbc(q, {"spx": {"2026-11-01": 1.0}}, datetime(2026, 12, 23, 16, tzinfo=timezone.utc))
        chiusa, _ = crisi.chiusure_cnbc(q, aperta, datetime(2026, 12, 23, 21, 20, tzinfo=timezone.utc))
        self.assertEqual(aperta["spx"], {"2026-12-22": 6990.0})       # borsa aperta: vale la chiusura di ieri
        self.assertEqual(aperta["vix"], {"2026-12-22": 17.0})         # quota di ieri: vale l'ultimo prezzo
        self.assertEqual(aperta["ndx"], {})                           # quota vecchia: niente
        self.assertEqual(chiusa["spx"], {"2026-12-22": 6990.0, "2026-12-23": 7000.0})

    def test_move_solo_da_cnbc(self):
        r = crisi.unisci({"spx": serie()["spx"]}, {"move": {"2026-12-22": 88.0, "2026-12-21": 9999.0}})
        self.assertEqual(r["move"].tolist(), [88.0])

    def test_unisci(self):
        g = pd.bdate_range("2026-12-01", "2026-12-21")
        s = {"spx": pd.Series(7000.0, index=g), "y2": pd.Series(4.8, index=g)}
        r = crisi.unisci(s, {"spx": {"2026-12-21": 1.0, "2026-12-22": 7050.0, "2026-12-23": 70.0}, "y2": {"2026-12-22": 4.85}})
        self.assertEqual(r["spx"].iloc[-1], 7050.0)              # FRED comanda sul 21; il 70 e' fuori scala
        self.assertEqual(r["spx"][pd.Timestamp("2026-12-21")], 7000.0)
        self.assertEqual(r["y2"].iloc[-1], 4.85)

    def test_run_e_errori_senza_indirizzi(self):
        s = serie()
        inv = {v: k for k, v in crisi.SERIE_FRED.items()}

        def fred(sid, start):
            if sid == "VXVCLS":
                raise RuntimeError("https://api.stlouisfed.org/?api_key=SEGRETA")
            return s[inv[sid]]
        with TemporaryDirectory() as d:
            r = crisi.run(Path(d) / "crisi.json", ORA, fred, lambda *a, **k: s["move"], None)
        self.assertNotIn("SEGRETA", json.dumps(r))
        self.assertIn("VXVCLS: RuntimeError", r["mancanti"])
        self.assertIn("chiusure_cnbc", r)


if __name__ == "__main__":
    unittest.main()
