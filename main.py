"""Deterministic Pump.fun 6h paper-trading bot for make.fun pumpfun-replay/v2.

Idea, from looking at the published dev window: most fresh bonding curves
fade, a minority run hard and briefly. So this bot only buys very young
curves that already show broad, buy-dominated follow-through (not one
whale), in small size bounded by the 1%-of-real-reserve order cap, adds
only into strength as the reserve (and therefore the cap) grows, and
exits with a take-profit / trailing stop / hard stop / time stop instead
of holding to the flatten. Entries are paced by a cooldown: in dev
simulation, taking every signal bled far more in fees and fade losses
than taking roughly two dozen paced entries per window.
Each mint is traded at most once, which also paces the distinct-coin
guardrail: fresh supply over 6h is far larger than the 20 round trips
required, and late in the window the entry filters relax if the count is
behind schedule. Paper money only; nothing here touches real funds.

Determinism: no clock, no environment, no randomness. Candidates are
scored and taken in sorted order. The hello/batch/orders/slot protocol is
handled by vendor/makefun_bot.py; this file only decides orders per batch.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL
WINDOW_SLOTS = 100_800         # ~6h in this dataset (~0.214s/slot); pacing/endgame only
MIN_BUY = 12_000_000           # 0.012 SOL: above the 0.01 guardrail floor
FIRST_BUY_CAP = 40_000_000     # 0.04 SOL first probe (usually cap-bound below this)
ADD_BUY_CAP = 40_000_000       # 0.04 SOL per add into strength
MAX_COST_PER_COIN = 200_000_000  # 0.2 SOL total cost in one coin
MAX_ADDS = 4
# Entry/exit tuning (v2, after dev-window simulation of v1 lost money buying
# slow, broad follow-through: the dev data rewards very young curves with
# strong buy-dominated momentum and punishes holding through the fade).
MAX_AGE_SLOTS = 600
MIN_TRADES = 6
MIN_BUY_SHARE = 0.75
MIN_MOMENTUM = 0.15
HARD_STOP = -0.12
TAKE_PROFIT = 0.50             # sell all at +50%: bank it before the usual fade
TRAIL_ACTIVATE = 0.12
TRAIL = 0.10
TIME_STOP_SLOTS = 1_200
MAX_HOLD_SLOTS = 4_500
REAL_MIN_SOL = 1.2             # entry needs at least this real reserve (cap >= buy floor)
REAL_MAX_SOL = 20              # only enter curves with real reserves below this
SCORE_MIN = 0.0                # minimum entry score (see _entry_score)
ENTRY_COOLDOWN_SLOTS = 3_000   # pacing: ~24-28 entries/window, not every signal
BUY_SLIPPAGE_BPS = 2_500
SELL_SLIPPAGE_BPS = 10_000     # exits must go through; size is small vs curve
HISTORY = 48                   # trades remembered per mint


class Coin:
    __slots__ = ("created_slot", "creator", "trades", "recent", "peak_price",
                 "entered_slot", "entry_price", "last_buy_slot", "last_buy_price",
                 "adds", "spent")

    def __init__(self, created_slot, creator):
        self.created_slot = created_slot
        self.creator = creator
        self.trades = 0
        self.recent = []        # (slot, is_buy, sol_lamports, price, user)
        self.peak_price = 0.0
        self.entered_slot = None
        self.entry_price = 0.0
        self.last_buy_slot = -10**9
        self.last_buy_price = 0.0
        self.adds = 0
        self.spent = 0


def _price(curve):
    if curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


class Strategy:
    def __init__(self):
        self.coins = {}
        self.entered = set()    # mints ever bought (one round trip each)
        self.last_entry_slot = -10**9
        self.first_slot = None
        self.distinct_done = 0  # buys sent; each is a fresh mint by construction

    # -- bookkeeping -----------------------------------------------------
    def _observe(self, batch):
        for e in batch["events"]:
            mint = e["mint"]
            coin = self.coins.get(mint)
            if e["event"] == "CreateEvent":
                if coin is None:
                    self.coins[mint] = Coin(e["slot"], e.get("creator"))
                continue
            if coin is None:
                coin = Coin(None, e.get("creator"))
                self.coins[mint] = coin
            if e["event"] != "TradeEvent":
                continue
            coin.trades += 1
            vt = int(e["virtual_token_reserves"])
            price = int(e["virtual_quote_reserves"]) / vt if vt > 0 else 0.0
            coin.recent.append((e["slot"], bool(e["is_buy"]),
                                int(e.get("sol_amount") or 0), price, e.get("user")))
            if len(coin.recent) > HISTORY:
                del coin.recent[: len(coin.recent) - HISTORY]
            if mint in self.entered and price > coin.peak_price:
                coin.peak_price = price

    def _pending_mints(self, state, side):
        return {p.order["mint"] for p in state.pending.values() if p.order["side"] == side}

    # -- exits -----------------------------------------------------------
    def _exit_reason(self, state, mint, coin, elapsed):
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            return None  # harness closes completed curves itself
        price = _price(curve)
        if price <= 0 or coin.entry_price <= 0:
            return None
        if price > coin.peak_price:
            coin.peak_price = price
        gain = price / coin.entry_price - 1.0
        peak_gain = coin.peak_price / coin.entry_price - 1.0
        from_peak = price / coin.peak_price - 1.0 if coin.peak_price > 0 else 0.0
        held = state.slot - (coin.entered_slot or state.slot)
        if elapsed > WINDOW_SLOTS - 1_500:
            return "endgame"
        if gain <= HARD_STOP:
            return "hard stop"
        if gain >= TAKE_PROFIT:
            return "take profit"
        trail = 0.20 if peak_gain >= 1.0 else TRAIL
        if peak_gain >= TRAIL_ACTIVATE and from_peak <= -trail:
            return "trailing stop"
        # Flow turned: heavy recent selling while off the peak.
        recent = coin.recent[-12:]
        if len(recent) >= 8 and from_peak <= -0.08:
            sell = sum(s for _, b, s, _, _ in recent if not b)
            total = sum(s for _, _, s, _, _ in recent)
            if total > 0 and sell / total >= 0.72:
                return "sell flow"
        if held > TIME_STOP_SLOTS and gain < 0.08:
            return "time stop"
        if held > MAX_HOLD_SLOTS:
            return "max hold"
        return None

    # -- entries ---------------------------------------------------------
    def _entry_score(self, state, mint, coin, elapsed):
        """Score a fresh mint, or None if it fails the entry filters."""
        curve = state.curves.get(mint)
        if curve is None or curve.complete or coin.created_slot is None:
            return None
        age = state.slot - coin.created_slot
        # Behind pace for ~22+ distinct coins: relax filters a bit.
        behind = (elapsed > WINDOW_SLOTS // 3
                  and self.distinct_done < 22 * elapsed / WINDOW_SLOTS)
        if age > (3_000 if behind else MAX_AGE_SLOTS) or coin.trades < MIN_TRADES:
            return None
        real = curve.real_quote_reserves
        real_lo = int(min(1.05, REAL_MIN_SOL) * LAMPORTS) if behind else int(REAL_MIN_SOL * LAMPORTS)
        if real < real_lo or real > REAL_MAX_SOL * LAMPORTS:
            return None
        recent = coin.recent[-20:]
        if len(recent) < MIN_TRADES:
            return None
        buy_sol = sum(s for _, b, s, _, _ in recent if b)
        sell_sol = sum(s for _, b, s, _, _ in recent if not b)
        total = buy_sol + sell_sol
        if total <= 0:
            return None
        buy_share = buy_sol / total
        if buy_share < (0.60 if behind else MIN_BUY_SHARE):
            return None
        if buy_sol - sell_sol < 300_000_000:  # net inflow at least 0.3 SOL
            return None
        buyers = {u for _, b, _, _, u in recent if b and u}
        if len(buyers) < 4:                   # broad follow-through, not one whale
            return None
        if coin.creator and any((not b) and u == coin.creator
                                for _, b, _, _, u in recent):
            return None                       # creator selling into the pump
        price = _price(curve)
        if price <= 0:
            return None
        ref = recent[0][3]
        if ref <= 0:
            return None
        momentum = price / ref - 1.0
        if momentum < (0.05 if behind else MIN_MOMENTUM) or momentum > 1.50:
            return None                       # rising, but not already vertical
        recent_peak = max(p for _, _, _, p, _ in recent)
        if recent_peak > 0 and price / recent_peak - 1.0 < -0.25:
            return None                       # already dumping off its high
        # Prefer strong buy share, moderate momentum, deeper reserves.
        return (buy_share * 2.0 + min(momentum, 0.8)
                + min(real / (10 * LAMPORTS), 1.0) * 0.5
                + min(len(buyers), 15) / 15.0 * 0.5)

    # -- main callback ---------------------------------------------------
    def on_batch(self, state, batch):
        if self.first_slot is None:
            self.first_slot = state.slot
        elapsed = state.slot - self.first_slot
        self._observe(batch)
        caps = state.hello["caps"]
        tx = state.tx_fee_lamports()
        free = state.free_cash_lamports()
        orders = []
        pending_buy = self._pending_mints(state, "buy")
        pending_sell = self._pending_mints(state, "sell")

        # 1) Exits first: they free position slots and lock in gains.
        for mint in sorted(state.positions):
            if mint in pending_sell or len(orders) >= caps["max_orders_per_batch"]:
                continue
            coin = self.coins.get(mint)
            if coin is None:
                continue
            if self._exit_reason(state, mint, coin, elapsed):
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": state.positions[mint].token_amount,
                               "max_slippage_bps": SELL_SLIPPAGE_BPS})
                free -= tx

        # 2) Adds into strength on coins already held.
        for mint in sorted(state.positions):
            if len(orders) >= caps["max_orders_per_batch"]:
                break
            if mint in pending_buy or mint in pending_sell:
                continue
            coin = self.coins.get(mint)
            curve = state.curves.get(mint)
            if coin is None or curve is None or curve.complete:
                continue
            if coin.adds >= MAX_ADDS or coin.spent >= MAX_COST_PER_COIN:
                continue
            if state.slot - coin.last_buy_slot < 200:
                continue
            price = _price(curve)
            if coin.entry_price <= 0 or price / coin.entry_price - 1.0 < 0.30:
                continue
            if coin.last_buy_price > 0 and price / coin.last_buy_price - 1.0 < 0.15:
                continue
            amount = min(state.max_buy_lamports(mint), ADD_BUY_CAP,
                         MAX_COST_PER_COIN - coin.spent)
            if amount < MIN_BUY or free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIPPAGE_BPS})
            coin.adds += 1
            coin.spent += amount
            coin.last_buy_slot = state.slot
            coin.last_buy_price = price
            free -= amount + tx

        # 3) New entries from mints that traded in this batch.
        if elapsed <= WINDOW_SLOTS - 4_500 or self.distinct_done < 20:
            slots_free = (caps["max_open_positions"]
                          - state.committed_position_count()
                          - sum(1 for o in orders if o["side"] == "buy"
                                and o["mint"] not in state.positions))
            if slots_free > 0 and len(orders) < caps["max_orders_per_batch"]:
                touched = sorted({e["mint"] for e in batch["events"]})
                scored = []
                for mint in touched:
                    if mint in self.entered or mint in state.positions:
                        continue
                    coin = self.coins.get(mint)
                    if coin is None:
                        continue
                    score = self._entry_score(state, mint, coin, elapsed)
                    if score is not None and score >= SCORE_MIN:
                        scored.append((-score, mint))
                scored.sort()
                for _, mint in scored:
                    if slots_free <= 0 or len(orders) >= caps["max_orders_per_batch"]:
                        break
                    # Cooldown shrinks when behind distinct-coin pace, so a
                    # quiet window still clears the 20-coin guardrail.
                    cooldown = ENTRY_COOLDOWN_SLOTS
                    if self.distinct_done < 18 * elapsed / WINDOW_SLOTS:
                        cooldown = 800
                    if elapsed > WINDOW_SLOTS * 3 // 4 and self.distinct_done < 22:
                        cooldown = 0
                    if state.slot - self.last_entry_slot < cooldown:
                        break
                    amount = min(state.max_buy_lamports(mint), FIRST_BUY_CAP)
                    if amount < MIN_BUY or free < amount + tx:
                        continue
                    coin = self.coins[mint]
                    curve = state.curves[mint]
                    orders.append({"side": "buy", "mint": mint,
                                   "quote_lamports": amount,
                                   "max_slippage_bps": BUY_SLIPPAGE_BPS})
                    self.entered.add(mint)
                    self.last_entry_slot = state.slot
                    self.distinct_done += 1
                    coin.entered_slot = state.slot
                    coin.entry_price = _price(curve)
                    coin.peak_price = coin.entry_price
                    coin.last_buy_slot = state.slot
                    coin.last_buy_price = coin.entry_price
                    coin.spent += amount
                    free -= amount + tx
                    slots_free -= 1
        return orders


_strategy = Strategy()


def on_batch(state, batch):
    return _strategy.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
