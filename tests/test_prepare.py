import pandas as pd
import pytest

from src import prepare
from tests.conftest import generation_rows, price_rows


def _start(date, tp):
    return prepare.period_start(pd.Series([date]), pd.Series([tp])).dt.tz_convert("Pacific/Auckland").iloc[0]


def test_normal_day_periods_start_every_half_hour_from_midnight():
    assert _start("2025-07-01", 1).strftime("%H:%M") == "00:00"
    assert _start("2025-07-01", 2).strftime("%H:%M") == "00:30"
    assert _start("2025-07-01", 48).strftime("%H:%M") == "23:30"


def test_day_daylight_saving_ends_has_two_2am_periods():
    # 6 April 2025: clocks go back 03:00 -> 02:00, so 02:00-02:59 happens twice (50 periods).
    assert _start("2025-04-06", 5).strftime("%H:%M %z") == "02:00 +1300"
    assert _start("2025-04-06", 7).strftime("%H:%M %z") == "02:00 +1200"
    assert _start("2025-04-06", 50).strftime("%H:%M") == "23:30"


def test_day_daylight_saving_starts_skips_2am():
    # 28 September 2025: clocks go forward 02:00 -> 03:00 (46 periods).
    assert _start("2025-09-28", 4).strftime("%H:%M") == "01:30"
    assert _start("2025-09-28", 5).strftime("%H:%M") == "03:00"
    assert _start("2025-09-28", 46).strftime("%H:%M") == "23:30"


def test_load_prices_keeps_only_the_two_nodes_and_every_period(raw_dirs):
    prices_dir, _ = raw_dirs
    prices = prepare.load_prices(prices_dir)
    assert set(prices["node"]) == {"BEN2201", "OTA2201"}
    per_day = prices[prices["node"] == "BEN2201"].groupby("trading_date").size().to_dict()
    assert per_day == {"2025-04-05": 48, "2025-04-06": 50, "2025-09-27": 48, "2025-09-28": 46,
                       "2025-12-01": 48, "2025-12-02": 48}
    assert not prices.duplicated(["node", "period_start_utc"]).any()


def test_hours_are_correct_after_the_clock_change(raw_dirs):
    prices = prepare.load_prices(raw_dirs[0])
    day = prices[(prices["node"] == "BEN2201") & (prices["trading_date"] == "2025-04-06")]
    # Period 50 is the last half hour of the day, not "hour 24".
    assert day.loc[day["trading_period"] == 50, "hour"].item() == 23
    assert day["hour"].value_counts()[2] == 4  # 02:00-02:59 occurs twice


def test_overlapping_files_are_deduplicated(raw_dirs):
    prices_dir, _ = raw_dirs
    price_rows(["2025-04-06"]).to_csv(prices_dir / "20250406_FinalEnergyPrices.csv", index=False)
    prices = prepare.load_prices(prices_dir)
    assert len(prices[(prices["node"] == "BEN2201") & (prices["trading_date"] == "2025-04-06")]) == 50


def test_conflicting_duplicate_prices_raise(raw_dirs):
    prices_dir, _ = raw_dirs
    price_rows(["2025-04-06"], price_fn=lambda *_: 999.0).to_csv(prices_dir / "20250406_FinalEnergyPrices.csv",
                                                                 index=False)
    with pytest.raises(ValueError, match="Conflicting"):
        prepare.load_prices(prices_dir)


def test_missing_price_files_give_a_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="src.download"):
        prepare.load_prices(tmp_path)


def test_check_prices_reports_gaps_and_unusual_days(raw_dirs):
    checks = prepare.check_prices(prepare.load_prices(raw_dirs[0]))
    assert len(checks["missing_days"]) == 365 - 6
    assert ["2025-04-06", 50] in checks["days_not_48_periods"]
    assert ["2025-09-28", 46] in checks["days_not_48_periods"]
    assert checks["duplicate_utc_times"] == 0


def test_generation_converts_kwh_to_mw_and_merges_fuel_codes(raw_dirs):
    gen = prepare.load_generation(raw_dirs[1])
    row = gen.iloc[0]
    assert row["hydro_mw"] == pytest.approx(2500)  # "Hydro" 2000 MW + "HYD" 500 MW
    assert row["geothermal_mw"] == pytest.approx(1000)
    assert row["thermal_mw"] == pytest.approx(400)
    assert row["total_mw"] == pytest.approx(4200)
    assert row["wind_share"] == pytest.approx(300 / 4200)


def test_generation_drops_periods_that_do_not_exist_that_day(raw_dirs):
    gen = prepare.load_generation(raw_dirs[1])
    per_day = gen.groupby("trading_date").size().to_dict()
    assert per_day["2025-09-28"] == 46 and per_day["2025-04-06"] == 50
    assert (gen["total_mw"] > 0).all()


def test_unknown_fuel_codes_are_not_silently_dropped(tmp_path):
    generation_rows(["2025-05-01"], fuels=(("Nuclear", 100),)).to_csv(tmp_path / "202505_Generation_MD.csv",
                                                                     index=False)
    with pytest.raises(ValueError, match="Nuclear"):
        prepare.load_generation(tmp_path)


def test_processed_files_use_unix_line_endings(raw_dirs, tmp_path):
    prices = prepare.load_prices(raw_dirs[0])
    gen = prepare.load_generation(raw_dirs[1])
    for path in prepare.save_processed(prices, gen, tmp_path / "processed"):
        assert b"\r\n" not in path.read_bytes()
