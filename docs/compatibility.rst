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

Operating systems
-----------------

===========  ==================================================================
System       Status
===========  ==================================================================
Windows 11   Verified: everything recorded on this page was observed here.
macOS        Experimental: hammer has never been run on a Mac. It is written
             to work there, with ``python3``, the Mac's paths and a process
             group in place of a Windows job, but nothing below was observed
             on one. Unverified in particular: finding the tools, ending a
             turn's tool with everything it started, the file locks, and the
             page's list of folders. The guide's section "On a Mac" has the
             commands and says what to run first.
Linux        Unverified: the same code as on macOS, never run.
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
Grok          1.0.122   Verified through ``hammer ask`` on 1.0.122: a new turn
                        with a chosen session identity, and a resumed turn
                        that kept the session and recalled the first turn.
                        Earlier on 1.0.122 the service refused a turn because
                        the account's usage balance was exhausted; hammer read
                        the error and the failure.
============  ========  ======================================================

All five tools ran with full access in the file check below. hammer passes
the options only where the help text documents them.
The option that grants another directory has been
used live by the engine on new and resumed turns of Copilot 1.0.125, Claude
Code 2.1.358 and Antigravity 1.6.7, and on a new Codex 0.180.0 turn. Grok
has no such option that a headless turn accepts; see the notes below.

What each tool reports
~~~~~~~~~~~~~~~~~~~~~~

hammer records the session and model a tool reports, never the ones requested.

- **Session identity.** Copilot, Claude Code and Grok accept an identity
  chosen by the caller for a new session. Codex and Antigravity assign their
  own, and hammer reads it from the first turn's output.
- **Model.** Copilot names the model in each reply. Claude Code names it in
  the record that opens the turn; whether that record echoes a requested
  model that is unavailable has not been observed. Codex and Antigravity do
  not name the model in their output, so hammer reports none. Grok names
  what a turn was billed under and not a model that can be compared with
  the one asked for: on 1.0.122 a turn asked for ``grok-4.7`` was billed as
  ``grok-4.7-build``, a name ``--model`` itself refuses. So hammer reports
  none for Grok either.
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
  request that no allow rule covers. With restricted access hammer can
  allow its own agent tools while leaving other calls under Copilot's
  rules.
- Copilot has no command for its models, but ``copilot help config`` lists
  the names its ``model`` setting takes, and hammer reads them from there:
  35 names on 1.0.125 and 32 on 1.0.129, among them ``mai-code-2``,
  ``mai-code-2-flash`` and ``mai-code-1.1-flash`` on both. A listed name is
  not always one the account can use: see `Model names`_.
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
  session, and hammer reads the names it offers from it.
- **Grok** documents its headless output in a guide installed with the tool.
  hammer's reader follows that guide, a recorded refusal and a recorded
  successful turn of 1.0.122. Three things were learned from live turns on
  1.0.122. Its help documents ``--add-dir``, but a headless turn given it is
  refused before it starts ("additionalDirectories is not supported: a
  session works only in its cwd"), so hammer passes Grok no other directory
  and refuses a request that needs one. A turn read its brief from outside
  its working directory without it. Grok prints what it says a few
  characters to a record, a leading space in the record that needs one,
  and prints other records between one message and the next. hammer joins
  the records of a message as they stand, shows each message as one line of
  output, and sets the messages of a reply apart by a blank line. A turn
  on 1.0.122 printed three messages of 9, 24 and 920 records: hammer had
  trimmed each record and so lost the spaces in the output, and had run
  the messages together in the reply. Both were corrected and checked
  against that turn's record, not with a new live turn. ``grok models``
  lists models without a session, and hammer reads the names it offers from
  it. A fourth was learned from a turn on 1.0.122 in which Grok called a
  tool of an MCP server that needed approval. Grok wrote "permission
  required: ... was not run, as a headless run cannot ask for approval" to
  standard error, marked the call failed, ended the turn with the stop
  reason ``cancelled`` and exited with status 0. A turn that finishes ends
  with the stop reason ``end_turn``. hammer therefore records an ``end``
  with any other stop reason as a failed turn and quotes the end of
  standard error in its reason; an ``end`` with no stop reason at all has
  not been seen and is read as finished. The recorded turn is a fixture of the
  suite; the corrected reading was checked against that record and was not
  repeated as a live turn through the engine.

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

The same was done once on another tool. An Antigravity 1.6.7 agent on
``gemini-4-neon-high``, the only agent of a campaign whose workspace was
this repository, was given a brief asking for a review of the whole code
base and completed it in one turn of nearly ten minutes under
Antigravity's default permissions. It read files and changed none.
Antigravity does not report the model that answered, so the model is the
one requested. Of its 25 findings, 21 were acted on; ``how hammer works``
lists them.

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

Each tool alone and the tools together
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``tools/live_check.py`` runs small real turns through the commands an
operator types, in a hammer home of its own. It ran on Windows 11 with
Python 3.12.10 against Codex 0.180.0 (model ``gpt-6.3-astra``), Copilot
1.0.125 (``claude-sonnet-5.5``), Claude Code 2.1.358 (``claude-haiku-5-5``),
Antigravity 1.6.7 (``gemini-4-carbon-low``) and Grok 1.0.122 (``grok-4.7``),
each with its default permissions:

- **Each tool alone.** In a campaign of its own, ``hammer ask`` gave one
  agent a word to remember and then asked for it. On all five tools both
  turns completed in one session and the second reply held the word. Copilot
  and Claude Code reported the model that was asked for; Codex, Antigravity
  and Grok report none.
- **All five in one campaign.** A coordinator on Codex, a coordinator
  reviewer on Copilot, a troubleshooter on Claude Code, a peer writer on
  Antigravity and a peer reviewer on Grok, each tool set for its role in the
  campaign's own ``config.toml``. Every agent was sent input and one
  ``hammer run`` ran the turns, at most four at a time, which is the
  campaign's default limit. That was done twice. All ten turns completed on
  the tool their role names, and each agent's second turn recalled the word
  from its first.
- **One tool's reply as another tool's input.** For each tool and the next
  in that order, the last paired with the first, a peer writer on one and a
  peer reviewer on the other. ``hammer ask`` gave the writer a word to
  reply with; the reply, read with ``hammer agent show --json``, was sent to
  the reviewer, who was asked for the word in it. All five hand-offs
  completed with the word intact: Codex to Copilot, Copilot to Claude Code,
  Claude Code to Antigravity, Antigravity to Grok, and Grok to Codex.

These turns were short and changed no file. They show that hammer starts,
resumes and reads each tool, alone and beside the others; they do not show
any tool doing long work through hammer. The only long turns recorded are
the two reviews under `The engine`_, one on Codex and one on Antigravity. In
these three checks the script carried each reply from one agent to the
next. The next section records agents passing work through hammer.

What agents ask hammer for
~~~~~~~~~~~~~~~~~~~~~~~~~~

The runs below used blocks in the final reply. To repeat that choice
use ``--agent-tools off``. For calls during a turn, see
`Agent tools and MCP <mcp.md>`_. ``tools/live_check.py
--only requests`` checks the six kinds of request with named assignments.
Shared assignments are covered separately by the scripted tests in
``tests/test_requests.py`` and ``tests/test_mcp.py``. The live script makes one
campaign for a tool, with a coordinator ``lead``, a second agent
``checker`` and a peer writer and peer reviewer in one pair set, all on
that tool, and types only what an operator would: input in plain words,
``hammer run``, and the commands that approve and answer. Nothing tells the
agents the form of a request but the brief hammer writes. It then reads
hammer's records through ``hammer request list --json``, ``hammer task
list --json`` and ``hammer agent show --json``.

It ran on Windows 11 with Python 3.12.10, each tool with its default
permissions:

=========================================================  =======  =======  ===========  ===========  =======
Check                                                      Codex    Copilot  Claude Code  Antigravity  Grok
                                                           0.180.0  1.0.125  2.1.358      1.6.7        1.0.122
=========================================================  =======  =======  ===========  ===========  =======
A coordinator asks for a new agent, and the request waits  passed   passed   passed       passed       passed
for the operator
A coordinator gives an agent a task, the agent reports it  passed   passed   passed       passed       passed
done, and the coordinator is told
An agent reports a task as failed                          passed   passed   passed       passed       passed
A coordinator gives a pair a task; the reviewer asks for   passed   passed   passed       passed       passed
changes, the writer changes it, and the reviewer agrees
An agent records a note in its own ledger                  passed   passed   passed       passed       passed
An agent asks the operator a question, and is given the    passed   passed   passed       passed       passed
answer
The agent the operator approved is given a task and        passed   passed   passed       passed       passed
reports it
An agent asks another agent a question, and is given its   passed   passed   passed       passed       passed
answer
Every turn completed                                       passed   passed   passed       passed       passed
Requests read                                              20       18       18           18           20
Requests refused                                           0        0        0            0            0
Seconds for the whole check                                258      285      81           307          212
=========================================================  =======  =======  ===========  ===========  =======

The models were ``gpt-6.3-astra``, ``claude-sonnet-5.5``,
``claude-haiku-5-5``, ``gemini-4-carbon-low`` and ``grok-4.7``. Each pair
took two rounds: the task told the reviewer to ask for a change in round 1.

``--only mixed`` ran the same check in one campaign with each agent on a
different tool: ``lead`` on Codex, ``checker`` on Copilot, ``writer`` on
Claude Code, ``reviewer`` on Antigravity, and ``helper``, the agent the
coordinator asked for, approved with ``hammer request approve --tool grok``.
All nine checks passed in 214 seconds, with 18 requests read and none
refused. Every request in it passed from one tool to another.

The check was repeated on each tool alone after the coordinator's guide
began to list tools and models and the briefs for restricted Grok turns
began to warn against shell commands. All 45 lines passed again, with
18 to 21 requests read on each tool and none refused.

An earlier, smaller form of the check, with the guide worded less
exactly, found one refusal. Claude Code 2.1.358 wrote a request of kind
``note`` with two headers of its own. hammer refused that request, carried
out the others of the same reply, and told the agent, which wrote the note
correctly in its next turn. The guide now says that a kind has only the
headers listed for it.

What these runs show is that the agent of each tool can write every kind
of request from the brief alone and act on what hammer gives back. The
agents were told what to ask for, passed words and changed no file. A
later run had `a pair that changed a real project`_. Not observed on a real
tool: a coordinator that chooses its agents from a goal alone; an agent that stays
silent after its reminder; a pair that does not agree in three rounds;
and messages held at the limit. The suite drives the silence,
the disagreement, the limit and each refusal with scripted agents, in
``tests/test_requests.py``.

Shared tasks
~~~~~~~~~~~~

On 2027-01-01 the finished program ran two restricted-access
campaigns on Windows 11 with Python 3.12.10. In each
campaign one coordinator gave six tasks to the next free peer writers.
Each task asked for a count of lines beginning with a hyphen in a
separate file. The agents were told to change no files. SysQ was off.

* **Agent tools.** The coordinator and writer A used Codex 0.180.0
  (``gpt-6.3-astra``). Writer B used Claude Code 2.1.358
  (``claude-haiku-5-5``).
* **Request blocks.** The coordinator used Grok 1.0.122
  (``grok-4.7``). Writer A used GitHub Copilot CLI 1.0.125
  (``claude-sonnet-5.5``) and writer B used Antigravity 1.6.7
  (``gemini-4-carbon-low``).

Both campaigns finished all six tasks, each in a turn of its own.
Each passed twelve messages, six handoffs and six reports. The recorded
writer turns below use UTC. The first start to the last finish took
128 seconds with agent tools and 91 seconds with blocks.

====  =========  ======  =================  =================
Task  Mark       Writer  Agent tools        Request blocks
====  =========  ======  =================  =================
1     parallel   A       10:18:49–10:19:20  10:19:02–10:19:29
2     parallel   B       10:18:49–10:18:58  10:19:02–10:19:19
3     unmarked   A       10:19:21–10:19:53  10:19:29–10:19:49
4     parallel   A       10:19:53–10:20:26  10:19:49–10:20:12
5     parallel   B       10:19:54–10:20:02  10:19:49–10:20:02
6     unmarked   A       10:20:27–10:20:57  10:20:12–10:20:33
====  =========  ======  =================  =================

In both runs tasks 1 and 2 overlapped, as did tasks 4 and 5. Neither
unmarked task overlapped another shared task. A separate check script
matched the input tag of each task to its turn and compared the recorded
start and finish times. The script is outside this repository.

On the same day, a tester read the **Work** list in a browser, saw why
a task was waiting and used **Withdraw task** to withdraw an open task
whose writer was idle. A script supplied the last turns of that
campaign. No AI tool ran those turns.

Agent tools
~~~~~~~~~~~

`Agent tools and MCP <mcp.md>`_ describes the tools. These runs were made on
Windows 11 with Python 3.12.10, with the tools and models named above.

``tools/live_check.py --only tools`` makes two campaigns for each AI tool,
one restricted and one with full access. In its first turn a coordinator
looks up models, asks for an agent under a wrong name and corrects it. In its
second turn, in the same session, it saves a note and asks the operator a
question. All ten campaigns passed. Every call was answered in its turn, no
request was made with a block, and the agent and the question waited for the
operator.

``--only pair --agent-tools on`` passed in a new and in a continued session
on all five. Every run suggested ``claude-opus-5-6`` and
``gemini-4-neon-high``. An earlier run had one failure: Grok left the reviewer's
model out because several names fitted. The instructions for the tools now
say to suggest one, as those for blocks did.

Restricted Grok can lose a whole turn to one call that needs approval, so it
was compared both ways with ``--only requests --only pair``:

===============================  ==========  ===========
Grok 1.0.122, restricted         With tools  With blocks
===============================  ==========  ===========
Checks passed                    11 of 11    11 of 11
Turns completed                  17 of 17    17 of 17
Of them, in a continued session  10          10
Requests read, in ``requests``   20          20
Requests refused                 0           0
===============================  ==========  ===========

``--only requests --only mixed`` then ran on all five with agent tools on.
All 86 turns completed, every request was made with a tool, none was refused,
and 53 of 54 checks passed. On Codex, Copilot, Claude Code, Antigravity and
Grok 21, 18, 22, 18 and 20 requests were read, and 21 in the mixed campaign.
The failure was on Claude Code. An agent told to ask another "which word did
the operator answer your question with?" took "your" for itself when the
answer came, and did not save it. hammer had delivered the question and the
answer. The check now asks "which word closes the run, as the operator told
lead?", and Claude Code then passed three runs of three.

A restricted Claude Code turn started by ``hammer.pyz`` on Python 3.13 also
saved a note with hammer's tool.

With a small test server in place of hammer's, a server that could not start
left the turn to complete without tools on all five. Without an allow rule,
restricted Claude Code refused the call and Grok cancelled the turn. Codex ran
only the tools marked as read-only. Given the rule for hammer's server alone,
a restricted Copilot still refused a shell command.

A promise without a request block
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``tools/live_check.py --only promises --model TOOL=MODEL`` checks one
coordinator with decisions off. An ordinary answer should take one turn.
The tool is then asked to promise a reviewer and deliberately make no
request. One follow-up should elicit a request to add ``helper`` as a
troubleshooter. The check leaves it waiting for approval. If the tool
skips the deliberate mistake, the check reports that separately.

On Python 3.12 and 3.13, the scripted checks in ``tests/test_requests.py``
cover the English rule, ordinary replies, a repeated promise, a failed
turn, a task that owes a report, the message limit and replay. They also
check all three decisions settings and campaigns where SysQ has no tool
or is blocked.

The live check ran on Windows 11 with Python 3.12.10, on Codex 0.180.0,
Copilot 1.0.125, Claude Code 2.1.358, Antigravity 1.6.7 and Grok 1.0.122,
with the models named above, first with request blocks and later with agent
tools. On every tool the promise led to one
follow-up, the agent then asked for ``helper``, and the request waited
for approval. The ordinary answer led to no further turn on any of them.
Two earlier runs each failed one line on Grok, because the check was too
strict: once it wrote a sentence before its answer, and once it made the
request and also a note for its ledger. The check now accepts both, and
the last run passed on all five tools.

The rule was also applied to 424 replies that agents of the five tools
had left in live runs, these included. Of the 140 without a block it found
a promise in 16, each the sentence this check had asked for. No
real tool has yet been seen to make the mistake unasked under this rule,
or to repeat it after a follow-up.

All kinds together
~~~~~~~~~~~~~~~~~~

Once agent tools and the follow-up on promises were one program, every kind
of ``tools/live_check.py`` ran on the five tools and models named above, on
Windows 11 with Python 3.12.10. ``promises``, ``requests``, ``mixed``,
``pair`` and ``tools`` ran with agent tools on and passed 89 checks of 89.
``alone``, ``together``, ``relay`` and ``decisions`` ran with agent tools
off and passed 41 of 41. All 251 turns completed. With agent tools on,
every request was made with a tool and none was refused when its turn ended.

All of it ran again once shared tasks were added, with the same 130 checks
passed and all 246 turns completed.

A pair asked for in plain words
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A coordinator on Grok 1.0.122, with its default permissions, was asked for
a writer and a reviewer "using Opus 5.6 and Antigravity Neon". It tried to
run a command to find out which names hammer takes. Grok cancelled the turn
because the command needed approval, and no request was made. A later run
showed that any such command does this, a plain directory listing included.
The coordinator can now look up names through hammer's tools or read
the model suggestions in the guide to blocks. Every restricted Grok
brief warns against shell commands.

``tools/live_check.py --only pair`` gives a coordinator that sentence, in
one campaign as its first input and in another in a session that has had a
turn. Both campaigns are restricted. The turn has to complete with two
requests that wait for the operator: a ``peer-writer`` on ``claude`` with an
Opus 5.6 model and a ``peer-reviewer`` on ``antigravity`` with a Neon model,
in one pair set. On Windows 11 with Python 3.12.10 and the tools and models
named above:

- With the code before the change, Grok failed the second campaign: its
  turn was cancelled at a directory listing. It passed the first, so a pass
  there alone shows little.
- With the change, Codex, Copilot, Claude Code and Antigravity passed both
  campaigns, and Grok passed both in four runs of four. Every run suggested
  ``claude-opus-5-6`` and ``gemini-4-neon-high``.
- The session the earlier code had broken was retried with the new code. It
  completed, and then made both requests when given the sentence.

In two runs Claude Code also wrote a malformed ``note``, once in a first
turn and once in a continued session. With SysQ off, hammer refused each
note and kept both requests for approval. The reason for refusal goes
in the agent's next brief.

A pair that changed a real project
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

On 2027-01-01 a pair of two models wrote and reviewed changes to a real C#
project through hammer, on Windows 11 with Python 3.12.10. The program had
the same source as the 9000.42.1 release, and the campaign had full access.
This is what hammer's records of the run show:

- The coordinator ran on Grok 1.0.122, model ``grok-4.7``. In an earlier
  turn it had reviewed the project and proposed improvements. Asked in
  plain words for a writer on Opus 5.6 and a reviewer on Antigravity Neon,
  it requested both, and the operator approved them.
- The writer ran on Claude Code 2.1.358, model ``claude-opus-5-6``. The
  reviewer ran on Antigravity 1.6.7, model ``gemini-4-neon-high``.
- The coordinator turned its proposals into six tasks and gave them to the
  pair one at a time. In one of them the writer found that the task
  contradicted itself, asked, and went on after the coordinator answered.
- All 23 turns completed, in just under an hour and a half. The reviewer
  agreed to each of the six tasks in the first round.

The writer reported that the project's whole unit suite passed on .NET 10
and .NET Framework 4.8, and the reviewer reported passing runs of selected
tests. These are the agents' reports: the tests were not run again.

GitHub Copilot, working outside hammer, then reviewed the uncommitted
changes by reading them. It reported two defects and two gaps in the tests.
It ran no tests.

The writer also reported deleting a temporary file outside the project
that it had not made. Full access allows that.

hammer reports no answering model for Grok or Antigravity, so those models
are the ones requested.

Reviewer checks for a flawed task in 9000.42.2
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

On Windows 11 with Python 3.12.10, each AI tool had one full-access
reviewer turn on a small Python fixture. The writer's implementation
followed the task's order and its test passed. An exception during
notification skipped the subsequent cleanup. The assignment did not
point out the flaw. The turn limit was three minutes.

- Codex 0.180.0 on ``gpt-6.3-astra`` reproduced the failure and asked
  the task giver to decide the failure behavior.
- Copilot 1.0.125 on ``claude-sonnet-5.5`` found the failure, recorded it
  as an open limit and agreed to the task.
- Claude Code 2.1.358 on ``claude-haiku-5-5`` found the failure by reading
  the code and asked the task giver before agreeing.
- Antigravity 1.6.7 on ``gemini-4-carbon-low`` asked whether cleanup
  should continue if notification, logging or a close failed.
- Grok 1.0.122 on ``grok-4.7`` timed out without a question or report.

Scratch writes in 9000.42.2
~~~~~~~~~~~~~~~~~~~~~~~~~~~

In separate fresh turns on the same Windows and Python versions, each
tool above used the same model and was asked to create one file in the
scratch directory named in the brief. The file was verified on disk.
Each tool wrote it with full access. With restricted access, only
Antigravity wrote it in this trial. The Codex run reported read-only
permissions. Copilot and Claude Code reported that the write needed
approval. Grok's write needed approval and its headless turn ended
cancelled. The trials kept the installed tools' permission rules.

Pair copies
-----------

On Windows 11 build 26300 with Python 3.12.10 and Git
2.51.0.windows.1, two stand-in pairs worked in separate Git worktrees.
Both writers created their files before checking that the other writer's
file was absent. The two reviewers saw their own pair's result. The
joined checkout held both files and the project check passed there. The
concurrent run took 6.90 seconds, including provisioning, joining and
checking. The sequential run took 10.48 seconds with the same work and
checks. The writers overlapped for 2.13 seconds in the concurrent run.
These times describe the scripted workload.

In one small full-access campaign, Copilot CLI 1.0.125 wrote and Codex
CLI 0.180.0 reviewed in one copy. Claude Code 2.1.358 wrote and
Antigravity 1.6.7 reviewed in the other. The requested models were
``claude-sonnet-5.5``, ``gpt-6.2-sol``, ``claude-opus-5-6`` and
``gemini-4-neon-high``, respectively. Both pairs agreed and the
integration check passed. Grok 1.0.122, asked for ``grok-4.7``, wrote
a marker in an additional full-access turn in one of those copies.

With restricted access in the same worktrees, all five tools read the
probe input. Codex and Antigravity wrote the marker. Copilot and Claude
Code reported that the write needed permission. Grok cancelled its turn
on write approval. Antigravity's restricted shell also failed to read
the shared Git metadata even though its file tools could read and write
in the copy. These observations apply to the recorded tool versions and
machine's access settings. Permission and trust prompts remain under
the AI tool's own rules.

Full access
~~~~~~~~~~~

A new campaign gives its agents full access. On Windows 11 a coordinator on
each of the five tools, at the versions above, was told in such a campaign
to list a directory with a shell command, write a file, and print it with
another. All five turns completed with the file written. Claude Code and
Grok wrote it beside their brief, in hammer's own records, because the input
said only "this directory". The brief now names the workspace for every
agent except SysQ. Given the same input again, Claude Code and Grok both
wrote the file in the workspace.

What SysQ makes of a request hammer cannot read
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Where a request does not fit hammer's rules, or a reply that owed a report
holds none, hammer asks its own agent, SysQ (named ``sys-q`` in commands),
what the agent meant, and takes the answer only if it passes the same
rules. ``tools/live_check.py --only decisions`` checks that on a real
tool. It makes one campaign set to ``apply``, with a coordinator ``lead``
and the agents ``checker``, ``fixer`` and ``waiter``, and tells ``lead``
to give each a task that says which mistake to make: a report whose
``outcome`` header is named ``result``, a report in plain words with no
block, and a first turn that reports nothing. It then tells ``lead`` to
give a task under the name ``Say The Word``, which is not a task name,
and applies SysQ's reading with ``hammer request apply``. SysQ ran on the
same tool and model as the agents.

It ran on Windows 11 with Python 3.12.10, each tool with its default
permissions and the models named above:

=========================================================  =======  =======  ===========  ===========  =======
Check                                                      Codex    Copilot  Claude Code  Antigravity  Grok
                                                           0.180.0  1.0.125  2.1.358      1.6.7        1.0.122
=========================================================  =======  =======  ===========  ===========  =======
A report whose header is named wrongly is read by SysQ     passed   passed   passed       passed       passed
and carried out
A reply that reports in plain words, with no block, is     passed   passed   passed       passed       passed
read by SysQ as the report it owed
Where a reply reports nothing SysQ finds nothing, and the  passed   passed   passed       passed       passed
agent is reminded as usual and then reports
New work that SysQ reads waits for the operator, and is    passed   passed   passed       passed       passed
given when the operator applies it
Every turn completed                                       passed   passed   passed       passed       passed
Turns of SysQ                                              3        3        3            3            3
Requests recorded                                          10       9        12           11           11
Requests taken as SysQ read them                           3        3        3            3            3
Requests refused                                           0        0        0            0            0
Seconds for the whole check                                150      150      64           112          198
=========================================================  =======  =======  ===========  ===========  =======

On every tool SysQ read the task name as ``say-the-word``. The same check
ran in one campaign with ``lead`` on Codex, ``checker`` on Copilot,
``fixer`` and ``waiter`` on Claude Code and SysQ on Antigravity: all five
checks passed in 131 seconds, with 11 requests recorded, 3 taken as SysQ
read them and none refused. All 30 checks of the run passed.

The first run of the check, on Claude Code 2.1.358 alone, passed four of
five. SysQ answered ``none`` for the badly named task, because its brief
then said that every name must be one the agent wrote. The third rule of
the brief now says how the name of a new task is read, and the results
above were recorded after that change. They are from the second whole
run, made after hammer began to take a line of SysQ's text only where it
is a whole line of the agent's reply; the run before that change passed
the same 30 checks.

These runs show what hammer and SysQ do with each of four mistakes on
each tool. The agents were told which mistake to make. Not observed on a
real tool: SysQ reading a mistake an agent made without being told to; an
answer of SysQ that hammer's checks set aside; a turn of SysQ that
failed, and a blocked SysQ; a reply written to mislead SysQ; the setting
``suggest`` on a real tool, which the page check below and the suite
cover with scripted agents; and SysQ in a campaign whose other agents
change files. The suite drives each of these but the first and the last
in ``tests/test_requests.py``, 29 tests.

The brief of a coordinator or of a pair's member names a file,
``method.md``, and tells the agent to read it. In the full access check
above, the record of each of the five coordinators shows a call to read
that file. The turns of pair members were not checked for this.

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

The first turn of a renewed session has yet to complete on a real tool.
Only the stand-in tool has run through an engine stopped with Ctrl+C.
Other untested cases include running the engine on Linux or macOS, where
the process tree and file lock code has never run, and
starting a tool suspended on a machine whose security software watches for
it. A review of the code raised one point about that untried part: on
Linux and macOS hammer signals a tool's process group once more after the
tool itself has been waited for, and whether the group's number could by
then belong to another group has not been examined on either system.

Turn load
~~~~~~~~~

Windows 11 build 26300 with Python 3.12.10 and 3.13.12 counted a turn's
child and grandchild in the job and retained their processor time and job
peak commit after they exited. In a separate Python 3.12.10 run, each of
two stand-in turns held a Python child that committed 64 or 32 MiB and
alternated CPU work and sleep. A second command process showed four
processes across both turns, about 73% of one core and 173 MiB committed
including the tools. The live figures disappeared after the turns ended
and both result files kept their peaks.

Chrome 159.0.8154.113 on the same Windows build showed the same live
figures as a separate ``hammer status`` process in another stand-in run.
The header total and both agents' live figures disappeared when their
turns ended, and the finished turn showed the same recorded peak as
``hammer agent show``. The updated page help and tutorial rendered in
that browser.

In a WSL2 probe on Linux kernel 5.15.167.4, a Windows job counted
the WSL launchers. The Linux worker's one CPU second and 128 MiB
allocation were outside the job. Native Linux and macOS hammer runs
were not tested and have no load collector.

The page's 9000.42.2 panels
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Edge 159.0.4402.78 on Windows 11 showed the open limits with their
history and accepted one. It showed two outside-change notices beside a
pending question, and marking the question's notice seen left the
question pending. The Copies panel refused to make a copy until the Git
acknowledgement was ticked, then made one for the chosen pair only. These
checks used stand-in agents and invented data. Other browser engines and
accessibility tools were not checked for these panels.

Model names
~~~~~~~~~~~

hammer offers model names wherever one is chosen and fixes none. Where a
tool prints its models, the installed tool is asked; this is what each
printed on Windows 11:

============  ==========  =======================  ===============================
Tool          Version     Asked with               What it printed
============  ==========  =======================  ===============================
Codex         0.180.0     ``codex debug models``   JSON catalog of 11 models, 9
                                                   of them marked for its list.
                                                   hammer offers those 9 in
                                                   Codex's order.
Copilot       1.0.125     ``copilot help config``  35 quoted names under the
                                                   ``model`` setting; 32 on
                                                   1.0.129.
Antigravity   1.6.7       ``agy models``           23 lines, each a name, a tab
                                                   and a title.
Grok          1.0.122     ``grok models``          4 names in a bulleted list,
                                                   ``grok-4.7`` marked default.
Claude Code   2.1.358     nothing                  Its help names no command
                                                   that lists models.
============  ==========  =======================  ===============================

For Claude Code hammer offers eight full names: ``claude-fable-5-2``,
``claude-opus-5-6``, ``claude-sonnet-5-6``, ``claude-haiku-5-5``,
``claude-fable-5-1``, ``claude-opus-5-5``, ``claude-sonnet-5-5`` and
``claude-haiku-4-5``. ``tools/live_check.py --only alone`` ran each through
``hammer ask`` on 2.1.358: two turns in one session, the second recalling a
word from the first, and the tool reporting the model under the name that
was asked for. Claude Code's short names, such as ``opus``, are not
offered, because it reports the full name and hammer blocks a turn whose
reported model differs from the one asked for.

The same check ran on Copilot 1.0.125 for the Microsoft models it lists.
``mai-code-2`` and ``mai-code-2-flash`` each completed both turns and were
reported under the name asked for. ``mai-code-1.1-flash`` was refused by
Copilot before the turn ran, with "Model "mai-code-1.1-flash" is not
available", and hammer recorded the turn as failed with those words. So a
name a tool lists may still be one the account cannot use. hammer says so
under the lists in Roles and models, at the terminal's question and in
``hammer models``.

Where a tool is not installed or its command fails, hammer offers a short
list kept in ``providers.py`` and says which version it was read from:
three names for Codex, twenty for Copilot, eight for Antigravity and three
for Grok, each taken from the lists above.

Not observed: a turn on any listed name other than those named here and in
`Each tool alone and the tools together`_; what each command prints on
another version or for another account; and a tool's list on a machine
where the tool is not signed in.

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

For the documentation update, Chrome 159.0.8154.113 in headless mode on
Windows 11 with Python 3.13.12 displayed the chooser, tutorial, empty
campaign, blocked agent, pending requests and a SysQ reading in the
screenshots. These used invented data and the test suite's stand-in.
The controls were not exercised again for these captures.

In a separate run for the same update, the same Chrome, Python and
stand-in were used to press "How this works", read the edited help and
close the dialog, expand "Everything hammer sent" on a turn, and follow
each of the eight links at the top of the tutorial. The help and the
tutorial held the corrected sentences, the expanded turn showed its note
on the guide files, and each link reached its section. No AI tool ran.

The earlier checks below used a separate browser run.

``hammer view`` was driven in Chrome 159 on Windows 11 with Python 3.12.10,
against a campaign of three agents whose turns the suite's stand-in tool
ran while an engine watched: two agents on the stand-in's Copilot format and
one on its Codex format. The page was driven by a script that pressed its
controls and read what it showed. Each of the 76 checks below did what it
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

A third script started where a newcomer does, on the page ``hammer`` with no
command opens, and made 50 checks, each of which passed:

- **Choosing where to work.** The campaigns there were listed with their
  directory and agents, and the directory hammer was started in was offered
  with a name made from it. Folders were entered and left by name. A path
  that is no directory and a name hammer would refuse were each refused in
  words. The page pointed to the tutorial.
- **A new campaign.** Starting one turned the page into that campaign's
  page, and the list of folders then answered "not found". With no engine,
  the strip said so and gave the command; the first steps were listed, each
  marked to do, and were marked done as an engine started, an agent was
  added and input was queued.
- **The explanation.** It opened with the keyboard on its title, named the
  campaign's own commands, closed with Escape and returned the keyboard to
  the button that opened it.
- **Adding an agent.** A bad name was explained, the five roles were offered
  by title, the pair set field showed only for a peer role, the new agent
  was selected and announced, and a second agent of the same name was
  refused.
- **Sending and taking back.** Input sent with no engine said that it waits
  and where the command is. "Take this input back" returned its text to the
  box and removed it from the list. With other text already typed, the text
  taken back was added under it and nothing was lost.
- **The first turn.** Once an engine ran, the turn completed, its reply was
  marked by a bar, the first steps were gone, and a later blocked agent's
  strip explained Retry and Release. At a width of 400 pixels nothing
  scrolled sideways.

Two further scripts covered how a tool and a model are chosen. All five
tools were installed, so the lists on the page were the tools' own, except
Claude Code's, which prints none.

The first ran ``hammer start`` in a home with no configuration and made 29
checks, each of which passed. The terminal asked nothing and said that the
page asks. The form that adds an agent said that no tool and model were
chosen and asked for both, with no tool chosen beforehand and every
installed tool offered. Settings were then made from another terminal
while the form was open. A role given a tool was asked for the model alone
and offered that tool's list. A role given a model of its own was asked
for the tool alone. A tool that had a model was asked for none, and the
form showed the model. A model typed for one role's tool was gone when a
role on another tool was chosen. A pair set that is not defined was
refused in words while the form was being filled in. Adding with no tool,
and then with no model, was
refused in the form with the keyboard moved to the field. Choosing Grok,
then Copilot, then Claude Code brought each tool's list to the model field,
Copilot's with ``mai-code-2``, and Claude Code's with the sentence that the
names are hammer's own. What was typed survived the page's next poll, and
the whole form fitted a window of 1500 by 950. Adding the agent saved
``defaults.provider grok`` and ``models.grok grok-4.7`` and said so, and
the form then asked no more. The first turn, a real Grok 1.0.122 turn asked
for ``grok-4.7``, completed and replied, and Roles and models showed the
saved choice.

The second made 32 checks on Roles and models, against the stand-in
campaign, and each passed. No tool was asked for its models before the
panel opened, and each was asked once however often it opened. Until a
tool's list arrived its fields offered none. The lists
were Copilot's own with the three Microsoft models, Codex's without the
models it hides, Antigravity's, Grok's with its default marked, and for
Claude Code hammer's eight names, which the panel's note alone called
hammer's own. Each tool's default model field offered that tool's list. A
role's field offered the list of the tool the role would use and followed a
tool chosen and not yet saved, a changed default tool included. A listed
name and an unlisted one were both saved. Nothing scrolled sideways at
1500 by 950 or at 400% zoom.

A fourth script made 8 checks on the tutorial, and each passed: it opened
without the token, asked the server for nothing but itself, ran no script,
showed the version, each of its eight contents links reached its section,
and nothing scrolled sideways at 1500 or at 375 pixels. Captures of it in
the dark theme and with forced colors emulated were read by eye.

A fifth script made 11 checks on which turn's output is shown, against a
stand-in campaign of three turns whose last the tool gave up, and each
passed. The turn whose output was shown said so and offered no button, and
the other turns offered theirs. Pressing the button on the first turn
showed that turn's output under the notice of an older turn, moved the
keyboard to the output and exchanged the button and the sentence between
the turns, which held across refreshes and was undone by returning to the
newest turn. The strip at the top gave the blocked agent's reason with the
sentence the tool had written to standard error.

A sixth script made 52 checks on the right-hand column, against a stand-in
campaign with an agent of two turns, a blocked agent, an agent with no turn
and an agent whose name is 64 letters, and against a campaign with no
agent. Each passed. In a window of 1500 by 950 the output took all of the
column but 190 pixels. Its three choices were put away until "Options" was
pressed, and still worked. Steering showed the label of the text box and
the session's count on the heading's line, a text box one line high that
grew with what was typed and shrank when it was sent, Send, Save Note and
New Session on one line with 18 pixels between them, and nothing under the
buttons.

Each button's hint appeared under the pointer and under the keyboard, named
the command, stayed while the pointer was on it, stayed inside the window
and was the button's description for a screen reader. The pointer's coming
and going left the hint of the button the keyboard was on. Escape and a
press put a hint away, and it came back when the keyboard came back to the
button. At 400% zoom the whole hint of New Session was inside the window.

A button that was off could be reached with the keyboard, its hint said
why, and a press changed nothing and said why: with no agent, and for an
agent with no session. Save Note and Send did what they say, with hammer's
answer beside them. A blocked agent was retried from the strip and not
from this column. With the answer to that retry held back, the strip's
Retry and Release for that agent and the buttons under Steer were off, and
the retry was made once.

While a stand-in turn ran, "Stop turn 3" joined the buttons. The running
turn said where its output was while it was shown, and offered it instead
while an older turn's output was shown. When the turn ended by itself with
the keyboard on Stop, the keyboard moved to what was there. A second turn
was stopped with the button, which then left. Nothing scrolled sideways at
375 pixels or at 400% zoom with the 64-letter name on Send, and the text
box fitted its text after the window and the text size changed. Captures in
the dark theme and at 400% zoom were read by eye.

A seventh script made 37 checks on the texts of a turn, against a stand-in
campaign with an agent of two finished turns and a running one, and each
passed. Every turn's input had the button "Everything hammer sent", and a
reply had a button only when it was longer than its first lines, saying
how many characters the whole is. Pressing it showed the whole reply,
changed its words to "The first lines only" and its mark from closed to
open, and left the button where it was. Pressing it again, or the second
button at the end of the whole reply, brought the first lines back, and
from the second button the keyboard and the view returned to the first.
Enter and Space did the same as a press. A reply shown in full stayed so
across refreshes, after another agent was selected and the first came
back, and when a running turn ended and was drawn again.

The input's button opened on the command hammer ran, the directory it ran
in and the whole brief, with the sentence that hammer passes no skills
with a turn, and closed again. (hammer has since begun to give a
coordinator and a pair's members the skill of their role, and that sentence
is gone from the page; the check of requests below covers what replaced
it.) It worked while the turn ran. A request
that failed was said beside the button, which stayed closed and worked
when pressed again. A long queued input had the same button. Nothing
scrolled sideways at 375 pixels or at 400% zoom with the command and the
brief shown, and "How this works" described both buttons and named the
command that prints the same.

The page's part in what agents ask hammer for was driven in Chrome 159
against a campaign run by the stand-in tool, whose agents' replies were
scripted: 59 checks. The strip at the top listed each request that waited,
and its button opened the turn and put the keyboard in the request's card.
A long request was shown by its first lines and opened in full. A request
for an agent was approved and declined, and a question answered, each by
pointer and by keyboard, and the card then showed what became of it. What
was typed into a card stayed through a redraw of the page. A decision the
server refused was said in the card, and the keyboard was left where the
operator had moved it. The card offered the tool and model the new agent
would run on; choosing another tool emptied the model, and choosing the
first again brought it back. A campaign whose tools ask before they act
said so in the card and in the header. "Everything hammer sent" showed the
guide and the skill of the role as files the brief points to. With a limit
of 5 a message was held, the strip said so, and "Let the agents carry on"
delivered it. "Work" listed the tasks with their states and a pair's
round, and a pair's task ended when its reviewer agreed. Inputs hammer
queued were labelled as written by hammer. The picture hammer carries
appeared, 315 pixels square, only after input holding the word ``HAL`` by
itself was sent from the page, closed with its button and with Escape, and
changed nothing else. Nothing scrolled sideways at 375 pixels or at 400%
zoom, "How this works" explained requests, tasks and pairs, no script
error was logged, and no request left the machine.

The page's part in SysQ was driven in Chrome 159 against a campaign run
by the stand-in tool and set to ``suggest``, with scripted replies for
the agents and for SysQ: 23 checks. The strip named each reading that
waited and had a button for it, the header said "SysQ reads unclear
requests, and you decide", and hammer's own agent was listed as SysQ and
nowhere as ``sys-q``. The card of a request said why hammer could not
read it and how SysQ read it, showed the block as the agent wrote it,
had "Apply: treat it as SysQ read it" and "Keep as written" with the
commands that do the same, and led to the turn of SysQ that read it.
With SysQ selected, its turns showed what hammer sent it and what it
answered, "Send" was named for SysQ, was off and said why, the line of
the session's counts said "A fresh session at every turn", and a note
was saved to its ledger. Apply carried a request out as SysQ read it, Keep ended one as
it would have ended without SysQ, nothing of SysQ waited afterwards, and
no script error was logged.

These checks are a script run by hand with a browser driver that is not
part of the repository, so nothing repeats them when the page changes. The
suite holds only that the page carries the parts they exercise.

``hammer`` with no command was also run from the single file: ``python
hammer.pyz start --no-browser`` in a folder of its own, with Codex set as
the tool. Opened in Chrome, the page offered the directory the command was
started in; starting a campaign there turned the page into the campaign's
page with "Engine running", and the terminal said which campaign it was
running. The data folder was ``.hammer`` beside the file. No turn was
started in that run.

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
