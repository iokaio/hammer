# How to use hammer

This guide takes you from a machine with Python and one AI command-line tool
to a running campaign, and shows how to carry on after a restart, a stopped
engine, a failed turn or any other interruption.

hammer runs each agent one turn at a time and records every turn. Today you
are the one who gives each agent its input: agents do not yet send each
other messages, and no coordinator directs them for you.
[How hammer works](how-it-works.md) says what is built and what is planned.

The transcripts in this guide are real. They were recorded on Windows 11
with Python 3.12.10 and Codex 0.180.0, with the hammer home set to a scratch
directory, `D:\hammer-demo\live-home`. Only the file paths differ on your
machine.

## Before you start

You need:

- **Python 3.12 or later.** hammer uses nothing outside the standard
  library.
- **One AI command-line tool, installed and signed in**: Copilot, Claude
  Code, Codex, Antigravity or Grok. hammer starts the tool you already have;
  it does not install one or hold a credential.
- **hammer itself**, in one of three forms. Every example below writes
  `hammer`; type the form you have.

| You have | Type |
| --- | --- |
| The single file `hammer.pyz` | `python hammer.pyz` |
| The `src/hammer` folder | `python -m hammer`, from the folder that contains `hammer` |
| hammer installed with `pip` | `hammer` |

To make the single file on a machine that has this repository, run
`python tools/build_pyz.py`. It writes `dist/hammer.pyz`, which you copy to
the other machine.

## 1. Check the machine

```sh
hammer doctor
```

`doctor` lists Python, each AI tool it finds with its version, and the
skills. It is ready when the last line names at least one tool:

```text
Ready to launch turns with: Codex, Copilot, Claude, Antigravity, Grok (unverified).
```

A tool marked `unverified` is one on which hammer has not yet seen a turn
succeed. If the last line says no tool can launch turns, the lines above it
say what each tool lacks.

## 2. Say which tool and model each role uses

hammer ships no model names. You say once which tool to use and which model
to ask it for:

```sh
hammer config init
hammer config set defaults.provider codex
hammer config set models.codex gpt-6.3-astra
hammer config show
```

```text
Wrote D:\hammer-demo\live-home\config.toml
Open it in a text editor and set the default tool, a model for it, and a model for each role that should differ.
Set defaults.provider in D:\hammer-demo\live-home\config.toml. It applies from each agent's next turn.
Set models.codex in D:\hammer-demo\live-home\config.toml. It applies from each agent's next turn.
Configuration: D:\hammer-demo\live-home\config.toml
Default tool: codex
Models
  codex: gpt-6.3-astra
  copilot: not set
  claude: not set
  antigravity: not set
  grok: not set
Roles
  coordinator: codex, model gpt-6.3-astra
  coordinator-reviewer: codex, model gpt-6.3-astra
  troubleshooter: codex, model gpt-6.3-astra
  peer-writer of pair set default: codex, model gpt-6.3-astra
  peer-reviewer of pair set default: codex, model gpt-6.3-astra
Profiles
  none defined
```

Use your own tool's name (`copilot`, `claude`, `codex`, `antigravity` or
`grok`) and a model name that tool accepts. To give one role a different
model, set it for that role, for example
`hammer config set roles.coordinator.model NAME`. You can also edit
`config.toml` in a text editor, or use "Roles and models" in the browser
view. The [README](../README.md#run-agents) shows the file.

## 3. Start a campaign

A campaign is a set of agents working in one directory, the workspace.
Create it, add an agent and give the agent its first input:

```sh
hammer campaign new notes --workspace D:\hammer-demo\notes
hammer agent add notes lead --role coordinator
hammer agent send notes lead "Reply with the single word: ready"
hammer campaign status notes
```

```text
Created campaign notes in D:\hammer-demo\live-home\campaigns\notes
Set the tool and model of each role in D:\hammer-demo\live-home\config.toml or D:\hammer-demo\live-home\campaigns\notes\config.toml
Added agent lead as coordinator: codex, model gpt-6.3-astra
Queued input 001 for lead
Campaign notes: workspace D:\hammer-demo\notes
  lead: queued, coordinator, 0 turns
No engine is running this campaign. Queued input waits until you start one: hammer run notes
```

For input longer than a line, write it in a file and send the file:
`hammer agent send notes lead --file brief.md`.

Nothing has run yet. Input waits in the agent's inbox until an engine runs
the campaign.

Two choices are made when the campaign is created and are worth knowing
before the first real task:

- **Permissions.** By default a turn may use only what its tool allows
  without asking, which for most tools means it can read and cannot change
  files or run every command. `hammer campaign new NAME --allow-all-tools`
  lets every turn of the campaign use every tool without confirmation. Use
  it only for a workspace you are willing to let an agent change.
- **Limits.** `--time-limit MINUTES` is the longest a turn may run (120 by
  default), and `--concurrency N` is how many turns may run at once (4 by
  default).

## 4. Run it

```sh
hammer run notes
```

```text
lead: turn 1 started on codex with model gpt-6.3-astra
lead: turn 1 completed

Campaign notes: workspace D:\hammer-demo\notes
  lead: idle, coordinator, 1 turn
```

`hammer run` starts a turn for every agent that has input, waits for the
turns to end, and stops when nothing is queued. It ends with status 0 when
every agent is idle and status 1 when an agent is blocked.

There are two other ways to run:

- `hammer run notes --watch` keeps running and starts a turn whenever input
  arrives. Leave it in one terminal and send input from another. Ctrl+C
  stops it.
- `hammer run notes --view` does the same and opens the campaign in your
  browser.

To give the agent more work, send it more input. If an engine is running
with `--watch` or `--view`, the turn starts at once; otherwise run
`hammer run notes` again. Each agent continues its own session, so it
remembers its earlier turns.

## 5. Watch and steer

The browser view shows every agent, every turn and the running turn's
output, and has a button for every intervention:

```sh
hammer view notes
```

It prints an address and opens it in your browser. Only your machine can
reach it, and only with that address, which works until the command stops.
[Watching and steering a campaign](how-it-works.md#watching-and-steering-a-campaign)
describes the page and shows it.

Everything the page does is also a command, which works from any terminal
while the engine runs:

| To | Type |
| --- | --- |
| See each agent's state and whether an engine is running | `hammer campaign status notes` |
| Give an agent input for its next turn | `hammer agent send notes lead "..."` |
| Record a decision and its reason for every later session | `hammer agent note notes lead "..."` |
| End the turn that is running | `hammer agent stop notes lead` |
| Give a blocked agent its input again | `hammer agent retry notes lead` |
| The same, in a fresh session | `hammer agent retry notes lead --new-session` |
| Unblock an agent without giving it that input again | `hammer agent release notes lead` |
| Start the next turn in a fresh session | `hammer agent renew notes lead` |

## 6. Carry on after an interruption

Nothing a campaign knows is held in a running program. Agents, queued
input, turns, sessions and notes are files in the hammer home, written so
that a stop at any moment leaves them readable. To carry on after any
interruption you run the same commands again:

```sh
hammer campaign status notes     # what state is everything in?
hammer run notes                 # settle what was cut off and run what is queued
```

The cases below say what you will see and what to type.

### The machine restarted, the terminal was closed or the engine was killed

A turn was running and its engine is gone. On Windows the turn's tool and
everything it started ended with the engine.

`status` still shows the turn as running, because no engine has looked at
it since, and says so:

```text
Campaign notes: workspace D:\hammer-demo\notes
  lead: running, coordinator, 2 turns
No engine is running this campaign. A turn shown as running was cut off when its engine stopped: hammer run notes records it as interrupted, and hammer agent retry then gives the agent its input again.
```

Run the campaign again. The engine records the cut-off turn as interrupted
and does not run it again by itself, because it cannot know how far the
agent got:

```sh
hammer run notes
```

```text
lead: turn 2 interrupted (the engine stopped while this turn was running)

Campaign notes: workspace D:\hammer-demo\notes
  lead: blocked, coordinator, 2 turns
    turn 2 interrupted: the engine stopped while this turn was running
```

Look at what the turn left in the workspace if it was changing files. Then
give the agent the same input again and run:

```sh
hammer agent retry notes lead
hammer run notes
```

```text
lead will receive its unfinished input again in a new turn
lead: turn 3 started on codex with model gpt-6.3-astra
```

The new turn continues the agent's session, so the agent still has what it
learned before the interruption. Input that was queued and had not been
taken into a turn is untouched and is delivered in order.

In the recorded run the engine was killed while turn 2 ran. Turn 3
continued the same Codex session, as its record shows.

### You pressed Ctrl+C

hammer prints `Stopping: ending the turns that are running.`, ends each
running turn's tool and records each turn as interrupted. Every agent that
was running is then blocked. Retry each one you want to continue, as above:

```sh
hammer campaign status notes
hammer agent retry notes lead
hammer run notes
```

Agents that were idle or had only queued input need nothing: `hammer run`
carries on with them.

### A turn failed

A tool can fail a turn: the service refuses the request, the account is out
of credit, the network drops, the tool exits with an error. hammer records
the tool's own words and blocks the agent. This is the recorded run's third
turn:

```text
lead: turn 3 failed (the tool exited with status 1 and reported status 1; Invalid prompt: your prompt was flagged as potentially violating our usage policy. Please try again with a different prompt: ...)

Campaign notes: workspace D:\hammer-demo\notes
  lead: blocked, coordinator, 3 turns
    turn 3 failed: the tool exited with status 1 and reported status 1; Invalid prompt: your prompt was flagged ...
```

You have three choices:

```sh
hammer agent retry notes lead                 # the same input, same session
hammer agent retry notes lead --new-session   # the same input, in a fresh session given the agent's records
hammer agent release notes lead               # do not deliver that input again
```

Retry when the cause has passed. Retry in a fresh session when the session
itself seems to be the problem. Release when the input is what the tool
refuses, then send different input:

```sh
hammer agent release notes lead
hammer agent send notes lead "In one sentence, say which of your earlier turns completed."
hammer run notes
```

```text
lead is no longer blocked; its unfinished input was not queued again
Queued input 003 for lead
lead: turn 5 started on codex with model gpt-6.3-astra
lead: turn 5 completed

Campaign notes: workspace D:\hammer-demo\notes
  lead: idle, coordinator, 5 turns, 2 in session 2
```

In the recorded run the service refused the retried input twice, in the old
session and in a fresh one, and the agent carried on after a release and a
different input. Its reply to that input was "Only turn 1 completed.",
which it took from its own turn records.

### A turn hangs or runs too long

A turn that runs past the campaign's time limit is ended and recorded as
timed out, and its agent is blocked. To end a turn sooner:

```sh
hammer agent stop notes lead
```

The engine ends that turn's tool and everything it started, records the
turn as interrupted with the reason "the operator stopped this turn", and
leaves the other turns running. Then retry or release the agent as above.

### hammer refused the turn

hammer refuses a turn it cannot run as asked, for example when the model
set for the agent's role has been removed from `config.toml`, or the
installed tool does not document an option the turn needs. The agent is
blocked with the reason, which names what to change, and its input is kept.
Fix what the reason names, then:

```sh
hammer config show notes
hammer agent retry notes lead
hammer run notes
```

### The browser or `hammer view` closed

Nothing needs resuming. The view keeps no state and the engine does not
know whether one is running. Start it again and use the new address:

```sh
hammer view notes
```

If the view was started by `hammer run notes --view`, closing the browser
leaves the engine running. Stopping that command stops both.

### "an engine is already running this campaign"

Only one engine may run a campaign. This message names the process that
holds it. Use that engine, or stop it first.

An engine that died holds nothing: the next `hammer run` takes the campaign
over without being told to. The one exception is a campaign directory that
was last run from another machine, for example on a shared drive. hammer
then says the campaign is held by a process on that host and leaves the
record in place, because it cannot see whether that engine still runs. If
you know it does not, remove the `engine.lock` file the message names and
run again.

### The agent's session has grown old

You do not need to do anything. After 40 turns, or after the tool has
compacted the session 3 times, hammer starts the agent's next turn in a
fresh session and gives it the agent's original instructions, every note
you recorded, a line for each earlier turn and the latest five turns in
full. The agent keeps its name, its inbox and its history.

Two commands let you shape this:

```sh
hammer agent note notes lead "Round once, after summing, because rounding each line gives one-cent differences."
hammer agent renew notes lead
```

```text
Recorded in the ledger of lead
lead will start its next turn in a fresh session built from its records
```

A note is a decision and its reason, and every fresh session is given every
note. `renew` asks for a fresh session at the next turn without waiting for
the limits.

## Where everything is kept

Everything a campaign knows is in the hammer home: `.hammer` in your home
directory, or the directory the `HAMMER_HOME` environment variable names.
Nothing is written into the workspace by hammer itself.

```text
config.toml                       the tool and model of each role
campaigns/notes/
  campaign.json                   the workspace and the campaign's limits
  config.toml                     this campaign's own values, if it has any
  agents/lead/
    agent.json                    the agent's state, session and counts
    inbox/                        input waiting for the next turn
    ledger.md                     the notes you recorded
    turns/001/                    one directory for each turn
      input/                      what the agent was given
      brief.md                    the file the tool was told to read
      command.json                the command hammer ran
      output.jsonl                everything the tool printed
      result.json                 the outcome, the reply and the session
```

To back up a campaign, stop its engine and copy the hammer home. The
records are plain text and JSON, so you can read them without hammer.

## More

- `hammer --help`, `hammer COMMAND --help` and
  `hammer COMMAND ACTION --help` explain every command.
- [How hammer works](how-it-works.md) explains what happens in a turn, what
  hammer refuses, how sessions are renewed and what the browser view shows.
- [Compatibility](compatibility.rst) records which tool versions each
  behavior was observed on.
