"""State of each laboratory session in Redis (DB 1, shared with labdiscoverylib under its own prefix)."""
import json
import time


class SessionStore:
    PREFIX = "remelec-lab"

    def __init__(self, redis):
        self.redis = redis

    def _key(self, sid, part="state"):
        return f"{self.PREFIX}:session:{sid}:{part}"

    def get(self, sid):
        raw = self.redis.get(self._key(sid))
        return json.loads(raw) if raw else None

    def put(self, sid, state, ttl=4 * 3600):
        self.redis.set(self._key(sid), json.dumps(state), ex=ttl)

    def delete(self, sid):
        for part in ("state", "rate", "events"):
            self.redis.delete(self._key(sid, part))

    def allow(self, sid, kind, per_second):
        """Simple rate limit: at most per_second actions of a kind per second."""
        key = f"{self.PREFIX}:rate:{sid}:{kind}:{int(time.time())}"
        n = self.redis.incr(key)
        self.redis.expire(key, 2)
        return n <= per_second

    def once_every(self, sid, kind, seconds):
        """True at most once every `seconds` for this session and kind."""
        return bool(self.redis.set(f"{self.PREFIX}:once:{sid}:{kind}", "1", nx=True, ex=int(seconds)))

    def push_event(self, sid, event):
        key = self._key(sid, "events")
        self.redis.rpush(key, json.dumps(event))
        self.redis.ltrim(key, -100, -1)
        self.redis.expire(key, 4 * 3600)

    def events(self, sid):
        return [json.loads(e) for e in self.redis.lrange(self._key(sid, "events"), 0, -1)]
