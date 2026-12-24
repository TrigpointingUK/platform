"""Shared helpers for the tile usage tests."""

from typing import Any, Callable, List, Optional


class FakePipeline:
    """Queues commands and runs them in order on execute(), like MULTI/EXEC."""

    def __init__(self, redis: "FakeRedis"):
        self._redis = redis
        self._ops: List[Callable[[], Any]] = []

    def incr(self, key):
        self._ops.append(lambda: self._redis.incr(key))
        return self

    def decr(self, key):
        self._ops.append(lambda: self._redis.decr(key))
        return self

    def expire(self, key, seconds):
        self._ops.append(lambda: self._redis.expire(key, seconds))
        return self

    def execute(self):
        self._redis.pipelines_executed += 1
        if self._redis.fail_pipelines:
            from redis.exceptions import RedisError

            raise RedisError("down")
        return [op() for op in self._ops]


class FakeRedis:
    """The few Redis commands the tile tracker uses, with TTLs recorded."""

    def __init__(self):
        self.data: dict[str, str] = {}
        self.ttl: dict[str, int] = {}
        self.pipelines_executed = 0
        self.fail_pipelines = False

    def get(self, key) -> Optional[str]:
        return self.data.get(key)

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return None
        self.data[key] = str(value)
        if ex:
            self.ttl[key] = ex
        return True

    def incr(self, key) -> int:
        self.data[key] = str(int(self.data.get(key, 0)) + 1)
        return int(self.data[key])

    def decr(self, key) -> int:
        self.data[key] = str(int(self.data.get(key, 0)) - 1)
        return int(self.data[key])

    def expire(self, key, seconds):
        self.ttl[key] = seconds
        return True

    def pipeline(self) -> FakePipeline:
        return FakePipeline(self)

    def count(self, key) -> int:
        return int(self.data.get(key, 0))
