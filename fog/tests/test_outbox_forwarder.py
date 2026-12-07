import httpx
import pytest

from fog.forwarder import CloudForwarder
from fog.outbox import SqliteOutbox
from shared.schemas.events import AggregateStats, SensorAggregate


def _sample_aggregate(building_id: str = "A") -> SensorAggregate:
    return SensorAggregate(
        building_id=building_id,
        fog_id="fog-a",
        window_seconds=30,
        sensor_count=4,
        aggregates={
            "temperature": AggregateStats(avg=23.5, max=25.0, min=22.0, count=10),
        },
    )


@pytest.mark.asyncio
async def test_outbox_dedup_persistence_and_backoff(tmp_path):
    """Verifica el Outbox SQLite: deduplicación por `event_id`, backoff exponencial (2 s -> 4 s) y persistencia tras reinicio del proceso."""
    db_file = tmp_path / "outbox.db"
    outbox = SqliteOutbox(db_path=db_file, backoff_base=2.0, backoff_max=16.0)
    await outbox.init()

    ev = _sample_aggregate()
    assert await outbox.enqueue(ev, now=100.0) is True
    # Duplicate event_id ignored
    assert await outbox.enqueue(ev, now=101.0) is False
    assert await outbox.pending_count() == 1

    due = await outbox.fetch_due(now=100.0)
    assert len(due) == 1

    # First failure -> next retry at 100 + 2 = 102
    next_at = await outbox.mark_failed(ev.event_id, "connection refused", now=100.0)
    assert next_at == 102.0
    assert await outbox.fetch_due(now=101.5) == []
    assert len(await outbox.fetch_due(now=102.0)) == 1

    # Second failure -> next retry at 102 + 4 = 106
    next_at_2 = await outbox.mark_failed(ev.event_id, "timeout", now=102.0)
    assert next_at_2 == 106.0

    # Simulate process restart using the same SQLite file
    await outbox.close()
    reopened = SqliteOutbox(db_path=db_file)
    await reopened.init()
    assert await reopened.pending_count() == 1
    await reopened.mark_sent(ev.event_id)
    assert await reopened.pending_count() == 0
    await reopened.close()


@pytest.mark.asyncio
async def test_forwarder_offline_and_recovery():
    """Verifica resiliencia del `CloudForwarder`: retiene eventos sin URL, reintenta tras 503 respetando backoff y vacía el outbox al recibir 202."""
    outbox = SqliteOutbox(db_path=":memory:", backoff_base=5.0)
    await outbox.init()

    ev = _sample_aggregate()
    await outbox.enqueue(ev, now=10.0)

    # Without API URL, events stay safely queued
    offline_forwarder = CloudForwarder(outbox=outbox, api_gateway_url="")
    res_offline = await offline_forwarder.flush_once(now=10.0)
    assert res_offline.attempted == 0
    assert await outbox.pending_count() == 1
    await offline_forwarder.close()

    # Mock Cloud API returning 503 first, then 202
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path == "/v1/events"
        if calls == 1:
            return httpx.Response(503, json={"error": "unavailable"})
        return httpx.Response(202, json={"accepted": True})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    forwarder = CloudForwarder(
        outbox=outbox,
        api_gateway_url="http://mock-cloud.local",
        sign_requests=False,
        client=client,
    )

    res1 = await forwarder.flush_once(now=10.0)
    assert res1.attempted == 1
    assert res1.failed == 1
    assert await outbox.pending_count() == 1

    # Before backoff expires (10 + 5 = 15), nothing is sent
    res_wait = await forwarder.flush_once(now=14.0)
    assert res_wait.attempted == 0

    # After backoff, retry succeeds and clears outbox
    res2 = await forwarder.flush_once(now=15.0)
    assert res2.sent == 1
    assert await outbox.pending_count() == 0

    await client.aclose()
    await forwarder.close()
    await outbox.close()
