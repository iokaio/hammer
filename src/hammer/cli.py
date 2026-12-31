"""Command-line entry point."""

import argparse
import sys
import time

from .plans import format_plan, load_plan
from .providers import discover


def _positive_interval(value):
    try:
        interval = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("interval must be a positive number") from exc
    if not 0 < interval < float("inf"):
        raise argparse.ArgumentTypeError("interval must be a positive number")
    return interval


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hammer", description="Monitor AI work campaigns.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("providers", help="List supported and installed CLI tools.")
    status = commands.add_parser("status", help="Show a plan status snapshot.")
    status.add_argument("plan", help="Path to a plan JSON file.")
    monitor = commands.add_parser("monitor", help="Watch a plan status snapshot.")
    monitor.add_argument("plan", help="Path to a plan JSON file.")
    monitor.add_argument("--interval", type=_positive_interval, default=5.0, help="Refresh interval in seconds (default: 5).")
    args = parser.parse_args(argv)

    if args.command == "providers":
        for provider, path in discover():
            print(f"{provider.name}: {path if path else 'not found'}")
        print("Model discovery is not implemented yet; no model list is assumed.")
        return 0

    try:
        while True:
            print(format_plan(*load_plan(args.plan)), flush=True)
            if args.command == "status":
                return 0
            time.sleep(args.interval)
            print()
    except ValueError as exc:
        print(f"hammer: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print()
        return 0
