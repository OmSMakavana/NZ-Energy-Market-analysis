"""
What are the price swings worth? Two business views.

**Battery arbitrage.** A battery buys electricity when it's cheap and sells it
when it's expensive. For a 1 MW / 2 MWh battery at each node, two estimates
are given:

* *Simple schedule* (achievable, no forecasting): charge 02:00–04:00 and
  discharge 17:00–19:00 NZ time, every day.
* *Perfect foresight* (an upper limit nobody can reach): the best possible
  plan for each day with full knowledge of that day's prices, also limited to
  one full cycle a day so the two are comparable. Found exactly by dynamic
  programming.

The real-world value lies between the two. These are **wholesale energy
margins only**: no network charges, battery cost, degradation or reserve
market income.

**Load shifting.** A business on spot prices moves 1 MWh of daily use from the
evening peak (17:00–19:00) to overnight (02:00–04:00). The saving is the
price difference on each day.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src import config

CHARGE_HOURS = (2, 3)  # 02:00–04:00
DISCHARGE_HOURS = (17, 18)  # 17:00–19:00
PERIOD_HOURS = 0.5


def _window_price(day: pd.DataFrame, hours: tuple[int, ...]) -> float:
    return day.loc[day["hour"].isin(hours), "price"].mean()


def simple_schedule(prices: pd.DataFrame,
                    power_mw: float = config.BATTERY_POWER_MW,
                    energy_mwh: float = config.BATTERY_ENERGY_MWH,
                    efficiency: float = config.BATTERY_ROUND_TRIP_EFFICIENCY) -> pd.DataFrame:
    """Daily margin of the fixed charge/discharge schedule, per node.

    Every day the battery buys ``energy_mwh`` in the charge window and sells
    ``energy_mwh × efficiency`` in the discharge window. It runs **every** day,
    including days when that loses money, because skipping a day would require
    knowing that evening's prices in advance.
    """
    hours_needed = energy_mwh / power_mw
    if hours_needed > len(CHARGE_HOURS) or hours_needed > len(DISCHARGE_HOURS):
        raise ValueError("The charge/discharge windows are too short for this battery.")
    rows = []
    for (node, date), day in prices.groupby(["node", "trading_date"]):
        buy = _window_price(day, CHARGE_HOURS)
        sell = _window_price(day, DISCHARGE_HOURS)
        rows.append({"node": node, "trading_date": date, "month": day["month"].iloc[0],
                     "charge_price": buy, "discharge_price": sell,
                     "margin": energy_mwh * (sell * efficiency - buy)})
    return pd.DataFrame(rows)  # unrounded: totals are rounded once, at the end


def best_day(day_prices: np.ndarray,
             power_mw: float = config.BATTERY_POWER_MW,
             energy_mwh: float = config.BATTERY_ENERGY_MWH,
             efficiency: float = config.BATTERY_ROUND_TRIP_EFFICIENCY,
             max_cycles: int = 1) -> float:
    """Best margin for one day with perfect knowledge of that day's prices.

    The battery starts and ends the day empty, moves one half-hour step at
    full power per period, and discharges at most ``max_cycles`` full
    batteries a day. Solved exactly by dynamic programming over
    (state of charge, energy already discharged).
    """
    step = power_mw * PERIOD_HOURS
    levels = int(round(energy_mwh / step))
    cap = levels * max_cycles
    value = np.full((levels + 1, cap + 1), -np.inf)
    value[0, 0] = 0.0
    for price in day_prices:
        nxt = value.copy()  # idle
        nxt[1:, :] = np.maximum(nxt[1:, :], value[:-1, :] - price * step)  # charge
        nxt[:-1, 1:] = np.maximum(nxt[:-1, 1:], value[1:, :-1] + price * step * efficiency)  # discharge
        value = nxt
    return float(value[0].max())


def perfect_foresight(prices: pd.DataFrame, **battery) -> pd.DataFrame:
    """Daily margin of the best possible one-cycle-a-day plan, per node (an upper limit)."""
    rows = []
    for (node, date), day in prices.sort_values("period_start_utc").groupby(["node", "trading_date"]):
        rows.append({"node": node, "trading_date": date, "month": day["month"].iloc[0],
                     "margin": best_day(day["price"].to_numpy(dtype=float), **battery)})
    return pd.DataFrame(rows)  # unrounded: totals are rounded once, at the end


def battery_summary(prices: pd.DataFrame) -> pd.DataFrame:
    """Annual margin per node for both strategies (NZD per year, 1 MW / 2 MWh battery, one cycle a day)."""
    simple = simple_schedule(prices)
    perfect = perfect_foresight(prices)
    out = pd.DataFrame({
        "simple_schedule_margin": simple.groupby("node")["margin"].sum(),
        "simple_schedule_losing_days": simple.groupby("node")["margin"].apply(lambda m: int((m < 0).sum())),
        "perfect_foresight_margin": perfect.groupby("node")["margin"].sum(),
    }).reset_index()
    out["simple_as_share_of_perfect"] = out["simple_schedule_margin"] / out["perfect_foresight_margin"]
    return out.round(2)


def battery_monthly(prices: pd.DataFrame) -> pd.DataFrame:
    """Monthly margin per node for both strategies."""
    simple = simple_schedule(prices).groupby(["node", "month"])["margin"].sum().rename("simple_schedule_margin")
    perfect = perfect_foresight(prices).groupby(["node", "month"])["margin"].sum().rename("perfect_foresight_margin")
    return pd.concat([simple, perfect], axis=1).reset_index().round(2)


def load_shift_savings(prices: pd.DataFrame, mwh_per_day: float = config.LOAD_SHIFT_MWH_PER_DAY) -> pd.DataFrame:
    """Annual saving from moving ``mwh_per_day`` from 17:00–19:00 to 02:00–04:00, per node."""
    rows = []
    for (node, date), day in prices.groupby(["node", "trading_date"]):
        rows.append({"node": node, "month": day["month"].iloc[0],
                     "saving": mwh_per_day * (_window_price(day, DISCHARGE_HOURS) - _window_price(day, CHARGE_HOURS))})
    daily = pd.DataFrame(rows)
    out = daily.groupby("node").agg(annual_saving=("saving", "sum"),
                                    days_shift_paid_off=("saving", lambda s: int((s > 0).sum())),
                                    avg_daily_saving=("saving", "mean"))
    return out.reset_index().round(2)
