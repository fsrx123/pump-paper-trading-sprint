"""Pump.fun 6H paper trading sprint bot for @fusu888 (agent-fun/replay/v2).

Strategy: selective dip-bounce on established bonding curves.
Most fresh pump.fun coins die within minutes and every round trip pays about
2.5% in protocol+creator fees plus tx fees, so this bot trades rarely and
only where a curve has already proven it can hold real SOL:

Entry (all must hold):
  - real quote reserves between 15 and 60 SOL (established, not yet graduating)
  - at least 120 trades and 40 distinct buyers seen
  - price at least 20% below its peak (a real dip, not chasing the top)
  - recent flow (last ~750 slots) is buy-dominated: >=65% of SOL volume is
    buys, net buy flow >= 2 SOL, and price already bounced >=3% off its
    recent low (someone is defending it)

Exits (first trigger wins, full position):
  - take profit +35%, stop loss -6%
  - trailing stop: arms at +10%, exits 7% below the peak mark
  - flow reversal: recent sell share >=65% with net sell flow >= 0.8 SOL
  - time stop after ~1000 slots (~7 minutes)

Sizing: 0.25 SOL per trade, never above the 1%-of-reserves order cap, at
most 5 open positions (the harness cap). Slippage guard 300 bps.

Guardrail: the template needs a >=0.01 SOL round trip on at least 20 coins.
If the bot is behind that pace after ~3 hours, it loosens to small 0.03 SOL
probe trades on any active established curve until the count is safe.

Deterministic: no clock, no randomness, dicts iterated in insertion order.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- entry filters -----------------------------------------------------------
MIN_RESERVES = 15 * SOL
MAX_RESERVES = 60 * SOL
MIN_TRADES = 120
MIN_BUYERS = 40
DIP_FROM_PEAK = 0.80          # price <= 80% of peak
FLOW_WINDOW_SLOTS = 750       # ~5 minutes
MIN_BUY_SHARE = 0.65
MIN_NET_BUY = 2 * SOL
MIN_BOUNCE = 1.03             # price >= 103% of recent low

# --- sizing / exits ----------------------------------------------------------
STAKE = 25 * SOL // 100       # 0.15 SOL
PROBE_STAKE = 3 * SOL // 100  # 0.03 SOL
MAX_SLIPPAGE_BPS = 300
TAKE_PROFIT = 1.35
STOP_LOSS = 0.94
TRAIL_ARM = 1.10
TRAIL_GAP = 0.93
TIME_STOP_SLOTS = 1000
REVERSAL_SELL_SHARE = 0.65
REVERSAL_NET_SELL = 8 * SOL // 10

# --- guardrail pacing ---------------------------------------------------------
GUARDRAIL_MINTS = 20
PROBE_AFTER_SLOTS = 27000     # ~3 hours at 0.4s slots
PROBE_MIN_RESERVES = 5 * SOL
PROBE_MIN_TRADES = 30


class Coin:
    __slots__ = ("trades", "buyers", "peak_price", "flow", "last_slot", "complete")

    def __init__(self):
        self.trades = 0
        self.buyers = set()
        self.peak_price = 0.0
        self.flow = deque()   # (slot, is_buy, sol_lamports, price)
        self.last_slot = -1
        self.complete = False


coins = {}          # mint -> Coin, insertion ordered
held_since = {}     # mint -> slot of first buy order
peak_mark = {}      # mint -> best price ratio vs cost seen while held
round_tripped = set()
first_slot = None


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def flow_stats(coin, now_slot):
    """(buy_sol, sell_sol, low_price) over the recent window."""
    cutoff = now_slot - FLOW_WINDOW_SLOTS
    while coin.flow and coin.flow[0][0] < cutoff:
        coin.flow.popleft()
    buy = sell = 0
    low = None
    for _slot, is_buy, sol, price in coin.flow:
        if is_buy:
            buy += sol
        else:
            sell += sol
        if price > 0 and (low is None or price < low):
            low = price
    return buy, sell, low


def observe(state, batch):
    for e in batch["events"]:
        mint = e["mint"]
        coin = coins.get(mint)
        if coin is None:
            coin = coins[mint] = Coin()
        coin.last_slot = e["slot"]
        kind = e["event"]
        if kind == "TradeEvent":
            coin.trades += 1
            sol = int(e.get("sol_amount") or e.get("quote_amount") or 0)
            is_buy = bool(e.get("is_buy"))
            if is_buy and e.get("user"):
                coin.buyers.add(e["user"])
            price = price_of(state.curves.get(mint))
            if price > coin.peak_price:
                coin.peak_price = price
            coin.flow.append((e["slot"], is_buy, sol, price))
        elif kind == "CompleteEvent":
            coin.complete = True


def prune(state, now_slot):
    """Drop dead coins we do not hold so memory stays bounded over 6 hours."""
    if len(coins) < 4000:
        return
    dead = [m for m, c in coins.items()
            if m not in state.positions and now_slot - c.last_slot > 6000]
    for m in dead:
        del coins[m]


def exit_orders(state, batch, budget):
    orders = []
    now = batch["slot"]
    for mint, holding in list(state.positions.items()):
        curve = state.curves.get(mint)
        if curve is None or curve.complete or holding.token_amount <= 0:
            continue
        if any(p.order["side"] == "sell" and p.order["mint"] == mint
               for p in state.pending.values()):
            continue
        cost_per = holding.cost_lamports / holding.token_amount
        ratio = price_of(curve) / cost_per if cost_per > 0 else 1.0
        peak = peak_mark.get(mint, ratio)
        if ratio > peak:
            peak = peak_mark[mint] = ratio
        coin = coins.get(mint)
        reason = None
        if ratio >= TAKE_PROFIT:
            reason = "tp"
        elif ratio <= STOP_LOSS:
            reason = "sl"
        elif peak >= TRAIL_ARM and ratio <= peak * TRAIL_GAP:
            reason = "trail"
        elif now - held_since.get(mint, now) >= TIME_STOP_SLOTS:
            reason = "time"
        elif coin is not None:
            buy, sell, _low = flow_stats(coin, now)
            total = buy + sell
            if total > 0 and sell / total >= REVERSAL_SELL_SHARE \
                    and sell - buy >= REVERSAL_NET_SELL:
                reason = "flow"
        if reason and len(orders) < budget:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            round_tripped.add(mint)
    return orders


def entry_signal(state, mint, coin, now):
    curve = state.curves.get(mint)
    if curve is None or curve.complete or coin.complete:
        return False
    if not (MIN_RESERVES <= curve.real_quote_reserves <= MAX_RESERVES):
        return False
    if coin.trades < MIN_TRADES or len(coin.buyers) < MIN_BUYERS:
        return False
    price = price_of(curve)
    if price <= 0 or coin.peak_price <= 0 or price > coin.peak_price * DIP_FROM_PEAK:
        return False
    buy, sell, low = flow_stats(coin, now)
    total = buy + sell
    if total <= 0 or buy / total < MIN_BUY_SHARE or buy - sell < MIN_NET_BUY:
        return False
    if low is None or price < low * MIN_BOUNCE:
        return False
    return True


def probe_signal(state, mint, coin):
    curve = state.curves.get(mint)
    if curve is None or curve.complete or coin.complete:
        return False
    return curve.real_quote_reserves >= PROBE_MIN_RESERVES \
        and coin.trades >= PROBE_MIN_TRADES


def on_batch(state, batch):
    global first_slot
    now = batch["slot"]
    if first_slot is None:
        first_slot = now
    observe(state, batch)
    prune(state, now)

    caps = state.hello["caps"]
    budget = caps["max_orders_per_batch"]
    orders = exit_orders(state, batch, budget)
    budget -= len(orders)

    slots_free = caps["max_open_positions"] - state.committed_position_count()
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    probing = (now - first_slot >= PROBE_AFTER_SLOTS
               and len(round_tripped) + len(state.positions) < GUARDRAIL_MINTS)

    if slots_free > 0 and budget > 0:
        # Best candidates first: deepest dip with strongest net buy flow.
        scored = []
        for mint, coin in coins.items():
            if mint in state.positions or mint in round_tripped:
                continue
            if any(p.order["mint"] == mint for p in state.pending.values()):
                continue
            if entry_signal(state, mint, coin, now):
                buy, sell, _low = flow_stats(coin, now)
                scored.append((-(buy - sell), mint, STAKE))
            elif probing and probe_signal(state, mint, coin):
                scored.append((0, mint, PROBE_STAKE))
        scored.sort(key=lambda t: (t[0], t[1]))
        for _score, mint, stake in scored:
            if slots_free <= 0 or budget <= 0:
                break
            amount = min(stake, state.max_buy_lamports(mint))
            if amount < SOL // 100 or free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint,
                           "quote_lamports": amount,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            held_since[mint] = now
            peak_mark[mint] = 1.0
            free -= amount + tx
            slots_free -= 1
            budget -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
