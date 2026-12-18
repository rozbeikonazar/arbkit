# ArbKit

ArbKit is a Python research project investigating cross-exchange cryptocurrency arbitrage. It covers two types of strategies.

- **CEX–CEX arbitrage** pairs spot and perpetual futures markets or two perpetual futures markets across centralised exchanges. The simulations account for order book depth, trading fees, funding and execution delays.
- **DEX–CEX arbitrage** compares decentralised liquidity pools with centralised exchanges, accounting for swap costs, transfer delays and hedging.

This repository contains selected components from a larger private research system. You can run the tests and use the models with your own inputs. Reproducing the historical studies requires private datasets and trading rules.

## CEX–CEX arbitrage

### Signal persistence

Of 1,531 spread episodes, 26% met the eligibility criteria at every recorded check through 30 seconds and 8.2% through three minutes. Among episodes with observations at both endpoints, the median spread change after three minutes was only −0.15 percentage points. Comparing endpoints alone can miss temporary lapses in eligibility. The sample includes repeated observations of the same markets.

### Execution costs on 441 paper trades

From 6–15 December 2026, I recorded simulated entry and exit fills for 441 closed trades across 20 assets using observed CEX order books. Across these trades, mean midpoint capture was 3.8% of per-leg size. Walking both books cost 1.5 percentage points on the short leg and 1.6 on the long leg, including both entry and exit. Together these consumed roughly four fifths of midpoint capture before fees and funding. That comparison uses the ratio of sample means.

![Mean midpoint capture, simulated execution costs, fees, funding and net result](figures/costs.svg)

### Staged exits across 136 historical signals

I replayed 136 CEX–CEX exit signals, holding the original quantities and spread limit fixed. The replay compared filling both legs in full with reducing them proportionally over up to five minutes. Staging increased five-minute completion from 54 to 66 exits. Another 24 staged exits remained partly open and exposed to price changes.

![Full-size exits completed in 54 of 136 cases and staged exits in 66 of 136](figures/completion.svg)

The replay used only recorded depth from the same observation stream, often just the best level after the signal. It deducted simulated consumption and stopped when observations or the original trade window ended. Unobserved depth could improve completion, while stale quotes and competing orders could reduce it. These conditional results say little about the value of the original signals.

These studies use selected observations that may be correlated. The charts summarise simulated execution on historical order books.

## DEX–CEX transfers

A pool price answers a different question from a swap quote. The first describes the exchange rate at the current pool state. The second estimates what a specific trade can receive.

1. **Read the pool.** [Pool discovery](arbkit/sources.py) matches the base token by address. For a constant-product pool, [the pricing functions](arbkit/pools.py) divide each reserve by its token’s decimal scale before taking the quote-to-base ratio. For a v3 pool, the token 1 price of token 0 is `(sqrtPriceX96 / 2**96)**2 × 10**(decimals0 − decimals1)`. Reverse the ratio when token 1 is the base.
2. **Estimate available depth.** The v3 calculation uses active liquidity to estimate how much quote currency would move the price by a caller-specified fraction. Crossing a tick where active liquidity changes invalidates that approximation. The [route model](arbkit/route.py) takes a size-specific swap quote separately.
3. **Reprice at arrival.** For a DEX purchase, [settlement](arbkit/transfer.py) walks the CEX bids observed after the transfer. Compare proceeds after costs with the original outlay and inspect the fraction sold. For the reverse direction, deduct withdrawal fees in tokens and supply a later DEX sell quote.
4. **Compare hedge scenarios.** For the unhedged case, inventory remains exposed in transit. To evaluate a short hedge, walk perpetual bids at departure and asks at arrival. Combine the matched quantity’s hedge result after taker fees with the transfer result. Report any unmatched inventory separately. These helpers omit funding and liquidation during transit.

## Architecture

```mermaid
flowchart TD
    A[Public ticker requests] --> B[Normalized quotes]
    C[Order book stream] --> D[Receipt and reconnect checks]
    D --> E[Paired book walks]
    E --> F[Fill evidence]
    F --> G[Liquidity debits]
    G --> E
    F --> H[Decimal replay audit]
    I[Historical bars and settlements] --> J[Time grid]
    K[Pool observations] --> L[Route comparison]
    B --> L
    E --> L
    L --> M[Delayed settlement scenarios]
```

The arrows show data dependencies. Callers supply observations, timestamps and costs, and coordinate the components.

| Module | Method and assumptions |
| --- | --- |
| [tickers](arbkit/tickers.py) | Map public CCXT responses for Binance, Gate, Bybit, MEXC, BingX and KuCoin to a common symbol dictionary. Supply an asynchronous client to `fetch`. Separate responses can have different timestamps. |
| [books](arbkit/books.py) | `BookFeed` expects a venue with `ex.watch_order_book`. Compare monotonic receipt time with the last change in nonce, timestamp or best levels. Check `ok`, `fresh_gen`, age and crossed prices separately. A deeper change may leave the signature unchanged. |
| [paper](arbkit/paper.py) | Use ordered levels in contracts, a base quantity per contract and a price multiplier per leg. Walk by quote notional on entry and by base quantity on exit. `fills` preserves the marginal level, unfilled quantity and one extra level when available. |
| [liquidity](arbkit/liquidity.py) | Carry the state returned by `Unwind.available` and `record` between observations. Unchanged displayed size cannot refill a consumed queue. This state applies to one paired unwind. Independent instances can reuse depth. |
| [sources](arbkit/sources.py) and [pools](arbkit/pools.py) | Select the most liquid matching base-token pool on DexScreener. Convert supplied reserve or square-root price readings with token decimals. The v3 depth estimate assumes constant active liquidity within the range. |
| [route](arbkit/route.py) and [transfer](arbkit/transfer.py) | Compare size-specific swap quotes with CEX depth. Supply a later book or swap quote for settlement and optionally model a short hedge. Inspect fill fractions and `fee_known`. Unknown withdrawal fees count as zero and unsold CEX inventory receives no terminal value. |

## Run locally

Use Python 3.12 or later from this directory. The tests use local fixtures. Live CEX collection additionally needs a compatible CCXT client supplied by the caller.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install '.[test]'
python -m pytest -q
```

To follow one paired exit through two book updates, run `python -m pytest -q tests/test_liquidity.py`. In [this example](tests/test_liquidity.py), a simulated sale uses all 70 units at the bid. Replaying the same snapshot leaves zero available. When displayed size rises to 100, only the additional 30 units become available.

A synthetic two-level ask illustrates the difference between a complete quote and a partial fill.

```python
from arbkit.paper import fill_detail, walk_usd

asks = [[1.00, 100], [1.10, 1000]]
assert walk_usd(asks, 210) == 1.05
assert walk_usd(asks, 1300) is None
assert fill_detail(asks, usd=1300)["unfilled_usd"] == 100
```

## Historical inputs

The larger research system also ran a candle backtest over a universe of **775 assets from December 2025 through November 2026**. Available history varied by asset and venue. Some venues only supplied listings still active at collection time, introducing survivorship bias. Candle closes cannot establish executable depth. The CEX–CEX studies above used separate order book observations.

[replay.leg](arbkit/replay.py) takes a NumPy matrix with columns for opening time in seconds, an unused field, close and traded volume. Supply only bars inside the requested window. The grid has `n` intervals of `step` seconds beginning at `start`. A missing or untraded final native candle leaves a missing close. Settlement pairs of time and rate belong to the interval ending at or immediately after the event.

`replay.replay` checks a complete four-fill record against independent decimal walks. Key fills by `(phase, leg)` using entry/exit and short/long. Convert level amounts to base units and prices and quantities to Decimal before replay. Supply side, timestamp (`ts`), relevant best price, filled base and USD, VWAP, multiplier (`mult`) and fractional fee rate for each fill. The trade row supplies timestamps, per-leg prices, size, closing spread, fees, funding and P&L for reconciliation. Run with assertions enabled. This audit assumes complete fills and cannot recover queue priority or market impact.
