import pandas as pd
import pytest

from src import analysis, drivers
from tests.conftest import make_prices


def test_summary_by_node():
    prices = make_prices({"BEN2201": [10, 20, 30], "OTA2201": [40, 50, 60]})
    s = analysis.summary_by_node(prices).set_index("node")
    assert s.loc["BEN2201", "avg_price"] == 20
    assert s.loc["OTA2201", "max_price"] == 60
    assert s.loc["OTA2201", "periods"] == 3


def test_spread_is_otahuhu_minus_benmore():
    prices = make_prices({"BEN2201": [10, 50], "OTA2201": [30, 40]})
    assert analysis.node_spread(prices)["spread"].tolist() == [20, -10]


def test_spike_events_join_consecutive_periods_only():
    values = [100, 600, 700, 100, 800, 100]
    events = analysis.spike_events(make_prices({"OTA2201": values}), threshold=500)
    assert len(events) == 2
    first = events.sort_values("start_nz").iloc[0]
    assert first["periods"] == 2 and first["hours"] == 1.0
    assert first["peak_price"] == 700 and first["avg_price"] == 650
    assert (first["end_nz"] - first["start_nz"]) == pd.Timedelta(hours=1)


def test_spike_events_are_ranked_by_peak_and_kept_per_node():
    prices = make_prices({"BEN2201": [600, 100], "OTA2201": [900, 100]})
    events = analysis.spike_events(prices, threshold=500)
    assert events["node"].tolist() == ["OTA2201", "BEN2201"]
    assert events["event_id"].tolist() == [1, 2]


def test_spike_event_continues_across_the_repeated_hour():
    # 6 April 2025 has 50 periods; periods 5-8 are consecutive half hours in real time.
    values = [100] * 4 + [600] * 4 + [100] * 42
    events = analysis.spike_events(make_prices({"OTA2201": values}, start_date="2025-04-06"), threshold=500)
    assert len(events) == 1 and events.iloc[0]["periods"] == 4


def test_no_spikes_gives_an_empty_table():
    events = analysis.spike_events(make_prices({"OTA2201": [100, 200]}), threshold=500)
    assert events.empty and "peak_price" in events.columns


def test_spike_sensitivity_counts_each_threshold():
    s = analysis.spike_sensitivity(make_prices({"OTA2201": [250, 350, 600, 1200]}), thresholds=(300, 500, 1000))
    assert s.set_index("threshold")["spike_periods"].to_dict() == {300: 3, 500: 2, 1000: 1}


def test_top_periods_returns_highest_prices():
    top = analysis.top_periods(make_prices({"OTA2201": [5, 50, 500, 1]}), n=2)
    assert top["price"].tolist() == [500, 50]


def _joined(ota, ben, wind):
    prices = make_prices({"BEN2201": ben, "OTA2201": ota})
    spread = analysis.node_spread(prices)
    gen = spread[["trading_date", "trading_period"]].copy()
    gen["wind_mw"] = wind
    gen["hydro_mw"] = 2000.0
    gen["geothermal_mw"] = 1000.0
    gen["thermal_mw"] = 500.0
    gen["total_mw"] = gen[["wind_mw", "hydro_mw", "geothermal_mw", "thermal_mw"]].sum(axis=1)
    for col in ("hydro", "wind", "thermal"):
        gen[f"{col}_share"] = gen[f"{col}_mw"] / gen["total_mw"]
    return drivers.join_prices_generation(spread, gen)


def test_spike_conditions_compare_against_the_same_hour():
    # Two days, 48 periods each; the spike is in period 1 of day 2 (hour 0) with low wind.
    ota = [100.0] * 96
    ota[48] = 900.0
    wind = [400.0] * 96
    wind[48] = 50.0
    result = drivers.spike_conditions(_joined(ota, [100.0] * 96, wind), threshold=500).set_index("measure")
    assert result.loc["wind_mw", "spike_avg"] == 50
    assert result.loc["wind_mw", "same_hour_normal"] == 400
    assert result.loc["wind_mw", "difference"] == -350


def test_join_fails_loudly_when_generation_is_missing():
    joined_input = analysis.node_spread(make_prices({"BEN2201": [1, 2], "OTA2201": [1, 2]}))
    gen = joined_input[["trading_date", "trading_period"]].iloc[:1].assign(
        total_mw=1.0, hydro_mw=1.0, wind_mw=0.0, geothermal_mw=0.0, thermal_mw=0.0,
        hydro_share=1.0, wind_share=0.0, thermal_share=0.0)
    with pytest.raises(ValueError, match="no generation"):
        drivers.join_prices_generation(joined_input, gen)


def test_event_conditions_flag_local_constraints():
    ota = [100.0] * 48
    ota[10] = 2000.0  # Auckland spikes alone
    joined = _joined(ota, [100.0] * 48, [300.0] * 48)
    events = analysis.spike_events(make_prices({"BEN2201": [100.0] * 48, "OTA2201": ota}), threshold=500)
    result = drivers.event_conditions(events, joined)
    assert result.iloc[0]["likely_local_constraint"]
    assert result.iloc[0]["other_node_price"] == 100


def test_monthly_shares_are_energy_weighted():
    # Period 1: 100 MW total, all thermal. Period 2: 300 MW total, no thermal.
    # Energy-weighted share is 100 / 400 = 25% (a plain average of shares would say 50%).
    joined = _joined([100.0, 100.0], [100.0, 100.0], [0.0, 0.0])
    joined["total_mw"] = [100.0, 300.0]
    joined["thermal_mw"] = [100.0, 0.0]
    monthly = drivers.monthly_drivers(joined)
    assert monthly.loc[0, "thermal_share"] == 0.25
