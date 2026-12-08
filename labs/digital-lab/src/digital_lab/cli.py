"""Standalone service and offline circuit commands."""

import argparse
import json
import os
from pathlib import Path
import sys

from .api import create_app
from .circuit import (
    CircuitFormatError,
    CircuitValidationError,
    evaluate,
    logic_analyzer,
    parse_circuit,
    truth_table,
    validate_circuit,
)
from .core_adapter import CoreRegistryClient, CoreRegistryError


def _read_circuit(filename):
    try:
        circuit = json.loads(Path(filename).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"No se pudo leer el circuito JSON: {error}") from error
    return parse_circuit(circuit)


def _print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def _database_path(args):
    if args.database:
        return args.database
    if os.environ.get("DIGITAL_LAB_DATABASE"):
        return os.environ["DIGITAL_LAB_DATABASE"]
    return str(Path.home() / ".local" / "share" / "remelec-digital-lab" / "digital-lab.sqlite3")


def _core_client(args):
    url = args.url or os.environ.get("REMELEC_CORE_API_URL")
    token_file = args.token_file or os.environ.get("REMELEC_CORE_TOKEN_FILE")
    token = os.environ.get("REMELEC_CORE_TOKEN")
    if not url:
        raise ValueError("Configura REMELEC_CORE_API_URL o indica --url.")
    return CoreRegistryClient(url, token=token, token_file=token_file)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="digital-lab", description="REMELEC Digital Lab standalone")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="Iniciar la interfaz web y API local")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8060)
    serve.add_argument("--database", help="Ruta SQLite (también DIGITAL_LAB_DATABASE)")

    for name in ("validate", "truth-table", "analyze"):
        item = commands.add_parser(name, help=f"Ejecutar {name} sobre un circuito JSON")
        item.add_argument("circuit")
        if name == "analyze":
            item.add_argument("--samples", type=int, default=16)

    simulate = commands.add_parser("simulate", help="Simular un circuito JSON")
    simulate.add_argument("circuit")
    simulate.add_argument("--inputs", default="{}", help="JSON de node_id: boolean")

    for name in ("core-register", "core-compatibility"):
        item = commands.add_parser(name, help="Usar el adaptador autenticado del registro REMELEC Core")
        item.add_argument("--url", help="URL Core, debe terminar en /api/v1")
        item.add_argument("--token-file", help="Archivo del bearer JWT emitido por Core")

    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            if not 1 <= args.port <= 65535:
                raise ValueError("El puerto debe estar entre 1 y 65535.")
            app = create_app({"DIGITAL_LAB_DATABASE": _database_path(args)})
            app.run(host=args.host, port=args.port, threaded=True)
            return 0

        if args.command in {"core-register", "core-compatibility"}:
            client = _core_client(args)
            response = client.register() if args.command == "core-register" else client.compatibility()
            _print_json(response)
            return 0

        circuit = _read_circuit(args.circuit)
        if args.command == "validate":
            report = validate_circuit(circuit)
            _print_json(report)
            return 0 if report["valid"] else 1
        if args.command == "simulate":
            values = json.loads(args.inputs)
            _print_json(evaluate(circuit, values))
            return 0
        if args.command == "truth-table":
            _print_json(truth_table(circuit))
            return 0
        if args.command == "analyze":
            _print_json(logic_analyzer(circuit, args.samples))
            return 0
    except (ValueError, CircuitFormatError, CircuitValidationError, CoreRegistryError,
            json.JSONDecodeError) as error:
        print(str(error), file=sys.stderr)
        if isinstance(error, CircuitValidationError):
            _print_json({"valid": False, "issues": error.issues})
        elif isinstance(error, CoreRegistryError):
            _print_json({"status": error.status, "response": error.payload})
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
