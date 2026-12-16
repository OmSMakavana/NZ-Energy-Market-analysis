# Weekly electricity price report

**Week:** 08 Dec – 14 Dec 2026 (latest day the Electricity Authority has published)  
**Updated:** 16 Dec 2026 by the scheduled weekly job  
**New days loaded this run:** 348 (about 33,408 price rows)

Final wholesale prices at Benmore (`BEN2201`) and Otahuhu (`OTA2201`), $/MWh.

| | Benmore | Otahuhu |
|-|-:|-:|
| Average this week | 6.05 | 10.58 |
| Average previous week | 8.14 | 15.63 |
| Average same week of 2025 | 16.16 | 54.20 |
| Average 2026 to date | 49.58 | 66.37 |
| Highest this week | 172.12 | 219.78 |
| Lowest this week | 0.01 | 0.01 |
| Spike periods this week (≥ $500) | 0 | 0 |

Auckland premium this week (Otahuhu minus Benmore): **+4.53 $/MWh**.

![Daily average price, last 8 weeks](weekly_prices.png)

## Data quality checks

| Check | Result | Detail |
|-|-|-|
| No missing days | Pass | 348 days from 2026-01-01 to 2026-12-14 |
| Both nodes on every day | Pass | ok |
| Right number of periods per day (46/48/50) | Pass | ok |
| No duplicate periods | Pass | 0 duplicates |
| Prices between $0 and $20,000/MWh | Pass | ok |
| Data no more than 14 days old | Pass | latest day 2026-12-14 (2 days ago) |

If a check fails, the weekly job stops before saving anything, so this report only ever shows checked data.
Update history: [`update_log.csv`](update_log.csv).
