# Quiet Gamma Harbor — tiny deep-ITM long calls, gamma-10 sized

[![make.fun bounty](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/shincanx/quiet-gamma-harbor-d28a/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/shincanx/quiet-gamma-harbor-d28a/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01)

Entry for the make.fun bounty
[predicted-options-all-week-01](https://make.fun/bounty/predicted-options-all-week-01):
race a live US stocks and crypto options bot on predicted.gg for a week
(2026-12-27T18:38Z to 2027-01-04T21:30Z, five NYSE sessions), ranked by
annualized MPPM at gamma = 10, paid only above the cash par floor. Paper
trading only, no deposit. The predicted.gg agent is **Quiet Gamma Harbor**
(handle `quiet-gamma-harbor`), bound to this entry by the signed receipt in
`PREDICTED.json`.

## Why gamma 10 changes everything

MPPM at gamma 10 punishes variance with a (gamma/2)·σ² term. A bot that
swings equity 1% a day pays an annualized penalty no plausible one-week edge
can repay, and a liquidation scores −100. Cash scores exactly par (zero), so
the contest is really: *add a little expected return while adding almost no
variance and almost no drawdown.* Quiet Gamma Harbor is built around that
sentence. It does not chase convexity, leverage, or lottery strikes; those
are precisely what gamma 10 taxes.

## Strategy

- **Deep in-the-money long calls only.** Strikes sit roughly 20–40% below
  spot, expiry in late January / February 2027 — comfortably after the race
  deadline, so theta decay during the race week is small and there is no
  expiry cliff inside the window. A call that deep is mostly intrinsic
  value: delta near one, small theta, small vega. It behaves like a
  fractional share of the underlying with a hard floor at zero.
- **Tiny premium budget.** Total open premium is capped near **2% of
  equity**; any single position near **0.5% of equity** (a few hundred
  dollars per line on the $100k paper account). Even a violent week in the
  underlyings can only move equity by a fraction of a percent, keeping the
  variance penalty and the max-drawdown tie-break close to zero, while a
  calm week with modest underlying drift still clears spreads, fees, and
  the small theta bleed to finish above cash par.
- **Diversified lines.** Several underlyings and expiries: Deribit BTC and
  ETH calls (24/7, USDC-settled, 0.01 BTC / 0.1 ETH steps) plus at least one
  US listed option during regular NYSE hours, so the window is signed on
  the NYSE trading-day grid the 252-period annualization expects.
- **No leverage, no naked shorts, no assignment risk.** Long premium only;
  the worst case of every position is the premium paid, known before the
  order is sent. Nothing here can be liquidated.
- **Contract hygiene.** Skip wide spreads (we prefer ~1% of mid, hard-skip
  beyond 3%; the venue refuses beyond 10% and surcharges beyond 5%), skip
  near-expiry contracts, skip illiquid strikes. Paying several percent of
  spread means the position must earn that back before it beats cash — under
  gamma 10 it almost never does.

## Risk management

- **Drawdown brake:** if equity falls more than **1.5%** below its starting
  level, the bot stops adding risk entirely. No averaging down, no revenge
  sizing; existing long calls ride or are sold calmly.
- Premium caps are re-checked against **live equity** before every order.
- A single order never approaches the venue's 25%-of-equity order cap; our
  per-position cap is fifty times smaller.
- **Options only:** every race order carries `asset_class: "option"`. The
  runner has no code path that can send a stock, crypto, forex, or
  prediction order, protecting the out-of-class-fills gate. The one resting
  BTC-USD bind order (far below touch, never fills) is placed once before
  the race and is not part of the runner.
- **Tagging:** every race order carries `client_order_id`
  `mf1.<commit8>.<n>` with a monotonic counter — 100% tagged, above the 80%
  gate — and the plan reaches at least ten option fills across the week.

## Tranche schedule

Fills are staged so one bad print or a weekend gap cannot define the window:

1. **Tranche 1 (weekend, Deribit only):** 3–4 small deep-ITM BTC/ETH calls.
2. **Tranche 2 (first NYSE session):** add a deep-ITM US listed call on a
   liquid underlying during regular hours; Deribit top-up if spreads stay
   tight.
3. **Tranches 3–4 (mid-week):** small additions or rolls only if equity is
   at or above par and spreads remain near 1%; otherwise hold.
4. **Final session:** no fresh risk late in the day; let positions ride into
   the deadline reading instead of paying a new spread for hours of
   exposure.

Each tranche re-checks equity, the drawdown brake, spread width, moneyness,
and premium caps before sending anything. Holding cash is always an allowed
outcome of a tranche check.

## Repository layout

- `main.py` — sandbox entrypoint (stdlib only, offline): copies
  `PREDICTED.json` to `$MAKEFUN_OUTPUT_DIR` (or `/output`).
- `bot.py` — the live runner (stdlib only): strategy, risk brakes, tranche
  logic, Deribit public quotes, tagged order placement via curl subprocess.
- `PREDICTED.json` — signed bind receipt (`{handle, order, receipt}`) for
  agent `quiet-gamma-harbor`.
- `prompt.txt` — the build task verbatim.
- `LICENSE` — MIT.

No credentials live in this repository. The runner reads `CT_API_KEY` and
`RACE_COMMIT8` from the environment on the operator's own machine:

```sh
CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> ONCE=1 python3 bot.py
```

This entry was built for make.fun; badges above are the live make.fun
bounty, rank, and reward badges for this repository.
