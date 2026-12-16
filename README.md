# NZ Energy Market Analysis

![tests](https://github.com/OmSMakavana/NZ-Energy-Market-analysis/actions/workflows/tests.yml/badge.svg)
![weekly update](https://github.com/OmSMakavana/NZ-Energy-Market-analysis/actions/workflows/weekly-update.yml/badge.svg)

An analysis of New Zealand wholesale electricity prices across 2025: when prices spike, what the generation mix looks like when they do, and what the price swings are worth to a battery owner or a business that can shift its electricity use. It covers every half-hour trading period of 2025 at two grid nodes:

* `BEN2201`, **Benmore**: South Island hydro generation hub
* `OTA2201`, **Otahuhu**: Auckland's main demand centre

The two nodes compare a generation-rich region with a demand-heavy one. A scheduled job keeps 2026 prices up to date every week, checks their quality and refreshes a [weekly report](reports/weekly_report.md).

**Tools:** Python (pandas, scikit-learn, matplotlib), SQL (SQLite), Power BI, Excel, pytest, GitHub Actions.
**Data:** [Electricity Authority, Electricity Market Information (EMI)](https://www.emi.ea.govt.nz/Wholesale/Datasets): final energy prices and metered generation by power station.

![Power BI overview page](docs/screenshots/powerbi-overview.png)

---

## Key findings

| | Benmore | Otahuhu |
|-|-:|-:|
| Average price ($/MWh) | 145.24 | 152.96 |
| Highest price ($/MWh) | 1,841.25 | 2,430.84 |
| Spike events (≥ $500/MWh) | 4 | 17 |
| Battery margin, fixed daily schedule ($/yr) | 4,758 | 28,322 |
| Saving from shifting 1 MWh/day off-peak ($/yr) | 11,130 | 24,096 |

A spike event is a run of consecutive trading periods at or above $500/MWh at one node, so one event can cover several spike periods. This is why the 21 events on the dashboard's overview card are fewer than the spike periods counted in the month table.

1. **Auckland pays more and spikes harder.** Otahuhu averaged $7.72/MWh more than Benmore and had 17 of the 21 spike events. Benmore was the dearer node only in March and April.
2. **High prices line up with gas and coal.** Month by month, the average price tracks the share of power from gas, coal and diesel almost exactly (correlation 0.97) and moves against the hydro share (−0.88). February to April, the most expensive months, were also the months most reliant on thermal generation.
3. **Spikes happen when the wind drops.** Compared with ordinary periods at the same hour of day, spike periods had **224 MW less wind** and **202 MW more gas, coal and diesel**, on a busier grid (+273 MW total generation).
4. **Two kinds of spike.** Every spike that hit both nodes started at 07:30 on a winter or spring morning (21, 24 and 25 July, 6 October). These were national. Late February brought a run of Auckland-only afternoon spikes instead: on 24 February Otahuhu reached $2,372/MWh while Benmore sat at $250. A gap that large points to a limit on moving power north into Auckland, not a national shortage.
5. **The price swings have real value at Otahuhu.** A 1 MW / 2 MWh battery charging overnight and selling at the evening peak would have earned about $28,300 in 2025 (35% of the best possible with perfect foresight). At Benmore the same schedule earned only $4,800 and lost money in five months, because the daily price shape there is flatter.
6. **Simple forecasts beat the original model.** Tested on November–December after training on January–October, "the same price as this time yesterday" has half the error of the hour/month regression ($24 vs $50/MWh). See [Forecast check](#forecast-check).

All figures are 2025 wholesale prices. Correlations show association, not proof of cause. Battery and load-shift figures are wholesale energy margins only: no network charges, battery cost or degradation.

---

## Power BI dashboard

The dashboard is a Power BI Project in [`powerbi/`](powerbi/), stored as text files (TMDL model and PBIR report) so changes show up in git. It reads the CSVs produced by the pipeline.

**To open it:**
1. Run the pipeline (below).
2. Open `powerbi/NZ-Energy-Market.pbip` in Power BI Desktop.
3. Set the `DataFolder` parameter to your clone's `data\` folder (Home → Transform data → Edit parameters).
4. Refresh.

**Model:** a star schema around two fact tables (half-hourly prices, half-hourly generation), with Date and Node dimensions and smaller tables for spike events, battery results, load shifting and the forecast check. Measures are written in DAX: average, median and highest price, Auckland premium, spike periods, fuel shares and battery margins.

| Page | Layout | What it shows |
|-|-|-|
| Overview | Headline cards over charts | Average prices, monthly and hour-of-day profiles, month-by-month table, Auckland premium |
| Price drivers & spikes | Findings sidebar beside charts | Generation by fuel, thermal share, spike conditions vs the same hour normally, every spike event |
| Battery & load shifting | One large chart over a results strip | Monthly battery margin by node, annual value, load-shift saving |
| Forecast check | Chart beside an explanation | Original model vs honest evaluation vs simple baselines |

![Price drivers and spikes page](docs/screenshots/powerbi-drivers.png)

![Battery and load shifting page](docs/screenshots/powerbi-battery.png)

![Forecast check page](docs/screenshots/powerbi-forecast.png)

---

## Weekly automation

A scheduled GitHub Action ([`weekly-update.yml`](.github/workflows/weekly-update.yml)) runs every Tuesday morning NZ time, and can be started by hand from the Actions tab. It runs `python -m src.weekly`:

1. **Fetch:** downloads final prices for every day since the last update (from 1 January 2026 on the first run). Whole past months come from one monthly file. Days not yet published are left for next week.
2. **Check:** before anything is saved, the data must pass every quality check:
   * no missing days, and both nodes present on every day
   * the right number of trading periods each day (46, 48 or 50 around daylight saving)
   * no duplicate periods
   * prices between $0 and $20,000/MWh
   * newest day no more than 14 days old
3. **Load:** saves the checked two-node history to `data/live/prices_ben_ota_live.csv` and rebuilds the SQLite database `data/energy_market_live.db`.
4. **Report:** queries the database and rewrites [`reports/weekly_report.md`](reports/weekly_report.md). The report compares the latest week with the week before, the same week of 2025 and the year to date, and includes a chart of the last 8 weeks and the check results. Each run also adds a line to `reports/update_log.csv`.
5. **Commit:** commits the refreshed data and report back to the repository.

**When something goes wrong,** the job fails and nothing is saved, so the report only ever shows checked data. GitHub emails a notification. This covers a failed check, the data site staying unreachable after five tries with growing waits (an outage is never mistaken for "not published yet") and a failing test. Tests run before every update.

---

## How it works

```mermaid
flowchart TD
    A[Electricity Authority EMI<br/>prices + generation CSVs] -->|python -m src.download| B[data/raw/<br/>not committed]
    B -->|python -m src.pipeline| C[Clean + timestamp<br/>src/prepare.py]
    C --> D[data/processed/<br/>prices + generation by fuel]
    C --> E[Analysis<br/>spikes, drivers, battery, forecast check]
    E --> F[data/outputs/<br/>18 result tables]
    C --> G[(SQLite<br/>energy_market.db)]
    D --> H[Power BI dashboard]
    F --> H
```

| Module | Purpose |
|-|-|
| `src/download.py` | Fetches the monthly price and generation files. Fills days missing from an incomplete month with daily files. |
| `src/prepare.py` | Keeps the two nodes, turns trading periods into real NZ times, merges fuel codes, checks completeness. |
| `src/analysis.py` | Price summaries, daily and seasonal profiles, Auckland–Benmore gap, spike events. |
| `src/drivers.py` | Joins prices to the national generation mix; compares spikes with the same hour normally. |
| `src/battery.py` | Battery arbitrage (fixed schedule and perfect-foresight upper limit) and load-shift savings. |
| `src/model.py` | Re-checks the original forecast with a chronological split and simple baselines. |
| `src/database.py` | Builds the SQLite database and holds the SQL queries. |
| `src/pipeline.py` | Runs everything and writes the outputs. |
| `src/weekly.py` | Weekly update: fetch new prices, quality checks, database load, report. |

### Run it

Requires Python 3.12+. On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1` instead.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python -m src.download    # about 130 MB from the Electricity Authority; skips files already downloaded
python -m src.pipeline    # about 20 seconds
python -m src.weekly      # optional: fetch 2026 prices, check them and refresh the weekly report
python -m pytest          # 55 tests, no download needed
```

---

## Data handling

* **Every period of 2025.** The December monthly file on the EMI site stops at 30 December, so 31 December comes from the daily file. Result: 365 days, 17,520 periods per node, no gaps.
* **Correct times on daylight-saving days.** Trading periods are numbered from midnight. On 6 April (clocks back) there are 50; on 28 September (clocks forward) there are 46. Each period's real start time is worked out from elapsed time since midnight, so every period keeps its price and its correct hour. The first version dropped periods 49–50 instead, which also shifted every hour after 2 am on those days.
* **Generation units.** The generation files give kWh per trading period for each power station; average MW is kWh ÷ 1000 × 2. Fuel codes are written inconsistently (`Hydro`/`HYD`, `Geo`/`GEO`, `Solar`/`SOL`), so they are merged, and an unknown code stops the pipeline rather than being dropped silently.
* **Fuel shares are energy-weighted:** a fuel's output divided by total output over the month.

These changes moved the averages slightly from the first version (145.64 / 153.38 on 364 days). Maximum and minimum prices are unchanged.

---

## SQL

`src/database.py` builds `data/energy_market.db` (tables `prices`, `generation`, `spike_events`, with keys and range checks) and holds the queries:

* average, maximum and minimum price by node
* top 10 highest-priced trading periods
* average Auckland–Benmore gap by month, and how often Auckland paid more
* monthly price against the share of gas and coal generation

A test checks that the SQL results match the pandas results.

---

## Spike analysis

A spike is a trading period at or above **$500/MWh**. Consecutive spike periods at a node are grouped into one event.

| Threshold | Benmore periods | Otahuhu periods |
|-|-:|-:|
| $300 | 2,237 | 2,364 |
| $500 | 6 | 37 |
| $1,000 | 1 | 7 |

Prices above $300 were common in the dry autumn months, so $500 is used to isolate genuine spikes.

**Largest events**

| Start (NZ time) | Node | Length | Peak $/MWh | Other node at the peak |
|-|-|-|-:|-:|
| 21 Jul 2025 07:30 | Otahuhu | 1 h | 2,430.84 | 1,841.25 |
| 24 Feb 2025 11:00 | Otahuhu | 3.5 h | 2,371.62 | 250.00 |
| 6 Oct 2025 07:30 | Otahuhu | 1 h | 1,192.53 | 974.54 |
| 25 Jul 2025 07:30 | Otahuhu | 0.5 h | 1,031.22 | 858.20 |
| 11 Jul 2025 13:00 | Otahuhu | 0.5 h | 1,001.00 | 25.30 |

The full list of 21 events, with wind and thermal output at each peak, is in `data/outputs/spike_events.csv` and `event_conditions.csv`.

---

## Battery and load shifting

**Battery:** 1 MW / 2 MWh, 85% round-trip efficiency, one full cycle a day.

* *Fixed schedule:* charge 02:00–04:00, sell 17:00–19:00, every day. This needs no forecasting, so it runs even on days when it loses money.
* *Upper limit:* the best possible charge and sell times each day with every price known in advance, solved exactly by dynamic programming. Nobody can achieve it; it shows how much a better schedule could add.

| Node | Fixed schedule | Upper limit | Share captured |
|-|-:|-:|-:|
| Benmore | $4,758 | $59,462 | 8% |
| Otahuhu | $28,322 | $80,283 | 35% |

**Load shifting:** a business on spot prices moving 1 MWh of daily use from 17:00–19:00 to 02:00–04:00 would have saved $24,096 at Otahuhu (the move paid off on 317 days) and $11,130 at Benmore (272 days).

---

## Forecast check

The first version fitted a linear regression on hour, month and node, and scored it on a random 20% of trading periods: MAE about $76/MWh. With a time series, a random split lets the model train on periods either side of each test period, so the score is optimistic. Here the same model is scored on November–December after training on January–October, next to two simple rules:

| Approach | Tested on | Average error ($/MWh) |
|-|-|-:|
| Same time yesterday | Nov–Dec | **24.28** |
| Same time, average of last 7 days | Nov–Dec | 29.74 |
| Regression on hour, month, node | Nov–Dec (trained Jan–Oct) | 50.02 |
| Regression on hour, month, node (original) | random 20% | 76.01 |

The regression can't see the conditions that actually move prices (lake levels, wind, outages), so yesterday's price is a better guide. A useful forecast would need those inputs. That is beyond the scope of this project, which reports the comparison honestly instead of adding a bigger model.

(The first version reported $76.75 and a log-price variant at $98.74, both on random splits. The small change to $76.01 comes from the added day and the daylight-saving fix.)

---

## Excel model

[`excel/NZ_Energy_Market_Model.xlsx`](excel/NZ_Energy_Market_Model.xlsx) is a self-contained workbook built from the cleaned 2025 data. It has no external links, and every summary figure is a live formula that matches the Python results exactly.

| Sheet | Contents |
|-|-|
| About | Purpose, source, units and a linked guide to every sheet |
| Dashboard | Headline figures and four charts driven by the Summary formulas |
| Summary | Statistics by node, month and hour with AVERAGEIFS, MAXIFS, MINIFS, COUNTIFS and AGGREGATE; the spike threshold is an input |
| Calculator | What-if for battery and load-shift value: change battery size, efficiency or MWh shifted, and the annual figures recalculate from actual 2025 daily prices |
| Spike Events | All 21 events with peak price, the other node's price, wind and thermal output |
| Monthly Pivot | PivotTable of average price by month and node |
| Daily Windows, Data | Daily overnight/evening prices and the full 35,040-row price table |

The first version's workbook scaled the average price by ±10% as a "demand scenario". The Calculator replaces it with a what-if grounded in real prices.

---

## Tests and CI

55 pytest tests run on small generated files, so CI needs no downloads. They cover:

* both daylight-saving days
* duplicate and conflicting price rows
* fuel-code merging and unit conversion
* spike grouping, including across the repeated hour
* same-hour comparisons
* the battery optimiser against hand calculations
* date-matched forecast baselines
* the full pipeline and database
* the weekly job: incremental updates, every quality check failing on bad data, retries on a slow data site, and an outage saving nothing

GitHub Actions runs them on Python 3.12 and 3.13 on every push, and again before each weekly update.

---

## Repository layout

```
src/                  Python package (download, prepare, analysis, drivers, battery, model, database, pipeline)
tests/                pytest suite
data/processed/       cleaned prices and generation by fuel (committed)
data/outputs/         result tables, also the Power BI data source (committed)
data/live/            2026 prices kept up to date by the weekly job
data/raw/             downloaded source files (not committed)
reports/              weekly report, chart and update log (refreshed by the weekly job)
powerbi/              Power BI Project: semantic model and report
excel/                Excel model from the first version
docs/screenshots/     dashboard screenshots
```

Data source: Electricity Authority, Electricity Market Information. This is an independent portfolio project and is not affiliated with the Electricity Authority or any other organisation.
