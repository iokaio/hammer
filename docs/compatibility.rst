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
changes files; a turn that needs a permission the tool's defaults deny;
session renewal on a real tool; the engine on Linux or macOS, where ending a
tool's process tree and the file locks are written and have never run; and
starting a tool suspended on a machine whose security software watches for
it.

Roles
~~~~~

Which tool and model a turn asks for comes from the agent's role. The suite
shows, against the stand-in tool, that a turn asks for its role's model, that
a changed model is asked for from the next turn in the same session, that a
role moved to another tool starts a fresh session, and that a role with no
tool or model refuses the turn. Not observed: any of this on a real tool, and
whether each real tool accepts a different model when it resumes a session.
A tool that reports a model other than the one requested blocks the agent
with both named, on the tools that report one.

The browser view
----------------

``hammer view`` was driven in Chrome 159 on Windows 11 with Python 3.12.10,
against a campaign of three agents whose turns the suite's stand-in tool
ran while an engine watched. Every step below did what it should, the page
reported no script or content-policy error, and no request left
``127.0.0.1``:

- The page listed the agents, selected the running one, and removed the
  token from the address; a reload kept working.
- A note was added, input was queued, a running turn was stopped and its
  agent shown blocked with the reason, one agent was released from the strip
  at the top, another was retried and ran a new turn, and an earlier turn's
  output was read.
- Every control was reached with the Tab key. The page was read in light and
  dark and at a width of 700 pixels.
- The Roles and models panel saved a model for every campaign and for one
  campaign, kept the file's comments, reported a refused value without
  writing, discarded changes, added a pair set, showed why a role moved to a
  tool with no model cannot run, and kept what was typed during a save.

The suite checks what the view refuses: a request without the token, with
another host or from another origin, a browser's request for leave to send
another site's request, a path in a request, and a malformed or oversized
change. It also starts ``hammer view`` as a command and reads a campaign
through the address it prints.

Not observed: the view following a real tool's turn, so how promptly each
tool writes its records during a turn is unknown; any browser other than
Chrome; a screen reader; and a machine whose policy forbids a program to
listen on ``127.0.0.1`` or a browser to open that address. The readable
lines for tool calls follow records found in session logs that Copilot,
Claude Code and Codex wrote on the development machine, not their headless
output.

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
