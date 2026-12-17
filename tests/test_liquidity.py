from arbkit.liquidity import Unwind
from arbkit.paper import Books


def test_same_queue_cannot_fill_twice():
    b = Books([[1.09, 500]], [[1, 500]], [[1.0, 70]], [[1.1, 500]])
    state = Unwind().record(1001, 70, b.fills(qty_short=70 / 1.1, qty_long=70))
    remaining, state = state.available(b)
    assert remaining.long_bids == []
    assert state.closed == 70
    b.long_bids = [[1.0, 100]]
    remaining, state = state.available(b)
    assert remaining.long_bids == [[1.0, 30]]
