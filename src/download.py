"""
Download the source data from the Electricity Authority (EMI website).

The raw files are large (about 10 MB per month for prices), so they are not
kept in the repository. This module fetches exactly the files the analysis
needs:

* final energy prices for every month of the year (all 243 nodes), plus daily
  files for any days missing from an "incomplete" monthly file;
* metered generation by power station for every month.

Files already on disk are skipped, so the command is safe to rerun.

Run from the project root::

    python -m src.download
"""

from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

from src import config

USER_AGENT = "nz-energy-market-analysis (portfolio project; python urllib)"

#: The EMI site can be slow or briefly unavailable. Each request is tried this
#: many times, waiting longer after each failure (15 s, 30 s, 60 s, 120 s).
RETRIES = 5
#: Failures worth retrying. A 404 (file not published) is never retried.
NETWORK_ERRORS = (urllib.error.URLError, TimeoutError, ConnectionError)


def _wait(attempt: int) -> None:
    time.sleep(min(15 * 2 ** (attempt - 1), 120))


def _fetch(url: str, dest: Path, retries: int = RETRIES) -> Path:
    """Download ``url`` to ``dest`` (via a temporary file, so a failed download leaves nothing behind)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=120) as response, open(tmp, "wb") as out:
                while chunk := response.read(1 << 20):
                    out.write(chunk)
            tmp.replace(dest)
            return dest
        except urllib.error.HTTPError as exc:
            tmp.unlink(missing_ok=True)
            if exc.code < 500 or attempt == retries:
                raise
        except NETWORK_ERRORS:
            tmp.unlink(missing_ok=True)
            if attempt == retries:
                raise
            print(f"    retrying {url.rsplit('/', 1)[-1]} (attempt {attempt + 1} of {retries})")
            _wait(attempt)
    raise RuntimeError("unreachable")


def _exists(url: str, retries: int = RETRIES) -> bool:
    """True if ``url`` is published, False if the server says it isn't (404).

    Any other failure (timeout, server error) is retried and then raised, so an
    outage is never mistaken for "file not published".
    """
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=60):
                return True
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return False
            if exc.code < 500 or attempt == retries:
                raise
        except NETWORK_ERRORS:
            if attempt == retries:
                raise
        _wait(attempt)
    raise RuntimeError("unreachable")


def download_prices(year: int = config.YEAR, out_dir: Path = config.RAW_PRICES_DIR) -> list[Path]:
    """Monthly price files for ``year``, completing a partial final month with daily files."""
    files = []
    for month in range(1, 13):
        yyyymm = f"{year}{month:02d}"
        dest = out_dir / f"{yyyymm}_FinalEnergyPrices.csv"
        partial = out_dir / f"{yyyymm}_FinalEnergyPrices_incomplete.csv"
        if dest.exists():
            files.append(dest)
            continue
        if not partial.exists():
            url = config.PRICES_MONTHLY_URL.format(yyyymm=yyyymm)
            if _exists(url):
                print(f"  downloading {dest.name}")
                files.append(_fetch(url, dest))
                continue
            print(f"  downloading {partial.name} (the full month isn't published)")
            _fetch(config.PRICES_MONTHLY_INCOMPLETE_URL.format(yyyymm=yyyymm), partial)
        files.append(partial)
        files.extend(_complete_month_with_daily_files(partial, year, month, out_dir))
    return files


def _complete_month_with_daily_files(partial: Path, year: int, month: int, out_dir: Path) -> list[Path]:
    """Download a daily file for each day of the month missing from ``partial``."""
    present = set(pd.read_csv(partial, usecols=["TradingDate"])["TradingDate"].unique())
    month_days = pd.date_range(f"{year}-{month:02d}-01", periods=1, freq="MS")[0]
    days = pd.date_range(month_days, month_days + pd.offsets.MonthEnd(0), freq="D")
    added = []
    for day in days:
        if day.strftime("%Y-%m-%d") in present:
            continue
        dest = out_dir / f"{day:%Y%m%d}_FinalEnergyPrices.csv"
        if not dest.exists():
            print(f"  downloading {dest.name} (missing from the monthly file)")
            _fetch(config.PRICES_DAILY_URL.format(yyyymmdd=f"{day:%Y%m%d}"), dest)
        added.append(dest)
    return added


def download_generation(year: int = config.YEAR, out_dir: Path = config.RAW_GENERATION_DIR) -> list[Path]:
    """Monthly metered-generation files for ``year``."""
    files = []
    for month in range(1, 13):
        yyyymm = f"{year}{month:02d}"
        dest = out_dir / f"{yyyymm}_Generation_MD.csv"
        if not dest.exists():
            print(f"  downloading {dest.name}")
            _fetch(config.GENERATION_MONTHLY_URL.format(yyyymm=yyyymm), dest)
        files.append(dest)
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download the Electricity Authority source data.")
    parser.add_argument("--year", type=int, default=config.YEAR)
    args = parser.parse_args(argv)
    try:
        print("Prices:")
        prices = download_prices(args.year)
        print("Generation:")
        generation = download_generation(args.year)
    except NETWORK_ERRORS as exc:
        print(f"Could not download from the Electricity Authority ({exc}). "
              "Files already downloaded are kept; run the command again later.", file=sys.stderr)
        return 1
    print(f"Ready: {len(prices)} price files in {config.RAW_PRICES_DIR}, "
          f"{len(generation)} generation files in {config.RAW_GENERATION_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
