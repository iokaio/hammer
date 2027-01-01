# Hammer Agent Layer (HAL 9000.42.x)

`hammer` is a Python program for running coordinated AI work on a machine where
you can install nothing else. It needs Python 3.12 or later and an AI
command-line tool that is already there, such as GitHub Copilot CLI. It uses
only the Python standard library and depends on no other orchestration
product: it does not use, call or require Orca or Node.js.

**New campaigns start with full access.** Agents can run commands and
change or delete files anywhere your account can, including outside the
project, without asking. Codex runs without its sandbox. To keep each
tool's permission rules, choose **Restricted** before starting the campaign
or use `hammer campaign new NAME --restricted` before your first `hammer ask`.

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

## Start here

hammer is one file, `hammer.pyz`, and it does not go into your project.

**1. Build the file.** In this repository, with Python 3.12 or later:

```sh
python tools/build_pyz.py          # writes dist/hammer.pyz
```

**2. Give it a folder of its own, outside your code.** Copy
`dist/hammer.pyz` there. hammer keeps its settings and records in a
`.hammer` folder beside the file, so this folder is where hammer lives. The
examples below use `C:\tools\hammer`, with a project in
`D:\work\orders-service`:

```text
C:\tools\hammer\             hammer lives here
    hammer.pyz
    .hammer\                 made on first use: settings, campaigns, every turn

D:\work\orders-service\      your project: nothing of hammer's is put here
```

**3. Run it, naming the file by its path.** `python` must be told where
`hammer.pyz` is, and that depends on where your terminal is open:

```powershell
# Terminal open in the project, the usual case:
D:\work\orders-service> python C:\tools\hammer\hammer.pyz

# Terminal open in hammer's own folder: the file name alone is enough
C:\tools\hammer> python hammer.pyz

# Terminal open anywhere else: the same full path works
C:\Users\you> python C:\tools\hammer\hammer.pyz
```

On a Mac the steps are the same; [On a Mac](#on-a-mac-experimental) below
has the commands.

It opens a page in your browser and asks nothing in the terminal. On that
page you choose the directory the agents work in, so the page works
wherever the terminal was open: the terminal's directory is only the one
offered first. The first time you add an agent, the page asks which
installed AI tool to use and which model to ask it for, and offers the
models that tool lists. The page's **Tutorial** walks through a first
project.

To save typing the path, define a short command once. In PowerShell, add
this line to your profile (`notepad $PROFILE`):

```powershell
function hammer { python C:\tools\hammer\hammer.pyz @args }
```

After that, `hammer` alone does the same from any directory, and the rest
of this documentation writes commands that way.

**To stay in the terminal instead,** open it in the project, because the
short commands act on the campaign of the directory you are in:

```powershell
D:\work\orders-service> python C:\tools\hammer\hammer.pyz ask "Summarise what this repository does"
```

That runs one turn and prints the reply.

To move hammer and all its campaigns to another machine, copy
`C:\tools\hammer` whole. To remove it, delete that folder: nothing is left
behind, in your projects or your user profile.

### On a Mac (experimental)

**hammer has never been run on a Mac.** It is written to work there, in
Python's standard library only, but every check so far was made on Windows.
Treat it as experimental on macOS until someone has run it, and please
[report](CONTRIBUTING.md) what you find. Before relying on it, run the test
suite on the Mac, from this repository:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```

The steps are those above, with `python3` and the Mac's paths. hammer needs
Python 3.12 or later, and the `python3` that comes with Apple's developer
tools is older, so check first:

```sh
python3 --version                         # must say 3.12 or later
python3 tools/build_pyz.py                # writes dist/hammer.pyz
mkdir -p ~/tools/hammer                   # hammer's own folder, outside your code
cp dist/hammer.pyz ~/tools/hammer/
```

Then run it by its path, from wherever the terminal is open:

```sh
cd ~/work/orders-service                  # the project, the usual case
python3 ~/tools/hammer/hammer.pyz

cd ~/tools/hammer                         # hammer's own folder: the name alone is enough
python3 hammer.pyz
```

To save typing the path, add this line to `~/.zshrc` and open a new
terminal. After that, `hammer` alone works from any directory:

```sh
alias hammer='python3 ~/tools/hammer/hammer.pyz'
```

hammer's records are in `~/tools/hammer/.hammer`. Finder hides a folder
whose name starts with a dot: press Command-Shift-period to show it, or use
`ls -a ~/tools/hammer`. Ctrl+C stops hammer on a Mac as it does on Windows.

What is unverified on a Mac is everything that depends on the system:
finding the AI tools, ending a turn's tool and everything it started,
the locks that keep two commands from writing at once, and the list of
folders on the page. `python3 tools/live_check.py --model TOOL=MODEL` runs
two small real turns on a tool you name and says whether they worked.

## What works today

hammer runs agents turn by turn and passes work between them. hammer can:

- check a machine and say whether it can run agent turns (`hammer doctor`);
- probe each installed AI tool for its version and the options it documents;
- build the command for a headless turn, new or resumed, and read what the
  turn printed, for GitHub Copilot CLI, Claude Code, Codex, Antigravity and
  Grok;
- run a campaign's agents through recorded turns: each agent's queued input
  becomes one turn of its AI tool, later turns continue the same session, and
  a turn that fails, runs too long or is interrupted leaves the agent blocked
  with the reason until you retry or release it;
- let agents work together through calls to hammer or requests in a
  reply. hammer gives a coordinator's tasks to other agents, returns
  their reports, passes questions and answers, and passes a task between
  the writer and the reviewer of a pair for up to three rounds;
- keep the decisions yours: a new agent and a question put to you wait
  until you approve, decline or answer, and after 30 messages between
  agents the next ones wait until you let the agents carry on;
- recover a request it cannot read. When a request block has the wrong
  form, or a turn that owed a report gives none, hammer asks its own agent,
  SysQ, what the agent meant, and takes the answer only if it passes the
  same checks as the agent's own request;
- give an agent a fresh session, built from the records of its turns and the
  decisions you noted, after 40 turns or 3 compactions or when you ask;
- take the tool and model of each role (coordinator, coordinator reviewer,
  troubleshooter, and sets of peer writer and peer reviewer) from a text
  file you edit, or change from the command line or the browser;
- open in your browser, where you choose a campaign or start one in any
  directory, add agents, read every turn, follow the running one, steer an
  agent, stop its turn and set each role's model;
- teach itself: the page carries a tutorial that walks through a first
  project, and an explanation of every word it uses;
- do the same from a terminal or a script: every action of the page is a
  command, the everyday ones need no names (`hammer ask`, `hammer show`,
  `hammer status`), and `--json` prints what the page reads;
- keep everything it knows as plain text in one folder beside the program;
- install, verify and remove the skills it carries;
- display a plan status file.

Everything hammer does was observed on Windows 11. On a Mac it is
experimental: written to work there and never run there.

On each of the five tools a new turn and a resumed turn have run through
`hammer ask`: Copilot CLI 1.0.125, Claude Code 2.1.358, Codex 0.180.0,
Antigravity 1.6.7 and Grok 1.0.122. The five have also run in one campaign,
each agent on a different tool under one engine, and each tool's reply has
been handed to the next tool as its input. Those turns were short. Long
work through hammer has been done by Codex, which reviewed this
repository several times, and by Antigravity, which reviewed it once in a
turn of nearly ten minutes; both only read.
[Compatibility](docs/compatibility.rst) lists what is verified on which
versions, and `python tools/live_check.py --model TOOL=MODEL` repeats the
checks on the tools you have.

On Codex 0.180.0 a turn whose engine was killed was recorded as interrupted
by the next engine and retried in the same session. `hammer` with no
command, run from the single file, has opened its page and started a
campaign's engine there. A fresh session has started on Codex and read the
records it was given, but its first turn was refused by the service; a
fresh session's first turn has completed only on the stand-in tool of the
test suite. The page has been driven in Chrome against the stand-in tool,
and has followed one real Codex turn as it ran. It has not been tried with
a screen reader.

On each of the five tools, at those versions, agents have also asked hammer
for everything it lets them, told only in plain words what to ask for: a
new agent, a task and its report as done and as failed, a task for a pair
on which the reviewer asked for a change and then agreed, a question for
the operator and one for another agent with their answers, and a note. The
same ran in one campaign with each agent on a different tool.
[How hammer works](docs/how-it-works.md#what-each-tool-was-seen-to-do) has
the table. The agents passed words, not work: none of those turns changed
a file.

SysQ has run on each of the five tools as well, at those versions. Agents
were told to make a mistake: a report with a wrongly named header, a
report in plain words with no block, a turn that reports nothing, and a
task given under a name that is not a task name. On every tool SysQ read
the first two and hammer carried them out, found nothing in the third so
that the agent was reminded as usual, and read the fourth, which waited
until it was applied. The same ran in one campaign with SysQ on another
tool than the agents it read. Two things remain unverified on a real tool.
One is SysQ reading a mistake an agent made without being told to.
The other is an answer of SysQ that hammer's checks set aside. The suite
drives those checks with scripted agents.

Not yet built: a worktree for each pair, so all agents of a campaign work
in the one directory; the independent positions a pair takes before its
members see each other's; the adapted peer skills; the console; and the
troubleshooting agent for a turn that fails. SysQ reads requests and does
nothing else. No pair of two models has yet done real work that changes
files through hammer.

## Put it on a locked-down machine

Download `hammer.pyz` from the
[releases page](https://github.com/iokaio/hammer/releases), or build it on a
machine where you develop, then copy it:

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

[Start here](#start-here) is the short way. This is the same, one explicit
command at a time. Say once which tool and model each role uses:

```sh
hammer config set defaults.provider copilot
hammer config set models.copilot the-model-name
```

The first of these writes `config.toml`, with every setting explained in
comments. `hammer models copilot` lists names to choose from: the tool's
own list where it prints one. They are suggestions, and you can name any
other model by its full name. With one tool installed, the roles differ
only in the model each one sets:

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
`hammer config set roles.coordinator.model NAME` or under "Roles and
models" on the page, and both keep the file's comments. A change applies from each agent's next
turn.

Then create a campaign for a directory, add an agent, give it input and run:

```sh
hammer campaign new demo --workspace path/to/project
hammer agent add demo lead --role coordinator
hammer agent send demo lead --file brief.md
hammer run demo --view
hammer agent show demo lead
hammer campaign status demo
```

`--view` keeps the engine running and opens a page in your browser that shows
every agent and turn and has a button for each intervention.
`hammer view demo` opens the same page from another terminal. Only your
machine can reach the page, and only with the address hammer prints.
`hammer agent show` prints a turn's input, calls to hammer, outcome and
reply. Add `--sent` to read everything hammer gave the tool for that turn.

Everything a campaign knows is kept in hammer's data folder: `.hammer`
beside `hammer.pyz` or at the top of a copy of the source folder,
`~/.hammer` when hammer was installed with `pip`, or the directory
`HAMMER_HOME` names. `hammer doctor` prints which. It is all plain text:
TOML for the configuration, JSON for state and results, Markdown for input
and notes. Nothing is written into the project. A blocked agent waits for
`hammer agent retry` or `hammer agent release`.

After a restart or a stopped engine, run `hammer campaign status demo` and
then `hammer run demo` again: queued input is still queued, a turn that was
cut off is recorded as interrupted, and `hammer agent retry` gives its agent
the same input again in the same session.
[How to use hammer](docs/how-to-use.md#carry-on-after-an-interruption)
covers each kind of interruption.

An agent's session is replaced by a fresh one after 40 turns or 3
compactions, so its context does not degrade. The fresh session is given the
agent's original instructions, every note you recorded with
`hammer agent note`, a line for each earlier turn and the latest five turns
in full. `hammer agent renew` asks for one at the next turn.

## Let agents work together

Tell a coordinator what you want in ordinary words. With **Agent tools**,
it can look up the other agents and available models, make a request and
correct a mistake in the same turn. hammer acts only after the turn
completes. You still decide whether to add an agent.

Agent tools are on by default for all five AI tools, including with
restricted access. Choose **Agent tools** at the top of the page or run
`hammer campaign agent-tools demo off` or `on` for future turns.
[Agent tools and MCP](docs/mcp.md) explains which turns get them and how
to read each call. If the tools are off or unavailable, the agent asks in
its final reply with a block like this one.

````text
```hammer-request
kind: assign
task: read-readme
to: checker

Read README.md and report in one sentence what the program does.
```
````

The same instructions work either way.

```sh
hammer agent add demo checker --role coordinator-reviewer
hammer agent send demo lead "Ask for an agent named helper with the role troubleshooter, and give checker a task named read-readme: report in one sentence what README.md says."
hammer run demo
hammer request list demo          # what waits for you
hammer request approve demo N     # use the number of the request to add helper
hammer task list demo             # the tasks and their states
```

There are six kinds of request. A coordinator may ask for a new agent
(`add-agent`) and give work to an agent or a pair (`assign`). Any agent may
report on a task (`report`), ask an agent or you a question (`ask`), answer
one (`answer`) and record a decision in its own ledger (`note`). hammer
queues work for the agent it names, checks that every task is
reported, and tells an agent what it refused and why.

For a list of tasks any peer writer can do, ask the coordinator to use
`role: peer-writer` in place of `to` or `pair`. hammer gives each task a
turn of its own, in order, as writers become free. Only tasks marked
`parallel: yes` can run beside other marked tasks. Work given by name can
still overlap them. All agents use the same directory, so check which
files each may touch. [Managing shared tasks](docs/how-to-use.md#shared-tasks)
explains what to do when the list stops moving.

A new agent and a question for you wait until you decide, on the page or
with `hammer request approve`, `decline` or `answer`. No request can change
what tools may do without asking, a model or a limit. After 30 messages
between agents hammer holds the next ones until
`hammer request carry-on`; `hammer campaign limit NAME N` sets another
number.

If an agent says "I'll add the pair" but asks hammer for nothing, the page
and `hammer agent show` say "This turn made no request to hammer."
If the agent owes no report and has no request pending, hammer follows
up once on a clear promise in English. That costs one message and can
take one more turn. The rule errs on the side of missing a promise.
The status still tells you when nothing was asked.
[How hammer works](docs/how-it-works.md#when-an-agent-promises-a-request)
explains when hammer follows up.

Existing campaigns keep their saved access. A campaign with no recorded
setting opens restricted. Choose access when you open the campaign or use
the access button at the top of the page. In a terminal, use
`hammer campaign allow-tools NAME off` for restricted access or
`hammer campaign allow-tools NAME on` for full access. Changes apply to
each agent's next turn. SysQ always stays restricted.

A restricted turn cannot ask you for permission. Grok 1.0.122 cancelled
a turn when even a directory listing needed approval. In restricted
campaigns hammer tells Grok to use file tools and report any shell command
it needs.

### When hammer cannot read a request

hammer explains a refused call to the agent at once. If a block has a
misspelled header or a turn owes a report and gives only "the task is done"
in plain words, hammer asks its own agent, SysQ, what the agent meant. SysQ is
an agent like the others: hammer adds it to the campaign the first time it
is needed, and the page and `hammer agent show NAME sys-q` show everything
hammer sent it and everything it answered.

SysQ decides nothing. It answers with the request as it should have been
written, and hammer takes that only if all of these hold:

- it passes every check the agent's own request would have had to pass;
- it is the kind of request the agent wrote, where the agent wrote a kind;
- every agent, task and pair set it names is one the agent wrote in its
  reply;
- every line of its text is in the agent's reply.

Anything else ends as it would have without SysQ: the block is refused and
the agent is told why, or the agent is reminded that its task owes a
report. New work is never given on a reading alone, and a new agent still
waits for your approval.

```sh
hammer campaign decisions demo suggest   # every reading waits for you
hammer request list demo                 # the readings that wait
hammer request apply demo 7              # act on request 7 as SysQ read it
hammer request keep demo 7               # or end it as it was written
hammer campaign decisions demo off       # never ask SysQ
hammer config set roles.sys-q.model MODEL          # the model SysQ asks for
hammer agent note demo sys-q "Read result as outcome."   # how you want requests read
```

A new campaign uses `apply`: a reading that passes the checks is acted on
at once, except one that gives an agent new work, which waits for
`hammer request apply`. In commands and in `config.toml` the agent's name is `sys-q`, and
no agent of yours can have that name or that role. SysQ runs in a folder
of its own with a fresh session at every turn, and never with leave to use
every tool, whatever `allow-tools` says. You cannot send it input; a note
tells it how you want unclear requests read.

[How to use hammer](docs/how-to-use.md#7-let-agents-work-together) has a
real transcript, and
[How hammer works](docs/how-it-works.md#how-agents-work-together) follows
one task through every file hammer writes, and under
[When hammer cannot read a request](docs/how-it-works.md#when-hammer-cannot-read-a-request)
shows what hammer sends SysQ and what SysQ answers.

## Commands

`hammer --help` lists the commands, the short way and the order of a first
run, the words hammer uses, and what a script needs to know.
`hammer COMMAND --help` and `hammer COMMAND ACTION --help` explain each one.

The everyday commands take the campaign from the directory you are in and
the agent when the campaign has one; `--campaign NAME` and the agent's name
say otherwise:

```sh
hammer                                         # open hammer in your browser; the same as hammer start
hammer ask TEXT [--to AGENT]                   # give input, run the turn, print the reply; or --file PATH
hammer send TEXT [--to AGENT]                  # queue input without running it
hammer show [AGENT] [--turn N] [--sent] [--output] [--list] [--ledger] [--json]
hammer status [NAME] [--json]                  # a campaign's agents and whether an engine runs
hammer withdraw [AGENT] [--input N]            # take queued input back
hammer stop [AGENT] [--turn N]
hammer retry [AGENT] [--new-session] [--turn N]
hammer release [AGENT] [--turn N]
hammer renew [AGENT]
hammer note TEXT [--to AGENT]
hammer run [NAME] [--watch] [--view]
hammer view [NAME]
```

The explicit commands name everything and are the ones for a script:

```sh
hammer doctor                                  # where the data is; Python, AI tools and skills
hammer providers [--probe]                     # list AI tools; --probe runs each one
hammer models [TOOL] [--json]                  # model names to choose from, as each tool lists them
hammer skills list                             # skills carried in this copy
hammer skills install [NAME ...] --provider copilot [--scope project]
hammer skills verify --provider copilot
hammer skills uninstall [NAME ...] --provider copilot
hammer config init                             # write a config.toml to fill in; config set does this too
hammer config show [CAMPAIGN]                  # the tool and model each role uses
hammer config set KEY VALUE [--campaign NAME]  # for example roles.coordinator.model
hammer config unset KEY [--campaign NAME]
hammer campaign new NAME --workspace DIR [--time-limit MINUTES] [--concurrency N] [--restricted | --allow-all-tools]
                                               #   [--renew-turns N] [--renew-compactions N] [--message-limit N]
                                               #   [--decisions off|suggest|apply] [--agent-tools on|off]
hammer campaign list
hammer campaign status NAME [--json]           # each agent's status, turns and block reason; whether an engine runs
hammer campaign show NAME [--json]             # same as campaign status, including the agent tools setting
hammer campaign agent-tools NAME on|off        # offer hammer's tools or use request blocks only from the next turn
hammer campaign limit NAME N                   # how many messages agents may pass each other before hammer holds them
hammer campaign allow-tools NAME on|off        # let the campaign's tools act without asking, or stop
hammer campaign decisions NAME off|suggest|apply   # what hammer does with a request it cannot read by its rules
hammer agent add CAMPAIGN NAME --role ROLE [--set NAME]   # or --profile PROFILE
hammer agent send CAMPAIGN NAME TEXT           # or --file PATH
hammer agent show CAMPAIGN NAME [--turn N] [--sent] [--output] [--list] [--ledger] [--json]
hammer agent withdraw CAMPAIGN NAME [--input N]   # take queued input back
hammer agent retry CAMPAIGN NAME [--new-session] [--turn N]
hammer agent release CAMPAIGN NAME [--turn N]
hammer agent stop CAMPAIGN NAME [--turn N]     # end the agent's running turn, or only turn N
hammer agent renew CAMPAIGN NAME               # a fresh session at the next turn
hammer agent note CAMPAIGN NAME TEXT           # a decision and its reason; or --file PATH
hammer request list CAMPAIGN [--all] [--json]  # what agents asked for; what waits for you
hammer request show CAMPAIGN N [--json]        # one request in full
hammer request approve CAMPAIGN N [--tool TOOL] [--model MODEL]   # add the agent a request asks for
hammer request decline CAMPAIGN N [TEXT]       # turn a request down, with a reason; or --file PATH
hammer request answer CAMPAIGN N TEXT          # answer an agent's question; or --file PATH
hammer request apply CAMPAIGN N                # act on a request as SysQ read it
hammer request keep CAMPAIGN N                 # set SysQ's reading aside; the request ends as written
hammer request carry-on CAMPAIGN               # deliver the messages held at the limit
hammer task list CAMPAIGN [--json]             # the tasks agents gave each other
hammer task withdraw CAMPAIGN N                # shared work still waiting or with an idle writer, by request number
hammer run CAMPAIGN [--watch] [--view]         # run turns; --watch waits for more input
hammer view CAMPAIGN [--port N] [--no-browser] # the campaign in your browser
hammer status examples/plan.json               # show a plan status file
hammer --version                               # prints HAL 9000.42.1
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

hammer is licensed under the [Apache License 2.0](LICENSE). Of the skills it
carries under `src/hammer/bundle/skills`, `hammer-coordinator` and
`hammer-pair` are written for hammer and are under the same license. The
other three are copied unchanged from the peer skills project under the MIT
License, whose text is in
[`src/hammer/bundle/LICENSE-peer-skills-and-workflows`](src/hammer/bundle/LICENSE-peer-skills-and-workflows);
`src/hammer/bundle/provenance.json` records where each skill came from.
