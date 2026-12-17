import pytest
from arbkit.books import BookFeed, depth_usd, measure, walk
from arbkit.paper import fill_detail, walk_qty, walk_usd

from arbkit import books as t2

T = 1000
CLOCK = {"t": T}


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Drive receipt and content clocks together."""
    CLOCK["t"] = T
    monkeypatch.setattr(t2, "now_ms", lambda: CLOCK["t"])
    monkeypatch.setattr(t2, "mono_ms", lambda: float(CLOCK["t"]))
    return CLOCK


def test_walk_vwap_contract_size_and_thin_book():
    asks = [[1.00, 100], [1.10, 1000]]  # contracts of 1 coin
    assert walk(asks, 100) == pytest.approx(1.00)  # first level is exactly $100
    v = walk(asks, 210)  # $100 at 1.00 + $110 at 1.10
    assert v == pytest.approx(210 / (100 + 100))
    assert walk(asks, 10_000) is None  # only $1200 of book
    # contract size 10: 100 contracts = 1000 coins = $1000 at 1.00
    assert walk(asks, 1000, contract_size=10) == pytest.approx(1.00)


def test_depth_bands():
    bids = [[100, 1], [99.5, 2], [98.9, 5], [97, 100]]
    assert depth_usd(bids, 100, 1, "bids") == pytest.approx(100 + 199)  # >= 99.0
    assert depth_usd(bids, 100, 2, "bids") == pytest.approx(100 + 199 + 494.5)  # >= 98.0
    asks = [[10, 1], [10.15, 1], [10.25, 1]]
    assert depth_usd(asks, 10, 2, "asks") == pytest.approx(10 + 10.15)


def test_measure_handles_multiplier_between_legs():
    # short leg quotes 1000PEPE (mult 1000) at 0.0110 = 0.000011/coin; long leg PEPE at 0.0000100
    short_bids = [[0.0110, 1_000_000]]
    long_asks = [[0.0000100, 10**12]]
    m = measure(short_bids, long_asks, [100, 500], [1], short_mult=1000, long_mult=1)
    assert m["top"] == pytest.approx(10.0)
    assert m["exec"]["100"] == pytest.approx(10.0) and m["exec"]["500"] == pytest.approx(10.0)
    assert measure([], long_asks, [100], [1]) is None


def book(bid, ask, size=10_000):
    return {"bids": [[bid, size]], "asks": [[ask, size]]}


def test_fill_detail_thin_book_and_contract_size():
    d = fill_detail([[1.0, 10], [1.1, 10]], contract_size=10, usd=150)  # $100 + $50
    assert d["complete"] and d["n_levels"] == 2 and d["marginal_px"] == 1.1
    assert d["vwap"] == pytest.approx(walk_usd([[1.0, 10], [1.1, 10]], 150, 10))
    assert d["filled_base"] == pytest.approx(100 + 50 / 1.1)
    d = fill_detail([[1.0, 10], [1.1, 10]], qty=50)
    assert (
        not d["complete"]
        and d["unfilled_base"] == pytest.approx(30)
        and d["vwap"] == pytest.approx(1.05)
    )
    assert walk_qty([[1.0, 10], [1.1, 10]], 50) is None


def test_reconnect_cached_book_is_not_fresh_until_it_advances():
    sf = BookFeed(None, "X/USDT", None, 1, lambda f, e: None)
    sf.deliver(book(1.08, 1.081))
    assert sf.fresh_gen
    sf.fail(ConnectionError("dropped"))
    assert not sf.ok
    CLOCK["t"] = T + 2_000
    sf.deliver(book(1.08, 1.081))
    assert sf.gen == 2 and sf.ok and not sf.fresh_gen
    CLOCK["t"] = T + 3_000
    sf.deliver(book(1.079, 1.081))
    assert sf.fresh_gen
