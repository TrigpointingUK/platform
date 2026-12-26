"""Per-request timings for the OS tile proxy."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from time import perf_counter
from typing import TypeVar

import sentry_sdk
from anyio import CapacityLimiter, to_thread

from api.core.config import settings
from api.core.sentry import sample_distributions

# A separate limit keeps slow EFS operations from consuming the thread capacity
# FastAPI uses for sync dependencies. AnyIO propagates the request's Sentry scope.
_TILE_WORKERS = CapacityLimiter(8)
_T = TypeVar("_T")


class TileTimings:
    def __init__(self, layer: str, zoom: int):
        self.layer = layer
        self.zoom = str(zoom) if 0 <= zoom <= 20 else "other"
        self.cache = "unknown"
        self.durations: dict[str, float] = {}

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        """Time individual operations even when they raise or tracing is sampled out."""
        if not settings.SENTRY_DSN:
            yield
            return
        with sentry_sdk.start_span(
            name=f"tile.{name}",
            attributes={
                "sentry.op": f"tile.{name}",
                "tile.layer": self.layer,
                "tile.zoom": self.zoom,
            },
        ):
            start = perf_counter()
            try:
                yield
            finally:
                self.durations[name] = (perf_counter() - start) * 1000

    async def run_worker(self, job: str, work: Callable[[], _T]) -> _T:
        """Separate time waiting for capacity from I/O and event-loop resumption."""
        if not settings.SENTRY_DSN:
            return await to_thread.run_sync(work, limiter=_TILE_WORKERS)

        queued = perf_counter()
        finished = None

        def run() -> _T:
            nonlocal finished
            self.durations[f"{job}_queue"] = (perf_counter() - queued) * 1000
            try:
                return work()
            finally:
                finished = perf_counter()

        try:
            return await to_thread.run_sync(run, limiter=_TILE_WORKERS)
        finally:
            if finished is not None:
                self.durations[f"{job}_resume"] = (perf_counter() - finished) * 1000

    def record(self, status: int) -> None:
        if not settings.SENTRY_DSN:
            return
        attributes = {
            "tile.layer": self.layer,
            "tile.zoom": self.zoom,
            "tile.cache": self.cache,
        }
        span = sentry_sdk.get_current_span()
        if span is not None:
            for key, value in attributes.items():
                span.set_attribute(key, value)
        include_metrics = sample_distributions()
        for stage, duration in self.durations.items():
            if span is not None:
                span.set_attribute(f"tile.{stage}_ms", duration)
            if include_metrics:
                sentry_sdk.metrics.distribution(
                    "trigpointing.tile.duration",
                    duration,
                    unit="millisecond",
                    attributes={**attributes, "stage": stage, "status": status},
                )
