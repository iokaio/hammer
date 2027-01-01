# How hammer works

hammer today runs agents one turn at a time and records every turn. It
checks a machine, finds out what each installed AI tool supports, runs a
campaign's agents through headless turns of those tools, gives an agent a
fresh session built from its records when its context has aged, shows the
campaign in a browser page from which you steer it, and installs the skills
it carries. What makes agents work together (messages, pairs, the
coordinator and the console) is designed and not built.

This page shows both and marks which is which. The last two sections list the
evidence behind each claim and the commands that let you check it yourself.

The diagrams are PNG files in [diagrams](diagrams), each beside the Mermaid
source it was drawn from. To change one, edit its `.mmd` file and draw it
again on a development machine:

```sh
npx @mermaid-js/mermaid-cli -i docs/diagrams/NAME.mmd -o docs/diagrams/NAME.png -b white -s 2 -w 1600
```

Pictures 14 and 15 are screenshots of the mockup pages in [mockups](mockups),
which hold invented sample data. To change one, edit its HTML file and take
the screenshot again with a browser. Pictures 16 and 18 to 21 are captures
of the real browser view in Chrome, showing a demonstration campaign whose
turns were run by the test suite's stand-in tool.

To use hammer, read [How to use hammer](how-to-use.md) first. It walks
through a first campaign and through carrying on after an interruption.

## What is built and what is not

Solid boxes exist and are tested. Dashed boxes are design only.

![The parts of hammer that are built and tested, the parts that are designed and not built, and how they connect](diagrams/01-built-and-planned.png)

| Part | Where | State | What it does |
| --- | --- | --- | --- |
| Interpreter check | `src/hammer/compat.py`, `entry.py` | Built | Refuses Python older than 3.12 in one sentence before anything else loads |
| Command line | `src/hammer/cli.py` | Built | `doctor`, `providers`, `config`, `campaign`, `agent`, `run`, `view`, `skills`, `status`, `monitor` |
| Tool probing | `src/hammer/providers.py` | Built | Finds each AI tool and reads its version and documented options |
| Turn command and reader | `src/hammer/launch.py` | Built | Turns a request into one command for one tool, and reads the session, reply and outcome from what the tool printed |
| Skills | `src/hammer/skills.py`, `src/hammer/bundle/` | Built | Carries three skills and installs them without touching files it does not own |
| Single-file build | `tools/build_pyz.py` | Built | Packs the program and its skills into `dist/hammer.pyz` |
| Plan status display | `src/hammer/plans.py` | Built (the original scaffold) | Prints a plan status file |
| Campaign storage and configuration | `src/hammer/store.py` | Built | Keeps campaigns, agents, inboxes and turn records on disk; reads the tool and model of each role from `config.toml`, and changes that file without losing its comments |
| Process control | `src/hammer/process.py` | Built | Runs a tool to its end, its time limit or a stop, and ends everything it started |
| Engine | `src/hammer/engine.py` | Built | Runs agents turn by turn, records each outcome, blocks an agent when a turn goes wrong, and renews an agent's session from its records |
| Browser view | `src/hammer/view.py`, `records.py`, `pages/view.html` | Built | Serves one page to this machine only: every agent, every turn, the running turn's output as it is written, the controls that steer an agent or stop its turn, and the tool and model of each role |
| Messages, pairs, coordinator, console, troubleshooting agent | [The plan's increments](plans/001-peer-runtime/00-peer-runtime.md#increments) | Not built | The peer working method itself |
| Spy consoles, static report | [Watching and steering a campaign](#watching-and-steering-a-campaign) | Proposed, not built | The same reading in a terminal, and as one file where a local server is not allowed |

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
| Grok | `grok` | `--single`, `--output-format`, `--resume` | 1.0.122 |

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
| Grok | `--model` | `--reasoning-effort` | `--always-approve` | none: a headless turn given `--add-dir` is refused on 1.0.122 |

hammer chooses no model. It offers names to choose from,
[the tool's own list where it prints one](#which-models-are-offered), and
uses none that was not chosen. Without a request for it, a turn runs with
the tool's own default model and permissions.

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
| Grok | `end` | The `text` records joined | Not reported: the `end` record names what the turn was billed under, which is not the name `--model` accepts | `end` whose stop reason is `end_turn` or is absent, or `end` with an error or another stop reason, and `error` |

The outcome hammer reports is 0 when the tool said the turn finished, nonzero
when it said the turn failed, and absent when it said neither, which is what
output cut short looks like. A result record whose status is missing or is
not of the expected kind says neither. Lines that are not JSON objects are
skipped.

A tool can give a turn up and still exit cleanly. Grok 1.0.122 did when a
tool call needed an approval that a headless turn has nobody to give: the
process exited with status 0 and its records held no error, and only the
stop reason `cancelled` on its `end` record said the turn did not finish.
The cause was on standard error. hammer records an `end` with a stop reason
other than `end_turn` as a failed turn. An `end` that names no stop reason
is still read as finished, because none has been observed to judge it by.

When the tool ran and the turn failed, the reason quotes the last 400
characters of what the tool printed to standard error, unless a recorded
error already holds all of them or the tool printed nothing there. For the
turn above that is the sentence naming the tool that was not run. The reason
says in words what the tool's records reported; it gives a status number
only for Copilot, the one tool that prints one, and only when it is not 1.

Two consequences matter for the engine. Codex and Antigravity do not say
which model answered, so hammer cannot confirm the model on those tools. And
Copilot repeats a requested model at the start of a session even when that
model is unavailable, so hammer takes Copilot's model only from a reply.

## Running agents

### Which tool and model each role uses

An agent is given a role, and `config.toml` in the hammer home says which
tool and model each role uses. The roles are the coordinator, the
coordinator reviewer, the troubleshooter, and the peer writer and peer
reviewer of a pair set. `hammer config init`, or the first
`hammer config set`, writes the file with every tool and role listed and
explained in comments. With one tool installed it can be as
short as this:

```toml
[defaults]
provider = "copilot"              # the tool a role uses when it names none

[models]
copilot = "the-model-name"        # the model a role uses when it names none

[roles.coordinator]
model = "a-larger-model"
effort = "high"

[roles.troubleshooter]
model = "a-model-that-reasons-longer"

[pairs.default.writer]
model = "a-fast-model"

[pairs.default.reviewer]
model = "a-careful-model"
```

Here every role runs on Copilot, the coordinator reviewer uses
`the-model-name` because it sets nothing, and each of the other roles uses
its own model. A role may also name a `provider` of its own, and then uses
that tool's model from `[models]` unless it sets one.

A peer writer and a peer reviewer are set together as a pair set, so that a
planning pair and an implementation pair can use different models:
`[pairs.planning.writer]` and `[pairs.planning.reviewer]` define a set named
`planning`. The set named `default` is used by an agent that names no set
and needs no table of its own.

hammer settles a role in this order and stops at the first that is set:

| | First | Then | Otherwise |
| --- | --- | --- | --- |
| Tool | The role's `provider` | `[defaults] provider` | The role is refused, naming both places |
| Model | The role's `model` | `[models]` for that tool | The role is refused, naming both places |
| Effort | The role's `effort` | | hammer passes none and the tool uses its own |

hammer never picks a tool or model itself: it offers names and uses the one
you choose. It passes
the model on every turn, so the model is fixed by your file even on the
tools that do not report which model answered.

There are three ways to change the file, and all three keep its comments:
a text editor, `hammer config set roles.coordinator.model NAME` (and
`hammer config unset`), and the
[Roles and models panel](#roles-and-models) of the browser view. A campaign
may have a `config.toml` of its own; `--campaign NAME` or the panel's second
choice writes there. For a role, the campaign's file replaces only the keys
it sets, so a campaign can change a role's model and keep its effort.

The file is read at the start of every turn, so a change applies from each
agent's next turn. A changed model continues the same session. A changed
tool cannot, because one tool cannot continue another's session, so the
agent's next turn starts a [fresh session](#a-fresh-session-when-the-context-has-aged)
built from its records. A role that can no longer be settled refuses the
turn with the reason, and the agent's input is kept for a retry.

`hammer config set` edits the file as text and then reads the result back.
Unless the file then says exactly what it said before plus the change,
hammer writes nothing and asks you to make the change in a text editor. That
happens with a file written in a form it does not edit, such as dotted keys.

`hammer agent add CAMPAIGN NAME --role ROLE [--set NAME]` gives an agent its
role. An agent that fits none of the roles can instead be given a profile, a
named choice of tool, model and effort under `[profiles.NAME]`, with
`--profile NAME`.

Today a role decides only which tool and model an agent's turns ask for. The
behavior that makes a coordinator, a pair or a troubleshooter is in the
increments that are not built.

### Where a campaign lives

Everything is under the hammer home, one folder of plain text files. By
default it is `.hammer` in the folder the program was copied to: beside
`hammer.pyz`, at the top of a copy of the source folder, or beside the
`hammer` package folder copied alone. The data therefore moves when the
folder is copied to another machine and goes when the folder is removed,
and nothing lands in the user profile. Only a hammer installed with `pip`
into Python's own package folder keeps it in `~/.hammer`. `HAMMER_HOME`
names another directory, and `hammer doctor` prints the one in use. Nothing
is written into the project.

The configuration is TOML, state and results are JSON, input, briefs and
the ledger are Markdown, and a turn's output is the tool's own JSON lines.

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
- **No real tool has completed the first turn of a fresh session yet.** The
  suite renews a stand-in tool. On Codex 0.180.0 a fresh session started and
  the agent read the records it was given; the service refused that turn,
  and the next turn in the fresh session used the records.

## Watching and steering a campaign

`hammer view CAMPAIGN` opens a page in your browser that shows every agent,
every turn it has taken and the output of the turn that is running, and has
a button for every intervention. `hammer run CAMPAIGN --view` does the same
from the engine's own terminal, and `hammer` with no command opens the page
on a choice of campaigns and then runs the one you choose. In all three you
steer hammer and hammer steers the agents: nothing types into an agent's
tool or attaches to its session.

The pictures of the page in this section are captures of the real page in
Chrome 159. They show a demonstration campaign whose turns were run by the
test suite's stand-in tool, so its names, paths and models are invented. The
pictures of the console and of the spy consoles further down are mockups and
say so.

![The browser view of a demonstration campaign. A strip at the top names the blocked agent impl-b with buttons to show what happened, retry or release it. On the left are three agents with their states; impl-a is running and shows how long its turn has run and when it last printed. In the middle are the turns of impl-a with the running one open, the button Everything hammer sent beside its input. On the right the running turn's output fills most of the column, with an Options button above it. Under it are the heading Steer impl-a with the label of the text box and the session's count of turns and compactions, the text box, and the buttons Send to impl-a, Save Note, New Session and Stop turn 3](diagrams/16-browser-view.png)

### Where a newcomer starts

`hammer` with no command, or `hammer start`, is meant for someone who has
never used hammer. It asks nothing in the terminal and opens the page on a
choice: the campaigns there are, each with its directory and agents, and a
directory to start a new one in. The directory hammer was started in is filled in. Folders are
listed by name and chosen one at a time, or a path is typed; the directory
can be one repository or a folder that holds several.

![The page hammer opens on. Under "Your campaigns" is the campaign billing with its directory and its one agent, and a button to open it. Under "A new campaign" is the directory hammer was started in, buttons to go up, to the home folder or to a drive, the three folders inside it, a name for the campaign and a button to start a campaign in that directory](diagrams/22-choose-campaign.png)

Choosing binds that run of hammer to the campaign: the engine starts in the
same process and the page becomes the campaign's page. To open another
campaign, run `hammer` again.

While no agent of a campaign has had a turn, the page lists what to do
first and marks what is already done: an engine is running, an agent
exists, input is queued. Each step that needs you has a link to where it is
done.

The form that adds an agent asks for whatever the agent's role still lacks.
On a first run that is the AI tool and its model. The tools are listed with
whether each is installed and can run turns, none is chosen for you, and
the model field offers [the names that tool lists](#which-models-are-offered).
Both are saved for every campaign as `hammer config set` saves them, and
the page then says what it saved.

The form asks only for what is missing. A role that has a tool and no model
is asked for the model alone, and a role that names its own model for the
tool alone. Where the tool you choose already has a model, the form shows
it and asks for none. What is typed for one tool is not carried to another
when you change the role or the tool.

Nothing that is set is ever replaced. The form sends the tool it showed,
and hammer saves nothing and says what is set now when the role's tool has
changed since, when a model has been set since, or when the file was
changed between hammer's reading and its writing. It also saves nothing
when the agent could not be added afterwards, for example because its name
is taken or its pair set is not defined.

![A new campaign's page while an engine runs. "Getting started" lists three steps: the first is done, and the second says that the form also asks which AI tool and model to use the first time. The Agents column says there are no agents yet and shows the form that adds one: the name lead, the role Coordinator, a sentence that no AI tool and model are chosen yet, Grok chosen as the tool, and grok-4.7 in the field for its model](diagrams/23-getting-started.png)

**Tutorial**, in the header and on the first page, opens a page of reading
matter in a tab of its own, to keep beside the hammer page. It walks through
a first project in seven steps, each naming where on the page it is done,
and then covers working with several agents, writing inputs, what an agent
remembers, what a turn may do, the terminal and where everything is kept. It
runs no script and asks the server for nothing, so it needs no token.

![The tutorial page. Under the heading "hammer tutorial" are a short introduction, a list of its eight sections, the section "Before you start" with the two commands that choose a tool and a model, and the first step of "Your first project": choose where to work](diagrams/25-tutorial.png)

"How this works", in the header, opens a short explanation of the page: how
to get an agent working, what to do when a turn does not complete, the
words the page uses, and what the page is. It ends with the version, as
`hammer --version` prints it.

![The "How this works" panel: the four steps that get an agent working, what the buttons beside a turn's reply and input show, what Save Note, New Session and Options are for, what Retry, Release and Stop do when a turn does not complete, and the start of the list of words the page uses](diagrams/24-how-this-works.png)

### What the page shows

- **The strip at the top** holds what needs you. When no engine is running
  it says so first, because nothing on the page starts a turn without one,
  and gives the command with a button to copy it. Each blocked agent
  follows with the reason, and buttons to show what happened, retry the
  turn, retry it in a fresh session, or release the agent without retrying.
  A line under them says what Retry and Release do.
- **Agents** lists each agent with its state, the tool and model its next
  turn will ask for, and its role. For a running turn it shows how long the
  turn has run, how long it may run and when its tool last printed anything,
  so a turn that has stalled is visible. It shows the reason when the next
  turn will start a fresh session, and the reason when the agent's role
  cannot run. "Add an agent", under the list, takes a name and a role, and
  asks for a tool and a model where the role has none.
- **Turns** shows every turn of the selected agent, oldest first, with its
  input, its reply, its outcome and where its records are. This is the
  scrollable history. It comes from the turn records, so it goes back to the
  first turn and is still there after the browser, the view and the engine
  have been closed. Each turn says which model hammer asked for and which
  model the tool reported, and tells a session the tool confirmed from one
  hammer only asked for. A long reply is shown by its first lines. The
  button beside "Reply" shows all of it and says how long it is, and the
  same button brings the first lines back; a second one stands at the end
  of a reply shown in full, so that closing it needs no scrolling back up.
  The button beside "Input", "Everything hammer sent", shows what hammer
  gave the tool for the turn: the command it ran, the directory it ran in,
  and the whole brief that the command points to. That is all of it.
  hammer passes no skills with a turn: the tool adds its own instructions,
  skills and tools, and hammer cannot see them. What is shown in full
  stays so while the page is open. "Open all" opens every turn, so the browser's own search
  finds a word anywhere in the history. The reply is marked by a bar at its
  side, because it is what the turn was for. Inputs that are queued follow
  the turns, each with "Take this input back", and then the agent's ledger.
- **Tool output** follows the running turn line by line: what the agent said,
  which tool it called and what failed. "Show this turn's output" on an
  earlier turn shows that turn instead, under a notice that says which turn
  it is, with a button that returns to the newest. The turn whose output is
  shown says so in place of the button. The output has the column almost
  to itself: its three choices are behind the "Options" button above it.
  With "Scroll to each new line" unticked the pane stays where you are
  reading and counts the lines that arrive below. "Show raw tool records
  too" adds the records hammer has no words for, each as one line naming
  its type, so nothing is hidden. An empty pane says why it is empty.
- **Steer** is three lines under the output: a heading, a text box and the
  buttons. "Send" queues what you typed as input for the agent's next turn.
  "Save Note" keeps it in the agent's ledger for its future sessions. "New
  Session" starts a fresh session at the agent's next turn. "Stop" is there
  only while a turn runs, and names the turn. An agent that is blocked is
  retried or released from the strip at the top, which is there exactly
  when one is. The names are short, so each button has a hint that says
  what it does and gives the command that does the same. The hint shows
  while the pointer or the keyboard is on the button, stays while the
  pointer is on the hint, and Escape or a press puts it away until the
  pointer or the keyboard comes back to the button. A button that is off
  can still be reached with the keyboard: its hint says why it is off, and
  so does a press. On the heading's line are the label of the text box and
  how many turns and compactions the session has had against the limits
  that bring a fresh one. The text box is one line high until you type
  more, and hammer's answer to a button appears beside the buttons.

### A blocked agent

A turn that fails, runs past its time limit, is stopped or is refused leaves
its agent blocked, and the agent takes no further turn until you decide.
"Show what happened" in the strip selects the agent, opens the turn it is
blocked on and shows that turn's output.

![The page after "Show what happened" for the blocked agent impl-b. Its second turn is open and shows the input it was given with the button Everything hammer sent beside it, that it gave no reply, why the turn ended, and that hammer asked Codex for a model which the tool did not report. The output pane shows the session and the failure. The strip at the top has the buttons Show what happened, Retry turn 2, Retry in a fresh session and Release without retrying](diagrams/19-blocked-agent.png)

You then choose one of three, on the strip:

- **Retry** gives the agent the same input again in a new turn of the same
  session.
- **Retry in a fresh session** does the same in a new session that is given
  the agent's records, for when the session itself is the problem.
- **Release without retrying** unblocks the agent and does not deliver that
  input again. Input queued since then stays queued and is delivered next.

### What the page does so that a button means what you think

- **Text you type stays with its agent.** Each agent has its own draft. The
  heading, the box and the send button all name the agent that is selected,
  and an agent with unsent text says so in the list.
- **A send happens once.** The buttons under Steer, and a blocked agent's
  Retry and Release on the strip, are off until hammer answers, and only
  the text that was sent is cleared: what you type in the meantime stays.
- **Input you sent by mistake comes back.** Until a turn takes it, "Take
  this input back" removes a queued input and returns its text to the box,
  to change and send again or to delete.
- **A stop, a retry or a release is for the turn you were looking at.** The
  page sends that turn's number. If the agent has moved on to another turn
  by the time the request arrives, hammer changes nothing and says which
  turn the agent is on now.
- **The page updates in place.** A turn that did not change is not redrawn,
  so open turns stay open, the list stays where you scrolled it and the
  keyboard stays where it was. When a button acts and is then gone or off,
  the keyboard moves to hammer's answer or to the agent.
- **A problem is said once and stays** until the request that failed
  succeeds again.

### Seeing and hearing it

The page follows your system's light or dark setting and a Windows contrast
theme, uses the browser's own text size and zoom, has a "Larger text"
button, reflows to one column in a narrow window or at high zoom, and can be
used from the keyboard alone. State is always given in words, never by
color alone. Control borders and the focus outline have a contrast of at
least 4 to 1 against what is behind them in both themes.

A screen reader is told only what matters: the engine's state when it
changes, a blocked agent when it appears, hammer's answer to a button, and a
problem. The clock is not announced. New output lines are announced only
while "Have a screen reader announce new lines" is ticked, under Options.
Each button under Steer has its hint as its description.

![The same campaign in the dark theme with Larger text on, in a narrower window. The page has become one column: the strip for the blocked agent, then the agents, then the turns](diagrams/20-dark-larger-text.png)

None of this has been tried with a screen reader.
[What is not known](#what-is-not-known) lists what was checked and what was
not.

### How it reaches the campaign

`hammer view` starts a small web server inside hammer, built on the standard
library, and serves one page that carries its own styles and script. The
page loads nothing from the network. Every second and a half it asks the
server what changed. It asks for a running turn's output from the last byte
it has, so each request reads only what is new. A turn that has printed a
great deal is read in parts of at most one megabyte, and the page keeps the
newest 3,000 lines of a turn and says where the rest are.

![How the operator's commands, the browser view and the proposed spy consoles and static report reach the campaign directory, and how the engine and the AI tool use it](diagrams/17-view-data-flow.png)

A button does what the matching command does and nothing more. The server
calls the same functions `hammer agent add`, `send`, `withdraw`, `note`,
`stop`, `retry`, `release`, `renew` and `hammer config set` call, so the
engine sees a file change exactly as if you had typed the command. The
reverse holds too: every action of the page has a command, and a test fails
if the page gains one that the command line lacks. Input sent to an agent that
is running waits in its inbox until the turn ends.

The engine never knows whether a view is running, and closing the browser
or stopping `hammer view` changes nothing for a turn. The view keeps no
state of its own. Agents still reach the runtime only through files, and no
agent talks to a server. `hammer view` can run with no engine; the page then
says so at the top, with the command that starts one.

### What protects it

- **It listens on `127.0.0.1` only**, so no other machine can reach it.
- **Every request for data or for a change must carry a random token** made
  when the view starts. The token arrives in the part of the address after
  `#`, which a browser never sends to a server. The page keeps it for that
  tab, removes it from the address bar, and sends it in a header.
- **A page from another site cannot use it.** Such a page does not know the
  token, and a browser asks leave before sending another site's request with
  that header, which the view never gives. A change must also come from the
  view's own page and be sent as JSON.
- **A request must name this server as its host**, which defeats a hostile
  domain name that points at your machine.
- **The page cannot be shown inside a frame**, and its content policy allows
  no script or style but its own.
- **For a campaign, no file path is ever taken from a request.** A request
  names an agent and a turn number, and the server builds the path.
- **The choice of a campaign takes a directory, and only before a campaign
  is chosen.** Started by `hammer` with no command, the page can ask for the
  names of the folders inside a directory and can start a campaign in one.
  It is given folder names only: no file is named or read. A campaign it
  starts never lets turns use every tool without confirmation. Once a
  campaign is chosen, both requests are refused for the rest of that run. A
  page opened by `hammer view` or `hammer run --view` never has them.

**The address hammer prints is a key.** Whoever has the whole address while
the view runs, and can run a program on this machine, can read the campaign
and steer its agents. Treat it as you would a password: do not paste it
into a chat, a ticket or a shared document. It stops working when the
command stops, and the next start makes a new one.

**`127.0.0.1` keeps other machines out, not other accounts on this
machine.** On a machine you share, another account's programs can connect
to the port. They are refused without the token, so what matters is who can
see the terminal the address was printed in and your browser's data. None
of this protects against software already running as you, or against anyone
who can read the campaign's files: they hold everything the page shows.

A private browser window adds one thing: it normally runs without your
browser extensions, so none of them can read the page. `--no-browser`
prints the address for you to open where you choose.

The suite sends the server each kind of request it must refuse. What a
browser does with the page's content policy and token cannot be shown by
the suite, so it was checked by driving the page in Chrome, and
[compatibility](compatibility.rst) records that check.

### Stopping one turn

The stop button, or `hammer agent stop CAMPAIGN AGENT`, writes a stop
request into the agent's directory. The engine sees it on its next pass,
ends that turn's tool and everything it started, and records the turn as
interrupted with the reason "the operator stopped this turn". A turn whose
tool had not started yet is recorded the same way and its tool is never
started. The other turns keep running. The agent is then blocked like any
other interrupted agent, and you retry or release it.

The button names the turn it stops. `hammer agent stop CAMPAIGN AGENT
--turn N` does the same from a terminal: it stops turn N and nothing else.

### Roles and models

The "Roles and models" button opens a panel that shows the
[tool, model and effort of each role](#which-tool-and-model-each-role-uses)
and lets you change them.

![The Roles and models panel with one change not yet saved. Under the default tool and the model of each tool, a note says that each model field offers names to choose from and that Claude Code's are hammer's own suggestions. The Coordinator's tool has been changed to Codex. Its model field is empty and the line under it says it uses the model for Codex, gpt-6.3-astra. Under the fields the panel says what is in use now, Copilot with claude-sonnet-5.5, and what will be in use after saving, Codex with gpt-6.3-astra, and that the role's agents will start a fresh session because one tool cannot continue a session another tool made](diagrams/18-roles-and-models.png)

- **Under each empty field** the panel says what the field falls back on,
  and works that out again as you type. Change a role's tool and the line
  under its model names the new tool's model.
- **Under each role** the panel says what is in use now, or why the role
  cannot run. Once you have changed something it also says what will be in
  use after saving, that the role's agents will start a fresh session when
  the tool changes, and that the role could not run when the change would
  leave it with no tool or no model.
- **"Where changes are saved"** chooses between the file for every campaign
  and this campaign's own file. Where the campaign sets its own value for a
  role, the panel says so beside the value it overrides.
- **A tool on which hammer has not yet seen a turn succeed** says so where
  it is offered.
- **Each model field offers names to choose from**: click an empty one, or
  start typing. A role's field offers the list of the tool that role would
  use, and follows a tool you choose before it is saved. A note under the
  defaults says which lists are hammer's own and not the tool's.
- **"Add a pair set"** adds a peer writer and peer reviewer under a new
  name.
- **"Save changes"** writes only the fields you changed, through the same
  function as `hammer config set`, so the file keeps its comments. The page
  sends the value each field showed, and hammer saves nothing when a
  setting has been changed by someone else since: the panel then shows the
  file as it is now and keeps what you typed. A value hammer refuses is
  reported in the panel and nothing is written. The panel does not close
  while a change is unsaved.

Each agent uses the saved values from its next turn.

### Which models are offered

hammer never makes you guess a model's name. Wherever one is chosen it
offers names: in the form that adds an agent, in every model field of
Roles and models, in the numbered list `hammer ask` prints when it asks in
a terminal, and from `hammer models [TOOL]`.

| Tool | Where the names come from |
| --- | --- |
| Codex | Its own catalog, `codex debug models`: the models it shows in its own list, in its order |
| Copilot | Its help on configuration, `copilot help config`: the names its `model` setting takes |
| Antigravity | `agy models` |
| Grok | `grok models`, which also marks Grok's default |
| Claude Code | It prints no list. hammer offers eight full names, the current model of each kind and the one before it, each of which ran turns through hammer on 2.1.358 |

A tool's own list is read from the installed tool when it is first needed
and kept while hammer runs, so it is the list of the version you have. At
most 60 names of a list are offered. Where
a tool cannot be asked, because it is not installed or its command fails,
hammer offers a short list of its own for that tool and says so, with the
version the names were read from and the reason.

The names are suggestions and nothing else in hammer reads them:

- **Any other name can be typed**, and is saved and asked for like a listed
  one. At the terminal's question a plain number picks from the list.
- **None is used unless you choose it.** Only Grok names a default, and only
  there does pressing Enter at the terminal's question take it.
- **A tool may refuse a name it lists.** On Copilot 1.0.125 a turn asked for
  `mai-code-1.1-flash`, which Copilot lists, was refused as not available to
  the account. hammer reports the turn as failed with the tool's words.
- **Claude Code's short names are not offered.** It accepts `opus` or
  `sonnet` but reports the full name, and hammer blocks a turn whose
  reported model differs from the one asked for.

The whole panel scrolls, so a short window or a large zoom never leaves the
fields without room:

![The Roles and models panel in a window of 1500 by 950 at 400% zoom. The Peer writer's Model field has the keyboard and is fully visible, with claude-haiku-5.5 in it and the mark that it offers a list, the Tool field above it and the Effort field below](diagrams/21-roles-at-400-percent.png)

### The terminal

- `hammer ask "..."` gives an agent input, runs the turn, prints what the
  tool says and does while it works, and then the reply. It takes the
  campaign from the directory you are in and the agent when the campaign
  has one. When another engine is already running the campaign, it queues
  the input and waits for that engine's turn.
- `hammer agent show CAMPAIGN AGENT` prints a turn: its input, how it ended
  and the reply. `--sent` adds everything hammer gave the tool for the
  turn, which is the command it ran and the brief, `--output` adds what the
  tool said and did, `--list` lists every turn and the queued input,
  `--ledger` prints the notes, and `--json` prints what the page reads.
- `hammer run CAMPAIGN --watch` prints one line when a turn starts and one
  when it ends, with the reason when it did not complete, and the first
  lines of each reply. Ctrl+C ends every running turn and records each as
  interrupted.
- `hammer campaign status CAMPAIGN` prints each agent's state, role, turn
  count and block reason, and whether an engine is running. When none is
  and a turn is still marked running, it says that the turn was cut off and
  which command settles it.
- `hammer agent send`, `withdraw`, `note`, `stop`, `retry`, `release` and
  `renew` are the interventions. Each changes a file, and the engine acts on
  the change at its next pass. They work from any terminal while the engine
  runs. `hammer send`, `hammer retry` and the other short forms do the same
  for the campaign of the directory you are in.
- A command that succeeds names the next one, and a command that is refused
  for want of a setting names the command that sets it.

You can scroll back through what `hammer run` printed with the terminal's
own scrollback, which holds the events and the start of each reply and
never an agent's whole work; `hammer agent show` reads that from the
records. In Windows
Terminal that history is 9,001 lines by default, is gone when the window
closes, and has every agent interleaved.

### The console, which is planned

The console planned for Increment 4 is the engine's terminal with a prompt.
It prints a line for each event, shows the coordinator's messages to you and
the questions waiting for you, and takes a message for the coordinator or a
command. The picture is a mockup with invented data, and its command names
are illustrative.

![Mockup of the proposed console: event lines, a coordinator message, a blocked agent, a question for the operator, and the operator's commands at a prompt](diagrams/14-console.png)

A full-screen console with its own scrolling panes, one per agent, is not
proposed. Python's standard library has no full-screen terminal library on
Windows. One can be written with terminal escape sequences and direct key
reading, but that is a second program to maintain and to test on every
terminal the target machine might have. The browser view gives the same
panes without it.

One detail of the console is unsettled. A line-oriented program cannot hold
a prompt at the bottom while lines print above it, so an event that arrives
while you type appears in the middle of your line on screen, although what
you typed is still read correctly. Holding events back while you type needs
direct key reading.

### Where a local server is not allowed

The view needs a local program to listen on `127.0.0.1` and a browser to
open that address. Policy on a locked-down machine may forbid either. Two
ways to read the same records without a server are proposed and not built.

`hammer watch CAMPAIGN [AGENT]` in another terminal would follow an agent as
it works, and `hammer log CAMPAIGN AGENT [--turn N]` would print turns that
are over, so you can page through them, search them or redirect them to a
file. Both would read the turn's files and nothing else, using the code that
already turns each tool's records into readable lines for the view.

![Mockup of two spy consoles: hammer watch following a running turn line by line, and hammer log printing a failed turn with its input, its errors and the commands that act on it](diagrams/15-spy-console.png)

`hammer report CAMPAIGN` would write the view as one HTML file with the data
inside it, for reading only, and beside each agent the command to type for
each intervention. A page opened from a file cannot replace the server: a
browser does not let such a page read other files on the disk, and lets no
page write any.

### What is not known

- **Whether the target machine allows the browser view.** If `hammer view`
  cannot listen, it says so and ends. Every intervention also exists as a
  command.
- **How promptly Copilot, Claude Code, Antigravity and Grok write their
  records during a turn.** A tool that holds its output until the end would
  make the Tool output pane show nothing until then. Codex 0.180.0 writes as it
  goes: the view followed a real Codex turn, showing each command and its
  result within seconds. Turns of the other four have run through the
  engine, but nobody watched the page while they did.
- **How readable the other tools' tool-call records are.** The lines for
  Copilot and Claude Code tool calls follow records seen in those tools' own
  logs, not their headless output. Grok's follow one recorded headless
  turn. A record hammer does not recognize is still shown, by its type.
- **A screen reader.** The page has not been tried with Narrator, NVDA or
  any other. What it announces follows from its markup and is not observed.
- **A Windows contrast theme on a real desktop, and real browser zoom.**
  Both were checked in Chrome by emulation: the forced-colors setting, and
  windows the size a 1500 by 950 window has at 200% and at 400% zoom.
- **Other browsers.** The page has been driven in Chrome only.
- **The coordinator's questions.** The strip at the top will also hold them
  once Increment 4 exists.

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
one new turn. It would be off unless a campaign has an agent with the
`troubleshooter` role, would never change a model, effort or permission,
and would not be used for a refused turn, where the agent cannot run and the
cause is configuration.

## What was observed

Everything below ran on Windows 11.

| Claim | Evidence |
| --- | --- |
| The suite passes | 316 tests on Python 3.12.10 and on Python 3.13.12 |
| A reply opens in full and closes again, and a turn's input opens on everything hammer sent | Driven in Chrome 159: 37 checks, which `docs/compatibility.rst` lists. `hammer agent show --sent` and what `/api/turn` carries are tested in `tests/test_commands.py` and `tests/test_view.py` |
| What Grok says keeps its spaces, and its messages are set apart | `tests/test_launch.py` and `tests/test_view.py`, on records shaped as Grok 1.0.122 printed them in a turn of three messages. The corrected readers were run over that turn's record: the three messages read as three lines with their spaces, and the reply had a blank line between messages. Not repeated as a live turn |
| The output has the right-hand column, and steering is three lines | Driven in Chrome 159: 52 checks, which `docs/compatibility.rst` lists |
| A fifth review covered the given-up turn and the rebuilt column | Codex 0.180.0 on `gpt-6.3-astra`, run read-only on the change before the column was committed: 1 defect to fix first, in when a failed turn's reason quotes the tool's error output, 10 more and 3 suggestions. Thirteen were acted on, with tests in `tests/test_engine.py` and `tests/test_launch.py` and the browser checks above. The fourteenth, browser checks that repeat themselves, was left: they need a browser driver, which the repository does not carry |
| A turn the tool gave up is recorded as failed, with the cause | `tests/fixtures/grok-1.0.122-cancelled-turn.jsonl`, recorded on Grok 1.0.122 from a turn whose tool call needed approval, read by `tests/test_launch.py` and `tests/test_view.py`; the engine's reason by `tests/test_engine.py` with the stand-in tool. Not repeated as a live turn through the engine |
| An old interpreter is refused in one sentence | Run on Python 3.9 and 3.11, including from `hammer.pyz` |
| The single file runs and carries the skills | `python dist/hammer.pyz doctor`; `SingleFileTests` installs skills from inside the archive |
| A Copilot turn runs and resumes | Live on 1.0.125 through `launch`: the resumed turn kept the session and recalled the first turn |
| A Claude Code turn runs and resumes | Live on 2.1.358 through `launch`, the same check |
| A Codex turn runs and resumes | Live on 0.180.0 through `launch`, the same check |
| An Antigravity turn runs and resumes | Live on 1.6.7 through `launch`; run directly on 1.6.5 |
| A Grok turn runs and resumes | Live on 1.0.122 through `hammer ask`: the second turn kept the session and recalled the first. Grok refuses a headless turn given another directory, so hammer passes none, and the turn read its brief all the same |
| A failed turn is read as failed | Recorded Codex and Grok failures are replayed in the suite. The Antigravity case is modeled on a failure seen on 1.6.5. The Claude Code case is written by hand: no failed Claude Code turn was observed |
| The engine runs and resumes each of the five tools | `tools/live_check.py`, which types hammer's own commands: for Codex 0.180.0, Copilot 1.0.125, Claude Code 2.1.358, Antigravity 1.6.7 and Grok 1.0.122, `hammer ask` ran two turns in one session and the second recalled a word from the first |
| Agents on different tools work in one campaign | The same script: one campaign with an agent on each of the five tools, each tool set for its role in the campaign's own configuration, given input and run by one engine, at most four turns at a time, twice. Every turn completed on the tool its role names, and each second turn recalled its agent's first |
| One tool's reply can be another tool's input | The same script: for each tool and the next, a writer on the first and a reviewer on the second. The writer's reply, read from hammer's record of the turn, was sent to the reviewer, who answered from it. All five hand-offs completed |
| `hammer ask` runs a turn and prints the reply | The live checks above, and `AskTests` in `tests/test_commands.py`: only the reply on standard output, an engine that is already running waited for, an engine that stops, an input taken back, a blocked agent, other agents left alone, and the outcome taken from the turn that took the input |
| `hammer` alone opens the page from the single file | `python hammer.pyz start --no-browser` from a folder of its own: the page offered the directory it was started in, started a campaign there, and the same process ran its engine; the data folder was beside the file |
| The engine names every failure | A stand-in tool run as a real child process fails, prints nothing, hangs, cannot start, reports another model, reports another session and reports no session; each leaves the agent blocked with the reason (`tests/test_engine.py`) |
| A tool that hangs, or whose engine is killed, is ended with everything it started | `FailureTests` in `tests/test_engine.py`, on Windows, with the job and with the job refused |
| An engine that stops at any point loses no block, session or input | `RecoveryTests` in `tests/test_engine.py` put the files in the state each stopping point leaves |
| Senders and the engine working at once never share an input number or lose an input | `AgentTests` in `tests/test_store.py`, six senders and a consumer |
| A fresh session is given the records | `RenewalTests` in `tests/test_engine.py`, against the stand-in tool |
| Each role's turns ask for the tool and model the file sets, and a change applies from the next turn | `tests/test_roles.py`: one tool with a model per role, a campaign's own values, a changed model in the same session, a changed tool in a fresh session, and a role with no model refused |
| A change to the file keeps its comments, and an unsafe change writes nothing | `EditTests` in `tests/test_roles.py`, including every setting of a new file and files written in forms hammer does not edit |
| The browser view shows a campaign and its buttons act on it | Driven in Chrome 159 against a campaign run by the stand-in tool, 85 checks, among them a reload, every control reached with the Tab key, drafts kept per agent, one send and text typed meanwhile kept, a stop, a retry and a release each carrying its turn, the whole of a shortened input, a note shown in the ledger at once with the list's scroll position kept, new lines counted while not scrolling, a turn of 3,400 lines capped at 3,000 with a notice, an older turn's output marked and left, "Show what happened" for a blocked agent, and where the keyboard goes after each; no script error and no request left this machine |
| The Roles and models panel reads and saves the configuration | Driven in Chrome 159: the fallback under each empty field and its change when a tool is chosen, what will be in use after saving, save for every campaign and for one campaign, a setting changed in the file meanwhile not overwritten and the typed value kept, a field changed back during a save, discard, and a close refused while a change is unsaved |
| The page can be used at high zoom, in the dark theme and with forced colors | In Chrome 159: windows the size of a 1500 by 950 window at 200% and at 400% zoom did not scroll sideways, and a field and the save button of the panel could each be brought into view; captures in the dark theme, with forced colors emulated and at a width of 700 pixels were read. The contrast of text, status marks, control borders and focus outlines was computed from the page's colors |
| A newcomer can start from the page alone | Driven in Chrome 159 from the page `hammer` opens on, 50 checks: the campaigns listed, folders browsed by name, a bad path and a bad name refused in words, a campaign started and the folder listing then closed, the strip that says no engine runs, the first steps marked as they are done, the explanation opened and closed by keyboard, an agent added, input sent with no engine, input taken back with the text returned and text already typed kept, a first turn and its reply, a blocked agent explained, and a width of 400 pixels |
| A first run needs nothing typed in the terminal | Driven in Chrome 159 from `hammer start` in a home with no configuration and all five tools installed, 29 checks: the terminal asked nothing, the form that adds an agent asked for the tool and model, no tool was chosen beforehand, a role with a tool was asked for the model alone and a role with its own model for the tool alone, a tool that already had a model was asked for none, a model typed for one tool was not carried to another, adding without a tool or a model was refused in the form, each tool brought its own list of models, the choice was saved and reported, and the first turn on it, a real Grok 1.0.122 turn asked for `grok-4.7`, completed and replied |
| A refused agent saves nothing, and no choice that is made is replaced | `StartTests` in `tests/test_commands.py`: a taken name, an undefined pair set, an unknown tool, a missing tool or model, a model for a tool that already has one, a role whose tool changed after the form was drawn, and a setting saved by someone else between hammer's reading and its writing |
| The models each tool offers are read from the tool and offered in every model field | Driven in Chrome 159 with the five tools installed, 32 checks: no tool asked before the panel opens and each asked once, no field offered a list but its own tool's, Copilot's list with the Microsoft models, Codex's without what it hides, Grok's default marked, Claude Code given hammer's own eight names and the panel saying so, each field offering the list of its tool and following a tool chosen and not yet saved, a listed name and an unlisted one both saved, and no sideways scroll at 400% zoom. `ModelsTests` in `tests/test_providers.py` reads each tool's recorded output |
| The tutorial is reading matter and nothing more | In Chrome 159, 8 checks: it opens without the token, asks the server for nothing but itself, runs no script, shows the version, each contents link reaches its section, and nothing scrolls sideways at 1500 or at 375 pixels. `tests/test_view.py` checks its policy and that every link in it leads inside it |
| The view's server reports every record and never a wrong state | `StateTests`, `ActionTests` and `RecordTests` in `tests/test_view.py`: a text one character over the excerpt, a queued input read whole, a turn with no result or an unreadable one, a stop, retry or release meant for another turn, a stop before the tool starts, a malformed record, a last record with no line feed, and output longer than one read |
| The view follows a real tool's turn as it happens | During a Codex 0.180.0 turn run by `hammer run`, a view in another terminal showed the agent's messages, commands and results within seconds, in Chrome with no script error |
| The view refuses what it should | `ProtectionTests` and `SettingsTests` in `tests/test_view.py`: no token, another host, another origin, a browser's request for leave, a path in a request, and a malformed or oversized change |
| A real reviewing turn ran through the engine | A Codex 0.180.0 agent on `gpt-6.3-astra` reviewed this repository in one turn of four minutes through `hammer run`; its 24 findings were each checked against the code and acted on |
| A second review ran through the engine and was acted on | The same tool and model reviewed the browser view, the roles and the engine in one turn of six minutes: 17 findings on use and accessibility, 2 on what the documents say about security, 21 defects and 7 suggestions. Each was checked against the code. All 40 findings were acted on; what could not be checked here, a screen reader above all, is listed under "Not verified" |
| A third review ran through `hammer ask` and was acted on | The same tool and model reviewed the page-first start, the short commands and the data folder in one turn: 3 defects to fix first, 11 more and 1 to consider, with 7 suggestions. Each was checked against the code. All 15 were acted on, and 4 of the suggestions; a time limit on `hammer ask`'s waiting was left out |
| A fourth review covered the model lists and the page-first choice | Codex 0.180.0 on `gpt-6.3-astra`, run read-only on the change before it was committed: 6 defects to fix first, all in the form that adds an agent and in reading a tool's list, 7 more and 5 suggestions. Every finding was acted on and 4 of the suggestions taken; the tests named in the row on refused agents come from it |
| A campaign carries on after its engine is killed | Live on Codex 0.180.0: the engine was killed while turn 2 ran, and the tool ended with it. `hammer campaign status` said the turn was cut off, the next `hammer run` recorded it as interrupted, and `hammer agent retry` ran it again as turn 3 in the same session. [How to use hammer](how-to-use.md#carry-on-after-an-interruption) holds the transcript |
| A fresh session on a real tool is given the records | Live on Codex 0.180.0: a turn started in a fresh session and the agent read the brief that lists its earlier turns. The service then refused that turn. The next turn continued the fresh session, and the agent answered a question about its earlier turns correctly after reading their records |
| Copilot loads skills hammer installed | `copilot skill list` on 1.0.125 showed them enabled in a project |
| Nothing shipped depends on Orca or Node.js | `tests/test_independence.py` scans every file under `src/hammer` |

Each live check used a short prompt and the tool's default permissions.

Not verified:

- **Python 3.14.5.** It is not installed here. The suite has not run on it.
- **Permissions.** No live turn used the option that runs every tool without
  confirmation, and no live turn changed a file. Live Codex turns ran
  commands that only read, which Codex allows by default. A real agent turn
  that changes files needs more: a headless Copilot turn denies any tool use
  that no rule allows. What Claude Code, Antigravity and Grok deny by
  default in a headless turn has not been looked at.
- **Real work on the other four tools.** Their live turns were short: recall
  a word, repeat a word. Only Codex has done a long turn through hammer.
- **Agents that steer each other.** In the live hand-offs a script carried
  one agent's reply to the next, as an operator does today. No agent has
  sent another agent input by itself.
- **The engine on other platforms.** It has run live on Windows only. Linux
  and macOS are not observed.
- **The terminal questions of a first `hammer ask`.** It asks for a tool, a
  model and a campaign name when run in a terminal for the first time. The
  suite answers them through a stand-in for the keyboard. The numbered list
  of models was run against the five installed tools with its answers piped
  in; nobody has typed them at a real terminal.
- **Most of the model names.** Each tool's list was read from the tool.
  Through hammer, turns ran on `gpt-6.3-astra` (Codex), `claude-sonnet-5.5`,
  `mai-code-2` and `mai-code-2-flash` (Copilot), the eight Claude Code
  names, `gemini-4-carbon-low` (Antigravity) and `grok-4.7` (Grok).
  `mai-code-1.1-flash` was asked for and Copilot refused it. No other listed
  name has been asked for.
- **A fresh session's first turn completing on a real tool, and compaction
  records in headless output.** On Codex a fresh session started and used
  its records, but the service refused its first turn. Only the stand-in
  tool has completed one.
- **The browser view with a tool other than Codex, in another browser, or
  on the target machine.** It has followed one real Codex turn and
  otherwise the stand-in tool, in Chrome on the development machine. The
  page's list of folders has run on Windows only.
- **The browser view with a screen reader, on a real Windows contrast
  theme, or at a real browser zoom.** What it announces follows from its
  markup. Forced colors and zoom were emulated in Chrome.
- **Starting a tool suspended on a managed machine.** It works on the
  development machine. Security software that objects to it would show as a
  turn that fails to start, with the reason.
- **Copilot 1.0.129 turns.** Its option list equals that of 1.0.125; no turn
  ran on it through hammer.
- **Skills in the other four tools.** No hammer-installed skill has been
  loaded in Claude Code, Codex, Antigravity or Grok.
- **The target machine, Linux and macOS.** hammer has run on Windows only.
  On a Mac it is experimental: written to work there and never run there.
  [How to use hammer](how-to-use.md#on-a-mac-experimental) has the commands
  for a Mac and says what to run first.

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

To run small real turns on the tools you have, alone and together, name each
tool with a model it accepts. This uses each tool's account:

```powershell
python tools/live_check.py --model copilot=THE-MODEL-NAME --model codex=THE-MODEL-NAME
```

To run an agent, with a scratch hammer home so that nothing touches your real
one. Put a model name your Copilot accepts in place of `THE-MODEL-NAME`:

```powershell
$env:HAMMER_HOME = "$env:TEMP\hammer-home"
python -m hammer config set defaults.provider copilot
python -m hammer config set models.copilot THE-MODEL-NAME
python -m hammer campaign new demo --workspace .
python -m hammer agent add demo alpha --role coordinator
python -m hammer agent send demo alpha "Reply with the single word: ready"
python -m hammer run demo
python -m hammer agent show demo alpha                          # the turn's input, outcome and reply
python -m hammer campaign status demo
python -m hammer agent note demo alpha "Decided X because Y."   # kept for every fresh session
python -m hammer agent renew demo alpha                         # the next turn starts a fresh session
python -m hammer view demo                                      # the campaign in your browser; Ctrl+C stops it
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
