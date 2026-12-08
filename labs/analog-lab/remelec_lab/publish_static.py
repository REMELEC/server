"""Publish the static files for Caddy to serve: <dest>/<build id>/... (same id as the URLs the pages use).

Run before gunicorn starts (Dockerfile). Caddy serves /lab/static/* from the shared volume, asynchronously and with the
precompressed .gz files, so the 5.7 MB engine never holds one of the application's threads. The two previous builds
are kept, for pages still open across a deployment.

    python -m remelec_lab.publish_static /srv/static
"""
import os
import shutil
import sys
from pathlib import Path

from .assets import build_id

HERE = Path(__file__).resolve().parent
KEEP_PREVIOUS = 2


def publish(dest, static_dir=HERE / "static"):
    dest = Path(dest)
    bid = build_id(static_dir)
    target = dest / bid
    if not target.is_dir():
        tmp = dest / f".{bid}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(static_dir, tmp)
        tmp.rename(target)                     # appears complete or not at all
    os.utime(target, None)
    others = sorted((p for p in dest.iterdir() if p.is_dir() and p.name != bid and not p.name.startswith(".")),
                    key=lambda p: p.stat().st_mtime, reverse=True)
    for old in others[KEEP_PREVIOUS:]:
        shutil.rmtree(old, ignore_errors=True)
    return bid


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print("static build", publish(sys.argv[1]), "published")
