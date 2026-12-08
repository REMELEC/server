"""Experiment log (T4.3): pseudonymous, minimal, in Mongo. A no-op when no database is configured.

Collections: remelec_sessions, remelec_actions, remelec_circuits, remelec_station_events.
The user id is an HMAC of the LDE unique username with a server-only key; no IP addresses or browser data.
Research logging (full actions) only for groups with consent; otherwise operational records, removed after 90 days
by a TTL index.
"""
import hashlib
import hmac
from datetime import datetime, timedelta, timezone

RETENTION_DAYS = 90


def now():
    return datetime.now(timezone.utc)


class LabLog:
    def __init__(self, db=None, key="", research=False):
        self.db, self.key, self.research = db, key.encode(), research
        if db is not None:
            for name in ("remelec_sessions", "remelec_actions", "remelec_station_events"):
                db[name].create_index("expires_at", expireAfterSeconds=0)
            db["remelec_actions"].create_index([("session", 1), ("at", 1)])
            db["remelec_circuits"].create_index("netlist_hash", unique=True)

    def pseudonym(self, user):
        return hmac.new(self.key or b"remelec", (user or "").encode(), hashlib.sha256).hexdigest()[:24]

    def _expiry(self):
        return None if self.research else now() + timedelta(days=RETENTION_DAYS)

    def session_start(self, sid, user, practice, mode, station=None, inventory_version=None):
        if self.db is None:
            return
        self.db.remelec_sessions.insert_one({"_id": sid, "user": self.pseudonym(user), "practice": practice, "mode": mode,
                                             "station": station, "inventory_version": inventory_version,
                                             "start": now(), "end": None, "ended_by": None, "expires_at": self._expiry()})

    def session_end(self, sid, how):
        if self.db is None:
            return
        self.db.remelec_sessions.update_one({"_id": sid}, {"$set": {"end": now(), "ended_by": how}})

    def action(self, sid, kind, mode, **fields):
        if self.db is None:
            return
        doc = {"session": sid, "kind": kind, "mode": mode, "at": now(), "expires_at": self._expiry()}
        doc.update(fields)
        self.db.remelec_actions.insert_one(doc)

    def circuit(self, breadboard, netlist, report, plan=None):
        if self.db is None or not report:
            return
        self.db.remelec_circuits.update_one(
            {"netlist_hash": report["netlist_hash"]},
            {"$setOnInsert": {"netlist_hash": report["netlist_hash"], "breadboard": breadboard, "netlist": netlist,
                              "report": report, "plan": plan, "first_seen": now()}}, upsert=True)

    def station_event(self, sid, station, event):
        if self.db is None:
            return
        self.db.remelec_station_events.insert_one({"session": sid, "station": station, "event": event, "at": now(),
                                                   "expires_at": self._expiry()})

    def recent_sessions(self, limit=50):
        if self.db is None:
            return []
        return list(self.db.remelec_sessions.find({}, {"user": 0}).sort("start", -1).limit(limit))

    def refusals_by_code(self, days=30):
        if self.db is None:
            return []
        since = now() - timedelta(days=days)
        pipeline = [{"$match": {"at": {"$gte": since}, "verdict": "refused"}}, {"$unwind": "$codes"},
                    {"$group": {"_id": "$codes", "n": {"$sum": 1}}}, {"$sort": {"n": -1}}]
        return list(self.db.remelec_actions.aggregate(pipeline))
