"""Offline BIST Pay Piyasası session validation for both scanners."""
import os
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

ISTANBUL = ZoneInfo("Europe/Istanbul")
# Official session ends at 18:10 TRT. Wait a further 15 min for daily data.
CLOSE_GATE = time(18, 25)
CATCH_UP_END = time(6, 0)
# https://www.borsaistanbul.com/resmi-tatil-gunleri
CLOSED = {
    2025: "01-01 03-31 04-01 04-23 05-01 05-19 06-06 06-07 06-08 06-09 07-15 08-30 10-29",
    2026: "01-01 03-20 03-21 03-22 04-23 05-01 05-19 05-27 05-28 05-29 05-30 07-15 08-30 10-29",
    # BIST Pay Piyasası 2027 tatil tablosu (22.12.2026, 54724 sayılı duyuru, Ek-3):
    # https://www.borsaistanbul.com/files/pay-piyasas%C4%B1-2027-y%C4%B1l%C4%B1-tatil-tablosu.pdf
    2027: "01-01 03-09 03-10 03-11 04-23 05-01 05-15 05-16 05-17 05-18 05-19 07-15 08-30 10-29",
}
# Half sessions (2027-03-08 and 2027-10-28 included) are valid for tracking,
# but scans still wait until 18:25.
SNAPSHOTS = {
    "2026-12-15": "b573316f790770447172e88fc4bc8bb88034a9a3",
    "2026-12-16": "3f8e578e22d515b3244adbb7ab675340063f7970",
}

def is_session(day):
    return day.year in CLOSED and day.weekday() < 5 and day.isoformat()[5:] not in CLOSED[day.year].split()

def decision(now=None):
    if now is None:
        # Pin the same start time for both scanner steps in one workflow run.
        pinned = os.environ.get("BIST_SCAN_STARTED_AT")
        try:
            now = datetime.fromisoformat(pinned) if pinned else datetime.now(timezone.utc)
        except ValueError:
            return None, "INVALID_SCAN_CLOCK"
        if now.utcoffset() is None:
            return None, "INVALID_SCAN_CLOCK"
    if now.utcoffset() is None:
        raise ValueError("Saat dilimi gerekli.")
    local = now.astimezone(ISTANBUL)
    day = local.date()
    if day.year not in CLOSED:
        return None, "CALENDAR_UNKNOWN"
    # Only the immediately preceding civil date can be recovered. No weekend
    # backfill, guessed calendar year, or use of today's intraday bar.
    if local.time() < CATCH_UP_END:
        prior = day - timedelta(days=1)
        if is_session(prior):
            return prior.isoformat(), "OVERNIGHT_CATCH_UP"
    if not is_session(day):
        return None, "MARKET_CLOSED"
    if local.time() < CLOSE_GATE:
        return None, "BEFORE_COMPLETED_SESSION"
    return day.isoformat(), "READY"

def frame_for_session(frame, expected):
    """Normalize exchange dates; collapse identical rows, reject conflicting OHLCV."""
    if frame.empty:
        return frame, None
    frame = frame.copy()
    dates = frame.index
    if dates.tz is not None:
        dates = dates.tz_convert(ISTANBUL).tz_localize(None)
    good = ~dates.isna()
    frame = frame.loc[good].copy()
    frame.index = dates[good].normalize()
    frame = frame.loc[frame.index <= expected].sort_index()
    for _, rows in frame.loc[frame.index.duplicated(keep=False)].groupby(level=0):
        if len(rows.drop_duplicates()) > 1:
            return frame.iloc[:0], "CONFLICTING_DAILY_BAR"
    return frame.loc[~frame.index.duplicated(keep="first")], None

def partition_frames(frames, failed, expected, minimum=25):
    current, stale = {}, []
    for symbol, raw in sorted(frames.items()):
        frame, error = frame_for_session(raw, expected)
        last = frame.index[-1].date().isoformat() if not frame.empty else None
        if error or last is None:
            failed.append({"symbol":symbol, "reasonCode":error or "NO_DATA", "reason":"Geçerli tekil kapanış barı yok."})
        elif last != expected:
            stale.append({"symbol":symbol, "lastMarketDate":last, "reasonCode":"STALE_DATA", "reason":"Beklenen seansın kapanışı yok."})
        elif len(frame) < minimum:
            failed.append({"symbol":symbol, "reasonCode":"INSUFFICIENT_HISTORY", "reason":"Yeterli geçmiş yok.", "availableBars":len(frame), "requiredBars":minimum})
        else:
            current[symbol] = frame
    return current, stale

def followup_date(signal, offset):
    """Do not advance the offset just because a symbol is missing a market day."""
    day = date.fromisoformat(signal)
    if not is_session(day):
        return None
    while offset:
        day += timedelta(days=1)
        if day.year not in CLOSED:
            return None
        if is_session(day):
            offset -= 1
    return day.isoformat()

def quarantine(previous, track_id, signal_track):
    """Non-destructive segregation of two verified pre-close run dates."""
    quarantine = dict(previous.get("provisionalQuarantine") or {})
    tracks = []
    known = previous.get("sessionValidation") in ("BIST_CLOSE_GATE_V1", "LEGACY_QUARANTINED")
    for track in previous.get("tracking", []):
        if not isinstance(track, dict) or not isinstance(track.get("id"), str):
            continue
        ident, day = track["id"], track.get("signalDate")
        if not known and day in SNAPSHOTS:
            quarantine.setdefault("signal:"+ident, {"reason":"PRE_CLOSE_RUN", "sourceCommit":SNAPSHOTS[day], "record":track})
            continue
        checks = []
        for check in track.get("checks") or []:
            if not isinstance(check, dict):
                continue
            day = check.get("marketDate")
            if not known and day in SNAPSHOTS:
                quarantine.setdefault("check:"+ident+":"+str(check.get("offset"))+":"+day,
                                      {"reason":"PRE_CLOSE_RUN", "sourceCommit":SNAPSHOTS[day], "record":check, "trackId":ident})
            else:
                checks.append(check)
        if checks:
            status, reason = checks[-1].get("status"), checks[-1].get("reason")
        else:
            status, reason = "WAITING", "Sonraki işlem günü verisi bekleniyor."
        tracks.append({**track, "checks":checks, "latestStatus":status, "latestReason":reason})
    legacy_observations = []
    for item in previous.get("observations", []):
        if not known and isinstance(item, dict) and item.get("marketDate") in SNAPSHOTS:
            if all(item.get(key) is not None for key in ("symbol","strategy","event","marketDate","close","sma5","sma8","sma13")):
                ident = track_id(item)
                quarantine.setdefault("signal:"+ident, {"reason":"PRE_CLOSE_RUN","sourceCommit":SNAPSHOTS[item["marketDate"]],"record":signal_track(item)})
        else:
            legacy_observations.append(item)
    return {**previous, "tracking":tracks, "observations":legacy_observations}, quarantine
