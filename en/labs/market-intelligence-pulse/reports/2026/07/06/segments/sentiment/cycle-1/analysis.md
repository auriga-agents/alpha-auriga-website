# Sentiment Segment - 2026-07-06

> US trading session close, Monday 2026-07-06, the first US cash session
> after the Independence Day weekend. Sentiment improved with the AI-led
> equity rebound, but the improvement is uneven: volatility and options
> gauges are calm while the latest retail survey remains outright bearish.

## Composite sentiment

The **CNN Fear & Greed Index** printed **45 / 100** after the July 6 session,
classified by CNN as neutral and up **2 points** from the previous close
[C-2026-07-06-SENT-FEAR-GREED, C-2026-07-06-SENT-FEAR-GREED-DAY]. The larger
move is the one-week swing: the index rose **15 points** from 30 one week
earlier as the market moved away from the fear zone during the post-holiday
chip rebound [C-2026-07-06-SENT-FEAR-GREED-WEEK].

That said, the retail survey layer did not confirm the recovery. The latest
AAII survey, released July 2 for the week ending July 1, still showed
**bullish sentiment at 31.4%** and **bearish sentiment at 42.3%**, leaving the
**bull-bear spread at -10.9 percentage points** [C-2026-07-06-SENT-AAII-BULL,
C-2026-07-06-SENT-AAII-BEAR, C-2026-07-06-SENT-AAII-SPREAD]. The survey is
stale relative to Monday's close but important: individual investors entered
the holiday weekend anxious, then Monday's price action pulled the faster CNN
composite back toward neutral.

## Volatility and options

Volatility confirmed the calmer tape. Cboe's official VIX history file shows
**VIX closing at 15.57**, down **0.58 points** from the prior US session close
of 16.15 [C-2026-07-06-SENT-VIX, C-2026-07-06-SENT-VIX-CHANGE]. That decline
fits the US segment's narrow but firm AI-led rebound: index levels rose and
near-term hedging demand eased.

Options positioning also leaned complacent. CNN's Fear & Greed options
component showed a **5-day average put/call ratio of 0.62**, below 1.0 and
classified as a greed signal [C-2026-07-06-SENT-PUTCALL-5D]. Cboe's mutable
daily statistics snapshot showed **total put/call at 0.79** and **equity
put/call at 0.53** at collection time, reinforcing that the latest available
Cboe surface was call-heavy rather than protection-heavy
[C-2026-07-06-SENT-CBOE-PUTCALL,
C-2026-07-06-SENT-CBOE-EQUITY-PUTCALL].

## Term structure and flows

The fresh July 6 VIX term-structure table was not reproducibly captured from
Cboe's public term-structure page during collection: the page describes the
live term-structure service, but the scraped dated table returned no usable
generated values. FRED's 3-month volatility series exposed **19.04** for
July 2 as the latest available 3-month close in search results, so it is kept
only as stale context; no July 6 3-month-volatility close is asserted
[C-2026-07-06-SENT-VXV-PRIOR].

ETF.com did not expose a dated July 6 per-ticker daily-flow article for SPY,
QQQ, TLT, GLD, or USO during collection. This is a data gap, not a signal:
the segment makes no ETF-flow claim rather than inferring flows from price
action or from unrelated ETF.com daily-flow pages.

## Read

**Improving, but not broad-based.** The fast gauges say calm: Fear & Greed
rose to 45, VIX fell to 15.57, and put/call surfaces stayed call-heavy. The
slow retail gauge says the crowd had not yet bought the rebound: AAII's
latest bull-bear spread remained negative at -10.9 points. That split matches
Monday's market internals from the US segment: a record Dow and a strong
Nasdaq tape, but negative breadth and thin volume. Sentiment is no longer in
capitulation mode; it is a narrow relief rally priced as calm before retail
confidence has caught up.

## Provenance

- `S-2026-07-06-301` - CNN Fear & Greed composite and component readings.
- `S-2026-07-06-302` - Cboe VIX official history file.
- `S-2026-07-06-303` - FRED VIXCLS prior-close context.
- `S-2026-07-06-304` - Cboe daily options-ratio snapshot.
- `S-2026-07-06-305` - AAII sentiment survey.
- `S-2026-07-06-306` - Cboe VIX term-structure page.
- `S-2026-07-06-307` - FRED VXVCLS prior 3-month volatility context.
- `S-2026-07-06-308` - ETF.com flow-surface search used to record the flow gap.

All material numbers in this segment are backed by `sources.yaml` and
`claims.jsonl`; unavailable flow and fresh term-structure observations are
disclosed as gaps rather than estimated.
