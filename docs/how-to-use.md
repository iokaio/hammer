# How to use hammer

This guide takes you from a machine with Python and one AI command-line tool
to a running campaign, and shows how to carry on after a restart, a stopped
engine, a failed turn or any other interruption.

hammer runs each agent one turn at a time and records every turn. You give
an agent its input, and agents give each other work through hammer: a
coordinator asks you for the agents it wants, gives them tasks and reads
their reports. [Let agents work together](#7-let-agents-work-together)
shows it. [How hammer works](how-it-works.md) says what is built and what
is not.

The transcripts of turns in this guide are from real runs made while hammer
was being developed, on Windows 11 with Python 3.12.10 and Codex 0.180.0,
in scratch directories under `D:\hammer-demo`. They were not made again
for release 9000.42.1. Your paths, tool, model and the agents' words will
differ, and so will two things hammer prints now: before a turn, `ask`
says which access the campaign gives, and a status has a line each for
access, agent tools and unreadable requests, as
[Start a campaign](#3-start-a-campaign) shows. The examples of
interruptions were recorded before some messages were reworded, and are
shown as hammer words them now. The status in "Let agents work together"
was recorded before hammer had an agent of its own, in a campaign with
restricted access, and has the line hammer now prints about that agent.
The run that shows that agent, SysQ, was on Claude Code 2.1.358. The
output of `config` and of the commands in "Start a campaign", which need
no AI tool, is from hammer 9000.42.1 on Python 3.12.10.

hammer has been run on Windows only. On a Mac it is experimental: see
[On a Mac](#on-a-mac-experimental).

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

Download `hammer.pyz` from [hammer.ioka.io](https://hammer.ioka.io) or the
[latest release](https://github.com/iokaio/hammer/releases/latest).
To make the file yourself on a machine that has this repository, run
`python tools/build_pyz.py`. It writes `dist/hammer.pyz`, which you copy to
the other machine.

**Put `hammer.pyz` in a folder of its own, outside your code**, for example
`C:\tools\hammer`. hammer keeps everything in one folder named `.hammer`
beside the program: next to `hammer.pyz`, or at the top of a copy of the
source folder. Only a hammer installed with `pip` keeps it in your home
directory instead. Copying the folder to another machine takes your
campaigns' records with it, and removing the folder removes them.
[Where everything is kept](#where-everything-is-kept) has the details.

`python` must be told where the file is, so the command depends on where
your terminal is open:

```powershell
D:\work\orders-service> python C:\tools\hammer\hammer.pyz     # in the project: give the path
C:\tools\hammer> python hammer.pyz                             # in hammer's folder: the name is enough
```

To write `hammer` alone, as this guide does, define it once. In PowerShell,
add this line to your profile (`notepad $PROFILE`):

```powershell
function hammer { python C:\tools\hammer\hammer.pyz @args }
```

### On a Mac (experimental)

**hammer has never been run on a Mac.** It is written to work there with
the standard library alone, but every check recorded in
[Compatibility](compatibility.rst) was made on Windows. Until it has been
run on macOS, treat it as experimental there. Run the suite first, from the
repository, and expect to be the first to see whatever fails:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```

Everything in this guide applies, with three differences:

- **The command is `python3`**, and it must be Python 3.12 or later. The
  installed version depends on the machine. Check it with
  `python3 --version`.
- **Paths are the Mac's.** Build and place the file like this:

  ```sh
  python3 tools/build_pyz.py                # writes dist/hammer.pyz
  mkdir -p ~/tools/hammer                   # hammer's own folder, outside your code
  cp dist/hammer.pyz ~/tools/hammer/
  cd ~/work/orders-service                  # the project
  python3 ~/tools/hammer/hammer.pyz         # give the path to the file
  ```

  To write `hammer` alone, add `alias hammer='python3 ~/tools/hammer/hammer.pyz'`
  to `~/.zshrc` and open a new terminal.
- **The data folder is hidden in Finder**, because its name starts with a
  dot. It is `~/tools/hammer/.hammer`; `ls -a ~/tools/hammer` lists it, and
  Command-Shift-period shows it in Finder.

What has not been seen to work on a Mac: finding the AI tools, ending a
turn's tool together with everything it started, the locks that keep two
commands from writing at once, and the page's list of folders.
`python3 tools/live_check.py --model TOOL=MODEL` checks a tool you have
with a series of short real turns, in a hammer home of its own. The turns
use that tool's account.

## The short way

Two commands cover most of what you will do. `hammer` alone opens a page
on which you choose the campaign. `hammer ask` takes the campaign from the
directory you are in, so you rarely name one.

### In your browser: `hammer`

Run hammer with no command, in a terminal:

```sh
hammer
```

```text
hammer runs AI command-line tools turn by turn, records every turn, and shows them on a page in your browser.
Everything it keeps is in D:\hammer-demo\portable\.hammer. Ctrl+C here stops it; hammer --help lists every command.
Tool and model: codex, model gpt-6.3-astra   (change them with hammer config set, or under Roles and models on the page)
hammer in your browser: http://127.0.0.1:50826/#...
Only this machine can reach it, and only with this address. It stops when this command stops.
On that page, open a campaign or start a new one in the directory you choose.
```

hammer asks nothing in the terminal. The first time, when no tool and model
are chosen yet, the third line says so instead, and the page asks for them
where you add the first agent.

The page opens on your campaigns. A campaign is a project: one directory
and the agents that work in it. Open one to carry on where it stopped, or
start a new one. The directory you ran `hammer` in is already filled in;
choose folders to go to another, or type a path. The directory can be one
repository or a folder that holds several.

Choose **Agent access** before you press Start or Open. New campaigns
default to **Full access**, which lets agents run commands and change or
delete files as you, even outside the project. Codex runs without its
sandbox. Choose **Restricted** to keep each tool's own rules. An existing
campaign shows its saved choice. If the record has none, it opens restricted.

The screenshots use invented campaigns and the test suite's stand-in
for an AI tool. **Agent tools** lets agents make requests to hammer
during a turn. It is separate from **Agent access**.

![The chooser shows a restricted campaign and a new campaign with Full access and Agent tools on](diagrams/22-choose-campaign.png)

Once you choose, the same `hammer` command runs that campaign's turns, and
the page becomes the campaign's page. While no agent has had a turn it
lists what to do first and what is already done: add an agent, type what
it should do, press Send. "How this works", at the top, explains the page
and the words it uses.

**Tutorial**, at the top and on the first page, opens in a tab of its own.
It walks through a first project step by step, each step naming where on
the page it is done, and then covers what makes hammer work well: when to
add agents, how to write an input, what an agent remembers and what a turn
may do. Keep it beside the hammer page the first time.

![The tutorial shows how to check access and agent tools before starting a project](diagrams/25-tutorial.png)

The first time, the form that adds an agent also asks which AI tool to use,
of those installed on this machine, and which model to ask it for. Click the
model field to choose from the names the tool itself lists, or type
another model's full name. Both are saved for every campaign, and "Roles
and models", at the top, changes them later.

Here the tool and model are already set. With no engine running,
the strip shows how to start one.

![The garden campaign before its engine starts, with three steps still to do and the Add an agent form open](diagrams/23-getting-started.png)

Ctrl+C in the terminal stops the engine and the page. Run `hammer` again
and open the campaign to see the saved turns. Check for blocked agents.

### In the terminal: `hammer ask`

A first `ask` in a directory creates its campaign with full access: the
agent can run commands and change files as you, also outside the project.
To keep each tool's own rules, create the campaign first with
`hammer campaign new NAME --restricted`, from that directory.
[Start a campaign](#3-start-a-campaign) says what access means.

From the directory the agent should work in:

```sh
hammer ask "Reply with the single word: ready"
```

```text
Added the campaign's first agent, lead, as coordinator: codex, model gpt-6.3-astra. The command for this: hammer agent add notes lead --role coordinator
Queued input 001 for lead.
lead: turn 1 started on codex with model gpt-6.3-astra
   says  I’ll read the brief and check what it asks me to deliver.
   tool  shell "C:\\Program Files\\PowerShell\\7\\pwsh.exe" -Command "Get-Content -Raw -LiteralPath '...\\turns\\001\\brief.md'"
     ok  exit 0 · Reply with the single word: ready
   says  ready
lead: turn 1 completed
ready
```

`ask` queues the input, runs the turn, shows what the tool says and does
while it works, and prints the reply. The reply alone goes to standard
output, so `hammer ask "..." > answer.txt` keeps just the answer.

`ask` starts turns for that agent only and ends when the turn that took
your input has ended; input waiting for other agents stays queued. When an
engine is already running the campaign, `ask` leaves the turn to it and
waits. It stops waiting, and says why, if the input is taken back or the
agent becomes blocked on an earlier turn, and it runs the turn itself if
that engine stops first. It ends with status 0 only when the turn
completed.

In a terminal, a first `ask` in a directory with no campaign asks for what
is missing: the tool and model if none is set, and a name for the campaign.
For the model it prints a numbered list of the names the tool offers; type
a number, or another model's full name. It says the command each
answer stands for. A campaign with no agent is given one named `lead`.

The other everyday commands follow the same pattern:

| To | Type |
| --- | --- |
| Read the latest turn's input, calls to hammer, outcome and reply | `hammer show` |
| List every turn and the input that waits | `hammer show --list` |
| See what each agent is doing, its live load and whether an engine is running | `hammer status` |
| Queue input without running it | `hammer send "..."` |
| Take queued input back | `hammer withdraw` |
| End the turn that is running | `hammer stop` |
| Give a blocked agent its input again, or drop that input | `hammer retry`, `hammer release` |
| Record a decision and its reason for every later session | `hammer note "..."` |
| Open the campaign's page, or run its turns | `hammer view`, `hammer run` |

When the campaign has several agents, name the one you mean:
`hammer ask "..." --to checker`, `hammer show checker`. When you are in
another directory, name the campaign: `--campaign notes`. hammer never
picks one of several for you; it lists them and stops.

### Reading turn load

On Windows, the running agent's card and `hammer status` show processes in
the turn's job, processor use and committed memory. The page header and
status command also show the total for all running turns. Processor use is
averaged between samples about two seconds apart. One fully used core is
100%, so a busy turn can exceed 100%. The seconds used include CPU time from
job members that have already exited. Memory sums the sampled private
commit of live members, in MiB. Work in WSL, a service or an existing
build server outside the job falls outside these figures.

A figure is **not available** if hammer has no fresh, readable measurement.
The processor rate needs two samples, and the live memory reading needs
a readable, stable set of at most 1,024 job members. A campaign total for a
figure needs a reading from every running turn. Linux and macOS show load
as unavailable.

Open a finished turn in **Turns** or use `hammer agent show NAME AGENT`.
The record keeps the highest sampled process count and processor rate, the
job's peak committed memory and the cumulative processor seconds through
the final reading. Brief bursts can fall between samples of count and rate.
Turns recorded before this feature show their other details as usual.

## Step by step

The same, one explicit command at a time. These forms name the campaign and
the agent in full, ask nothing, and are the ones to put in a script.

### 1. Check the machine

```sh
hammer doctor
```

`doctor` says where hammer keeps its data, then lists Python, each AI tool
it finds with its version, and the skills. It is ready when it names at
least one tool:

```text
Ready to launch turns with: Codex, Copilot, Claude, Antigravity, Grok.
```

A turn has been seen to succeed on each of the five. A tool that is added
to hammer before that has happened is marked `unverified` wherever it is
listed. If doctor says no tool can launch turns, the lines above say what
each tool lacks.

### 2. Say which tool and model each role uses

You say once which tool to use and which model to ask it for.
`hammer models codex` lists names to choose from:

```sh
hammer models codex
hammer config set defaults.provider codex
hammer config set models.codex gpt-6.3-astra
hammer config show
```

The list is Codex's own, as it printed it on the machine this was written
on, and the lines that follow are from the other three commands:

```text
Codex lists these itself:
  gpt-6.3-astra
  gpt-6.2-astra
  gpt-6.2-sol
  gpt-6.1-terra
  gpt-6.1-sol
  gpt-6-astra
  gpt-6-sol
  gpt-6-luna
  gpt-5.6-luna
  Choose one: hammer config set models.codex MODEL
These are suggestions. You can name any other model by its full name, and a tool may refuse a name it lists if your account cannot use it.
```

Codex, Copilot, Antigravity and Grok print their own lists, so what you see
is what your installed version offers. Claude Code prints none, so hammer
shows a short list of its own and says which version it was read from.
`hammer models` with no tool lists all five.

```text
Set defaults.provider in D:\hammer-demo\guide\home\config.toml. It applies from each agent's next turn.
Set models.codex in D:\hammer-demo\guide\home\config.toml. It applies from each agent's next turn.
hammer does not check a model or effort name: a tool that does not accept it fails the turn and says so.
Configuration: D:\hammer-demo\guide\home\config.toml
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
  sys-q: codex, model gpt-6.3-astra
  peer-writer of pair set default: codex, model gpt-6.3-astra
  peer-reviewer of pair set default: codex, model gpt-6.3-astra
Profiles
  none defined
```

Use your own tool's name (`copilot`, `claude`, `codex`, `antigravity` or
`grok`) and a model name that tool accepts. The first `config set` writes
`config.toml` with every setting explained in comments, which later changes
keep. To give one role a different model, set it for that role, for example
`hammer config set roles.coordinator.model NAME`. You can also edit
`config.toml` in a text editor, or use "Roles and models" on the page. The
[README](../README.md#run-agents) shows the file.

A role is what an agent is for. It decides which tool and model the
agent's turns ask for, and what the agent may ask hammer for: only a
coordinator may ask for agents and give tasks, and a peer writer and a
peer reviewer of one set work as a pair. What the agent does comes from
the input you send it.

### 3. Start a campaign

Create the campaign for a directory, its workspace, add an agent and give
the agent its first input:

```sh
hammer campaign new notes --workspace D:\hammer-demo\guide\notes
hammer agent add notes lead --role coordinator
hammer agent send notes lead "Reply with the single word: ready"
hammer campaign status notes
```

```text
Created campaign notes in D:\hammer-demo\guide\home\campaigns\notes
Its agents work in D:\hammer-demo\guide\notes
Full access. Agents can run commands and change files as you outside the project. Codex runs without its sandbox. To restrict: hammer campaign allow-tools notes off
Agent tools: on
Next, add an agent: hammer agent add notes AGENT --role coordinator
Added agent lead as coordinator: codex, model gpt-6.3-astra
Next, give it work: hammer agent send notes lead "what to do"
Queued input 001 for lead
No engine is running this campaign. Start the turn: hammer run notes   (add --view to watch it in your browser)
To take it back before then: hammer agent withdraw notes lead --input 1
Campaign notes: workspace D:\hammer-demo\guide\notes
  lead: queued, coordinator, 0 turns
Tools act without asking: yes   (hammer campaign allow-tools notes off)
Agent tools: on   (hammer campaign agent-tools notes on | off)
Requests hammer cannot read by its rules: read by SysQ, and a reading that passes hammer's checks is taken   (hammer campaign decisions notes off | suggest | apply)
No engine is running this campaign. Queued input waits until you start one: hammer run notes
```

Each command ends by naming the next one. For input longer than a line,
write it in a file and send the file:
`hammer agent send notes lead --file brief.md`.

Nothing has run yet. Input waits in the agent's inbox until an engine runs
the campaign, and until then `hammer agent withdraw notes lead` takes it
back.

Two choices are made when the campaign is created and are worth knowing
before the first real task:

- **Permissions.** `hammer campaign new NAME` and a first `hammer ask`
  that creates a campaign grant your agents full access without asking.
  Agents can run any command and change any file your account can reach.
  To keep each tool's own rules, run `hammer campaign new NAME --restricted`
  before sending work. The explicit `--allow-all-tools` still works.
  To change access, press **Change** beside the current setting in the page
  header or use `hammer campaign allow-tools NAME on` for full access and
  `off` for restricted access. Each agent uses the new setting from its
  next turn. SysQ always stays restricted.

  **Grok.** On 1.0.122 a shell command that needed approval ended the
  turn before the agent could reply. With restricted access hammer
  tells your agents on Grok to avoid shell commands, use file tools and
  name any command it still needs. If you decide to grant the whole
  campaign the access described above, run
  `hammer campaign allow-tools NAME on`. Send the work again if the agent
  replied, or retry the turn if it failed. Run
  `hammer campaign allow-tools NAME off` to restrict access for
  subsequent turns.
- **Limits.** `--time-limit MINUTES` is the longest a turn may run (120 by
  default), `--concurrency N` is how many turns may run at once (4 by
  default), and `--message-limit N` is how many messages agents may pass
  each other before hammer holds the next ones for you (30 by default;
  `hammer campaign limit NAME N` changes it).

Two other choices can wait until agents work together. `--agent-tools`
controls how agents ask for things. `--decisions` says what hammer does
with a request block it cannot read. By default it asks its own agent,
SysQ, and acts on a reading that passes its checks.
[Let agents work together](#7-let-agents-work-together) explains both.

### 4. Run it

```sh
hammer run notes
```

```text
lead: turn 1 started on codex with model gpt-6.3-astra
lead: turn 1 completed
lead replied in turn 1:
  | ready

Campaign notes: workspace D:\hammer-demo\notes
  lead: idle, coordinator, 1 turn
Read a turn and its reply: hammer agent show notes AGENT
```

`hammer run` starts a turn for every agent that has input, waits for the
turns to end, and stops when nothing is queued. It prints the first lines
of each reply. It ends with status 0 when every agent is idle and status 1
when an agent is blocked.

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

### 5. Read what happened

```sh
hammer agent show notes lead
```

```text
lead, turn 1 of 1: completed (codex, model gpt-6.3-astra)

--- input ---
Reply with the single word: ready

--- reply ---
ready

The turn's files: D:\hammer-demo\live2-home\campaigns\notes\agents\lead\turns\001
```

`show` prints the latest turn unless you name one with `--turn N`.
`--output` adds what the tool said and did, `--list` lists every turn with
how it ended and the input that waits, and `--ledger` prints the agent's
notes.

Use `--sent` or **Everything hammer sent** beside the turn's input to
read the recorded command and brief. A refused turn may have no command.
The brief names the workspace, gives the agent its input and explains
how to make requests. On later turns with request blocks, it can point
to a guide instead of repeating it. Coordinators and pair members also
get a file with their role's instructions. **The linked files show
their current contents.** hammer rewrites them as turns start.

When hammer renews a session, the brief includes the original input, the
ledger, the latest five turns in full and excerpts from earlier turns.
The tool can add its own instructions and skills outside this record.

### 6. Watch and steer

The page shows every agent, every turn and the running turn's output, and
has a button for every intervention:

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
| Add an agent | `hammer agent add notes NAME --role ROLE` |
| Give an agent input for its next turn | `hammer agent send notes lead "..."` |
| Take queued input back | `hammer agent withdraw notes lead` |
| Read a turn, the list of turns or the ledger | `hammer agent show notes lead` |
| Record a decision and its reason for every later session | `hammer agent note notes lead "..."` |
| End the turn that is running | `hammer agent stop notes lead` |
| Give a blocked agent its input again | `hammer agent retry notes lead` |
| The same, in a fresh session | `hammer agent retry notes lead --new-session` |
| Unblock an agent without giving it that input again | `hammer agent release notes lead` |
| Start the next turn in a fresh session | `hammer agent renew notes lead` |
| Set the tool and model of a role | `hammer config set roles.ROLE.model NAME` |
| See the models a tool offers | `hammer models TOOL` |
| See what agents asked for and what waits for you | `hammer request list notes` |
| Add the agent a request asks for | `hammer request approve notes N` |
| Turn a request down, with a reason | `hammer request decline notes N "..."` |
| Answer an agent's question | `hammer request answer notes N "..."` |
| Deliver the messages hammer held at the limit | `hammer request carry-on notes` |
| Act on a request as SysQ read it | `hammer request apply notes N` |
| Set SysQ's reading aside | `hammer request keep notes N` |
| Choose what hammer does with a request it cannot read | `hammer campaign decisions notes off`, `suggest` or `apply` |
| Tell SysQ how you want unclear requests read | `hammer agent note notes sys-q "..."` |
| See the tasks agents gave each other | `hammer task list notes` |
| Withdraw shared work by assignment request number | `hammer task withdraw notes N` |
| Give agents hammer's tools or use request blocks only | `hammer campaign agent-tools notes on` or `off` |

### 7. Let agents work together

Tell the coordinator what to do in ordinary words. With **Agent tools**
it can ask hammer which agents and models it can name in a request.
If it gives a task an invalid name, it learns why at once and can correct
it before the turn ends. hammer acts on the request only after the turn
completes. Open the turn on the page or run `hammer show lead` to read
each call and its answer.

Agent tools are on by default for all five AI tools with either full or
restricted access. Choose **Agent tools** when you create or open the
campaign, or at the top of the page. In a terminal, use `--agent-tools off` with
`hammer campaign new`, or run `hammer campaign agent-tools notes off` for
an existing campaign. Use `on` to offer the tools again. This changes
future turns and leaves agent access alone. [Agent tools and MCP](mcp.md)
says how they work and what to check if a tool is missing.

When these tools are off or unavailable, an agent makes its request in
the final reply with a block like this one.

````text
```hammer-request
kind: assign
task: read-readme
to: checker

Read README.md and report in one sentence what the program does.
```
````

Each turn's brief tells the agent how to ask. The same six kinds of
request work either way.

| Kind | What it asks | Who may use it | What hammer does |
| --- | --- | --- | --- |
| `add-agent` | A new agent with a name and a role | A coordinator | Waits for you to approve or decline |
| `assign` | Work for an agent, a pair or the next free peer writer | A coordinator | Queues named work or adds a shared task to the list. Each task owes a report. |
| `report` | The outcome of a task, with any new or resolved limits | The agent holding the task | Relays the report and records the limits |
| `ask` | A question for an agent or for you | Any agent | Queues it for the agent, or waits for your answer |
| `answer` | The answer to another agent's question | Any agent | Queues it for the agent that asked |
| `note` | A decision and its reason | Any agent | Adds it to the agent's own ledger |
| `limit` | A gap, risk, missing check or deferral | A coordinator | Records an open limit |

When asking for a pair, you can name the tools and models in ordinary
words. The coordinator can look up model names or read them in the guide
to request blocks. If several variants fit, the coordinator should suggest
one and say which. You can change the tool or model when you approve each
of the two requests. You can also name a model outside the list.

In this recorded example the coordinator, `lead`, uses blocks to ask for
a third agent and give the second one a task.

```sh
hammer agent add notes checker --role coordinator-reviewer
hammer agent send notes lead "Ask hammer to add an agent named helper with the role troubleshooter. Then give the agent checker a task named read-readme: read README.md and report in one sentence what the program does. Change no files."
hammer run notes
```

`````text
lead: turn 1 started on codex with model gpt-6.3-astra
lead: turn 1 completed
lead replied in turn 1:
  | ```hammer-request
  | kind: note
  |
  | Request helper as a troubleshooter at the operator's direction. Assign read-readme to checker because the task requires only reading and reporting. No files may be changed.
  | ```
  |
  | ```hammer-request
  | kind: add-agent
  | name: helper
  | role: troubleshooter
  |
  | Provide troubleshooting support for the notes campaign as requested by the operator.
  | ```
  |
  | ```hammer-request
  | kind: assign
  | task: read-readme
  | to: checker
  |
  | Read README.md in the project root and report in exactly one sentence what the program does. Check that your description is supported by the README. Change no files. Submit your result using a report request for read-readme.
  | ... the whole reply: hammer agent show notes lead --turn 1
lead: request 1, a note for its ledger: added to the ledger of lead
lead: request 2, add an agent: waits for you
lead: request 3, work for an agent: given to checker as task read-readme
lead waits for you: hammer request list notes
checker: turn 1 started on codex with model gpt-6.3-astra
checker: turn 1 completed
checker replied in turn 1:
  | ```hammer-request
  | kind: report
  | task: read-readme
  | outcome: done
  |
  | As verified in README.md, notes is a command-line program that lets users add and list dated notes stored in a text file.
  | ```
checker: request 4, a report on a task: task read-readme is done, and lead was told
lead: turn 2 started on codex with model gpt-6.3-astra
lead: turn 2 completed
lead replied in turn 2:
  | Checker completed `read-readme`. I verified the report against `README.md`.
  |
  | `notes` is a command-line program that lets users add and list dated notes stored in a text file.
  |
  | No files were changed. Request 2 to add `helper` as a troubleshooter remains pending operator approval.

Campaign notes: workspace D:\hammer-demo\notes
  checker: idle, coordinator-reviewer, 1 turn
  lead: idle, coordinator, 2 turns
1 request waits for you: hammer request list notes
Tools act without asking: no   (hammer campaign allow-tools notes on)
Requests hammer cannot read by its rules: read by SysQ, and a reading that passes hammer's checks is taken   (hammer campaign decisions notes off | suggest | apply)
Read a turn and its reply: hammer agent show notes AGENT
`````

One run carried the work through three turns: `lead` gave the task,
`checker` did it and reported, and `lead` read the report. You typed
nothing in between. The task went to `checker` as queued input that begins
`[hammer request 3] lead gives you the task read-readme.` and says how to
report, and the report went to `lead` the same way.

**What waits for you.** A new agent is never added without you, because it
spends your tool's quota and can act in the workspace:

```sh
hammer request list notes
```

```text
Campaign notes: 1 request waits for you
  request 2 from lead, turn 1: add an agent: add helper as troubleshooter
    it would run on codex, with model gpt-6.3-astra
    waits for you: hammer request approve notes 2   or: hammer request decline notes 2 "why"
Messages between agents: 2 of 30 passed.
```

```sh
hammer request approve notes 2
```

```text
Approved request 2: helper was added as troubleshooter, on codex with model gpt-6.3-astra. lead is told in its next turn.
No engine is running this campaign. Queued input waits until you start one: hammer run notes
```

`--tool` and `--model` on `approve` choose another tool or model than the
request or the role names. `hammer request decline notes 2 "why"` turns
the request down and gives the agent your reason. A question an agent puts
to you waits the same way, for `hammer request answer notes N "..."`.
`hammer request list notes --all` lists every request with what became of
it, and `hammer request show notes N` prints one in full.

On the page a waiting request appears in the strip at the top. The card
under the turn's reply has Approve and Decline or a box for your answer.

![Two requests from lead with controls to approve or decline a new agent and to answer a question](diagrams/26-requests-waiting.png)

**Tasks.** Every task owes a report. Once hammer has read the reply,
it reminds an agent that completed a turn without reporting or asking
a question. A question resets the reminder. A second such omission
makes the task silent. Whoever assigned the task hears about silence
and failed turns.

```sh
hammer task list notes
```

```text
Campaign notes: 1 task
  read-readme: done; for checker; given by lead in request 3
```

**Pairs.** A peer writer and a peer reviewer added with the same `--set`
are a pair. A coordinator gives the pair a task by naming the set. hammer
gives the task to the writer, passes the writer's report to the reviewer,
and passes the reviewer's changes back, for up to three rounds. When the
reviewer agrees the task is done; after three rounds without agreement
both positions go to whoever gave the task.

The reviewer questions the task as well as the implementation. When a
problem needs a change to the task, the reviewer asks the agent who gave it.
A blocked report can stop the task in the first round and explain why.

```sh
hammer agent add notes writer --role peer-writer --set default
hammer agent add notes reviewer --role peer-reviewer --set default
```

Give concurrent writers different files when they share a workspace.
With Git, the operator can give each pair its own copy.

#### Give pairs separate copies

Open **Copies** on the campaign page. Read and accept the notice that
Git will add worktree and branch records in the repository's common Git
directory. Choose **Give this pair its own copy** beside a set, or
**Give every pair its own copy** to enable each set in the campaign
today. New sets can be enabled when you add them.

```sh
hammer copy enable notes --acknowledge-git
hammer copy enable notes --pair docs --acknowledge-git
hammer copy list notes
```

Use the root of a Git repository with a commit and a hammer home outside
that workspace. A Git worktree can be the original project. hammer
refuses a dirty checkout, a folder within a repository, and projects
with submodules. Each worktree starts from a commit. Set up any build
files or dependencies you need in the copy, since ignored untracked
files stay in the original. Give the pair a named assignment with
`pair: SET`. Shared work still goes to free writers based in the original
workspace.

The writer and reviewer share a directory and branch, which the page,
`hammer status` and the coordinator's brief show. A turn's brief treats
the original checkout and other copies as outside its project. Directory
changes start fresh tool sessions. Copies keep relative file edits
separate. The AI tool still enforces the campaign's selected access mode,
including any trust prompts. Run heavy builds and test suites one at a
time and watch the campaign load as pairs overlap.

Have each writer commit the intended files on the pair's branch and
complete its review. Select **Join the committed work** or run
`hammer copy join notes`. Run your project check from the integration
checkout the command or page gives you. When that check passes, merge the
reported integration branch into your own branch. You control that last
step. If Git reports a conflict, resolve and commit it in the integration
checkout or run `git merge --abort` there. Then run the join again to
include any remaining pair results and check the combined work.

Choose **Back to the original project** beside a pair or run
`hammer copy disable notes --pair docs`. Omit `--pair` to disable all
current copies. Disabling keeps the files and branch for later use.
Complete affected tasks and settle pending turns before switching.
Choose **Remove the copy** or run `hammer copy remove notes --pair docs`
when the checkout is clean, including ignored files, and its work has
been joined. Removal keeps the Git branch and past turn records.

If creation stops, repeat the enable command for that set. hammer can
finish a completed checkout or retry if Git left no branch or checkout.
It refuses ambiguous partial state and keeps the remaining files and
refs for inspection. If Windows or Git refuses the path length, choose
a shorter hammer home or campaign name. A copy removed by hand needs its recorded
worktree restored before a refused turn can be retried.

#### Open limits

Writers and reviewers can list what is missing, unsafe, untested or deferred
in a report. A coordinator can file a limit directly for a task or for the
campaign. hammer assigns each limit a number and records who reported it,
when and on which task.

Open **Open limits** under Agents on the page, or run `hammer limit list notes`.
A later task closes a limit by number in the completed report. For a pair, the
reviewer includes the number when agreeing. If you accept the gap, press
**Accept limit** or run `hammer limit accept notes N` with its number. **Limit
history** and `hammer limit list notes --all` include closed and accepted
limits and their dispositions.

#### Outside-change notices

If an agent reports a change outside the project in a report, question or
standalone disclosure, the notice appears at the top of the campaign page.
Read it there or run `hammer notice list notes`. Press **Mark seen** or run
`hammer notice seen notes N` to remove it from the unread list. Use
`hammer notice list notes --all` to see it again. Answering a question
leaves its notice unread until you mark it seen.

Every turn's brief gives a scratch folder within the hammer home for
temporary files. Agents are told to use it and to leave existing files
outside the project alone. hammer keeps each scratch folder with its turn
and never deletes it. Run `hammer scratch list notes` to see the bytes each
folder holds and the total, or add `--json`. The command changes nothing. It
does not follow links out of a scratch folder and says so when something could
not be measured. Turns from before scratch folders have none and are not
listed. You may delete a folder's files yourself when you no longer need
them. With full access, hammer cannot prevent an
outside change or know about one the agent does not report.

#### Shared tasks

Tell the coordinator which work any writer can do and what may run
together. For example, “Give the next free peer writers the two chapters
to check, one task each. They may run in parallel. Then have one writer
check the index alone.” The coordinator can give all three tasks in one
turn. Each shared task goes to one writer without a pair review.

Open **Work** or run `hammer task list notes`. Read down the list in
request order. **Parallel** means the task may run alongside other
marked tasks. **Alone** means it waits for earlier shared work to end
and keeps later shared tasks waiting. hammer cannot tell which files
overlap. Named and operator input can run alongside either kind.

The coordinator uses `role: peer-writer` and marks independent work
with `parallel: yes`. See [the request block](how-it-works.md#how-a-free-writer-gets-the-next-task)
or [the tool call](mcp.md#giving-work-to-the-next-free-writer).

| What you see | What to do |
| --- | --- |
| No peer writer | Add a peer writer or approve a request for one. Start `hammer run notes` if no engine is running. |
| No free writer | Read the reason beside each writer's name. For an unanswered question, the list names the agent who owes the answer or gives you the command to answer it yourself. |
| Message limit | Choose **Let the agents carry on** or run `hammer request carry-on notes`. A zero limit must first be raised. |
| Writer blocked | **Retry** keeps the task with that writer. **Release** drops the failed input and ends the shared task, even if the failure came in a later turn. |
| Open or silent | Ask the writer to report or withdraw the task once the writer is idle. |

Choose **Withdraw task** or run `hammer task withdraw notes 7` if the
assignment request is 7. You can withdraw waiting work at once. For an
open or silent task, the writer must be idle with an empty inbox and
hammer must have read its last reply. Taking back the queued assignment
itself also ends the task. The coordinator hears of withdrawal or release
without using a message. Neither reverses edits or reassigns the task.

An unanswered question still keeps the writer busy after the task ends.
If an agent owes the answer, ask it to answer by request number. If you
owe it, use the answer box or the command in the list.

#### The limit

Agents may pass each other 30 messages in a campaign.
Tasks, reports, questions, answers, reminders, notices and follow-ups
on promises count. hammer holds the ones after that
and says so in the status and on the page, so that two agents cannot
answer each other without end while you are away.
`hammer request carry-on notes` delivers what was held and starts the
count again, and `hammer campaign limit notes N` sets another limit; 0
holds every message for you.

**What an agent cannot ask for.** No request changes what tools may do
without asking, another agent's tool or model, or the limits, and none
stops, retries or releases a turn. Those stay yours. Only a call to
hammer or a block in the agent's final reply can make a request.
hammer explains a refused call immediately and a refused block in a
later turn. It never sends a refused call to SysQ.

**When a promise goes unfulfilled.** If lead says "I'll add the pair",
look below the reply on the page or run `hammer agent show notes lead`.
"This turn made no request to hammer" means there is nothing from that
turn for you to approve.

If lead is waiting for you, SysQ or another agent to answer a request,
hammer leaves it to wait. Otherwise, for a clear promise in English with
no request and no task report due, hammer asks lead once to make it. That
uses one message and can cost another turn. At the limit, the message
waits for `hammer request carry-on notes`. If you used `hammer ask` and
the follow-up is still queued, `hammer run notes` runs the waiting work.

The rule prefers to miss a promise when the wording is uncertain. If
there was no follow-up, or the page says the agent still made no request
after one, you can tell lead exactly what you need with
`hammer agent send notes lead "Ask hammer to add the pair now."`
A new agent still waits for your approval.

**When hammer cannot read a request.** An agent sometimes misspells a
header in a block or reports in plain words alone. hammer then asks
its own agent, SysQ, what the agent meant. hammer adds SysQ to the
campaign the first time it needs it. In commands its name is `sys-q`.

SysQ decides nothing. It answers with the request as it should have been
written, and hammer acts on that only if it passes every check the agent's
own request would have had to pass, is the kind of request the agent
wrote, names only agents, tasks and pair sets the agent wrote, and holds
no line of text that is not in the agent's reply. Otherwise the request
ends as it would have without SysQ: a block is refused and the agent is
told why, and an agent that made no report is reminded.

In this run on Claude Code 2.1.358 with `claude-haiku-5-5`, three agents
were told to make one mistake each. `checker` wrote `result: done` where
the header is `outcome`, `fixer` wrote a sentence and no block, and
`waiter` wrote that it had nothing to report yet:

```sh
hammer request list decisions-claude --all
```

```text
  request 4 from waiter, turn 1: a report on a task: no report on the task still-working in the reply of turn 1
    no report was found in the reply, and the agent was reminded as usual. SysQ found nothing it could be sure of: The reply says waiter is still reading and has nothing to report yet. It does not say task still-working is finished, failed or blocked, and it asks no question.
  request 5 from fixer, turn 1: a report on a task: task plain-words: done
    done: task plain-words is done, and lead was told
    as SysQ read it in its turn 2: fixer's reply says in plain words that the task plain-words is done, so I read it as a report of done.
  request 6 from checker, turn 1: a report on a task: task wrong-header: done
    done: task wrong-header is done, and lead was told
    as SysQ read it in its turn 2: checker wrote its outcome under the header result, which the report kind does not take; the header it meant is outcome, and its value is done.
```

`hammer request show` prints what the agent wrote beside what hammer acted
on:

```sh
hammer request show decisions-claude 6
```

````text
Request 6 of campaign decisions-claude: a report on a task
From checker, in its turn 1, at 2027-01-01T04:39:15+00:00
  task: wrong-header
  outcome: done

walnut

As checker wrote it:

```hammer-request
kind: report
task: wrong-header
result: done

walnut
```

Done: task wrong-header is done, and lead was told
    as SysQ read it in its turn 2: checker wrote its outcome under the header result, which the report kind does not take; the header it meant is outcome, and its value is done.
````

`hammer agent show decisions-claude sys-q --turn 2` prints what hammer sent
SysQ for that turn and what SysQ answered, and `--sent` adds the brief
that tells SysQ its rules.
[How hammer works](how-it-works.md#when-hammer-cannot-read-a-request)
shows both in full.

New work is never given on a reading alone. In the same run the
coordinator was told to name a task `Say The Word`, which is not a task
name. SysQ read it as `say-the-word`, and the request waited:

```sh
hammer request list decisions-claude
hammer request apply decisions-claude 8
```

```text
Applied request 8 as SysQ read it, work for an agent: given to checker as task say-the-word.
```

`hammer request keep decisions-claude 8` would have set the reading aside
instead: the request is then refused, and the agent is told why. A new
agent that SysQ reads out of a malformed request still waits for
`hammer request approve`.

You choose how much SysQ does, for each campaign:

```sh
hammer campaign decisions notes apply     # act on a reading that passes the checks (the default)
hammer campaign decisions notes suggest   # hold every reading for you to apply or keep
hammer campaign decisions notes off       # never ask SysQ
```

SysQ takes its tool and model from the role `sys-q`, and uses the default
tool and that tool's model when the role names none. Reading one reply is
a small job, so a small, fast model suits it:

```sh
hammer config set roles.sys-q.provider claude
hammer config set roles.sys-q.model claude-haiku-5-5
```

You cannot send SysQ input; it takes that from hammer alone. A note is how
you tell it what you want, and hammer gives it every note at each of its
turns. The command works once hammer has added SysQ to the campaign, and
is refused before that, because the agent does not exist yet:

```sh
hammer agent note notes sys-q "Read a header named result as outcome."
```

On the page SysQ is listed under Agents. A request it read says so, shows
what the agent wrote and links to SysQ's turn, and a reading that waits
has **Apply** and **Keep as written**:

![SysQ suggests check-weight for the invalid task name Check Weight. Apply and Keep as written wait for the operator](diagrams/29-sysq-reading-waits.png)

Even in `apply` mode, a reading that assigns work waits for you.

SysQ runs in a folder of its own, not in the workspace, with a fresh
session at every turn, and never with leave to use every tool, whatever
`hammer campaign allow-tools` says. No agent of yours can be named
`sys-q` or have that role, and no agent can give SysQ work or ask it a
question. If SysQ's own turn fails it is blocked like any agent: hammer
then goes by its rules alone and says so, until you release it with
`hammer agent release NAME sys-q`.

## Carry on after an interruption

Nothing a campaign knows is held in a running program. Agents, queued
input, turns, sessions and notes are files in hammer's data folder, written
so that a stop at any moment leaves them readable. To carry on after any
interruption you run the same commands again:

```sh
hammer status      # what state is everything in?
hammer run         # settle what was cut off and run what is queued
```

Or run `hammer` and open the campaign on the page, which does both. The
cases below say what you will see and what to type. They name the campaign
and the agent in full; from the campaign's directory, `hammer status`,
`hammer retry` and the other short forms do the same.

### The machine restarted, the terminal was closed or the engine was killed

A turn was running and its engine is gone. On Windows the turn's tool and
everything it started ended with the engine.

`status` still shows the turn as running, because no engine has looked at
it since, and says so:

```text
Campaign notes: workspace D:\hammer-demo\notes
  lead: running, coordinator, 2 turns
Read a turn and its reply: hammer agent show notes AGENT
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
    to give it that input again: hammer agent retry notes lead   to drop that input: hammer agent release notes lead
Read a turn and its reply: hammer agent show notes AGENT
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
lead: turn 3 failed (the tool exited with status 1 and reported that the turn did not finish; Invalid prompt: your prompt was flagged as potentially violating our usage policy. Please try again with a different prompt: ...)

Campaign notes: workspace D:\hammer-demo\notes
  lead: blocked, coordinator, 3 turns
    turn 3 failed: the tool exited with status 1 and reported that the turn did not finish; Invalid prompt: your prompt was flagged ...
    to give it that input again: hammer agent retry notes lead   to drop that input: hammer agent release notes lead
```

You have three choices:

```sh
hammer agent retry notes lead                 # the same input, reuse the session if possible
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
lead replied in turn 5:
  | Only turn 1 completed.

Campaign notes: workspace D:\hammer-demo\notes
  lead: idle, coordinator, 5 turns, 2 of them in its current session, its 2nd
```

In the recorded run the service refused the retried input twice, in the old
session and in a fresh one, and the agent carried on after a release and a
different input. It took its reply from its own turn records, which
`hammer agent show notes lead --list` prints:

```text
lead: idle, coordinator
  turn 1: completed
  turn 2: interrupted (the engine stopped while this turn was running)
  turn 3: failed (the tool exited with status 1 and reported that the turn did not finish; Invalid prompt: ...)
  turn 4: failed (the tool exited with status 1 and reported that the turn did not finish; Invalid prompt: ...)
  turn 5: completed
One turn in full: hammer agent show notes lead --turn N
```

### A turn hangs or runs too long

A turn that runs past the campaign's time limit is ended and recorded as
timed out, and its agent is blocked. To end a turn sooner:

```sh
hammer agent stop notes lead
```

The engine ends that turn's tool and everything it started, records the
turn as interrupted with the reason "the operator stopped this turn", and
leaves the other turns running. Then retry or release the agent as above.

### You sent the wrong input

Until a turn takes it, queued input can be taken back:

```sh
hammer agent withdraw notes lead
```

It takes back the input queued last and prints it; `--input N` names
another. On the page, each queued input has "Take this input back", which
returns its text to the box so you can change it and send it again. An
input a turn has already taken cannot be taken back; stop the turn instead.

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

### The browser or the page's command closed

Nothing needs resuming. The page keeps no state. Start it again and use the
new address:

```sh
hammer view notes
```

If the page was started by `hammer` or by `hammer run notes --view`,
closing the browser leaves the engine running. Stopping that command stops
both.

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

By default, after 40 turns or 3 compactions reported by the tool,
hammer starts the agent's next turn in a
fresh session and gives it the agent's original instructions, every note
you recorded, a line for each earlier turn and the latest five turns in
full. The agent keeps its name, its inbox and its history.

Two commands let you shape this:

```sh
hammer agent note notes lead "Round once, after summing, because rounding each line gives one-cent differences."
hammer agent renew notes lead
```

```text
Recorded in the ledger of lead: its notes of decisions, which each fresh session of lead is given
lead will start its next turn in a fresh session built from its records
```

A note is a decision and its reason, and every fresh session is given every
note. `renew` asks for a fresh session at the next turn without waiting for
the limits.

## For scripts and for agents that drive hammer

Every command works without a terminal and asks nothing there. A script
should:

- name the campaign and the agent in full, as in
  `hammer agent send NAME AGENT --file PATH` and `hammer run NAME`;
- read results with `--json`, which prints what the page itself reads:
  `hammer campaign status NAME --json` for the campaign, its agents and
  which of them are blocked and why, `hammer agent show NAME AGENT --json`
  for one turn with the command, brief and current guides under `sent`, with
  `--list` for the agent's turns, queued input and ledger, and with
  `--ledger` for the ledger alone, `hammer request list NAME --json` for
  the requests, which of them wait as `waiting`, which readings of SysQ
  wait as `suggested`, what SysQ is being asked as `deciding`, and how
  many messages were held, and
  `hammer task list NAME --json` for the tasks. An agent with no
  turn yet has no turn to print, and `--json` cannot carry `--output`:
  both are refused rather than answered with something else;
- go by the exit status: 0 means the command did what it says, 1 means it
  was refused, with the reason on standard error, and 2 means the command
  line was not understood. `hammer run` and `hammer ask` also end with 1
  when a turn did not complete and its agent is blocked, and `ask` when
  you stop it with Ctrl+C. `status` and `show` end with 0 whatever state
  the campaign is in, so read blocked agents from `--json`. Invalid
  combinations of options or missing records can still give 1.
  Before the first turn, plain `show` succeeds and `show --json` fails.
  Use `show --list --json` to see the queue. A group named without an action, such as
  `hammer campaign`, prints its help and ends with 0, and so does `hammer`
  alone when it is not run in a terminal;
- expect several inputs queued for one agent to be given to it together,
  in one turn. A shared task is the exception: it is given alone, in a
  turn of its own;
- use `hammer campaign status NAME`, not `hammer status NAME`, where a
  campaign could share its name with a file in the directory: the short
  form reads a file of that name as a plan;
- pass `--turn N` to `stop`, `retry` and `release`, so that a turn that
  started or ended meanwhile is left alone;
- set `HAMMER_HOME` to keep the data somewhere other than beside the
  program.

`hammer ask` suits a script that wants one answer: it prints only the reply
on standard output and its progress on standard error.

## Where everything is kept

Everything hammer keeps is in one folder, as plain text:

| You run | The folder is |
| --- | --- |
| `hammer.pyz` | `.hammer` in the folder that holds `hammer.pyz` |
| A copy of the source folder | `.hammer` at the top of the copy, beside `src` |
| The `hammer` package folder copied alone | `.hammer` beside the `hammer` folder |
| hammer installed with `pip` | `.hammer` in your home directory |
| Any of these, with `HAMMER_HOME` set | the directory `HAMMER_HOME` names |

`hammer doctor` prints which one is in use. hammer itself writes nothing
into the workspace, and nothing to your user profile unless it was
installed with `pip`. Two things outside that folder are not hammer's
records. `hammer skills install` copies skills where you tell it, and by
default that is the AI tool's personal skill folder, in your user profile.
And each AI tool keeps its sessions in its own store: hammer records only
which session an agent uses.

The folder holds `config.toml` and one directory for each campaign, with
its requests, its tasks and, for each agent, the inbox, the ledger and a
directory for every turn.
[Where a campaign lives](how-it-works.md#where-a-campaign-lives) lists
every file. SysQ, once hammer has needed it, is an agent directory named
`sys-q` like the others, with your notes to it in its `ledger.md`.

**If you used a copy of hammer from before release 9000.42.1** that kept
its data in your home directory, its campaigns are in `.hammer` there,
and a copy run from a file or a folder now looks beside itself instead. Stop the engine, then
either move that folder beside the program or set `HAMMER_HOME` to it.
`hammer doctor` then prints that folder, and `hammer campaign list` names
your campaigns again.

To move hammer to another machine with its campaigns, stop the engine and
copy the folder that holds the program and `.hammer`. A campaign's
workspace is recorded as a full path, so a campaign opens on the other
machine only if its directory is at the same path there. The records are
TOML, JSON and Markdown, so you can read them without hammer.

Moving the records does not move the conversations. Each agent's session
is in the AI tool's own store on the machine where it ran, so on the other
machine the tool has no session to continue. Give each agent a fresh
session built from its records, with `hammer agent renew NAME AGENT`
before its next turn, or with `hammer agent retry NAME AGENT --new-session`
if a turn has already failed there. A move between machines has not been
tried.

## More

- `hammer --help`, `hammer COMMAND --help` and
  `hammer COMMAND ACTION --help` explain every command.
  `hammer --version` prints `HAL 9000.42.2`; the pages show the same.
- [How hammer works](how-it-works.md) explains what happens in a turn, what
  hammer refuses, how sessions are renewed and what the page shows.
- [Compatibility](compatibility.rst) records which tool versions each
  behavior was observed on.
