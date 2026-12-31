Compatibility
=============

hammer decides what an AI tool supports by probing the installed executable,
so the authoritative answer for any machine is the output of ``hammer doctor``
on that machine. This page records what has actually been observed, and where.
Anything not listed as verified is unverified.

Python
------

hammer needs Python 3.12 or later and nothing beyond the standard library.

===========  ==================================================================
Version      Status
===========  ==================================================================
3.12.10      Verified: the whole test suite passes on Windows 11.
3.13.12      Verified: the whole test suite passes on Windows 11.
3.14.5       Unverified: not installed where hammer has been developed. Run
             the suite there before relying on it.
below 3.12   Refused with one sentence naming the required version.
===========  ==================================================================

AI tools
--------

``hammer providers --probe`` runs each installed tool for its version and help
text and reports the capabilities that text documents. A tool is ready for
headless turns when it documents every capability a turn requires, whatever
its version. The baseline is the oldest version with recorded evidence; it is
reported and never gates a run.

"Through hammer" in this table means that ``launch.turn_command`` built the
command, a throwaway script ran it, and ``launch.read_turn`` read the output.
These checks were made before ``hammer run`` existed, each on Windows 11 with
the tool's default model and permissions. What ``hammer run`` itself has done
with a real tool is under `The engine`_.

============  ========  ======================================================
Tool          Baseline  Observed
============  ========  ======================================================
Copilot       1.0.125   Verified through hammer on 1.0.125: a new turn with a
                        chosen session identity, and a resumed turn that kept
                        the session and recalled the first turn. The option
                        list of 1.0.129 is identical; turns on 1.0.129 are
                        unverified.
Claude Code   2.1.358   Verified through hammer on 2.1.358: a new turn with a
                        chosen session identity, and a resumed turn that kept
                        the session and recalled the first turn.
Codex         0.180.0   Verified through hammer on 0.180.0: a new turn, and a
                        resumed turn that kept the thread and recalled the
                        first turn. A turn asking for an unavailable model
                        failed with exit status 1 and a ``turn.failed``
                        record, run directly.
Antigravity   1.6.5     New and resumed turns, and a failed turn, run directly
                        on 1.6.5 as ``agy``. Verified through hammer on
                        1.6.7, after the tool updated itself.
Grok          none      Unverified. On 1.0.122 the turn hammer built reached
                        the service, which refused it because the account's
                        usage balance was exhausted; hammer read the error and
                        the failure. No successful turn has been observed.
============  ========  ======================================================

Not verified on any tool: the options that let a turn use every tool without
confirmation. hammer passes them only where the help text documents them, and
no live turn has used them. The option that grants another directory has been
used live by the engine on Copilot 1.0.125, on new and resumed turns, and on
a new Codex 0.180.0 turn; it is unverified on the other tools.

What each tool reports
~~~~~~~~~~~~~~~~~~~~~~

hammer records the session and model a tool reports, never the ones requested.

- **Session identity.** Copilot, Claude Code and Grok accept an identity
  chosen by the caller for a new session. Codex and Antigravity assign their
  own, and hammer reads it from the first turn's output.
- **Model.** Copilot names the model in each reply. Claude Code names it in
  the record that opens the turn; whether that record echoes a requested
  model that is unavailable has not been observed. Codex and Antigravity do
  not name the model in their output, so hammer reports none. Grok's guide
  documents a usage record per model; hammer reads the model from it only
  when it names exactly one.
- **Outcome.** Each tool ends a turn with a record that says whether it
  finished or failed. Output that lacks that record has no outcome, whatever
  the process exit status.

Copilot notes
~~~~~~~~~~~~~

- Copilot can run a newer downloaded build than the installed one. hammer sets
  ``COPILOT_AUTO_UPDATE=false`` for every Copilot invocation, probes included,
  so the version it reports is the version that runs turns. On the development
  machine this is how 1.0.125 was exercised beside a downloaded 1.0.129.
- Session logs written by 1.0.114 through 1.0.129 on the development machine
  all declare the same format (``version`` 1 from ``copilot-agent``).
- Copilot echoes a requested model when a session starts even if that model is
  unavailable. hammer takes the model from an assistant message instead.
- A non-interactive Copilot turn cannot ask for permission; it denies any tool
  request that no allow rule covers. Which permissions hammer grants agent
  turns is an open operator decision in the plan.
- No command that lists available models without an interactive session was
  found in 1.0.125 or 1.0.129. Models come from operator configuration.
- Copilot cuts skills from its prompt once a ``SKILL.md`` exceeds 15,000
  characters, so hammer refuses to bundle a longer one.

Notes on the other tools
~~~~~~~~~~~~~~~~~~~~~~~~

- **Codex** resumes through a subcommand, ``codex exec resume``, whose help
  documents fewer options than ``codex exec``. hammer probes that help
  separately and judges a resumed turn by it. On 0.180.0 it documents neither
  an extra-directory option nor a working-directory option, so hammer refuses
  a resumed Codex turn that asks for another directory, and a resumed turn
  runs in whatever directory the process is started in. Codex waits on
  standard input unless it is closed.
- **Claude Code** prints its JSON records only with ``--verbose``, which
  hammer therefore requires.
- **Antigravity** updated itself from 1.6.5 to 1.6.7 between two checks.
  hammer does not prevent that. ``agy models`` lists models without a
  session; hammer does not use it yet.
- **Grok** documents its headless output in a guide installed with the tool.
  hammer's reader for a successful Grok turn follows that guide and a recorded
  refusal, not an observed success. ``grok models`` lists models without a
  session; hammer does not use it yet.

The engine
----------

``hammer run`` was observed on Windows 11 in a campaign with one Copilot
agent and one Codex agent, each given two inputs in two runs of the engine:

- **Copilot 1.0.125**, model ``claude-sonnet-5.5``: both turns completed in
  one session, the second recalled a word from the first, and each reply
  named the requested model. The turn read its brief from the agent's
  directory, granted with ``--add-dir``, under Copilot's default permissions.
- **Codex 0.180.0**, model ``gpt-6.3-astra``: both turns completed in one
  thread and the second recalled the word. The resumed turn had no directory
  grant, because Codex's resume subcommand documents none, and read its brief
  all the same.

A third run used the engine for real work. A Codex 0.180.0 agent on
``gpt-6.3-astra`` was given a brief asking for a review of this repository
and completed it in one turn of four minutes, reading the code and running
tests in a snapshot of the checkout under Codex's default permissions. Codex
does not report the model that answered, so the model is the one requested.

A fourth run interrupted a campaign on purpose. A Codex 0.180.0 agent on
``gpt-6.3-astra`` completed one turn; during its second, the engine's
process was killed.

- The tool's process ended with the engine.
- ``hammer campaign status`` still showed the turn as running and said that
  no engine was running and that the turn had been cut off.
- The next ``hammer run`` recorded the turn as interrupted, with the reason
  "the engine stopped while this turn was running", and did not run it
  again.
- ``hammer agent retry`` then ran the same input as a third turn, which
  resumed the agent's session.
- The service refused that turn's prompt, and refused it again when it was
  retried in a fresh session. hammer recorded each as failed with the
  service's own words and left the agent blocked.
- The turn in the fresh session had started, and the agent had read the
  brief that lists its earlier turns, before the service refused it.
- After ``hammer agent release`` and a different input, a fifth turn resumed
  the fresh session and completed. Asked which of its earlier turns had
  completed, the agent read their records and answered correctly.

So on Codex an interrupted campaign carries on in the same session, and a
fresh session starts and can use the records. A fresh session's first turn
has not completed on a real tool.

The suite runs the engine's other behavior against a stand-in tool that is a
real child process: failure, silence, a tool that cannot start, a time limit,
an engine that is killed, an engine stopped at each point between its writes,
a second engine, a model or session other than the one requested, a
concurrency limit, senders working while the engine consumes, and session
renewal. Those checks pass on Windows 11 with Python 3.12.10 and 3.13.12.

Session renewal counts the compactions a tool reports. hammer counts
Copilot's ``session.compaction_complete`` records and Claude Code's
``compact_boundary`` records, names taken from session logs those tools
wrote on the development machine. Whether either appears in headless output
has not been observed, and no record of the kind is known for Codex,
Antigravity or Grok, so on those the turn count alone decides.

Not observed: the engine with Claude Code, Antigravity or Grok; a turn that
changes files; a turn that needs a permission the tool's defaults deny; the
first turn of a fresh session completing on a real tool; an engine stopped
with Ctrl+C during a live turn, which the suite checks against the stand-in
tool; the engine on Linux or macOS, where ending a
tool's process tree and the file locks are written and have never run; and
starting a tool suspended on a machine whose security software watches for
it.

Roles
~~~~~

Which tool and model a turn asks for comes from the agent's role. The suite
shows, against the stand-in tool, that a turn asks for its role's model, that
a changed model is asked for from the next turn in the same session, that a
role moved to another tool starts a fresh session whose turns complete on
that tool, and that a role with no tool or model refuses the turn. One part
was observed on a real tool: Codex 0.180.0 turns of an agent with the
coordinator role asked for the model that role resolves to. Not observed:
the rest of this on a real tool, and
whether each real tool accepts a different model when it resumes a session.
A tool that reports a model other than the one requested blocks the agent
with both named, on the tools that report one.

The browser view
----------------

``hammer view`` was driven in Chrome 159 on Windows 11 with Python 3.12.10,
against a campaign of three agents whose turns the suite's stand-in tool
ran while an engine watched: two agents on the stand-in's Copilot format and
one on its Codex format. The page was driven by a script that pressed its
controls and read what it showed. Each of the 73 checks below did what it
should, the page reported no script or content-policy error, and no request
left ``127.0.0.1``:

- **First sight.** The page listed the agents, selected the running one and
  removed the token from the address. The engine's state carried no clock,
  and the output pane was not a live region until asked. The running
  agent's card showed how long the turn had run, how long it may run, when
  it last printed, and both renewal counters.
- **Drafts.** Text typed for one agent was not in the box of another and
  came back when its agent was selected again. The label and the send
  button named the selected agent.
- **Sending.** With the answer delayed, the send button was off, a second
  press queued nothing, and text typed meanwhile was kept when what had been
  sent was cleared.
- **Reading.** A shortened input was read whole. "Open all" and "Close all"
  opened and closed every turn. A note appeared in the ledger at once and
  the list kept its scroll position.
- **Output.** With scrolling off, five new lines were counted and the count
  cleared on going to the newest line. A turn of 3,400 lines was shown as
  its newest 3,000 with a notice naming the output file. An older turn's
  output carried a notice, and a button returned to the newest turn. A turn
  on the Copilot format showed the model it asked for as reported; a turn on
  the Codex format said the tool had not reported one.
- **Steering.** "Show what happened" selected the blocked agent, opened the
  turn it was blocked on, put the keyboard on that turn and showed its
  output. A retry, a stop and a release each sent the number of the turn it
  was about. After each, the keyboard was on hammer's answer or on a control
  and never lost.
- **Roles and models.** An empty field said what it falls back on, and a
  model's line followed the tool just chosen. A role that could not run
  after saving said so. A role moved to another tool warned of the fresh
  session. Choosing the other file kept the keyboard on the choice. A save
  sent what the panel had shown. A value changed in the file meanwhile was
  not overwritten: the panel said so, showed the file as it was and kept
  what had been typed. A field changed back during a save stayed changed.
  Closing with a change unsaved was refused, and closing returned the
  keyboard to the button that opens the panel.
- **Size and color.** "Larger text" enlarged the page. In windows the size a
  1500 by 950 window has at 200% and at 400% zoom the page did not scroll
  sideways, and a field and the save button of the panel could each be
  brought into view. Captures in the dark theme, with Chrome's forced-colors
  emulation and at a width of 700 pixels were read by eye.

The contrast of the page's colors was computed from their values. Text,
status marks, control borders and focus outlines are each at least 4 to 1
against what is behind them in the light and the dark theme.

A second script made nine more checks on the same page, and each passed: a
reload kept working, every control was reached with the Tab key, the
keyboard started inside the panel when it opened, a value hammer refuses was
reported and nothing was written, discarding emptied the field, and a new
pair set was added and saved with the file's comments kept.

The suite checks what the view refuses: a request without the token, with
another host or from another origin, a browser's request for leave to send
another site's request, a path in a request, and a malformed or oversized
change. It also starts ``hammer view`` as a command and reads a campaign
through the address it prints. The suite cannot show what a browser does
with the page, which is why the checks above were made in one.

The view has followed one real turn. While a Codex 0.180.0 agent on
``gpt-6.3-astra`` reviewed this repository through ``hammer run``, a view
started in another terminal showed the agent's messages, each command it ran
and each command's result within seconds of their happening, and marked a
command that exited with status 1 as an error. Codex therefore writes its
records as the turn proceeds, and its command records read as the lines
hammer builds from them. Codex puts no time in a record, so its lines carry
none.

Not observed: the view following a turn of Copilot, Claude Code, Antigravity
or Grok, so how promptly those tools write their records during a turn is
unknown; any browser other than Chrome; a screen reader, whether Narrator,
NVDA or another, so what the page announces follows from its markup and has
not been heard; a Windows contrast theme on a real desktop and zoom set in a
real browser window, both of which were emulated; and a machine whose
policy forbids a program to listen on ``127.0.0.1`` or a browser to open
that address. The readable lines for Copilot and Claude Code tool calls
follow records found in session logs those tools wrote on the development
machine, not their headless output.

Skill directories
-----------------

``hammer skills install --provider <tool>`` copies into the directory that
tool loads skills from. ``--dest`` names any directory directly.

- **Copilot:** personal ``$COPILOT_HOME/skills`` or ``~/.copilot/skills``;
  project ``.github/skills``. Copilot's help text documents these, and it also
  reads ``~/.agents/skills``, ``.agents/skills`` and ``.claude/skills``.
  Verified on 1.0.125: ``copilot skill list`` reports the skills hammer
  installed into a project's ``.github/skills`` as enabled project skills.
- **Claude Code:** personal ``$CLAUDE_CONFIG_DIR/skills`` or
  ``~/.claude/skills``; project ``.claude/skills``.
- **Codex:** personal ``~/.agents/skills``; project ``.agents/skills``.
- **Antigravity:** personal ``~/.agents/skills``; project not established, so
  pass ``--dest``.
- **Grok:** personal ``~/.grok/skills``; project ``.grok/skills``.

The Claude Code, Codex and Antigravity directories come from the peer skills
project's installer, and the Grok directories from Grok's own guide. None of
the four is yet verified by loading a hammer-installed skill in the tool.

Platforms
---------

Everything above was observed on Windows 11. Linux and macOS are unverified.
On those platforms a tool left running by an engine that was killed is not
ended; on Windows it is.
