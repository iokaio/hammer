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

This is the foundation, not yet the runtime. hammer can:

- check a machine and say whether it can run agent turns (`hammer doctor`);
- probe each installed AI tool for its version and the options it documents;
- build the command for a headless turn, new or resumed, and read what the
  turn printed, for GitHub Copilot CLI, Claude Code, Codex, Antigravity and
  Grok;
- install, verify and remove the skills it carries;
- display a plan status file.

A new turn and a resumed turn have run on live Copilot CLI 1.0.125, Claude
Code 2.1.358, Codex 0.180.0 and Antigravity 1.6.7 on Windows. No successful
Grok turn has been observed, and hammer says so wherever it lists Grok.
[Compatibility](docs/compatibility.rst) lists what is verified on which
versions.

No `hammer` command runs a turn yet: the engine that starts agents, exchanges
messages between them, coordinates pairs and replaces an agent with a
successor is the next increment of the plan.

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

## Commands

```sh
hammer doctor                                  # check Python, AI tools and skills
hammer providers [--probe]                     # list AI tools; --probe runs each one
hammer skills list                             # skills carried in this copy
hammer skills install [NAME ...] --provider copilot [--scope project]
hammer skills verify --provider copilot
hammer skills uninstall [NAME ...] --provider copilot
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
