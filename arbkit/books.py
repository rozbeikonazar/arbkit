import asyncio
import itertools
import time
from typing import Optional


def now_ms() -> int:
    return int(time.time() * 1000)


def mono_ms() -> float:
    """Monotonic milliseconds: book ages are computed on this clock (tests patch it)."""
    return time.monotonic() * 1000


def walk(levels, usd: float, contract_size: float = 1.0) -> Optional[float]:
    """VWAP to fill `usd` of notional against levels [[price, amount], ...] (best first);
    amount in contracts. None if the book is too thin."""
    cs = contract_size or 1.0
    filled_usd = filled_base = 0.0
    for lvl in levels:
        price, amount = float(lvl[0]), float(lvl[1])
        if price <= 0 or amount <= 0:
            continue
        lvl_usd = price * amount * cs
        take = min(lvl_usd, usd - filled_usd)
        filled_usd += take
        filled_base += take / price
        if filled_usd >= usd * (1 - 1e-9):
            return filled_usd / filled_base
    return None


def depth_usd(levels, best: float, band_pct: float, side: str, contract_size: float = 1.0) -> float:
    """USD notional within band_pct of the best price (bids: down from best, asks: up)."""
    cs = contract_size or 1.0
    lim = best * (1 - band_pct / 100) if side == "bids" else best * (1 + band_pct / 100)
    tot = 0.0
    for lvl in levels:
        price, amount = float(lvl[0]), float(lvl[1])
        if (side == "bids" and price < lim) or (side == "asks" and price > lim):
            break
        tot += price * amount * cs
    return tot


def measure(
    short_bids, long_asks, sizes, bands, short_cs=1.0, long_cs=1.0, short_mult=1, long_mult=1
) -> Optional[dict]:
    """Top + executable spreads (in %) and depth for one sample. None if a side is empty."""
    if not short_bids or not long_asks:
        return None
    sb, la = float(short_bids[0][0]), float(long_asks[0][0])
    top = ((sb / short_mult) / (la / long_mult) - 1) * 100
    execs = {}
    for usd in sizes:
        vs, vl = walk(short_bids, usd, short_cs), walk(long_asks, usd, long_cs)
        execs[str(usd)] = (
            None
            if vs is None or vl is None
            else round(((vs / short_mult) / (vl / long_mult) - 1) * 100, 4)
        )
    depth_s = {str(b): round(depth_usd(short_bids, sb, b, "bids", short_cs), 2) for b in bands}
    depth_l = {str(b): round(depth_usd(long_asks, la, b, "asks", long_cs), 2) for b in bands}
    return dict(top=round(top, 4), exec=execs, depth_short=depth_s, depth_long=depth_l)


def crossed(bids, asks) -> bool:
    """One venue's book with best bid >= best ask: corrupt or mid-resync, never valid."""
    try:
        return bool(bids and asks) and float(bids[0][0]) >= float(asks[0][0])
    except (TypeError, ValueError, IndexError):
        return True


class BookFeed:
    def __init__(self, venue, symbol: str, limit: Optional[int], retry_max: float, on_error):
        self.venue, self.symbol, self.limit = venue, symbol, limit
        self.book = None
        self.updated_ms = 0  # local UTC of the last delivered book
        self.recv_mono: Optional[float] = None  # monotonic ms of the last delivered book
        self.adv_mono: Optional[float] = None  # monotonic ms of the last content change
        self.gen_mono: Optional[float] = None  # monotonic ms the current generation started
        self.gen = 0  # generation: +1 on the first book after start / an error
        self.seq = 0  # books delivered in this generation
        self.exch_ts: Optional[int] = None  # exchange timestamp of the book, if supplied
        self.nonce = None  # exchange sequence / nonce, if supplied
        self._new_gen = True
        self._sig = None
        self.ok = False  # last watch attempt succeeded (connection healthy)
        self.refs = 0
        self.errors = 0
        self._retry_max = retry_max
        self._on_error = on_error
        self._task: Optional[asyncio.Task] = None

    def start(self):
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    @staticmethod
    def signature(ob):
        def top(side):
            try:
                lvl = ob[side][0]
                return float(lvl[0]), float(lvl[1])
            except (KeyError, IndexError, TypeError, ValueError):
                return None

        try:
            return ob.get("nonce"), ob.get("timestamp"), top("bids"), top("asks")
        except AttributeError:
            return None

    def deliver(self, ob):
        """Record one delivered book (called by _run; tests call it directly)."""
        t_ms, t_mono = now_ms(), mono_ms()
        if self._new_gen:
            self.gen += 1
            self.seq = 0
            self.gen_mono = t_mono
            self._new_gen = False
        self.seq += 1
        sig = self.signature(ob)
        if sig != self._sig or self.adv_mono is None:
            self.adv_mono = t_mono
            self._sig = sig
        self.book = ob
        self.updated_ms = t_ms
        self.recv_mono = t_mono
        try:
            self.exch_ts, self.nonce = ob.get("timestamp"), ob.get("nonce")
        except AttributeError:
            self.exch_ts = self.nonce = None
        self.ok = True

    def fail(self, e: Exception):
        self.errors += 1
        self.ok = False
        self._new_gen = True  # the next book starts a new generation
        self._on_error(self, e)

    @property
    def fresh_gen(self) -> bool:
        """Usable book in the current generation. The first generation's first book is a new
        subscription's snapshot; after a reconnect the book must have CHANGED (signature) at or
        after the generation started: an unchanged re-resolve may be ccxt's old cached object."""
        if self.recv_mono is None:
            return False
        if self.gen <= 1:
            return True
        return self.adv_mono is not None and self.gen_mono is not None and self.adv_mono >= self.gen_mono

    async def _run(self):
        backoff = 1.0
        while True:
            try:
                ob = await self.venue.ex.watch_order_book(self.symbol, self.limit)
                self.deliver(ob)
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.fail(e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, self._retry_max)

    def levels(self, side: str, n: int = 200):
        ob = self.book
        if not ob:
            return []
        return [lvl[:2] for lvl in itertools.islice(ob[side], n)]  # no full-book copy

    async def stop(self, timeout: float):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        unwatch = getattr(self.venue.ex, "un_watch_order_book", None)
        if unwatch:
            try:
                # same depth as subscribed: Bybit's un_watch default (500) differs from watch (50)
                params = {"limit": self.limit} if self.limit else {}
                await asyncio.wait_for(unwatch(self.symbol, params), timeout)
            except Exception:
                pass  # best effort: the stream is cancelled either way
        books = getattr(self.venue.ex, "orderbooks", None)
        if isinstance(books, dict):
            books.pop(self.symbol, None)  # ccxt keeps it (and may keep filling it) otherwise
