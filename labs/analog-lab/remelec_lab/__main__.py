"""Local development entry point."""
import argparse

from . import create_app


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run Analog Lab locally")
    parser.add_argument("command", choices=["serve"])
    parser.add_argument("--mode", choices=["standalone", "remelec"], default="standalone")
    parser.add_argument("--port", type=int, default=5002)
    parser.add_argument("--database", help="SQLite database path for standalone mode")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    settings = {"REMELEC_MODE": args.mode, "REMELEC_PUBLIC_URL": f"http://127.0.0.1:{args.port}"}
    if args.database:
        settings["REMELEC_LOCAL_DB"] = args.database
    app = create_app(settings)
    app.run(host="127.0.0.1", port=args.port, debug=False)


if __name__ == "__main__":
    main()
