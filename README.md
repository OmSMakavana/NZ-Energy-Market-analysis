# NZ Energy Market Analysis

## 

## Project Overview

**Objective:** Analyse historical NZ electricity prices, build a baseline forecasting model, investigate price spikes and market conditions, and present findings in a clear dashboard.

**Data source:** [Electricity Authority (EA) EMI](https://www.ea.govt.nz/data-and-insights/datasets/) — Final Energy Prices dataset (2025, monthly files).

**Nodes analysed:**

* `BEN2201` — Benmore (South Island, major hydro generation hub)
* `OTA2201` — Otahuhu (North Island, major Auckland demand centre)

These two nodes were chosen to compare a generation-rich region against a demand-heavy region.

**Dataset size:** \~35,000 half-hourly price records across 2025 (both nodes combined), filtered down from the full national dataset of 243 points of connection.

\-----

## 1\. SQL — Database \& Query Analysis

Built a SQLite database (`energy\_market.db`) from the filtered dataset and wrote queries to answer core analyst questions.

**Key queries:**

* Average price by node
* Top 10 highest-priced trading periods (spike detection)

**Findings:**

|Node|Avg Price ($/MWh)|Max Price ($/MWh)|Min Price ($/MWh)|
|-|-|-|-|
|BEN2201|145.64|1,841.25|0.01|
|OTA2201|153.38|2,430.84|0.01|

Otahuhu (OTA2201) runs consistently higher on average and produces far more extreme spikes than Benmore — consistent with its role as a demand centre distant from cheap South Island hydro generation.

**Top spike events identified:**

|Date|Time (approx)|Node|Price ($/MWh)|
|-|-|-|-|
|2025-07-21|\~7:00am|OTA2201|2,430.84|
|2025-02-24|\~12:30pm|OTA2201|2,371.62|
|2025-02-24|\~12:00pm|OTA2201|2,231.99|
|2025-02-24|\~11:30am|OTA2201|1,954.08|
|2025-07-21|\~7:00am|BEN2201|1,841.25|
|2025-10-06|\~8:00am|OTA2201|1,192.53|
|2025-07-25|\~7:00am|OTA2201|1,031.22|
|2025-07-11|\~1:00pm|OTA2201|1,001.00|
|2025-10-06|\~8:00am|BEN2201|974.54|
|2025-12-08|\~4:30pm|OTA2201|942.09|

Two notable patterns:

* **Feb 24, 2025** — three consecutive trading periods spiked together at OTA2201, suggesting a sustained event (e.g. generation shortfall or demand surge) rather than a single anomaly.
* **Jul 21, 2025** — both nodes spiked on the same day, pointing to a national-level supply/demand event that hit Auckland (OTA2201) far harder than Benmore.

\---

## 2\. Python — Time Analysis \& Baseline Forecasting

Used pandas to engineer time features (Hour, Month, Day of Week) and build a baseline forecasting model with scikit-learn.

**Note on data cleaning:** One trading day (daylight saving transition) had 50 trading periods instead of the standard 48. These extra periods were filtered out to keep hourly calculations accurate.

### Hourly Price Patterns

Average price by hour of day, both nodes:

* Prices bottom out overnight (Hours 2–4, \~$112–133/MWh)
* Both nodes climb through the day
* OTA2201 shows a much sharper evening peak (Hours 16–18, \~$178–182/MWh) than BEN2201 (\~$157–161/MWh)

**Insight:** Auckland's demand-driven node shows a far more volatile daily price curve than the hydro-rich South Island node — a direct reflection of proximity to cheap generation vs. proximity to demand.

### Baseline Forecasting Model

**Model:** Linear regression, using `Hour`, `Month`, and `Node` (encoded as 0/1) to predict price.

**Result:** Mean Absolute Error (MAE) ≈ **$76.75/MWh** (against an average price of \~$150/MWh).

**Why the error is this size:** A simple linear model captures general daily and seasonal patterns but cannot anticipate sudden extreme spikes (e.g. the $2,430/MWh event), which are driven by generation shortfalls and grid constraints rather than time-of-day alone. This is an expected and honest limitation of a baseline model, it establishes a reference point that more advanced models (incorporating generation mix, demand, and outage data) would aim to beat.

**Alternative tested — log-transformed target:** Applying a log transform to price before training reduced *relative* error but increased MAE to \~$98.74, since log-space optimises for percentage accuracy rather than raw dollar accuracy, which penalised the model more heavily on large spikes. This was tested, compared, and set aside in favour of the simpler linear baseline that was documented here as a deliberate modelling decision, not an oversight.

**Next step (not built in this iteration):** Incorporating generation mix and outage data would be required to meaningfully predict spike events, since time-of-day features alone don't capture the underlying supply-side triggers.

\-----

## 3\. Excel — Price Model \& Dashboard

Built a working model and dashboard using the same filtered dataset, cross-validated against the SQL and Python results.

**Summary statistics (Excel formulas — AVERAGEIF, MAXIFS, MINIFS, COUNTIF):**

|Node|Avg Price|Max Price|Min Price|Count|
|-|-|-|-|-|
|BEN2201|145.64|1,841.25|0.01|17,472|
|OTA2201|153.38|2,430.84|0.01|17,472|

These figures match the SQL and Python results exactly being a useful cross-check confirming the analysis is consistent across all three tools.

**Scenario / sensitivity table:** Modelled how average price might shift under simplified demand-change scenarios (+-10%), using absolute cell referencing to scale both nodes' base prices:

|Scenario|Demand Change|BEN2201|OTA2201|
|-|-|-|-|
|Low demand|-10%|131.08|138.04|
|Base case|0%|145.64|153.38|
|High demand|+10%|160.20|168.72|

*(Note: this assumes a simplified linear relationship between demand and price for scenario purposes — real price response is non-linear, especially near supply constraints.)*

**Dashboard visuals:**

* Line chart: average price by hour of day, BEN2201 vs OTA2201
* Bar chart: top price spike events by node and month

\---

## Key Takeaways

1. **Regional divergence is real and measurable** — Otahuhu (Auckland) consistently prices higher and spikes harder than Benmore (South Island hydro), both on average and during extreme events.
2. **Time-of-day and season explain general trends but not spikes** — a baseline model built on these features alone leaves \~$77/MWh average error, with spikes as the main blind spot.
3. **Spikes cluster around specific events**, not randomly — the Feb 24 three-period run and the Jul 21 dual-node event suggest identifiable market conditions (shortfalls, constraints) rather than noise.
4. **Cross-tool consistency** — SQL, Python, and Excel independently produced matching summary statistics, validating the pipeline end-to-end.

## Tools Used

* **SQL** (SQLite via Python) — database design, querying
* **Python** (pandas, scikit-learn) — data cleaning, time-series feature engineering, baseline forecasting
* **Excel** — formula-based modelling (AVERAGEIF, MAXIFS, MINIFS, absolute referencing), scenario/sensitivity analysis, PivotTables and PivotCharts

## Files in this repo

* `data/filtered\_BEN\_OTA\_2025.csv` — cleaned, filtered dataset (2 nodes, full 2025)
* `data/hourly\_avg.csv` — hourly average price by node
* `data/top\_spikes.csv` — top 10 price spike events
* `data/model\_predictions.csv` — baseline model predictions vs actuals
* `energy\_market.db` — SQLite database
* `analysis.py` — Python analysis and forecasting script
* `build\_database.py` — SQL database build and query script
* `NZ\_Energy\_Market\_Model.xlsx` — Excel model and dashboard

