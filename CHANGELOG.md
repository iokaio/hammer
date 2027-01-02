# Changelog

What changed in hammer, newest first. The version stays `9000.42.N` for
good: each release adds one to the last number.

## 9000.42.2, 2027-01-01

What the first pair run on a real project showed was missing.

- On Windows, the page and `hammer status` show the load of running turns
  by agent and for the campaign. The page and `hammer agent show` show the
  peak recorded with a finished turn.
- Reports can carry numbered open limits. A coordinator can record a limit
  directly. Limits stay open until a later task closes them or the operator
  accepts them. The page and `hammer limit list` keep their history available.
- Reviewers check the task itself and raise flaws with whoever gave it.
  Coordinator assignments name the failure cases that matter.
- Turns have a scratch folder. Agents can disclose changes outside the
  project in reports, questions or standalone notices that stay visible
  until the operator marks them seen. `hammer scratch list` shows what the
  scratch folders keep; hammer never deletes them.
- Operators can give each pair a Git worktree under the hammer home,
  run pairs side by side and join their commits in a separate checkout
  for testing. The page and `hammer copy` manage copies, and status and
  briefs show which directory each agent works in.
- `hammer doctor` and `hammer providers --probe` now show the tool's version even when a warning comes first.
- GitHub Actions builds and tests `hammer.pyz` and publishes each release.
  [hammer.ioka.io](https://hammer.ioka.io) says what hammer is and how to
  download and run it.

## 9000.42.1, 2027-01-01

The first release.

### Starting out

- In a terminal, `hammer` with no command opens a page in the browser. There you open a
  campaign or start one in any directory, chosen by folder or typed, and
  the same command then runs that campaign's turns. It asks nothing in the
  terminal: the first time an agent is added, the page asks which installed
  tool and which model to use.
- Wherever a model is chosen, hammer offers names to choose from: in the
  form that adds an agent, in every model field of "Roles and models", in
  the question `hammer ask` puts in a terminal, and from `hammer models`.
  The names are the tool's own list where it prints one (Codex, Copilot,
  Antigravity and Grok) and a short list of hammer's otherwise (Claude
  Code), which says so. Any other model can be named by its full name.
- The page carries a tutorial, which walks through a first project and how
  to work well with several agents, and "How this works", which explains
  the page and its words. While no agent has had a turn, the page lists
  what to do first and marks what is done.
- The page adds agents, takes queued input back with its text returned,
  says at the top when no engine is running and gives the command, and
  explains what Retry and Release do beside a blocked agent.
- By default hammer keeps settings and records in `.hammer` beside the
  program. AI tools store sessions separately. `HAMMER_HOME` names another
  place, and a hammer installed with `pip` still uses `~/.hammer`. **An
  earlier copy kept its data in `~/.hammer`:** move that folder beside the
  program, or set `HAMMER_HOME` to it.
- `hammer --version` prints `HAL 9000.42.1`, and so do the pages.
- On a Mac hammer is experimental: written to work there, never run there.
  The guide has the commands.

### Agents working together

- [Agent tools](docs/mcp.md) let agents look up models and campaign work,
  make requests and correct mistakes during a turn. hammer acts only
  after the turn completes. If the tools are off or unavailable, the
  agent uses a `hammer-request` block in the final reply.
- Agent tools are on by default for all five AI tools with either access
  setting. Choose **Agent tools** on the page or use `hammer campaign new
  NAME --agent-tools on|off` or `hammer campaign agent-tools NAME on|off`.
  The setting applies from the next turn. Open a turn on the page or use
  `hammer agent show` to see the calls, answers and resulting requests.
  `hammer doctor` reports support for new and resumed turns.
- A coordinator may ask for a new agent and give work to an agent or to a
  pair as a named task. Campaign agents can report on their tasks, ask and answer
  questions and record decisions in their own ledgers. hammer delivers
  messages to the named agents and explains refusals.
- A coordinator can give a list of tasks to the next free peer writers
  with `role: peer-writer` in `assign_task` or an `assign` block. Each
  handoff counts as one message and gets a separate turn. Only shared
  tasks marked `parallel: yes` may run together. **Work** and
  `hammer task list` show why tasks wait and who owes each answer.
  Use `hammer task withdraw NAME N` for waiting work. For an open or
  silent shared task, the writer must be idle with an empty inbox and
  hammer must have read its last reply.
- An engine that cannot start a turn because another hammer process holds
  a campaign's or an agent's records says so and tries again. Running
  turns go on.
- The coordinator's guide to request blocks lists tools and models so it
  can request a pair without running a lookup that needs approval and can
  end the turn. You still approve each agent and can change either choice.
- With restricted access every Grok brief warns against shell commands.
  Grok 1.0.122 cancelled a turn when a command needed approval. The brief
  tells the agent to use file tools and report any command it still needs.
- A new agent and a question put to you wait for you. `hammer request
  list`, `show`, `approve`, `decline` and `answer` read and decide them,
  and the page shows each as a card under the turn's reply and in
  the strip at the top. `approve` takes another tool or model than the
  request names.
- A completed turn without a report or question can trigger a reminder.
  A question resets it. After a second omission hammer marks the task
  silent. It tells the assigning agent about silence and failed turns.
  `hammer task list` and "Work" on the page show every task.
- A peer writer and a peer reviewer of one pair set are a pair. hammer
  passes the writer's report to the reviewer and the reviewer's changes
  back, for up to three rounds, and then gives both positions to whoever
  gave the task.
- By default, after 30 messages between agents, hammer holds the next ones until
  `hammer request carry-on` or the button on the page. `hammer campaign
  new NAME --message-limit N` and `hammer campaign limit NAME N` set the number.
- **New campaigns start with full access.** Agents can run commands and
  change files as you outside the project without confirmation. Codex runs
  without its sandbox. Choose Restricted or use `hammer campaign new NAME
  --restricted` to keep each tool's rules. Existing campaigns keep their
  setting. You can change it when opening a campaign, from the page header
  or with `hammer campaign allow-tools NAME on|off`. Changes apply from
  each agent's next turn. SysQ stays restricted.
- hammer carries two skills written for it, `hammer-coordinator` and
  `hammer-pair`, and gives an agent the one for its role with each turn, as
  a file its brief points to. A coordinator's brief lists the campaign's
  agents, its tasks and the requests that wait.

### When an agent promises a request

- The engine, page and `hammer agent show` say when a completed reply
  made no request. Turn JSON includes `request_status`.
- When a clear promise in English comes with no request, hammer asks the
  agent once to make it unless the agent owes a report or has a request pending.
  The follow-up counts against the message limit and may cost one more
  turn. The rule errs on the side of missing a promise and works without
  SysQ.
- `tools/live_check.py --only promises` checks an ordinary answer and
  a deliberate promise without a request on each tool you name.

### When hammer cannot read a request

- hammer has an agent of its own, SysQ. When a request block's form is
  wrong, or a completed turn owed a report and made none, hammer can ask SysQ
  what the agent meant before it refuses or reminds. SysQ answers with
  the request as it should have been written, and hammer takes the answer
  only if it passes every check the agent's own request would pass, keeps
  the kind the agent wrote, names only what the agent wrote and holds only
  lines of the agent's reply. Otherwise the request ends as it did before.
- A request refused for what it asks, such as a kind the agent may not
  use, is refused at once as before.
- A campaign's `decisions` setting is `apply` by default: a reading that
  passes is carried out, except that new work waits for you, as a new
  agent and a question put to you always do. `suggest` makes every
  reading wait, and `off` asks SysQ nothing. Set the policy with
  `hammer campaign new NAME --decisions off|suggest|apply` or
  `hammer campaign decisions NAME off|suggest|apply`. The page shows the setting and cannot change it.
- `hammer request apply NAME N` acts on a request as SysQ read it, and
  `hammer request keep NAME N` ends it as it was written. The page has
  both on the request's card, which shows the reading, SysQ's reason, the
  block as the agent wrote it and the way to SysQ's turn.
- The agent is named `sys-q` in commands, in the campaign's folder and in
  `config.toml`, where `[roles.sys-q]` sets its tool and model. hammer
  adds it the first time it is needed. **No agent of yours can be named
  `sys-q` or have that role.** A campaign that already has such an agent
  keeps it, and hammer then asks nothing there.
- SysQ runs in a folder of its own, in a fresh session at every turn, and
  with restricted access. Its tool keeps its own permission rules.
  You cannot send SysQ input. Once hammer has added it, use
  `hammer agent note NAME sys-q "..."` to guide its readings.
- New states of a request: `deciding`, `suggested` and `nothing`. `hammer
  request list NAME --json` and the page's data have `suggested`, `deciding`
  and `decisions`, and a request's record keeps the block as written and
  how it was read.
- A turn read again after its reminder is no longer taken for a second
  silence.
- `tools/live_check.py --only decisions` checks SysQ on the tools you
  name.

### Found by a review of the whole code

- An agent with several tasks that reports on none of them gets one
  reminder that names them all, and whoever gave them one notice. Before,
  only the first task was reminded and the others went silent unannounced.
- A line of a reply that begins with inline code in three backticks no
  longer hides the request block after it.
- `hammer ask`, `send`, `show` and the other short commands no longer
  count SysQ among a campaign's agents, so a campaign with one agent of
  yours needs no names after SysQ has been added.
- A line of SysQ's text must be a whole line of the agent's reply; part of
  one no longer passes. What was still queued for SysQ when its turn
  fails is taken back.
- Whether an engine is running is read from the lock it holds, so the
  record an engine that was killed leaves behind no longer keeps `hammer`
  and `hammer ask` waiting for an engine that is gone.
- An engine now releases the campaign even if a reader on Windows keeps
  its record open while it stops.
- `hammer ask` for one agent leaves the unread replies of the others for
  an engine that runs them all.
- Two commands that create a campaign or add an agent of one name at the
  same moment: one succeeds and the other is refused in words. A creation
  that was stopped half way no longer keeps its name.
- Ctrl+C at a question of a first `hammer ask` ends with a sentence.
  `hammer` keeps its page open when another engine takes the campaign
  first. A path that holds a control character is refused by the page.
- A session a tool reports as anything but text is no session, and never
  reaches an agent's record.
- While a Grok turn runs, a message is shown when it is complete, where it
  used to be cut into a line at each refresh of the page.

### The terminal and scripts

- `hammer ask "..."` gives an agent input, runs the turn and prints the
  reply. It takes the campaign from the directory it runs in and the agent
  when there is one, starts no other agent's turns, and waits when another
  engine is running the campaign.
- `hammer send`, `show`, `status`, `withdraw`, `stop`, `retry`, `release`,
  `renew` and `note` are short forms for the campaign of the current
  directory. They refuse, listing the choices, when there are several.
- `hammer agent show` prints a turn, with `--output` what the tool did,
  with `--list` every turn and the queued input, with `--ledger` the notes.
  With `--sent` it shows the recorded command and brief, plus the current
  contents of the guides the brief names, as does **Everything hammer sent**.
  `hammer agent withdraw` takes queued input back.
- `--json` on `status` and `show` prints what the page reads. Every action
  of the page has a command, and `hammer --help` has a section for scripts
  with the exit statuses.
- Setup commands suggest what to run next and how to set missing values.
  `hammer run` prints the first lines of each reply.

### The AI tools

- Turns have run through the engine on each of the five tools, alone, all
  five in one campaign, and with one tool's reply as another's input.
  `tools/live_check.py` repeats those checks on the tools you name.
- On each of the five tools, agents told in plain words what to ask for
  made every kind of request, and hammer carried each out: 45 of 45 checks,
  and 9 of 9 more in a campaign with each agent on a different tool.
  `tools/live_check.py --agent-tools off --only requests --only mixed`
  repeats them with blocks. `--only tools` checks lookups, a corrected
  request and a new agent waiting for approval with each access setting.
- Grok is no longer marked unverified. hammer passes Grok no other
  directory, because a headless Grok turn refuses one, reports no model for
  it, and joins what Grok says piece by piece into whole lines.
- A Grok turn given up because a tool call needed approval is recorded as
  failed. It was recorded as completed, with the opening sentence as its
  reply, because Grok 1.0.122 exits cleanly from such a turn. When a tool
  ran and its turn failed, the reason now quotes the end of the tool's
  error output unless a recorded error already holds it, and says in words
  what the tool reported: "reported that the turn did not finish" where it
  said "reported status 1". A failed tool call of Grok says why it failed.

### The browser view

- `hammer view CAMPAIGN` and `hammer run CAMPAIGN --view` open a page that
  shows every agent, every turn and the running turn's output, and has a
  button for every intervention.
- A stop, a retry or a release carries the turn it is about and is refused
  when the agent has moved on to another turn. `hammer agent stop` takes
  `--turn N`.
- Text typed for one agent stays with that agent, a send happens once, and
  the page updates in place so that open turns, the scroll position and the
  keyboard stay where they were.
- The page says which model was asked for and which the tool reported,
  shows a turn with no result or an unreadable one as such and never as
  running, keeps the newest 3,000 lines of a turn's output, and says why an
  empty pane is empty.
- The output has the right-hand column almost to itself. Its three choices
  are behind an "Options" button, and steering is a heading with the
  session's count, a text box that grows as you type, and the buttons Send,
  Save Note and New Session, each with a hint that says what it does and
  names its command. Stop is there only while a turn runs. Retry and
  Release are on the strip at the top, which shows whenever an agent is
  blocked, and no longer also under the text box. A button that is off can
  still be reached with the keyboard, and its hint and a press say why.
- A long reply opens in full and closes again with one button beside it,
  where "Show all of it" used to leave no way back. The button beside a
  turn's input shows everything hammer gave the tool: the command it ran
  and the whole brief, and the files that brief points to.
- What Grok says keeps the spaces between its words under Tool output,
  and the separate messages of a Grok reply are set apart by a blank line.
  They had been run together.
- A turn offers "Show this turn's output" only while another turn's output
  is shown. The turn whose output is shown says so instead, where the
  button used to do nothing visible.
- New output is announced to a screen reader only when asked. The page has
  a "Larger text" button, stronger control borders, a visible mark on each
  turn that opens, and styles for a Windows contrast theme.
- The "Roles and models" panel sets the tool, model and effort of each
  role, says what each empty field falls back on and what will be in use
  after saving, and saves nothing over a setting someone else has changed.

### Running agents

- `hammer run` normally groups an agent's queued input into one turn. A shared
  task gets its own turn. hammer resumes sessions and blocks an agent with
  the reason when a turn fails, runs too long, is interrupted or is refused.
- A turn left running by an engine that stopped is recorded as interrupted
  by the next engine. `hammer campaign status` says whether an engine is
  running and what a cut-off turn needs.
- An agent's session is replaced by a fresh one, built from its records and
  the decisions noted for it. By default renewal follows 40 turns or 3
  reported compactions. A change of tool or an explicit request can
  also start a fresh session.
- The tool and model of each role come from `config.toml`, which
  `hammer config set` and the browser view change without losing its
  comments.
- Turn commands are built and turn output is read for GitHub Copilot CLI,
  Claude Code, Codex, Antigravity and Grok.

### Foundations

- `hammer doctor` checks Python, the AI tools and the skills.
- `hammer skills` installs, verifies and removes the skills hammer carries.
- `tools/build_pyz.py` builds hammer as one file, `hammer.pyz`.

[Compatibility](docs/compatibility.rst) records which tool versions each
behavior was observed on.
