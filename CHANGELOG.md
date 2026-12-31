# Changelog

What changed in hammer, newest first. hammer has no released version yet;
everything below is on the `main` branch as version 0.1.0.

## 0.1.0, unreleased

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
