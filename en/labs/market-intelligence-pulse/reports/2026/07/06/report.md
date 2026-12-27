# Market Intelligence Pulse — 2026-07-06

Full report for Monday 2026-07-06, the first US cash session after the Independence Day weekend. Assembled from the five accepted segment analyses — US, Europe, Asia, Macro, Sentiment — merged on this repository's main branch; every numeric claim below is traceable through `claims.jsonl` and `sources.yaml` in this directory, and the per-segment ledgers remain under `segments/`.

## Executive summary

Monday's tape repaired the prior week's semiconductor shock, but it did not broaden enough to erase the warning. US chip and AI names led the rebound: the S&P 500 rose 0.72% to 7,537.43, the Nasdaq Composite gained 1.12% to 26,121.16, the Nasdaq-100 rose 1.26% to 29,697.87, and the PHLX semiconductor index bounced 2.2% after two losing sessions [C-2026-07-06-US-SPX-CLOSE, C-2026-07-06-US-COMP-CLOSE, C-2026-07-06-US-NDX-CLOSE, C-2026-07-06-US-SOX-DAY]. The Dow added only 0.29%, but that was enough for a second straight record close and its first above 53,000 [C-2026-07-06-US-DJI-CLOSE].

Under the index gains, the risk signal was selective. Decliners outnumbered advancers inside the S&P 500 by 1.3-to-1, and US exchange volume was light at 16.8 billion shares versus a 23.4 billion 20-day average [C-2026-07-06-US-BREADTH-SPX, C-2026-07-06-US-VOLUME]. Europe showed the same late-cycle shape: the STOXX 600 touched an all-time intraday high but closed down 0.35%, while Germany's DAX set a record close on stronger industrial orders [C-2026-07-06-EU-STOXX600, C-2026-07-06-EU-DAX, C-2026-07-06-EU-DE-ORDERS-MAY]. Asia was mixed rather than uniformly risk-on, with Hong Kong up 1.1%, mainland growth boards lower, and Korea still soft around SK Hynix and AI-chip positioning [C-2026-07-06-ASIA-HANGSENG, C-2026-07-06-ASIA-CHINEXT, C-2026-07-06-ASIA-KOSPI, C-2026-07-06-ASIA-SKHYNIX-ADR].

Macro was quieter and more constructive at the margin. Crude kept bleeding war premium as OPEC+ added barrels and Gulf exports recovered, with Brent settling at $71.99 and WTI at $68.55, both down 0.2% [C-2026-07-06-MACRO-BRENT, C-2026-07-06-MACRO-WTI, C-2026-07-06-MACRO-OPEC-SUPPLY]. Treasuries barely moved — the 2-year and 10-year par yields each fell 1 bp to 4.13% and 4.48% — while the dollar index was essentially flat around 100.85-100.86 [C-2026-07-06-MACRO-UST2Y, C-2026-07-06-MACRO-UST10Y, C-2026-07-06-MACRO-DXY-YAHOO, C-2026-07-06-MACRO-DXY-REUTERS]. Sentiment improved: Fear & Greed rose to 44.0286, VIX fell to 15.57, and options ratios stayed call-heavy, even as the latest AAII survey still showed a -10.9 point bull-bear spread [C-2026-07-06-SENT-FEAR-GREED, C-2026-07-06-SENT-VIX, C-2026-07-06-SENT-CBOE-EQUITY-PUTCALL, C-2026-07-06-SENT-AAII-SPREAD].

## United States

The US session was a post-holiday AI relief rally with narrow internals. The S&P 500 climbed 0.72% to 7,537.43, the Nasdaq Composite gained 1.12% to 26,121.16, the Nasdaq-100 rose 1.26% to 29,697.87, and the Russell 2000 added 0.45% to 3,009.54 [C-2026-07-06-US-SPX-CLOSE, C-2026-07-06-US-COMP-CLOSE, C-2026-07-06-US-NDX-CLOSE, C-2026-07-06-US-RUT-CLOSE]. The Dow rose 155.84 points, or 0.29%, to 53,055.91, its first close above 53,000 and a second straight record close [C-2026-07-06-US-DJI-CLOSE].

Semiconductors did the lifting. The PHLX semiconductor index gained 2.2%, the S&P 500 information technology sector rose 1.3%, Broadcom jumped 3.7% on an Apple custom-chip extension through 2031, AMD advanced roughly 6.5% after a Goldman Sachs target increase, and Western Digital rose about 7% as memory and storage names rebounded [C-2026-07-06-US-SOX-DAY, C-2026-07-06-US-IT-SECTOR, C-2026-07-06-US-AVGO, C-2026-07-06-US-AMD, C-2026-07-06-US-WDC]. Tesla rose nearly 7%, while Microsoft fell almost 1% after announcing about 4,800 job cuts centered on Xbox [C-2026-07-06-US-TSLA, C-2026-07-06-US-MSFT].

The data backdrop kept policy risk contained. The ISM services PMI eased to 54.0 from 54.5, but the services employment index rose to 51.2 from 47.9, its first expansion after three months of contraction [C-2026-07-06-US-ISM-SERVICES-PMI, C-2026-07-06-US-ISM-SERVICES-EMP]. FedWatch priced only a 25% chance of a 25 bp July 29 hike, with June FOMC minutes and Chair Warsh testimony ahead [C-2026-07-06-US-FED-JULY-HIKE-ODDS]. The warning is breadth: decliners beat advancers by 1.3-to-1 inside the S&P 500, and volume was light at 16.8 billion shares [C-2026-07-06-US-BREADTH-SPX, C-2026-07-06-US-VOLUME].

## Europe

Europe paused at the highs rather than breaking down. The STOXX 600 slipped 0.35% to 650.5 after touching an all-time intraday peak of 654.44, while the DAX rose 0.15% to a record 25,817.89, its fifth straight gain [C-2026-07-06-EU-STOXX600, C-2026-07-06-EU-DAX]. Germany had hard-data support: industrial orders rose 1.9% month-on-month in May, above the 1.5% Reuters poll, while euro-zone retail sales rose 1.6% year-over-year [C-2026-07-06-EU-DE-ORDERS-MAY, C-2026-07-06-EU-RETAIL-MAY].

The UK and France softened with the region. The FTSE 100 fell 0.26% to 10,651.77, and the CAC 40 lost 0.33% to 8,479.87 [C-2026-07-06-EU-FTSE, C-2026-07-06-EU-CAC]. Single-name and sector news still showed risk appetite: easyJet jumped 9.28% after agreeing in principle to a sweetened Castlelake take-private offer, and European aerospace and defence stocks rose 1.33% [C-2026-07-06-EU-EASYJET, C-2026-07-06-EU-DEFENCE].

Rates are the counterweight. The German 10-year Bund yield closed at 2.9452%, up 1.29 bp and a fourth consecutive daily rise [C-2026-07-06-EU-BUND10Y]. ECB settings from 17 June remained in force, with the deposit facility at 2.25%, while June HICP slowed to 2.8% headline and 2.4% core [C-2026-07-06-EU-ECB-RATES, C-2026-07-06-EU-HICP-JUN]. EUR/USD eased 0.05% to $1.1430, consolidating after the payrolls-driven prior-week move [C-2026-07-06-EU-EURUSD].

## Asia

Asia did not deliver a single regional risk signal. Hong Kong led: the Hang Seng rose 266 points, or 1.1%, to 23,616, the Hang Seng Tech Index gained 0.9% to 4,541, and the Hang Seng China Enterprises Index rose 1.5% to 7,812 [C-2026-07-06-ASIA-HANGSENG, C-2026-07-06-ASIA-HSTECH, C-2026-07-06-ASIA-HSCEI]. Mainland China was weaker underneath: Shanghai slipped 0.06% to 4,041, Shenzhen fell 1.16% to 15,416, and ChiNext dropped 1.77% to 3,948 [C-2026-07-06-ASIA-SHANGHAI, C-2026-07-06-ASIA-SHENZHEN, C-2026-07-06-ASIA-CHINEXT].

Japan broadened under a flat headline index. The Nikkei 225 lost just six points to 69,737, while TOPIX rose 0.5% to 4,084 for a sixth straight gain [C-2026-07-06-ASIA-NIKKEI, C-2026-07-06-ASIA-TOPIX]. Korea remained the weak link: the KOSPI fell 0.46% to 8,051, with SK Hynix under pressure before a planned roughly $29 billion Nasdaq ADR listing [C-2026-07-06-ASIA-KOSPI, C-2026-07-06-ASIA-SKHYNIX-ADR]. USD/JPY near 161.54 and USD/CNY at 6.796 were background inputs rather than the main equity driver [C-2026-07-06-ASIA-USDJPY, C-2026-07-06-ASIA-USDCNY].

## Macro: rates, FX, commodities, crypto

The macro tape was defined by supply normalization in energy and little movement in rates. Brent settled at $71.99, down 0.2%, and WTI finished at $68.55, down 0.2%, as OPEC+ agreed to lift August output targets by 188,000 barrels per day and Saudi Arabia cut its August Arab Light official selling price to Asia [C-2026-07-06-MACRO-BRENT, C-2026-07-06-MACRO-WTI, C-2026-07-06-MACRO-OPEC-SUPPLY]. Reuters described crude as back around pre-Iran-war levels after Brent had traded above $126 in late April, making the move a large unwind of spring war premium [C-2026-07-06-MACRO-OIL-WAR-PREMIUM]. Natural gas diverged, with front-month gas at $3.245/mmBtu, up about 1.5% from July 2 [C-2026-07-06-MACRO-NATGAS].

Precious metals kept some labor-data bid. US gold futures settled 1.0% higher at $4,167.50, and silver futures rose about 2.1% to $61.92 [C-2026-07-06-MACRO-GOLD, C-2026-07-06-MACRO-SILVER]. Copper rose about 1.0% to $6.178/lb [C-2026-07-06-MACRO-COPPER]. Treasuries were calm: the 2-year par yield fell 1 bp to 4.13%, the 10-year fell 1 bp to 4.48%, and the 2s10s par-curve spread stayed near 35 bp [C-2026-07-06-MACRO-UST2Y, C-2026-07-06-MACRO-UST10Y, C-2026-07-06-MACRO-UST-SPREAD].

The dollar was steady: Reuters quoted DXY at 100.86 and Yahoo's daily row put it at 100.85 [C-2026-07-06-MACRO-DXY-REUTERS, C-2026-07-06-MACRO-DXY-YAHOO]. The yen near 162.07 per dollar kept intervention risk alive, while investors looked to Wednesday's Fed minutes after June payrolls rose only 57,000 [C-2026-07-06-MACRO-USDJPY, C-2026-07-06-MACRO-FED-MINUTES]. Bitcoin stabilized around $63,995, but Strategy's sale of 3,588 bitcoin in the prior week remained a crypto-specific supply headline [C-2026-07-06-MACRO-BTC, C-2026-07-06-MACRO-STRATEGY-BTC].

## Sentiment and positioning

Fast sentiment improved. CNN Fear & Greed printed 44.0286, up 1.0286 points on the day and 13.5714 points on the week, improving within fear [C-2026-07-06-SENT-FEAR-GREED, C-2026-07-06-SENT-FEAR-GREED-DAY, C-2026-07-06-SENT-FEAR-GREED-WEEK]. VIX closed at 15.57, down 0.58 points from the prior US session, and Cboe's equity put/call snapshot was 0.53, consistent with call-heavy positioning [C-2026-07-06-SENT-VIX, C-2026-07-06-SENT-VIX-CHANGE, C-2026-07-06-SENT-CBOE-EQUITY-PUTCALL].

The slower retail survey did not yet confirm the rebound. AAII bullish sentiment was 31.4%, bearish sentiment was 42.3%, and the bull-bear spread stood at -10.9 percentage points for the survey week ending July 1 [C-2026-07-06-SENT-AAII-BULL, C-2026-07-06-SENT-AAII-BEAR, C-2026-07-06-SENT-AAII-SPREAD]. The fresh term-structure gap matters too: no July 6 3-month-volatility close was asserted; the latest available FRED VXVCLS context was July 2 at 19.04 [C-2026-07-06-SENT-VXV-PRIOR].

## Key metrics

| Instrument | Level | Daily | Basis |
| --- | ---: | ---: | --- |
| Dow Jones Industrial Average | 53,055.91 | +0.29% | record close [C-2026-07-06-US-DJI-CLOSE] |
| S&P 500 | 7,537.43 | +0.72% | close [C-2026-07-06-US-SPX-CLOSE] |
| Nasdaq Composite | 26,121.16 | +1.12% | close [C-2026-07-06-US-COMP-CLOSE] |
| Nasdaq-100 | 29,697.87 | +1.26% | close [C-2026-07-06-US-NDX-CLOSE] |
| Russell 2000 | 3,009.54 | +0.45% | close [C-2026-07-06-US-RUT-CLOSE] |
| PHLX Semiconductor Index | — | +2.2% | rebound after two losses [C-2026-07-06-US-SOX-DAY] |
| STOXX 600 | 650.5 | -0.35% | close after intraday record [C-2026-07-06-EU-STOXX600] |
| DAX 40 | 25,817.89 | +0.15% | record close [C-2026-07-06-EU-DAX] |
| Hang Seng | 23,616 | +1.1% | close [C-2026-07-06-ASIA-HANGSENG] |
| KOSPI | 8,051 | -0.46% | close [C-2026-07-06-ASIA-KOSPI] |
| UST 2-year (par) | 4.13% | -1 bp | official curve [C-2026-07-06-MACRO-UST2Y] |
| UST 10-year (par) | 4.48% | -1 bp | official curve [C-2026-07-06-MACRO-UST10Y] |
| Dollar index (DXY) | 100.85 | flat | Yahoo daily row [C-2026-07-06-MACRO-DXY-YAHOO] |
| Brent crude | $71.99 | -0.2% | settlement [C-2026-07-06-MACRO-BRENT] |
| WTI crude | $68.55 | -0.2% | settlement [C-2026-07-06-MACRO-WTI] |
| Gold futures | $4,167.50 | +1.0% | US futures settlement [C-2026-07-06-MACRO-GOLD] |
| Bitcoin | $63,995.02 | +0.7% vs July 5 | Yahoo daily row [C-2026-07-06-MACRO-BTC] |
| VIX | 15.57 | -0.58 pts | Cboe close [C-2026-07-06-SENT-VIX] |
| CNN Fear & Greed | 44.0286 | +1.0286 pts | fear [C-2026-07-06-SENT-FEAR-GREED] |

## Data gaps and vendor discrepancies

Aggregated from the segment disclosures; discrepancies are disclosed, never averaged.

- **US single-name chip movers differ by vendor and capture time.** AMD, Western Digital, Qualcomm and related names have wire/aggregator percentage differences; the report uses the segment's end-of-day figures and keeps medium confidence where appropriate [C-2026-07-06-US-AMD, C-2026-07-06-US-WDC].
- **DXY and FX are snapshot-based.** DXY is reported as 100.88 in a US segment late-session snapshot, 100.86 in Reuters, and 100.85 in Yahoo's daily row; the report treats them as the same flat-dollar signal, not as a settlement conflict [C-2026-07-06-US-DXY-SNAPSHOT, C-2026-07-06-MACRO-DXY-REUTERS, C-2026-07-06-MACRO-DXY-YAHOO].
- **FTSE vendor variance is disclosed.** TradingEconomics' dated summary/cross-index value is 10,651.77 (-0.26%), while a same-page news item printed 10,649 (-0.28%); the dated summary is used [C-2026-07-06-EU-FTSE].
- **Asia closes are rounded.** RTHK's final close wrap gives rounded index levels; no official exchange CSVs were collected for this cycle [C-2026-07-06-ASIA-HANGSENG, C-2026-07-06-ASIA-NIKKEI].
- **Commodity basis differs by source.** Reuters settlements anchor Brent, WTI and gold, while silver, copper, natural gas, DXY and BTC use Yahoo Finance chart rows where no primary settlement source was captured [C-2026-07-06-MACRO-GOLD, C-2026-07-06-MACRO-SILVER, C-2026-07-06-MACRO-COPPER, C-2026-07-06-MACRO-NATGAS].
- **Sentiment flow gaps remain gaps.** ETF.com did not expose a dated July 6 per-ticker daily-flow article during collection, and no fresh July 6 VXV close is asserted [C-2026-07-06-SENT-VXV-PRIOR].
