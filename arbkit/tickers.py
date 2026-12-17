"""Public bulk ticker adapters for asynchronous CCXT clients."""

from typing import Dict, List, Optional, Tuple

# (ccxt_id, kind) -> list of requests; each request = (method, params, path to the row list,
# id field, {our key: raw field}). Requests of one venue are merged per market id.
SPECS: Dict[Tuple[str, str], List[tuple]] = {
    ("gate", "perp"): [
        (
            "publicFuturesGetSettleTickers",
            {"settle": "usdt"},
            (),
            "contract",
            {
                "bid": "highest_bid",
                "ask": "lowest_ask",
                "last": "last",
                "markPrice": "mark_price",
                "indexPrice": "index_price",
                "quoteVolume": "volume_24h_quote",
            },
        )
    ],
    ("gate", "spot"): [
        (
            "publicSpotGetTickers",
            {},
            (),
            "currency_pair",
            {"bid": "highest_bid", "ask": "lowest_ask", "last": "last", "quoteVolume": "quote_volume"},
        )
    ],
    ("binanceusdm", "perp"): [
        (
            "fapiPublicGetTicker24hr",
            {},
            (),
            "symbol",
            {"last": "lastPrice", "quoteVolume": "quoteVolume", "timestamp": "closeTime"},
        ),
        ("fapiPublicGetTickerBookTicker", {}, (), "symbol", {"bid": "bidPrice", "ask": "askPrice"}),
    ],
    ("binance", "spot"): [
        ("publicGetTickerBookTicker", {}, (), "symbol", {"bid": "bidPrice", "ask": "askPrice"})
    ],
    ("bybit", "perp"): [
        (
            "publicGetV5MarketTickers",
            {"category": "linear"},
            ("result", "list"),
            "symbol",
            {
                "bid": "bid1Price",
                "ask": "ask1Price",
                "last": "lastPrice",
                "markPrice": "markPrice",
                "indexPrice": "indexPrice",
                "quoteVolume": "turnover24h",
            },
        )
    ],
    ("bybit", "spot"): [
        (
            "publicGetV5MarketTickers",
            {"category": "spot"},
            ("result", "list"),
            "symbol",
            {"bid": "bid1Price", "ask": "ask1Price", "last": "lastPrice", "quoteVolume": "turnover24h"},
        )
    ],
    ("mexc", "perp"): [
        (
            "contractPublicGetTicker",
            {},
            ("data",),
            "symbol",
            {
                "bid": "bid1",
                "ask": "ask1",
                "last": "lastPrice",
                "markPrice": "fairPrice",
                "indexPrice": "indexPrice",
                "quoteVolume": "amount24",
                "timestamp": "timestamp",
            },
        )
    ],
    ("mexc", "spot"): [
        ("spotPublicGetTickerBookTicker", {}, (), "symbol", {"bid": "bidPrice", "ask": "askPrice"})
    ],
    ("bingx", "perp"): [
        (
            "swapV2PublicGetQuoteTicker",
            {},
            ("data",),
            "symbol",
            {
                "bid": "bidPrice",
                "ask": "askPrice",
                "last": "lastPrice",
                "quoteVolume": "quoteVolume",
                "timestamp": "closeTime",
            },
        )
    ],
    ("kucoinfutures", "perp"): [
        (
            "futuresPublicGetContractsActive",
            {},
            ("data",),
            "symbol",
            {
                "last": "lastTradePrice",
                "markPrice": "markPrice",
                "indexPrice": "indexPrice",
                "quoteVolume": "turnoverOf24h",
            },
        ),
        (
            "futuresPublicGetAllTickers",
            {},
            ("data",),
            "symbol",
            {"bid": "bestBidPrice", "ask": "bestAskPrice"},
        ),
    ],
    ("kucoin", "spot"): [
        (
            "publicGetMarketAllTickers",
            {},
            ("data", "ticker"),
            "symbol",
            {"bid": "buy", "ask": "sell", "last": "last", "quoteVolume": "volValue"},
        )
    ],
}


BINANCE_PRICES = [
    ("fapiPublicV2GetTickerPrice", {}, (), "symbol", {"last": "price", "timestamp": "time"}),
    ("fapiPublicGetTickerBookTicker", {}, (), "symbol", {"bid": "bidPrice", "ask": "askPrice"}),
]
BINANCE_VOLUME = [("fapiPublicGetTicker24hr", {}, (), "symbol", {"quoteVolume": "quoteVolume"})]


def spec_for(ccxt_id: str, kind: str) -> Optional[List[tuple]]:
    return SPECS.get((ccxt_id, kind))


def _num(x) -> Optional[float]:
    if x is None or x == "":
        return None
    v = float(x)
    return v if v == v else None  # NaN -> None


def rows_of(resp, path) -> list:
    for k in path:
        resp = resp[k]
    if not isinstance(resp, list):
        raise ValueError(f"expected a list at {path}, got {type(resp).__name__}")
    return resp


def parse(responses: List, spec: List[tuple], id2sym: Dict[str, str]) -> Dict[str, dict]:
    """responses[i] answers spec[i]. Returns {ccxt symbol: ticker-like dict} for mapped ids only.
    Raises (KeyError/ValueError/TypeError) if a response isn't shaped as the spec says."""
    out: Dict[str, dict] = {}
    for resp, (_, _, path, idf, fields) in zip(responses, spec):
        for r in rows_of(resp, path):
            sym = id2sym.get(r[idf])
            if sym is None:
                continue
            t = out.get(sym)
            if t is None:
                t = out[sym] = {}
            for key, raw in fields.items():
                v = r.get(raw)
                if v is not None and v != "":
                    t[key] = int(float(v)) if key == "timestamp" else _num(v)
    return out


async def fetch(ex, spec: List[tuple]) -> List:
    import asyncio

    return await asyncio.gather(*(getattr(ex, m)(dict(p)) for m, p, *_ in spec))
