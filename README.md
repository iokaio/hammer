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
diagrams, screen captures and the evidence behind each claim.

**[How to use hammer](docs/how-to-use.md)** walks through a first campaign
with real transcripts: starting it, running it, watching it, and carrying
on after a restart, a stopped engine or a failed turn.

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
- take the tool and model of each role (coordinator, coordinator reviewer,
  troubleshooter, and sets of peer writer and peer reviewer) from a text
  file you edit, or change from the command line or the browser;
- show a campaign in your browser, where you read every turn, follow the
  running one, steer an agent, stop its turn and set each role's model;
- install, verify and remove the skills it carries;
- display a plan status file.

A new turn and a resumed turn have run on live Copilot CLI 1.0.125, Claude
Code 2.1.358, Codex 0.180.0 and Antigravity 1.6.7 on Windows. No successful
Grok turn has been observed, and hammer says so wherever it lists Grok.
[Compatibility](docs/compatibility.rst) lists what is verified on which
versions.

`hammer run` has completed two turns in one session on live Copilot CLI
1.0.125 and on Codex 0.180.0. On Codex 0.180.0 a turn whose engine was
killed was recorded as interrupted by the next engine and retried in the
same session. A fresh session has started on Codex and read the records it
was given, but its first turn was refused by the service; a fresh session's
first turn has completed only on the stand-in tool of the test suite. The
browser view has been driven in Chrome against the stand-in tool, and has
followed one real Codex turn as it ran. It has not been tried with a screen
reader. Agents cannot yet send each other messages, work as pairs or be
directed by a coordinator; those are the next increments of the plan, and
until then a role decides only which tool and model an agent's turns ask
for.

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

Say once which tool and model each role uses:

```sh
hammer config init        # writes config.toml in the hammer home
```

Open the file it names and fill it in. hammer ships no model names. With one
tool installed, the roles differ only in the model each one sets:

```toml
[defaults]
provider = "copilot"

[models]
copilot = "the-model-name"

[roles.coordinator]
model = "a-larger-model"

[pairs.default.writer]
model = "a-fast-model"

[pairs.default.reviewer]
model = "a-careful-model"
```

The roles are `coordinator`, `coordinator-reviewer`, `troubleshooter`,
`peer-writer` and `peer-reviewer`. A role uses its own `provider`, `model`
and `effort` where it sets them, else the tool under `[defaults]` and that
tool's model under `[models]`. A peer writer and reviewer are set together
as a pair set; `[pairs.planning.writer]` starts a second set named
`planning`. The same values can be set with
`hammer config set roles.coordinator.model NAME` or in the browser view,
and both keep the file's comments. A change applies from each agent's next
turn.

Then create a campaign for a directory, add an agent, give it input and run:

```sh
hammer campaign new demo --workspace path/to/project
hammer agent add demo lead --role coordinator
hammer agent send demo lead --file brief.md
hammer run demo --view
hammer campaign status demo
```

`--view` keeps the engine running and opens a page in your browser that shows
every agent and turn and has a button for each intervention.
`hammer view demo` opens the same page from another terminal. Only your
machine can reach the page, and only with the address hammer prints.

Everything a campaign knows is kept in the hammer home, `~/.hammer` unless
`HAMMER_HOME` names another directory, and nothing is written into the
project. A blocked agent waits for `hammer agent retry` or
`hammer agent release`.

After a restart or a stopped engine, run `hammer campaign status demo` and
then `hammer run demo` again: queued input is still queued, a turn that was
cut off is recorded as interrupted, and `hammer agent retry` gives its agent
the same input again in the same session.
[How to use hammer](docs/how-to-use.md#6-carry-on-after-an-interruption)
covers each kind of interruption.

An agent's session is replaced by a fresh one after 40 turns or 3
compactions, so its context does not degrade. The fresh session is given the
agent's original instructions, every note you recorded with
`hammer agent note`, a line for each earlier turn and the latest five turns
in full. `hammer agent renew` asks for one at the next turn.

## Commands

`hammer --help` lists the commands and the order of a first run, and
`hammer COMMAND --help` and `hammer COMMAND ACTION --help` explain each one.

```sh
hammer doctor                                  # check Python, AI tools and skills
hammer providers [--probe]                     # list AI tools; --probe runs each one
hammer skills list                             # skills carried in this copy
hammer skills install [NAME ...] --provider copilot [--scope project]
hammer skills verify --provider copilot
hammer skills uninstall [NAME ...] --provider copilot
hammer config init                             # write a config.toml to fill in
hammer config show [CAMPAIGN]                  # the tool and model each role uses
hammer config set KEY VALUE [--campaign NAME]  # for example roles.coordinator.model
hammer config unset KEY [--campaign NAME]
hammer campaign new NAME --workspace DIR [--time-limit MINUTES] [--concurrency N] [--allow-all-tools]
                                               #   [--renew-turns N] [--renew-compactions N]
hammer campaign list
hammer campaign status NAME                    # each agent's status, turns and block reason; whether an engine runs
hammer agent add CAMPAIGN NAME --role ROLE [--set NAME]   # or --profile PROFILE
hammer agent send CAMPAIGN NAME TEXT           # or --file PATH
hammer agent retry CAMPAIGN NAME [--new-session]
hammer agent release CAMPAIGN NAME
hammer agent stop CAMPAIGN NAME [--turn N]     # end the agent's running turn, or only turn N
hammer agent renew CAMPAIGN NAME               # a fresh session at the next turn
hammer agent note CAMPAIGN NAME TEXT           # a decision and its reason; or --file PATH
hammer run CAMPAIGN [--watch] [--view]         # run turns; --watch waits for more input
hammer view CAMPAIGN [--port N] [--no-browser] # the campaign in your browser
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

## Contribute

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md)
says how to propose a change and what a change must keep true,
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) says how we treat each other, and
[SECURITY.md](SECURITY.md) says how to report a vulnerability privately.
[CHANGELOG.md](CHANGELOG.md) lists what each version changed.

## License

hammer is licensed under the [Apache License 2.0](LICENSE). The skills it
carries under `src/hammer/bundle/skills` are copied unchanged from the peer
skills project under the MIT License, whose text is in
[`src/hammer/bundle/LICENSE-peer-skills-and-workflows`](src/hammer/bundle/LICENSE-peer-skills-and-workflows);
`src/hammer/bundle/provenance.json` records the commit each came from.
