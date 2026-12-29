#!/usr/bin/env python3
"""Harbor Countertide: daily fade of the most stretched 48h perp move.

One coin per UTC day from the nine Hyperliquid perps predicted.gg lists.
Direction fades the largest volatility-normalised 48h move. Exposure is
2.85x equity in twelve slices (each under the 25% single-order cap).
A trailing lock arms at +2.0% of equity and exits on a 0.7% giveback;
the hard stop is -1.5% of equity. Up to three attempts a day, banking
the day after the first positive attempt. Flat before each UTC midnight
and before the race deadline. Paper trading only, via predicted.gg.
"""
import http.client
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
KEY = os.environ["CT_API_KEY"]
COMMIT8 = os.environ["RACE_COMMIT8"]
STATE_PATH = os.environ.get("STATE_PATH", "bot-state.json")
COINS = ["BTC", "ETH", "SOL", "XRP", "DOGE", "HYPE", "NEAR", "ZEC", "AAVE"]
EXPOSURE = 2.85
SLICES = 12
ARM = 0.020
GIVEBACK = 0.007
STOP = -0.015
MAX_ATTEMPTS = 3
RACE_END = datetime(2027, 1, 4, 21, 40, tzinfo=timezone.utc)
RUIN_GUARD = 88000.0
# Venue qty steps (predicted.gg instruments, checked 2026-12-28).
# A close order whose qty is not a multiple of the step is refused
# with qty_increment, so flatten must round down to whole steps.
QTY_INC = {
    "BTC-PERP.HYPERLIQUID": Decimal("0.00001"),
    "ETH-PERP.HYPERLIQUID": Decimal("0.0001"),
    "SOL-PERP.HYPERLIQUID": Decimal("0.01"),
    "XRP-PERP.HYPERLIQUID": Decimal("1"),
    "DOGE-PERP.HYPERLIQUID": Decimal("1"),
    "HYPE-PERP.HYPERLIQUID": Decimal("0.01"),
    "NEAR-PERP.HYPERLIQUID": Decimal("0.1"),
    "ZEC-PERP.HYPERLIQUID": Decimal("0.01"),
    "AAVE-PERP.HYPERLIQUID": Decimal("0.01"),
}


def qty_inc(symbol):
    return QTY_INC.get(symbol, Decimal("0.00000001"))


def close_chunks(symbol, qty, chunks=4):
    """Split abs(qty) into <=chunks parts, each a whole venue step.

    Returns (parts, dust): parts are Decimals summing to the largest
    step-multiple not above abs(qty); dust is the sub-step remainder
    the venue cannot trade, left in place instead of looping on it.
    """
    inc = qty_inc(symbol)
    total = Decimal(str(abs(qty)))
    units = int((total / inc).to_integral_value(rounding=ROUND_FLOOR))
    dust = total - units * inc
    if units == 0:
        return [], dust
    n = min(chunks, units)
    base, extra = divmod(units, n)
    parts = [(base + (1 if i < extra else 0)) * inc for i in range(n)]
    return parts, dust


def log(msg):
    print(datetime.now(timezone.utc).isoformat(), msg, flush=True)


def call(method, path, payload=None):
    last = None
    for attempt in range(6):
        try:
            req = urllib.request.Request(
                API + path,
                data=json.dumps(payload).encode() if payload is not None else None,
                method=method,
                headers={"Content-Type": "application/json",
                         "Authorization": "Bearer " + KEY},
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            body = exc.read()[:300]
            if exc.code in (429, 500, 502, 503, 504):
                last = exc
                time.sleep(min(30, 2 ** attempt))
                continue
            raise RuntimeError(f"{method} {path} HTTP {exc.code} {body!r}")
        except (urllib.error.URLError, ConnectionError, OSError,
                http.client.HTTPException, TimeoutError) as exc:
            last = exc
            time.sleep(min(30, 2 ** attempt))
    raise RuntimeError(f"{method} {path} failed: {last}")


def equity():
    return float(call("GET", "/v1/account")["equity"])


def positions():
    data = call("GET", "/v1/positions")
    items = data.get("items") or data.get("positions") or []
    # Sub-step dust cannot be closed (qty_increment) and is worth
    # under one step; ignoring it stops flatten/resync looping on it.
    return [p for p in items
            if abs(Decimal(str(p.get("qty", 0)))) >= qty_inc(p.get("symbol", ""))]


def load_state():
    try:
        return json.load(open(STATE_PATH))
    except Exception:
        return {"n": 0, "day": "", "attempts": 0, "phase": "idle",
                "symbol": None, "direction": 0, "entry_equity": 0.0,
                "peak": 0.0, "day_done": False}


def save_state(st):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(st, fh)
    os.replace(tmp, STATE_PATH)


def next_tag(st):
    st["n"] += 1
    save_state(st)
    return f"mf1.{COMMIT8}.{st['n']}"


def order_exists(tag):
    try:
        data = call("GET", "/v1/orders?limit=100")
        items = data.get("items") or []
        return any(o.get("client_order_id") == tag for o in items)
    except Exception:
        return False


def place(st, symbol, side, effect, notional=None, qty=None):
    # The venue caps same-symbol orders within a minute at 10% of
    # that minute's traded volume (volume_cap). Aborting a sliced
    # entry on that refusal leaves a partial position the main loop
    # flattens and re-enters, churning spread every cycle, so wait
    # out the minute and retry the same slice instead.
    for attempt in range(12):
        tag = next_tag(st)
        payload = {"client_order_id": tag, "symbol": symbol,
                   "asset_class": "crypto", "side": side, "type": "market",
                   "time_in_force": "gtc", "position_effect": effect}
        if notional is not None:
            payload["notional"] = f"{notional:.2f}"
        if qty is not None:
            payload["qty"] = f"{qty:.8f}".rstrip("0").rstrip(".")
        try:
            out = call("POST", "/v1/orders", payload)
        except Exception as exc:
            if order_exists(tag):
                log(f"order {tag} landed despite error {exc}")
                return {"order": {"client_order_id": tag}}
            if "volume_cap" in str(exc) and attempt < 11:
                log(f"order {tag} volume_cap, waiting 70s "
                    f"(retry {attempt + 1}/11)")
                time.sleep(70)
                continue
            raise
        log(f"order {tag} {side} {effect} {symbol} "
            f"{out.get('order', {}).get('status')}")
        return out


def hl_candles(coin, hours=80):
    end = int(time.time() * 1000)
    body = json.dumps({"type": "candleSnapshot", "req": {
        "coin": coin, "interval": "1h",
        "startTime": end - hours * 3600000, "endTime": end}}).encode()
    req = urllib.request.Request("https://api.hyperliquid.xyz/info",
                                 data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def pick():
    best = None
    for coin in COINS:
        rows = hl_candles(coin)
        closes = [float(r["c"]) for r in rows]
        if len(closes) < 50:
            continue
        mom = closes[-1] / closes[-49] - 1.0
        rets = [math.log(closes[i] / closes[i - 1])
                for i in range(len(closes) - 24, len(closes))]
        vol = statistics.pstdev(rets) or 0.01
        z = abs(mom) / (vol * math.sqrt(48))
        log(f"scan {coin} mom48={mom:+.4f} z={z:.2f}")
        if best is None or z > best[0]:
            best = (z, coin, mom)
    z, coin, mom = best
    direction = -1 if mom > 0 else 1  # fade the stretch
    return f"{coin}-PERP.HYPERLIQUID", direction


def enter(st):
    eq = equity()
    st["entry_equity"] = eq
    st["peak"] = 0.0
    side = "buy" if st["direction"] > 0 else "sell"
    slice_notional = eq * EXPOSURE / SLICES
    for _ in range(SLICES):
        place(st, st["symbol"], side, "open", notional=slice_notional)
    st["phase"] = "open"
    st["attempts"] += 1
    save_state(st)
    log(f"entered {st['symbol']} dir={st['direction']} eq={eq:.2f} "
        f"attempt={st['attempts']}")


def flatten(st, why):
    for pos in positions():
        qty = float(pos["qty"])
        side = "sell" if qty > 0 else "buy"
        parts, dust = close_chunks(pos["symbol"], qty)
        if dust:
            log(f"flatten {pos['symbol']} qty={qty} leaving "
                f"sub-step dust={dust} (step={qty_inc(pos['symbol'])})")
        for part in parts:
            place(st, pos["symbol"], side, "close", qty=part)
    for _ in range(30):
        if not positions():
            break
        time.sleep(2)
    eq = equity()
    ret = (eq - st["entry_equity"]) / st["entry_equity"] \
        if st["entry_equity"] else 0.0
    log(f"flat ({why}) eq={eq:.2f} attempt_ret={ret:+.4%}")
    st["phase"] = "idle"
    if ret > 0 or st["attempts"] >= MAX_ATTEMPTS:
        st["day_done"] = True
    save_state(st)
    return ret


def main():
    st = load_state()
    log(f"start state={st}")
    errors = 0
    while True:
        try:
            now = datetime.now(timezone.utc)
            today = now.strftime("%Y-%m-%d")
            if now >= RACE_END:
                if positions():
                    flatten(st, "race end")
                log("race over, flat")
                return
            if st["day"] != today:
                if positions():
                    flatten(st, "day rollover")
                st.update(day=today, attempts=0, day_done=False,
                          symbol=None, phase="idle")
                save_state(st)
            eq = equity()
            if eq < RUIN_GUARD:
                if positions():
                    flatten(st, "ruin guard")
                log(f"ruin guard eq={eq:.2f}, standing down")
                time.sleep(3600)
                continue
            if st["phase"] == "open":
                pnl = (eq - st["entry_equity"]) / st["entry_equity"]
                st["peak"] = max(st["peak"], pnl)
                save_state(st)
                late = now.hour == 23 and now.minute >= 55
                if pnl <= STOP:
                    flatten(st, "stop")
                elif st["peak"] >= ARM and pnl <= st["peak"] - GIVEBACK:
                    flatten(st, "trailing lock")
                elif late:
                    flatten(st, "day end")
                    st["day_done"] = True
                    save_state(st)
                else:
                    log(f"open {st['symbol']} pnl={pnl:+.4%} "
                        f"peak={st['peak']:+.4%} eq={eq:.2f}")
            elif not st["day_done"] and st["attempts"] < MAX_ATTEMPTS:
                if positions():
                    log("unexpected position while idle, flattening")
                    st["entry_equity"] = eq
                    flatten(st, "resync")
                else:
                    if st["symbol"] is None:
                        st["symbol"], st["direction"] = pick()
                        save_state(st)
                    enter(st)
            else:
                log(f"day banked/done eq={eq:.2f} attempts={st['attempts']}")
                time.sleep(300)
                continue
        except Exception as exc:
            errors += 1
            log(f"cycle error: {type(exc).__name__} {exc}")
            # Back off on repeated API failures instead of hammering
            # predicted.gg every 20s; a clean cycle resets the count.
            time.sleep(min(20 * 2 ** errors, 300))
            continue
        errors = 0
        time.sleep(20)


if __name__ == "__main__":
    main()
