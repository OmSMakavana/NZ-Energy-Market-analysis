"""
SQLite database of the cleaned data, and the project's SQL queries.

Tables (rebuilt from scratch on every run):

* ``prices``: one row per node and trading period;
* ``generation``: national generation by fuel per trading period;
* ``spike_events``: grouped spike events.

The two original queries (average price by node, top 10 periods) are kept
as named constants next to the newer ones.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

from src import config

SCHEMA = """
CREATE TABLE prices (
    node            TEXT    NOT NULL,
    trading_date    TEXT    NOT NULL,
    trading_period  INTEGER NOT NULL CHECK (trading_period BETWEEN 1 AND 50),
    period_start_nz TEXT    NOT NULL,
    hour            INTEGER NOT NULL CHECK (hour BETWEEN 0 AND 23),
    month           INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    price           REAL    NOT NULL,
    PRIMARY KEY (node, trading_date, trading_period)
);
CREATE TABLE generation (
    trading_date    TEXT    NOT NULL,
    trading_period  INTEGER NOT NULL,
    hydro_mw REAL, geothermal_mw REAL, wind_mw REAL, gas_mw REAL, coal_mw REAL,
    diesel_mw REAL, solar_mw REAL, wood_mw REAL, battery_mw REAL,
    total_mw REAL NOT NULL, thermal_mw REAL NOT NULL,
    PRIMARY KEY (trading_date, trading_period)
);
CREATE TABLE spike_events (
    event_id    INTEGER PRIMARY KEY,
    node        TEXT    NOT NULL,
    trading_date TEXT   NOT NULL,
    start_nz    TEXT    NOT NULL,
    end_nz      TEXT    NOT NULL,
    periods     INTEGER NOT NULL,
    peak_price  REAL    NOT NULL,
    avg_price   REAL    NOT NULL
);
"""

# -- Original queries ----------------------------------------------------------------

AVG_PRICE_BY_NODE = """
SELECT node, ROUND(AVG(price), 2) AS avg_price, MAX(price) AS max_price, MIN(price) AS min_price, COUNT(*) AS periods
FROM prices
GROUP BY node
ORDER BY node
"""

TOP_10_PERIODS = """
SELECT trading_date, trading_period, period_start_nz, node, price
FROM prices
ORDER BY price DESC
LIMIT 10
"""

# -- Newer queries --------------------------------------------------------------------

AVG_SPREAD_BY_MONTH = """
SELECT o.month,
       ROUND(AVG(o.price - b.price), 2)                    AS avg_spread,
       ROUND(AVG(CASE WHEN o.price > b.price THEN 1.0 ELSE 0 END), 3) AS share_ota_higher
FROM prices o
JOIN prices b ON b.trading_date = o.trading_date AND b.trading_period = o.trading_period AND b.node = 'BEN2201'
WHERE o.node = 'OTA2201'
GROUP BY o.month
ORDER BY o.month
"""

PRICE_VS_THERMAL_BY_MONTH = """
SELECT p.month,
       ROUND(AVG(p.price), 2)                    AS avg_price,
       ROUND(AVG(g.thermal_mw / g.total_mw), 3)  AS thermal_share
FROM prices p
JOIN generation g ON g.trading_date = p.trading_date AND g.trading_period = p.trading_period
GROUP BY p.month
ORDER BY p.month
"""


def build(prices: pd.DataFrame, generation: pd.DataFrame, events: pd.DataFrame,
          db_path: Path = config.DB_PATH) -> Path:
    """Create the database from scratch (an existing file is replaced)."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.executescript(SCHEMA)
        p = prices.assign(period_start_nz=prices["period_start_nz"].map(lambda t: t.isoformat()))
        p[["node", "trading_date", "trading_period", "period_start_nz", "hour", "month", "price"]].to_sql(
            "prices", conn, if_exists="append", index=False)
        gen_cols = ["trading_date", "trading_period", "hydro_mw", "geothermal_mw", "wind_mw", "gas_mw", "coal_mw",
                    "diesel_mw", "solar_mw", "wood_mw", "battery_mw", "total_mw", "thermal_mw"]
        generation[gen_cols].to_sql("generation", conn, if_exists="append", index=False)
        e = events.assign(start_nz=events["start_nz"].map(lambda t: t.isoformat()),
                          end_nz=events["end_nz"].map(lambda t: t.isoformat()))
        e[["event_id", "node", "trading_date", "start_nz", "end_nz", "periods", "peak_price", "avg_price"]].to_sql(
            "spike_events", conn, if_exists="append", index=False)
    return db_path


def query(sql: str, db_path: Path = config.DB_PATH) -> pd.DataFrame:
    """Run a read-only query and return the result."""
    with closing(sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)) as conn, conn:
        return pd.read_sql(sql, conn)
