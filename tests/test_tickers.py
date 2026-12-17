import pytest

from arbkit import tickers as fast


def test_merges_two_requests_and_keeps_mapped_ids_only():
    spec = fast.spec_for("binanceusdm", "perp")
    t24 = [
        {"symbol": "BTCUSDT", "lastPrice": "100.1", "quoteVolume": "1e9", "closeTime": 1000},
        {"symbol": "ZZZUSDT", "lastPrice": "1", "quoteVolume": "5", "closeTime": 1},
    ]
    book = [{"symbol": "BTCUSDT", "bidPrice": "100.10", "askPrice": "100.20"}]
    out = fast.parse([t24, book], spec, {"BTCUSDT": "BTC/USDT:USDT"})
    assert out == {
        "BTC/USDT:USDT": {
            "last": 100.1,
            "quoteVolume": 1e9,
            "timestamp": 1000,
            "bid": 100.1,
            "ask": 100.2,
        }
    }


@pytest.mark.parametrize(
    "ccxt_id,kind,resp,row_id,expect",
    [
        (
            "mexc",
            "perp",
            {
                "data": [
                    {
                        "symbol": "MEME_USDT",
                        "bid1": 0.0004785,
                        "ask1": 0.0004787,
                        "lastPrice": 0.0004785,
                        "fairPrice": 0.0004844,
                        "indexPrice": 0.0005632,
                        "amount24": 1004211.8,
                        "timestamp": 1,
                    }
                ]
            },
            "MEME_USDT",
            {"bid": 0.0004785, "ask": 0.0004787, "markPrice": 0.0004844, "indexPrice": 0.0005632},
        ),
        (
            "gate",
            "perp",
            [
                {
                    "contract": "X_USDT",
                    "highest_bid": "1.0",
                    "lowest_ask": "1.1",
                    "last": "1.05",
                    "mark_price": "1.04",
                    "index_price": "1.03",
                    "volume_24h_quote": "7573",
                }
            ],
            "X_USDT",
            {"bid": 1.0, "ask": 1.1, "markPrice": 1.04, "quoteVolume": 7573.0},
        ),
        (
            "bybit",
            "spot",
            {
                "result": {
                    "list": [
                        {
                            "symbol": "XUSDT",
                            "bid1Price": "2",
                            "ask1Price": "2.1",
                            "lastPrice": "2.05",
                            "turnover24h": "10",
                        }
                    ]
                }
            },
            "XUSDT",
            {"bid": 2.0, "ask": 2.1, "last": 2.05, "quoteVolume": 10.0},
        ),
        (
            "kucoin",
            "spot",
            {
                "data": {
                    "ticker": [
                        {"symbol": "X-USDT", "buy": "3", "sell": "3.1", "last": "3", "volValue": "99"}
                    ]
                }
            },
            "X-USDT",
            {"bid": 3.0, "ask": 3.1, "quoteVolume": 99.0},
        ),
        (
            "bingx",
            "perp",
            {
                "data": [
                    {
                        "symbol": "X-USDT",
                        "bidPrice": "4",
                        "askPrice": "4.1",
                        "lastPrice": "4",
                        "quoteVolume": "1",
                        "closeTime": 5,
                    }
                ]
            },
            "X-USDT",
            {"bid": 4.0, "ask": 4.1, "timestamp": 5},
        ),
    ],
)
def test_single_request_venues(ccxt_id, kind, resp, row_id, expect):
    out = fast.parse([resp], fast.spec_for(ccxt_id, kind), {row_id: "S"})
    assert expect.items() <= out["S"].items()


def test_empty_fields_are_skipped_and_bad_shape_raises():
    spec = fast.spec_for("gate", "spot")
    out = fast.parse(
        [
            [
                {
                    "currency_pair": "X_USDT",
                    "highest_bid": "",
                    "lowest_ask": "1",
                    "last": None,
                    "quote_volume": "3",
                }
            ]
        ],
        spec,
        {"X_USDT": "X/USDT"},
    )
    assert out == {"X/USDT": {"ask": 1.0, "quoteVolume": 3.0}}
    with pytest.raises(Exception):
        fast.parse([{"unexpected": "dict"}], spec, {})
