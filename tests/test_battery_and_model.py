import numpy as np
import pytest

from src import battery, model
from tests.conftest import make_prices


def test_best_day_matches_a_hand_calculation():
    # Charge 2 MWh at $10, sell 2 MWh x 0.85 at $100: 170 - 20 = 150.
    assert battery.best_day(np.array([10] * 4 + [100] * 4)) == pytest.approx(150)


def test_best_day_never_trades_at_a_loss():
    assert battery.best_day(np.array([100] * 4 + [10] * 4)) == 0
    assert battery.best_day(np.array([50.0] * 48)) == 0  # flat prices: efficiency loss makes trading lose


def test_best_day_respects_the_daily_cycle_limit():
    two_chances = np.array([0] * 4 + [100] * 4 + [0] * 4 + [100] * 4)
    one = battery.best_day(two_chances, max_cycles=1)
    two = battery.best_day(two_chances, max_cycles=2)
    assert one == pytest.approx(170)
    assert two == pytest.approx(340)


def test_best_day_cannot_sell_before_buying():
    assert battery.best_day(np.array([100] * 4 + [0] * 4)) == 0


def _day(charge_price, discharge_price):
    values = [50.0] * 48
    for tp in range(5, 9):  # 02:00-04:00
        values[tp - 1] = charge_price
    for tp in range(35, 39):  # 17:00-19:00
        values[tp - 1] = discharge_price
    return values


def test_simple_schedule_uses_the_fixed_windows():
    prices = make_prices({"OTA2201": _day(20, 200)}, start_date="2025-07-01")
    day = battery.simple_schedule(prices).iloc[0]
    assert day["charge_price"] == 20 and day["discharge_price"] == 200
    assert day["margin"] == pytest.approx(2 * (200 * 0.85 - 20))


def test_simple_schedule_records_losing_days():
    prices = make_prices({"OTA2201": _day(200, 20)}, start_date="2025-07-01")
    assert battery.simple_schedule(prices).iloc[0]["margin"] < 0


def test_perfect_foresight_is_never_below_the_simple_schedule():
    rng = np.random.default_rng(0)
    prices = make_prices({"OTA2201": list(rng.uniform(0, 400, 48 * 5))}, start_date="2025-07-01")
    s = battery.battery_summary(prices).iloc[0]
    assert s["perfect_foresight_margin"] >= s["simple_schedule_margin"]


def test_load_shift_saving_is_peak_minus_overnight_price():
    prices = make_prices({"OTA2201": _day(20, 200)}, start_date="2025-07-01")
    result = battery.load_shift_savings(prices, mwh_per_day=1.0).iloc[0]
    assert result["annual_saving"] == 180
    assert result["days_shift_paid_off"] == 1


def test_model_evaluation_includes_honest_baselines():
    rng = np.random.default_rng(1)
    n = 48 * 365
    values = list(100 + 50 * np.sin(np.arange(n) / 48 * 2 * np.pi / 30) + rng.normal(0, 5, n))
    prices = make_prices({"BEN2201": values, "OTA2201": [v + 10 for v in values]}, start_date="2025-01-01")
    result = model.evaluate(prices).set_index("approach")["mae"]
    assert len(result) == 4
    # On slowly changing prices, "same time yesterday" must beat the hour/month regression.
    assert result["Same time yesterday"] < result["Regression on hour, month, node"]


def test_persistence_matches_by_date_not_row_count():
    from src.model import _features

    # Day 1 has 48 periods, 6 April has 50: row-shifting by 48 would misalign the 7 April values.
    values = list(range(48)) + [1000 + i for i in range(50)] + [2000 + i for i in range(48)]
    prices = make_prices({"OTA2201": values}, start_date="2025-04-05")
    f = _features(prices).set_index(["trading_date", "trading_period"])
    assert f.loc[("2025-04-07", 1), "yesterday_same_time"] == 1000
    assert f.loc[("2025-04-07", 48), "yesterday_same_time"] == 1047
    assert f.loc[("2025-04-06", 50), "yesterday_same_time"] != f.loc[("2025-04-06", 50), "yesterday_same_time"]  # NaN


def test_model_evaluation_needs_both_periods():
    prices = make_prices({"OTA2201": [100.0] * 96}, start_date="2025-03-01")
    with pytest.raises(ValueError, match="before and from"):
        model.evaluate(prices)
