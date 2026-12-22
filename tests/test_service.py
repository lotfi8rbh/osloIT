from datetime import datetime, timedelta

from bikerebalancer import config, poll_gbfs, service


def test_recent_flow_falls_back_to_snapshot_differences(engine):
    information, status = poll_gbfs.read_sample_feeds()
    poll_gbfs.store(engine, information, status)
    later = status | {"last_updated": status["last_updated"] + 3600}
    later["data"]["stations"][0]["num_bikes_available"] += 3
    poll_gbfs.store(engine, information, later)
    start = datetime(2026, 6, 23, 5, 30)
    with engine.connect() as conn:
        flow = service.observed_flow(conn, start, start + timedelta(hours=1))
        assert flow[status["data"]["stations"][0]["station_id"]] == 3
        assert service.observed_flow(conn, start - timedelta(days=7), start) == {}


def test_unreachable_feed_falls_back_to_the_sample(engine, monkeypatch):
    def offline(_engine):
        raise ConnectionError("no network")

    monkeypatch.setattr(config, "DATA_MODE", "live")
    monkeypatch.setattr(poll_gbfs, "poll_once", offline)
    assert service.current_state(engine).source == "synthetic sample"
