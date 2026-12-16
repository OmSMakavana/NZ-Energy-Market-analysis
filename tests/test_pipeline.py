import sqlite3

from src import database, pipeline


def test_pipeline_runs_end_to_end_and_writes_every_output(raw_dirs, tmp_path):
    prices_dir, gen_dir = raw_dirs
    outputs = tmp_path / "outputs"
    db_path = tmp_path / "test.db"
    results = pipeline.run(prices_dir, gen_dir, tmp_path / "processed", outputs, db_path)

    for name in results:
        path = outputs / f"{name}.csv"
        assert path.exists(), name
        assert b"\r\n" not in path.read_bytes(), name
    assert (tmp_path / "processed" / "prices_ben_ota_2025.csv").exists()

    with sqlite3.connect(db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    assert count == 2 * (48 + 50 + 48 + 46 + 48 + 48)


def test_sql_queries_agree_with_pandas(raw_dirs, tmp_path):
    prices_dir, gen_dir = raw_dirs
    db_path = tmp_path / "test.db"
    results = pipeline.run(prices_dir, gen_dir, tmp_path / "processed", tmp_path / "outputs", db_path)

    sql = database.query(database.AVG_PRICE_BY_NODE, db_path).set_index("node")
    pandas = results["summary_by_node"].set_index("node")
    assert (sql["avg_price"] == pandas["avg_price"]).all()
    assert (sql["max_price"] == pandas["max_price"]).all()
    assert len(database.query(database.TOP_10_PERIODS, db_path)) == 10
    assert not database.query(database.AVG_SPREAD_BY_MONTH, db_path).empty
    assert not database.query(database.PRICE_VS_THERMAL_BY_MONTH, db_path).empty


def test_rebuilding_replaces_the_database(raw_dirs, tmp_path):
    prices_dir, gen_dir = raw_dirs
    db_path = tmp_path / "test.db"
    for _ in range(2):
        pipeline.run(prices_dir, gen_dir, tmp_path / "processed", tmp_path / "outputs", db_path)
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0] == 2 * 288
