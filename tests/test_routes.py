import pytest
from arbkit.sources import pick_pool

from arbkit import pools as O
from arbkit import route as R
from arbkit import transfer as T


def test_walks_fill_partially_when_the_book_is_thin():
    usd, filled = R.walk_sell([(1.0, 100), (0.9, 50)], 200)
    assert filled == 150 and usd == pytest.approx(145.0)
    tokens, spent = R.walk_buy([(1.0, 100), (2.0, 10)], 150)
    assert tokens == pytest.approx(110) and spent == pytest.approx(120)


def test_dex_to_cex_net_counts_every_cost():
    # $300 buys 1000 tokens on the DEX; CEX bids pay 0.33 -> $330 - 0.1% taker
    c = R.dex_to_cex(300, 1000, [(0.33, 5000)], 0.001, gas_usd=0.5, transfer_usd=0.2, return_usd=1.0)
    assert c.back_usd == pytest.approx(330 * 0.999)
    assert c.net_usd == pytest.approx(330 * 0.999 - 300 - 0.5 - 0.2 - 1.0)
    assert c.cex_fill == pytest.approx(1.0) and not c.note
    thin = R.dex_to_cex(300, 1000, [(0.33, 500)], 0.001, 0, 0, 0)
    assert thin.cex_fill == pytest.approx(0.5) and thin.note == "book too thin"


def test_cex_to_dex_withdraw_fee_and_unknown_fee():
    sell = lambda t: (t * 0.12, 0.3)  # noqa: E731 - DEX pays 0.12/token, $0.3 gas
    c = R.cex_to_dex(100, [(0.10, 10_000)], 0.001, 10.0, sell, return_usd=0.5)
    tokens = 1000 * 0.999 - 10
    assert c.tokens == pytest.approx(tokens) and c.withdraw_fee_usd == pytest.approx(1.0)
    assert c.net_usd == pytest.approx(tokens * 0.12 - 100 - 0.3 - 0.5) and c.fee_known
    u = R.cex_to_dex(100, [(0.10, 10_000)], 0.001, None, sell, 0)
    assert not u.fee_known and u.tokens == pytest.approx(999)
    eaten = R.cex_to_dex(1, [(0.10, 10_000)], 0.0, 50.0, sell, 0)
    assert eaten.tokens == 0 and eaten.note == "withdrawal fee >= tokens" and eaten.back_usd == 0


def test_pool_pick():
    pairs = [
        {
            "baseToken": {"address": "0xABC"},
            "priceUsd": "1.0",
            "liquidity": {"usd": 10},
            "pairAddress": "p1",
        },
        {
            "baseToken": {"address": "0xabc"},
            "priceUsd": "1.1",
            "liquidity": {"usd": 50},
            "pairAddress": "p2",
        },
        {
            "baseToken": {"address": "0xother"},
            "quoteToken": {"address": "0xabc"},
            "priceUsd": "9",
            "liquidity": {"usd": 999},
            "pairAddress": "p3",
        },
    ]
    assert pick_pool(pairs, "0xabc")["pair"] == "p2"
    assert pick_pool(pairs, "0xABC", solana=True)["pair"] == "p1"  # Solana: case-sensitive


def test_perp_walks_use_contract_size_and_hedge_pnl():
    entry, fill = T.perp_walk_sell([(1.0, 50), (0.9, 100)], 1000, contract_size=10)  # 500 + 1000 tokens
    assert fill == 1.0 and entry == pytest.approx((500 * 1.0 + 500 * 0.9) / 1000)
    exit_, fill2 = T.perp_walk_buy([(0.8, 10)], 1000, contract_size=10)
    assert fill2 == pytest.approx(0.1) and exit_ == 0.8
    assert T.hedge_pnl(1000, 0.11, 0.10, 0.001) == pytest.approx(10 - 0.001 * 1000 * 0.21)


def _encode_results(results):
    """ABI-encode (bool, bytes)[] like Multicall3.aggregate3 returns."""
    n = len(results)
    tuples, offs, pos = [], [], 32 * n
    for ok, data in results:
        pad = data + b"\0" * (-len(data) % 32)
        enc = (
            int(ok).to_bytes(32, "big") + (64).to_bytes(32, "big") + len(data).to_bytes(32, "big") + pad
        )
        offs.append(pos)
        pos += len(enc)
        tuples.append(enc)
    body = (
        (32).to_bytes(32, "big") + n.to_bytes(32, "big") + b"".join(o.to_bytes(32, "big") for o in offs)
    )
    return "0x" + (body + b"".join(tuples)).hex()


def _decode_calls(data):
    w = bytes.fromhex(data[10:])
    word = lambda i: w[32 * i : 32 * i + 32]  # noqa: E731
    n = int.from_bytes(word(1), "big")
    return [("0x" + word(2 + n + 5 * i)[12:].hex(), word(2 + n + 5 * i + 4)[:4].hex()) for i in range(n)]


def test_multicall_roundtrip_and_pool_prices():
    calls = [("0x" + "11" * 20, O.SEL["slot0"]), ("0x" + "22" * 20, O.SEL["getReserves"])]
    assert _decode_calls(O.encode_aggregate3(calls)) == calls
    res = [(True, b"\x01" * 64), (False, b"")]
    assert O.decode_aggregate3(_encode_results(res)) == res
    assert O.v2_price(1000 * 10**18, 100 * 10**6, 18, 6, True) == pytest.approx(0.1)
    assert O.v2_price(100 * 10**6, 1000 * 10**18, 6, 18, False) == pytest.approx(0.1)
    sqrt = int((0.1 * 10 ** (6 - 18)) ** 0.5 * O.Q96)
    assert O.v3_price(sqrt, 18, 6, True) == pytest.approx(0.1, rel=1e-9)
