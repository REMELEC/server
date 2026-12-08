"""Static files for many students: versioned URLs, cached for a year, served precompressed.

The URL carries a build id (a hash of the static files), so a browser keeps every file until a deployment changes it,
and the browser simulation engine (about 20 MB, 5.7 MB compressed) is downloaded once per student, not per session.
JavaScript modules import each other with relative paths, which inherit the versioned prefix.

When a request accepts gzip and "<file>.gz" exists (written at build time, tools/precompress.py), that is sent with
Content-Encoding: gzip; Caddy does not compress it again.
"""
import hashlib
import mimetypes
from pathlib import Path

from flask import request, send_from_directory

ONE_YEAR = 365 * 24 * 3600
TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".json": "application/json",
         ".svg": "image/svg+xml", ".png": "image/png", ".html": "text/html"}


def build_id(static_dir):
    h = hashlib.sha256()
    for p in sorted(Path(static_dir).rglob("*")):
        if p.is_file() and p.suffix != ".gz":
            h.update(str(p.relative_to(static_dir)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()[:12]


def static_view(static_dir):
    """The view for Flask's "static" endpoint (created with static_url_path=/static/<build id>)."""
    static_dir = Path(static_dir)

    def static(filename):
        path = static_dir / filename
        mimetype = TYPES.get(path.suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        gz = path.with_name(path.name + ".gz")
        if "gzip" in request.headers.get("Accept-Encoding", "") and gz.is_file():
            resp = send_from_directory(static_dir, filename + ".gz", mimetype=mimetype, max_age=ONE_YEAR)
            resp.headers["Content-Encoding"] = "gzip"
        else:
            resp = send_from_directory(static_dir, filename, mimetype=mimetype, max_age=ONE_YEAR)
        resp.headers["Cache-Control"] = f"public, max-age={ONE_YEAR}, immutable"
        resp.headers["Vary"] = "Accept-Encoding"
        return resp
    return static
