Architecture
============

hammer runs coordinated AI work with nothing but Python and an AI
command-line tool. It is meant to be its own runtime: to start the agents,
carry their messages, keep their records and replace them when their context
ages. Today it starts agents, keeps their records and replaces an agent's
session when it has aged. It does not use, call or require Orca, Node.js or
any package outside the Python standard library.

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
    Antigravity and Grok. It does not run the command; the engine does.

``store``
    Keeps campaigns on disk. These five terms are used throughout:

    - A **campaign** is one body of work: a workspace directory the agents
      work in, settings, and a directory in the hammer home that holds
      everything the campaign knows.
    - An **agent** is one named participant in a campaign. It has a profile,
      an inbox of queued input, the session its tool reported and a record of
      every turn.
    - A **profile** is the operator's named choice of AI tool for an agent,
      with an optional model and effort of its own. Without a model it uses
      the one set for its tool under ``[models]`` in ``config.toml``.
    - A **turn** is one run of the agent's tool on everything queued for it,
      from start to exit. The first turn starts a session and later turns
      resume it.
    - An **outcome** is how a turn ended: ``completed``, ``failed``,
      ``timed-out``, ``interrupted`` or ``refused``.

    State files are JSON that names its own format and version and is
    replaced whole. A file hammer does not recognize, or whose values are of
    the wrong kind, is refused and left unchanged; a stored value is never
    converted to make it fit.

    Two hammer processes never change one agent's files at once. Every
    change is made while holding an operating-system lock on a file in the
    agent's directory, which ends with the process that took it. An input's
    number comes from a count that only rises, and an input is put in the
    inbox whole, so no input is lost, repeated or read in part.

``process``
    Runs one tool process to its end, its time limit or a stop, and ends
    everything that process started. On Windows the process is created
    suspended, placed in a job that ends every member when it is closed, and
    then let run, which also covers an engine that dies. When Windows refuses
    the job the process still runs and the result records that its tree was
    not held. Elsewhere the process leads its own process group.

``engine``
    Runs a campaign. For each agent with queued input and no turn running, up
    to the campaign's limit, it writes the input into a brief, builds the
    command through ``launch``, runs it through ``process`` and records the
    outcome. A turn that did not complete, or that reported a session or
    model other than the one requested, leaves the agent blocked with the
    reason until the operator retries or releases it. The engine never
    retries by itself and never changes a model, effort or permission.

    A turn's result file is the authority on how the turn ended; the agent's
    state is derived from it by one step that can be repeated, so an engine
    stopped at any point loses neither a block nor a session. An
    operating-system lock held for the engine's lifetime allows one engine
    per campaign. The engine asks a tool about itself again whenever the
    tool did not answer or its executable file has changed.

    The engine also renews sessions; see `Session renewal`_.

``skills``
    Lists the skills carried in ``src/hammer/bundle``, checks that each would
    load on every supported provider, and copies them into a provider's skill
    directory. A manifest in the destination records the digest of every file
    hammer wrote there, so hammer replaces or removes only its own unmodified
    files and never follows or deletes a link, at the top of a skill or
    inside it. A replacement is written beside the old copy and checked
    before the old copy is moved aside, so a failure leaves the old copy.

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

Of the sections below, turns, campaigns, records and session renewal for a
single agent exist as described under ``engine`` and ``store``. Requests
between agents, pairs and the console do not.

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

Session renewal
~~~~~~~~~~~~~~~

The peer skills replace an aged agent by succession: the outgoing agent
writes a handover and a successor confirms it. hammer does not ask the
outgoing agent for anything. A session cannot be made smaller from outside,
so the engine starts a fresh session and assembles its context from its own
records, and the agent keeps its name, profile, inbox and history.

The engine starts every turn, so it counts turns exactly, and it counts the
compactions a tool reports in its output. No hook has to fire. When a session
reaches the campaign's limits, by default 40 turns or 3 compactions, or when
the operator asks, the agent's next turn runs in a new session whose brief
holds the original instructions word for word, the ledger of recorded
decisions and reasons, one line for every earlier turn with the path of its
full record, and the latest turns in full. No model summarizes any of it.
The session the tool reports becomes the agent's session; earlier sessions
stay listed in the agent's record.

This exists for a single agent. A coordinator's fresh session must also
carry the operator's messages, the status of every agent and pair and the
open questions, which come with messages and pairs, as does the command by
which an agent adds to its own ledger. Renewal applies to any long-lived
agent: a coordinator, a driver or a companion.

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
