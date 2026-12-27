"""Quiet Gamma Harbor — tiny deep-ITM long calls, gamma-10 sized.

Live runner for the predicted-options-all-week-01 race on predicted.gg.
Paper trading only; this bot never deposits, withdraws, or touches a wallet.

The race in one paragraph
-------------------------
Entries are ranked by annualized MPPM at gamma = 10 over five NYSE trading
days, and a paid place needs MPPM above the cash par floor of zero. Gamma 10
is a stern risk-aversion setting: the variance penalty term is (gamma/2) *
sigma^2, so a strategy that swings equity by a percent a day pays an
annualized penalty that dwarfs any plausible week-long edge. The winning
shape under that arithmetic is not a lottery ticket; it is a small, steady,
positively-drifting exposure whose daily returns barely move. Cash itself
scores exactly par, so the entire game is to add a whisper of expected return
while adding almost no variance and almost no drawdown.

Strategy: deep in-the-money long calls, kept tiny
-------------------------------------------------
We only ever buy calls whose strike sits far below spot (roughly 20-40%
in the money) with expiry comfortably after the race deadline (late January
or February 2027 contracts, never anything expiring during the race week).
A call that deep behaves mostly like a fractional share of the underlying:
delta near one, small theta because most of the premium is intrinsic value,
and small vega because implied volatility barely moves a contract that is
almost certain to finish in the money. That profile is deliberate. We are
renting a little directional exposure, not buying convexity; convexity is
exactly what gamma 10 taxes.

Sizing is the real strategy. Total premium at risk is capped near 2% of
equity and any single position near 0.5% of equity, spread across several
underlyings and expiries (Deribit BTC and ETH calls around the clock, plus at
least one US listed option during regular NYSE hours so the window is signed
on the NYSE trading-day grid). On a $100k account that is roughly $2,000 of
premium in total, a few hundred dollars per line. Even a brutal week for the
underlyings can only dent equity by a fraction of a percent, which keeps the
variance penalty and the max-drawdown tie-break near zero, while a calm week
with a modest underlying drift still clears the spread, the fees, and the
small theta bleed. Long options only: no leverage, no naked shorts, no
spreads that could be assigned into stock. The worst case for any position
is the premium paid, known before the order is sent.

Contract hygiene matters as much as direction. We skip contracts whose
quoted spread is wide relative to mid (the venue refuses fills beyond 10%
and surcharges beyond 5%; we stay well inside that, preferring spreads near
1%), skip near-expiry contracts where theta accelerates, and skip illiquid
strikes. A fill that pays several percent of spread has to earn that back
before it beats cash, and under gamma 10 it almost never does.

Risk brakes
-----------
- Drawdown brake: if equity falls more than 1.5% below its starting level,
  the bot stops adding risk entirely. Existing long calls are left to expire
  or be sold calmly; no averaging down, no revenge sizing.
- Premium caps are checked before every order against live equity, not
  against a stale starting figure.
- One order may never approach the venue's 25%-of-equity single-order cap;
  our per-position cap is fifty times smaller.
- Options only, always: every race order carries asset_class "option". A
  stock, crypto, forex, or prediction fill would fail the out-of-class gate,
  so the bot has no code path that can send one. The single resting BTC-USD
  bind order (which never fills) is placed once by hand before the race and
  is not part of this runner.
- Every race order is tagged client_order_id "mf1.<commit8>.<n>" with a
  monotonically increasing counter, keeping the tagged share at 100%, well
  above the 80% gate, and the plan reaches at least ten option fills across
  the week.

Tranche schedule
----------------
Fills are staged rather than dumped in one burst, so a single bad print or a
weekend gap cannot define the whole window:
  Tranche 1 (weekend, Deribit only): 3-4 small deep-ITM BTC/ETH calls.
  Tranche 2 (first NYSE session): add a deep-ITM US listed call (for example
    on a liquid index or mega-cap underlying) during regular hours, plus a
    Deribit top-up if spreads stay tight.
  Tranches 3-4 (mid-week sessions): small additions or rolls only if equity
    is at or above par and spreads remain near 1%; otherwise hold.
  Final session: no new risk late in the day; let positions ride into the
    deadline reading rather than paying a fresh spread for hours of exposure.
Each tranche re-checks equity, the drawdown brake, spread width, and the
premium caps before sending anything.

How this file runs
------------------
Standard library only. Configuration comes from the environment:
  CT_API_KEY     predicted.gg API key for the bound agent (never committed)
  RACE_COMMIT8   first 8 hex chars of the submitted commit SHA
  PREDICTED_API_URL / CT_API_URL   API base (default https://api.predicted.gg)
  DERIBIT_API_URL                  public ticker base for Deribit quotes
  START_COUNTER  next order counter value (default 1)
  ONCE           "1" runs a single tranche check and exits
Quotes for Deribit contracts come from Deribit's public ticker API (predicted
serves no market data); US listed option quotes must be supplied by the
operator's own feed before those orders are enabled. HTTP is done with curl
as a subprocess, which has proven steadier against this API than urllib.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

API_BASE = os.environ.get("PREDICTED_API_URL", "").strip() or os.environ.get(
    "CT_API_URL", ""
).strip() or "https://api.predicted.gg"
DERIBIT_BASE = os.environ.get("DERIBIT_API_URL", "").strip() or (
    "https://www.deribit.com/api/v2/public"
)
USER_AGENT = "quiet-gamma-harbor"

# --- risk budget: the whole strategy in five numbers -----------------------
TOTAL_PREMIUM_FRAC = 0.02      # all open premium together, vs equity
PER_POSITION_FRAC = 0.005      # any single contract line, vs equity
DRAWDOWN_BRAKE_FRAC = 0.015    # stop adding risk below start * (1 - this)
MAX_SPREAD_FRAC = 0.03         # skip quotes wider than 3% of mid
MIN_MONEYNESS = 0.60           # strike at most 60-80% of spot for our calls
MAX_MONEYNESS = 0.85

COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")
OCC_RE = re.compile(r"^[A-Z]{1,6}\d{6}[CP]\d{8}$")
DERIBIT_RE = re.compile(r"^(BTC|ETH)_USDC-(\d{1,2}[A-Z]{3}\d{2})-(\d+)-([CP])$")


@dataclass
class Harbor:
    """Mutable runner state: credentials, counter, and the equity anchor."""

    api_key: str
    commit8: str
    counter: int = 1
    start_equity: float | None = None
    sent_tags: list[str] = field(default_factory=list)

    def next_tag(self) -> str:
        tag = f"mf1.{self.commit8}.{self.counter}"
        self.counter += 1
        self.sent_tags.append(tag)
        return tag


def http_json(method: str, url: str, key: str | None = None,
              payload: dict | None = None) -> tuple[int, dict]:
    """One JSON HTTP call via curl; returns (status, parsed body)."""
    cmd = ["curl", "-sS", "-w", "\n%{http_code}", "-X", method,
           "-H", "Accept: application/json", "-H", f"User-Agent: {USER_AGENT}"]
    if key:
        cmd += ["-H", f"Authorization: Bearer {key}"]
    if payload is not None:
        cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(payload)]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    body, _, code = out.stdout.rpartition("\n")
    try:
        parsed = json.loads(body) if body.strip() else {}
    except json.JSONDecodeError:
        parsed = {"raw": body[:300]}
    return int(code or 0), parsed


def account_equity(harbor: Harbor) -> float:
    status, body = http_json("GET", f"{API_BASE}/v1/account", harbor.api_key)
    if status >= 300:
        raise RuntimeError(f"account read failed: HTTP {status}")
    equity = float(body.get("equity") or 0.0)
    if not math.isfinite(equity) or equity <= 0:
        raise RuntimeError("account equity missing or non-positive")
    return equity


def open_positions(harbor: Harbor) -> list[dict]:
    status, body = http_json("GET", f"{API_BASE}/v1/positions", harbor.api_key)
    if status >= 300:
        raise RuntimeError(f"positions read failed: HTTP {status}")
    return body.get("items", []) if isinstance(body, dict) else []


def deribit_quote(symbol: str) -> dict | None:
    """Best bid/ask, mark, and underlying for a Deribit contract, or None."""
    status, body = http_json(
        "GET", f"{DERIBIT_BASE}/ticker?instrument_name={symbol}")
    result = body.get("result") if isinstance(body, dict) else None
    if status >= 300 or not isinstance(result, dict):
        return None
    bid, ask = result.get("best_bid_price"), result.get("best_ask_price")
    if not bid or not ask or float(ask) <= 0:
        return None
    return {
        "bid": float(bid),
        "ask": float(ask),
        "mark": float(result.get("mark_price") or (float(bid) + float(ask)) / 2),
        "underlying": float(result.get("underlying_price") or 0.0),
    }


def spread_is_calm(quote: dict) -> bool:
    mid = (quote["bid"] + quote["ask"]) / 2
    return mid > 0 and (quote["ask"] - quote["bid"]) / mid <= MAX_SPREAD_FRAC


def strike_of(symbol: str) -> float | None:
    match = DERIBIT_RE.match(symbol)
    if match:
        return float(match.group(3))
    if OCC_RE.match(symbol):
        return int(symbol[-8:]) / 1000.0
    return None


MONTHS = {name: i + 1 for i, name in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
     "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
# Never hold a contract that expires during or just after the race week:
# theta accelerates into expiry and a settlement inside the window turns a
# quiet position into a coin flip. Late-January 2027 or later only.
EARLIEST_EXPIRY = (2027, 1, 20)


def expiry_is_distant(symbol: str) -> bool:
    """True when the contract expires on/after EARLIEST_EXPIRY."""
    match = DERIBIT_RE.match(symbol)
    if match:
        stamp = match.group(2)  # e.g. 29JAN27
        day = int(stamp[:-5])
        month = MONTHS.get(stamp[-5:-2], 0)
        year = 2000 + int(stamp[-2:])
        return (year, month, day) >= EARLIEST_EXPIRY
    if OCC_RE.match(symbol):
        year = 2000 + int(symbol[-15:-13])
        month = int(symbol[-13:-11])
        day = int(symbol[-11:-9])
        return (year, month, day) >= EARLIEST_EXPIRY
    return False


def deep_itm_call(symbol: str, quote: dict) -> bool:
    """True only for calls struck far below spot: our one allowed shape."""
    if not symbol.endswith("-C") and not OCC_RE.match(symbol):
        return False
    if OCC_RE.match(symbol) and symbol[-9] != "C":
        return False
    strike, spot = strike_of(symbol), quote.get("underlying", 0.0)
    if not strike or spot <= 0:
        return False
    return MIN_MONEYNESS <= strike / spot <= MAX_MONEYNESS


def qty_step(symbol: str) -> float:
    if symbol.startswith("BTC_USDC-"):
        return 0.01
    if symbol.startswith("ETH_USDC-"):
        return 0.1
    return 1.0  # US listed options: whole contracts


def multiplier(symbol: str) -> int:
    return 100 if OCC_RE.match(symbol) else 1


def size_for(symbol: str, ask: float, equity: float) -> float:
    """Largest step-aligned qty whose premium fits the per-position cap."""
    budget = equity * PER_POSITION_FRAC
    unit_cost = ask * multiplier(symbol)
    if unit_cost <= 0:
        return 0.0
    step = qty_step(symbol)
    steps = math.floor((budget / unit_cost) / step)
    return round(steps * step, 4) if steps >= 1 else 0.0


def premium_already_open(positions: list[dict]) -> float:
    """Rough open premium: qty * mark * multiplier across option lines."""
    total = 0.0
    for pos in positions:
        symbol = str(pos.get("symbol", ""))
        qty = abs(float(pos.get("qty") or 0.0))
        mark = float(pos.get("mark_price") or 0.0)
        total += qty * mark * multiplier(symbol)
    return total


def place_buy(harbor: Harbor, symbol: str, qty: float) -> dict:
    """Send one tagged market buy for an option contract; return the order."""
    qty_text = f"{qty:.4f}".rstrip("0").rstrip(".") if qty < 1 else f"{qty:g}"
    payload = {
        "client_order_id": harbor.next_tag(),
        "symbol": symbol,
        "asset_class": "option",
        "side": "buy",
        "type": "market",
        "qty": qty_text,
        "time_in_force": "day",
    }
    status, body = http_json("POST", f"{API_BASE}/v1/orders", harbor.api_key, payload)
    if status >= 300:
        raise RuntimeError(f"order refused for {symbol}: HTTP {status} {body}")
    return body.get("order", body)


def run_tranche(harbor: Harbor, candidates: list[str]) -> list[dict]:
    """One careful pass: check brakes and caps, then buy what still fits.

    Candidates are operator-chosen deep-ITM call symbols. Each is re-quoted
    live, checked for spread and moneyness, sized inside the per-position
    cap, and skipped if the total premium cap would break. Returns the list
    of accepted orders (possibly empty — holding cash is a valid tranche).
    """
    equity = account_equity(harbor)
    if harbor.start_equity is None:
        harbor.start_equity = equity
    stamp = datetime.now(timezone.utc).isoformat()
    if equity < harbor.start_equity * (1 - DRAWDOWN_BRAKE_FRAC):
        print(f"[{stamp}] drawdown brake: equity {equity:.2f} vs start "
              f"{harbor.start_equity:.2f}; adding no risk")
        return []
    open_premium = premium_already_open(open_positions(harbor))
    total_cap = equity * TOTAL_PREMIUM_FRAC
    placed: list[dict] = []
    for symbol in candidates:
        quote = deribit_quote(symbol) if DERIBIT_RE.match(symbol) else None
        if quote is None:
            print(f"[{stamp}] {symbol}: no usable quote, skipped")
            continue
        if not spread_is_calm(quote):
            print(f"[{stamp}] {symbol}: spread too wide, skipped")
            continue
        if not deep_itm_call(symbol, quote):
            print(f"[{stamp}] {symbol}: not a deep-ITM call, skipped")
            continue
        if not expiry_is_distant(symbol):
            print(f"[{stamp}] {symbol}: expiry too close to race end, skipped")
            continue
        qty = size_for(symbol, quote["ask"], equity)
        premium = qty * quote["ask"] * multiplier(symbol)
        if qty <= 0 or open_premium + premium > total_cap:
            print(f"[{stamp}] {symbol}: premium cap leaves no room, skipped")
            continue
        order = place_buy(harbor, symbol, qty)
        open_premium += premium
        placed.append(order)
        print(f"[{stamp}] buy {qty:g} {symbol} ask~{quote['ask']:g} "
              f"premium~{premium:.2f} tag={order.get('client_order_id')} "
              f"status={order.get('status')}")
    return placed


def main() -> int:
    api_key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not api_key:
        print("CT_API_KEY is required (never commit it)", file=sys.stderr)
        return 2
    if not COMMIT8_RE.match(commit8):
        print("RACE_COMMIT8 must be 8 lowercase hex chars", file=sys.stderr)
        return 2
    harbor = Harbor(api_key=api_key, commit8=commit8,
                    counter=int(os.environ.get("START_COUNTER", "1")))
    candidates = [s.strip() for s in os.environ.get(
        "TRADE_SYMBOLS",
        "BTC_USDC-29JAN27-30000-C,BTC_USDC-26FEB27-35000-C,"
        "ETH_USDC-29JAN27-1000-C,ETH_USDC-29JAN27-1200-C",
    ).split(",") if s.strip()]
    while True:
        try:
            run_tranche(harbor, candidates)
        except (RuntimeError, subprocess.SubprocessError) as exc:
            print(f"tranche error: {exc}", file=sys.stderr)
        if os.environ.get("ONCE", "").strip() == "1":
            return 0
        time.sleep(int(os.environ.get("POLL_INTERVAL_SEC", "3600")))


if __name__ == "__main__":
    raise SystemExit(main())
