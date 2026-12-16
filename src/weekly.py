"""
Weekly update: fetch new prices, check them, load them into a database and
refresh the weekly report.

Run by the scheduled GitHub Action every week, or by hand::

    python -m src.weekly

Steps:

1. **Fetch.** Download final prices for every day after the last one already
   stored (from 1 January 2026 on the first run), for the two nodes. Days the
   Electricity Authority hasn't published yet are left for the next run.
2. **Check.** Run data-quality checks on the combined data. If any check
   fails, stop with an error: nothing is saved and the scheduled run fails,
   which sends a notification.
3. **Save and load.** Write the two-node price history to
   ``data/live/prices_ben_ota_live.csv`` and load it into the SQLite
   database ``data/energy_market_live.db``.
4. **Report.** Query the database and rewrite ``reports/weekly_report.md``
   and its chart, and add a line to ``reports/update_log.csv``.
"""

from __future__ import annotations

import argparse
import sqlite3
from contextlib import closing
import sys
import urllib.error
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from src import config, prepare
from src.download import NETWORK_ERRORS, _exists, _fetch

LIVE_START = date(2026, 1, 1)
LIVE_DIR = config.DATA_DIR / "live"
LIVE_CSV = LIVE_DIR / "prices_ben_ota_live.csv"
LIVE_RAW_DIR = config.RAW_DIR / "live"
LIVE_DB = config.DATA_DIR / "energy_market_live.db"
REPORTS_DIR = config.PROJECT_ROOT / "reports"
BASELINE_CSV = config.PROCESSED_DIR / "prices_ben_ota_2025.csv"

#: Prices outside this range are treated as data errors, not market events ($/MWh).
PRICE_RANGE = (0.0, 20_000.0)
#: The newest data must be at most this many days old (publication lag is a few days).
MAX_STALENESS_DAYS = 14


# ---------------------------------------------------------------------------
# 1. Fetch
# ---------------------------------------------------------------------------


def days_to_fetch(stored: pd.DataFrame | None, today: date) -> list[date]:
    """Every day after the last stored day, up to yesterday."""
    if stored is None or stored.empty:
        first = LIVE_START
    else:
        first = date.fromisoformat(stored["trading_date"].max()) + timedelta(days=1)
    return [first + timedelta(days=i) for i in range((today - first).days)]


def fetch_days(days: list[date], raw_dir: Path = LIVE_RAW_DIR) -> list[Path]:
    """Download price files covering ``days``.

    Whole past months use the monthly file (one download instead of ~30).
    Other days use daily files, stopping at the first day not yet published.
    """
    files: list[Path] = []
    by_month: dict[tuple[int, int], list[date]] = {}
    for d in days:
        by_month.setdefault((d.year, d.month), []).append(d)
    for (year, month), month_days in sorted(by_month.items()):
        month_length = (date(year + month // 12, month % 12 + 1, 1) - date(year, month, 1)).days
        yyyymm = f"{year}{month:02d}"
        monthly_url = config.PRICES_MONTHLY_URL.format(yyyymm=yyyymm)
        if len(month_days) == month_length and _exists(monthly_url):
            dest = raw_dir / f"{yyyymm}_FinalEnergyPrices.csv"
            if not dest.exists():
                print(f"  downloading {dest.name}")
                _fetch(monthly_url, dest)
            files.append(dest)
            continue
        for d in month_days:
            dest = raw_dir / f"{d:%Y%m%d}_FinalEnergyPrices.csv"
            if not dest.exists():
                try:
                    _fetch(config.PRICES_DAILY_URL.format(yyyymmdd=f"{d:%Y%m%d}"), dest)
                    print(f"  downloaded {dest.name}")
                except urllib.error.HTTPError as exc:
                    if exc.code == 404:
                        print(f"  {d} not published yet; stopping here")
                        return files
                    raise
            files.append(dest)
    return files


# ---------------------------------------------------------------------------
# 2. Check
# ---------------------------------------------------------------------------


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


def quality_checks(prices: pd.DataFrame, today: date, nodes=tuple(config.NODES)) -> list[Check]:
    """Data-quality checks on the full live history. Nothing is changed."""
    checks = []
    dates = pd.to_datetime(prices["trading_date"])
    first, last = dates.min().date(), dates.max().date()

    expected_days = pd.date_range(first, last).strftime("%Y-%m-%d")
    missing = sorted(set(expected_days) - set(prices["trading_date"]))
    checks.append(Check("No missing days", not missing,
                        f"{len(expected_days)} days from {first} to {last}" if not missing
                        else f"{len(missing)} missing, first {missing[0]}"))

    missing_nodes = [n for n in nodes if n not in set(prices["node"])]
    per_node_days = prices.groupby("node")["trading_date"].nunique()
    uneven = per_node_days.nunique() > 1
    checks.append(Check("Both nodes on every day", not missing_nodes and not uneven,
                        "ok" if not missing_nodes and not uneven
                        else f"missing nodes {missing_nodes}" if missing_nodes else per_node_days.to_dict().__str__()))

    per_day = prices.groupby(["node", "trading_date"]).size().reset_index(name="periods")
    per_day["expected"] = prepare._periods_in_day(per_day["trading_date"]).to_numpy()
    wrong = per_day[per_day["periods"] != per_day["expected"]]
    checks.append(Check("Right number of periods per day (46/48/50)", wrong.empty,
                        "ok" if wrong.empty else f"{len(wrong)} node-days wrong, e.g. {wrong.iloc[0].to_dict()}"))

    dupes = int(prices.duplicated(["node", "trading_date", "trading_period"]).sum())
    checks.append(Check("No duplicate periods", dupes == 0, f"{dupes} duplicates"))

    low, high = PRICE_RANGE
    out_of_range = prices[(prices["price"] < low) | (prices["price"] > high)]
    checks.append(Check(f"Prices between ${low:,.0f} and ${high:,.0f}/MWh", out_of_range.empty,
                        "ok" if out_of_range.empty else f"{len(out_of_range)} out of range, e.g. {out_of_range['price'].iloc[0]}"))

    age = (today - last).days
    checks.append(Check(f"Data no more than {MAX_STALENESS_DAYS} days old", age <= MAX_STALENESS_DAYS,
                        f"latest day {last} ({age} days ago)"))
    return checks


# ---------------------------------------------------------------------------
# 3. Save and load
# ---------------------------------------------------------------------------

COLUMNS = ["node", "trading_date", "trading_period", "period_start_utc", "period_start_nz",
           "hour", "month", "day_of_week", "is_weekend", "price"]


def read_live(path: Path = LIVE_CSV) -> pd.DataFrame | None:
    if not path.exists():
        return None
    df = pd.read_csv(path, dtype={"node": str, "trading_date": str})
    df["period_start_utc"] = pd.to_datetime(df["period_start_utc"], utc=True)
    df["period_start_nz"] = df["period_start_utc"].dt.tz_convert(config.NZ_TZ)
    return df


def save_live(prices: pd.DataFrame, path: Path = LIVE_CSV) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = prices[COLUMNS].copy()
    for col in ("period_start_utc", "period_start_nz"):
        out[col] = out[col].map(lambda t: t.isoformat())
    out.to_csv(path, index=False, lineterminator="\n")


def load_database(prices: pd.DataFrame, db_path: Path = LIVE_DB) -> None:
    """Rebuild the live database from the checked price history."""
    db_path.unlink(missing_ok=True)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("""
            CREATE TABLE prices (
                node TEXT NOT NULL, trading_date TEXT NOT NULL,
                trading_period INTEGER NOT NULL CHECK (trading_period BETWEEN 1 AND 50),
                period_start_nz TEXT NOT NULL, hour INTEGER NOT NULL, price REAL NOT NULL,
                PRIMARY KEY (node, trading_date, trading_period))""")
        rows = prices.assign(period_start_nz=prices["period_start_nz"].map(lambda t: t.isoformat()))
        rows[["node", "trading_date", "trading_period", "period_start_nz", "hour", "price"]].to_sql(
            "prices", conn, if_exists="append", index=False)


# ---------------------------------------------------------------------------
# 4. Report
# ---------------------------------------------------------------------------

WEEK_SQL = """
SELECT node,
       ROUND(AVG(price), 2)                                   AS avg_price,
       ROUND(MAX(price), 2)                                   AS max_price,
       ROUND(MIN(price), 2)                                   AS min_price,
       SUM(CASE WHEN price >= :spike THEN 1 ELSE 0 END)       AS spike_periods
FROM prices
WHERE trading_date BETWEEN :start AND :end
GROUP BY node
ORDER BY node
"""

DAILY_SQL = """
SELECT trading_date, node, AVG(price) AS avg_price
FROM prices
WHERE trading_date BETWEEN :start AND :end
GROUP BY trading_date, node
ORDER BY trading_date
"""


def _week(db: Path, start: date, end: date) -> pd.DataFrame:
    with closing(sqlite3.connect(db)) as conn, conn:
        return pd.read_sql(WEEK_SQL, conn, params={"spike": config.SPIKE_THRESHOLD,
                                                   "start": start.isoformat(), "end": end.isoformat()}).set_index("node")


def _same_week_2025(start: date, end: date, baseline: Path = BASELINE_CSV) -> pd.Series | None:
    if not baseline.exists():
        return None
    b = pd.read_csv(baseline, usecols=["node", "trading_date", "price"])
    s, e = start.replace(year=2025).isoformat(), end.replace(year=2025).isoformat()
    week = b[(b["trading_date"] >= s) & (b["trading_date"] <= e)]
    return week.groupby("node")["price"].mean() if not week.empty else None


def _chart(db: Path, end: date, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    start = end - timedelta(weeks=8) + timedelta(days=1)
    with closing(sqlite3.connect(db)) as conn, conn:
        daily = pd.read_sql(DAILY_SQL, conn, params={"start": start.isoformat(), "end": end.isoformat()})
    daily["trading_date"] = pd.to_datetime(daily["trading_date"])
    colors = {"BEN2201": "#257de0", "OTA2201": "#f47230"}
    fig, ax = plt.subplots(figsize=(10, 4), dpi=120)
    for node, g in daily.groupby("node"):
        ax.plot(g["trading_date"], g["avg_price"], color=colors.get(node), linewidth=2, label=config.NODE_SHORT[node])
        last = g.iloc[-1]
        ax.annotate(config.NODE_SHORT[node], (last["trading_date"], last["avg_price"]), xytext=(6, 0),
                    textcoords="offset points", va="center", fontsize=9, color="#191919")
    ax.axvspan(end - timedelta(days=6), end, color="#e6e6e6", zorder=0, label="Latest week")
    ax.set_title("Daily average price, last 8 weeks ($/MWh)", loc="left", fontsize=12, color="#191919")
    ax.set_ylim(bottom=0)
    ax.grid(axis="y", color="#e6e6e6")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(colors="#666666", labelsize=9)
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)


def _fmt(v) -> str:
    return "–" if v is None or pd.isna(v) else f"{v:,.2f}"


def write_report(db: Path, checks: list[Check], rows_added: int, today: date,
                 reports_dir: Path = REPORTS_DIR, baseline: Path = BASELINE_CSV) -> Path:
    with closing(sqlite3.connect(db)) as conn, conn:
        latest = date.fromisoformat(conn.execute("SELECT MAX(trading_date) FROM prices").fetchone()[0])
        ytd = pd.read_sql("SELECT node, ROUND(AVG(price), 2) AS avg FROM prices GROUP BY node", conn).set_index("node")["avg"]
    start = latest - timedelta(days=6)
    week = _week(db, start, latest)
    prev = _week(db, start - timedelta(days=7), latest - timedelta(days=7))
    last_year = _same_week_2025(start, latest, baseline)
    _chart(db, latest, reports_dir / "weekly_prices.png")

    lines = [
        "# Weekly electricity price report",
        "",
        f"**Week:** {start:%d %b} – {latest:%d %b %Y} (latest day the Electricity Authority has published)  ",
        f"**Updated:** {today:%d %b %Y} by the scheduled weekly job  ",
        f"**New days loaded this run:** {rows_added // (2 * 48) if rows_added else 0} (about {rows_added:,} price rows)",
        "",
        "Final wholesale prices at Benmore (`BEN2201`) and Otahuhu (`OTA2201`), $/MWh.",
        "",
        "| | Benmore | Otahuhu |",
        "|-|-:|-:|",
    ]
    def row(label, series):
        get = (lambda n: series.get(n)) if series is not None else (lambda n: None)
        return f"| {label} | {_fmt(get('BEN2201'))} | {_fmt(get('OTA2201'))} |"
    lines += [
        row("Average this week", week["avg_price"]),
        row("Average previous week", prev["avg_price"] if not prev.empty else None),
        row("Average same week of 2025", last_year),
        row(f"Average {latest.year} to date", ytd),
        row("Highest this week", week["max_price"]),
        row("Lowest this week", week["min_price"]),
        f"| Spike periods this week (≥ ${config.SPIKE_THRESHOLD:,.0f}) | {int(week['spike_periods'].get('BEN2201', 0))} | {int(week['spike_periods'].get('OTA2201', 0))} |",
    ]
    if "OTA2201" in week.index and "BEN2201" in week.index:
        premium = week.loc["OTA2201", "avg_price"] - week.loc["BEN2201", "avg_price"]
        lines += ["", f"Auckland premium this week (Otahuhu minus Benmore): **{premium:+,.2f} $/MWh**."]
    lines += ["", "![Daily average price, last 8 weeks](weekly_prices.png)", "", "## Data quality checks", "",
              "| Check | Result | Detail |", "|-|-|-|"]
    lines += [f"| {c.name} | {'Pass' if c.passed else 'FAIL'} | {c.detail} |" for c in checks]
    lines += ["", "If a check fails, the weekly job stops before saving anything, so this report only ever shows checked data.",
              "Update history: [`update_log.csv`](update_log.csv).", ""]
    path = reports_dir / "weekly_report.md"
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return path


def append_log(today: date, latest: str, rows_added: int, checks: list[Check], reports_dir: Path = REPORTS_DIR) -> None:
    log = reports_dir / "update_log.csv"
    new = not log.exists()
    with open(log, "a", encoding="utf-8", newline="\n") as f:
        if new:
            f.write("run_date,latest_day,rows_added,checks_passed\n")
        f.write(f"{today.isoformat()},{latest},{rows_added},{sum(c.passed for c in checks)}/{len(checks)}\n")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------


def run(today: date | None = None, raw_dir: Path = LIVE_RAW_DIR, live_csv: Path = LIVE_CSV,
        db_path: Path = LIVE_DB, reports_dir: Path = REPORTS_DIR, fetch: bool = True) -> list[Check]:
    today = today or datetime.now(ZoneInfo(config.NZ_TZ)).date()  # NZ date, whatever the runner's time zone
    stored = read_live(live_csv)
    if fetch:
        days = days_to_fetch(stored, today)
        print(f"Fetching up to {len(days)} day(s) of prices")
        try:
            fetch_days(days, raw_dir)
        except NETWORK_ERRORS as exc:
            raise SystemExit(f"Could not reach the Electricity Authority data site ({exc}). Nothing was saved.") from exc

    files = sorted(Path(raw_dir).glob("*_FinalEnergyPrices*.csv"))
    new = prepare.load_prices(raw_dir, year=None) if files else None
    combined = pd.concat([d for d in (stored, new) if d is not None], ignore_index=True)
    combined = combined[combined["trading_date"] >= LIVE_START.isoformat()]
    combined = combined.drop_duplicates(["node", "trading_date", "trading_period", "price"])
    combined = combined.sort_values(["node", "period_start_utc"]).reset_index(drop=True)
    rows_added = len(combined) - (0 if stored is None else len(stored))

    checks = quality_checks(combined, today)
    for c in checks:
        print(f"  [{'pass' if c.passed else 'FAIL'}] {c.name}: {c.detail}")
    failed = [c for c in checks if not c.passed]
    if failed:
        raise SystemExit(f"Data-quality check failed ({', '.join(c.name for c in failed)}). Nothing was saved.")

    save_live(combined, live_csv)
    load_database(combined, db_path)
    reports_dir.mkdir(parents=True, exist_ok=True)
    write_report(db_path, checks, rows_added, today, reports_dir)
    append_log(today, combined["trading_date"].max(), rows_added, checks, reports_dir)
    print(f"Saved {len(combined):,} rows to {live_csv.name} ({rows_added:,} new); report refreshed.")
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Weekly price update, quality check and report.")
    parser.add_argument("--no-fetch", action="store_true", help="Use files already downloaded.")
    args = parser.parse_args(argv)
    run(fetch=not args.no_fetch)
    return 0


if __name__ == "__main__":
    sys.exit(main())
