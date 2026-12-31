"""Shared ticket reads and bounded sign-in throttling."""
import os
from collections import OrderedDict
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException, Request
from pydantic import ValidationError
from redis import Redis, RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import Column, ForeignKey, Table, Text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .auth import metadata

revisions = Table(
    "ticket_revisions", metadata,
    Column("org_id", ForeignKey("organizations.id"), primary_key=True),
    Column("revision", Text, nullable=False),
)


def invalidate(conn, org_id):
    """Rotate the cache namespace in the same transaction as the write."""
    insert = pg_insert if conn.dialect.name == "postgresql" else sqlite_insert
    revision = str(uuid4())
    statement = insert(revisions).values(org_id=org_id, revision=revision)
    conn.execute(statement.on_conflict_do_update(
        index_elements=[revisions.c.org_id], set_={"revision": revision}
    ))


# Set expiry and increment together, even under concurrent requests.
WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], 60) end
return {count, redis.call('TTL', KEYS[1])}
"""


class TicketCache:
    def __init__(self):
        url = os.getenv("TIXALITH_REDIS_URL")
        self.redis = Redis.from_url(
            url, socket_timeout=0.3, socket_connect_timeout=0.3,
            retry=Retry(NoBackoff(), 0),
        ) if url else None
        self.windows = OrderedDict()
        self.lock = Lock()

    def close(self):
        if self.redis is not None:
            self.redis.close()

    def local_count(self, key):
        with self.lock:
            now = monotonic()
            count, end = self.windows.get(key, (0, now + 60))
            if now >= end:
                count, end = 0, now + 60
            self.windows[key] = (count + 1, end)
            self.windows.move_to_end(key)
            if len(self.windows) > 4096:
                self.windows.popitem(last=False)
            return count + 1, int(end - now) + 1

    def throttle(self, action, limit):
        def check(request: Request):
            host = request.client.host if request.client else "unknown"
            key = f"tix:v1:limit:{action}:{host}"
            try:
                if self.redis is None:
                    count, ttl = self.local_count(key)
                else:
                    count, ttl = self.redis.eval(WINDOW, 1, key)
            except RedisError:
                count, ttl = self.local_count(key)
            if count > limit:
                raise HTTPException(429, "Too many attempts",
                                    headers={"Retry-After": str(max(1, min(ttl, 60)))})
        return check

    def read(self, member, suffix, response, adapter, load):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Cache"] = "BYPASS"
        if self.redis is None:
            return load()
        key = f"tix:v1:tickets:{member.org_id}:{member.revision}:{suffix}"
        try:
            value = self.redis.get(key)
            if value is not None:
                result = adapter.validate_json(value)
                response.headers["X-Cache"] = "HIT"
                return result
        except ValidationError:
            pass
        except RedisError:
            return load()
        result = load()
        try:
            self.redis.set(key, adapter.dump_json(result), ex=60)
            response.headers["X-Cache"] = "MISS"
        except RedisError:
            pass
        return result

    def evidence(self, org_id, snapshot, category, question, response, load):
        from hashlib import sha256
        from .retrieval import Retrieval

        digest = sha256(question.encode()).hexdigest()
        key = f"tix:v1:knowledge:{org_id}:{snapshot}:{category}:{digest}"
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Cache"] = "BYPASS"
        if self.redis is None:
            return load()
        try:
            raw = self.redis.get(key)
            if raw is not None:
                result = Retrieval.model_validate_json(raw)
                response.headers["X-Cache"] = "HIT"
                return result
        except ValidationError:
            pass
        except RedisError:
            return load()
        result = load()
        try:
            self.redis.set(key, result.model_dump_json(), ex=120)
            response.headers["X-Cache"] = "MISS"
        except RedisError:
            pass
        return result
