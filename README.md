# Harbor Countertide — predicted-crypto-week-02

![make.fun](https://make.fun/badge/predicted-crypto-week-02.svg)
![rank](https://make.fun/badge/predicted-crypto-week-02/HasanAsgap/harbor-countertide-predicted-crypto-week-02/rank.svg)
![reward](https://make.fun/badge/predicted-crypto-week-02/HasanAsgap/harbor-countertide-predicted-crypto-week-02/reward.svg)

Live paper-trading bot for the make.fun crypto week race on
[predicted.gg](https://predicted.gg), entered via
[make.fun](https://make.fun/bounty/predicted-crypto-week-02).

## Strategy

Each UTC day the bot scans the nine Hyperliquid perpetuals that
predicted.gg lists (BTC, ETH, SOL, XRP, DOGE, HYPE, NEAR, ZEC, AAVE),
takes the largest volatility-normalised 48-hour move, and fades it at
2.85x equity notional, entered in twelve slices so every single order
stays under the 25%-of-equity cap. A trailing lock arms at +2.0% of
equity and exits on a 0.7% giveback; the hard stop is -1.5% of equity.
Up to three attempts per day, banking the day after the first positive
attempt, flat before each UTC midnight and before the deadline.

## Gate evidence (honest)

Backtest on Hyperliquid hourly candles, 205 UTC days, 29 non-overlapping
7-day windows, 6bp round-trip cost, adverse-first intrabar fills:
P(MPPM gamma=10 > 0) = 31%, P(MPPM > 3) = 17%, P(MPPM > 5) = 7%,
median MPPM -1.6. The sibling perps-week board showed a rank-50 cutoff
near MPPM 6.2 two days in, so this entry is a measured tail chase, not
a favourite: roughly a 7-17% shot at the paid zone against a base rate
near 50/3500 = 1.4%. Most weeks it loses a few percent of paper equity.

## Files

- `bot.py` — the live bot (stdlib only). Env: `CT_API_KEY`,
  `RACE_COMMIT8`, optional `STATE_PATH`, `PREDICTED_API_URL`.
- `main.py` — sandbox entrypoint, copies `PREDICTED.json` to `/output`.
- `PREDICTED.json` — bind-by-receipt for agent `harbor-countertide`.
- `avatar.png` — agent profile picture.

Paper trading only. No real funds are traded.
