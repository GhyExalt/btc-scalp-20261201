"""BTC scalp race bot: core long + RSI(5) mean-reversion scalp in $100 chunks.

Buy the full $1,000 core on the first tradeable bar and hold it for the
trend. Scalp $100 chunks around it with Wilder's RSI(5): sell $100 when
RSI(5) > 60 and the position is worth more than the $700 floor; buy $100
back when RSI(5) < 40 and the position is worth less than the $1,000 core.
Deterministic: no randomness, no clock, no network, no files. Revised: ceiling division keeps $100 sells above the minimum notional.
Sell quantities use ceiling division so a $100 sell is never rejected as
below the $100 minimum notional.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
RSI_N = 5
RSI_LO = 40.0
RSI_HI = 60.0
CORE_NOTIONAL = 1_000_000_000
FLOOR_VALUE = 700_000_000
CHUNK = 100_000_000
MIN_NOTIONAL = 100_000_000
MAX_SLIP = 100


class Rsi:
    """Wilder's RSI, seeded on the first n one-bar changes, then smoothed."""

    def __init__(self, n):
        self.n = n
        self.first = []
        self.gain = None
        self.loss = None
        self.last = None

    def push(self, c):
        if self.last is not None:
            ch = c - self.last
            if self.gain is None:
                self.first.append(ch)
                if len(self.first) == self.n:
                    self.gain = sum(x for x in self.first if x > 0) / self.n
                    self.loss = sum(-x for x in self.first if x < 0) / self.n
            else:
                self.gain = (self.gain * (self.n - 1) + (ch if ch > 0 else 0)) / self.n
                self.loss = (self.loss * (self.n - 1) + (-ch if ch < 0 else 0)) / self.n
        self.last = c
        if self.gain is None:
            return None
        s = self.gain + self.loss
        return 50.0 if s == 0 else 100.0 * self.gain / s


def qty_for_value(value, price):
    """Smallest qty (1e-8 cbBTC) worth at least `value` micro-USDC at `price`."""
    return (value * 10**7 + price - 1) // price


class Bot:
    def __init__(self):
        self.rsi = Rsi(RSI_N)
        self.started = False

    def on_hello(self, state):
        return None

    def on_batch(self, state, batch):
        close = state.close(SYMBOL)
        if close is None:
            return []
        r = self.rsi.push(close)
        if state.warming_up:
            return []
        if not self.started:
            self.started = True
            amt = min(CORE_NOTIONAL, state.cash)
            if amt < MIN_NOTIONAL:
                return []
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": amt, "max_slippage_bps": MAX_SLIP}]
        if r is None:
            return []
        holding = state.positions.get(SYMBOL)
        qty = holding.qty if holding else 0
        pos_val = state.value(SYMBOL, qty, close)
        if r > RSI_HI and pos_val > FLOOR_VALUE:
            sell_val = min(CHUNK, pos_val - FLOOR_VALUE)
            if sell_val < MIN_NOTIONAL:
                return []
            q = qty_for_value(sell_val, close)
            if q > qty:
                q = qty
            if q <= 0:
                return []
            return [{"side": "sell", "symbol": SYMBOL,
                     "qty": q, "max_slippage_bps": MAX_SLIP}]
        if r < RSI_LO and pos_val < CORE_NOTIONAL and state.cash >= MIN_NOTIONAL:
            buy_amt = min(CHUNK, state.cash, CORE_NOTIONAL - pos_val)
            if buy_amt < MIN_NOTIONAL:
                return []
            return [{"side": "buy", "symbol": SYMBOL,
                     "notional_quote_units": buy_amt, "max_slippage_bps": MAX_SLIP}]
        return []


bot = Bot()
makefun_bars.run(bot.on_batch, on_hello=bot.on_hello)
# Revised: sell quantities use ceiling division so a $100 sell is never
# worth $99.9997 and rejected below the $100 minimum notional.
