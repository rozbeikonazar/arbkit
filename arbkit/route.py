from dataclasses import dataclass
from typing import Optional


def walk_sell(bids, qty):
    """Sell `qty` tokens into bids [[price, amount], ...] best first.
    Returns (usd received before fees, tokens filled)."""
    usd = filled = 0.0
    left = qty
    for px, amt in bids:
        if left <= 0:
            break
        take = min(left, amt)
        usd += take * px
        filled += take
        left -= take
    return usd, filled


def walk_buy(asks, usd):
    """Spend `usd` on asks [[price, amount], ...] best first.
    Returns (tokens received before fees, usd spent)."""
    tokens = spent = 0.0
    left = usd
    for px, amt in asks:
        if left <= 0:
            break
        cost = min(left, px * amt)
        tokens += cost / px
        spent += cost
        left -= cost
    return tokens, spent


@dataclass
class Cycle:
    direction: str
    size: float
    tokens: float = 0.0  # tokens bought (dex_to_cex: from the DEX; cex_to_dex: from the CEX)
    back_usd: float = 0.0  # stablecoins received at the end, after the venue's fee
    cex_vwap: float = 0.0
    cex_fill: float = 0.0  # fraction of the wanted quantity the book could fill
    taker_usd: float = 0.0
    gas_usd: float = 0.0  # DEX swap
    transfer_usd: float = 0.0  # token deposit transfer (dex_to_cex)
    withdraw_fee_usd: float = 0.0
    withdraw_fee_tokens: float = 0.0  # flat fee + rate x tokens withdrawn (cex_to_dex)
    fee_known: bool = True
    return_usd: float = 0.0
    net_usd: float = 0.0
    net_pct: float = 0.0
    note: str = ""


def dex_to_cex(size, tokens_from_dex, bids, taker, gas_usd, transfer_usd, return_usd):
    """Buy on the DEX (aggregator says `tokens_from_dex` for `size` USD), sell all into bids."""
    c = Cycle(
        "dex_to_cex",
        size,
        tokens=tokens_from_dex,
        gas_usd=gas_usd,
        transfer_usd=transfer_usd,
        return_usd=return_usd,
    )
    usd, filled = walk_sell(bids, tokens_from_dex)
    c.cex_fill = filled / tokens_from_dex if tokens_from_dex > 0 else 0.0
    c.cex_vwap = usd / filled if filled > 0 else 0.0
    c.taker_usd = usd * taker
    c.back_usd = usd - c.taker_usd
    if c.cex_fill < 0.999:
        c.note = "book too thin"
    return _finish(c)


def withdraw_fee(tokens, flat, rate=None):
    """Tokens charged to withdraw `tokens`: the flat fee + rate x tokens (Bitget's
    extraWithdrawFee is a rate; its docs give no formula, this is the conservative reading).
    None when the flat fee is unknown."""
    if flat is None:
        return None
    return float(flat) + float(rate or 0.0) * max(tokens, 0.0)


def cex_to_dex(size, asks, taker, withdraw_fee_tokens, sell_quote, return_usd, withdraw_fee_rate=None):
    """Buy on the CEX with `size` USD (taker fee taken in tokens), withdraw (fee in tokens: the flat
    `withdraw_fee_tokens` + withdraw_fee_rate x tokens), sell the rest on the DEX.
    `sell_quote(tokens) -> (usd, gas_usd)` is the aggregator quote."""
    c = Cycle("cex_to_dex", size, return_usd=return_usd)
    tokens, spent = walk_buy(asks, size)
    c.cex_fill = spent / size if size > 0 else 0.0
    c.cex_vwap = spent / tokens if tokens > 0 else 0.0
    c.taker_usd = spent * taker
    tokens *= 1 - taker
    fee = withdraw_fee(tokens, withdraw_fee_tokens, withdraw_fee_rate)
    if fee is None:
        c.fee_known = False
        fee = 0.0
    c.withdraw_fee_tokens = fee
    c.withdraw_fee_usd = fee * c.cex_vwap
    c.tokens = max(tokens - fee, 0.0)
    if c.cex_fill < 0.999:
        c.note = "book too thin"
    if c.tokens <= 0:
        c.note = "withdrawal fee >= tokens"
        c.back_usd = 0.0
    else:
        c.back_usd, c.gas_usd = sell_quote(c.tokens)
    return _finish(c, spent=spent)


def _finish(c: Cycle, spent: Optional[float] = None):
    outlay = c.size if spent is None else spent
    c.net_usd = c.back_usd - outlay - c.gas_usd - c.transfer_usd - c.return_usd
    c.net_pct = c.net_usd / outlay * 100 if outlay > 0 else 0.0
    return c
