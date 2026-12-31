# hammer

hammer is a Python program for running coordinated AI work on a machine where
you can install nothing else. It needs Python 3.12 or later and an AI
command-line tool that is already there, such as GitHub Copilot CLI. It uses
only the Python standard library and depends on no other orchestration
product: it does not use, call or require Orca or Node.js.

The goal is the working method of the peer skills: a coordinator you talk to,
which assigns planning pairs and implementation pairs and is replaced by a
fresh successor before its context degrades. The
[plan](docs/plans/001-peer-runtime/00-peer-runtime.md) describes that goal and
the order of work; the [architecture](docs/architecture.rst) describes the
design. [How hammer works](docs/how-it-works.md) explains what is built, with
diagrams and the evidence behind each claim.

## What works today

hammer runs agents turn by turn; it does not yet let them work together.
hammer can:

- check a machine and say whether it can run agent turns (`hammer doctor`);
- probe each installed AI tool for its version and the options it documents;
- build the command for a headless turn, new or resumed, and read what the
  turn printed, for GitHub Copilot CLI, Claude Code, Codex, Antigravity and
  Grok;
- run a campaign's agents through recorded turns: each agent's queued input
  becomes one turn of its AI tool, later turns continue the same session, and
  a turn that fails, runs too long or is interrupted leaves the agent blocked
  with the reason until you retry or release it;
- give an agent a fresh session, built from the records of its turns and the
  decisions you noted, after 40 turns or 3 compactions or when you ask;
- take each tool's model from a text file you edit;
- install, verify and remove the skills it carries;
- display a plan status file.

A new turn and a resumed turn have run on live Copilot CLI 1.0.125, Claude
Code 2.1.358, Codex 0.180.0 and Antigravity 1.6.7 on Windows. No successful
Grok turn has been observed, and hammer says so wherever it lists Grok.
[Compatibility](docs/compatibility.rst) lists what is verified on which
versions.

`hammer run` has completed two turns in one session on live Copilot CLI
1.0.125 and on Codex 0.180.0. A fresh session has been given only to the
stand-in tool of the test suite, not yet to a real tool. Agents cannot yet
send each other messages, work as pairs or be directed by a coordinator;
those are the next increments of the plan.

## Put it on a locked-down machine

Build one file on a machine where you develop, then copy it:

```sh
python tools/build_pyz.py          # writes dist/hammer.pyz
```

On the target machine, the file is the whole installation:

```sh
python hammer.pyz doctor
python hammer.pyz skills install --provider copilot
```

`doctor` ends with `Ready to launch turns with: ...` when Python is new enough
and an installed AI tool documents what hammer needs. `--provider` also takes
`claude`, `codex`, `antigravity` and `grok`. Copying the
`src/hammer` folder works as well; run it with `python -m hammer` from the
folder that contains it. Where `pip` is allowed, `python -m pip install .`
adds a `hammer` command.

## Run agents

Say which model each AI tool should use, once:

```sh
hammer config init        # writes config.toml in the hammer home
```

Open the file it names and fill it in. hammer ships no model names:

```toml
[models]
copilot = "the-model-name"

[profiles.main]
provider = "copilot"
```

A profile is a named choice of tool for an agent. It uses the tool's model
from `[models]` unless it sets `model` itself, and it may set `effort`. Then
create a campaign for a directory, add an agent, give it input and run:

```sh
hammer campaign new demo --workspace path/to/project
hammer agent add demo alpha --profile main
hammer agent send demo alpha --file brief.md
hammer run demo
hammer campaign status demo
```

Everything a campaign knows is kept in the hammer home, `~/.hammer` unless
`HAMMER_HOME` names another directory, and nothing is written into the
project. A blocked agent waits for `hammer agent retry` or
`hammer agent release`.

An agent's session is replaced by a fresh one after 40 turns or 3
compactions, so its context does not degrade. The fresh session is given the
agent's original instructions, every note you recorded with
`hammer agent note`, a line for each earlier turn and the latest five turns
in full. `hammer agent renew` asks for one at the next turn.

## Commands

```sh
hammer doctor                                  # check Python, AI tools and skills
hammer providers [--probe]                     # list AI tools; --probe runs each one
hammer skills list                             # skills carried in this copy
hammer skills install [NAME ...] --provider copilot [--scope project]
hammer skills verify --provider copilot
hammer skills uninstall [NAME ...] --provider copilot
hammer config init                             # write a config.toml to fill in
hammer config show [CAMPAIGN]                  # each tool's model, and the profiles
hammer campaign new NAME --workspace DIR [--time-limit MINUTES] [--concurrency N] [--allow-all-tools]
                                               #   [--renew-turns N] [--renew-compactions N]
hammer campaign list
hammer campaign status NAME                    # each agent's status, turns and block reason
hammer agent add CAMPAIGN NAME --profile PROFILE
hammer agent send CAMPAIGN NAME TEXT           # or --file PATH
hammer agent retry CAMPAIGN NAME [--new-session]
hammer agent release CAMPAIGN NAME
hammer agent renew CAMPAIGN NAME               # a fresh session at the next turn
hammer agent note CAMPAIGN NAME TEXT           # a decision and its reason; or --file PATH
hammer run CAMPAIGN [--watch]                  # run turns; --watch waits for more input
hammer status examples/plan.json               # show a plan status file
hammer monitor examples/plan.json --interval 5 # reread it until Ctrl-C
```

Skills are copied, never linked. hammer records what it installed in the
destination and replaces or removes only its own unmodified files; `--force`
overrides that, and `--dest DIR` names a skill directory directly.

## Develop

Run the tests from the repository root:

```sh
PYTHONPATH=src python -m unittest discover -s tests
```

In PowerShell, set the variable first: `$env:PYTHONPATH = 'src'`.

[AGENTS.md](AGENTS.md) holds the rules for changing this repository.
