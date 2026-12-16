"""Offline one-time migration; no provider or Telegram calls."""
import json
import sys
from pathlib import Path
from scanner import track_id, signal_track
from completed_session import SNAPSHOTS, quarantine

def recover(current, earlier):
    clean, records = quarantine(current, track_id, signal_track)
    _, older_records = quarantine(earlier, track_id, signal_track)
    # The latest snapshot is preferred for the active record lineage; the exact old
    # bytes remain in Git. Add quarantined IDs that dropped out of the 750 cap.
    for k,v in older_records.items():
        records.setdefault(k,v)
    return {"version":2, "trackingVersion":1,
            "updatedAt":current["updatedAt"], "marketDate":None,
            "status":"Doğrulanmış kapanış bekleniyor",
            "requestedSymbols":current.get("requestedSymbols",0),
            "scannedSymbols":0, "failedSymbols":0, "dataUnavailable":[], "staleData":[],
            "observations":[], "followUps":[], "tracking":clean["tracking"],
            "nadarayaStatus":"Doğrulanmış kapanış bekleniyor", "nadaraya":[],
            "sessionValidation":"LEGACY_QUARANTINED",
            "provisionalQuarantine":records, "provisionalSnapshots":SNAPSHOTS}

if __name__ == "__main__":
    current, earlier, output = map(Path,sys.argv[1:])
    c,e=(json.loads(f.read_text(encoding="utf-8")) for f in (current,earlier))
    if (c.get("updatedAt","")[:16], e.get("updatedAt","")[:16]) != ("2026-12-16T07:25","2026-12-15T12:06"):
        raise SystemExit("Beklenen iki kaynak görüntü değil.")
    result=recover(c,e)
    with output.open("x",encoding="utf-8") as out:
        out.write(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
