"""Standalone RF Lab command line interface."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .api import create_app
from .domain import abcd_to_s, analyze_load, frequency_sweep, parse_load
from .platform_adapter import CoreRegistryAdapter


def _json_print(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rf-lab", description="Standalone REMELEC RF Lab")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the standalone web interface and API")
    serve.add_argument("--host", default=os.environ.get("RF_LAB_HOST", "127.0.0.1"))
    serve.add_argument("--port", type=int, default=int(os.environ.get("RF_LAB_PORT", "8086")))
    serve.add_argument("--database", default=os.environ.get("RF_LAB_DATABASE", "rf-lab.sqlite3"))
    serve.add_argument("--docker-peer", default=os.environ.get("RF_LAB_DOCKER_PEER"),
                       help="explicit private IPv4 Docker forwarding peer; NOT authentication")

    impedance = commands.add_parser("load", help="calculate reflection coefficient and VSWR")
    impedance.add_argument("--real-ohms", type=float)
    impedance.add_argument("--imag-ohms", type=float, default=0.0)
    impedance.add_argument("--open", action="store_true", dest="open_circuit")
    impedance.add_argument("--short", action="store_true", dest="short_circuit")
    impedance.add_argument("--reference-ohms", type=float, default=50.0)

    scattering = commands.add_parser("abcd-to-s", help="convert one ABCD matrix (JSON on stdin)")
    scattering.add_argument("--reference-ohms", type=float, default=50.0)
    sweep = commands.add_parser("sweep", help="sweep a network (JSON payload on stdin)")
    core = commands.add_parser("core-check", help="check the registered manifest using Core API v1")
    core.add_argument("--core-url", required=True)
    core.add_argument("--token-file", required=True)
    core.add_argument("--laboratory-id", default="remelec-rf")
    register = commands.add_parser("core-register", help="register manifest using Core API v1")
    register.add_argument("--core-url", required=True)
    register.add_argument("--token-file", required=True)
    register.add_argument("--manifest", default=str(Path(__file__).with_name("resources") / "lab.json"))

    args = parser.parse_args(argv)
    if args.command == "serve":
        if not 1 <= args.port <= 65535:
            parser.error("--port must be in the range 1..65535")
        if args.docker_peer is not None and args.host != "0.0.0.0":
            parser.error("--docker-peer requires explicit --host 0.0.0.0")
        if args.host not in {"127.0.0.1", "::1", "localhost"} and not (
            args.host == "0.0.0.0" and args.docker_peer is not None
        ):
            parser.error("--host must be 127.0.0.1, ::1 or localhost; remote access is unsupported")
        try:
            app = create_app(database=args.database, docker_peer=args.docker_peer)
        except ValueError as error:
            parser.error(str(error))
        if args.docker_peer is not None:
            print("WARNING: Docker peer restriction is not authentication; use loopback-only port publishing.",
                  file=sys.stderr)
        app.run(host=args.host, port=args.port, threaded=True)
        return 0
    if args.command == "load":
        if sum((args.open_circuit, args.short_circuit, args.real_ohms is not None)) != 1:
            parser.error("select exactly one of --open, --short, or --real-ohms")
        load = {"kind": "open"} if args.open_circuit else (
            {"kind": "short"} if args.short_circuit else {"real": args.real_ohms, "imag": args.imag_ohms}
        )
        _json_print(analyze_load(parse_load(load), args.reference_ohms))
        return 0
    if args.command == "abcd-to-s":
        payload = json.load(sys.stdin)
        _json_print(abcd_to_s(payload["abcd"], args.reference_ohms))
        return 0
    if args.command == "sweep":
        _json_print(frequency_sweep(json.load(sys.stdin)))
        return 0
    if args.command in {"core-check", "core-register"}:
        adapter = CoreRegistryAdapter.from_token_file(args.core_url, args.token_file)
        if args.command == "core-check":
            _json_print(adapter.check_compatibility(args.laboratory_id))
        else:
            manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
            _json_print(adapter.register_manifest(manifest))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
