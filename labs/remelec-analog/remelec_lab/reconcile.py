"""Leases without a laboratory session (safety net).

A station lease normally ends in on_dispose. If a session disappears without it (a container replaced while LDE is
restarting, a lost Redis record), the adapter keeps the station leased and nobody can use it. Every minute one
process of the laboratory checks the leases: a lease whose session is no longer active in labdiscoverylib, seen so
on two consecutive checks, is disposed through the adapter (system.safe, then release; quarantine if the station
does not confirm).
"""
import logging
import threading
import time

from .adapter_client import AdapterError

LOG = logging.getLogger(__name__)
PERIOD_S = 60
LOCK_KEY = "remelec-lab:reconcile:lock"
SEEN_KEY = "remelec-lab:reconcile:orphan:{sid}"


def reconcile_once(adapter, redis_client, weblab_base):
    """One pass. Returns the session ids disposed."""
    disposed = []
    for station in adapter.stations().get("stations", []):
        lease = station.get("lease")
        if not lease:
            continue
        sid = lease["session_id"]
        seen = SEEN_KEY.format(sid=sid)
        if redis_client.exists(f"{weblab_base}:weblab:active:{sid}"):
            redis_client.delete(seen)
            continue
        if redis_client.set(seen, "1", nx=True, ex=10 * PERIOD_S):
            continue                                    # first sighting: it may be a session still starting
        try:
            out = adapter.dispose(sid)
            LOG.warning("Lease of %s held by a session that no longer exists (%s…): %s",
                        station["station_id"], sid[:8], out.get("state"))
            disposed.append(sid)
        except AdapterError as err:
            LOG.error("Could not dispose the orphaned lease of %s: %s", station["station_id"], err.message)
        redis_client.delete(seen)
    return disposed


def start(adapter, redis_client, weblab_base):
    def loop():
        while True:
            time.sleep(PERIOD_S)
            try:
                if redis_client.set(LOCK_KEY, "1", nx=True, ex=PERIOD_S - 5):
                    reconcile_once(adapter, redis_client, weblab_base)
            except Exception:                           # never let the safety net die
                LOG.exception("Lease reconciliation failed")

    t = threading.Thread(target=loop, name="remelec-reconcile", daemon=True)
    t.start()
    return t
