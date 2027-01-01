"""Wire the stand-in tool into an engine in place of an installed AI tool."""

import sys
from dataclasses import replace
from pathlib import Path

from hammer import engine, launch, providers, store

TOOL = str(Path(__file__).with_name("stand_in_tool.py"))
PROFILES = '[profiles.main]\nprovider = "copilot"\nmodel = "model-a"\n'


def probe(key=None, without=()):
    """A probe of a tool that documents everything the asked-for tool does, less the named capabilities.

    The tool is Copilot unless another is named, so a test that moves a role
    to another tool gets that tool's session handling and its output format.
    """
    item = providers.provider(key or "copilot")
    return providers.Probe(item, sys.executable, "stand-in 1.0.0", (1, 0, 0), {name: name not in without for name in item.capabilities})


def command(state, mcp=False):
    """Return a replacement for ``launch.turn_command`` that runs the stand-in tool."""

    def build(probe, request):
        argv = [sys.executable, TOOL, str(state), "--format", probe.provider.key]
        if request.session:
            argv += ["--session", request.session]
        if request.resume:
            argv.append("--resume")
        if request.model:
            argv += ["--model", request.model]
        if mcp:
            built = launch.turn_command(probe, request)
            if built.agent_tools:
                argv.extend(["--mcp", str(request.server.directory / "mcp.json")])
            return replace(built, argv=(*argv, request.prompt))
        return launch.TurnCommand((*argv, request.prompt), request.cwd, {})

    return build


def no_models(_key):
    """Stand in for a machine with no tools installed."""
    return None


def make_engine(campaign, state, report=None, only=None, models=no_models):
    return engine.Engine(campaign, probe=probe, models=models, command=command(state), report=report or (lambda _line: None), poll_seconds=0.05, only=only)


if __name__ == "__main__":
    # Run an engine in a process of its own, so that a test can end it mid-turn.
    home, name, state = sys.argv[1:4]
    make_engine(store.open_campaign(home, name), state).run()
