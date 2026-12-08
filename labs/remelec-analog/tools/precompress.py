#!/usr/bin/env python3
"""Write <file>.gz next to every text static file (served by remelec_lab/assets.py when the browser accepts gzip).

    python tools/precompress.py [remelec_lab/static]
"""
import gzip
import sys
from pathlib import Path

SUFFIXES = {".js", ".mjs", ".css", ".json", ".svg", ".html", ".txt"}


def main(argv=None):
    root = Path((argv or sys.argv[1:] or [Path(__file__).resolve().parent.parent / "remelec_lab" / "static"])[0])
    total_in = total_out = 0
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix in SUFFIXES and p.stat().st_size >= 1024:
            data = p.read_bytes()
            out = gzip.compress(data, compresslevel=9, mtime=0)
            p.with_name(p.name + ".gz").write_bytes(out)
            total_in += len(data); total_out += len(out)
    print(f"precompressed {total_in / 1e6:.1f} MB -> {total_out / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
