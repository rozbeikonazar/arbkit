from __future__ import annotations

import threading
import time

import requests

UA = {"User-Agent": "arbkit/0.1"}


class Spacer:
    """Thread-safe minimum interval between calls to one host."""

    def __init__(self, seconds):
        self.s = float(seconds)
        self.lock = threading.Lock()
        self.next = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + self.s
        if t > now:
            time.sleep(t - now)


class Http:
    def __init__(self, rate_limits: dict, timeout=10, backoff=3.0):
        self.backoff = backoff
        self.session = requests.Session()
        self.session.headers.update(UA)
        self.timeout = timeout
        self.spacers = {k: Spacer(v) for k, v in (rate_limits or {}).items()}
        self.calls = {}

    def _call(self, host_key, method, url, **kw):
        sp = self.spacers.get(host_key)
        if sp:
            sp.wait()
        for attempt in (1, 2):
            self.calls[host_key] = self.calls.get(host_key, 0) + 1
            r = self.session.request(method, url, timeout=self.timeout, **kw)
            if r.status_code != 429 or attempt == 2:
                break
            self.calls["429"] = self.calls.get("429", 0) + 1
            time.sleep(self.backoff)  # rate limited: wait once, retry once
        if r.status_code >= 400:  # keep the API's reason (e.g. NO_ROUTES_FOUND)
            raise RuntimeError(f"{host_key} HTTP {r.status_code}: {r.text[:160]}")
        return r.json()

    def get(self, host_key, url, **kw):
        return self._call(host_key, "GET", url, **kw)

    def post(self, host_key, url, **kw):
        return self._call(host_key, "POST", url, **kw)


def pick_pool(pairs, contract, solana=False):
    """Most liquid pool where `contract` is the BASE token (DexScreener's priceUsd is the base
    token's price). Returns dict or None."""
    want = contract if solana else contract.lower()
    best = None
    for p in pairs or []:
        a = (p.get("baseToken") or {}).get("address") or ""
        if (a if solana else a.lower()) != want:
            continue
        liq = (p.get("liquidity") or {}).get("usd") or 0.0
        try:
            px = float(p.get("priceUsd") or 0)
        except ValueError:
            continue
        if px <= 0:
            continue
        if best is None or liq > best["liq"]:
            try:
                native = float(p.get("priceNative") or 0) or None
            except ValueError:
                native = None
            best = dict(
                price=px,
                liq=float(liq),
                pair=p.get("pairAddress"),
                dex=p.get("dexId"),
                vol_h24=float((p.get("volume") or {}).get("h24") or 0.0),
                quote=(p.get("quoteToken") or {}).get("address"),
                native=native,
                labels=p.get("labels") or [],
                src="dexscreener",
            )
    return best


def dexscreener_prices(http: Http, ds_chain, contracts, solana=False, batch=30):
    """{contract: pool dict} for the tokens that have a pool on this chain."""
    out = {}
    contracts = list(contracts)
    for i in range(0, len(contracts), batch):
        part = contracts[i : i + batch]
        try:
            pairs = http.get(
                "dexscreener", f"https://api.dexscreener.com/tokens/v1/{ds_chain}/{','.join(part)}"
            )
        except Exception:  # noqa: BLE001 - one failed batch must not stop the screen
            continue
        by = {}
        for p in pairs or []:
            a = (p.get("baseToken") or {}).get("address") or ""
            by.setdefault(a if solana else a.lower(), []).append(p)
        for c in part:
            pool = pick_pool(by.get(c, []), c, solana)
            if pool:
                out[c] = pool
    return out
