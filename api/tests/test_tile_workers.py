"""Concurrency and observability of the OS tile proxy."""

import asyncio
import threading
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest
from fastapi import HTTPException, Request

from api.api.v1.endpoints import tiles
from api.core import tile_timing
from api.core.config import settings
from api.services.tile_cache import write_cached_tile


@pytest.fixture
def proxy(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "TILE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "OS_API_KEY", "test-key")
    tracker = Mock()
    tracker.consume.return_value = (True, None)
    monkeypatch.setattr(tiles, "get_tile_usage_tracker", lambda: tracker)
    client = AsyncMock()
    client.get.return_value = httpx.Response(
        200, content=b"png", request=httpx.Request("GET", "https://example.invalid")
    )
    monkeypatch.setattr(tiles, "get_http_client", lambda: client)
    return tracker, client


async def request_tile(y=2):
    request = Request({"type": "http", "headers": [], "client": ("192.0.2.1", 80)})
    return await tiles.proxy_os_tile("Leisure_27700", 8, 1, y, request)


@pytest.mark.parametrize("dsn", ["", "test"])
async def test_tile_workers_overlap_but_are_bounded(proxy, monkeypatch, dsn):
    """Saturate the pool without blocking the event loop or FastAPI's limiter."""
    tracker, client = proxy
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    release = threading.Event()
    full = asyncio.Event()
    pool = tile_timing._TILE_WORKERS
    active = set()
    lock = threading.Lock()
    monkeypatch.setattr(settings, "SENTRY_DSN", dsn)

    def consume(*args):
        assert threading.get_ident() != loop_thread
        with lock:
            active.add(threading.get_ident())
            if len(active) == pool.total_tokens:
                loop.call_soon_threadsafe(full.set)
        assert release.wait(timeout=5)
        return True, None

    tracker.consume.side_effect = consume
    tasks = [asyncio.create_task(request_tile(y)) for y in range(9)]
    try:
        await asyncio.wait_for(full.wait(), timeout=3)
        assert len(active) == pool.total_tokens == 8
        assert pool.statistics().tasks_waiting == 1
        assert (
            tile_timing.to_thread.current_default_thread_limiter().borrowed_tokens == 0
        )
        client.get.assert_not_awaited()
    finally:
        release.set()
        results = await asyncio.gather(*tasks)
    assert all(response.body == b"png" for response in results)
    assert pool.borrowed_tokens == 0


async def test_worker_threads_and_async_fetch(proxy, monkeypatch):
    tracker, client = proxy
    main_thread = threading.get_ident()
    threads = {}

    def read(*args):
        threads["read"] = threading.get_ident()
        raise FileNotFoundError

    def write(*args):
        threads["write"] = threading.get_ident()
        raise OSError("EFS unavailable")

    async def fetch(*args, **kwargs):
        assert threading.get_ident() == main_thread
        assert tile_timing._TILE_WORKERS.borrowed_tokens == 0
        tracker.consume.assert_called_once_with("Leisure_27700", 8, False, "192.0.2.1")
        return client.get.return_value

    monkeypatch.setattr(tiles, "open", read, raising=False)
    monkeypatch.setattr(tiles, "write_cached_tile", write)
    client.get.side_effect = fetch
    response = await request_tile()
    assert response.body == b"png"
    assert response.headers["X-Tile-Type"] == "premium"
    assert set(threads) == {"read", "write"}
    assert main_thread not in threads.values()


def test_cache_replacement_is_atomic_and_cleans_up_on_failure(tmp_path):
    path = tmp_path / "tile.png"
    path.write_bytes(b"old")

    def fail_replace(temporary, destination):
        assert temporary.parent == destination.parent
        assert temporary.read_bytes() == b"new"
        assert destination.read_bytes() == b"old"
        raise OSError("unable to publish")

    with patch.object(Path, "replace", fail_replace), pytest.raises(OSError):
        write_cached_tile(path, b"new")
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == b"old"
    write_cached_tile(path, b"new")
    assert path.read_bytes() == b"new"
    assert list(tmp_path.iterdir()) == [path]


def test_tile_sampling_keeps_span_timings_when_metrics_are_dropped(monkeypatch):
    monkeypatch.setattr(settings, "SENTRY_DSN", "test")
    timings = tile_timing.TileTimings("Leisure_27700", 8)
    timings.durations = {"cache_read": 2.0, "quota": 3.0}
    with (
        patch.object(tile_timing, "sample_distributions", return_value=False) as sample,
        patch.object(tile_timing, "sentry_sdk") as sdk,
    ):
        timings.record(200)
    sample.assert_called_once()
    sdk.metrics.distribution.assert_not_called()
    span = sdk.get_current_span.return_value
    span.set_attribute.assert_any_call("tile.cache_read_ms", 2.0)
    span.set_attribute.assert_any_call("tile.quota_ms", 3.0)


@pytest.mark.parametrize(
    "cache,status", [("hit", 200), ("miss", 200), ("hit", 429), ("miss", 502)]
)
async def test_tile_timings(proxy, tmp_path, monkeypatch, cache, status):
    tracker, client = proxy
    monkeypatch.setattr(settings, "SENTRY_DSN", "test")
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    if cache == "hit":
        write_cached_tile(tmp_path / "Leisure_27700/8/1/2.png", b"cached")
    if status == 429:
        tracker.consume.return_value = (False, "limit reached")
    if status == 502:
        client.get.side_effect = httpx.ConnectTimeout("timeout")

    with patch.object(tile_timing, "sentry_sdk") as sdk:
        if status == 200:
            assert (await request_tile()).status_code == 200
        else:
            with pytest.raises(HTTPException) as exc:
                await request_tile()
            assert exc.value.status_code == status

    stages = {"lookup_queue", "lookup_resume", "cache_read", "quota"}
    if cache == "miss":
        stages.add("upstream")
        if status == 200:
            stages.update({"write_queue", "write_resume", "cache_write"})
    spans = {call.kwargs["name"] for call in sdk.start_span.call_args_list}
    assert spans == {
        f"tile.{s}" for s in stages if not s.endswith(("_queue", "_resume"))
    }
    parent = sdk.get_current_span.return_value
    parent.set_attribute.assert_any_call("tile.cache", cache)
    for call in sdk.metrics.distribution.call_args_list:
        name, duration = call.args
        assert name == "trigpointing.tile.duration"
        assert duration >= 0
        stage = call.kwargs["attributes"]["stage"]
        stages.remove(stage)
        parent.set_attribute.assert_any_call(f"tile.{stage}_ms", duration)
        assert call.kwargs == {
            "unit": "millisecond",
            "attributes": {
                "tile.layer": "Leisure_27700",
                "tile.zoom": "8",
                "tile.cache": cache,
                "stage": stage,
                "status": status,
            },
        }
    assert not stages
