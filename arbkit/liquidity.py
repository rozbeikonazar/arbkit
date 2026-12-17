from dataclasses import dataclass, field, replace


def _available(levels, used, asks):
    """Subtract simulated consumption in book units. A new sequence number
    alone doesn't replenish a queue. Retire a debit on an observed decrease
    below it, or if the price disappears within the visible depth.
    """
    if not levels or not used:
        return levels, used
    available, debits = [], {}
    edge = float(levels[-1][0])
    for px, amount in used.items():
        if px > edge if asks else px < edge:
            debits[px] = amount
    for level in levels:
        px, amount = float(level[0]), float(level[1])
        debit = min(used.get(px, 0), amount)
        if debit > 0:
            debits[px] = debit
        if amount > debit:
            available.append([px, amount - debit])
    return available, debits


def _consume(used, fill):
    debits = dict(used)
    left = fill["filled_base"] / fill["contract_size"]
    for px, amount in fill["levels"][: fill["n_levels"]]:
        take = min(amount, left)
        debits[px] = debits.get(px, 0) + take
        left -= take
    return debits


@dataclass
class Unwind:
    count: int = 0
    ts: int = 0
    closed: float = 0.0
    short_cost: float = 0.0
    long_proceeds: float = 0.0
    asks: dict = field(default_factory=dict)
    bids: dict = field(default_factory=dict)

    @classmethod
    def restore(cls, state):
        for side in ("asks", "bids"):
            state[side] = {float(k): v for k, v in state[side].items()}
        return cls(**state)

    def available(self, books):
        # Only execution sees the adjusted queues.
        asks, ask_debits = _available(books.short_asks, self.asks, True)
        bids, bid_debits = _available(books.long_bids, self.bids, False)
        state = replace(self, asks=ask_debits, bids=bid_debits)
        return replace(books, short_asks=asks, long_bids=bids), state

    def record(self, now, usd, fills):
        short, long = fills
        if not (short["complete"] and long["complete"]):
            raise ValueError("incomplete paired reduction")
        return Unwind(
            self.count + 1,
            now,
            self.closed + usd,
            self.short_cost + short["filled_usd"],
            self.long_proceeds + long["filled_usd"],
            _consume(self.asks, short),
            _consume(self.bids, long),
        )
