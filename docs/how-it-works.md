# How hammer works

hammer today is a foundation. It checks a machine, finds out what each
installed AI tool supports, builds and reads one headless turn for five AI
tools, and installs the skills it carries. The runtime that will use those
parts (the engine, messages, pairs, the coordinator, the console and
succession) is designed and not built.

This page shows both and marks which is which. The last two sections list the
evidence behind each claim and the commands that let you check it yourself.

The diagrams are PNG files in [diagrams](diagrams), each beside the Mermaid
source it was drawn from. To change one, edit its `.mmd` file and draw it
again on a development machine:

```sh
npx @mermaid-js/mermaid-cli -i docs/diagrams/NAME.mmd -o docs/diagrams/NAME.png -b white -s 2 -w 1600
```

## What is built and what is not

Solid boxes exist and are tested. Dashed boxes are design only.

![The parts of hammer that are built and tested, the parts that are designed and not built, and how they connect](diagrams/01-built-and-planned.png)

| Part | Where | State | What it does |
| --- | --- | --- | --- |
| Interpreter check | `src/hammer/compat.py`, `entry.py` | Built | Refuses Python older than 3.12 in one sentence before anything else loads |
| Command line | `src/hammer/cli.py` | Built | `doctor`, `providers`, `skills`, `status`, `monitor` |
| Tool probing | `src/hammer/providers.py` | Built | Finds each AI tool and reads its version and documented options |
| Turn command and reader | `src/hammer/launch.py` | Built | Turns a request into one command for one tool, and reads the session, reply and outcome from what the tool printed |
| Skills | `src/hammer/skills.py`, `src/hammer/bundle/` | Built | Carries three skills and installs them without touching files it does not own |
| Single-file build | `tools/build_pyz.py` | Built | Packs the program and its skills into `dist/hammer.pyz` |
| Plan status display | `src/hammer/plans.py` | Built (the original scaffold) | Prints a plan status file |
| Engine | [Increment 2](plans/001-peer-runtime/02-turn-engine.md) | Not built | Runs agents turn by turn with durable records |
| Messages, pairs, coordinator, console, succession | [Increments 3 to 5](plans/001-peer-runtime/00-peer-runtime.md#increments) | Not built | The peer working method itself |

**No `hammer` command runs an AI tool to do work yet.** `launch` returns a
command and reads output; it does not start the process. In the live checks a
throwaway script ran the command `launch` built and gave the output back to
`launch`. The engine will be that caller. When `doctor` says
`Ready to launch turns with: ...`, it means hammer can build and read a turn
for those tools on this machine.

Only three skills are bundled: `clarify-artifact`, `write-for-agents` and
`write-for-humans`, copied unchanged. The skills that carry the peer method
(`peer-implementation`, `peer-plan`, `peer-review`, `successor` and a
coordinator skill) are not bundled. They direct their agents to a runtime
hammer replaces, so each must be adapted to hammer's commands in the increment
that builds those commands.

## From your machine to the locked-down one

![Building one file on a development machine, copying it to the locked-down machine, and installing skills from it](diagrams/02-deployment.png)

The archive carries the skills, so the copy is the whole installation. It
needs no `pip`, no network and no link. Two other routes give the same
program: copy the `src/hammer` folder and run `python -m hammer` beside it, or
run `python -m pip install .` where `pip` is allowed.

Every route starts the same way:

![What happens when hammer starts: the interpreter check, then the command](diagrams/03-startup.png)

The modules that run before the check (`compat.py`, `entry.py`, `__main__.py`,
`__init__.py`) avoid newer syntax, so an old interpreter reaches the sentence
instead of a syntax error. This was observed on Python 3.9 and 3.11.

## How hammer decides what a tool supports

hammer does not infer support from a version number. It asks the installed
executable for its help text and looks for each option it would use.

![The sequence of commands hammer runs to probe an installed AI tool](diagrams/04-probe-sequence.png)

Each tool has a table of capabilities, each tied to the option that provides
it, and a short list of capabilities a turn cannot do without. The result
decides what `doctor` prints:

![How a probe result becomes not found, not available, not established, ready, or ready and unverified](diagrams/05-readiness.png)

| Tool | Executable | Required for a turn | Baseline |
| --- | --- | --- | --- |
| Copilot | `copilot` | `--prompt`, `--output-format`, `--resume` | 1.0.125 |
| Claude Code | `claude` | `--print`, `--output-format`, `--verbose`, `--resume` | 2.1.358 |
| Codex | `codex` | `exec --json`, the `resume` subcommand and its `--json` | 0.180.0 |
| Antigravity | `agy` or `antigravity` | `--print`, `--output-format`, `--conversation` | 1.6.5 |
| Grok | `grok` | `--single`, `--output-format`, `--resume` | none |

The baseline is the oldest version on which hammer has evidence. `doctor`
reports whether the installed version is older, and that never decides
readiness: an older version that documents the options is ready, and a newer
one that dropped an option is not. Copilot is always run with
`COPILOT_AUTO_UPDATE=false`, so the version probed is the version that would
run a turn; without it the Copilot installed here hands over to a newer
downloaded build.

## One turn

A turn is one run of an AI tool that processes a prompt and exits. The first
turn starts a session. A later turn resumes that session by the identity the
tool reported, so the agent keeps its context although nothing runs between
turns.

![A first turn and a later turn between the caller, launch and the AI tool](diagrams/06-turn-sequence.png)

### The command for each tool

`P` is the prompt, `S` the session and `DIR` the working directory.

| Tool | New turn | Resumed turn |
| --- | --- | --- |
| Copilot | `copilot --prompt P --output-format json --session-id S --no-ask-user` | `copilot --resume S --prompt P --output-format json --no-ask-user` |
| Claude Code | `claude --print P --output-format stream-json --verbose --session-id S` | `claude --print P --output-format stream-json --verbose --resume S` |
| Codex | `codex exec --json --skip-git-repo-check --cd DIR P` | `codex exec resume --json --skip-git-repo-check S P` |
| Antigravity | `agy --print P --output-format stream-json` | `agy --conversation S --print P --output-format stream-json` |
| Grok | `grok --single P --output-format streaming-json --session-id S` | `grok --single P --output-format streaming-json --resume=S` |

Copilot, Claude Code and Grok let the caller choose the identity of a new
session. Codex and Antigravity assign one, which hammer reads from the first
turn's output.

A request may also ask for a model, a reasoning effort, the use of every tool
without confirmation, and access to further directories:

| Tool | Model | Effort | Every tool without confirmation | Another directory |
| --- | --- | --- | --- | --- |
| Copilot | `--model` | `--reasoning-effort` | `--allow-all-tools` | `--add-dir` |
| Claude Code | `--model` | `--effort` | `--permission-mode bypassPermissions` | `--add-dir` |
| Codex | `--model` | `--effort` | `--dangerously-bypass-approvals-and-sandbox` | `--add-dir`, on a new turn only in 0.180.0 |
| Antigravity | `--model` | `--effort` | `--dangerously-skip-permissions` | `--add-dir` |
| Grok | `--model` | `--reasoning-effort` | `--always-approve` | `--add-dir` |

hammer chooses no model and holds no model list. Without a request for it, a
turn runs with the tool's own default model and permissions.

### What hammer refuses

hammer never drops or replaces something a request asked for. It refuses the
turn and names the reason.

![The checks a turn request passes before hammer returns a command, each of which can refuse it](diagrams/07-refusals.png)

The prompt rules exist because every prompt reaches a tool as a command-line
argument. Windows limits a command line's length and a `.cmd` shim re-parses
its arguments, so the prompt only points to a brief file and the brief can be
any length and contain anything.

### What hammer reads from the output

Each tool prints one JSON record per line. hammer takes the session and the
model from what the tool reported, never from what was requested.

| Tool | Session | Reply | Model | Finished or failed |
| --- | --- | --- | --- | --- |
| Copilot | `session.start`, `result` | The session's own last non-empty `assistant.message`; a subagent's is ignored | Named in that message | `result` record's `exitCode`; `session.error` messages |
| Claude Code | `session_id` on its records | `result` text, else the last top-level assistant text | Named in the opening `system` record | `result` record's `is_error` |
| Codex | `thread.started` | The last completed `agent_message` | Not reported | `turn.completed`, or `turn.failed` and `error` |
| Antigravity | `init`, `result` | `result` record's `response` | Not reported | `result` record's `status` |
| Grok | `end` | The `text` records joined | `end` record's usage, when it names exactly one model | `end` without an error, or `end` with one and `error` |

The outcome hammer reports is 0 when the tool said the turn finished, nonzero
when it said the turn failed, and absent when it said neither, which is what
output cut short looks like. Lines that are not JSON objects are skipped.

Two consequences matter for the engine. Codex and Antigravity do not say
which model answered, so hammer cannot confirm the model on those tools. And
Copilot repeats a requested model at the start of a session even when that
model is unavailable, so hammer takes Copilot's model only from a reply.

## Skills

Skills travel inside the program and are copied into the directory where a
tool loads skills. Nothing is linked.

![How a skill travels from its source checkout into the bundle and then into a tool's skill directory](diagrams/08-skill-flow.png)

`provenance.json` records the source commit and the SHA-256 of every file of
a skill copied unchanged, and the suite compares the bundle with it. Before a
skill is accepted into the bundle it must load on every supported tool: a
`SKILL.md` of at most 15,000 characters (beyond that Copilot cuts skills from
its prompt), a name equal to its folder, a description of at most 1,024
characters, and only the frontmatter keys every tool accepts.

Installation writes `.hammer-skills.json` beside the skills, recording the
digest of every file it wrote. That record is how hammer tells its own files
from yours. Before writing anything it classifies each skill's destination:

| The destination is | Meaning | `install` | `install --force` | `uninstall` | `uninstall --force` |
| --- | --- | --- | --- | --- | --- |
| absent | Nothing there | Installed | Installed | Reported already absent | Reported already absent |
| intact | Recorded, and the files match the record | Replaced if the bundle differs, else unchanged | The same | Removed | Removed |
| changed | Recorded, but a file differs from the record | Conflict | Replaced | Conflict | Removed |
| foreign | Exists and is not in the record | Conflict | Replaced | Not offered: hammer removes only what it recorded | The same |
| a link | A symbolic link or a Windows junction | Conflict | Conflict | Conflict | Conflict |

One conflict stops the whole command before the first write, so an
installation is never left half done. A link is never followed or removed,
because it points into another installation. A record hammer cannot read
stops every action and is left as it is.

Where each tool's skills go is listed in
[compatibility](compatibility.rst#skill-directories).

## The runtime that is designed and not built

Nothing in this section exists as code. It is the design the foundation was
built for, taken from the [plan](plans/001-peer-runtime/00-peer-runtime.md)
and the [architecture](architecture.rst).

### Who talks to whom

![The designed runtime: operator, console, engine, campaign directory, coordinator and two pairs](diagrams/09-runtime-topology.png)

An agent never waits and never talks to another agent directly. During its
turn it runs `hammer` commands that write request files (a question, an
answer, a handover, a completion report, or for the coordinator a new pair)
and then its turn ends. The engine delivers each request in the recipient's
next turn. There is no server or socket, so this works in a shell that can
only write files, and the campaign survives the engine being stopped.

### Why it is built this way

The design answers what went wrong in the recorded use of the peer skills:

| What went wrong | What the design does about it |
| --- | --- |
| Workers ended a turn without reporting, 157 times | When a turn ends, the engine checks what that turn owed and says so in the next turn or to the operator |
| Workers were left with a question nobody answered, 139 times | Only the engine waits; an unanswered question is a visible state on the console |
| Succession reminders came from hooks that fired late or failed, with first generations reaching 198 turns | The engine starts every turn, so it counts them itself and needs no hook |
| Quotas ran out and pairs had to move to other models in mid-run | Roles map to operator-defined profiles that can be changed during a run |
| Long arguments and quoting failed on Windows | A prompt is a one-line pointer to a brief file |

### An agent's turns

This is the contract of [Increment 2](plans/001-peer-runtime/02-turn-engine.md).

![The designed states of an agent: idle, queued, running and blocked](diagrams/10-agent-states.png)

A blocked agent carries its reason. The engine never retries by itself and
never changes a model, effort or permission to make a turn succeed.

### A pair

![The designed sequence of turns for a pair, from independent positions to joint completion](diagrams/11-pair-sequence.png)

The skills carry the judgment. The engine carries what the skills used to ask
agents to remember: whose turn it is, which positions are frozen and how many
rounds a disagreement has used.

### Succession

![The designed sequence that replaces an agent's session with a fresh successor](diagrams/12-succession-sequence.png)

One session owns a task at a time. This applies to any long-lived agent: a
coordinator, a driver or a companion. Whether Copilot's headless output
reports compactions has not been observed; if it does not, the turn count
alone triggers succession on Copilot.

## What was observed

Everything below ran on Windows 11.

| Claim | Evidence |
| --- | --- |
| The suite passes | 79 tests on Python 3.12.10 and on Python 3.13.12 |
| An old interpreter is refused in one sentence | Run on Python 3.9 and 3.11, including from `hammer.pyz` |
| The single file runs and carries the skills | `python dist/hammer.pyz doctor`; `SingleFileTests` installs skills from inside the archive |
| A Copilot turn runs and resumes | Live on 1.0.125 through `launch`: the resumed turn kept the session and recalled the first turn |
| A Claude Code turn runs and resumes | Live on 2.1.358 through `launch`, the same check |
| A Codex turn runs and resumes | Live on 0.180.0 through `launch`, the same check |
| An Antigravity turn runs and resumes | Live on 1.6.7 through `launch`; run directly on 1.6.5 |
| A failed turn is read as failed | Recorded Codex and Grok failures are replayed in the suite. The Antigravity case is modeled on a failure seen on 1.6.5. The Claude Code case is written by hand: no failed Claude Code turn was observed |
| Copilot loads skills hammer installed | `copilot skill list` on 1.0.125 showed them enabled in a project |
| Nothing shipped depends on Orca or Node.js | `tests/test_independence.py` scans every file under `src/hammer` |

Each live check used a short prompt, the tool's default model and its default
permissions.

Not verified:

- **Python 3.14.5.** It is not installed here. The suite has not run on it.
- **A successful Grok turn.** The service refused the turn because the
  account's usage balance was exhausted. hammer's reading of a successful Grok
  turn follows the guide Grok installs, and `doctor` marks Grok unverified.
- **Permission and directory options.** No live turn used the options that
  run every tool without confirmation or grant another directory. A real
  agent turn needs them: a headless Copilot turn denies any tool use that no
  rule allows.
- **Copilot 1.0.129 turns.** Its option list equals that of 1.0.125; no turn
  ran on it through hammer.
- **Skills in the other four tools.** No hammer-installed skill has been
  loaded in Claude Code, Codex, Antigravity or Grok.
- **The target machine, Linux and macOS.**

[Compatibility](compatibility.rst) keeps the full record per tool.

## Check it yourself

From the repository root, in PowerShell:

```powershell
$env:PYTHONPATH = 'src'
python -m unittest discover -s tests      # the suite
python -m hammer doctor                   # this machine's tools, as hammer sees them
python -m hammer providers --probe        # the same probe without the skill report
python tools/build_pyz.py                 # writes dist\hammer.pyz
python dist\hammer.pyz doctor             # the single file gives the same answer
```

To see installation behave without touching a real skill directory, use a
scratch folder:

```powershell
python -m hammer skills install --dest $env:TEMP\hammer-skills
python -m hammer skills verify --dest $env:TEMP\hammer-skills
python -m hammer skills uninstall --dest $env:TEMP\hammer-skills
```

To read the exact command hammer would run for a tool without running it:

```powershell
python -c "from hammer import providers, launch; p = providers.probe(providers.provider('copilot')); print(launch.turn_command(p, launch.TurnRequest('Read the brief at brief.md and follow it.', '.')).argv)"
```
