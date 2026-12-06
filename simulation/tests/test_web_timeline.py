"""Zaman çizelgesi çıktısı ve yerel web sunucusu birim testleri."""

from __future__ import annotations

import json
from pathlib import Path
import threading
import unittest
import urllib.error
import urllib.request

from simulation.dynamic_sim import (
    DynamicConfig,
    run_dynamic_simulation,
    run_dynamic_simulation_with_timeline,
)
from simulation.web_server import create_server


class TestWebTimelineAndServer(unittest.TestCase):
    def test_1_timeline_matches_dynamic_simulation_totals(self) -> None:
        cfg = DynamicConfig(gun_sayisi=30, kobi_sayisi=30, tedarikci_sayisi=9, urun_sayisi=10, seed=42)
        gunluk, _, _, ozet = run_dynamic_simulation(cfg)
        payload = run_dynamic_simulation_with_timeline(cfg)

        days = payload["days"]
        self.assertEqual(len(days), 30)  # type: ignore[arg-type]
        self.assertEqual(len(payload["smes"]), 30)  # type: ignore[arg-type]
        self.assertEqual(len(payload["suppliers"]), 9)  # type: ignore[arg-type]

        last_day = days[-1]  # type: ignore[index]
        self.assertEqual(last_day["gun"], 30)
        self.assertEqual(last_day["kpis"]["toplam_tasarruf_tl"], gunluk[-1].kumulatif_tasarruf_tl)
        self.assertEqual(payload["summary"]["toplam_tasarruf_tl"], ozet.toplam_tasarruf_tl)  # type: ignore[index]

    def test_2_web_server_endpoints_and_re_simulation(self) -> None:
        server = create_server(host="127.0.0.1", port=0, config_path=Path("simulation/config.json"))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        try:
            base_url = f"http://127.0.0.1:{port}"

            with urllib.request.urlopen(f"{base_url}/") as resp:
                self.assertEqual(resp.status, 200)
                html = resp.read().decode("utf-8")
                self.assertIn("KOBİ Satın Alma", html)
                self.assertIn("graphCanvas", html)

            with urllib.request.urlopen(f"{base_url}/api/config") as resp:
                self.assertEqual(resp.status, 200)
                cfg_json = json.loads(resp.read().decode("utf-8"))
                self.assertIn("genel", cfg_json)

            with urllib.request.urlopen(f"{base_url}/api/simulation") as resp:
                self.assertEqual(resp.status, 200)
                sim_json = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(sim_json["days"]), 180)

            req = urllib.request.Request(
                f"{base_url}/api/simulate",
                data=json.dumps({"gun_sayisi": 25, "kobi_sayisi": 20}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                new_sim = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(len(new_sim["days"]), 25)
                self.assertEqual(len(new_sim["smes"]), 20)

            bad_req = urllib.request.Request(
                f"{base_url}/api/simulate",
                data=json.dumps({"sistem_kobi_orani": 2.5}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req)
            self.assertEqual(ctx.exception.code, 400)
        finally:
            server.shutdown()
            server.server_close()

    def test_3_market_bundle_endpoint_and_daily_sales(self) -> None:
        cfg = DynamicConfig(gun_sayisi=18, kobi_sayisi=24, tedarikci_sayisi=8, urun_sayisi=6, seed=42)
        payload = run_dynamic_simulation_with_timeline(cfg)
        first_sup_row = payload["days"][-1]["suppliers"][0]  # type: ignore[index]
        self.assertEqual(len(first_sup_row), 4)
        self.assertGreaterEqual(float(first_sup_row[3]), 0.0)
        self.assertIn("market_prices", payload)

        server = create_server(host="127.0.0.1", port=0, config_path=None, days=18)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(f"{base_url}/api/simulation") as resp:
                sim_json = json.loads(resp.read().decode("utf-8"))
                self.assertNotIn("market_prices", sim_json)
            with urllib.request.urlopen(f"{base_url}/api/market-bundle") as resp:
                self.assertEqual(resp.status, 200)
                bundle = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(bundle["products"], sim_json["products"])
                self.assertEqual(len(bundle["suppliers"]), len(sim_json["suppliers"]))
                first_series = next(iter(bundle["series"]["0"].values()))
                self.assertEqual(len(first_series), 18)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
