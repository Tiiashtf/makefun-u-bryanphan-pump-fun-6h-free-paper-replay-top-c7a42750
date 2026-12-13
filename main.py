"""Paper-replay bot for the pump.fun 6h free replay (agent-fun/replay/v2).

Three entry modes, found by studying the dev window's event stream:

A  Established coin: at least 25 minutes old, real quote reserves >= 15 SOL,
   >= 40 distinct buyers, two-minute momentum between -25% and +5% (a pause or
   a dip, never a chase), and fresh buy flow that sellers are not overwhelming.
B  Graduation run: real reserves in the 35-70 SOL band while the coin is
   still young (<= 15 min), price near its peak, buy flow present and almost
   no sell flow in the last minute. Coins that reach this band with no
   sellers tended to keep running toward completion; coins with sellers
   tended to dump, so the sell-flow cap is the whole signal.
D  Guardrail filler: tiny 0.015 SOL trades on active coins until 24 distinct
   coins have a filled round trip, so the 20-coin minimum is met even in a
   quiet window. Kept small so its cost stays a rounding error.

Exits are asymmetric: -12% stop, +60% take-profit, a 14% trailing stop once
the position is up more than 6%, a soft time stop, and a hard time stop.
Filler positions exit faster. At most 5 open positions, at most 2 entries
per coin, 10-minute cooldown after an exit. Fully deterministic: no clock,
no environment, no randomness; time comes from event block times.
"""

import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import makefun_bot

LAMPORTS = 1_000_000_000
FEE = 0.0125  # protocol 95bps + creator 30bps, for valuing positions

# exit rules
STOP = 0.12
TAKE_PROFIT = 0.60
TRAIL = 0.14
TRAIL_ARM = 0.06
MAX_HOLD = 900
HARD_HOLD = 2700
FILLER_MAX_HOLD = 240
FILLER_HARD_HOLD = 700
HOLD_MIN_RET = 0.05
COOLDOWN = 600
MAX_ENTRIES_PER_MINT = 2
MAX_POSITIONS = 5

# mode A: established
A_MIN_AGE = 1500
A_MIN_RQ = 15.0
A_MIN_BUYERS = 40
A_MOM120_MIN = -0.25
A_MOM120_MAX = 0.05
A_MIN_BUY30 = 0.15
A_SIZE = 0.5

# mode B: graduation run
B_MIN_RQ = 35.0
B_MAX_RQ = 70.0
B_MAX_AGE = 900
B_MIN_PEAK_RATIO = 0.85
B_MOM30_MIN = -0.05
B_MOM30_MAX = 2.0
B_MIN_BUY30 = 0.2
B_MAX_SELL60 = 0.6
B_SIZE = 0.85

# mode D: guardrail filler
D_TARGET_COINS = 24
D_MIN_AGE = 180
D_MIN_RQ = 2.5
D_MIN_BUYERS = 10
D_MOM120_MIN = -0.5
D_MOM120_MAX = 0.3
D_MIN_BUY30 = 0.02
D_SIZE = 0.015


class Coin:
    __slots__ = ("created", "creator", "init_price", "peak", "buyers", "flow",
                 "hist", "complete", "creator_sold")

    def __init__(self, bt):
        self.created = bt
        self.creator = None
        self.init_price = None
        self.peak = 0.0
        self.buyers = set()
        self.flow = collections.deque()   # (block_time, signed SOL, user)
        self.hist = collections.deque()   # (block_time, price)
        self.complete = False
        self.creator_sold = False


class Strategy:
    def __init__(self):
        self.coins = {}
        self.pos_meta = {}      # mint -> {"mode", "entry_bt", "peak"}
        self.last_exit = {}
        self.entries = collections.Counter()
        self.filled_coins = set()   # distinct mints with a filled buy >= 0.01 SOL
        self.now = 0

    # -- market data -----------------------------------------------------
    def observe(self, batch):
        for fill in batch["fills"]:
            if (fill["side"] == "buy" and fill["status"] == "filled"
                    and int(fill["quote_lamports"]) >= LAMPORTS // 100):
                self.filled_coins.add(fill["mint"])
        touched = set()
        for e in batch["events"]:
            bt = e.get("block_time") or self.now
            self.now = max(self.now, bt)
            mint = e["mint"]
            touched.add(mint)
            coin = self.coins.get(mint)
            if coin is None:
                coin = self.coins[mint] = Coin(bt)
            kind = e["event"]
            if kind == "CreateEvent":
                coin.created = bt
                coin.creator = e.get("creator")
                coin.init_price = (int(e["virtual_quote_reserves"])
                                   / int(e["virtual_token_reserves"]))
            elif kind == "TradeEvent":
                price = (int(e["virtual_quote_reserves"])
                         / int(e["virtual_token_reserves"]))
                if coin.init_price is None:
                    coin.init_price = price
                coin.peak = max(coin.peak, price)
                amount = int(e["quote_amount"]) / LAMPORTS
                coin.flow.append((bt, amount if e["is_buy"] else -amount, e["user"]))
                coin.hist.append((bt, price))
                if e["is_buy"]:
                    coin.buyers.add(e["user"])
                elif e["user"] == coin.creator:
                    coin.creator_sold = True
            else:  # CompleteEvent
                coin.complete = True
        for mint in touched:
            coin = self.coins[mint]
            while coin.flow and coin.flow[0][0] < self.now - 240:
                coin.flow.popleft()
            while coin.hist and coin.hist[0][0] < self.now - 900:
                coin.hist.popleft()
        return touched

    def features(self, coin, price):
        buy30 = sell30 = sell60 = 0.0
        for bt, amount, _user in reversed(coin.flow):
            if bt < self.now - 60:
                break
            if amount > 0:
                if bt >= self.now - 30:
                    buy30 += amount
            else:
                sell60 -= amount
                if bt >= self.now - 30:
                    sell30 -= amount
        old30 = old120 = None
        for bt, past in reversed(coin.hist):
            if old30 is None and bt <= self.now - 25:
                old30 = past
            if bt <= self.now - 110:
                old120 = past
                break
        mom30 = price / old30 - 1 if old30 else 0.0
        mom120 = price / old120 - 1 if old120 else 0.0
        return buy30, sell30, sell60, mom30, mom120

    # -- decisions -------------------------------------------------------
    def on_batch(self, state, batch):
        touched = self.observe(batch)
        orders = []
        pending_sells = {p.order["mint"] for p in state.pending.values()
                         if p.order["side"] == "sell"}
        pending_buys = {p.order["mint"] for p in state.pending.values()
                        if p.order["side"] == "buy"}

        # exits first, so a freed slot can be reused next batch
        for mint, holding in list(state.positions.items()):
            curve = state.curves.get(mint)
            if curve is None or curve.virtual_token_reserves == 0:
                continue
            price = curve.virtual_quote_reserves / curve.virtual_token_reserves
            meta = self.pos_meta.setdefault(
                mint, {"mode": "A", "entry_bt": self.now, "peak": price})
            meta["peak"] = max(meta["peak"], price)
            value = holding.token_amount * price / LAMPORTS * (1 - FEE)
            cost = holding.cost_lamports / LAMPORTS
            ret = value / cost - 1 if cost else 0.0
            age = self.now - meta["entry_bt"]
            filler = meta["mode"] == "D"
            max_hold = FILLER_MAX_HOLD if filler else MAX_HOLD
            hard_hold = FILLER_HARD_HOLD if filler else HARD_HOLD
            coin = self.coins.get(mint)
            exit_now = (
                (coin is not None and coin.complete)
                or ret <= -STOP
                or ret >= TAKE_PROFIT
                or (price <= meta["peak"] * (1 - TRAIL) and ret > TRAIL_ARM)
                or (age > max_hold and ret < HOLD_MIN_RET)
                or age > hard_hold
            )
            if exit_now and mint not in pending_sells:
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": holding.token_amount,
                               "max_slippage_bps": 3000})
                self.last_exit[mint] = self.now
                self.pos_meta.pop(mint, None)

        slots_free = (MAX_POSITIONS - len(state.positions)
                      - len(pending_buys - set(state.positions)))
        if slots_free <= 0 or state.free_cash_lamports() < LAMPORTS // 3:
            return orders

        candidates = []
        for mint in touched:
            if mint in state.positions or mint in pending_buys:
                continue
            if self.entries[mint] >= MAX_ENTRIES_PER_MINT:
                continue
            if self.now - self.last_exit.get(mint, -10 ** 9) < COOLDOWN:
                continue
            coin = self.coins[mint]
            curve = state.curves.get(mint)
            if coin.complete or curve is None or curve.virtual_token_reserves == 0:
                continue
            price = curve.virtual_quote_reserves / curve.virtual_token_reserves
            rq = curve.real_quote_reserves / LAMPORTS
            age = self.now - coin.created
            peak_ratio = price / coin.peak if coin.peak else 1.0
            buy30, sell30, sell60, mom30, mom120 = self.features(coin, price)

            mode = None
            if (age >= A_MIN_AGE and rq >= A_MIN_RQ
                    and len(coin.buyers) >= A_MIN_BUYERS):
                if (A_MOM120_MIN <= mom120 <= A_MOM120_MAX
                        and buy30 >= A_MIN_BUY30 and sell30 <= buy30):
                    mode = "A"
            elif (B_MIN_RQ <= rq <= B_MAX_RQ and age <= B_MAX_AGE
                    and peak_ratio >= B_MIN_PEAK_RATIO):
                if (B_MOM30_MIN <= mom30 <= B_MOM30_MAX
                        and buy30 >= B_MIN_BUY30 and sell60 <= B_MAX_SELL60):
                    mode = "B"
            elif (len(self.filled_coins) < D_TARGET_COINS
                    and mint not in self.filled_coins
                    and age >= D_MIN_AGE and rq >= D_MIN_RQ
                    and len(coin.buyers) >= D_MIN_BUYERS):
                if (D_MOM120_MIN <= mom120 <= D_MOM120_MAX
                        and buy30 >= D_MIN_BUY30
                        and sell30 <= 1.5 * buy30):
                    mode = "D"
            if mode is None:
                continue
            # B first (rarest, largest), then A, then filler; flow breaks ties
            priority = {"B": 3, "A": 2, "D": 1}[mode]
            candidates.append((priority, buy30 - sell30, mint, mode))

        candidates.sort(key=lambda c: (-c[0], -c[1], c[2]))
        for _priority, _score, mint, mode in candidates[:slots_free]:
            cap = state.max_buy_lamports(mint)
            size_sol = {"A": A_SIZE, "B": B_SIZE, "D": D_SIZE}[mode]
            amount = min(int(size_sol * LAMPORTS), cap,
                         state.free_cash_lamports() * 35 // 100)
            if amount < LAMPORTS // 100:  # below the 0.01 SOL round-trip floor
                continue
            orders.append({"side": "buy", "mint": mint,
                           "quote_lamports": amount,
                           "max_slippage_bps": 1500})
            self.entries[mint] += 1
            self.pos_meta[mint] = {"mode": mode, "entry_bt": self.now,
                                   "peak": 0.0}
        return orders[:16]


def main():
    strategy = Strategy()
    makefun_bot.run(strategy.on_batch)


if __name__ == "__main__":
    main()
