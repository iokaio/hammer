# How hammer works

hammer today runs agents one turn at a time and records every turn. It
checks a machine, finds out what each installed AI tool supports, runs a
campaign's agents through headless turns of those tools, gives an agent a
fresh session built from its records when its context has aged, and installs
the skills it carries. What makes agents work together (messages, pairs, the
coordinator and the console) is designed and not built.

This page shows both and marks which is which. The last two sections list the
evidence behind each claim and the commands that let you check it yourself.

The diagrams are PNG files in [diagrams](diagrams), each beside the Mermaid
source it was drawn from. To change one, edit its `.mmd` file and draw it
again on a development machine:

```sh
npx @mermaid-js/mermaid-cli -i docs/diagrams/NAME.mmd -o docs/diagrams/NAME.png -b white -s 2 -w 1600
```

Pictures 14 to 16 are screenshots of the mockup pages in [mockups](mockups),
which hold invented sample data. To change one, edit its HTML file and take
the screenshot again with a browser.

## What is built and what is not

Solid boxes exist and are tested. Dashed boxes are design only.

![The parts of hammer that are built and tested, the parts that are designed and not built, and how they connect](diagrams/01-built-and-planned.png)

| Part | Where | State | What it does |
| --- | --- | --- | --- |
| Interpreter check | `src/hammer/compat.py`, `entry.py` | Built | Refuses Python older than 3.12 in one sentence before anything else loads |
| Command line | `src/hammer/cli.py` | Built | `doctor`, `providers`, `config`, `campaign`, `agent`, `run`, `skills`, `status`, `monitor` |
| Tool probing | `src/hammer/providers.py` | Built | Finds each AI tool and reads its version and documented options |
| Turn command and reader | `src/hammer/launch.py` | Built | Turns a request into one command for one tool, and reads the session, reply and outcome from what the tool printed |
| Skills | `src/hammer/skills.py`, `src/hammer/bundle/` | Built | Carries three skills and installs them without touching files it does not own |
| Single-file build | `tools/build_pyz.py` | Built | Packs the program and its skills into `dist/hammer.pyz` |
| Plan status display | `src/hammer/plans.py` | Built (the original scaffold) | Prints a plan status file |
| Campaign storage and configuration | `src/hammer/store.py` | Built, not yet landed | Keeps campaigns, agents, inboxes and turn records on disk, and reads each tool's model and the profiles from `config.toml` |
| Process control | `src/hammer/process.py` | Built, not yet landed | Runs a tool to its end, its time limit or a stop, and ends everything it started |
| Engine | `src/hammer/engine.py` | Built, not yet landed | Runs agents turn by turn, records each outcome, blocks an agent when a turn goes wrong, and renews an agent's session from its records |
| Messages, pairs, coordinator, console, troubleshooting agent | [The plan's increments](plans/001-peer-runtime/00-peer-runtime.md#increments) | Not built | The peer working method itself |
| Spy consoles, static report, browser view, stopping one turn | [Watching and steering a campaign](#watching-and-steering-a-campaign) | Proposed, not built | Let you read what any agent is doing and has done, and act on it without touching the agent's tool |

"Not yet landed" means the code is on the `feat/build` branch and has not
been merged.

**hammer runs agents, and the agents cannot yet reach each other.** You give
an agent its input, `hammer run` gives it a turn, and you read the reply.
Nothing passes a message from one agent to another, so there are no pairs
and no coordinator yet.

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

![A first turn and a later turn between the engine, launch and the AI tool](diagrams/06-turn-sequence.png)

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
turn and names the reason. A tool that did not answer when hammer asked for
its version and help text is refused as well, with what went wrong; `doctor`
applies the same test.

![The checks a turn request passes before hammer returns a command, each of which can refuse it](diagrams/07-refusals.png)

The prompt rules exist because every prompt reaches a tool as a command-line
argument. Windows limits a command line's length and a `.cmd` shim re-parses
its arguments, so the prompt only points to a brief file and the brief can be
any length and contain anything. Every other argument is held to the same
rule: a model name, a session or a directory that holds a control character,
or a character a shim would re-parse, is refused before anything runs.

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
output cut short looks like. A result record whose status is missing or is
not of the expected kind says neither. Lines that are not JSON objects are
skipped.

Two consequences matter for the engine. Codex and Antigravity do not say
which model answered, so hammer cannot confirm the model on those tools. And
Copilot repeats a requested model at the start of a session even when that
model is unavailable, so hammer takes Copilot's model only from a reply.

## Running agents

### Which model each tool uses

`hammer config init` writes `config.toml` in the hammer home, listing every
tool with nothing chosen. You edit it:

```toml
[models]
copilot = "the-model-name"
codex = "another-model-name"

[profiles.main]
provider = "copilot"

[profiles.second]
provider = "copilot"
model = "a-different-model"
effort = "high"
```

`[models]` names the model hammer asks a tool for on every turn it runs with
that tool. A profile is the named choice of tool an agent is given. It uses
its tool's model from `[models]` unless it sets one itself, which is how two
agents on one tool can use two models. A profile with no model anywhere is
refused with both places to set one named. hammer ships no model names, and
passes the model on every turn, so the model is fixed by your file even on
the tools that do not report which model answered. A campaign may have a
`config.toml` of its own, which wins over the home's.

### Where a campaign lives

Everything is under the hammer home, `~/.hammer` unless `HAMMER_HOME` names
another directory. Nothing is written into the project.

```text
<home>/config.toml                 each tool's model, and profiles
<home>/campaigns/<name>/
  campaign.json                    workspace and settings
  config.toml                      this campaign's own models and profiles (optional)
  engine.lock                      who runs this campaign; present while an engine does
  engine.guard                     the file the running engine holds locked
  agents/<agent>/
    agent.json                     profile, session, status, turn and input counts, block reason
    agent.guard                    locked for the moment anything changes this agent
    ledger.md                      decisions and reasons, given to every fresh session
    inbox/001.md ...               queued input, oldest first
    turns/001/
      input/001.md ...             the queued input this turn took
      brief.md                     what the tool was told to read
      command.json                 the exact command, and what was requested
      output.jsonl                 everything the tool printed
      stderr.txt
      result.json                  outcome, reason, session, reply, model, times,
                                   compactions, how the tool's processes were held
```

A finished turn's directory is never changed. hammer does not hold the
conversation itself: that stays in the AI tool's own session store, and
hammer keeps the session's identity and resumes it by that.

### What happens to queued input

![The path from queued input through a turn to a completed turn or a blocked agent](diagrams/13-engine-turn.png)

One turn takes everything queued for the agent at that moment, in order. The
prompt on the command line is one line naming the brief file. The tool runs
in the campaign's workspace and is granted the agent's directory where it
documents a way to grant one.

The engine is the only thing that waits, and it holds no state of its own
between passes: it reads the files each time, so `hammer agent send` works
while it runs and a new engine continues where a stopped one left off.

One engine runs a campaign at a time. The engine holds an operating-system
lock on `engine.guard` for as long as it lives, so a second engine refuses
and names the process that holds the campaign, and an engine that dies holds
nothing. Each change to an agent's files, by the engine or by a command, is
made while holding that agent's `agent.guard` in the same way, so a command
typed while the engine works never undoes what the engine wrote.

An input's number is never used twice, and an input appears in the inbox
only when it is complete.

A turn's `result.json` is the authority on how the turn ended. If the engine
stops after writing it and before updating the agent, the next engine reads
the result and applies it, so a failure still blocks the agent and a session
the turn started is still kept. A turn with no result is recorded as
interrupted, with whatever session the tool had already reported.

### An agent's states

![An agent's states: idle, queued, running and blocked, and what moves it between them](diagrams/10-agent-states.png)

A blocked agent carries its reason and runs nothing until you act.
`hammer agent retry` delivers the unfinished input again in a new turn of
the same session, or of a fresh one with `--new-session`;
`hammer agent release` clears the block without delivering it again and
leaves input queued since then in place. The engine never retries by itself
and never changes a model, effort or permission to make a turn succeed.

When a tool fails and explains itself only on standard error, the reason
quotes the end of that output and names the file that holds all of it.

Two blocks follow a turn that completed. If the tool reports a session or a
model other than the one requested, the agent is blocked with both values
named. If it reports no session at all, the agent is blocked because a later
turn could not continue it.

### Ending a tool

A turn that runs past the campaign's time limit, 120 minutes unless set
otherwise, is ended together with every process it started. On Windows each
tool is created suspended, placed in a job that ends all its members when it
is closed, and only then let run, so nothing it starts is outside the job
and an engine that is killed takes its tools with it. If Windows refuses the
job, the tool still runs, the turn's result says its processes were not
held, and the engine ends the tree by asking Windows for it; an engine that
is killed would then leave the tool running. On other platforms the tool
leads its own process group; that path is written and has never run.

### A fresh session when the context has aged

A session cannot be made smaller from outside: anything sent to it is added
to its history. So the engine gives an agent a fresh session and builds that
session's context itself, from its own records. The agent keeps its name,
profile, inbox and history; only the tool session underneath changes.

![The sequence in which the engine gives an agent a fresh session built from the campaign's records](diagrams/12-succession-sequence.png)

The next turn starts a fresh session when the current one has run 40 turns,
when the tool has reported 3 compactions of its context, or when you ask
with `hammer agent renew` or `hammer agent retry --new-session`.
`hammer campaign new` takes other limits with `--renew-turns` and
`--renew-compactions`.

The brief of that turn opens with what the agent needs to carry on, and no
model wrote any of it:

- **The original instructions**, word for word: the input of the agent's
  first turn.
- **The ledger**: every note recorded with `hammer agent note`, each a
  decision and its reason.
- **Every earlier turn**, one line each: its outcome, the opening of its
  input and reply, and the directory that holds all of it.
- **The latest five turns in full**: what the agent was given and what it
  replied.

Then comes the turn's own input. The session the tool reports for that turn
becomes the agent's session, and the counts start again. If the fresh
session never begins, the old one is kept and the next turn tries again.

Three limits are worth knowing:

- **The ledger holds only what someone recorded.** Today that is you, with
  `hammer agent note`. An agent cannot add to it until agents can run
  `hammer` commands in their turns, which is the next increment. Reasoning
  nobody recorded is the part a fresh session loses.
- **Compactions are counted only where a tool reports them.** hammer counts
  Copilot's `session.compaction_complete` records and Claude Code's
  `compact_boundary` records. Those names come from the tools' own session
  logs; whether they appear in headless output has not been observed. For
  the other tools, and wherever no such record arrives, the turn count alone
  decides.
- **No real tool has been renewed yet.** The suite renews a stand-in tool.

## Watching and steering a campaign

Today you can see that a turn started and how it ended, and you can read
everything an agent did only by opening its files. You can scroll back
through what hammer printed with the terminal's own scrollback, and that is
all a console can offer: hammer prints one line per event, so the scrollback
never holds an agent's work. The work is in the turn records, which are
complete and permanent. Three ways to read them are proposed here, and none
is built:

| Proposed | What you see | How you scroll | Needs |
| --- | --- | --- | --- |
| Spy consoles: `hammer watch`, `hammer log` | One agent's messages, tool calls and errors, live or from any past turn | The terminal's scrollback, a pager, or a file you redirect to | A second terminal |
| Static report: `hammer report` | The whole campaign as one HTML file | The browser | A browser that opens a local file |
| Browser view: `hammer view` | The whole campaign, updating, with buttons for every intervention | The browser | A browser, and permission for a local program to listen on this machine only |

In all three you steer hammer and hammer steers the agents. Nothing here
types into an agent's tool or attaches to its session.

The command names and the slash commands in the pictures are illustrative.
Each picture is a mockup with invented data.

### What exists today

- `hammer run CAMPAIGN --watch` prints one line when a turn starts and one
  when it ends, with the reason when it did not complete. Ctrl+C ends every
  running turn and records each as interrupted.
- `hammer campaign status CAMPAIGN` prints each agent's state, turn count and
  block reason.
- `hammer agent send`, `note`, `retry`, `release` and `renew` are how you
  intervene. Each one changes a file, and the engine acts on the change at
  its next pass. They work from any terminal while the engine runs.
- Every turn's directory holds `input/`, `brief.md`, `command.json`,
  `output.jsonl`, `stderr.txt` and `result.json`. The tool's standard output
  is the `output.jsonl` file itself, so the records are on disk while the
  turn is still running.

There is no command that shows those records in readable form, and none that
ends one turn and leaves the others running.

### The console

The console planned for Increment 4 is the engine's terminal with a prompt.
It prints a line for each event, shows the coordinator's messages to you and
the questions waiting for you, and takes a message for the coordinator or a
command.

![Mockup of the proposed console: event lines, a coordinator message, a blocked agent, a question for the operator, and the operator's commands at a prompt](diagrams/14-console.png)

Its history is whatever the terminal kept. In Windows Terminal you scroll
with the mouse wheel or Ctrl+Shift+PgUp and PgDn and search with
Ctrl+Shift+F. That history has three limits: the terminal keeps a fixed
number of lines (9,001 by default in Windows Terminal), it is gone when the
window closes, and it holds only what hammer printed, with every agent
interleaved.

A full-screen console with its own scrolling panes, one per agent, is not
proposed. Python's standard library has no full-screen terminal library on
Windows. One can be written with terminal escape sequences and direct key
reading, but that is a second program to maintain and to test on every
terminal the target machine might have, and it would occupy the terminal the
engine reports to. Separate terminals and a browser give the same panes
without it.

One detail of the console is unsettled. A line-oriented program cannot hold
a prompt at the bottom while lines print above it, so an event that arrives
while you type appears in the middle of your line on screen, although what
you typed is still read correctly. Holding events back while you type needs
direct key reading. The commands you type in a second terminal today have no
such problem.

### Spy consoles

`hammer watch CAMPAIGN [AGENT]` in another terminal would follow an agent as
it works. `hammer log CAMPAIGN AGENT [--turn N]` would print turns that are
over, back to the first, so you can page through them, search them or
redirect them to a file.

![Mockup of two spy consoles: hammer watch following a running turn line by line, and hammer log printing a failed turn with its input, its errors and the commands that act on it](diagrams/15-spy-console.png)

Both read the turn's files and nothing else. `watch` reads `output.jsonl`
from where it last stopped and prints each new record as one readable line:
what the agent said, which tool it called, what failed. When `result.json`
appears it prints the outcome and waits for the agent's next turn. Without
an agent name it follows every agent and puts the agent's name on each line.

Neither command connects to the engine, because there is nothing to connect
to: the engine keeps its state in files. So you can run as many watchers as
you like, start and stop them at any time, and run them when no engine is
running. A watcher opens files for reading only and cannot delay or change a
turn.

Turning records into readable lines is the work in this proposal. Each tool
names its records differently. hammer already reads the session, the reply
and the errors of all five tools; the records for tool calls must be taken
from each tool's real output in the same way. A record hammer does not
recognize would be printed as one line naming its type, so nothing is
hidden.

### Browser view

`hammer view CAMPAIGN` would start a small web server inside hammer, built on
the standard library, that listens on this machine only, and would open one
page in your browser. The page is a single file with its styles and script
inside it. It loads nothing from the network.

![Mockup of the proposed browser view: a strip of what needs the operator, the list of agents with their states, every turn of the selected agent with its input and reply, the live output of its running turn, and the controls that steer it](diagrams/16-browser-view.png)

- **Agents** lists each agent with its state, turn count and session.
- **Turns** shows every turn of the selected agent, oldest first, with its
  input, its reply and its outcome, and opens a turn's full output on
  request. This is the scrollable history: it comes from the records, so it
  goes back to the first turn and survives closing the browser.
- **Live output** follows the running turn. The page asks the server for the
  records after the last byte it has, so a long turn costs no more to follow
  than a short one.
- **The strip at the top** holds what waits for you: blocked agents with
  their reasons, and later the coordinator's questions.
- **The controls** queue input for the agent's next turn, add a note to its
  ledger, retry or release a blocked agent, renew its session and stop its
  running turn.

A button does what the matching command does and nothing more. The server
calls the same functions `hammer agent send`, `note`, `retry`, `release` and
`renew` call, so the engine sees a file change exactly as if you had typed
the command. Input sent to an agent that is running waits in its inbox until
the turn ends, as it does today.

![How the operator's commands, the spy consoles, the static report and the browser view reach the campaign directory, and how the engine and the AI tool use it](diagrams/17-view-data-flow.png)

Dashed boxes are proposed. The engine never knows whether a viewer is
running, and closing the browser or stopping `hammer view` changes nothing
for a turn. This keeps the earlier decision intact: agents still reach the
runtime only through files, and no agent talks to a server. The viewer is an
optional tool for you that keeps no state of its own.

What protects the server:

- It listens on `127.0.0.1` only, on a free port, so no other machine can
  reach it.
- It makes a random token when it starts and refuses any request without it.
  The token is in the address it opens and is worthless once `hammer view`
  stops.
- It checks that each request names this server as its host and, for an
  action, that it came from its own page. A web page from elsewhere cannot
  press its buttons.
- It changes something only on a POST request, and only through the fixed
  set of actions above.
- It never takes a file path from a request. A request names a campaign's
  agent and turn number, and the server builds the path.

A page opened directly from a file cannot replace the server. A browser does
not let such a page read other files on the disk, and lets no page write
any. So the fallback where a local server is not allowed is
`hammer report CAMPAIGN`: hammer writes the same view as one HTML file with
the data inside it, for reading only, and beside each agent it shows the
command to type for each intervention. Asked to keep it current, hammer
would rewrite the file and the page would reload itself, which loses your
place in a long turn. That is the reason to prefer the live view where it is
allowed.

### Stopping one turn

Stopping a single running turn is the one intervention with no command
today. Proposed: `hammer agent stop CAMPAIGN AGENT` writes a stop request
into the agent's directory. The engine checks for it on each pass, ends that
turn's tool and everything it started, and records the turn as interrupted.
The agent is then blocked like any other interrupted agent, and you retry or
release it.

### What is not known

- **Whether the target machine allows the browser view.** It needs a local
  program to listen on `127.0.0.1` and the browser to open that address.
  Policy on a locked-down machine may forbid either. The spy consoles need
  neither, and the report needs only a browser that opens a local file.
- **How promptly each tool writes its records during a turn.** A tool that
  holds its output until the end would make live following show nothing
  until then. This has not been measured for any tool.
- **Times for past turns.** `watch` can stamp each line as it arrives.
  `log` can show a time only where the tool put one in the record.
- **How readable each tool's tool-call records are.** Only replies, sessions
  and errors have been read so far.

### Recommendation

Build them in this order:

1. **Spy consoles and `agent stop`.** They are the smallest piece, they work
   on every machine that runs hammer, and the code that turns records into
   readable lines is needed by both browser options.
2. **The static report.** It adds the browser's scrolling and search with no
   server.
3. **The browser view**, once the target machine is known to allow a
   loopback server.

The console of Increment 4 stays line-oriented and stays the place for the
conversation with the coordinator. These three are how you look inside an
agent.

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
| holding a link | A directory with a link anywhere inside it | Conflict | Conflict | Conflict | Conflict |

One conflict stops the whole command before the first write. A link is never
followed or removed, at the top or inside a skill, because it points
somewhere hammer does not own. A record hammer cannot read stops every
action and is left as it is.

A skill that replaces an earlier copy is written beside it and checked
first. Only then is the old copy moved aside and the new one moved in, and
the old copy is put back if that step or the record fails. A failure such as
a full disk therefore leaves the copy that was there.

Where each tool's skills go is listed in
[compatibility](compatibility.rst#skill-directories).

## What is designed and not built

Nothing in this section exists as code. It is the design the engine was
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

### A pair

![The designed sequence of turns for a pair, from independent positions to joint completion](diagrams/11-pair-sequence.png)

The skills carry the judgment. The engine carries what the skills used to ask
agents to remember: whose turn it is, which positions are frozen and how many
rounds a disagreement has used.

### What session renewal still lacks

[A fresh session](#a-fresh-session-when-the-context-has-aged) is built for a
single agent. For a coordinator it must also carry what does not exist yet:
your messages to it, the status of every agent and pair, and the questions
still open. Those join the fresh session's context when messages and pairs
are built, and the agent's own command for recording a decision comes with
them.

### Troubleshooting agent

When a turn fails, runs too long or ends without what it owed, a
troubleshooting agent would be given the turn's record, asked for a
diagnosis, and its answer delivered to the troubled agent as the input of
one new turn. It would be off unless a campaign names a profile for it, would
never change a model, effort or permission, and would not be used for a
refused turn, where the agent cannot run and the cause is configuration.

## What was observed

Everything below ran on Windows 11.

| Claim | Evidence |
| --- | --- |
| The suite passes | 169 tests on Python 3.12.10 and on Python 3.13.12 |
| An old interpreter is refused in one sentence | Run on Python 3.9 and 3.11, including from `hammer.pyz` |
| The single file runs and carries the skills | `python dist/hammer.pyz doctor`; `SingleFileTests` installs skills from inside the archive |
| A Copilot turn runs and resumes | Live on 1.0.125 through `launch`: the resumed turn kept the session and recalled the first turn |
| A Claude Code turn runs and resumes | Live on 2.1.358 through `launch`, the same check |
| A Codex turn runs and resumes | Live on 0.180.0 through `launch`, the same check |
| An Antigravity turn runs and resumes | Live on 1.6.7 through `launch`; run directly on 1.6.5 |
| A failed turn is read as failed | Recorded Codex and Grok failures are replayed in the suite. The Antigravity case is modeled on a failure seen on 1.6.5. The Claude Code case is written by hand: no failed Claude Code turn was observed |
| The engine runs and resumes real tools | `hammer run` completed two turns in one session on Copilot 1.0.125 and on Codex 0.180.0, and the second turn recalled the first |
| The engine names every failure | A stand-in tool run as a real child process fails, prints nothing, hangs, cannot start, reports another model, reports another session and reports no session; each leaves the agent blocked with the reason (`tests/test_engine.py`) |
| A tool that hangs, or whose engine is killed, is ended with everything it started | `FailureTests` in `tests/test_engine.py`, on Windows, with the job and with the job refused |
| An engine that stops at any point loses no block, session or input | `RecoveryTests` in `tests/test_engine.py` put the files in the state each stopping point leaves |
| Senders and the engine working at once never share an input number or lose an input | `AgentTests` in `tests/test_store.py`, six senders and a consumer |
| A fresh session is given the records | `RenewalTests` in `tests/test_engine.py`, against the stand-in tool |
| A real reviewing turn ran through the engine | A Codex 0.180.0 agent on `gpt-6.3-astra` reviewed this repository in one turn of four minutes through `hammer run`; its 24 findings were each checked against the code and acted on |
| Copilot loads skills hammer installed | `copilot skill list` on 1.0.125 showed them enabled in a project |
| Nothing shipped depends on Orca or Node.js | `tests/test_independence.py` scans every file under `src/hammer` |

Each live check used a short prompt, the tool's default model and its default
permissions.

Not verified:

- **Python 3.14.5.** It is not installed here. The suite has not run on it.
- **A successful Grok turn.** The service refused the turn because the
  account's usage balance was exhausted. hammer's reading of a successful Grok
  turn follows the guide Grok installs, and `doctor` marks Grok unverified.
- **Permissions.** No live turn used the option that runs every tool without
  confirmation, and no live turn changed a file or ran a command. A real
  agent turn needs that: a headless Copilot turn denies any tool use that no
  rule allows. The directory grant has been used live on Copilot and on a new
  Codex turn only.
- **The engine on other tools and platforms.** It has run live with Copilot
  and Codex on Windows. Claude Code, Antigravity, Grok, Linux and macOS are
  not observed under the engine.
- **Session renewal on a real tool, and compaction records in headless
  output.** Only the stand-in tool has been renewed.
- **Starting a tool suspended on a managed machine.** It works on the
  development machine. Security software that objects to it would show as a
  turn that fails to start, with the reason.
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

To run an agent, with a scratch hammer home so that nothing touches your real
one. Set a model for Copilot in the file `config init` names before the
`agent add` line:

```powershell
$env:HAMMER_HOME = "$env:TEMP\hammer-home"
python -m hammer config init
# edit config.toml: set copilot under [models], and add [profiles.main] with provider = "copilot"
python -m hammer campaign new demo --workspace .
python -m hammer agent add demo alpha --profile main
python -m hammer agent send demo alpha "Reply with the single word: ready"
python -m hammer run demo
python -m hammer campaign status demo
python -m hammer agent note demo alpha "Decided X because Y."   # kept for every fresh session
python -m hammer agent renew demo alpha                         # the next turn starts a fresh session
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
