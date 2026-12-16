# Pump.fun 6H Paper Trading Sprint — dip-bounce bot

[![make.fun · u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5](https://make.fun/badge/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5/fsrx123/pump-paper-trading-sprint/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5/fsrx123/pump-paper-trading-sprint/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-pump-fun-6h-paper-trading-608f15d5)

Entry for the make.fun bounty **Pump.fun 6H Paper Trading Sprint: Free Entry,
Top 10 Paid** by @fusu888. A deterministic paper-trading bot for the house
`pumpfun-replay` template (`agent-fun/replay/v2`, NDJSON on stdin/stdout),
ranked by net PnL in SOL over a frozen 6-hour window of pump.fun
bonding-curve events. Capital 10 SOL, at most 5 open positions, orders capped
at 1% of a curve's real reserves.

## Strategy

Most fresh pump.fun coins die within minutes, and every round trip pays about
2.5% in protocol + creator fees plus transaction fees. Chasing momentum
therefore bleeds fees. This bot trades rarely, and only on curves that have
already proven they can hold real SOL:

**Entry** (all must hold):

- Real quote reserves between 15 and 60 SOL — established, not yet graduating
- At least 120 trades and 40 distinct buyers seen
- Price at least 20% below its peak — a real dip, not chasing the top
- Recent flow (~750 slots) buy-dominated: ≥65% of SOL volume is buys, net
  buy flow ≥ 2 SOL, and price already bounced ≥3% off its recent low

**Exits** (first trigger wins, full position):

- Take profit +35%, stop loss −6%
- Trailing stop: arms at +10%, exits 7% below the peak mark
- Flow reversal: recent sell share ≥65% with net sell flow ≥ 0.8 SOL
- Time stop after ~1000 slots (~7 minutes)

**Sizing:** 0.25 SOL per trade, never above the 1%-of-reserves order cap,
300 bps slippage guard. Candidates are ranked by net buy flow. These
thresholds came from local grading: a looser first version traded 135 coins
and lost 0.77 SOL to fees and churn; tightening the filters cut that to 34
round trips.

**Guardrail pacing:** the template needs a ≥0.01 SOL round trip on at least
20 coins and max drawdown ≤50%. If the bot is behind that pace after ~3
hours, it loosens to small 0.03 SOL probe trades on any active established
curve until the count is safe, rather than forcing bad trades early.

## Layout

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bot.py` — the kit's replay-protocol shim, copied unchanged
- `LICENSE` — MIT, © 2026 fusu888
- `.makefun/owner.json` — payout wallet claim file

## Local grade

Graded with the kit's `grade-local --driver process` on the published dev
window (128,058 events; local Python 3.12 shimmed as 3.13, so the result
hash differs from the server's): net PnL −0.144 SOL (90% interval
−0.305…+0.028), 34 round trips over 34 coins, win rate 17.6%, max drawdown
2.3%, guardrails met, two executions reproduced byte for byte. Honest read:
roughly breakeven-to-slightly-negative on this sample — fees were about
0.106 SOL of the loss — and the final window is a fresh 6-hour sample, so
this is variance-exposed, not a proven edge. The selectivity is deliberate:
in a field of thousands, not bleeding fees is what keeps a bot near the
paid places when a few coins run.

## Run

The grader runs `python3 -P -s main.py` with `PYTHONHASHSEED=0`. The bot is
fully deterministic: no clock, no randomness, insertion-ordered iteration.
