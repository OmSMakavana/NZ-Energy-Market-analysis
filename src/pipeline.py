"""
Run the whole analysis: clean the downloaded data, build the database, and
write every result table.

Run from the project root (after ``python -m src.download``)::

    python -m src.pipeline

Outputs:

* ``data/processed/``: the cleaned prices and generation tables;
* ``data/outputs/``: one CSV per result (also the data source for Power BI);
* ``data/energy_market.db``: SQLite database of the cleaned data.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from src import analysis, battery, config, database, drivers, model, prepare


def _iso(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in out.columns:
        if isinstance(out[col].dtype, pd.DatetimeTZDtype):
            out[col] = out[col].map(lambda t: t.isoformat())
    return out


def node_table() -> pd.DataFrame:
    return pd.DataFrame([
        {"node": node, "name": config.NODE_SHORT[node], "description": desc, "island": config.NODE_ISLAND[node],
         "latitude": config.NODE_LOCATION[node][0], "longitude": config.NODE_LOCATION[node][1]}
        for node, desc in config.NODES.items()
    ])


def run(raw_prices: Path = config.RAW_PRICES_DIR, raw_generation: Path = config.RAW_GENERATION_DIR,
        processed_dir: Path = config.PROCESSED_DIR, outputs_dir: Path = config.OUTPUTS_DIR,
        db_path: Path = config.DB_PATH) -> dict[str, pd.DataFrame]:
    """Run every step and return the result tables by name."""
    prices = prepare.load_prices(raw_prices)
    generation = prepare.load_generation(raw_generation)
    checks = prepare.check_prices(prices)
    prepare.save_processed(prices, generation, processed_dir)

    spread = analysis.node_spread(prices)
    joined = drivers.join_prices_generation(spread, generation)
    events = analysis.spike_events(prices)
    monthly = drivers.monthly_drivers(joined)

    results = {
        "nodes": node_table(),
        "summary_by_node": analysis.summary_by_node(prices),
        "hourly_profile": analysis.hourly_profile(prices),
        "monthly_profile": analysis.monthly_profile(prices),
        "spread_by_month": analysis.spread_summary(spread),
        "spike_sensitivity": analysis.spike_sensitivity(prices),
        "spike_events": events,
        "spikes_by_month_hour": analysis.spikes_by_month_and_hour(prices),
        "top_10_periods": analysis.top_periods(prices),
        "monthly_drivers": monthly,
        "monthly_correlations": drivers.monthly_correlations(monthly),
        "spike_conditions": drivers.spike_conditions(joined),
        "event_conditions": drivers.event_conditions(events, joined),
        "model_evaluation": model.evaluate(prices),
        "battery_summary": battery.battery_summary(prices),
        "battery_monthly": battery.battery_monthly(prices),
        "load_shift_savings": battery.load_shift_savings(prices),
        "data_checks": pd.DataFrame([{"check": k, "result": str(v)} for k, v in checks.items()]),
    }

    outputs_dir.mkdir(parents=True, exist_ok=True)
    for name, df in results.items():
        _iso(df).to_csv(outputs_dir / f"{name}.csv", index=False, lineterminator="\n")
    database.build(prices, generation, events, db_path)
    return results


def main() -> int:
    try:
        results = run()
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    summary = results["summary_by_node"].set_index("node")
    events = results["spike_events"]
    batt = results["battery_summary"].set_index("node")
    print("Average price ($/MWh):", summary["avg_price"].to_dict())
    print(f"Spike events (>= ${config.SPIKE_THRESHOLD:,.0f}/MWh):", events.groupby("node").size().to_dict())
    print("Battery, fixed schedule ($/yr):", batt["simple_schedule_margin"].to_dict())
    print(f"Wrote {len(results)} result tables to {config.OUTPUTS_DIR} and the database to {config.DB_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
