"""Command-line entry point."""

import argparse
import concurrent.futures
import json
import platform
import re
import sys
import threading
import time
from pathlib import Path

from . import VERSION_LINE, __version__, copies, engine, launch, providers, requests, skills, store, view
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


def _count(value):
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a whole number, 0 or more") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("must be a whole number, 0 or more")
    return number


def _port(value):
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a port number from 1 to 65535") from exc
    if not 0 < port < 65536:
        raise argparse.ArgumentTypeError("must be a port number from 1 to 65535")
    return port


FIRST_RUN = """\
the short way, from the directory the agents should work in:
  hammer                         open hammer in your browser: choose or start a campaign there, and the page says what to do next
  hammer ask "what to do"        give the agent work, run its turn and print the reply, all in this terminal
  hammer show                    print the latest turn again: its input, how it ended and the reply
  hammer status                  what each agent is doing, and whether an engine is running
  hammer retry, release, stop    steer an agent whose turn did not complete, or end one that is running

With several campaigns here, use hammer status NAME or hammer run NAME. For a specific agent,
use hammer ask --campaign NAME --to AGENT "what to do" or hammer show AGENT --campaign NAME.
A first ask in a terminal can create a campaign with full access. Agents may run commands and
change files anywhere you can. For restricted access, run hammer campaign new NAME --restricted first.

the same, command by command:
  hammer doctor                                  check Python, the AI tools and the skills
  hammer config set defaults.provider TOOL       choose the AI tool, by the short name doctor shows for it
  hammer models TOOL                             list model names the tool offers; any other it accepts works too
  hammer config set models.TOOL MODEL            choose the model that tool is asked for
  hammer campaign new NAME --workspace DIR       create a campaign with full access for a directory
  hammer campaign new NAME --restricted          use the tools' own permissions instead of full access
  hammer agent add NAME AGENT --role coordinator add an agent with a role
  hammer agent send NAME AGENT "what to do"      queue input for its next turn
  hammer run NAME --view                         run the turns and open the campaign in your browser
  hammer agent show NAME AGENT                   read the latest turn's reply and recorded peak load
  hammer agent show NAME AGENT --sent            read the recorded command and brief and the current guides

when agents work together:
  With agent tools, an agent can look up models and correct a refused request during its turn.
  If the tools are off or unavailable, it asks in its final reply. hammer acts after the turn completes.
  hammer campaign agent-tools NAME on|off        offer hammer's tools or use request blocks from the next turn
  hammer request list NAME                       list pending approvals, questions and readings
  hammer request approve NAME N                  add the agent request N asks for; --tool and --model choose
  hammer request decline NAME N "why"            turn a request down; the agent is told why
  hammer request answer NAME N "the answer"      answer a question an agent put to you
  hammer request carry-on NAME                   deliver the messages hammer held at the limit
  hammer task list NAME                          the work agents gave each other, and what was reported
  hammer task withdraw NAME N                    withdraw shared work that waits or has an idle writer
  hammer limit list NAME                         show open limits; add --all to include their history
  hammer limit accept NAME N                     record that you accept an open limit
  hammer notice list NAME                        see changes agents reported outside the project
  hammer notice seen NAME N                      mark a notice seen
  hammer scratch list NAME                       see what each turn's scratch folder keeps, in bytes
  hammer campaign limit NAME N                   how many messages agents may pass each other before hammer holds them
  hammer campaign allow-tools NAME on            let the tools run commands and change files without asking

when hammer cannot read a request by its rules:
  Unless decisions are off, hammer can ask its own agent, SysQ, to interpret a block or a missing report.
  hammer checks the answer. A reading that assigns work always waits for you. Once SysQ has run,
  hammer agent show NAME sys-q prints what hammer sent it and what it answered. No agent of yours can
  have that name.
  hammer campaign decisions NAME apply           apply checked readings except assignments (the default)
  hammer campaign decisions NAME suggest         hold every reading of SysQ for you to apply or keep
  hammer campaign decisions NAME off             never ask SysQ: what does not fit the rules is refused
  hammer request apply NAME N                    take a reading of SysQ that waits for you
  hammer request keep NAME N                     set it aside: the request ends as it would have without SysQ
  hammer config set roles.sys-q.model MODEL      the model SysQ asks for; roles.sys-q.provider chooses its tool
  hammer agent note NAME sys-q "how to read ..." give SysQ a note once hammer has added it

the words used here:
  campaign  a project: one directory, its workspace, with the agents that work on it
  agent     a named worker in a campaign; everything it does is done in turns
  role      what an agent is for; it decides which tool and model its turns ask for, and what the agent may ask hammer for
  turn      one run of the AI tool: the agent is given its queued input, works, replies, and hammer records it
  session   the tool's own memory of the conversation; an agent's turns continue one session until hammer
            starts a fresh one from the agent's records
  engine    starts turns during run, start or ask
  blocked   an agent whose last turn did not complete; it waits for you to retry or release it
  ledger    an agent's notes of decisions and reasons, given to each fresh session
  request   what an agent asks hammer for through a tool or in its final reply
  task      work one agent gave another. A missing report prompts a reminder unless the agent asks a question
  limit     limits the agents reported, and who closed or accepted them
  notice    changes agents reported outside the project
  scratch   the folder inside each turn's records where an agent may keep temporary files
  pair      a peer-writer and a peer-reviewer in one pair set: the reviewer is given what the writer reports

for scripts and for agents that drive hammer:
  Without a terminal, hammer alone prints help. Supply all settings and name the campaign and agent:
  hammer agent send NAME AGENT --file PATH, hammer run NAME, hammer agent show NAME AGENT --json.
  --json on status and show prints what the page itself reads, blocked agents and their reasons included.
  Exit status 0 means the command did what it says; 1 means it was refused, with the reason on standard
  error. A command line the parser rejects gives 2. run and ask can return 1 for a blocked agent.
  A blocked agent alone does not make status or show fail. Before the first turn, show --json fails
  with 1. Use show --list --json to read queued input. --json cannot be combined with --output.
  hammer ask sends the reply to standard output and progress to standard error.
  Queued inputs usually arrive together. A shared task gets its own turn.
  HAMMER_HOME names the folder for configuration and records when it should not be beside the program.

hammer doctor shows the folder for settings and turn records. Installed skills may live elsewhere.
Every command explains itself: hammer COMMAND --help, and hammer COMMAND ACTION --help.
"""


SENT_HELP = "Show the recorded command and brief and the current contents of any guide files they reference. A single turn in --json includes these under sent."
# hammer installs skills where a tool looks for them, and the tool loads them itself. What hammer gives a
# turn is the brief and the files the brief points to, which --sent prints.
SENT_NOTE = "Guide files show their current contents and can change between turns. The tool adds its own instructions, skills and tools, and hammer cannot see them."


MESSAGE_LIMIT_HELP = "How many messages agents may pass each other, as tasks, reports, questions and answers, before hammer holds the next ones until you let them carry on; 0 holds every one"
DECISIONS_HELP = (
    f"What hammer does with a request it cannot read by its rules. apply: ask its own agent, {store.SYSQ}, what was meant. Apply checked readings except assignments, which wait for you. "
    f"suggest: ask {store.SYSQ} and hold every reading for you. off: refuse the request and tell its agent why"
)
DECISIONS_SAID = {
    "apply": f"read by {store.SYSQ}, and a reading that passes hammer's checks is taken",
    "suggest": f"read by {store.SYSQ}, and every reading waits for you",
    "off": f"refused, and {store.SYSQ} is not asked",
}
ALLOW_TOOLS_HELP = (
    "Let the tools of a campaign's turns run commands and change files without asking, or stop letting them. "
    "Nobody can answer a tool's question during a turn, so a tool that must ask refuses the step or gives up the turn. "
    "Full access is the default for new campaigns. Agents can act as you outside the project and Codex runs without its sandbox. "
    "Change access here or on the campaign page. SysQ always stays restricted."
)


def _access(campaign):
    if campaign.allow_all_tools:
        return f"Full access. Agents can run commands and change files as you outside the project. Codex runs without its sandbox. To restrict: hammer campaign allow-tools {campaign.name} off"
    return "Restricted. Each tool keeps its own permissions."


def _add_show_options(parser):
    parser.add_argument("--list", action="store_true", help="List every turn with how it ended, and the input that is queued, instead of printing one turn.")
    parser.add_argument("--ledger", action="store_true", help="Print the agent's ledger, its notes of decisions and reasons, instead of a turn.")
    parser.add_argument("--json", action="store_true", help="Print JSON, as the page reads it: one turn in full, or with --list the turns, queued input and ledger.")


def _add_campaign_option(parser):
    parser.add_argument("--campaign", "-c", metavar="NAME", help="The campaign (default: the one for the directory you are in).")


def _add_agent_argument(parser):
    parser.add_argument("agent", nargs="?", help="The agent (default: the campaign's only agent).")
    _add_campaign_option(parser)


def _add(group, name, text, aliases=()):
    """Add a command or action that says what it does in its own help as well as in the list above it."""
    return group.add_parser(name, help=text, description=text, aliases=aliases)


def _parser():
    parser = argparse.ArgumentParser(
        prog="hammer",
        description="Run AI agents turn by turn on this machine, record every turn, and watch and steer them.",
        epilog=FIRST_RUN,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=VERSION_LINE)
    commands = parser.add_subparsers(dest="command")
    # Named without an action, a group shows its own help.
    parser.groups = {}

    start = _add(
        commands,
        "start",
        "Open hammer in your browser: choose a campaign or start one in any directory there, and its turns run from here. hammer with no command does the same in a terminal.",
    )
    _add_view_options(start)
    ask = _add(commands, "ask", "Give an agent input, run its turn and print the reply. A first use in a terminal can create a campaign with full access. To restrict it, run hammer campaign new NAME --restricted first.")
    ask.add_argument("text", nargs="?", help="The input. Use --file for anything longer than a line.")
    ask.add_argument("--file", help="Read the input from this UTF-8 file.")
    ask.add_argument("--to", metavar="AGENT", help="The agent (default: the campaign's only agent).")
    _add_campaign_option(ask)
    send = _add(commands, "send", "Queue input for an agent's next turn without running it. Short for agent send.")
    send.add_argument("text", nargs="?", help="The input. Use --file for anything longer than a line.")
    send.add_argument("--file", help="Read the input from this UTF-8 file.")
    send.add_argument("--to", metavar="AGENT", help="The agent (default: the campaign's only agent).")
    _add_campaign_option(send)
    show = _add(commands, "show", "Print a turn's input, calls to hammer and their answers, outcome, reply and recorded peak load. Short for agent show.")
    _add_agent_argument(show)
    show.add_argument("--turn", type=_positive_count, metavar="N", help="The turn to print (default: the latest).")
    show.add_argument("--output", action="store_true", help="Also print what the tool did during the turn.")
    show.add_argument("--sent", action="store_true", help=SENT_HELP)
    _add_show_options(show)
    withdraw = _add(commands, "withdraw", "Take queued input back before a turn is given it. Short for agent withdraw.")
    _add_agent_argument(withdraw)
    withdraw.add_argument("--input", type=_positive_count, metavar="N", help="The number of the queued input to take back (default: the one queued last).")
    stop = _add(commands, "stop", "End an agent's running turn. Short for agent stop.")
    _add_agent_argument(stop)
    stop.add_argument("--turn", type=_positive_count, metavar="N", help="Stop only if this is the turn that is running.")
    retry = _add(commands, "retry", "Give a blocked agent its unfinished input again in a new turn. Short for agent retry.")
    _add_agent_argument(retry)
    retry.add_argument("--new-session", action="store_true", help="Start a fresh session instead of continuing the recorded one.")
    retry.add_argument("--turn", type=_positive_count, metavar="N", help="Retry only if this is the turn the agent is blocked on.")
    release = _add(commands, "release", "Unblock the agent, drop its input and end its shared task. Short for agent release.")
    _add_agent_argument(release)
    release.add_argument("--turn", type=_positive_count, metavar="N", help="Release only if this is the turn the agent is blocked on.")
    _add_agent_argument(_add(commands, "renew", "Start the agent's next turn in a fresh session built from its records. Short for agent renew."))
    note = _add(commands, "note", "Record a decision and its reason in an agent's ledger. Short for agent note.")
    note.add_argument("text", nargs="?", help="The note. Use --file for anything longer than a line.")
    note.add_argument("--file", help="Read the note from this UTF-8 file.")
    note.add_argument("--to", metavar="AGENT", help="The agent (default: the campaign's only agent).")
    _add_campaign_option(note)
    _add(commands, "doctor", "Check this machine: Python, AI tools and installed skills.")
    listing = _add(commands, "providers", "List supported and installed AI tools.")
    listing.add_argument("--probe", action="store_true", help="Run each installed tool to read its version and capabilities.")
    offered = _add(commands, "models", "List model names to choose from for each AI tool: the tool's own list where it prints one. Any other name the tool accepts works as well.")
    offered.add_argument("tool", nargs="?", choices=[item.key for item in providers.PROVIDERS], help="List one tool's models (default: every tool's).")
    offered.add_argument("--json", action="store_true", help="Print JSON, as the page reads it.")

    skill = parser.groups["skills"] = _add(commands, "skills", "List, install, verify or remove the bundled skills.")
    actions = skill.add_subparsers(dest="action")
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

    config = parser.groups["config"] = _add(commands, "config", "Create, show or change the configuration: the tool and model of each role.")
    actions = config.add_subparsers(dest="action")
    _add(actions, "init", "Write a new config.toml in the hammer home, with every setting explained, for you to fill in.")
    shown = _add(actions, "show", "Show the tool and model each role, pair set and profile uses.")
    shown.add_argument("campaign", nargs="?", help="Include this campaign's own config.toml.")
    setting = _add(actions, "set", "Set one value, for example roles.coordinator.model, keeping the file's comments.")
    setting.add_argument("key", help="defaults.provider, models.TOOL, roles.ROLE.KEY, pairs.SET.writer.KEY, pairs.SET.reviewer.KEY or profiles.NAME.KEY; KEY is provider, model or effort.")
    setting.add_argument("value", help="The tool, model or effort.")
    setting.add_argument("--campaign", help="Change this campaign's own config.toml instead of the one in the hammer home.")
    unset = _add(actions, "unset", "Remove one value, so that what it falls back on applies.")
    unset.add_argument("key", help="The setting to remove, named as for set.")
    unset.add_argument("--campaign", help="Change this campaign's own config.toml instead of the one in the hammer home.")

    campaign = parser.groups["campaign"] = _add(commands, "campaign", "Create, list or inspect campaigns, and change what a campaign lets its agents do.")
    actions = campaign.add_subparsers(dest="action")
    new = _add(actions, "new", "Create a campaign for a workspace directory.")
    new.add_argument("name", help="Campaign name: lower-case words joined by hyphens.")
    new.add_argument("--workspace", default=".", help="Directory the agents work in (default: the current directory).")
    new.add_argument("--time-limit", type=_positive_number, default=store.DEFAULT_TIME_LIMIT_MINUTES, metavar="MINUTES", help="Longest a turn may run (default: 120).")
    new.add_argument("--concurrency", type=_positive_count, default=store.DEFAULT_CONCURRENCY, help="Most turns running at once (default: 4).")
    access = new.add_mutually_exclusive_group()
    access.add_argument("--allow-all-tools", action="store_true", help="Full access (default). Agents can run commands and change files as you outside the project. Codex runs without its sandbox.")
    access.add_argument("--restricted", dest="allow_all_tools", action="store_false", help="Keep each tool's own permission rules.")
    new.set_defaults(allow_all_tools=store.DEFAULT_ALLOW_ALL_TOOLS)
    new.add_argument("--renew-turns", type=_positive_count, default=store.DEFAULT_RENEW_AFTER_TURNS, metavar="N", help="Give an agent a fresh session after this many turns (default: 40).")
    new.add_argument("--renew-compactions", type=_positive_count, default=store.DEFAULT_RENEW_AFTER_COMPACTIONS, metavar="N", help="Or after the tool reported this many compactions (default: 3).")
    new.add_argument("--message-limit", type=_count, default=store.DEFAULT_AGENT_MESSAGE_LIMIT, metavar="N", help=f"{MESSAGE_LIMIT_HELP} (default: {store.DEFAULT_AGENT_MESSAGE_LIMIT}).")
    new.add_argument("--decisions", choices=store.DECISIONS, default=store.DEFAULT_DECISIONS, help=f"{DECISIONS_HELP} (default: {store.DEFAULT_DECISIONS}).")
    new.add_argument("--agent-tools", choices=("on", "off"), default="on", help="Give agents hammer's tools for requests during a turn, where their AI tool supports them (default: on).")
    _add(actions, "list", "List the campaigns in the hammer home.")
    limit = _add(actions, "limit", "Change how many messages agents may pass each other before hammer holds the next ones for you.")
    limit.add_argument("campaign", help="Campaign name.")
    limit.add_argument("number", type=_count, metavar="N", help=f"{MESSAGE_LIMIT_HELP}.")
    decisions = _add(actions, "decisions", f"Choose what hammer does with a request it cannot read by its rules: ask its own agent, {store.SYSQ}, and take or hold its reading, or refuse the request.")
    decisions.add_argument("campaign", help="Campaign name.")
    decisions.add_argument("setting", choices=store.DECISIONS, help=f"{DECISIONS_HELP}.")
    allow = _add(actions, "allow-tools", ALLOW_TOOLS_HELP)
    allow.add_argument("campaign", help="Campaign name.")
    allow.add_argument("setting", choices=("on", "off"), help="on: tools act without asking. off: each tool keeps its own rules, and a tool that must ask cannot in a turn.")
    tools = _add(actions, "agent-tools", "Choose how agents make requests from their next turn. This leaves agent access unchanged.")
    tools.add_argument("campaign", help="Campaign name.")
    tools.add_argument("setting", choices=("on", "off"), help="on gives agents hammer's tools where supported. off uses request blocks in replies.")
    shown = _add(actions, "status", "Show each agent's status, role, turn count and block reason, whether an engine is running, and load from running turns.", aliases=("show",))
    shown.add_argument("campaign", help="Campaign name.")
    shown.add_argument("--json", action="store_true", help="Print JSON, as the page reads it.")

    agent = parser.groups["agent"] = _add(
        commands, "agent", "Add an agent, queue input for it, read its turns, and steer it: withdraw, stop, retry, release, renew or note."
    )
    actions = agent.add_subparsers(dest="action")
    add = _add(actions, "add", "Add an agent to a campaign.")
    add.add_argument("campaign", help="Campaign name.")
    add.add_argument("name", help=f"Agent name: lower-case words joined by hyphens. The name {store.SYS} is kept for hammer's own agent, {store.SYSQ}.")
    chosen = add.add_mutually_exclusive_group()
    chosen.add_argument(
        "--role",
        choices=store.AGENT_ROLES,
        help="What the agent is for. A role decides which tool and model its turns ask for, as config.toml sets them, and what the agent may ask hammer for: only a coordinator may ask for agents and give tasks. What the agent does comes from the input you send it.",
    )
    chosen.add_argument("--profile", help="Or a profile from config.toml that names a tool and model.")
    add.add_argument("--set", dest="pair_set", metavar="NAME", help=f"Pair set of a peer-writer or peer-reviewer (default: {store.DEFAULT_SET}).")
    send = _add(actions, "send", "Queue input for an agent's next turn.")
    send.add_argument("campaign", help="Campaign name.")
    send.add_argument("name", help="Agent name.")
    send.add_argument("text", nargs="?", help="The input. Use --file for anything longer than a line.")
    send.add_argument("--file", help="Read the input from this UTF-8 file.")
    show = _add(actions, "show", "Print a turn's input, calls to hammer and their answers, outcome, reply and recorded peak load. The latest turn unless you name one.")
    show.add_argument("campaign", help="Campaign name.")
    show.add_argument("name", help="Agent name.")
    show.add_argument("--turn", type=_positive_count, metavar="N", help="The turn to print (default: the latest).")
    show.add_argument("--output", action="store_true", help="Also print what the tool did during the turn: what it said, the tools it called and what failed.")
    show.add_argument("--sent", action="store_true", help=SENT_HELP)
    _add_show_options(show)
    withdraw = _add(actions, "withdraw", "Take queued input back before a turn is given it. The input queued last unless you name one.")
    withdraw.add_argument("campaign", help="Campaign name.")
    withdraw.add_argument("name", help="Agent name.")
    withdraw.add_argument("--input", type=_positive_count, metavar="N", help="The number of the queued input to take back, as agent send printed it.")
    retry = _add(actions, "retry", "Deliver a blocked agent's unfinished input again in a new turn.")
    retry.add_argument("campaign", help="Campaign name.")
    retry.add_argument("name", help="Agent name.")
    retry.add_argument("--new-session", action="store_true", help="Start a fresh session instead of continuing the recorded one.")
    retry.add_argument("--turn", type=_positive_count, metavar="N", help="Retry only if this is the turn the agent is blocked on.")
    release = _add(actions, "release", "Unblock the agent, drop its unfinished input and end any shared task it holds.")
    release.add_argument("campaign", help="Campaign name.")
    release.add_argument("name", help="Agent name.")
    release.add_argument("--turn", type=_positive_count, metavar="N", help="Release only if this is the turn the agent is blocked on.")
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

    request = parser.groups["request"] = _add(
        commands,
        "request",
        f"See requests from calls and replies. Approve or decline a new agent, answer a question, apply or keep a reading of {store.SYSQ}, or let the agents carry on.",
    )
    actions = request.add_subparsers(dest="action")
    listed = _add(actions, "list", "List the requests that wait for you, and how many messages between agents have passed and how many are held.")
    listed.add_argument("campaign", help="Campaign name.")
    listed.add_argument("--all", action="store_true", help="List every request, with what became of each.")
    listed.add_argument("--json", action="store_true", help="Print JSON, as the page reads it.")
    shown = _add(actions, "show", "Print one request in full: who made it, what it asks and what became of it.")
    shown.add_argument("campaign", help="Campaign name.")
    shown.add_argument("number", type=_positive_count, metavar="N", help="The request's number.")
    shown.add_argument("--json", action="store_true", help="Print JSON, as the page reads it.")
    approve = _add(actions, "approve", "Add the agent a request asks for. Its tool and model are the request's or the role's, unless you name others here.")
    approve.add_argument("campaign", help="Campaign name.")
    approve.add_argument("number", type=_positive_count, metavar="N", help="The request's number.")
    approve.add_argument("--tool", choices=[item.key for item in providers.PROVIDERS], help="The AI tool the new agent's turns run on.")
    approve.add_argument("--model", help="The model to ask that tool for, named as the tool accepts it.")
    decline = _add(actions, "decline", "Turn down a request that waits for you. The agent that made it is told, with your reason if you give one.")
    decline.add_argument("campaign", help="Campaign name.")
    decline.add_argument("number", type=_positive_count, metavar="N", help="The request's number.")
    decline.add_argument("text", nargs="?", help="Why, for the agent to read.")
    decline.add_argument("--file", help="Read the reason from this UTF-8 file.")
    answer = _add(actions, "answer", "Answer a question an agent put to you. The agent is given the answer in its next turn.")
    answer.add_argument("campaign", help="Campaign name.")
    answer.add_argument("number", type=_positive_count, metavar="N", help="The request's number.")
    answer.add_argument("text", nargs="?", help="The answer. Use --file for anything longer than a line.")
    answer.add_argument("--file", help="Read the answer from this UTF-8 file.")
    applied = _add(actions, "apply", f"Take a reading of {store.SYSQ} that waits for you: the request is acted on as {store.SYSQ} read it, after hammer checks it once more.")
    applied.add_argument("campaign", help="Campaign name.")
    applied.add_argument("number", type=_positive_count, metavar="N", help="The request's number.")
    kept = _add(actions, "keep", f"Set aside a reading of {store.SYSQ} that waits for you: the request ends as it would have without {store.SYSQ}.")
    kept.add_argument("campaign", help="Campaign name.")
    kept.add_argument("number", type=_positive_count, metavar="N", help="The request's number.")
    carry = _add(actions, "carry-on", "Deliver the messages between agents that hammer held at the limit, and start the count again.")
    carry.add_argument("campaign", help="Campaign name.")

    task = parser.groups["task"] = _add(commands, "task", "See the work agents gave each other: who has each task, and whether it was reported.")
    actions = task.add_subparsers(dest="action")
    listed = _add(actions, "list", "List the campaign's tasks: who gave each, who has it, and its state.")
    listed.add_argument("campaign", help="Campaign name.")
    listed.add_argument("--json", action="store_true", help="Print JSON, as the page reads it.")
    withdraw = _add(actions, "withdraw", "Withdraw a waiting shared task, or an open or silent one once its writer is idle, the inbox is empty and hammer has read the last reply. Its coordinator is told.")
    withdraw.add_argument("campaign", help="Campaign name.")
    withdraw.add_argument("number", type=_positive_count, metavar="N", help="Assignment request number from task list.")

    limit = parser.groups["limit"] = _add(commands, "limit", "Read open limits and their history, or record that you accept one.")
    actions = limit.add_subparsers(dest="action")
    listed = _add(actions, "list", "List reported limits still open.")
    listed.add_argument("campaign", help="Campaign name.")
    listed.add_argument("--all", action="store_true", help="Include limits closed by later work or accepted by the operator.")
    listed.add_argument("--json", action="store_true", help="Print the records as JSON.")
    accept = _add(actions, "accept", "Record that you accept an open limit and remove it from the open list.")
    accept.add_argument("campaign", help="Campaign name.")
    accept.add_argument("number", type=_positive_count, metavar="N", help="Limit number from limit list.")

    notice = parser.groups["notice"] = _add(commands, "notice", "Read changes agents reported outside the project, or mark a notice seen.")
    actions = notice.add_subparsers(dest="action")
    listed = _add(actions, "list", "List outside-change notices you have yet to mark seen.")
    listed.add_argument("campaign", help="Campaign name.")
    listed.add_argument("--all", action="store_true", help="Include notices you already marked seen.")
    listed.add_argument("--json", action="store_true", help="Print the records as JSON.")
    seen = _add(actions, "seen", "Mark one notice seen and keep it in the history.")
    seen.add_argument("campaign", help="Campaign name.")
    seen.add_argument("number", type=_positive_count, metavar="N", help="Notice number from notice list.")

    copy = parser.groups["copy"] = _add(commands, "copy", "Give a pair set its own copy of the project, a Git worktree in the hammer home, so pairs can work side by side.")
    actions = copy.add_subparsers(dest="action")
    enable = _add(actions, "enable", "Enable one pair copy or every current pair set. Git records new worktrees and branches in its common directory.")
    enable.add_argument("campaign", help="Campaign name.")
    enable.add_argument("--pair", metavar="SET", default=None, help="The pair set (default: every pair set the campaign has now).")
    enable.add_argument("--acknowledge-git", action="store_true", help="Allow Git to add worktree and branch records in the project's common Git directory.")
    join = _add(actions, "join", "Join committed pair work in a dedicated integration worktree and branch under hammer's control.")
    join.add_argument("campaign", help="Campaign name.")
    remove = _add(actions, "remove", "Remove a clean, joined pair worktree and keep its branch.")
    remove.add_argument("campaign", help="Campaign name.")
    remove.add_argument("--pair", required=True, metavar="SET", help="Pair set whose worktree to remove.")
    listed = _add(actions, "list", "List pair worktrees and the integration checkout.")
    listed.add_argument("campaign", help="Campaign name.")
    listed.add_argument("--json", action="store_true", help="Print JSON, as the page reads it.")
    disable = _add(actions, "disable", "Send a pair's later turns back to the project. The copy and the work in it stay.")
    disable.add_argument("campaign", help="Campaign name.")
    disable.add_argument("--pair", default=None, metavar="SET", help="Pair set whose copy to stop using (default: every pair set with a copy).")

    scratch = parser.groups["scratch"] = _add(commands, "scratch", "See how much each turn's scratch folder keeps. It changes and deletes nothing.")
    actions = scratch.add_subparsers(dest="action")
    listed = _add(actions, "list", "List the scratch folders, their sizes and the total.")
    listed.add_argument("campaign", help="Campaign name.")
    listed.add_argument("--json", action="store_true", help="Print the sizes as JSON.")

    server = _add(commands, "mcp", "Serve hammer's tools for one agent turn over standard input and output. The AI tool starts this command.")
    server.add_argument("campaign", help="Campaign name.")
    server.add_argument("agent", help="Name of the agent making the calls.")
    server.add_argument("--turn", type=_positive_count, metavar="N", required=True, help="Number of the running turn.")
    server.add_argument("--home", type=Path, metavar="DIR", required=True, help="The hammer home that holds this campaign.")

    run = _add(commands, "run", "Run a campaign's agents through their turns.")
    run.add_argument("campaign", nargs="?", help="Campaign name (default: the campaign for the directory you are in).")
    run.add_argument("--watch", action="store_true", help="Keep running and wait for new input until interrupted.")
    run.add_argument("--view", action="store_true", help="Also open the browser view of this campaign; implies --watch.")
    _add_view_options(run)

    viewing = _add(commands, "view", "Watch a campaign and steer its agents from a page in your browser.")
    viewing.add_argument("campaign", nargs="?", help="Campaign name (default: the campaign for the directory you are in).")
    _add_view_options(viewing)

    status = _add(commands, "status", "Show the current or named campaign's status and load from running turns. Given a plan file, show the status in it.")
    status.add_argument("plan", nargs="?", help="A campaign name or the path to a plan JSON file (default: the campaign for the directory you are in).")
    status.add_argument("--json", action="store_true", help="For a campaign: print JSON, as the page reads it.")
    monitor = _add(commands, "monitor", "Watch the status in a plan file.")
    monitor.add_argument("plan", help="Path to a plan JSON file.")
    monitor.add_argument("--interval", type=_positive_interval, default=5.0, help="Refresh interval in seconds (default: 5).")
    return parser


def _providers(args):
    if not args.probe:
        for item, path in providers.discover():
            print(f"{item.name}: {path if path else 'not found'}{f' (unverified: {item.unverified})' if path and item.unverified else ''}")
        print("The model names each one offers: hammer models")
        return 0
    for item in providers.PROVIDERS:
        _print_probe(providers.probe(item))
    return 0


def _models(args):
    """Print the model names offered for one tool or for each."""
    items = [providers.provider(args.tool)] if args.tool else list(providers.PROVIDERS)
    with concurrent.futures.ThreadPoolExecutor(len(items)) as pool:
        found = list(pool.map(providers.offered, items))
    if args.json:
        print(json.dumps({"tools": [view.models(result.provider.key) for result in found]}, indent=2))
        return 0
    for result in found:
        key = result.provider.key
        print(f"{result.source[0].upper()}{result.source[1:]}{':' if result.names else '.'}")
        for name in result.names:
            print(f"  {name}{f'   ({key} calls this its default)' if name == result.default else ''}")
        print(f"  Choose one: hammer config set models.{key} MODEL")
    print(MODELS_NOTE)
    return 0


def _print_probe(result):
    item = result.provider
    if not result.path:
        print(f"{item.name}: not found")
        print("  agent tools: unavailable")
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
    turns = []
    if result.ready and launch.implemented(item.key):
        turns = [label for resume, label in ((False, "new"), (True, "resumed")) if not launch.missing_agent_option(result, resume)]
    offered = " and ".join(turns) + (" turns only" if len(turns) == 1 else " turns") if turns else "unavailable"
    print(f"  agent tools: {offered}")


def _doctor():
    print(f"hammer {VERSION_LINE}")
    print(f"Data: {store.home()}   (configuration, campaigns and every record; set HAMMER_HOME to keep it elsewhere)")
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
    try:
        chosen = store.configuration(store.configuration_files(store.home())).default_provider
    except store.StoreError:
        chosen = True  # The configuration says what is wrong with it when it is used.
    if not chosen:
        key = launchable[0].provider.key
        print(f"Next, choose the tool and its model: hammer config set defaults.provider {key}   then   hammer config set models.{key} MODEL")
        print(f"The model names {key} offers: hammer models {key}")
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


def _nth(number):
    return f"{number}{'th' if 10 <= number % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(number % 10, 'th')}"


def _load_words(figures, *, peak=False):
    """Describe the observed figures with their units."""
    if not figures or all(value is None for value in figures.values()):
        return "not available"
    count = figures.get("processes")
    used = figures.get("cpu_seconds")
    rate = figures.get("cpu_percent")
    memory = figures.get("memory_bytes")
    processes = "processes not available" if count is None else f"{count} process{'' if count == 1 else 'es'}"
    processor = "processor not available" if rate is None else f"processor {rate:.1f}".removesuffix(".0") + "% of one core"
    if peak and count is not None:
        processes += " (sampled)"
    if peak and rate is not None:
        processor += " (sampled peak)"
    if used is not None:
        processor += f" ({used:.1f} s used)"
    committed = "memory not available" if memory is None else f"memory {memory / 1024**2:.1f}".removesuffix(".0") + " MiB committed"
    if peak and memory is not None:
        committed += " (OS peak)"
    return ", ".join((processes, processor, committed))


def _print_status(campaign):
    agents = store.agents(campaign)
    held = engine.holder(campaign) if any(agent["status"] == "running" for agent in agents) else None
    loads = []
    print(f"Campaign {campaign.name}: workspace {campaign.workspace}")
    if not agents:
        print("  no agents")
    for agent in agents:
        sessions = len(agent.get("sessions") or [])
        session = f", {agent.get('session_turns', 0)} of them in its current session, its {_nth(sessions)}" if sessions > 1 else ""
        if store.is_system(agent):
            # Every turn of hammer's own agent is a session of its own, so its sessions are not counted out.
            session = ""
        assigned = f"{store.SYSQ}, hammer's own agent" if store.is_system(agent) else store.assigned(agent)
        print(f"  {agent['name']}: {store.status(campaign, agent)}, {assigned}, {agent['turns']} turn{'' if agent['turns'] == 1 else 's'}{session}")
        if copy := copies.for_agent(campaign, agent):
            print(f"    pair copy ({copy['state']}): {copy['directory']}")
        if agent["status"] == "running":
            running = agent.get("running") or {}
            load = engine.read_load(campaign, agent["name"], running.get("turn"), held)
            loads.append(load)
            print(f"    now running: {_load_words(load)}")
        if agent["blocked"]:
            print(f"    turn {agent['blocked']['turn']} {agent['blocked']['outcome']}: {agent['blocked']['reason']}")
            print(f"    to give it that input again: hammer agent retry {campaign.name} {agent['name']}   to drop that input: hammer agent release {campaign.name} {agent['name']}")
    if loads:
        print(f"  All running turns: {_load_words(engine.total_load(loads))}")
    found = requests.summary(campaign)
    waiting = len(found["waiting"])
    if waiting:
        print(f"{waiting} request{' waits' if waiting == 1 else 's wait'} for you: hammer request list {campaign.name}")
    if found["held"]:
        print(
            f"{found['held']} message{' between agents is' if found['held'] == 1 else 's between agents are'} held, because {found['passed']} of {found['limit']} have passed: "
            f"hammer request carry-on {campaign.name}"
        )
    reading = len(found["suggested"])
    if reading:
        print(f"{reading} reading{'' if reading == 1 else 's'} of {store.SYSQ} wait{'s' if reading == 1 else ''} for you: hammer request list {campaign.name}")
    if found["deciding"]:
        print(f"{store.SYSQ} is asked how to read {len(found['deciding'])} request{'' if len(found['deciding']) == 1 else 's'}.")
    current = store.open_campaign(campaign.home, campaign.name)
    allowed = current.allow_all_tools
    print(f"Tools act without asking: {'yes' if allowed else 'no'}   (hammer campaign allow-tools {campaign.name} {'off' if allowed else 'on'})")
    print(f"Agent tools: {current.agent_tools}   (hammer campaign agent-tools {campaign.name} on | off)")
    print(f"Requests hammer cannot read by its rules: {DECISIONS_SAID[found['decisions']]}   (hammer campaign decisions {campaign.name} {' | '.join(store.DECISIONS)})")
    if any(agent["turns"] for agent in agents):
        print(f"Read a turn and its reply: hammer agent show {campaign.name} AGENT")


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
        print("Or set them from here: hammer config set defaults.provider TOOL   then   hammer config set models.TOOL MODEL")
        print("The model names a tool offers: hammer models TOOL")
        return 0
    campaign = store.open_campaign(home, args.campaign) if args.campaign else None
    files = store.configuration_files(home, campaign)
    if args.action in ("set", "unset"):
        value = args.value if args.action == "set" else None
        store.check_setting(args.key, value)
        target = Path(files[-1])
        if value is not None and not campaign and not target.exists():
            # The first value goes into a file that explains every setting.
            try:
                store.create_configuration(home)
            except store.StoreError:
                if not target.exists():
                    raise
                # Another hammer wrote the file between the look and the write: the value goes into that one.
        before = target.read_bytes() if target.exists() else None
        path = store.set_values(target, {args.key: value})
        if (target.read_bytes() if target.exists() else None) == before:
            print(f"{args.key} {'was not set' if value is None else f'is already {value}'} in {path}; nothing was changed.")
            return 0
        print(f"{'Set' if value is not None else 'Removed'} {args.key} in {path}. It applies from each agent's next turn.")
        if value is not None and args.key.rsplit(".", 1)[-1] != "provider":
            print("hammer does not check a model or effort name: a tool that does not accept it fails the turn and says so.")
        return 0
    found = store.configuration(files)
    print(f"Configuration: {' and '.join(f'{path}' if Path(path).exists() else f'{path} (not written yet)' for path in files)}")
    print(f"Default tool: {found.default_provider or 'not set'}")
    print("Models")
    for item in providers.PROVIDERS:
        print(f"  {item.key}: {found.models.get(item.key) or 'not set'}")
    print("Roles")
    hints = []
    for role, set_name in store.role_slots(found):
        try:
            print(f"  {store.role_label(role, set_name)}: {_chosen(store.settle_role(files, role, set_name))}")
        except store.StoreError as exc:
            print(f"  {store.role_label(role, set_name)}: cannot be used: {exc}")
            if exc.hint and exc.hint not in hints:
                hints.append(exc.hint)
    print("Profiles")
    if not found.profiles:
        print("  none defined")
    for name in sorted(found.profiles):
        try:
            print(f"  {name}: {_chosen(store.settle(files, name))}")
        except store.StoreError as exc:
            print(f"  {name}: cannot be used: {exc}")
    for hint in hints:
        print(f"To make the roles usable: {hint}")
    return 0


def _campaign(args):
    home = store.home()
    if args.action == "new":
        campaign = store.create_campaign(
            home, args.name, args.workspace, args.time_limit, args.concurrency, args.allow_all_tools, args.renew_turns, args.renew_compactions, args.message_limit, args.decisions, args.agent_tools
        )
        print(f"Created campaign {campaign.name} in {campaign.directory}")
        print(f"Its agents work in {campaign.workspace}")
        print(_access(campaign))
        print(f"Agent tools: {campaign.agent_tools}")
        try:
            store.settle_role(store.configuration_files(home, campaign), store.ROLES[0])
        except store.StoreError as exc:
            if exc.hint:
                print(f"First, {'choose a tool' if 'defaults.provider' in exc.hint else 'choose its model'}: {exc.hint}")
        print(f"Next, add an agent: hammer agent add {campaign.name} AGENT --role {store.ROLES[0]}")
        return 0
    if args.action == "list":
        names = store.campaigns(home)
        print("\n".join(names) if names else f"No campaigns in {home}. Create one: hammer campaign new NAME --workspace DIR")
        return 0
    campaign = store.open_campaign(home, args.campaign)
    if args.action == "limit":
        store.change_campaign(campaign, agent_message_limit=args.number)
        found = requests.summary(campaign)
        print(
            f"Campaign {campaign.name}: agents may pass each other {args.number} message{'' if args.number == 1 else 's'} before hammer holds the next ones for you; "
            f"{found['passed']} {'has' if found['passed'] == 1 else 'have'} passed."
        )
        if found["held"]:
            print(f"{found['held']} {'is' if found['held'] == 1 else 'are'} held now. Deliver them and start the count again: hammer request carry-on {campaign.name}")
        return 0
    if args.action == "decisions":
        store.change_campaign(campaign, decisions=args.setting)
        print(f"Campaign {campaign.name}: a request hammer cannot read by its rules is now {DECISIONS_SAID[args.setting]}.")
        if args.setting != "off":
            try:
                print(f"{store.SYSQ} runs on {_chosen(store.settle_role(store.configuration_files(home, campaign), store.SYS))}. Change it: hammer config set roles.{store.SYS}.model MODEL")
            except store.StoreError as exc:
                print(f"{store.SYSQ} cannot be asked yet: {exc}")
        return 0
    if args.action == "agent-tools":
        store.change_campaign(campaign, agent_tools=args.setting)
        print(f"Campaign {campaign.name}: agent tools {args.setting} from each agent's next turn.")
        return 0
    if args.action == "allow-tools":
        allowed = args.setting == "on"
        store.change_campaign(campaign, allow_all_tools=allowed)
        if allowed:
            print(f"Campaign {campaign.name}: from the next turn that starts, each tool is run with its own switch for acting without asking.")
            print("An agent can then run any command and change any file that you can on this machine.")
            print(f"Take it back: hammer campaign allow-tools {campaign.name} off")
        else:
            print(f"Campaign {campaign.name}: from the next turn that starts, each tool keeps its own rules for what it may do without asking.")
            print("Nobody can answer a tool during a turn, so a tool that must ask refuses the step or gives up the turn.")
        return 0
    return _campaign_status(campaign, args.json)


def _became(campaign, request):
    """Say what became of a request, with the command for one that waits."""
    number, state = request["number"], request["state"]
    if state == requests.WAITING and request["kind"] == "ask":
        return f'waits for your answer: hammer request answer {campaign.name} {number} "your answer"'
    if state == requests.WAITING:
        return f'waits for you: hammer request approve {campaign.name} {number}   or: hammer request decline {campaign.name} {number} "why"'
    if state == requests.DONE:
        read_by = request.get("interpreted") or {}
        applied = ", and you applied it" if read_by.get("applied_by") else ""
        return f"done: {request['result']}" + (f"\n    as {store.SYSQ} read it in its turn {read_by['turn']}{applied}: {read_by['why']}" if read_by.get("taken") else "")
    if state == requests.DECLINED:
        return "you declined it" + (f": {request['reason']}" if request["reason"] else "")
    read_by = request.get("interpreted") or {}
    if state == requests.SUGGESTED:
        return (
            f"{store.SYSQ} read it so, and it waits for you: hammer request apply {campaign.name} {number}   or: hammer request keep {campaign.name} {number}\n"
            f"    as written, hammer could not read it: {request['reason']}"
        )
    if state == requests.DECIDING:
        return f"hammer asks {store.SYSQ} how to read it: {request['reason']}"
    if state == requests.NOTHING:
        return f"no report was found in the reply, and the agent was reminded as usual. {request['result']}"
    if state == requests.REFUSED:
        return f"hammer refused it: {request['reason']}" + (f"\n    {store.SYSQ} was asked in its turn {read_by['turn']}: {read_by['why']}" if read_by else "")
    return str(state)


def _request(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    if args.action == "list":
        found = requests.summary(campaign)
        every = [requests.card(campaign, request) for request in requests.listing(campaign)]
        if args.json:
            print(json.dumps({**{key: found[key] for key in ("waiting", "suggested", "deciding", "decisions", "held", "holding", "passed", "limit")}, **({"requests": every} if args.all else {})}, indent=2))
            return 0
        listed = every if args.all else sorted(found["waiting"] + found["suggested"], key=lambda request: request["number"])
        if not every:
            print(f"Campaign {campaign.name}: no agent has asked hammer for anything yet.")
        elif not listed:
            print(f"Campaign {campaign.name}: nothing waits for you. Every request: hammer request list {campaign.name} --all")
        else:
            waiting = len(found["waiting"]) + len(found["suggested"])
            print(f"Campaign {campaign.name}: {waiting} request{' waits' if waiting == 1 else 's wait'} for you" + (f", of {len(every)}" if args.all else ""))
        for request in listed:
            print(f"  request {request['number']} from {request['from']}, turn {request['turn']}: {request['title']}: {request['line']}")
            if request.get("would_use"):
                using = request["would_use"]
                print(f"    it would run on {using['tool'] or 'a tool you choose with --tool'}, with {'model ' + using['model'] if using['model'] else 'a model you choose with --model'}")
            print(f"    {_became(campaign, request)}")
        print(f"Messages between agents: {found['passed']} of {found['limit']} passed" + (f", {found['held']} held. Deliver them: hammer request carry-on {campaign.name}" if found["held"] else "."))
        for item in found["holding"]:
            print(f"  held: a message for {item['to']}" + (f", from request {item['request']}" if item["request"] else ""))
        return 0
    if args.action == "show":
        request = requests.card(campaign, requests.read(campaign, args.number))
        if args.json:
            print(json.dumps(request, indent=2))
            return 0
        print(f"Request {request['number']} of campaign {campaign.name}: {request['title']}")
        print(f"From {request['from']}, in its turn {request['turn']}, at {request['created']}")
        for key, value in (request["fields"] or {}).items():
            print(f"  {key}: {value}")
        if request.get("would_use"):
            using = request["would_use"]
            print(f"An approval would use {using['tool'] or 'the tool you name with --tool'}, with {'model ' + using['model'] if using['model'] else 'the model you name with --model'}.")
        if request["text"]:
            print(f"\n{request['text']}\n")
        if request.get("answer"):
            print(f"Your answer:\n\n{request['answer']}\n")
        read_by = request.get("interpreted") or {}
        if request.get("written") and (read_by.get("taken") or request["state"] in requests.UNREAD):
            print(f"As {request['from']} wrote it:\n\n{request['written']}\n")
        if read_by.get("reading"):
            reading = read_by["reading"]
            print(f"{store.SYSQ} read it as {requests.TITLES[reading['kind']]} ({', '.join(f'{key} {value}' for key, value in reading['fields'].items())}), which was set aside.\n")
        became = _became(campaign, request)
        print(became[0].upper() + became[1:])
        return 0
    if args.action == "approve":
        print(requests.approve(campaign, args.number, args.tool, args.model))
        if not engine.holder(campaign) or not engine.holder(campaign)["running"]:
            print(_engine_note(campaign))
        return 0
    if args.action == "decline":
        reason = _given_text(args, "reason", "") if args.text or args.file else ""
        print(requests.decline(campaign, args.number, reason))
        return 0
    if args.action == "answer":
        print(requests.answer(campaign, args.number, _given_text(args, "answer", f"hammer request answer {campaign.name} {args.number}")))
        return 0
    if args.action in ("apply", "keep"):
        print((requests.apply if args.action == "apply" else requests.keep)(campaign, args.number))
        if not engine.holder(campaign) or not engine.holder(campaign)["running"]:
            print(_engine_note(campaign))
        return 0
    print(requests.carry_on(campaign))
    return 0


def _task(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    if args.action == "withdraw":
        print(requests.withdraw_task(campaign, args.number))
        return 0
    found = requests.summary(campaign)["tasks"]
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    if not found:
        print(f"Campaign {campaign.name}: no agent has given another a task yet.")
        return 0
    print(f"Campaign {campaign.name}: {len(found)} task{'' if len(found) == 1 else 's'}")
    for task in found:
        pair = task["pair"]
        who = f"pair {pair['set']} ({pair['writer']} writes, {pair['reviewer']} reviews), round {task['rounds']} of {requests.ROUNDS}" if pair else f"for {task['agent']}"
        holder = f", with {task['with']}" if task["with"] else ""
        if task.get("role"):
            who = "shared, " + ("parallel" if task["parallel"] else "alone")
            if task.get("reason"):
                who += f", {task['reason']}"
            if task["agent"] and not holder:
                who += f", given to {task['agent']}"
        print(f"  {task['name']}: {task['state']}{holder}; {who}; given by {task['by']} in request {task['request']}")
    return 0


def _limit(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    if args.action == "accept":
        print(requests.accept_limit(campaign, args.number))
        return 0
    found = [item for item in requests.limits(campaign) if args.all or item["state"] == requests.OPEN]
    if args.json:
        print(json.dumps({"limits": found}, indent=2))
        return 0
    print(f"Campaign {campaign.name}: {len(found)} {'reported' if args.all else 'open'} limits.")
    for item in found:
        subject = f"task {item['task']}" if item["task"] else "the campaign"
        print(f"  {item['number']} ({item['state']}), {subject}, reported by {item['by']} at {item['at']}: {item['text']}")
        if accepted := item.get("accepted"):
            print(f"    Accepted by {accepted['by']} at {accepted['at']}.")
    if not args.all:
        print(f"Include the history: hammer limit list {campaign.name} --all")
    return 0


def _copy(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    if args.action == "list":
        report = copies.summary(campaign)
        if args.json:
            print(json.dumps(report, indent=2))
            return 0
        print(f"Copies for campaign {campaign.name}")
        active = {item["set"]: item for item in report["pairs"]}
        for set_name in report["sets"]:
            item = active.get(set_name)
            if item:
                state = "disabled" if item["state"] == "ready" and not item.get("active", True) else item["state"]
                print(f"  {set_name} ({state}): {item['directory']} on {item['branch']}")
            else:
                print(f"  {set_name}: works in the original project")
        if item := report["integration"]:
            print(f"  Integration ({item['state']}): {item['directory']} on {item['branch']}")
        return 0
    if args.action == "join":
        record = copies.join(campaign)
        print(f"Test the joined result in this integration copy: {record['directory']}")
        print(f"When the check passes, you can merge branch {record['branch']} into your project yourself.")
        return 0
    if args.action == "disable":
        records = copies.disable(campaign, args.pair)
        for record in records:
            print(f"Pair set {record['set']} now works in {campaign.workspace} again. Its copy at {record['directory']} and the work in it are kept.")
        return 0
    if args.action == "remove":
        record = copies.remove(campaign, args.pair)
        print(f"Removed the pair worktree at {record['directory']}. The branch {record['branch']} is kept.")
        return 0
    for record in copies.enable(campaign, args.pair, args.acknowledge_git):
        print(f"Pair set {record['set']} of campaign {campaign.name} now works in its own copy: {record['directory']}")
        print(f"The copy uses branch {record['branch']}, created from commit {record['base'][:12]}. Ignored untracked files stay in the original project.")
    return 0


def _notice(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    if args.action == "seen":
        print(requests.mark_notice_seen(campaign, args.number))
        return 0
    notices = [item for item in requests.outside_notices(campaign) if args.all or not item["seen"]]
    if args.json:
        print(json.dumps({"notices": notices}, indent=2))
        return 0
    print(f"Campaign {campaign.name}: {len(notices)} {'recorded' if args.all else 'unseen'} outside-change notices.")
    for notice in notices:
        print(f"  Notice {notice['number']}, from {notice['by']} turn {notice['turn']} at {notice['time']}")
        for change in notice["changes"]:
            print(f"    {change}")
        if seen := notice["acknowledgment"]:
            print(f"    Marked seen by {seen['by']} at {seen['at']}.")
    if not args.all:
        print(f"Include seen notices: hammer notice list {campaign.name} --all")
    return 0


def _scratch(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    found = store.scratch_sizes(campaign)
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    print(f"Campaign {campaign.name}: {found['bytes']} bytes in {len(found['turns'])} scratch folders. hammer keeps them with their turns and never deletes them.")
    for item in found["turns"]:
        print(f"  {item['agent']} turn {item['turn']}: {item['bytes']} bytes, {item['path']}")
        for path in item["unmeasured"]:
            print(f"    Not measured completely: {path}")
    if any(item["unmeasured"] for item in found["turns"]):
        print("Links and unreadable entries are not counted. A turn still running may add more.")
    return 0


def _campaign_status(campaign, as_json=False):
    if as_json:
        print(json.dumps(view.state(campaign), indent=2))
        return 0
    _print_status(campaign)
    print(_engine_note(campaign))
    return 0


def _show(campaign, args):
    """Print one turn of an agent: what it was given, how it ended and what it replied."""
    numbers = store.turn_numbers(campaign, args.name)
    record = store.read_agent(campaign, args.name)
    if args.turn and args.turn not in numbers:
        raise store.StoreError(f"agent {args.name} has no turn {args.turn}; its turns are {f'{numbers[0]} to {numbers[-1]}' if numbers else 'none yet'}")
    if args.json:
        if args.output:
            raise store.StoreError("--json does not carry --output: it prints a turn, or with --list the turns. The tool's own records are output.jsonl in the folder --json names as directory")
        if args.ledger:
            whole = {"name": args.name, "ledger": view.agent(campaign, args.name)["ledger"]}
        elif args.list:
            whole = view.agent(campaign, args.name)
        elif not numbers:
            raise store.StoreError(f"{args.name} has had no turn yet, so there is no turn to print. Its queued input: hammer agent show {campaign.name} {args.name} --list --json")
        else:
            whole = view.turn(campaign, args.name, args.turn or numbers[-1])
        print(json.dumps(whole, indent=2))
        return 0
    if args.ledger:
        ledger = store.ledger(campaign, args.name)
        print(ledger.read_text(encoding="utf-8", errors="replace").rstrip() if ledger.exists() else f"The ledger of {args.name} is empty. Add to it: hammer agent note {campaign.name} {args.name} \"what was decided and why\"")
        return 0
    if args.list:
        listing = view.agent(campaign, args.name)
        print(f"{args.name}: {store.status(campaign, record)}, {store.assigned(record)}")
        for turn in listing["turns"]:
            reason = f" ({turn['reason']})" if turn["reason"] else ""
            print(f"  turn {turn['number']}: {turn['outcome']}{reason}")
        for item in listing["queued"]:
            first = item["text"].strip().splitlines()[0] if item["text"].strip() else ""
            print(f"  input {store.ordinal(item['number'])}: queued  {first[:100]}")
        if not listing["turns"] and not listing["queued"]:
            print("  no turn yet and nothing queued")
        print(f"One turn in full: hammer agent show {campaign.name} {args.name} --turn N")
        return 0
    if not numbers:
        waiting = len(store.inbox(campaign, args.name))
        queued = f"{waiting} input{'' if waiting == 1 else 's'} queued for it" if waiting else "nothing is queued for it"
        print(f"{args.name} has had no turn yet; {queued}.")
        print(_engine_note(campaign) if waiting else f'Give it work: hammer agent send {campaign.name} {args.name} "what to do"')
        return 0
    number = args.turn or numbers[-1]
    turn = view.turn(campaign, args.name, number)
    asked = ", ".join(part for part in (turn["provider"], f"model {turn['model_requested']}" if turn["model_requested"] else None) if part)
    print(f"{args.name}, turn {number} of {numbers[-1]}: {turn['outcome']}{f' ({asked})' if asked else ''}")
    if turn["reason"]:
        print(f"Reason: {turn['reason']}")
    if turn["tools"]:
        print(f"Agent tools: {turn['tools']}")
    if turn["outcome"] != "running":
        print(f"Peak job load: {_load_words(turn['load_peak'], peak=True)}")
    if turn["calls"]:
        print("\n--- calls to hammer ---")
        for index, call in enumerate(turn["calls"], 1):
            outcome = ""
            if call["isError"]:
                correction = f"corrected by call {call['corrected_by']}" if call["corrected_by"] else "not corrected"
                outcome = f", refused, {correction}"
            if call["repeat"]:
                outcome += f", repeat of call {call['repeat']}"
            if call["request"]:
                outcome += f", request {call['request']}"
            print(f"Call {index}, {call['tool']}{outcome}")
            print(json.dumps(call["arguments"], ensure_ascii=False))
            print(call["answer"])
    print("\n--- input ---")
    print(turn["input"] or "(none on record)")
    if args.sent:
        sent = turn["sent"]
        print("\n--- what hammer sent ---")
        if sent["command"]:
            print(f"The command hammer ran, in {sent['folder']}:")
            print(sent["command"])
            for key, value in sorted(sent["environment"].items()):
                print(f"with {key}={value} added to its environment")
        elif turn["outcome"] == "running":
            print("No command yet: hammer is still starting this turn's tool.")
        elif turn["outcome"] == "refused":
            print("No command: hammer refused this turn before it ran a tool.")
        else:
            print("No command is on record for this turn.")
        if sent["brief"] is None:
            print(f"\nNo brief is on record for this turn; it would be {sent['brief_file']}")
        else:
            print(f"\n{'The brief that command points to' if sent['command'] else 'The brief hammer wrote for this turn'}, {sent['brief_file']} ({len(sent['brief']):,} characters):")
            print(sent["brief"].rstrip())
        for file in sent["files"]:
            if file["text"] is None:
                print(f"\nA file the brief points to, {file['file']}, is no longer there.")
            else:
                print(f"\nA file the brief points to, as it is now: {file['title']}, {file['file']} ({len(file['text']):,} characters):")
                print(file["text"].rstrip())
        print(f"\n{SENT_NOTE}")
    if args.output:
        print("\n--- what the tool did ---")
        offset, more, printed = 0, True, False
        while more:
            answer = view.output(campaign, args.name, number, offset)
            offset, more = answer["offset"], answer["more"]
            for event in answer["events"]:
                printed = True
                first, *rest = event["text"].splitlines() or [""]
                print(f"{event['kind']:>6}  {first}")
                for line in rest:
                    print(f"        {line}")
        if not printed:
            print("(nothing printed yet)" if turn["outcome"] == "running" else "(no output on record)")
    print("\n--- reply ---")
    if turn["reply"]:
        print(turn["reply"])
    elif turn["outcome"] == "running":
        print(f"(the turn is still running; hammer agent show {campaign.name} {args.name} --output prints what it has done so far)")
    else:
        print("(no reply on record)")
    if turn["request_status"]:
        print("\n" + turn["request_status"]["text"])
    if turn["requests"]:
        print("\n--- what this turn asked hammer for ---" if turn["calls"] else "\n--- what this reply asked hammer for ---")
        for request in turn["requests"]:
            print(f"request {request['number']}, {request['title']}: {request['line']}")
            print(f"  {_became(campaign, request)}")
        print(f"One in full: hammer request show {campaign.name} N")
    print(f"\nThe turn's files: {turn['directory']}")
    if record["blocked"] and record["blocked"]["turn"] == number:
        print(f"{args.name} is blocked on this turn. To give it that input again: hammer agent retry {campaign.name} {args.name}   To drop that input: hammer agent release {campaign.name} {args.name}")
    if len(numbers) > 1 and not args.turn:
        print(f"Its other turns: hammer agent show {campaign.name} {args.name} --list")
    return 0


def _given_text(args, what, command):
    """Return the text a command was given, on its line or in a file."""
    if args.text and args.file:
        raise store.StoreError(f"give the {what} as text or with --file PATH, not both")
    if not args.text and not args.file:
        example = {"note": "what was decided and why", "answer": "your answer"}.get(what, "what to do")
        raise store.StoreError(f"give the {what} as text or with --file PATH", hint=f'{command} "{example}"')
    if args.file and not Path(args.file).is_file():
        raise store.StoreError(f"there is no file named {args.file}")
    try:
        return Path(args.file).read_text(encoding="utf-8") if args.file else args.text
    except (OSError, UnicodeDecodeError) as exc:
        raise store.StoreError(f"{args.file} cannot be read as UTF-8 text: {exc}") from exc


def _here(home, name=None):
    """Open the campaign named, or the one whose workspace is the directory this command runs in."""
    if name:
        return store.open_campaign(home, name)
    here = Path.cwd()
    found = store.campaign_for(home, here)
    if len(found) == 1:
        return store.open_campaign(home, found[0])
    if found:
        raise store.StoreError(f"{len(found)} campaigns are for this directory, {here}: {', '.join(found)}. Name the one you mean")
    others = store.campaigns(home)
    elsewhere = f". Campaigns for other directories, which you can name: {', '.join(others)}" if others else ""
    raise store.StoreError(
        f"no campaign is for this directory, {here}{elsewhere}",
        hint="hammer   (opens the page, where you start a campaign in any directory)",
    )


def _only_agent(campaign, name=None):
    """Return the agent named, or the campaign's only agent."""
    if name:
        return store.read_agent(campaign, name)["name"]
    # hammer's own agent is never the one meant: it takes no input and is named when it is wanted.
    names = [agent["name"] for agent in store.agents(campaign) if not store.is_system(agent)]
    if len(names) == 1:
        return names[0]
    if not names:
        raise store.StoreError(f"campaign {campaign.name} has no agents yet", hint=f"hammer agent add {campaign.name} lead --role {store.ROLES[0]}")
    raise store.StoreError(f"campaign {campaign.name} has {len(names)} agents: {', '.join(names)}. Name the one you mean")


def _short(args):
    """Run a short command as the agent action of the same name, for this directory's campaign and its only agent."""
    campaign = _here(store.home(), args.campaign)
    args.action, args.campaign, args.name = args.command, campaign.name, _only_agent(campaign, getattr(args, "to", None) or getattr(args, "agent", None))
    return _agent(args)


def _agent(args):
    campaign = store.open_campaign(store.home(), args.campaign)
    if args.action == "add":
        if not args.role and not args.profile:
            raise store.StoreError(
                f"give the agent a role with --role: one of {', '.join(store.AGENT_ROLES)}. A role decides which tool and model its turns ask for",
                hint=f"hammer agent add {campaign.name} {args.name} --role {store.ROLES[0]}",
            )
        agent = store.add_agent(campaign, args.name, args.profile, args.role, args.pair_set)
        print(f"Added agent {args.name} as {store.assigned(agent)}: {_chosen(store.assignment(campaign, agent))}")
        print(f'Next, give it work: hammer agent send {campaign.name} {args.name} "what to do"')
    elif args.action == "show":
        return _show(campaign, args)
    elif args.action == "withdraw":
        number, text = requests.withdraw_input(campaign, args.name, args.input)
        print(f"Took back input {store.ordinal(number)} from {args.name}; no turn will be given it. It said:")
        print(text.rstrip())
    elif args.action in ("send", "note"):
        text = _given_text(args, "note" if args.action == "note" else "input", f"hammer agent {args.action} {campaign.name} {args.name}")
        if args.action == "note":
            store.note(campaign, args.name, text)
            print(f"Recorded in the ledger of {args.name}: its notes of decisions, which each fresh session of {args.name} is given")
        else:
            number = store.queue(campaign, args.name, text)
            print(f"Queued input {store.ordinal(number)} for {args.name}")
            holder = engine.holder(campaign)
            if store.read_agent(campaign, args.name)["status"] == "blocked":
                print(f"{args.name} is blocked, so this waits: hammer campaign status {campaign.name} says why and how to carry on.")
            elif holder and holder["running"]:
                print("The engine running this campaign gives it to the agent in its next turn.")
            elif not holder or holder["here"]:
                print(f"No engine is running this campaign. Start the turn: hammer run {campaign.name}   (add --view to watch it in your browser)")
            print(f"To take it back before then: hammer agent withdraw {campaign.name} {args.name} --input {number}")
    elif args.action == "stop":
        number = store.request_stop(campaign, args.name, args.turn)
        print(f"Asked the engine to stop turn {number} of {args.name}")
    elif args.action == "renew":
        store.renew(campaign, args.name)
        print(f"{args.name} will start its next turn in a fresh session built from its records")
    elif args.action == "retry":
        requests.retry(campaign, args.name, args.new_session, args.turn)
        print(f"{args.name} will receive its unfinished input again in a new turn")
    elif args.action == "release":
        requests.release(campaign, args.name, args.turn)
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
    campaign = _here(store.home(), args.campaign)
    before = {agent["name"]: agent["turns"] for agent in store.agents(campaign)}
    viewer = _open_view(campaign, args).start() if args.view else None
    if args.watch or args.view:
        print("Running until you press Ctrl+C: turns start as input is queued.", flush=True)
    try:
        blocked = engine.Engine(campaign).run(watch=args.watch or args.view)
    finally:
        if viewer:
            viewer.close()
    print()
    _print_status(campaign)
    agents = store.agents(campaign)
    if not agents:
        print(f"This campaign has no agents. Add one: hammer agent add {campaign.name} AGENT --role {store.ROLES[0]}")
    elif not blocked and all(before.get(agent["name"]) == agent["turns"] for agent in agents):
        mine = [agent["name"] for agent in agents if not store.is_system(agent)]
        print(f'No turn ran: no agent had queued input. Give one work: hammer agent send {campaign.name} {mine[0] if mine else "AGENT"} "what to do"')
    return 1 if blocked else 0


def _interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def _answer(question, default=None, accepts=None):
    """Ask in the terminal until the answer is usable; Enter takes the default."""
    while True:
        answer = input(f"{question}{f' [{default}]' if default else ''}: ").strip() or default
        problem = "an answer is needed; Ctrl+C stops" if not answer else accepts(answer) if accepts else None
        if not problem:
            return answer
        print(f"  {problem}")


MODELS_NOTE = "These are suggestions. You can name any other model by its full name, and a tool may refuse a name it lists if your account cannot use it."


def _ask_model(key, say):
    """Ask in the terminal for the model of one tool, offering the names the tool lists."""

    def refused(value):
        return _problem_of(store.check_setting, f"models.{key}", value)

    say(f"Looking for the models {key} offers.")
    found = providers.offered(providers.provider(key))
    names = found.names
    if not names:
        return _answer(f"Model to ask {key} for, named as {key} itself accepts it", None, refused)
    say(f"Model to ask {key} for. {found.source[0].upper()}{found.source[1:]}:")
    for number, name in enumerate(names, 1):
        say(f"  {number:>2}. {name}{f'   ({key} calls this its default)' if name == found.default else ''}")
    say(f"  {MODELS_NOTE}")

    def numbered(value):
        # Only plain digits count as a number from the list; anything else is a name.
        return value.isascii() and value.isdigit()

    def problem(value):
        if numbered(value):
            return (
                None
                if 0 < int(value) <= len(names)
                else f"there are {len(names)} in the list; type a number from 1 to {len(names)}, or a model name. "
                f"A model whose name is a number is set with: hammer config set models.{key} {value}"
            )
        return refused(value)

    default = str(names.index(found.default) + 1) if found.default in names else None
    answer = _answer(f"Type a number from the list, or the full name of another model of {key}", default, problem)
    return names[int(answer) - 1] if numbered(answer) else answer


def _problem_of(check, *arguments):
    try:
        check(*arguments)
    except store.StoreError as exc:
        return str(exc)
    return None


def _choose_tool_and_model(home, campaign=None, say=print):
    """Ask in the terminal for the default tool and its model where none is set; return what the first role's turns ask for.

    A campaign's own configuration counts, so nothing is asked that it
    already answers. Not in a terminal, nothing is asked and the missing
    setting is reported.
    """
    files = store.configuration_files(home, campaign)
    for _attempt in range(3):
        try:
            return store.settle_role(files, store.ROLES[0])
        except store.StoreError as exc:
            hint = exc.hint or ""
            if not _interactive() or not ("defaults.provider" in hint or "models." in hint):
                raise
            if "defaults.provider" in hint:
                say("No AI tool is chosen yet. Looking for the ones on this machine.")
                results = [providers.probe(item) for item in providers.PROVIDERS]
                keys = [result.provider.key for result in results if result.ready and launch.implemented(result.provider.key)]
                if not keys:
                    raise store.StoreError("no installed AI tool can run turns through hammer; hammer doctor says what it found and why") from None
                key = _answer(f"AI tool to use, of those ready here ({', '.join(keys)})", keys[0], lambda value: None if value in keys else f"choose one of: {', '.join(keys)}")
                changes = {"defaults.provider": key}
            else:
                key = hint.split("models.", 1)[1].split()[0]
                changes = {f"models.{key}": _ask_model(key, say)}
            if not Path(files[0]).exists():
                store.create_configuration(home)
            store.set_values(files[0], changes)
            for name, value in changes.items():
                say(f"  Saved. The command for this: hammer config set {name} {value}")
    return store.settle_role(files, store.ROLES[0])


def _start(args):
    """Open hammer in the browser, let the operator choose or start a campaign there, and run its turns."""
    home = store.home()
    print("hammer runs AI command-line tools turn by turn, records every turn, and shows them on a page in your browser.")
    print(f"Everything it keeps is in {home}. Ctrl+C here stops it; hammer --help lists every command.")
    try:
        # Nothing is asked here: the page asks for a tool and a model where an agent is added. A campaign may carry its own choice.
        chosen = store.settle_role(store.configuration_files(home), store.ROLES[0])
        print(f"Tool and model: {_chosen(chosen)}   (change them with hammer config set, or under Roles and models on the page)")
    except store.StoreError as exc:
        if exc.hint:
            print(f"No AI tool and model are chosen for every campaign yet. The page asks for them when you add an agent; from a terminal: {exc.hint}")
        else:
            # Anything but a missing choice is a fault in the file, which the page cannot put right.
            print(f"The configuration cannot be used as it is: {exc}. Put it right in a text editor; until then no agent can be added.")
    viewer = view.Viewer(None, args.port, home=home, here=Path.cwd())
    print(f"hammer in your browser: {viewer.url}")
    print("Only this machine can reach it, and only with this address. It stops when this command stops.", flush=True)
    viewer.start()
    if not args.no_browser and not viewer.open_browser():
        print("No browser could be opened from here; copy the address into one.", flush=True)
    print("On that page, open a campaign or start a new one in the directory you choose.", flush=True)
    campaign = None
    try:
        while not viewer.chosen.wait(0.5):
            pass
        campaign = viewer.campaign
        print(f"Campaign {campaign.name}: its agents work in {campaign.workspace}")
        print(_access(campaign))
        holder = engine.holder(campaign)
        if holder and holder["running"]:
            print(f"An engine is already running this campaign (process {holder['pid']}), so this serves the page alone.", flush=True)
            while True:
                time.sleep(1)
        print(f"Running its turns as input is queued, until you press Ctrl+C. The command for this campaign alone: hammer run {campaign.name} --view", flush=True)
        try:
            engine.Engine(campaign).run(watch=True)
        except engine.EngineError as exc:
            # Another engine took the campaign first, or its record is another machine's: the page is still of use.
            print(f"hammer: {exc}. This serves the page alone, until you press Ctrl+C.", file=sys.stderr, flush=True)
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        viewer.close()
    print()
    if campaign:
        _print_status(campaign)
        print(f"To carry on: hammer   (and open {campaign.name} on the page), or hammer run {campaign.name} --view")
    return 0


class _Follower:
    """Prints what an agent's tool says and does while its turns run, for a terminal with no page open."""

    KINDS = ("says", "tool", "ok", "error")

    def __init__(self, campaign, name, after):
        self.campaign, self.name, self.after = campaign, name, after
        self.turn, self.offset = None, 0
        self._halt = threading.Event()
        self._thread = None

    def step(self):
        """Print what is new in the turn being followed, and move on to the next turn when it has ended."""
        try:
            if self.turn is None:
                newer = [number for number in store.turn_numbers(self.campaign, self.name) if number > self.after]
                if not newer:
                    return
                self.turn, self.offset = newer[0], 0
            more = True
            while more:
                answer = view.output(self.campaign, self.name, self.turn, self.offset)
                self.offset, more = answer["offset"], answer["more"]
                for event in answer["events"]:
                    if event["kind"] in self.KINDS and event["text"]:
                        first = event["text"].splitlines()[0]
                        print(f"  {event['kind']:>5}  {first[:200]}{' ...' if len(first) > 200 or chr(10) in event['text'] else ''}", file=sys.stderr, flush=True)
            if answer["outcome"] != "running":
                self.after, self.turn = self.turn, None
        except (store.StoreError, OSError):
            pass  # Read between two writes of the engine: the next step reads it whole.

    def _loop(self):
        while not self._halt.wait(0.5):
            self.step()
        self.step()

    def start(self):
        """Follow from a thread of its own, while this one runs an engine."""
        self._halt.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def halt(self):
        self._halt.set()
        if self._thread:
            self._thread.join()
            self._thread = None


def _turn_given(campaign, name, number, after=0):
    """Return the first turn after ``after`` that was given a queued input, or None while it still waits.

    A retry gives the same input to a later turn. The first turn is the one
    the input was queued for, and stays the answer whatever follows it.
    """
    for turn in store.turn_numbers(campaign, name):
        if turn > after and (store.turn_directory(campaign, name, turn) / "input" / f"{store.ordinal(number)}.md").exists():
            return turn
    return None


def _result_of(campaign, name, turn):
    """Return a turn's recorded result, or None while it has none."""
    if turn is None or not (store.turn_directory(campaign, name, turn) / "result.json").exists():
        return None
    try:
        return engine.read_result(campaign, name, turn)
    except store.StoreError:
        return None  # Read while it was being written: the next reading has it whole.


def _waits_on(campaign, name, number, after):
    """Return why a queued input will be given no turn until the operator acts, or None when one can take it."""
    problem = None
    if number not in store.inbox(campaign, name):
        problem = f"Input {store.ordinal(number)} was taken back before a turn was given it, so there is no reply."
    else:
        record = store.read_agent(campaign, name)
        if record["status"] == "blocked":
            blocked = record["blocked"]
            problem = (
                f"{name} is blocked: turn {blocked['turn']} {blocked['outcome']}, {blocked['reason'] or 'no reason on record'}. Input {store.ordinal(number)} waits until that turn is retried or released:\n"
                f"  hammer agent retry {campaign.name} {name}   (the same input again)   or   hammer agent release {campaign.name} {name}   (drop that input)"
            )
    # Read again: the turn that took this input is what empties the inbox, and may be what blocked the agent.
    return problem if problem and _turn_given(campaign, name, number, after) is None else None


def _see_through(campaign, name, number, after, say):
    """See a queued input through its turn; return (turn, result), or (None, None) once no turn will take it.

    The turn is run by the engine that is running the campaign, or by one
    started here for this agent alone that ends when the turn has. Every
    pass reads the records again, so an engine that stops, an input that is
    taken back and an agent that becomes blocked each end the wait.
    """
    follower = _Follower(campaign, name, after)
    told = ran = False
    while True:
        turn = _turn_given(campaign, name, number, after)
        result = _result_of(campaign, name, turn)
        if result is not None:
            follower.step()
            return turn, result
        holder = engine.holder(campaign)
        if holder and holder["running"]:
            if not told:
                told = True
                say(f"The engine that is running this campaign (process {holder['pid']}) gives it to {name}; waiting for the turn. Ctrl+C stops the waiting, not the turn.")
            problem = None if turn else _waits_on(campaign, name, number, after)
            if problem:
                say(problem)
                return None, None
            follower.step()
            time.sleep(0.5)
            continue
        if ran:
            say(_waits_on(campaign, name, number, after) or f"Input {store.ordinal(number)} still waits for {name}: no turn was given it. hammer campaign status {campaign.name} says why.")
            return None, None
        ran = True
        follower.start()
        try:
            # Only this agent's turns are started, and the engine ends when this input's turn has.
            # The reply is printed whole afterwards, so the engine's own first lines of it are left out.
            engine.Engine(campaign, report=lambda line: None if " replied in turn " in line.split("\n", 1)[0] else say(line), only=(name,)).run(
                until=lambda: _result_of(campaign, name, _turn_given(campaign, name, number, after)) is not None
            )
        except engine.EngineError:
            holder = engine.holder(campaign)
            if not (holder and holder["running"]):
                raise
            ran = False  # Another engine took the campaign in this moment: wait for its turn.
        finally:
            follower.halt()


def _ask(args):
    """Queue input for an agent, see its turn through, and print the reply."""
    home = store.home()
    text = _given_text(args, "input", "hammer ask")
    say = lambda line: print(line, file=sys.stderr, flush=True)  # noqa: E731
    try:
        campaign = _here(home, args.campaign)
    except store.StoreError:
        if args.campaign or not _interactive() or store.campaign_for(home, Path.cwd()):
            raise
        # A first use in a terminal: ask for what is missing, and say the command each answer stands for.
        _choose_tool_and_model(home, say=say)
        here = Path.cwd().resolve()
        say(f"A campaign is a project: one directory and the agents that work in it. This one is for {here}.")
        say("New campaigns start with Full access. Agents can run commands and change files as you outside the project. Codex runs without its sandbox. For restricted access, press Ctrl+C and use hammer campaign new NAME --restricted.")
        name = _answer("Name for the campaign", store.suggest_name(here, store.campaigns(home)), lambda value: _problem_of(store.check_name, "campaign", value))
        campaign = store.create_campaign(home, name, str(here))
        say(f"  Created. The command for this: hammer campaign new {name} --workspace {here}")
    if not store.agents(campaign) and not args.to:
        _choose_tool_and_model(home, campaign, say)
        agent = store.add_agent(campaign, "lead", None, store.ROLES[0])
        say(f"Added the campaign's first agent, lead, as {store.assigned(agent)}: {_chosen(store.assignment(campaign, agent))}. The command for this: hammer agent add {campaign.name} lead --role {store.ROLES[0]}")
    name = _only_agent(campaign, args.to)
    say(_access(campaign))
    record = store.read_agent(campaign, name)
    if record["status"] == "blocked":
        raise store.StoreError(
            f"{name} is blocked: turn {record['blocked']['turn']} {record['blocked']['outcome']}, {record['blocked']['reason']}. It takes no new input until you retry or release it",
            hint=f"hammer agent retry {campaign.name} {name}   (the same input again)   or   hammer agent release {campaign.name} {name}   (drop that input); then ask again",
        )
    after = max(store.turn_numbers(campaign, name), default=0)
    number = store.queue(campaign, name, text)
    say(f"Queued input {store.ordinal(number)} for {name}.")
    try:
        turn, result = _see_through(campaign, name, number, after, say)
    except KeyboardInterrupt:
        say(f"\nStopped waiting. A turn that an engine is running carries on; read it later with: hammer agent show {campaign.name} {name}")
        return 1
    if turn is None:
        return 1
    if isinstance(result.get("reply"), str) and result["reply"]:
        print(result["reply"])
    # The turn's own result decides, as it decides whether the agent is blocked: what later turns did is not this reply's outcome.
    outcome, reason = result.get("outcome"), result.get("reason")
    if outcome == "completed" and not reason:
        return 0
    say(f"{name}, turn {turn} {outcome}: {reason or 'no reason on record'}")
    say(f"To give it that input again: hammer agent retry {campaign.name} {name}   To drop that input: hammer agent release {campaign.name} {name}   What the tool did: hammer agent show {campaign.name} {name} --turn {turn} --output")
    return 1


def _view(args):
    campaign = _here(store.home(), args.campaign)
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
    parser = _parser()
    args = parser.parse_args(argv)

    if args.command is None and not _interactive():
        parser.print_help()
        return 0
    if args.command in parser.groups and args.action is None:
        parser.groups[args.command].print_help()
        return 0
    if args.command == "doctor":
        return _doctor()
    if args.command == "providers":
        return _providers(args)
    if args.command == "models":
        return _models(args)
    if args.command == "mcp":
        from .mcp import Server

        Server(args.home, args.campaign, args.agent, args.turn).serve(sys.stdin.buffer, sys.stdout.buffer)
        return 0
    if args.command == "skills":
        try:
            return _skills(args)
        except skills.SkillError as exc:
            print(f"hammer: {exc}", file=sys.stderr)
            return 1
    commands = {"config": _config, "campaign": _campaign, "agent": _agent, "request": _request, "task": _task, "limit": _limit, "notice": _notice, "copy": _copy, "scratch": _scratch, "run": _run, "view": _view, "start": _start, "ask": _ask}
    commands.update({name: _short for name in ("send", "show", "withdraw", "stop", "retry", "release", "renew", "note")})
    if args.command is None:
        args = parser.parse_args(["start"])
    if args.command == "status":
        # A campaign's status under the obvious name. A plan is a file: one that is there, or a path that could only be one.
        plan = args.plan
        if plan is None or not (Path(plan).is_file() or plan.endswith(".json") or "/" in plan or "\\" in plan):
            commands["status"] = lambda asked: _campaign_status(_here(store.home(), asked.plan), asked.json)
        elif args.json:
            print(f"hammer: --json prints a campaign's status, and {plan} is a plan file, which is printed as text. A campaign whose name is also a file here: hammer campaign status NAME --json", file=sys.stderr)
            return 1
    if args.command == "monitor" and not Path(args.plan).is_file():
        print(f"hammer: there is no plan file named {args.plan}. Watch a campaign with: hammer view", file=sys.stderr)
        return 1
    if args.command in commands:
        try:
            return commands[args.command](args)
        except (store.StoreError, engine.EngineError) as exc:
            print(f"hammer: {exc}", file=sys.stderr)
            if getattr(exc, "hint", None):
                print(f"  Type: {exc.hint}", file=sys.stderr)
            return 1
        except EOFError:
            print("\nhammer: the question could not be answered here; nothing more was changed", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            # Ctrl+C at a question, or in a command that waits: a sentence, not a traceback.
            print("\nhammer: stopped; nothing more was changed", file=sys.stderr)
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
