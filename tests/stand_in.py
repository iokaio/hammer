"""Wire the stand-in tool into an engine in place of an installed AI tool."""

import sys
from pathlib import Path

from hammer import engine, launch, providers, store

TOOL = str(Path(__file__).with_name("stand_in_tool.py"))
PROFILES = '[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\n'


def probe(_key=None, without=()):
    """A probe of a tool that documents everything Copilot does, less the named capabilities."""
    item = providers.provider("copilot")
    return providers.Probe(item, sys.executable, "stand-in 1.0.0", (1, 0, 0), {name: name not in without for name in item.capabilities})


def command(state):
    """Return a replacement for ``launch.turn_command`` that runs the stand-in tool."""

    def build(_probe, request):
        argv = [sys.executable, TOOL, str(state)]
        if request.session:
            argv += ["--session", request.session]
        if request.resume:
            argv.append("--resume")
        if request.model:
            argv += ["--model", request.model]
        return launch.TurnCommand((*argv, request.prompt), request.cwd, {})

    return build


def make_engine(campaign, state, report=None):
    return engine.Engine(campaign, probe=probe, command=command(state), report=report or (lambda _line: None), poll_seconds=0.05)


if __name__ == "__main__":
    # Run an engine in a process of its own, so that a test can end it mid-turn.
    home, name, state = sys.argv[1:4]
    make_engine(store.open_campaign(home, name), state).run()
