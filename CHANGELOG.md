# Changelog

What changed in hammer, newest first. hammer has no released version yet;
everything below is on the way to its first release, 9000.42.1. The version
stays `9000.42.N` for good: each release adds one to the last number.

## 9000.42.1, unreleased

### Starting out

- `hammer` with no command opens a page in the browser. There you open a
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
- hammer keeps its data in `.hammer` beside the program, so one folder is
  copied to move it and removed to remove it. `HAMMER_HOME` names another
  place, and a hammer installed with `pip` still uses `~/.hammer`. **An
  earlier copy kept its data in `~/.hammer`:** move that folder beside the
  program, or set `HAMMER_HOME` to it.
- `hammer --version` prints `HAL 9000.42.1`, and so do the pages.
- On a Mac hammer is experimental: written to work there, never run there.
  The guide has the commands.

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
  With `--sent` it prints everything hammer gave the tool for the turn:
  the command it ran and the brief that command points to.
  `hammer agent withdraw` takes queued input back.
- `--json` on `status` and `show` prints what the page reads. Every action
  of the page has a command, and `hammer --help` has a section for scripts
  with the exit statuses.
- A command that succeeds names the next one. A command refused for want of
  a setting names the command that sets it. `hammer run` prints the first
  lines of each reply.

### The AI tools

- Turns have run through the engine on each of the five tools, alone, all
  five in one campaign, and with one tool's reply as another's input.
  `tools/live_check.py` repeats those checks on the tools you name.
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
  and the whole brief. hammer passes no skills with a turn, and the page
  says so there.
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

- `hammer run` runs each agent's queued input as one turn of its AI tool,
  continues the agent's session from turn to turn, and blocks an agent with
  the reason when a turn fails, runs too long, is interrupted or is refused.
- A turn left running by an engine that stopped is recorded as interrupted
  by the next engine. `hammer campaign status` says whether an engine is
  running and what a cut-off turn needs.
- An agent's session is replaced by a fresh one, built from its records and
  the decisions noted for it, after 40 turns or 3 compactions, when the
  agent's tool is changed, or when asked for.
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
