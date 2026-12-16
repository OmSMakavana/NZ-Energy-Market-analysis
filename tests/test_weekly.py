from datetime import date

import pandas as pd
import pytest

from src import prepare, weekly
from tests.conftest import price_rows

DAYS = ["2026-03-02", "2026-03-03", "2026-03-04"]


def _raw(tmp_path, days=DAYS, price_fn=None, name="raw"):
    raw = tmp_path / name
    raw.mkdir(exist_ok=True)
    kwargs = {"price_fn": price_fn} if price_fn else {}
    for d in days:
        price_rows([d], **kwargs).to_csv(raw / f"{d.replace('-', '')}_FinalEnergyPrices.csv", index=False)
    return raw


def _paths(tmp_path):
    return {"live_csv": tmp_path / "live" / "live.csv", "db_path": tmp_path / "live.db",
            "reports_dir": tmp_path / "reports"}


def test_first_run_starts_on_1_january_and_stops_at_yesterday():
    days = weekly.days_to_fetch(None, today=date(2026, 1, 4))
    assert days == [date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)]


def test_later_runs_continue_after_the_last_stored_day():
    stored = pd.DataFrame({"trading_date": ["2026-03-01", "2026-03-04"]})
    assert weekly.days_to_fetch(stored, today=date(2026, 3, 7)) == [date(2026, 3, 5), date(2026, 3, 6)]


def test_run_saves_checked_data_database_and_report(tmp_path):
    raw = _raw(tmp_path)
    paths = _paths(tmp_path)
    checks = weekly.run(today=date(2026, 3, 6), raw_dir=raw, fetch=False, **paths)

    assert all(c.passed for c in checks)
    saved = pd.read_csv(paths["live_csv"])
    assert len(saved) == 2 * 3 * 48 and set(saved["node"]) == {"BEN2201", "OTA2201"}
    report = (paths["reports_dir"] / "weekly_report.md").read_text(encoding="utf-8")
    assert "Weekly electricity price report" in report and "| No missing days | Pass |" in report
    assert (paths["reports_dir"] / "weekly_prices.png").stat().st_size > 0
    log = pd.read_csv(paths["reports_dir"] / "update_log.csv")
    assert log.iloc[-1]["latest_day"] == "2026-03-04" and log.iloc[-1]["rows_added"] == 288


def test_second_run_only_adds_new_days(tmp_path):
    paths = _paths(tmp_path)
    weekly.run(today=date(2026, 3, 6), raw_dir=_raw(tmp_path), fetch=False, **paths)
    more = _raw(tmp_path, days=["2026-03-05"], name="raw2")
    weekly.run(today=date(2026, 3, 7), raw_dir=more, fetch=False, **paths)
    saved = pd.read_csv(paths["live_csv"])
    assert saved["trading_date"].nunique() == 4
    assert pd.read_csv(paths["reports_dir"] / "update_log.csv").iloc[-1]["rows_added"] == 96


def test_a_failed_check_saves_nothing(tmp_path):
    raw = _raw(tmp_path, price_fn=lambda node, d, tp: 50_000.0 if tp == 10 else 100.0)
    paths = _paths(tmp_path)
    with pytest.raises(SystemExit, match="Prices between"):
        weekly.run(today=date(2026, 3, 6), raw_dir=raw, fetch=False, **paths)
    assert not paths["live_csv"].exists()
    assert not (paths["reports_dir"] / "weekly_report.md").exists()


def _prices(days=DAYS):
    raw = price_rows(days)
    raw.columns = ["trading_date", "trading_period", "node", "price", "_"]
    raw = raw[raw["node"].isin(["BEN2201", "OTA2201"])].drop(columns="_")
    return prepare.add_time_columns(raw)


def _failed(prices, today=date(2026, 3, 6)):
    return {c.name for c in weekly.quality_checks(prices, today) if not c.passed}


def test_checks_pass_on_clean_data():
    assert _failed(_prices()) == set()


def test_checks_catch_a_missing_day():
    assert _failed(_prices(["2026-03-02", "2026-03-04"])) == {"No missing days"}


def test_checks_catch_a_missing_period():
    prices = _prices()
    assert "Right number of periods per day (46/48/50)" in _failed(prices.iloc[1:])


def test_checks_accept_daylight_saving_days():
    assert _failed(_prices(["2026-04-04", "2026-04-05"]), today=date(2026, 4, 7)) == set()


def test_checks_catch_duplicates_and_a_missing_node():
    prices = _prices()
    assert "No duplicate periods" in _failed(pd.concat([prices, prices.iloc[:1]]))
    assert "Both nodes on every day" in _failed(prices[prices["node"] == "BEN2201"])


def test_checks_catch_stale_data():
    assert _failed(_prices(), today=date(2026, 4, 1)) == {"Data no more than 14 days old"}


def _site_down(*args, **kwargs):
    raise TimeoutError("The read operation timed out")


def test_site_outage_fails_clearly_and_saves_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", _site_down)
    monkeypatch.setattr("time.sleep", lambda s: None)
    paths = _paths(tmp_path)
    with pytest.raises(SystemExit, match="Could not reach"):
        weekly.run(today=date(2026, 1, 5), raw_dir=tmp_path / "raw", **paths)
    assert not paths["live_csv"].exists()


def test_download_command_reports_an_outage(monkeypatch, capsys):
    from src import download

    monkeypatch.setattr(download, "download_prices", _site_down)
    assert download.main([]) == 1
    assert "Could not download" in capsys.readouterr().err


def test_an_outage_is_not_mistaken_for_an_unpublished_file(monkeypatch):
    from src import download

    monkeypatch.setattr("urllib.request.urlopen", _site_down)
    monkeypatch.setattr("time.sleep", lambda s: None)
    with pytest.raises(TimeoutError):
        download._exists("https://example.invalid/file.csv")


def test_downloads_retry_patiently_then_succeed(tmp_path, monkeypatch):
    import io

    from src import download

    calls, waits = [], []

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def flaky(request, timeout):
        calls.append(request.full_url)
        if len(calls) < 3:
            raise TimeoutError("timed out")
        return Response(b"TradingDate\n")

    monkeypatch.setattr("urllib.request.urlopen", flaky)
    monkeypatch.setattr("time.sleep", waits.append)
    dest = download._fetch("https://example.invalid/f.csv", tmp_path / "f.csv")
    assert dest.read_bytes() == b"TradingDate\n"
    assert waits == [15, 30]  # waits grow between attempts
    assert not (tmp_path / "f.csv.part").exists()


def test_missing_file_is_not_retried(monkeypatch):
    import urllib.error

    from src import download

    calls = []

    def not_found(request, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None)

    monkeypatch.setattr("urllib.request.urlopen", not_found)
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert download._exists("https://example.invalid/f.csv") is False
    assert calls == [1]
