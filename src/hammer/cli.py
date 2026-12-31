"""Command-line entry point."""

import argparse
import platform
import sys
import time

from . import __version__, launch, providers, skills
from .compat import MINIMUM_PYTHON, python_problem
from .plans import format_plan, load_plan


def _positive_interval(value):
    try:
        interval = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("interval must be a positive number") from exc
    if not 0 < interval < float("inf"):
        raise argparse.ArgumentTypeError("interval must be a positive number")
    return interval


def _add_destination(parser):
    parser.add_argument("--provider", choices=[item.key for item in providers.PROVIDERS], help="Use this provider's skill directory.")
    parser.add_argument("--scope", choices=("user", "project"), default="user", help="Personal skills (default) or one project's skills.")
    parser.add_argument("--project", help="Project directory for --scope project (default: the current directory).")
    parser.add_argument("--dest", help="Skill directory to use instead of a provider's.")


def _parser():
    parser = argparse.ArgumentParser(prog="hammer", description="Run and monitor coordinated AI work campaigns.")
    parser.add_argument("--version", action="version", version=f"hammer {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("doctor", help="Check this machine: Python, AI tools and installed skills.")
    listing = commands.add_parser("providers", help="List supported and installed AI tools.")
    listing.add_argument("--probe", action="store_true", help="Run each installed tool to read its version and capabilities.")

    skill = commands.add_parser("skills", help="List, install, verify or remove the bundled skills.")
    actions = skill.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="List the skills carried in this copy of hammer.")
    install = actions.add_parser("install", help="Copy bundled skills into a skill directory.")
    install.add_argument("names", nargs="*", help="Skills to install (default: all).")
    install.add_argument("--force", action="store_true", help="Replace a skill hammer did not install or that was changed.")
    _add_destination(install)
    verify = actions.add_parser("verify", help="Check the skills hammer installed in a skill directory.")
    _add_destination(verify)
    uninstall = actions.add_parser("uninstall", help="Remove skills hammer installed from a skill directory.")
    uninstall.add_argument("names", nargs="*", help="Skills to remove (default: all hammer installed).")
    uninstall.add_argument("--force", action="store_true", help="Remove a skill that was changed after installation.")
    _add_destination(uninstall)

    status = commands.add_parser("status", help="Show a plan status snapshot.")
    status.add_argument("plan", help="Path to a plan JSON file.")
    monitor = commands.add_parser("monitor", help="Watch a plan status snapshot.")
    monitor.add_argument("plan", help="Path to a plan JSON file.")
    monitor.add_argument("--interval", type=_positive_interval, default=5.0, help="Refresh interval in seconds (default: 5).")
    return parser


def _providers(args):
    if not args.probe:
        for item, path in providers.discover():
            print(f"{item.name}: {path if path else 'not found'}")
        print("Model discovery is not implemented yet; no model list is assumed.")
        return 0
    for item in providers.PROVIDERS:
        _print_probe(providers.probe(item))
    return 0


def _print_probe(result):
    item = result.provider
    if not result.path:
        print(f"{item.name}: not found")
        return
    print(f"{item.name}: {result.path}")
    print(f"  version: {result.version_text or 'not reported'} ({result.standing})")
    for problem in result.problems:
        print(f"  problem: {problem}")
    if result.missing:
        print(f"  headless turns: not available; the help text does not document {', '.join(result.missing)}")
    elif result.problems:
        print("  headless turns: not established; the probe did not complete")
    elif launch.implemented(item.key):
        print(f"  headless turns: ready{f' (unverified: {item.unverified})' if item.unverified else ''}")
    else:
        print("  headless turns: documented by the tool; hammer cannot launch this provider yet")
    absent = [name for name, present in result.capabilities.items() if not present and name not in item.required]
    if absent:
        print(f"  not documented: {', '.join(absent)}")


def _doctor():
    print(f"hammer {__version__}")
    problem = python_problem()
    minimum = ".".join(str(part) for part in MINIMUM_PYTHON)
    print(f"Python {platform.python_version()}: {problem or f'supported ({minimum} or later)'}")
    print(f"Platform: {platform.platform()}")

    print("\nAI tools")
    results = [providers.probe(item) for item in providers.PROVIDERS]
    for result in results:
        _print_probe(result)
    launchable = [result for result in results if result.ready and launch.implemented(result.provider.key)]

    print("\nSkills")
    bundle = skills.bundled()
    print(f"  bundled: {', '.join(skill.name for skill in bundle)}")
    for result in results:
        if not result.path:
            continue
        try:
            directory = skills.destination(result.provider.key, "user")
            installed = skills.verify(directory)
        except skills.SkillError as exc:
            print(f"  {result.provider.name}: {exc}")
            continue
        intact = sum(1 for outcome in installed if outcome.status == "intact")
        print(f"  {result.provider.name} personal skills in {directory}: {intact} of {len(bundle)} installed by hammer")
        for outcome in installed:
            if outcome.status != "intact" or outcome.detail:
                print(f"    {outcome.name}: {outcome.status}{f' ({outcome.detail})' if outcome.detail else ''}")

    print()
    if problem:
        print("Not ready: this Python is too old.")
        return 1
    if not launchable:
        print("Not ready: no installed AI tool can run headless turns through hammer.")
        return 1
    names = [f"{result.provider.name}{' (unverified)' if result.provider.unverified else ''}" for result in launchable]
    print(f"Ready to launch turns with: {', '.join(names)}.")
    return 0


def _skill_directory(args):
    if args.dest:
        return args.dest
    if not args.provider:
        raise skills.SkillError("name a skill directory with --provider or --dest")
    return skills.destination(args.provider, args.scope, args.project)


def _report(outcomes, directory, empty):
    if not outcomes:
        print(empty)
    for outcome in outcomes:
        print(f"{outcome.name}: {outcome.status}{f' ({outcome.detail})' if outcome.detail else ''}")
    failed = [outcome for outcome in outcomes if outcome.status in ("conflict", "changed", "missing")]
    if any(outcome.status == "conflict" for outcome in failed):
        print(f"Nothing was changed in {directory}.", file=sys.stderr)
    return 1 if failed else 0


def _skills(args):
    if args.action == "list":
        for skill in skills.bundled():
            print(f"{skill.name} ({skill.origin}): {skill.description}")
        return 0
    directory = _skill_directory(args)
    if args.action == "install":
        return _report(skills.install(skills.select(args.names), directory, args.force), directory, "No skills to install.")
    if args.action == "verify":
        return _report(skills.verify(directory), directory, f"hammer has installed no skills in {directory}.")
    return _report(skills.uninstall(directory, args.names, args.force), directory, f"hammer has installed no skills in {directory}.")


def main(argv=None):
    args = _parser().parse_args(argv)

    if args.command == "doctor":
        return _doctor()
    if args.command == "providers":
        return _providers(args)
    if args.command == "skills":
        try:
            return _skills(args)
        except skills.SkillError as exc:
            print(f"hammer: {exc}", file=sys.stderr)
            return 1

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
