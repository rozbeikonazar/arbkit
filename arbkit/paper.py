from dataclasses import dataclass
from typing import List, Optional, Tuple


def walk_qty(levels, qty: float, contract_size: float = 1.0) -> Optional[float]:
    """VWAP to fill `qty` base units against levels [[price, contracts], ...]. None if too thin."""
    cs = contract_size or 1.0
    got = cost = 0.0
    for lvl in levels:
        price, amount = float(lvl[0]), float(lvl[1]) * cs
        if price <= 0 or amount <= 0:
            continue
        take = min(amount, qty - got)
        got += take
        cost += take * price
        if got >= qty * (1 - 1e-9):
            return cost / got
    return None


def walk_usd(levels, usd: float, contract_size: float = 1.0) -> Optional[float]:
    cs = contract_size or 1.0
    filled_usd = filled_base = 0.0
    for lvl in levels:
        price, amount = float(lvl[0]), float(lvl[1])
        if price <= 0 or amount <= 0:
            continue
        take = min(price * amount * cs, usd - filled_usd)
        filled_usd += take
        filled_base += take / price
        if filled_usd >= usd * (1 - 1e-9):
            return filled_usd / filled_base
    return None


def fill_detail(
    levels, contract_size: float = 1.0, usd: Optional[float] = None, qty: Optional[float] = None
) -> dict:
    """Walk `levels` ([[price, amount in book units], ...], best first) for `usd` of notional or
    `qty` base units, keeping the evidence needed to re-check the modeled fill independently:
    the levels consumed plus the next one, the marginal (last touched) price, what was filled
    and what was not. Same arithmetic as walk_usd / walk_qty."""
    cs = contract_size or 1.0
    got_base = got_usd = 0.0
    used, n_used, marginal, done = [], 0, None, False
    for lvl in levels:
        price, amount = float(lvl[0]), float(lvl[1])
        if price <= 0 or amount <= 0:
            continue
        used.append([price, amount])
        if done:
            break  # the next level, for context
        base = amount * cs
        take = min(base, (usd - got_usd) / price) if usd is not None else min(base, qty - got_base)
        got_base += take
        got_usd += take * price
        marginal = price
        n_used += 1
        done = got_usd >= usd * (1 - 1e-9) if usd is not None else got_base >= qty * (1 - 1e-9)
    return dict(
        want_usd=usd,
        want_base=qty,
        filled_base=got_base,
        filled_usd=got_usd,
        vwap=got_usd / got_base if got_base else None,
        marginal_px=marginal,
        n_levels=n_used,
        unfilled_usd=None if usd is None else max(0.0, usd - got_usd),
        unfilled_base=None if qty is None else max(0.0, qty - got_base),
        complete=done,
        book_levels=len(levels),
        levels=used,
    )


@dataclass
class Books:
    """One sample's view of both legs (levels in book units, multipliers per leg)."""

    short_bids: list
    short_asks: list
    long_bids: list
    long_asks: list
    short_cs: float = 1.0
    long_cs: float = 1.0
    short_mult: int = 1
    long_mult: int = 1
    short_max_usd: Optional[float] = None  # venue position limit, USD (None = unknown)
    long_max_usd: Optional[float] = None
    # per leg {venue, symbol, watch_id, recv_ms, exch_ts, age_ms, gen, seq}: where and when these
    # books were read (included in fill records)
    meta: Optional[dict] = None
    invalid: Optional[str] = None  # reason the sample is not valid

    def mid_spread(self) -> Optional[float]:
        """Mid-price spread in %: what parsers and screeners show, no bid-ask gap in it."""
        try:
            ms = (float(self.short_bids[0][0]) + float(self.short_asks[0][0])) / 2 / self.short_mult
            ml = (float(self.long_bids[0][0]) + float(self.long_asks[0][0])) / 2 / self.long_mult
        except (IndexError, TypeError, ValueError):
            return None
        return (ms / ml - 1) * 100 if ml > 0 else None

    def max_usd(self) -> Optional[float]:
        caps = [x for x in (self.short_max_usd, self.long_max_usd) if x]
        return min(caps) if caps else None

    def open_spread(self, usd: float) -> Optional[Tuple[float, float, float]]:
        """(spread %, short VWAP, long VWAP) to open `usd` per leg; None if too thin."""
        vs = walk_usd(self.short_bids, usd, self.short_cs)
        vl = walk_usd(self.long_asks, usd, self.long_cs)
        if vs is None or vl is None:
            return None
        return ((vs / self.short_mult) / (vl / self.long_mult) - 1) * 100, vs, vl

    def fills(
        self,
        usd: Optional[float] = None,
        qty_short: Optional[float] = None,
        qty_long: Optional[float] = None,
    ) -> List[dict]:
        """Fill evidence per leg: opening `usd` (sell short bids, buy long asks) or closing the
        given quantities (buy short asks, sell long bids). Both best levels of each leg too."""
        out = []
        for leg, bids, asks, cs, mult in (
            ("short", self.short_bids, self.short_asks, self.short_cs, self.short_mult),
            ("long", self.long_bids, self.long_asks, self.long_cs, self.long_mult),
        ):
            opening = usd is not None
            sell = (leg == "short") == opening  # open: short sells; close: long sells
            levels = bids if sell else asks
            d = (
                fill_detail(levels, cs, usd=usd)
                if opening
                else fill_detail(levels, cs, qty=qty_short if leg == "short" else qty_long)
            )
            bb = bids[0] if bids else (None, None)
            ba = asks[0] if asks else (None, None)
            d.update(
                leg=leg,
                side="sell" if sell else "buy",
                contract_size=cs or 1.0,
                mult=mult,
                best_bid=bb[0],
                best_bid_qty=None if bb[1] is None else float(bb[1]) * (cs or 1.0),
                best_ask=ba[0],
                best_ask_qty=None if ba[1] is None else float(ba[1]) * (cs or 1.0),
                **((self.meta or {}).get(leg) or {}),
            )
            out.append(d)
        return out

    def close_prices(self, qty_short: float, qty_long: float) -> Optional[Tuple[float, float, float]]:
        """(closing spread %, short ask VWAP, long bid VWAP) to close; None if too thin."""
        vs = walk_qty(self.short_asks, qty_short, self.short_cs)
        vl = walk_qty(self.long_bids, qty_long, self.long_cs)
        if vs is None or vl is None:
            return None
        return ((vs / self.short_mult) / (vl / self.long_mult) - 1) * 100, vs, vl
