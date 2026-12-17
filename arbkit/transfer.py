from .route import walk_buy, walk_sell, withdraw_fee


def perp_walk_sell(bids, qty_tokens, contract_size=1.0):
    """Open a SHORT of qty_tokens into perp bids (amounts in contracts). -> (vwap, fill fraction)."""
    lv = [(px, amt * contract_size) for px, amt in bids]
    usd, filled = walk_sell(lv, qty_tokens)
    return (usd / filled if filled > 0 else 0.0), (filled / qty_tokens if qty_tokens > 0 else 0.0)


def perp_walk_buy(asks, qty_tokens, contract_size=1.0):
    """Buy back qty_tokens from perp asks (amounts in contracts). -> (vwap, fill fraction)."""
    lv = [(px, amt * contract_size) for px, amt in asks]
    usd = filled = 0.0
    left = qty_tokens
    for px, amt in lv:
        if left <= 0:
            break
        take = min(left, amt)
        usd += take * px
        filled += take
        left -= take
    return (usd / filled if filled > 0 else 0.0), (filled / qty_tokens if qty_tokens > 0 else 0.0)


def hedge_pnl(qty, entry_vwap, exit_vwap, taker):
    """Short qty at entry, bought back at exit, taker fee on both notionals."""
    return qty * (entry_vwap - exit_vwap) - taker * qty * (entry_vwap + exit_vwap)


def settle_sell_on_cex(tokens, bids, taker, outlay, open_costs, return_usd):
    """dex_to_cex / cex_to_cex leg 2: sell the tokens that arrived into the book at t0 + h.
    Unsold tokens (thin book) are valued at 0: use the returned fill to filter.
    -> dict(back_usd, close_costs_usd, net_usd, fill, vwap)."""
    usd, filled = walk_sell(bids, tokens)
    taker_usd = usd * taker
    back = usd - taker_usd
    return dict(
        back_usd=back,
        close_costs_usd=taker_usd + return_usd,
        net_usd=back - outlay - open_costs - return_usd,
        fill=filled / tokens if tokens > 0 else 0.0,
        vwap=usd / filled if filled > 0 else 0.0,
    )


def settle_sell_on_dex(back_usd, gas_usd, outlay, return_usd):
    """cex_to_dex leg 2: the DEX sell quote at t0 + h for the tokens that left the CEX (taker
    and withdrawal fee were already taken in tokens at t0, so they are not subtracted again)."""
    return dict(
        back_usd=back_usd,
        close_costs_usd=gas_usd + return_usd,
        net_usd=back_usd - outlay - gas_usd - return_usd,
        fill=1.0,
        vwap=None,
    )


def cex_buy_leg(asks, size, taker, withdraw_fee_tokens, withdraw_fee_rate=None):
    """Leg 1 of cex_to_dex / cex_to_cex: buy on the CEX for `size` USD (taker in tokens), then the
    withdrawal fee in tokens: the flat fee + withdraw_fee_rate x tokens (route.withdraw_fee; flat
    None = unknown -> counted 0). -> dict(tokens, spent, vwap, fill, taker_usd, withdraw_fee_usd,
    withdraw_fee_tokens, fee_known)."""
    tokens, spent = walk_buy(asks, size)
    vwap = spent / tokens if tokens > 0 else 0.0
    taker_tokens = tokens * taker
    tokens -= taker_tokens
    fee = withdraw_fee(tokens, withdraw_fee_tokens, withdraw_fee_rate)
    known = fee is not None
    fee = fee or 0.0
    return dict(
        tokens=max(tokens - fee, 0.0),
        spent=spent,
        vwap=vwap,
        fill=spent / size if size > 0 else 0.0,
        taker_usd=taker_tokens * vwap,
        withdraw_fee_usd=fee * vwap,
        withdraw_fee_tokens=fee,
        fee_known=known,
    )
