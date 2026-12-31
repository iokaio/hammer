Architecture
============

hammer runs coordinated AI work with nothing but Python and an AI
command-line tool. It is its own runtime: it starts the agents, carries their
messages, keeps their records and replaces them when their context ages. It
does not use, call or require Orca, Node.js or any package outside the Python
standard library.

This page describes the parts that exist and the design of the parts still to
be built. `The plan <plans/001-peer-runtime/00-peer-runtime.md>`_ owns the
order of work and each increment's acceptance; `compatibility
<compatibility.rst>`_ owns what has been verified on which versions; `how
hammer works <how-it-works.md>`_ shows the built parts in diagrams.

What exists
-----------

``providers``
    Knows the AI tools hammer can look for and probes an installed one: its
    path, its version and which capabilities its own help text documents. A
    provider is ready for headless turns when it documents every capability a
    turn needs. A version number alone never decides support; the baseline
    version only tells the operator where an installation stands.

``launch``
    Builds the command for one headless turn and reads what the turn printed.
    A request that needs something the installed tool does not document is
    refused, never trimmed. It covers GitHub Copilot CLI, Claude Code, Codex,
    Antigravity and Grok. It does not run the command: starting the process,
    limiting its time and recording its output belong to the engine, which is
    not built.

``skills``
    Lists the skills carried in ``src/hammer/bundle``, checks that each would
    load on every supported provider, and copies them into a provider's skill
    directory. A manifest in the destination records the digest of every file
    hammer wrote there, so hammer replaces or removes only its own unmodified
    files and never follows or deletes a link.

``compat`` and ``entry``
    Check the interpreter before the rest of the program loads, so an old
    Python gets one clear sentence instead of a syntax error.

``plans``
    Reads and prints a plan status file. It is the earliest scaffold and will
    become the read model of the console.

``tools/build_pyz.py`` packs the package and its skills into one file that
runs with ``python hammer.pyz``. ``tools/sync_skills.py`` refreshes skills
copied unchanged from the peer skills project and records their source commit
and digests.

The runtime to be built
-----------------------

The design follows from how the peer skills were actually used over several
weeks of multi-day runs: an operator talks to one coordinator, the coordinator
assigns pairs of agents to units of work, each pair alternates between driving
and checking, and long-lived agents are replaced many times. Three failures
dominated those runs, and each one shapes a decision below: agents that ended
a turn without reporting, agents left waiting for an answer that never came,
and context-limit reminders that did not arrive in time.

Turns, not waiting agents
~~~~~~~~~~~~~~~~~~~~~~~~~

An agent is a session of an AI tool. hammer runs it one **turn** at a time: a
turn is one headless invocation that processes its input and exits. The first
turn starts the session; each later turn resumes it by the identity the tool
reported. Between turns the agent is not running at all.

hammer's engine is therefore the only thing that waits. An agent that needs an
answer records its question and ends its turn; when the answer exists, the
engine starts the agent's next turn with it. Nothing depends on an agent
staying alive, polling, or remembering to report: when a turn ends, the engine
inspects what the turn was required to produce and, if it is missing, says so
in the next turn or raises it to the operator. A stalled exchange is a
visible state, not a silence.

Requests are files
~~~~~~~~~~~~~~~~~~

During its turn an agent talks to the runtime by running ``hammer`` commands
from its shell: ask a question, answer one, send a message, hand over a
ping-pong turn, report completion, or, for a coordinator, start a pair. Each
command validates its input and writes a request file into the campaign
directory, then returns at once. There is no server, socket or background
service, so the commands work inside a sandboxed shell that can only write
files, and a campaign can be inspected with a text editor.

Because every prompt reaches an AI tool as a command-line argument, a prompt
is always a short single line that points to a brief file. Windows limits the
length of a command line and re-parses the arguments of ``.cmd`` shims; a
pointer avoids both.

Campaigns and records
~~~~~~~~~~~~~~~~~~~~~

A **campaign** is one body of coordinated work and the directory that holds
all of its state: the agents and their sessions, every turn's brief and
captured output, the mailboxes, the pairs' positions, handoffs and checks, and
the succession records. State files are JSON written atomically; briefs and
reports are Markdown. The engine can stop at any point and resume the campaign
from that directory, because sessions are resumed by identity and nothing
essential lives in memory.

Campaigns are kept in a hammer home directory outside any repository, so
adopting hammer adds no file to a project and needs no ignore rule. A pair
works in its own Git worktree; the coordinator stays in the main checkout.

Pairs
~~~~~

Planning and implementation use the peer protocols: a host and one fresh
companion record independent positions before seeing each other's, alternate
as driver through small observable checks, verify each other's claims, allow
at most three discussion rounds per disagreement and then raise it to the
operator, and claim completion only when both assess every requirement
against the final work. The skills carry that judgment; the engine carries the
mechanics the skills used to ask agents to remember, such as whose turn it is,
which positions are frozen and how many rounds a disagreement has used.

On a machine with a single AI tool, the two members of a pair differ by model
rather than by tool. Roles are assigned to operator-defined profiles of tool,
model and effort; hammer ships no model list.

Succession
~~~~~~~~~~

The engine starts every turn, so it counts turns exactly, and it reads context
compactions from the tool's own output. No hook has to fire. When an agent
reaches its thresholds, by default 40 turns or 3 compactions, or when the
operator asks, the engine has the agent bring its continuation record up to
date, starts a fresh session with that record and the retained original
instructions, has the successor confirm what it inherited, and retires the
predecessor. One session owns a task at a time, and the console shows which
generation is current and which are retired. Succession applies to any
long-lived agent: a coordinator, a driver or a companion.

Console
~~~~~~~

The operator works in one console: a conversation with the coordinator, a
status board of agents, pairs, turn counts and generations, and a queue of
questions waiting for the operator. It is line-oriented and uses only the
standard library, because Python has no full-screen terminal library on
Windows.

Skills
~~~~~~

Skills travel inside the package and are copied into place. A skill written
or adapted for hammer names only hammer commands. Every task brief also gives
the absolute path of the skill file the agent must follow, so correct loading
does not rest on a provider's skill discovery. Each ``SKILL.md`` stays under
15,000 characters, the point at which GitHub Copilot CLI starts to cut skills
from its prompt, with longer material in reference files.
