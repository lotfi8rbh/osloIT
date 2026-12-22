from sqlalchemy import func, select

from bikerebalancer import config, db, poll_gbfs


def test_parse_sample_status():
    _, status = poll_gbfs.read_sample_feeds()
    assert status["synthetic"] is True
    rows = poll_gbfs.parse_station_status(status)
    assert len(rows) == 40
    assert rows[0]["bikes_available"] >= 0


def test_store_is_idempotent(engine):
    feeds = poll_gbfs.read_sample_feeds()
    assert poll_gbfs.store(engine, *feeds) == 40
    assert poll_gbfs.store(engine, *feeds) == 0
    table = db.fact_station_status_snapshot
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(table)).scalar_one() == 40


def test_requests_carry_the_client_identifier():
    seen = {}

    class FakeSession:
        def get(self, url, headers, timeout):
            seen.update(headers=headers, url=url)

            class Response:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {}

            return Response()

    poll_gbfs.fetch_feed("station_status", session=FakeSession())
    assert seen["headers"]["Client-Identifier"] == config.CLIENT_IDENTIFIER
    assert seen["url"].endswith("/station_status.json")
