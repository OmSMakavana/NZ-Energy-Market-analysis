"""
Re-checking the original baseline forecast.

The original model was a linear regression on hour, month and node. It was
scored on a **random** 80/20 split, which mixes later dates into training;
for a time series, that lets the model learn from the future. This module
keeps that result for comparison, then scores the same model honestly:

* **Chronological split:** train on January–October, test on November–December.
* **Simple baselines to beat:** "same price as this time yesterday"
  (persistence) and "average of this period over the previous 7 days".

The purpose is an honest evaluation, not a new forecasting model.
"""

from __future__ import annotations

import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split

FEATURES = ["hour", "month", "is_ota"]
TEST_FROM = "2025-11-01"


def _features(prices: pd.DataFrame) -> pd.DataFrame:
    """Add model features and the two baselines.

    "Same time" means the same trading period on an earlier date, matched by
    date rather than by row count, so missing days or 46/50-period days can't
    shift the comparison. The 7-day average uses whichever of those days exist.
    """
    df = prices.sort_values(["node", "period_start_utc"]).copy()
    df["is_ota"] = (df["node"] == "OTA2201").astype(int)
    dates = pd.to_datetime(df["trading_date"])
    lookup = df.set_index(["node", "trading_date", "trading_period"])["price"]
    lagged = []
    for k in range(1, 8):
        keys = pd.MultiIndex.from_arrays([df["node"], (dates - pd.Timedelta(days=k)).dt.strftime("%Y-%m-%d"),
                                          df["trading_period"]])
        lagged.append(pd.Series(lookup.reindex(keys).to_numpy(), index=df.index))
    df["yesterday_same_time"] = lagged[0]
    df["last_7_days_same_time"] = pd.concat(lagged, axis=1).mean(axis=1)
    return df


def evaluate(prices: pd.DataFrame, test_from: str = TEST_FROM, seed: int = 42) -> pd.DataFrame:
    """Mean absolute error (MAE, $/MWh) of each approach. Lower is better."""
    df = _features(prices)
    X, y = df[FEATURES], df["price"]
    rows = []

    # 1. The original method: random split (optimistic for time series).
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=seed)
    random_mae = mean_absolute_error(y_te, LinearRegression().fit(X_tr, y_tr).predict(X_te))
    rows.append({"approach": "Regression on hour, month, node (original)", "evaluation": "random 20% of periods",
                 "mae": random_mae})

    # 2. Same model, honest chronological split.
    train = pd.to_datetime(df["trading_date"]) < test_from
    test = ~train
    if not train.any() or not test.any():
        raise ValueError(f"The data must include dates before and from {test_from} to evaluate the model.")
    model = LinearRegression().fit(X[train], y[train])
    rows.append({"approach": "Regression on hour, month, node", "evaluation": "Nov–Dec (trained Jan–Oct)",
                 "mae": mean_absolute_error(y[test], model.predict(X[test]))})

    # 3–4. Simple baselines on the same test period.
    for col, label in (("yesterday_same_time", "Same time yesterday"),
                       ("last_7_days_same_time", "Same time, average of last 7 days")):
        ok = test & df[col].notna()
        rows.append({"approach": label, "evaluation": "Nov–Dec (trained Jan–Oct)",
                     "mae": mean_absolute_error(y[ok], df.loc[ok, col])})

    out = pd.DataFrame(rows)
    out["mae"] = out["mae"].round(2)
    return out
