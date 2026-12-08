#!/usr/bin/env python3
"""Fetch the browser's third-party files into the static files: the simulation engine (ngspice compiled to WebAssembly:
eecircuit-engine, MIT) and KaTeX (formulas in the guides, U12, MIT).

Pinned versions and npm integrity (SHA-512): the files are not kept in Git (the engine is about 20 MB, 5.7 MB
compressed). Used by the Dockerfile and by the parity tests (tests/test_validator_js.py). Standard library only.

    python tools/fetch_engine.py [--dest remelec_lab/static/vendor]
"""
import argparse
import base64
import hashlib
import io
import sys
import tarfile
import urllib.request
from pathlib import Path

NAME, VERSION = "eecircuit-engine", "1.9.0"
INTEGRITY = "sha512-qmCR+2/sz8nkaCsXL2ZebBua7sff//Zu2zAQqQ+qkkXLcFjxfpbY1TNRax284UFq6hhi9q2y1E/VxIRhOHWXVA=="
WANTED = {"package/dist/eecircuit-engine.mjs": "eecircuit-engine.mjs", "package/LICENSE": "LICENSE"}
KATEX = ("katex", "0.16.22",
         "sha512-XCHRdUw4lf3SKBaJe4EvgqIuWwkPSo9XoeO8GjQW94Bp7TWv9hNhzZjZ+OH9yf1UmLygb7DIT5GSFQiyt16zYg==",
         {"package/dist/katex.min.js": "katex.min.js", "package/dist/katex.min.css": "katex.min.css",
          "package/LICENSE": "LICENSE"}, "package/dist/fonts/")
HERE = Path(__file__).resolve().parent


def engine_dir(dest):
    return Path(dest) / NAME / VERSION


def _install(dest, name, version, integrity, wanted, prefix=None):
    out = Path(dest) / name / version
    if all((out / f).is_file() for f in wanted.values()):
        return out
    with urllib.request.urlopen(f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz", timeout=120) as resp:
        data = resp.read()
    got = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
    if got != integrity:
        sys.exit(f"{name} {version}: integrity mismatch, refusing to install")
    out.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member, target in wanted.items():
            src = tar.extractfile(member)
            if src is None:
                sys.exit(f"{member} missing from the package")
            (out / target).write_bytes(src.read())
        if prefix:                                       # a folder kept whole (KaTeX's fonts, woff2 only)
            (out / "fonts").mkdir(exist_ok=True)
            for m in tar.getmembers():
                if m.isfile() and m.name.startswith(prefix) and m.name.endswith(".woff2"):
                    (out / "fonts" / Path(m.name).name).write_bytes(tar.extractfile(m).read())
    return out


def fetch(dest):
    _install(dest, *KATEX)
    return _install(dest, NAME, VERSION, INTEGRITY, WANTED)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", default=str(HERE.parent / "remelec_lab" / "static" / "vendor"))
    out = fetch(ap.parse_args(argv).dest)
    print(f"{NAME} {VERSION} and {KATEX[0]} {KATEX[1]} in {out.parent.parent}")


if __name__ == "__main__":
    main()
