"""Command-line entry point."""

import argparse
import platform
import sys
import time
from pathlib import Path

from . import __version__, engine, launch, providers, skills, store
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


def _positive_number(value):
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive number") from exc
    if not 0 < number < float("inf"):
        raise argparse.ArgumentTypeError("must be a positive number")
    return number


def _positive_count(value):
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a whole number of at least 1") from exc
    if number < 1:
        raise argparse.ArgumentTypeError("must be a whole number of at least 1")
    return number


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

    config = commands.add_parser("config", help="Create or show the configuration: each tool's model and the profiles.")
    actions = config.add_subparsers(dest="action", required=True)
    actions.add_parser("init", help="Write a new config.toml in the hammer home for you to fill in.")
    shown = actions.add_parser("show", help="Show the model set for each tool and the profiles.")
    shown.add_argument("campaign", nargs="?", help="Include this campaign's own config.toml.")

    campaign = commands.add_parser("campaign", help="Create, list or inspect campaigns.")
    actions = campaign.add_subparsers(dest="action", required=True)
    new = actions.add_parser("new", help="Create a campaign for a workspace directory.")
    new.add_argument("name", help="Campaign name: lower-case words joined by hyphens.")
    new.add_argument("--workspace", default=".", help="Directory the agents work in (default: the current directory).")
    new.add_argument("--time-limit", type=_positive_number, default=store.DEFAULT_TIME_LIMIT_MINUTES, metavar="MINUTES", help="Longest a turn may run (default: 120).")
    new.add_argument("--concurrency", type=_positive_count, default=store.DEFAULT_CONCURRENCY, help="Most turns running at once (default: 4).")
    new.add_argument("--allow-all-tools", action="store_true", help="Let turns use every tool without confirmation.")
    new.add_argument("--renew-turns", type=_positive_count, default=store.DEFAULT_RENEW_AFTER_TURNS, metavar="N", help="Give an agent a fresh session after this many turns (default: 40).")
    new.add_argument("--renew-compactions", type=_positive_count, default=store.DEFAULT_RENEW_AFTER_COMPACTIONS, metavar="N", help="Or after its tool compacted the session this many times (default: 3).")
    actions.add_parser("list", help="List the campaigns in the hammer home.")
    shown = actions.add_parser("status", help="Show each agent's profile, status, turn count and block reason.")
    shown.add_argument("campaign", help="Campaign name.")

    agent = commands.add_parser("agent", help="Add an agent, queue input for it, or act on a blocked one.")
    actions = agent.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add", help="Add an agent to a campaign.")
    add.add_argument("campaign", help="Campaign name.")
    add.add_argument("name", help="Agent name: lower-case words joined by hyphens.")
    add.add_argument("--profile", required=True, help="Profile from config.toml that names the agent's tool and model.")
    send = actions.add_parser("send", help="Queue input for an agent's next turn.")
    send.add_argument("campaign", help="Campaign name.")
    send.add_argument("name", help="Agent name.")
    send.add_argument("text", nargs="?", help="The input. Use --file for anything longer than a line.")
    send.add_argument("--file", help="Read the input from this UTF-8 file.")
    retry = actions.add_parser("retry", help="Deliver a blocked agent's unfinished input again in a new turn.")
    retry.add_argument("campaign", help="Campaign name.")
    retry.add_argument("name", help="Agent name.")
    retry.add_argument("--new-session", action="store_true", help="Start a fresh session instead of continuing the recorded one.")
    release = actions.add_parser("release", help="Clear a blocked agent without delivering its unfinished input again.")
    release.add_argument("campaign", help="Campaign name.")
    release.add_argument("name", help="Agent name.")
    renew = actions.add_parser("renew", help="Start the agent's next turn in a fresh session built from its records.")
    renew.add_argument("campaign", help="Campaign name.")
    renew.add_argument("name", help="Agent name.")
    note = actions.add_parser("note", help="Record a decision and its reason in the agent's ledger, which every fresh session is given.")
    note.add_argument("campaign", help="Campaign name.")
    note.add_argument("name", help="Agent name.")
    note.add_argument("text", nargs="?", help="The note. Use --file for anything longer than a line.")
    note.add_argument("--file", help="Read the note from this UTF-8 file.")

    run = commands.add_parser("run", help="Run a campaign's agents through their turns.")
    run.add_argument("campaign", help="Campaign name.")
    run.add_argument("--watch", action="store_true", help="Keep running and wait for new input until interrupted.")

    status = commands.add_parser("status", help="Show a plan status snapshot.")
    status.add_argument("plan", help="Path to a plan JSON file.")
    monitor = commands.add_parser("monitor", help="Watch a plan status snapshot.")
    monitor.add_argument("plan", help="Path to a plan JSON file.")
    monitor.add_argument("--interval", type=_positive_interval, default=5.0, help="Refresh interval in seconds (default: 5).")
    return parser


def _providers(args):
    if not args.probe:
        for item, path in providers.discover():
            print(f"{item.name}: {path if path else 'not found'}{f' (unverified: {item.unverified})' if path and item.unverified else ''}")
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


def _print_status(campaign):
    agents = store.agents(campaign)
    print(f"Campaign {campaign.name}: workspace {campaign.workspace}")
    if not agents:
        print("  no agents")
    for agent in agents:
        sessions = len(agent.get("sessions") or [])
        session = f", {agent.get('session_turns', 0)} in session {sessions}" if sessions > 1 else ""
        print(f"  {agent['name']}: {store.status(campaign, agent)}, profile {agent['profile']}, {agent['turns']} turn{'' if agent['turns'] == 1 else 's'}{session}")
        if agent["blocked"]:
            print(f"    turn {agent['blocked']['turn']} {agent['blocked']['outcome']}: {agent['blocked']['reason']}")


def _config(args):
    home = store.home()
    if args.action == "init":
        path = store.create_configuration(home)
        print(f"Wrote {path}")
        print("Open it in a text editor and set a model for each AI tool you use.")
        return 0
    files = store.configuration_files(home, store.open_campaign(home, args.campaign) if args.campaign else None)
    models, profiles = store.read_configuration(files)
    print(f"Configuration: {' and '.join(str(path) for path in files)}")
    print("Models")
    for item in providers.PROVIDERS:
        print(f"  {item.key}: {models.get(item.key) or 'not set'}")
    print("Profiles")
    if not profiles:
        print("  none defined")
    for name in sorted(profiles):
        try:
            found = store.settle(files, name)
            print(f"  {name}: {found.provider}, model {found.model}{f', effort {found.effort}' if found.effort else ''}")
        except store.StoreError as exc:
            print(f"  {name}: cannot be used: {exc}")
    return 0


def _campaign(args):
    home = store.home()
    if args.action == "new":
        campaign = store.create_campaign(
            home, args.name, args.workspace, args.time_limit, args.concurrency, args.allow_all_tools, args.renew_turns, args.renew_compactions
        )
        print(f"Created campaign {campaign.name} in {campaign.directory}")
        print(f"Define profiles in {home / 'config.toml'} or {campaign.directory / 'config.toml'}")
        return 0
    if args.action == "list":
        names = store.campaigns(home)
        print("\n".join(names) if names else f"No campaigns in {home}.")
        return 0
    _print_status(store.open_campaign(home, args.campaign))
    return 0


def _agent(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    if args.action == "add":
        store.add_agent(campaign, args.name, args.profile)
        print(f"Added agent {args.name} with profile {args.profile}")
    elif args.action in ("send", "note"):
        if bool(args.text) == bool(args.file):
            raise store.StoreError("give the text or name it with --file, not both")
        try:
            text = Path(args.file).read_text(encoding="utf-8") if args.file else args.text
        except (OSError, UnicodeDecodeError) as exc:
            raise store.StoreError(f"{args.file} cannot be read as UTF-8 text: {exc}") from exc
        if args.action == "note":
            store.note(campaign, args.name, text)
            print(f"Recorded in the ledger of {args.name}")
        else:
            number = store.queue(campaign, args.name, text)
            print(f"Queued input {store.ordinal(number)} for {args.name}")
    elif args.action == "renew":
        store.renew(campaign, args.name)
        print(f"{args.name} will start its next turn in a fresh session built from its records")
    elif args.action == "retry":
        store.retry(campaign, args.name, args.new_session)
        print(f"{args.name} will receive its unfinished input again in a new turn")
    else:
        store.release(campaign, args.name)
        print(f"{args.name} is no longer blocked; its unfinished input was not queued again")
    return 0


def _run(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    blocked = engine.Engine(campaign).run(watch=args.watch)
    print()
    _print_status(campaign)
    return 1 if blocked else 0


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
    if args.command in ("config", "campaign", "agent", "run"):
        try:
            return {"config": _config, "campaign": _campaign, "agent": _agent, "run": _run}[args.command](args)
        except (store.StoreError, engine.EngineError) as exc:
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
