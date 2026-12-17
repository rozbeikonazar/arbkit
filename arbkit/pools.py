AGGREGATE3 = "82ad56cb"
SEL = {
    "getReserves": "0902f1ac",
    "slot0": "3850c7bd",
    "token0": "0dfe1681",
    "token1": "d21220a7",
    "decimals": "313ce567",
    "liquidity": "1a686502",
}
Q96 = 2**96


def encode_aggregate3(calls):
    """calls: [(target address, 4-byte selector hex)] -> calldata hex for aggregate3 with
    allowFailure = true on every call (no-argument calls only)."""
    n = len(calls)
    head = [32 * n + i * 160 for i in range(n)]  # each tuple: 5 words (selector padded)
    words = [f"{32:064x}", f"{n:064x}"] + [f"{h:064x}" for h in head]
    for target, sel in calls:
        words += [
            target.lower().replace("0x", "").rjust(64, "0"),
            f"{1:064x}",
            f"{96:064x}",
            f"{4:064x}",
            sel.ljust(64, "0"),
        ]
    return "0x" + AGGREGATE3 + "".join(words)


def decode_aggregate3(hexdata):
    """-> [(success bool, bytes)] in call order."""
    b = bytes.fromhex(hexdata[2:] if hexdata.startswith("0x") else hexdata)

    def word(off):
        return int.from_bytes(b[off : off + 32], "big")

    arr = word(0)
    n = word(arr)
    base = arr + 32
    out = []
    for i in range(n):
        t = base + word(base + 32 * i)
        ok = bool(word(t))
        boff = t + word(t + 32)
        ln = word(boff)
        out.append((ok, b[boff + 32 : boff + 32 + ln]))
    return out


def v2_price(r0, r1, d0, d1, base_is_token0):
    """Price of the base token in quote token units from v2 reserves."""
    if r0 <= 0 or r1 <= 0:
        return None
    p = (r1 / 10**d1) / (r0 / 10**d0)  # token1 per token0
    return p if base_is_token0 else 1 / p


def v3_depth(liquidity, sqrt_x96, d0, d1, quote_is_token1, move):
    """Quote-token units (not raw) that move a v3 pool's price by `move` from the current tick,
    using its active liquidity (valid while the move stays inside the current range)."""
    if liquidity <= 0 or sqrt_x96 <= 0:
        return 0.0
    sp = sqrt_x96 / Q96
    if quote_is_token1:
        return liquidity * sp * ((1 + move) ** 0.5 - 1) / 10**d1
    return liquidity / sp * (1 - 1 / (1 + move) ** 0.5) / 10**d0


def v3_price(sqrt_x96, d0, d1, base_is_token0):
    if sqrt_x96 <= 0:
        return None
    p = (sqrt_x96 / Q96) ** 2 * 10 ** (d0 - d1)  # token1 per token0
    return p if base_is_token0 else 1 / p
