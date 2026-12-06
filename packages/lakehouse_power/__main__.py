import argparse
import json
import os
import sys

from lakehouse_power.components import COMPONENTS
from lakehouse_power.http import UrllibHttp
from lakehouse_power.kube import Kube
from lakehouse_power import power
from lakehouse_power.keep_awake import parse_keep_awake


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lakehouse_power", description="Spark & Trino scale-to-zero manager")
    subparsers = parser.add_subparsers(dest="command", required=True)

    parser_wake = subparsers.add_parser("wake")
    parser_wake.add_argument("component", choices=["spark", "trino"])

    parser_reap = subparsers.add_parser("reap")
    parser_reap.add_argument("component", choices=["spark", "trino", "all"])
    parser_reap.add_argument("--force", action="store_true", default=False)

    parser_status = subparsers.add_parser("status")
    parser_status.add_argument("component", choices=["spark", "trino", "all"])

    args = parser.parse_args(argv)

    if args.command == "reap" and args.component == "all" and args.force:
        sys.stderr.write("ERROR: --force is not supported for 'all' (spec §4.3)\n")
        return 2

    power_enabled = os.environ.get("LAKEHOUSE_POWER_ENABLED") == "1"

    if args.command in ("wake", "reap") and not power_enabled:
        print("lakehouse_power disabled (LAKEHOUSE_POWER_ENABLED != 1)")
        return 0

    kube = Kube()
    http = UrllibHttp()

    if args.command == "wake":
        timeout_s = int(os.environ.get("WAKE_TIMEOUT_SECONDS", "300"))
        try:
            power.wake(args.component, kube, http, timeout_s=timeout_s)
            return 0
        except power.WakeTimeout as e:
            sys.stderr.write(f"ERROR: {e}\n")
            return 1

    if args.command == "reap":
        idle_minutes = int(os.environ.get("IDLE_MINUTES", "20"))
        targets = ["spark", "trino"] if args.component == "all" else [args.component]
        windows = parse_keep_awake(os.environ.get("KEEP_AWAKE", ""))

        has_error = False
        for comp in targets:
            try:
                result = power.reap(comp, kube, http, idle_minutes=idle_minutes, force=args.force,
                                    keep_awake=windows.get(comp))
                print(f"{comp}: {result}")
            except Exception as e:
                sys.stderr.write(f"{comp}: error: {e}\n")
                has_error = True
        return 1 if has_error else 0

    if args.command == "status":
        idle_minutes = int(os.environ.get("IDLE_MINUTES", "20"))
        targets = ["spark", "trino"] if args.component == "all" else [args.component]
        windows = parse_keep_awake(os.environ.get("KEEP_AWAKE", ""))

        res = {}
        for comp in targets:
            res[comp] = power.status(comp, kube, http, idle_minutes=idle_minutes, keep_awake=windows.get(comp))

        if args.component != "all":
            print(json.dumps(res[args.component], indent=2))
        else:
            print(json.dumps(res, indent=2))
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
