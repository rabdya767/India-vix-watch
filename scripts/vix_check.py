#!/usr/bin/env python3
"""India VIX watcher. Stdlib only. Never trades, only reports."""
import csv
import http.cookiejar
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
BUY_ABOVE = float(os.getenv("BUY_ABOVE") or 25)    # placeholder, tune it
SELL_BELOW = float(os.getenv("SELL_BELOW") or 13)  # placeholder, tune it
MISMATCH_PCT = 1.0
STATE_FILE = "state.json"
LOG_FILE = "vix_log.csv"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
MANUAL = os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"


def fetch_yahoo():
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%5EINDIAVIX"
           "?range=10d&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.load(r)["chart"]["result"][0]
    closes = res["indicators"]["quote"][0]["close"]
    pairs = [(ts, c) for ts, c in zip(res["timestamp"], closes) if c is not None]
    ts, close = pairs[-1]
    day = datetime.fromtimestamp(ts, IST).date().isoformat()
    return day, round(close, 2)


def fetch_nse():
    """Best effort. NSE often blocks cloud IPs, so failure is non-fatal."""
    try:
        jar = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        hdr = [("User-Agent", UA), ("Accept", "application/json,text/html,*/*"),
               ("Accept-Language", "en-US,en;q=0.9"),
               ("Referer", "https://www.nseindia.com/")]
        op.addheaders = hdr
        op.open("https://www.nseindia.com/", timeout=20).read()
        data = json.load(op.open("https://www.nseindia.com/api/allIndices", timeout=20))
        for row in data["data"]:
            if row.get("indexSymbol") == "INDIA VIX":
                return round(float(row["last"]), 2)
    except Exception as e:  # noqa: BLE001
        print(f"NSE check unavailable: {e}")
    return None


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"status": "OUT"}


def save_state(s):
    with open(STATE_FILE, "w") as f:
        json.dump(s, f, indent=2)


def log_close(day, close, status):
    rows = []
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE) as f:
            rows = list(csv.reader(f))[1:]
    if not any(r and r[0] == day for r in rows):
        rows.append([day, close, status])
    with open(LOG_FILE, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "india_vix_close", "status"])
        w.writerows(rows)


def emit(result, subject, body, notify):
    print(f"{result}: {subject}\n{body}")
    out = os.getenv("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"result={result}\nsubject={subject}\nnotify={str(notify).lower()}\n")
            f.write(f"body<<EOF_BODY\n{body}\nEOF_BODY\n")


def main():
    state = load_state()
    override = (os.getenv("STATUS_OVERRIDE") or "").strip().upper()
    if override in ("IN", "OUT"):
        state["status"] = override
        save_state(state)
    status = state["status"]

    day, close = fetch_yahoo()
    nse = fetch_nse()
    today = datetime.now(IST).date().isoformat()

    if nse is not None and abs(nse - close) / close * 100 > MISMATCH_PCT:
        emit("MISMATCH", "India VIX: sources disagree, check manually",
             f"Yahoo ({day}): {close}\nNSE: {nse}\nNo signal evaluated, nothing logged.",
             True)
        return

    if day != today and not MANUAL:
        emit("MARKET_CLOSED", "India VIX: no new close today",
             f"Latest data is for {day}, today is {today} (holiday?).", False)
        return

    log_close(day, close, status)
    src = f"Yahoo {close}" + (f", NSE {nse}" if nse is not None else ", NSE unavailable (single source)")
    th = f"Rules: BUY if OUT and close > {BUY_ABOVE}; SELL if IN and close < {SELL_BELOW}."

    if status == "OUT" and close > BUY_ABOVE:
        emit("BUY_SIGNAL", f"BUY SIGNAL: India VIX closed {close}",
             f"Date: {day}\nStatus: OUT\n{src}\n{th}\n\n"
             "Place the trade yourself, then run the workflow manually with status = IN.", True)
    elif status == "IN" and close < SELL_BELOW:
        emit("SELL_SIGNAL", f"SELL SIGNAL: India VIX closed {close}",
             f"Date: {day}\nStatus: IN\n{src}\n{th}\n\n"
             "Place the trade yourself, then run the workflow manually with status = OUT.", True)
    else:
        emit("NO_SIGNAL", f"India VIX {close}: NO SIGNAL",
             f"Date: {day}\nStatus: {status}\n{src}\n{th}", False)


if __name__ == "__main__":
    main()
