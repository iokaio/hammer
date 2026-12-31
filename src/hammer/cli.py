"""Command-line entry point."""

import argparse
import platform
import sys
import time
from pathlib import Path

from . import __version__, engine, launch, providers, skills, store, view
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


def _add_view_options(parser):
    parser.add_argument("--port", type=_port, default=0, help="Port for the browser view on this machine (default: any free port).")
    parser.add_argument("--no-browser", action="store_true", help="Print the view's address without opening a browser.")


def _port(value):
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a port number from 1 to 65535") from exc
    if not 0 < port < 65536:
        raise argparse.ArgumentTypeError("must be a port number from 1 to 65535")
    return port


FIRST_RUN = """\
a first run:
  hammer doctor                                  check Python, the AI tools and the skills
  hammer config init                             write config.toml; set the tool and model of each role in it
  hammer campaign new NAME --workspace DIR       create a campaign for a directory
  hammer agent add NAME AGENT --role coordinator add an agent with a role
  hammer agent send NAME AGENT "what to do"      queue input for its next turn
  hammer run NAME --view                         run the turns and open the campaign in your browser

Every command explains itself: hammer COMMAND --help, and hammer COMMAND ACTION --help.
"""


def _add(group, name, text):
    """Add a command or action that says what it does in its own help as well as in the list above it."""
    return group.add_parser(name, help=text, description=text)


def _parser():
    parser = argparse.ArgumentParser(
        prog="hammer",
        description="Run AI agents turn by turn on this machine, record every turn, and watch and steer them.",
        epilog=FIRST_RUN,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"hammer {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    _add(commands, "doctor", "Check this machine: Python, AI tools and installed skills.")
    listing = _add(commands, "providers", "List supported and installed AI tools.")
    listing.add_argument("--probe", action="store_true", help="Run each installed tool to read its version and capabilities.")

    skill = _add(commands, "skills", "List, install, verify or remove the bundled skills.")
    actions = skill.add_subparsers(dest="action", required=True)
    _add(actions, "list", "List the skills carried in this copy of hammer.")
    install = _add(actions, "install", "Copy bundled skills into a skill directory.")
    install.add_argument("names", nargs="*", help="Skills to install (default: all).")
    install.add_argument("--force", action="store_true", help="Replace a skill hammer did not install or that was changed.")
    _add_destination(install)
    verify = _add(actions, "verify", "Check the skills hammer installed in a skill directory.")
    _add_destination(verify)
    uninstall = _add(actions, "uninstall", "Remove skills hammer installed from a skill directory.")
    uninstall.add_argument("names", nargs="*", help="Skills to remove (default: all hammer installed).")
    uninstall.add_argument("--force", action="store_true", help="Remove a skill that was changed after installation.")
    _add_destination(uninstall)

    config = _add(commands, "config", "Create, show or change the configuration: the tool and model of each role.")
    actions = config.add_subparsers(dest="action", required=True)
    _add(actions, "init", "Write a new config.toml in the hammer home for you to fill in.")
    shown = _add(actions, "show", "Show the tool and model each role, pair set and profile uses.")
    shown.add_argument("campaign", nargs="?", help="Include this campaign's own config.toml.")
    setting = _add(actions, "set", "Set one value, for example roles.coordinator.model, keeping the file's comments.")
    setting.add_argument("key", help="defaults.provider, models.TOOL, roles.ROLE.KEY, pairs.SET.writer.KEY, pairs.SET.reviewer.KEY or profiles.NAME.KEY; KEY is provider, model or effort.")
    setting.add_argument("value", help="The tool, model or effort.")
    setting.add_argument("--campaign", help="Change this campaign's own config.toml instead of the one in the hammer home.")
    unset = _add(actions, "unset", "Remove one value, so that what it falls back on applies.")
    unset.add_argument("key", help="The setting to remove, named as for set.")
    unset.add_argument("--campaign", help="Change this campaign's own config.toml instead of the one in the hammer home.")

    campaign = _add(commands, "campaign", "Create, list or inspect campaigns.")
    actions = campaign.add_subparsers(dest="action", required=True)
    new = _add(actions, "new", "Create a campaign for a workspace directory.")
    new.add_argument("name", help="Campaign name: lower-case words joined by hyphens.")
    new.add_argument("--workspace", default=".", help="Directory the agents work in (default: the current directory).")
    new.add_argument("--time-limit", type=_positive_number, default=store.DEFAULT_TIME_LIMIT_MINUTES, metavar="MINUTES", help="Longest a turn may run (default: 120).")
    new.add_argument("--concurrency", type=_positive_count, default=store.DEFAULT_CONCURRENCY, help="Most turns running at once (default: 4).")
    new.add_argument("--allow-all-tools", action="store_true", help="Let turns use every tool without confirmation.")
    new.add_argument("--renew-turns", type=_positive_count, default=store.DEFAULT_RENEW_AFTER_TURNS, metavar="N", help="Give an agent a fresh session after this many turns (default: 40).")
    new.add_argument("--renew-compactions", type=_positive_count, default=store.DEFAULT_RENEW_AFTER_COMPACTIONS, metavar="N", help="Or after its tool compacted the session this many times (default: 3).")
    _add(actions, "list", "List the campaigns in the hammer home.")
    shown = _add(actions, "status", "Show each agent's status, role, turn count and block reason, and whether an engine is running.")
    shown.add_argument("campaign", help="Campaign name.")

    agent = _add(commands, "agent", "Add an agent, queue input for it, and steer it: stop, retry, release, renew or note.")
    actions = agent.add_subparsers(dest="action", required=True)
    add = _add(actions, "add", "Add an agent to a campaign.")
    add.add_argument("campaign", help="Campaign name.")
    add.add_argument("name", help="Agent name: lower-case words joined by hyphens.")
    chosen = add.add_mutually_exclusive_group(required=True)
    chosen.add_argument("--role", choices=store.ALL_ROLES, help="The agent's role; config.toml sets each role's tool and model.")
    chosen.add_argument("--profile", help="Or a profile from config.toml that names a tool and model.")
    add.add_argument("--set", dest="pair_set", metavar="NAME", help=f"Pair set of a peer-writer or peer-reviewer (default: {store.DEFAULT_SET}).")
    send = _add(actions, "send", "Queue input for an agent's next turn.")
    send.add_argument("campaign", help="Campaign name.")
    send.add_argument("name", help="Agent name.")
    send.add_argument("text", nargs="?", help="The input. Use --file for anything longer than a line.")
    send.add_argument("--file", help="Read the input from this UTF-8 file.")
    retry = _add(actions, "retry", "Deliver a blocked agent's unfinished input again in a new turn.")
    retry.add_argument("campaign", help="Campaign name.")
    retry.add_argument("name", help="Agent name.")
    retry.add_argument("--new-session", action="store_true", help="Start a fresh session instead of continuing the recorded one.")
    release = _add(actions, "release", "Clear a blocked agent without delivering its unfinished input again.")
    release.add_argument("campaign", help="Campaign name.")
    release.add_argument("name", help="Agent name.")
    renew = _add(actions, "renew", "Start the agent's next turn in a fresh session built from its records.")
    renew.add_argument("campaign", help="Campaign name.")
    renew.add_argument("name", help="Agent name.")
    stop = _add(actions, "stop", "End the agent's running turn; the agent is then blocked until you retry or release it.")
    stop.add_argument("campaign", help="Campaign name.")
    stop.add_argument("name", help="Agent name.")
    stop.add_argument("--turn", type=_positive_count, metavar="N", help="Stop only if this is the turn that is running, so a turn that started meanwhile is left alone.")
    note = _add(actions, "note", "Record a decision and its reason in the agent's ledger, which every fresh session is given.")
    note.add_argument("campaign", help="Campaign name.")
    note.add_argument("name", help="Agent name.")
    note.add_argument("text", nargs="?", help="The note. Use --file for anything longer than a line.")
    note.add_argument("--file", help="Read the note from this UTF-8 file.")

    run = _add(commands, "run", "Run a campaign's agents through their turns.")
    run.add_argument("campaign", help="Campaign name.")
    run.add_argument("--watch", action="store_true", help="Keep running and wait for new input until interrupted.")
    run.add_argument("--view", action="store_true", help="Also open the browser view of this campaign; implies --watch.")
    _add_view_options(run)

    viewing = _add(commands, "view", "Watch a campaign and steer its agents from a page in your browser.")
    viewing.add_argument("campaign", help="Campaign name.")
    _add_view_options(viewing)

    status = _add(commands, "status", "Show a plan status snapshot.")
    status.add_argument("plan", help="Path to a plan JSON file.")
    monitor = _add(commands, "monitor", "Watch a plan status snapshot.")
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
        print(f"  {agent['name']}: {store.status(campaign, agent)}, {store.assigned(agent)}, {agent['turns']} turn{'' if agent['turns'] == 1 else 's'}{session}")
        if agent["blocked"]:
            print(f"    turn {agent['blocked']['turn']} {agent['blocked']['outcome']}: {agent['blocked']['reason']}")


def _engine_note(campaign):
    """Say whether an engine is running the campaign and what that means for what the status shows."""
    holder = engine.holder(campaign)
    if holder and holder["running"]:
        return f"An engine is running this campaign: process {holder['pid']}."
    if holder and not holder["here"]:
        return f"The campaign's engine record names process {holder['pid']} on {holder['host']}; whether it still runs cannot be told from this machine."
    agents = store.agents(campaign)
    if any(agent["status"] == "running" for agent in agents):
        return (
            f"No engine is running this campaign. A turn shown as running was cut off when its engine stopped: "
            f"hammer run {campaign.name} records it as interrupted, and hammer agent retry then gives the agent its input again."
        )
    if any(store.inbox(campaign, agent["name"]) for agent in agents):
        return f"No engine is running this campaign. Queued input waits until you start one: hammer run {campaign.name}"
    return "No engine is running this campaign."


def _chosen(found):
    return f"{found.provider}, model {found.model}{f', effort {found.effort}' if found.effort else ''}"


def _config(args):
    home = store.home()
    if args.action == "init":
        path = store.create_configuration(home)
        print(f"Wrote {path}")
        print("Open it in a text editor and set the default tool, a model for it, and a model for each role that should differ.")
        return 0
    campaign = store.open_campaign(home, args.campaign) if args.campaign else None
    files = store.configuration_files(home, campaign)
    if args.action in ("set", "unset"):
        value = args.value if args.action == "set" else None
        path = store.set_values(files[-1], {args.key: value})
        print(f"{'Set' if value is not None else 'Removed'} {args.key} in {path}. It applies from each agent's next turn.")
        return 0
    found = store.configuration(files)
    print(f"Configuration: {' and '.join(str(path) for path in files)}")
    print(f"Default tool: {found.default_provider or 'not set'}")
    print("Models")
    for item in providers.PROVIDERS:
        print(f"  {item.key}: {found.models.get(item.key) or 'not set'}")
    print("Roles")
    for role, set_name in store.role_slots(found):
        try:
            print(f"  {store.role_label(role, set_name)}: {_chosen(store.settle_role(files, role, set_name))}")
        except store.StoreError as exc:
            print(f"  {store.role_label(role, set_name)}: cannot be used: {exc}")
    print("Profiles")
    if not found.profiles:
        print("  none defined")
    for name in sorted(found.profiles):
        try:
            print(f"  {name}: {_chosen(store.settle(files, name))}")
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
        print(f"Set the tool and model of each role in {home / 'config.toml'} or {campaign.directory / 'config.toml'}")
        return 0
    if args.action == "list":
        names = store.campaigns(home)
        print("\n".join(names) if names else f"No campaigns in {home}.")
        return 0
    campaign = store.open_campaign(home, args.campaign)
    _print_status(campaign)
    print(_engine_note(campaign))
    return 0


def _agent(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    if args.action == "add":
        agent = store.add_agent(campaign, args.name, args.profile, args.role, args.pair_set)
        print(f"Added agent {args.name} as {store.assigned(agent)}: {_chosen(store.assignment(campaign, agent))}")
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
    elif args.action == "stop":
        number = store.request_stop(campaign, args.name, args.turn)
        print(f"Asked the engine to stop turn {number} of {args.name}")
    elif args.action == "renew":
        store.renew(campaign, args.name)
        print(f"{args.name} will start its next turn in a fresh session built from its records")
    elif args.action == "retry":
        store.retry(campaign, args.name, args.new_session)
        print(f"{args.name} will receive its unfinished input again in a new turn")
    elif args.action == "release":
        store.release(campaign, args.name)
        print(f"{args.name} is no longer blocked; its unfinished input was not queued again")
    return 0


def _open_view(campaign, args):
    """Start the browser view and say where it is; the address is the only way in."""
    viewer = view.Viewer(campaign, args.port)
    print(f"Browser view of {campaign.name}: {viewer.url}")
    # Flushed, so the address is there to read even when the output is not a terminal.
    print("Only this machine can reach it, and only with this address. It stops when this command stops.", flush=True)
    if not args.no_browser and not viewer.open_browser():
        print("No browser could be opened from here; copy the address into one.", flush=True)
    return viewer


def _run(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    viewer = _open_view(campaign, args).start() if args.view else None
    try:
        blocked = engine.Engine(campaign).run(watch=args.watch or args.view)
    finally:
        if viewer:
            viewer.close()
    print()
    _print_status(campaign)
    return 1 if blocked else 0


def _view(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    viewer = _open_view(campaign, args)
    try:
        holder = engine.holder(campaign)
        if not holder or not holder["running"]:
            print(f"No engine is running this campaign. Start one in another terminal with: hammer run {campaign.name} --watch")
        print("Press Ctrl+C to stop the view.", flush=True)
        viewer.serve()
    except KeyboardInterrupt:
        print()
    finally:
        viewer.close()
    return 0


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
    if args.command in ("config", "campaign", "agent", "run", "view"):
        try:
            return {"config": _config, "campaign": _campaign, "agent": _agent, "run": _run, "view": _view}[args.command](args)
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
