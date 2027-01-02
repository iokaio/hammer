Architecture
============

hammer runs coordinated AI work with nothing but Python and an AI
command-line tool. It is its own runtime: it starts the agents, carries
what they ask of each other, keeps their records and replaces an agent's
session when it has aged. It does not use, call or require Orca, Node.js or
any package outside the Python standard library.

This page describes the modules and the design behind them.
`Compatibility <compatibility.rst>`_ owns what has been verified on which
versions; `how hammer works <how-it-works.md>`_ shows the same parts in
diagrams and `lists what is not built
<how-it-works.md#what-is-not-built>`_. The `plan
<archive/plans/001-peer-runtime/00-peer-runtime.md>`_ this design came from
is archived and no longer kept current.

The modules
-----------

``providers``
    Knows the AI tools hammer can look for and probes an installed one: its
    path, its version and which capabilities its own help text documents. A
    provider is ready for headless turns when it documents every capability a
    turn needs. A version number alone never decides support; the baseline
    version only tells the operator where an installation stands.

    It also says which model names to offer for a tool. Where the tool has
    a command that prints its models, that command is run and its own list
    is offered in its own order. Where it has none, or the command fails,
    a short list kept beside the provider is offered, with the version it
    was read from and the reason the tool's own list is not shown. These
    are suggestions for the operator to choose from. The coordinator's guide
    uses them for new agent requests. A turn asks for the model that was set,
    whatever it is.

``launch``
    Builds the command for one headless turn and reads what the turn printed.
    It refuses a turn if it cannot honor the chosen model, effort or access.
    Agent tools are optional. If their options are missing, the turn runs
    with request blocks and the command record says why.

``store``
    Keeps campaigns on disk. These six terms are used throughout:

    - A **campaign** is one body of work: a workspace directory the agents
      work in, settings, and a directory in the hammer home that holds
      everything the campaign knows.
    - An **agent** is one named participant in a campaign. It has a role or
      a profile, an inbox of queued input, the session its tool reported and
      a record of every turn.
    - A **role** is what an agent is in the working method: ``coordinator``,
      ``coordinator-reviewer``, ``troubleshooter``, ``peer-writer`` or
      ``peer-reviewer``. ``config.toml`` sets the tool, model and effort of
      each. A peer writer and a peer reviewer are set together as a named
      **pair set**, so that different pairs can use different models. A
      role decides what an agent's turns ask for and what the agent may ask
      hammer for: only a coordinator may ask for agents and give tasks, and
      it and a pair's members are given the skill of their role. One more role,
      ``sys-q``, belongs to hammer's own agent of the same name, which the
      page and the documents call SysQ; no agent of the operator's can have
      the name or the role.
    - A **profile** is the operator's named choice of tool, model and effort
      for an agent that has none of the roles.
    - A **turn** is one run of the agent's tool on queued input,
      from start to exit. The first turn starts a session and later turns
      resume it.
    - An **outcome** is how a turn ended: ``completed``, ``failed``,
      ``timed-out``, ``interrupted`` or ``refused``.

    A role's tool is its own, else the one under ``[defaults]``; its model
    is its own, else the one set for that tool under ``[models]``. Where
    neither is set the role is refused with both places named. A campaign's
    ``config.toml`` replaces, for a role, only the keys it sets. The files
    are read at the start of every turn.

    ``config.toml`` is the operator's file, so hammer changes it as text and
    keeps every other line. It then reads the result back and writes nothing
    unless the file says exactly what it said before plus the change and is
    still a configuration hammer accepts.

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

    On Windows, the wait loop samples the job's active process count,
    cumulative user and kernel CPU time, private commit of live members and
    the OS commit peak. The final sample is taken before the job handle is
    closed. Read failures leave figures unavailable and preserve the turn's
    outcome. Work delegated outside the job is outside its accounting.

``engine``
    Runs a campaign. For each agent with queued input and no turn running, up
    to the campaign's limit, it writes the input into a brief, builds the
    command through ``launch``, runs it through ``process`` and records the
    outcome. A turn that did not complete, or that reported a session or
    model other than the one requested, leaves the agent blocked with the
    reason until the operator retries or releases it. The engine never
    retries by itself and never changes a model, effort or permission.

    A running Windows turn publishes a disposable sample about every two
    seconds. It replaces that file once per publication attempt and skips
    a collision. A reader requires the current local engine guard, its
    instance identifier and a monotonic timestamp at most ten seconds old.
    The turn record keeps the OS memory peak, cumulative CPU time and the
    highest sampled count and rate.

    The engine reads access and the agent tools setting once for both the
    brief and the launch. Grok 1.0.122 ended a turn when a shell command
    needed approval. The provider records this behavior so every Grok
    brief with restricted access warns against shell commands, even
    in a continued session. SysQ always runs with restricted access
    and gets the warning on Grok along with its rule to take no action.

    A turn's result file is the authority on how the turn ended; the agent's
    state is derived from it by one step that can be repeated, so an engine
    stopped at any point loses neither a block nor a session. An
    operating-system lock held for the engine's lifetime allows one engine
    per campaign, and whether an engine is running is read from that lock
    and not from the record an engine that was killed leaves behind. The engine asks a tool about itself again whenever the
    tool did not answer or its executable file has changed.

    An engine can be limited to some of the campaign's agents and told when
    to end. ``hammer ask`` uses both: it starts turns for the one agent it
    asks and ends when the turn that took its input has a result, so input
    waiting for other agents is left queued.

    The engine ends one running turn when the operator asks, by a stop
    request written into the agent's directory, and records it as
    interrupted. A request names its turn, so one meant for a turn that has
    ended stops nothing. It also renews sessions; see `Session renewal`_. An agent
    whose role was moved to another tool starts a fresh session the same
    way, because one tool cannot continue another's session.

``mcp``
    Serves hammer's agent tools for one turn over standard input and
    output. It answers lookups, checks a request through ``requests`` and
    records the call and its answer. The engine carries out the request.

``requests``
    Checks requests from calls and from blocks tagged ``hammer-request``
    in the final reply. When the turn ends it records the requests, holds
    new agents and questions for the operator, adds notes to the sender's
    ledger and queues named work or records a shared task. It keeps the tasks, checks
    what each turn owed for them, passes a pair's reports between writer
    and reviewer, and holds messages between agents at the campaign's
    limit. It also writes the part of a brief that tells an agent how to
    ask, and what a coordinator should know of the campaign.

    Where a block's form is wrong, or a completed turn owed a report and
    made none, it does not refuse or remind at once. It records the
    request as ``deciding`` and queues for hammer's own agent, SysQ, what
    it found, what the sender may ask, the campaign's names and the whole
    reply. It reads SysQ's answer when SysQ's turn ends and takes it only
    under the checks `SysQ reads what the rules cannot`_ lists; otherwise
    the request ends as it would have without SysQ.

``records``
    Turns each tool's output records into readable events: what the agent
    said, which tool it called, what failed and how the turn ended. It reads
    a turn's output from a byte offset, so a running turn can be followed,
    and says whether more is waiting. Every record becomes at least one
    event: one it does not recognize, or cannot put into words, becomes an
    event that names its type, so no record hides the ones after it.

``view``
    Serves the operator one page in a browser on the same machine: every
    agent, every turn, the running turn's output, the controls that steer
    an agent, and the tool and model of each role, with the model names
    each tool offers in every field that takes one. It is a standard-library
    web server that listens on ``127.0.0.1`` only. The page is one file with
    its styles and script inside it and loads nothing from the network.

    The view keeps no state and the engine does not know of it. A button
    calls the function the matching command calls, so the engine sees a
    changed file either way. A stop, a retry or a release carries the turn
    the operator was looking at, and a change to the configuration carries
    the values the page showed; either is refused when the files have moved
    on since. The form that adds an agent asks for a tool and a model
    where the agent's role has none, and saves them with the agent. A
    choice that is already made is never replaced, and nothing is saved
    unless the agent can then be added. What the tool reported is kept apart from what was asked of
    it, and a turn with no readable result is never shown as running.
    Every request for data or for a change must
    carry a token made when the view starts; a request must name the view as
    its host; a change must come from the view's own page as JSON; and, for
    a campaign, no path is taken from a request.

    Started by ``hammer`` with no command, the view is bound to no campaign
    at first. It then lists the campaigns of the hammer home and, for
    choosing where a new campaign's agents work, the names of the folders
    inside one directory given as a whole path. It names folders only and
    reads no file. Choosing binds the view to one campaign for the rest of
    that run, and both requests are refused from then on. A view started
    for a campaign never has them.

    A new campaign defaults to full access, including one created by
    ``hammer ask``. This lets agents run commands and change files as the
    operator outside the workspace without confirmation and disables the
    Codex sandbox. ``hammer campaign new NAME --restricted`` leaves the
    tool's own rules in place for actions outside hammer's agent tools.
    The chooser shows the stored access of each
    existing campaign, treating an absent value as restricted. An explicit
    change on opening is written before the viewer starts the engine.
    The page's access control and ``hammer campaign allow-tools`` both
    use ``store.change_campaign``. The separate Agent tools control and
    ``hammer campaign agent-tools`` use the same function. No agent
    request can change either setting.

    A second page, the tutorial, is reading matter in one file. It runs no
    script, asks the server for nothing and says nothing of any campaign,
    so it is served without the token.

``cli``
    The commands. Each action of the page has a command, which a test
    enforces. The explicit forms name the campaign and the agent and ask
    nothing; the short forms take the campaign whose workspace is the
    current directory and the campaign's only agent, and refuse, listing
    the choices, when there are several. Only a first ``hammer ask`` asks
    anything, and only in a terminal; ``hammer`` with no command leaves its
    questions to the page. A command that is refused for want of a setting
    names the command that sets it.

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
    Reads and prints a plan status file for ``hammer status FILE`` and
    ``hammer monitor``. It is the earliest part of the program and knows
    nothing of campaigns.

``tools/build_pyz.py`` packs the package and its skills into one file that
runs with ``python hammer.pyz``. ``tools/sync_skills.py`` refreshes skills
copied unchanged from the peer skills project and records their source commit
and digests.

The design
----------

The sections below give the reasons for what the modules do. Each says
where the program stops short of the design: there is no console, and no
failed turn is given to a troubleshooter
automatically.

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

Agent tools for one turn
~~~~~~~~~~~~~~~~~~~~~~~~

The engine chooses how to ask on each turn, including a resumed one.
Agent tools default to ``on`` for all five providers, with full or
restricted access. A campaign can set ``agent_tools`` to ``off``.
Even with ``on``, the probe must find the options for that kind of turn.
SysQ gets no agent tools. See `Agent tools and MCP <mcp.md>`_ for the
versions checked and the operator's controls.

The AI tool starts ``hammer mcp CAMPAIGN AGENT --turn N --home DIR``.
``launch.server_command`` names the running Python interpreter, the same
archive or source tree and the absolute hammer home. The server needs
neither a working directory chosen by the client nor an inherited
``HAMMER_HOME``. It reads and writes one UTF-8 JSON-RPC message per line
and exits when input closes. It listens on no network port.

hammer supplies the definition for that turn without editing the AI
tool's installed configuration or the workspace. Files below are in the
turn's directory unless otherwise stated.

- Codex receives a TOML entry for ``mcp_servers.hammer`` through
  ``--config``. Approval applies to that entry alone.
- Copilot receives ``--additional-mcp-config @FILE`` naming ``mcp.json``
  and ``--allow-tool=hammer``. The entry disables the tool cache.
- Claude Code receives ``--mcp-config FILE`` naming ``mcp.json`` and
  ``--allowedTools mcp__hammer``.
- Antigravity reads ``plugin.json`` and ``mcp_config.json`` under
  ``.agents/plugins/hammer`` in the agent's directory, granted with
  ``--add-dir``. The turn's ``--settings`` file allows ``mcp(hammer_hammer/*)``.
  On settlement the engine removes the server definition only if it still
  matches the one for that turn.
- Grok receives the definition in the front matter of ``mcp.md`` through
  ``--agent FILE``, with ``--allow MCPTool(hammer__*)``.

``command.json`` records whether hammer offered its tools and the reason
if it did not. The server marks initialization in ``mcp.started``. If
the tools are missing or do not answer, the brief points to ``blocks.md``.
A turn without an offer uses the block guide from the start. A block in
the final reply has a ``hammer-request`` fence, ``key: value`` headers,
an empty line and free text. Writing a reply needs no shell approval.

One path for requests
~~~~~~~~~~~~~~~~~~~~~

The six kinds are ``add-agent``, ``assign``, ``report``, ``ask``, ``answer``
and ``note``. A coordinator may use all six and other campaign agents the
last four. The server maps each request tool to the same fields as its
block. Both ``stage`` and ``take`` use ``_evaluate``, which checks the
limit and calls ``_check`` with the sender's role and campaign state.

Each call takes the campaign requests lock and then the agent lock.
It checks that the engine is running, that this agent is running this
turn with tools offered, and that neither a stop request nor a result
exists. Before the first coordinator turn the engine collects the
installed tools' model lists in parallel outside the agent lock. The
server uses the offers in the command record when available. If it must
ask an AI tool, it releases both locks and checks the turn again on return.

``calls.json`` holds up to 100 calls and answers. An accepted request
is staged there until the turn ends. An identical retry gets the first
answer. A refused call gets its reason immediately and takes no place
among the 20 requests. It never goes to SysQ.

The engine writes the result under the agent lock, closing the turn to
further calls. Under the requests lock, ``take`` processes accepted calls
first and reply blocks second, only for a completed, unblocked turn.
It rechecks each request, records it once and counts reports from either
source. A block repeating a call refers to the same request. The turn's
``requests.json`` records the numbers in order and maps blocks to numbers
so the page can label each one. If the engine stops before writing that
file, recovery finds existing requests by sender, turn and index. An
unread result must be processed before that agent starts another turn.

What a request may do is narrow. Adding an agent, and a question put to the
operator, wait for the operator. A named task, a report, a question to another
agent and an answer are carried out by queueing input for the agent named,
exactly as ``hammer agent send`` would, and a note is added to the sender's
own ledger. No request changes what tools may do, another agent's tool or
model, or the message limit, and none stops, retries or releases a turn. Every input
queued because an agent asked counts against the campaign's limit, 30 by
default; at the limit such inputs wait until the operator lets the agents
carry on. Reading a turn's requests twice changes nothing, so an engine
stopped between recording a turn and reading its reply loses none.

Open limits are kept in one campaign file, ``limits.json``, each keyed by a
stable number. A report publishes its closures and its new limits together in
one write under the requests lock, and the operator's acceptance is one write
under the same lock, so an interruption leaves the old list or the new one,
never a mix. The request and its index identify each new record on replay, and
the closing request identifies a closure already made.
Closing a limit links the later assignment and the report that completed it.
Only operator actions can accept a limit, through the command or the page.
The coordinator's brief reads the current open records on every turn, with an
excerpt and a pointer to the full snapshot when there are more than ten. The
snapshot, ``open-limits.md``, is replaced atomically and refreshed at every
brief once it exists.

An outside-change disclosure on a report, question or standalone request
becomes a notice under that request's number. The page and command read it
without opening a turn. Marking it seen updates the original request under
the requests lock and keeps its delivery and answer state.

Each turn's records hold a ``scratch`` folder, made before the turn takes its
input and named in the brief. hammer keeps it with the turn and never deletes
it. ``hammer scratch list`` measures the ordinary files in every such folder
and reports agent, turn, path and bytes with a campaign total. It reads only,
follows no link or junction out of a folder and names anything it could not
measure. Turns made before scratch folders have none and are left out. The
size of a turn still running can change between two reads.

An assignment with ``role: peer-writer`` creates a waiting task in request
order. After scheduling queued input, a campaign engine uses free slots
to give each waiting task its own turn. Engines restricted to selected
agents make no new assignments. Only tasks explicitly marked
``parallel: yes`` can overlap other marked tasks. A failed turn or silence
keeps the writer and the restriction until resolution. Named work is
independent. The coordinator must check for workspace conflicts. The
shared list skips writers using a copy because its tasks run in the
original workspace.

Under the requests lock, then the writer's lock, the engine checks for
an empty inbox and reserves an input number. One atomic replacement of
``requests/state.json`` saves the assignment request, writer and input
number together with the message charge. The engine writes the task,
publishes that input and clears the handoff. Recovery finishes the same
handoff before taking or withdrawing input. The input number isolates
the task from later input, even on retry. Release and withdrawal also
record their intent before changing the writer, then close the task
and notify the giver. Withdrawing open or silent work requires an idle
writer, an empty inbox and a recorded reading of the latest reply.
At the message limit a waiting task stays unassigned. A held reminder
or answer for a shared assignment carries its request number so that
ending the task removes only its part of held input. An answer is tied
to the assignment only if the writer owed that task alone when asking.
Outstanding questions still prevent a handoff. The engine, operator
and coordinator see the same reasons for waiting. Earlier campaigns
need no conversion.

If another hammer process holds either lock for longer than 30 seconds, the
engine says so, starts no turn in that scan and tries again in the next.

A task owes a report. The engine checks this when the holder's turn ends:
a turn that ends with neither a report nor a question is reminded once,
and after another the task is marked silent and whoever gave it is told.
An agent with several such tasks gets one reminder that names them all,
and whoever gave several gets one notice.
A turn that did not complete while its agent held a task is reported to
whoever gave the task.

When a completed turn made no request, by tool or by block, and its
agent owes no report, ``requests.promise`` looks for a first-person
commitment in English. It favours missing a promise over spending a turn on a doubtful
match. The status stays neutral and no follow-up is queued while the
sender has a request in ``waiting``, ``deciding`` or ``suggested``, or
an unanswered question addressed to another agent. Otherwise a match
queues one counted input through ``_deliver``, tagged
``[hammer follow-up, turn N]``. A turn given that input cannot trigger
another follow-up. Only the agent can make the missing request. A turn
whose every tool call was refused made none. The check runs independently of SysQ and the campaign's decisions setting.

The turn's ``requests.json`` records the matched sentence in ``promise``
and whether the message was held at the limit in ``follow_up_held``.
If the follow-up elicits no request, ``follow_up_to`` identifies the
earlier turn. The engine, page and ``agent show`` share the no-request
status, including for replies the rule misses. In the turn JSON,
``request_status`` holds ``text`` and ``missed`` or is null. A missing
turn record, an unsuccessful turn, SysQ's own reply, a request or a
search for an owed report all leave it null.

SysQ reads what the rules cannot
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The rules above are exact, and an agent's request is sometimes almost
right: a header under another name, a task name with capitals, a report
in plain words. Refusing each costs the agent a turn and teaches the
operator nothing. Letting a model decide what was meant would give up
the property that makes the runtime safe to leave running: that hammer
does only what its rules allow.

hammer therefore keeps the decision and asks a model only for a reading.
Each campaign may have one agent of hammer's own, named ``sys-q`` and
called SysQ. It is added the first time it is needed. Its turns run like
any other agent's and are recorded the same way, so the operator can read
exactly what hammer sent it and what it answered. It differs in four
things: it runs in its own folder and not in the workspace, every turn
is a fresh session given one whole brief, it always has restricted
access, which leaves its tool's own rules in force, and it can make no
request of its own.

SysQ is asked in two cases only: a block whose form is wrong, and a
completed turn that owed a report and held neither a report nor a
question, where hammer would otherwise send its one reminder. A request
refused for what it asks (a kind the sender may not use, a taken name, a
task that is open, a question already answered) is refused as before and
never reaches SysQ. A malformed shared assignment is refused directly.
SysQ cannot supply a shared assignment or mark work for parallel execution.

SysQ answers with a fenced block tagged ``hammer-decision`` for each
request: its number, a verdict ``repair`` or ``none``, a reason, and for
``repair`` the request as it should have been written. hammer takes a
reading only if all of this holds:

- it passes every rule the sender's own request would have to pass;
- it is of the kind the sender wrote, or, where a report was owed, a
  report on that task or a question;
- every name in its headers is written in the sender's reply, except one
  hammer itself named;
- every line of its text is a whole line of the sender's reply. Part of a
  line does not pass: "done." is part of "It is not done."

A reading that fails any of these, a verdict ``none``, and a turn of
SysQ that did not complete all end the same way: the request is refused
with the reason hammer first found, or the agent is reminded, exactly as
if SysQ did not exist. SysQ can therefore make hammer do nothing that
the sender could not have asked for correctly, in the sender's own words.
The remaining risk is a reading that is well formed and wrong, such as a
report read as ``done`` where the agent meant something weaker. The last
two checks and the rule that doubt answers ``none`` narrow it, and the
setting below lets the operator remove it.

A campaign's ``decisions`` setting says what becomes of a reading that
passes. ``apply``, the default, carries it out, except that new work
waits for the operator, as a new agent and a question to the operator
always do. ``suggest`` holds every reading for the operator, who applies
it or keeps the request as written. ``off`` asks SysQ nothing. Only a
command changes the setting; the page shows it.

While a request waits for SysQ or for the operator, hammer holds back
the check of what that turn owed and its answer to the agent, so an
agent is never reminded of a report that is about to be read. Each step
can be repeated: the input for SysQ is queued once for each turn it
concerns, a reading is recorded before it is carried out, and a request
left between the two is finished when SysQ's turn is read again.

SysQ is not the troubleshooting designed for failed turns. The
``troubleshooter`` role exists and an agent with it is given work like any
other, but hammer gives no failed turn to one by itself. SysQ reads
requests and nothing else.

Because every prompt reaches an AI tool as a command-line argument, a prompt
is always a short single line that points to a brief file. Windows limits the
length of a command line and re-parses the arguments of ``.cmd`` shims; a
pointer avoids both.

Campaigns and records
~~~~~~~~~~~~~~~~~~~~~

A **campaign** is one body of coordinated work and the directory that holds
all of its state: the agents and the sessions each has had, every turn's
brief and captured output, the inboxes, and the requests and tasks with a
pair's reports and rounds. State files are JSON replaced whole; input,
briefs and the ledger are Markdown. The engine can stop at any point and resume the campaign
from that directory, because sessions are resumed by identity and nothing
essential lives in memory. The conversation itself stays in the AI tool's
own session store, so a saved identity continues a session only while the
tool still has that session's data.

Campaigns are kept in the hammer home, one folder of plain text files. By
default it is ``.hammer`` beside the program: next to ``hammer.pyz``, at the
top of a copy of the source folder, or beside the ``hammer`` package folder
copied alone. The program and its data are then one folder to copy to
another machine and one folder to remove, and hammer's records put nothing
in the user profile. A hammer installed into Python's own package folder
keeps it in ``~/.hammer``, and ``HAMMER_HOME`` names any other directory.
Skills can be installed elsewhere with ``hammer skills install``. With
copies off, hammer leaves the workspace to the agents. By default, they
work from the original directory, so a coordinator gives concurrent
writers different files.

Pair copies
~~~~~~~~~~~

``copies`` owns the opt-in Git worktrees. The operator can enable one set
or all current sets. Pair and integration worktrees and their records
live in the hammer home. With the operator's acknowledgement, Git
registers worktrees and creates branches in the repository's common Git
directory. The original branch, index and checkout stay under the
operator's control. The Git probe runs only when a copy operation or a
copied turn needs it.

Mode changes hold the campaign's request lock and affected agents' locks
in that order. Open work prevents a mode change. The creation record
precedes the Git command. If creation stops, an explicit retry can adopt
the matching clean worktree at its recorded commit or retry with an
unused path and branch. Ambiguous Git or filesystem remnants stay in
place. Before starting a copied turn, the engine checks the directory,
repository and branch. It records the working directory in the launch
record and renews a session that began in a different directory.

The operator joins commits with ``hammer copy join`` or the page. Merges
run in a dedicated integration worktree. Conflict resolution and the
project check run there under the operator's direction. The operator
takes the integration branch into their project. Removal checks for dirty
or untracked files, including ignored files, and for commits outside the
integration branch before asking Git to remove the worktree. The branch
and turn records are retained.

Pairs
~~~~~

A pair is a peer writer and a peer reviewer in one pair set. Given a task,
the writer does it and reports; the engine sends the task and the report to
the reviewer, who agrees, which ends the task, or asks for changes, which
returns it to the writer. After three rounds without agreement both of
their last statements go to whoever gave the task. Every reviewer's brief
asks them to question the task itself, including its failure paths and
missing tests. A question about a flawed brief goes to the task giver
through the existing question route. A blocked report ends the task and
goes directly to the giver. The skill
``hammer-pair`` carries the judgment: what a report must say, that the
reviewer judges the files and changes nothing, and that neither agrees to
end the rounds. The engine carries the mechanics: whose turn it is and how
many rounds the task has used.

The peer protocols ask for more, which hammer does not do: the two
record independent positions before seeing each other's, alternate as
driver through small observable checks, and claim completion only when
both assess every requirement against the final work.

On a machine with a single AI tool, the two members of a pair differ by model
rather than by tool. The operator sets the tool, model and effort of each
member in the pair set. hammer suggests model names and fixes none.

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
decisions and reasons, one line for every earlier turn with the opening
words of its input and reply and the path of its full record, and the
latest five turns in full. No model summarizes any of it.
The session the tool reports becomes the agent's session; earlier sessions
stay listed in the agent's record.

Every brief of a coordinator lists the agents and their states, the tasks
it gave and the requests that wait for the operator, and every brief of
another agent the tasks it holds and the questions put to it, so a fresh
session starts from the campaign as it is. An agent adds to its own ledger
with a request of kind ``note``. Renewal applies to any long-lived agent.

Console
~~~~~~~

The design gave the operator one console in the terminal: a conversation
with the coordinator, a status board of agents, pairs, turn counts and
generations, and a queue of questions waiting for the operator. It was to
be line-oriented, because Python's standard library has no full-screen
terminal library on Windows. It is not built. The browser view is where
the operator reads what an agent did, and where the requests and questions
that wait for the operator appear, each with the means to decide it;
``hammer request`` does the same in a terminal.

Skills
~~~~~~

Skills travel inside the package and are copied into place. A skill written
or adapted for hammer names only hammer commands. Two are written for
hammer: ``hammer-coordinator`` and ``hammer-pair`` say how an agent of
those roles works under it. At each turn the engine writes the skill of the
agent's role beside the agent's turns and the brief gives that file's
absolute path, so correct loading does not rest on a provider's skill
discovery, or on the skill being installed at all. Each ``SKILL.md`` stays under
15,000 characters, the point at which GitHub Copilot CLI starts to cut skills
from its prompt, with longer material in reference files.
