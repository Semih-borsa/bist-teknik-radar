import importlib.util
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd


SPEC = importlib.util.spec_from_file_location("scanner", Path(__file__).parents[1] / "automation" / "scanner.py")
scanner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scanner)


class CoverageTests(unittest.TestCase):
    def frame(self, periods=30, end="2026-12-11"):
        dates = pd.bdate_range(end=end, periods=periods)
        return pd.DataFrame({key: [100.0] * periods for key in ["Open", "High", "Low", "Close", "Volume"]}, index=dates)

    def test_download_classifies_no_data_and_short_history(self):
        good = self.frame()
        short = self.frame(10)
        data = pd.concat({"THYAO.IS": good, "NEW.IS": short}, axis=1)
        fake = SimpleNamespace(download=lambda *args, **kwargs: data)
        with patch.dict(sys.modules, {"yfinance": fake}):
            frames, failed = scanner.download_market(["THYAO", "NEW", "MISSING"])
        self.assertEqual(list(frames), ["THYAO"])
        self.assertEqual([d["reasonCode"] for d in failed], ["INSUFFICIENT_HISTORY", "NO_DATA"])
        self.assertEqual(failed[0]["availableBars"], 10)

    def test_download_exception_reports_each_symbol(self):
        fake = SimpleNamespace(download=lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
        with patch.dict(sys.modules, {"yfinance": fake}):
            frames, failed = scanner.download_market(["THYAO", "ASELS"])
        self.assertEqual(frames, {})
        self.assertEqual([d["symbol"] for d in failed], ["THYAO", "ASELS"])
        self.assertTrue(all(d["reasonCode"] == "DOWNLOAD_ERROR" for d in failed))

    def test_partial_report_names_unavailable_and_stale(self):
        frames = {"THYAO": self.frame(), "STALE": self.frame(end="2026-12-10")}
        failed = [{"symbol": "MISS", "reasonCode": "NO_DATA", "reason": "Veri yok"}]
        with patch.object(scanner.session, "decision", return_value=("2026-12-11", "READY")), \
             patch.object(scanner, "load_tickers", return_value=["THYAO", "STALE", "MISS"]), \
             patch.object(scanner, "download_market", return_value=(frames, failed)), \
             patch.object(scanner, "load_previous_feed", return_value={}), \
             patch.object(scanner, "write_feed") as write, patch.object(scanner, "send_telegram") as send:
            self.assertEqual(scanner.main(), 0)
        feed = write.call_args.args[0]
        self.assertEqual(feed["status"], "Kısmi veri")
        self.assertEqual(feed["requestedSymbols"], 3)
        self.assertEqual(feed["failedSymbols"], 1)
        self.assertEqual(feed["dataUnavailable"], failed)
        self.assertEqual(feed["staleData"][0]["symbol"], "STALE")
        send.assert_not_called()
        self.assertIn("MISS", scanner.telegram_message(feed))
        self.assertIn("STALE", scanner.telegram_message(feed))

    def test_complete_report_stays_current(self):
        with patch.object(scanner.session, "decision", return_value=("2026-12-11", "READY")), \
             patch.object(scanner, "load_tickers", return_value=["THYAO"]), \
             patch.object(scanner, "download_market", return_value=({"THYAO": self.frame()}, [])), \
             patch.object(scanner, "load_previous_feed", return_value={}), \
             patch.object(scanner, "write_feed") as write, patch.object(scanner, "send_telegram"):
            self.assertEqual(scanner.main(), 0)
        self.assertEqual(write.call_args.args[0]["status"], "Güncel")

    def test_ticker_updates_are_unique_and_old_symbols_absent(self):
        symbols = scanner.load_tickers()
        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertTrue({"TRALT", "TRMET", "TRENJ", "EFOR", "EREGL", "YGYO"}.issubset(symbols))
        self.assertTrue({"KOZAA", "KOZAL", "IPEKE", "EFORC", "ARTI", "ROYAL"}.isdisjoint(symbols))


class FollowUpTests(unittest.TestCase):
    def point(self, close=110, sma5=108, sma8=106, sma13=103, volume=1.2):
        return {"close": close, "sma5": sma5, "sma8": sma8, "sma13": sma13, "volumeRatio": volume}

    def test_momentum_confirmation_uses_state_not_second_cross(self):
        status, reason = scanner.evaluate_status("momentum", self.point())
        self.assertEqual(status, "CONFIRMED")
        self.assertIn("üç ortalamanın üzerinde", reason)

    def test_low_volume_is_partial_confirmation(self):
        status, _ = scanner.evaluate_status("momentum", self.point(volume=0.75))
        self.assertEqual(status, "PARTIAL")

    def test_momentum_below_sma13_is_reversed(self):
        status, _ = scanner.evaluate_status("momentum", self.point(close=100))
        self.assertEqual(status, "REVERSED")

    def test_pullback_below_sma8_is_not_confirmed(self):
        status, _ = scanner.evaluate_status("pullback", self.point(close=104))
        self.assertEqual(status, "NOT_CONFIRMED")

    def test_tracking_creates_t1_t3_t5_once(self):
        dates = pd.bdate_range("2026-01-01", periods=32)
        close = [80 + index for index in range(32)]
        frame = pd.DataFrame({"Open": close, "High": [x + 1 for x in close], "Low": [x - 1 for x in close], "Close": close, "Volume": [1000] * 32}, index=dates)
        signal_date = dates[22].date().isoformat()
        item = {"symbol": "THYAO", "strategy": "momentum", "event": "ABOVE", "marketDate": signal_date,
                "close": close[22], "sma5": 100, "sma8": 98, "sma13": 95, "volumeRatio": 1.2, "reason": "Test"}
        tracking = [scanner.signal_track(item)]
        tracking, added = scanner.evaluate_tracking(tracking, {"THYAO": frame})
        self.assertEqual([check["offset"] for check in tracking[0]["checks"]], [1, 3, 5])
        self.assertEqual(len(added), 3)
        _, added_again = scanner.evaluate_tracking(tracking, {"THYAO": frame})
        self.assertEqual(added_again, [])

    def test_telegram_contains_follow_up_summary(self):
        message = scanner.telegram_message({"marketDate": "2026-01-02", "scannedSymbols": 540, "observations": [],
                                            "followUps": [{"status": "CONFIRMED", "symbol": "THYAO", "offset": 1, "label": "Teyit aldı"}]})
        self.assertIn("Takip özeti", message)
        self.assertIn("THYAO T+1 · Teyit aldı", message)
        self.assertIn("işlem emri değildir", message)

    def test_invalid_chat_id_does_not_fail_scan(self):
        fake_requests = SimpleNamespace(RequestException=Exception)
        with patch.dict(os.environ, {"TELEGRAM_TOKEN": "123:test", "TELEGRAM_CHAT_ID": "123:yanlis"}), \
             patch.dict(sys.modules, {"requests": fake_requests}):
            self.assertFalse(scanner.send_telegram("Test"))

    def test_telegram_http_error_is_nonfatal_and_description_is_safe(self):
        class Response:
            ok = False
            status_code = 400

            @staticmethod
            def json():
                return {"description": "Bad Request: chat not found"}

        fake_requests = SimpleNamespace(RequestException=Exception, post=lambda *args, **kwargs: Response())
        with patch.dict(os.environ, {"TELEGRAM_TOKEN": "123:test", "TELEGRAM_CHAT_ID": "123456789"}), \
             patch.dict(sys.modules, {"requests": fake_requests}):
            self.assertFalse(scanner.send_telegram("Test"))


if __name__ == "__main__":
    unittest.main()
