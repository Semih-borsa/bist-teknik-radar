import unittest
from datetime import datetime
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
            ("2027-01-04T16:00:00+00:00","CALENDAR_UNKNOWN"),
        ):
            with self.subTest(moment=moment):
                self.assertEqual(s.decision(datetime.fromisoformat(moment))[1],status)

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
