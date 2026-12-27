# Sentiment Segment — 2026-07-02

> US trading session close, Thursday 2026-07-02. July 3 was the Independence
> Day holiday, so this is the last session before the long weekend.

## Composite sentiment

The **CNN Fear & Greed Index** closed at **32 / 100** ("Fear") on
2026-07-02, up a marginal **1 point** from 31 the prior session but still
firmly in fearful territory [C-2026-07-02-SENT-FEAR-GREED,
C-2026-07-02-SENT-FEAR-GREED-CHANGE]. Retail anxiety, as captured by the
**AAII Sentiment Survey** released the morning of July 2 (covering the week
through July 1), corroborates the Fear reading: **bullish sentiment fell to
31.4%** (-13.6 pp wk/wk) while **bearish sentiment rose to 42.3%** (+6.2 pp
wk/wk), widening the **bull-bear spread to -10.9 percentage points** — a
19.7-point deterioration on the week [C-2026-07-02-SENT-AAII-BULL,
C-2026-07-02-SENT-AAII-BEAR, C-2026-07-02-SENT-AAII-SPREAD].

## Volatility and positioning proxies

Institutional positioning told a different story. **CBOE VIX** settled at
**16.15**, down **0.44 points (-2.65%)** on the day into the holiday weekend
— a calm vol read anchored to Cboe's VIX close; FRED's VIXCLS series is used
only as the prior-close reference behind the day-over-day change because its
public daily series had not yet posted the July 2 observation at collection
time [C-2026-07-02-SENT-VIX,
C-2026-07-02-SENT-VIX-CHANGE]. The **CBOE equity put/call ratio** dropped to
**0.53** from 0.69 the prior session, indicating reduced hedging demand and
complacent options positioning heading into the long weekend
[C-2026-07-02-SENT-PUTCALL].

## Fund flows

ETF fund-flow data published by ETF.com on July 2 (covering the July 1
session) shows risk-off rotation at the product level: **QQQ** bled
approximately **$4,345 million** in daily net outflows — the largest
single-ticker redemption in the daily report and consistent with the
semiconductor-led tech unwind — while **SPY** shed approximately
**$2,129 million** [C-2026-07-02-SENT-FLOWS-QQQ,
C-2026-07-02-SENT-FLOWS-SPY]. Duration caught a bid: **TLT** took in
approximately **$415 million** in net inflows, a flight-to-safety signal
alongside the equity-fund redemptions [C-2026-07-02-SENT-FLOWS-TLT].
Per-ticker weekly flows for GLD and USO ending exactly on July 2 were not
published by any single aggregator in time for this report and are omitted
rather than estimated.

## Read

**Bifurcated.** Retail-facing sentiment gauges (Fear & Greed 32, AAII bearish
42.3%, bull-bear spread -10.9 pp) signal elevated individual-investor
anxiety, yet institutional positioning metrics — VIX falling to 16.15, the
put/call ratio dropping to a complacent 0.53, and the Dow notching a record
close the same session — project calm. The divergence between fearful retail
surveys and complacent volatility/positioning into a long holiday weekend is
a classic late-cycle sentiment tension: the crowd is de-risking while
derivatives markets are pricing the soft-jobs-data calm as more durable than
the sector-specific chip unwind. The QQQ outflow leadership (-$4.3 B)
confirms the anxiety is concentrated where the drawdown is, not broad-based.

## Provenance

- `S-2026-07-02-1` — CNN Fear & Greed composite reading.
- `S-2026-07-02-2` — CBOE VIX spot settlement.
- `S-2026-07-02-3` — FRED VIXCLS prior-close reference.
- `S-2026-07-02-4` — YCharts CBOE equity put/call ratio daily.
- `S-2026-07-02-5` — AAII Sentiment Survey (week ending 2026-07-01).
- `S-2026-07-02-6` — ETF.com daily ETF flows (published 2026-07-02).

All readings are traceable through `sources.yaml` and `claims.jsonl`.
Confidence is marked `high` where the primary publisher directly backs the
observation (VIX close, AAII), and `medium` where a single reliable aggregator
backs the figure (Fear & Greed, put/call, ETF flows).
