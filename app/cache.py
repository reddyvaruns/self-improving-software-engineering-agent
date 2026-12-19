"""Redis cache/event notifications. PostgreSQL remains the durable event source."""

from __future__ import annotations

import json
import logging
import hashlib
import threading
import time

from .config import settings

log = logging.getLogger(__name__)
_redis = None
_local_login: dict[str, tuple[int, float]] = {}
_login_lock = threading.Lock()
_redis_lock = threading.Lock()


def _connect_redis_locked():
    global _redis
    try:
        import redis
        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2, decode_responses=True)
        client.ping()
        _redis = client
        return client
    except Exception as exc:
        _redis = None
        log.warning("Redis is not ready (%s)", type(exc).__name__)
        return None


def connect_redis():
    """Create the shared Redis client from the configured application URL."""
    with _redis_lock:
        return _connect_redis_locked()


def redis_health() -> bool:
    global _redis
    try:
        with _redis_lock:
            if _redis is None:
                # Redis may start after the API. Retry through the same factory
                # used by application features instead of leaving readiness stale.
                return _connect_redis_locked() is not None
            return bool(_redis.ping())
    except Exception as exc:
        log.warning("Redis health check failed (%s)", type(exc).__name__)
        with _redis_lock:
            client, _redis = _redis, None
            if client is not None:
                try:
                    client.close()
                except Exception:
                    log.debug("Failed to close unavailable Redis client")
            return _connect_redis_locked() is not None


def publish_task_event(task_id: str, event: dict) -> bool:
    if _redis is None:
        return False
    try:
        _redis.publish(f"agent:task:{task_id}", json.dumps(event, default=str))
        return True
    except Exception as exc:
        log.warning("Redis event publish failed (%s); PostgreSQL event remains durable", type(exc).__name__)
        return False


def allow_login(identifier: str, *, maximum: int = 10, window_seconds: int = 300) -> bool:
    """Rate-limit failed/successful login attempts; hash identifiers before Redis storage."""
    key = "auth:login:" + hashlib.sha256(identifier.strip().lower().encode()).hexdigest()
    if _redis is not None:
        try:
            count = _redis.incr(key)
            if count == 1:
                _redis.expire(key, window_seconds)
            return count <= maximum
        except Exception as exc:
            log.warning("Redis login limiter unavailable (%s); process-local limit applied", type(exc).__name__)
    now = time.monotonic()
    with _login_lock:
        if len(_local_login) > 10_000:
            for expired in [item for item, value in _local_login.items() if value[1] <= now]:
                _local_login.pop(expired, None)
        count, expires = _local_login.get(key, (0, now + window_seconds))
        if expires <= now:
            count, expires = 0, now + window_seconds
        count += 1
        _local_login[key] = (count, expires)
        return count <= maximum


def clear_login_limit(identifier: str) -> None:
    key = "auth:login:" + hashlib.sha256(identifier.strip().lower().encode()).hexdigest()
    if _redis is not None:
        try:
            _redis.delete(key)
        except Exception as exc:
            log.warning("Redis login limiter reset failed (%s)", type(exc).__name__)
    with _login_lock:
        _local_login.pop(key, None)
