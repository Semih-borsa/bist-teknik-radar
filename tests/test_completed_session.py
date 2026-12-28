import unittest
from datetime import date, datetime
from unittest.mock import patch
import pandas as pd
from automation import completed_session as s, scanner, nadaraya

DAY = "2026-12-16"
def frame(end, periods=30):
    return pd.DataFrame({"Open":1.0,"High":2.0,"Low":1.0,"Close":2.0,"Volume":10.0},
                        index=pd.date_range(end=end,periods=periods,freq="B"))

class SessionTests(unittest.TestCase):
    def test_clock(self):
        for moment,status in (
            ("2026-12-15T12:06:10+00:00","BEFORE_COMPLETED_SESSION"),
            ("2026-12-16T07:25:05+00:00","BEFORE_COMPLETED_SESSION"),
            ("2026-12-16T15:24:59+00:00","BEFORE_COMPLETED_SESSION"),
            ("2026-12-16T15:25:00+00:00","READY"),
            ("2026-12-19T16:00:00+00:00","MARKET_CLOSED"),
            ("2026-10-29T16:00:00+00:00","MARKET_CLOSED"),
            ("2026-10-28T11:00:00+00:00","BEFORE_COMPLETED_SESSION"),
            ("2027-01-04T16:00:00+00:00","READY"),
            ("2028-01-03T16:00:00+00:00","CALENDAR_UNKNOWN"),
        ):
            with self.subTest(moment=moment):
                self.assertEqual(s.decision(datetime.fromisoformat(moment))[1],status)

    def test_2027_official_holiday_calendar(self):
        holidays = (
            "01-01", "03-09", "03-10", "03-11", "04-23", "05-01",
            "05-15", "05-16", "05-17", "05-18", "05-19", "07-15",
            "08-30", "10-29",
        )
        for holiday in holidays:
            day = "2027-" + holiday
            with self.subTest(day=day):
                self.assertFalse(s.is_session(date.fromisoformat(day)))
                self.assertEqual(s.decision(datetime.fromisoformat(day + "T18:25:00+03:00")),
                                 (None, "MARKET_CLOSED"))
        for session in ("2027-03-08", "2027-10-28"):
            with self.subTest(session=session):
                self.assertTrue(s.is_session(date.fromisoformat(session)))
                self.assertEqual(s.decision(datetime.fromisoformat(session + "T13:30:00+03:00")),
                                 (None, "BEFORE_COMPLETED_SESSION"))
                self.assertEqual(s.decision(datetime.fromisoformat(session + "T18:25:00+03:00")),
                                 (session, "READY"))
        for day in ("2026-12-30", "2026-12-31", "2027-01-04"):
            with self.subTest(day=day):
                self.assertEqual(s.decision(datetime.fromisoformat(day + "T18:24:59+03:00")),
                                 (None, "BEFORE_COMPLETED_SESSION"))
                self.assertEqual(s.decision(datetime.fromisoformat(day + "T18:25:00+03:00")),
                                 (day, "READY"))

    def test_followups_cross_year_and_bayram(self):
        cases = (
            ("2026-12-30", 1, "2026-12-31"),
            ("2026-12-31", 1, "2027-01-04"),
            ("2026-12-31", 3, "2027-01-06"),
            ("2026-12-31", 5, "2027-01-08"),
            ("2027-03-05", 1, "2027-03-08"),
            ("2027-03-08", 1, "2027-03-12"),
            ("2027-05-14", 1, "2027-05-20"),
            ("2027-10-28", 1, "2027-11-01"),
            ("2027-01-01", 1, None),
            ("2027-12-31", 1, None),
        )
        for signal, offset, result in cases:
            with self.subTest(signal=signal, offset=offset):
                self.assertEqual(s.followup_date(signal, offset), result)

    def test_2027_entry_points_skip_holidays_unknown_year_and_early_sessions(self):
        for instant in ("2027-01-01T18:25:00+03:00", "2027-03-09T18:25:00+03:00",
                        "2027-01-04T18:24:59+03:00", "2028-01-03T18:25:00+03:00"):
            for mod in scanner, nadaraya:
                with self.subTest(instant=instant, module=mod.__name__), patch.dict("os.environ", {"BIST_SCAN_STARTED_AT":instant}), patch.object(mod,"download_market") as dl, patch.object(mod,"write_feed") as write, patch.object(scanner,"send_telegram") as telegram:
                    self.assertEqual(mod.main(),0)
                    dl.assert_not_called()
                    write.assert_not_called()
                    telegram.assert_not_called()

    def test_duplicates_stale_and_future(self):
        daily=frame(DAY)
        duplicate=daily.iloc[-1:].copy()
        utc=daily.copy()
        utc.index=utc.index.tz_localize("Europe/Istanbul").tz_convert("UTC")
        good=pd.concat([daily,duplicate,frame("2026-12-17",1)])
        conflict=duplicate.assign(Close=5)
        failed=[]
        current, stale=s.partition_frames({"AAA":good,"BBB":frame("2026-12-15"),"CCC":pd.concat([daily,conflict]),"DDD":utc},failed,DAY)
        self.assertEqual(set(current),{"AAA","DDD"})
        self.assertEqual(len(current["AAA"]),len(daily))
        self.assertEqual(stale[0]["symbol"],"BBB")
        self.assertEqual(failed[0]["reasonCode"],"CONFLICTING_DAILY_BAR")

    def test_entry_points_skip_before_any_io(self):
        for mod in scanner,nadaraya:
            with patch.object(s,"decision",return_value=(None,"BEFORE_COMPLETED_SESSION")), patch.object(mod,"download_market") as dl, patch.object(mod,"write_feed") as write:
                self.assertEqual(mod.main(),0); dl.assert_not_called(); write.assert_not_called()

    def test_entry_points_filter_mixed_and_never_publish_all_stale(self):
        for mod,fn in [(scanner,"observation"),(nadaraya,"scan_nadaraya")]:
            analyzer_result=[] if mod is scanner else ([],0)
            anc={"sessionValidation":"BIST_CLOSE_GATE_V1","marketDate":DAY}
            prev="load_previous_feed" if mod is scanner else "load_feed"
            with patch.object(s,"decision",return_value=(DAY,"READY")), patch.object(mod,prev,return_value=anc), patch.object(mod,"load_tickers",return_value=["AAA","BBB"]), patch.object(mod,"download_market",return_value=({"AAA":frame(DAY),"BBB":frame("2026-12-15")},[])), patch.object(mod,fn,return_value=analyzer_result) as calculate, patch.object(mod,"write_feed") as write, patch.object(scanner,"send_telegram") as tg:
                self.assertEqual(mod.main(),0); write.assert_called_once(); tg.assert_not_called()
                self.assertEqual(calculate.call_args.args[0] if mod is scanner else set(calculate.call_args.args[0]), "AAA" if mod is scanner else {"AAA"})
            with patch.object(s,"decision",return_value=(DAY,"READY")), patch.object(mod,prev,return_value=anc), patch.object(mod,"load_tickers",return_value=["BBB"]), patch.object(mod,"download_market",return_value=({"BBB":frame("2026-12-15")},[])), patch.object(mod,"write_feed") as write, patch.object(scanner,"send_telegram") as tg:
                self.assertEqual(mod.main(),0); write.assert_not_called(); tg.assert_not_called()

    def test_followup_dates_and_quarantine(self):
        self.assertEqual(s.followup_date("2026-10-28",1),"2026-10-30")
        older={"id":"older","signalDate":"2026-12-14","checks":[{"offset":1,"marketDate":"2026-12-15","status":"CONFIRMED"}],"latestStatus":"CONFIRMED"}
        suspect={"id":"suspect","signalDate":DAY,"checks":[]}
        clean, archived=s.quarantine({"tracking":[older,suspect]}, scanner.track_id,scanner.signal_track)
        self.assertEqual(len(clean["tracking"]),1)
        self.assertEqual(clean["tracking"][0]["latestStatus"],"WAITING")
        self.assertEqual(set(archived),{"check:older:1:2026-12-15","signal:suspect"})
        self.assertEqual(older["checks"][0]["status"],"CONFIRMED")
        prepared=frame(DAY).drop(pd.Timestamp("2026-12-15"))
        retained={"id":"a","symbol":"AAA","signalDate":"2026-12-14","checks":[],"strategy":"momentum","event":"x"}
        self.assertEqual(scanner.evaluate_tracking([retained],{"AAA":prepared})[1],[])

class OvernightTests(unittest.TestCase):
    def test_late_job_and_cutoff(self):
        cases = [
            ("2026-12-17T01:41:00+03:00", (DAY,"OVERNIGHT_CATCH_UP")),
            ("2026-12-17T05:59:59+03:00", (DAY,"OVERNIGHT_CATCH_UP")),
            ("2026-12-17T06:00:00+03:00", (None,"BEFORE_COMPLETED_SESSION")),
            ("2026-12-19T00:17:00+03:00", ("2026-12-18","OVERNIGHT_CATCH_UP")),
            ("2026-12-20T00:17:00+03:00", (None,"MARKET_CLOSED")),
            ("2026-12-21T00:17:00+03:00", (None,"BEFORE_COMPLETED_SESSION")),
            ("2026-10-30T00:17:00+03:00", (None,"BEFORE_COMPLETED_SESSION")),
            ("2027-01-01T00:17:00+03:00", ("2026-12-31","OVERNIGHT_CATCH_UP")),
            ("2027-01-01T05:59:59+03:00", ("2026-12-31","OVERNIGHT_CATCH_UP")),
            ("2027-01-01T06:00:00+03:00", (None,"MARKET_CLOSED")),
            ("2028-01-01T00:17:00+03:00", (None,"CALENDAR_UNKNOWN")),
        ]
        for instant, result in cases:
            with self.subTest(instant=instant):
                self.assertEqual(s.decision(datetime.fromisoformat(instant)),result)

    def test_both_main_entrypoints_use_job_start_and_ignore_intraday_rows(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import json
        completed=frame(DAY,180)
        input_frames={"AAA":pd.concat([completed,frame("2026-12-17",1)]),"STALE":frame("2026-12-15")}
        with TemporaryDirectory() as tmp:
            feed=Path(tmp)/"feed.json"
            with patch.dict("os.environ",{"BIST_SCAN_STARTED_AT":"2026-12-16T22:41:00+00:00"}), patch.object(scanner,"FEED_PATH",feed), patch.object(nadaraya,"FEED_PATH",feed), patch.object(scanner,"download_market",return_value=(input_frames,[])), patch.object(nadaraya,"download_market",return_value=(input_frames,[])), patch.object(scanner,"send_telegram") as telegram:
                self.assertEqual(scanner.main(),0)
                self.assertEqual(nadaraya.main(),0)
                report=json.loads(feed.read_text())
                self.assertEqual(report["marketDate"],DAY)
                self.assertEqual(report["nadarayaMarketDate"],DAY)
                self.assertEqual(report["sessionRunMode"],"OVERNIGHT_CATCH_UP")
                self.assertEqual(report["nadarayaSessionRunMode"],"OVERNIGHT_CATCH_UP")
                self.assertEqual(report["scannedSymbols"],1)
                self.assertEqual(report["nadarayaStats"]["availableSymbols"],1)
                self.assertTrue(all(r["marketDate"]==DAY for r in report["observations"]+report["nadaraya"]))
                telegram.assert_not_called()

    def test_cross_year_entry_points_use_final_close_and_first_new_session(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import json
        cases = (("2027-01-01T00:17:00+03:00", "2026-12-31", "OVERNIGHT_CATCH_UP"),
                 ("2027-01-04T18:25:00+03:00", "2027-01-04", "READY"))
        for instant, expected, mode in cases:
            completed = frame(expected, 180)
            future = frame("2027-01-05", 1)
            frames = {"AAA":pd.concat([completed, future]), "STALE":frame("2026-12-30")}
            with self.subTest(instant=instant), TemporaryDirectory() as tmp:
                feed = Path(tmp)/"feed.json"
                with patch.dict("os.environ",{"BIST_SCAN_STARTED_AT":instant}), patch.object(scanner,"FEED_PATH",feed), patch.object(nadaraya,"FEED_PATH",feed), patch.object(scanner,"load_tickers",return_value=list(frames)), patch.object(nadaraya,"load_tickers",return_value=list(frames)), patch.object(scanner,"download_market",return_value=(frames,[])), patch.object(nadaraya,"download_market",return_value=(frames,[])), patch.object(scanner,"send_telegram") as telegram:
                    self.assertEqual(scanner.main(),0)
                    self.assertEqual(nadaraya.main(),0)
                    report=json.loads(feed.read_text())
                    self.assertEqual(report["marketDate"],expected)
                    self.assertEqual(report["nadarayaMarketDate"],expected)
                    self.assertEqual(report["sessionRunMode"],mode)
                    self.assertEqual(report["nadarayaSessionRunMode"],mode)
                    self.assertEqual(report["scannedSymbols"],1)
                    self.assertEqual(report["nadarayaStats"]["availableSymbols"],1)
                    self.assertTrue(all(r["marketDate"]==expected for r in report["observations"]+report["nadaraya"]))
                    telegram.assert_not_called()

    def test_late_run_does_not_replace_newer_or_complete_close(self):
        for day, status in [("2026-12-17","Kısmi veri"), (DAY,"Güncel")]:
            prior={"marketDate":day,"status":status,"sessionValidation":"BIST_CLOSE_GATE_V1",
                   "nadarayaStatus":"Güncel","nadarayaMarketDate":day}
            for module in (scanner,nadaraya):
                fn="load_previous_feed" if module is scanner else "load_feed"
                with patch.dict("os.environ",{"BIST_SCAN_STARTED_AT":"2026-12-16T22:41:00+00:00"}), patch.object(module,fn,return_value=prior), patch.object(module,"download_market") as fetch, patch.object(module,"write_feed") as write:
                    self.assertEqual(module.main(),0); fetch.assert_not_called();write.assert_not_called()

    def test_bad_pinned_clock_fails_closed(self):
        for raw in ("bad","2026-12-17T01:41:00"):
            with patch.dict("os.environ",{"BIST_SCAN_STARTED_AT":raw}):
                self.assertEqual(s.decision(),(None,"INVALID_SCAN_CLOCK"))
