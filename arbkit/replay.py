"""Historical bar alignment and independent verification of paired paper fills."""

from decimal import Decimal as D

import numpy as np


def leg(a, native, start, n, step, settlements):
    """Align in-window bars and funding settlements on a right-closed time grid."""
    if a is None or not len(a):
        return None
    if native > step:
        return None
    # Require a trade in the final native candle; never carry an old close forward.
    a = a[(a[:, 3] > 0) & (a[:, 2] > 0) & ((a[:, 0] + native - start) % step == 0)]
    px = np.full(n, np.nan)
    idx = ((a[:, 0] + native - start) // step).astype(int) - 1
    px[idx] = a[:, 2]
    events = {}
    # At t the previous position owns the settlement; a new position at t does not.
    if settlements is not None:
        for t, r in settlements:
            if start < t <= start + n * step:
                i = (int(t) - start - 1) // step
                events.setdefault(i, []).append((int(t), r))
    return px, events


def walk(levels, need, dollars=False):
    """Return base and quote totals. Need is dollars for entry, coins for exit."""
    coins = cash = D(0)
    for px, qty in levels:
        take = min(qty, need / px if dollars else need)
        coins += take
        cash += take * px
        need -= take * px if dollars else take
        if need <= 0:
            break
    if need > (cash if dollars else coins) * D("1e-9"):
        raise ValueError(f"short fill by {need}")
    return coins, cash


def replay(row, fills):
    size = D(row["size_usd"])
    qty, values = {}, {}
    total_fees = D(0)
    for phase in ("entry", "exit"):
        for leg in ("short", "long"):
            f = fills[phase, leg]
            buy = (leg == "short") == (phase == "exit")
            assert f["side"] == ("buy" if buy else "sell")
            assert int(f["ts"]) == int(D(row["open_ts" if phase == "entry" else "close_ts"]))
            levels = f["levels"]
            assert levels[0][0] == D(f["best_ask" if buy else "best_bid"])
            assert all((a[0] <= b[0] if buy else a[0] >= b[0]) for a, b in zip(levels, levels[1:]))
            if phase == "entry":
                qty[leg], value = walk(levels, size, True)
                base = qty[leg]
            else:
                base, value = walk(levels, qty[leg])
            for observed, expected in (
                (base, f["filled_base"]),
                (value, f["filled_usd"]),
                (value / base, f["vwap"]),
                (value / base, row[f"{phase}_{leg}_px"]),
            ):
                assert abs(observed / D(expected) - 1) < D("1e-8"), (
                    row["id"],
                    phase,
                    leg,
                    observed,
                    expected,
                )
            values[phase, leg] = value
            total_fees += value * D(f["fee_rate"])
    short, long = fills["exit", "short"], fills["exit", "long"]
    scale = D(long["mult"]) / D(short["mult"])
    asks, bids = short["levels"], long["levels"]
    top = 100 * (scale * asks[0][0] / bids[0][0] - 1)

    def spread(usd):
        q1, cash1 = walk(asks, qty["short"] * usd / size)
        q2, cash2 = walk(bids, qty["long"] * usd / size)
        return 100 * (scale * (cash1 / q1) / (cash2 / q2) - 1)

    full = spread(size)
    assert abs(full - D(row["walked_pct"])) < D("1e-6")
    price = (
        values["entry", "short"]
        - values["exit", "short"]
        + values["exit", "long"]
        - values["entry", "long"]
    )
    net = price - total_fees + D(row["funding_usd"])
    for value, name in [(price, "price_pnl_usd"), (total_fees, "fees_usd"), (net, "pnl_usd")]:
        assert abs(value - D(row[name])) <= D(".00011"), (row["id"], value, row[name])
    return dict(replayed_net=float(net), top_pct=float(top))
