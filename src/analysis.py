"""
Price analysis: summaries, daily and seasonal profiles, the Auckland–Benmore
price gap, and spike events.

Every function takes the clean ``prices`` table from ``src.prepare`` and
returns a DataFrame, so results can be tested, saved and shown in Power BI.
"""

from __future__ import annotations

import pandas as pd

from src import config


def summary_by_node(prices: pd.DataFrame) -> pd.DataFrame:
    """Average, median, max and min price per node, with the number of trading periods."""
    out = prices.groupby("node")["price"].agg(
        avg_price="mean", median_price="median", max_price="max", min_price="min", periods="count",
    )
    return out.reset_index().round(2)


def hourly_profile(prices: pd.DataFrame) -> pd.DataFrame:
    """Average price by NZ clock hour and node."""
    return prices.groupby(["hour", "node"])["price"].mean().round(2).reset_index(name="avg_price")


def monthly_profile(prices: pd.DataFrame) -> pd.DataFrame:
    """Average price by month and node."""
    return prices.groupby(["month", "node"])["price"].mean().round(2).reset_index(name="avg_price")


def node_spread(prices: pd.DataFrame) -> pd.DataFrame:
    """Otahuhu minus Benmore price for every trading period.

    A positive gap means Auckland paid more. Large gaps usually point to a
    transmission constraint between the generation-rich south and the
    demand-heavy north.
    """
    wide = prices.pivot_table(index=["trading_date", "trading_period", "period_start_nz", "hour", "month"],
                              columns="node", values="price").reset_index()
    wide.columns.name = None
    wide["spread"] = wide["OTA2201"] - wide["BEN2201"]
    return wide


def spread_summary(spread: pd.DataFrame) -> pd.DataFrame:
    """How often, and by how much, Auckland paid more than Benmore, by month."""
    g = spread.groupby("month")["spread"]
    out = pd.DataFrame({
        "avg_spread": g.mean(),
        "median_spread": g.median(),
        "share_ota_higher": g.apply(lambda s: (s > 0).mean()),
        "periods_gap_over_100": g.apply(lambda s: int((s.abs() > 100).sum())),
    })
    return out.reset_index().round(3)


def flag_spikes(prices: pd.DataFrame, threshold: float = config.SPIKE_THRESHOLD) -> pd.DataFrame:
    """Add an ``is_spike`` column: price at or above ``threshold``."""
    out = prices.copy()
    out["is_spike"] = out["price"] >= threshold
    return out


def spike_sensitivity(prices: pd.DataFrame, thresholds=config.SPIKE_SENSITIVITY) -> pd.DataFrame:
    """Spike periods per node at several thresholds, to show how much the definition matters."""
    rows = [{"threshold": t, "node": node, "spike_periods": int((g["price"] >= t).sum())}
            for t in thresholds for node, g in prices.groupby("node")]
    return pd.DataFrame(rows)


def spike_events(prices: pd.DataFrame, threshold: float = config.SPIKE_THRESHOLD) -> pd.DataFrame:
    """Group consecutive spike periods at a node into events.

    Returns one row per event: node, start and end time, number of periods,
    hours, peak and average price.
    """
    flagged = flag_spikes(prices, threshold).sort_values(["node", "period_start_utc"])
    spikes = flagged[flagged["is_spike"]].copy()
    if spikes.empty:
        return pd.DataFrame(columns=["event_id", "node", "start_nz", "end_nz", "periods", "hours",
                                     "peak_price", "avg_price", "trading_date"])
    gap = spikes.groupby("node")["period_start_utc"].diff() != pd.Timedelta(minutes=30)
    spikes["event_no"] = gap.cumsum()
    events = spikes.groupby("event_no").agg(
        node=("node", "first"),
        start_nz=("period_start_nz", "min"),
        last_start_nz=("period_start_nz", "max"),
        periods=("price", "size"),
        peak_price=("price", "max"),
        avg_price=("price", "mean"),
        trading_date=("trading_date", "first"),
    )
    events["end_nz"] = events["last_start_nz"] + pd.Timedelta(minutes=30)
    events["hours"] = events["periods"] / 2
    events = events.sort_values("peak_price", ascending=False).reset_index(drop=True)
    events.insert(0, "event_id", range(1, len(events) + 1))
    return events[["event_id", "node", "trading_date", "start_nz", "end_nz", "periods", "hours",
                   "peak_price", "avg_price"]].round({"avg_price": 2})


def spikes_by_month_and_hour(prices: pd.DataFrame, threshold: float = config.SPIKE_THRESHOLD) -> pd.DataFrame:
    """Count of spike periods by node, month and hour (for heatmaps)."""
    flagged = flag_spikes(prices, threshold)
    return (flagged[flagged["is_spike"]].groupby(["node", "month", "hour"]).size()
            .reset_index(name="spike_periods"))


def top_periods(prices: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    """The ``n`` highest-priced trading periods (the original project's spike table)."""
    cols = ["trading_date", "trading_period", "period_start_nz", "node", "price"]
    return prices.nlargest(n, "price")[cols].reset_index(drop=True)
