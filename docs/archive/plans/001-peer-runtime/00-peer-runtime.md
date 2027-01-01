# Plan 001: Peer runtime

> **Archived: this plan is not current.** It was written before and while
> hammer 9000.42.1 was built, and its statuses, open decisions and list of
> what is unverified stopped being updated at that release. It is kept for
> the reasons behind the design. For what hammer does read
> [How hammer works](../../../how-it-works.md), whose section
> [What is not built](../../../how-it-works.md#what-is-not-built) lists what
> remains of this plan; [compatibility](../../../compatibility.rst) records
> what was observed.

[Increment 1](01-foundations.md) is **Delivered**.
[Increment 2](02-turn-engine.md) is **In progress**: implemented, and
reviewed twice by an independent agent with each review's findings acted
on. Its exit criteria are met; the operator has not yet marked it
delivered. Session renewal for a single agent, from Increment 5, is
implemented with it. Requests between agents, tasks and pairs, from
Increment 3, and the coordinator's requests and skill, from Increment 4,
are implemented; what each still lacks is listed under
[Increments](#increments). Later increments are **Scoped**. This plan
authorizes no work by itself.

## Objective and scope

Make the working method of the peer skills available on a machine where only
Python and an already-installed AI command-line tool can be used. The operator
talks to one coordinator in hammer's console. The coordinator assigns planning
pairs and implementation pairs, each pair works by the peer protocols, and any
long-lived agent is replaced by a fresh successor before its context degrades.
The first target is GitHub Copilot CLI 1.0.125 with Python 3.12.10 on Windows.

- **In scope:** hammer as the complete runtime: starting agents, carrying
  their messages, keeping records, counting turns and compactions, replacing
  agents, and the operator's console. The skills that direct the agents,
  carried inside hammer and installed by it. GitHub Copilot CLI first; Claude
  Code, Codex, Grok and Antigravity where they are installed, current or
  slightly older. Python 3.12.10 through 3.14.5.
- **Excluded:** any dependence on Orca, Node.js or a package outside the
  Python standard library, on the target machine or in what hammer ships.
- **Excluded for now:** the supervised review workflow with four review seats,
  two adjudicators, repository binding and quality profiles. It was used once,
  in a trial, while pairs carried all the real work; see
  [open decisions](#open-operator-decisions).
- **Excluded:** AI tools' editor integrations, cloud agents and desktop apps.
  hammer drives command-line tools only.

## Why the design looks like this

The peer skills have been used here for two multi-day runs (ten days and two
and a half days) and several shorter ones, about a thousand worker tasks in
all. That use, not only the skill text, sets the requirements:

- **Shape.** The operator talks to a coordinator; the coordinator starts a
  host for each unit of work; the host starts exactly one companion in the same
  worktree. At most ten tasks were open at once, usually two or three pairs. A
  pair needed a median of 8 ping-pong turns, and as many as 27.
- **What the operator asks for.** Assign a pair to research or implement
  something, report how the pairs are progressing, move every pair to other
  models when a quota runs out, and switch the coordinator's model at its next
  succession.
- **Succession is routine, for every role.** Coordinator chains reached 8, 11
  and 18 generations; drivers reached 4 to 6. Every chain used 40 turns or 3
  compactions.
- **What failed.** Workers ended without reporting 157 times, and 139 workers
  were left with a question their coordinator never answered. Succession
  reminders depended on session hooks that failed or fired late: first
  generations ran to 198 turns before a handoff. Quotas and credits ran out
  mid-run on three tools. Long arguments and shell quoting on Windows pushed
  agents to pass briefs as files. Records ended up in machine-local storage
  outside the repository in every real run.

## Constraints

1. Standard library only; Python 3.12 is the floor.
2. Nothing hammer ships names or needs Orca, its command line, its
   orchestration skill, or a Node.js helper. A test enforces this for the
   package and its bundled skills.
3. Installation is a file copy: one archive or one folder, skills included.
4. Support is established by probing the installed tool. Nothing requested is
   silently dropped or substituted; a model, effort or permission the tool
   cannot honor stops the launch with the reason.
5. No fixed model list. Roles map to operator-defined profiles of tool, model
   and optional effort. hammer may suggest model names, a tool's own list
   where it prints one, but accepts any name and uses none the operator did
   not choose.
6. Agreement between agents recommends; it never authorizes. Changes to
   objectives, scope or architecture, and disagreements left after three
   rounds, go to the operator.

## Design decisions

These hold for the plan. [Architecture](../../../architecture.rst) describes the
resulting design.

- **The engine waits; agents take turns.** hammer runs each agent one headless
  turn at a time and resumes its session for the next. An agent that needs an
  answer records the question and ends its turn. This removes the two most
  common failures at their source: when a turn ends, the engine checks what
  that turn owed and acts on a gap immediately.
- **Requests are blocks in a reply.** An agent reaches the runtime by ending
  its reply with fenced blocks tagged `hammer-request`. The engine reads
  them when the turn ends, validates each, and records it as a file in the
  campaign directory. There is no server, and state survives a stopped
  engine. This replaces the first design, in which an agent ran `hammer`
  commands from its shell. A headless turn has nobody to approve a shell
  command: on Grok 1.0.122 a turn that tried `hammer` was given up by the
  tool with the stop reason `cancelled`, and a headless Copilot turn denies
  any tool use that no rule allows. A reply needs no permission, so the
  same request works on every tool whatever it may run.
- **A prompt is a pointer.** Every brief is a file; the command line carries
  one short line naming it.
- **The engine counts.** It starts every turn, so turn counts are exact, and
  it reads compactions from the tool's output. Succession needs no hook.
- **The engine carries mechanics; skills carry judgment.** Whose turn it is,
  which positions are frozen, how many rounds a disagreement has used and
  which generation owns a task are engine state, not things an agent must
  remember.
- **Campaign state lives in a hammer home outside repositories.** Adopting
  hammer adds nothing to a project and needs no ignore rule.
- **Skills are copied, sized and addressed.** Installation copies files and
  records digests. Each `SKILL.md` stays under 15,000 characters. Every brief
  names the skill file's absolute path.
- **Configuration is TOML, state is JSON, records are Markdown.** The standard
  library reads all three and needs to write only the last two.
- **The console is line-oriented.** Python has no full-screen terminal library
  on Windows.

## What the peer skills expect from a runtime

The peer skills hand their runtime work to Orca and to Node.js helpers. A
skill adapted for hammer replaces each such reference with hammer's own
facility and keeps the protocol.

| The peer skills rely on | hammer supplies |
| --- | --- |
| Workers launched with an agent, model and effort | Agent sessions the engine starts from a profile |
| Blocking ask and reply, send, `worker_done` | Request files written by `hammer` commands and delivered at the recipient's next turn |
| Run, Task and Dispatch identities | Campaign, unit, agent and turn identities |
| A runtime skill and its version-matched guide | One runtime guide printed by hammer itself |
| A live model catalog | Operator profiles, checked against the model each turn reports |
| Session hooks that count turns and compactions | Counting in the engine |
| Tab titles marking current and retired agents | Generations on the console's status board |
| Helper tools for configuration, record paths and succession state | The same functions inside hammer |
| A workflow directory in the checkout or in application storage | The campaign directory in the hammer home |

## Increments

The sequence is provisional; split, combine or reorder as the work teaches.

1. **[Foundations](01-foundations.md)** (Delivered). Interpreter check,
   provider probing, the turn command and reader for each of the five AI
   tools, the skill bundle and installer, the single-file build.
2. **[Turn engine](02-turn-engine.md)** (In progress). Campaigns, roles and
   their models, and one or more agents run through successive turns with
   durable records and explicit failure states. It also holds what the
   operator asked for while it was built: a browser view for watching and
   steering a campaign, stopping one turn, and a tool and model for each
   role (coordinator, coordinator reviewer, troubleshooter, and sets of peer
   writer and peer reviewer), set in a file, from the command line or in the
   view.
3. **Messages and pairs** (In progress). Built: requests in the reply and
   the guide every brief carries; delivery as queued input; the check of
   what each turn owed, with one reminder and then a notice to whoever gave
   the task; tasks; a pair as a writer and a reviewer whose reports the
   engine passes between them for up to three rounds, after which both
   positions go to whoever gave the task; a limit on the messages agents
   pass each other; and the skill `hammer-pair`. Proven by scripted agents
   and pairs in the suite, and live on each of the five tools, and with
   each agent on a different tool, for every kind of request, a pair's
   two rounds included. Still to build: a
   worktree for each pair, independent positions recorded before a pair
   sees each other's, and adapted `peer-review`, `peer-implementation` and
   `peer-plan` skills. Not yet run: a live pair of two models completing a
   task that changes files.
4. **Coordinator and console** (In progress). Built: the coordinator's
   requests for new agents, which wait for the operator; the skill
   `hammer-coordinator`, written for hammer; questions for the operator,
   answered on the page or with a command; the list of tasks; and the
   agents, tasks and waiting requests in every brief of a coordinator.
   Moving a role to another tool or model during a run was already built:
   the configuration is read at every turn. Still to build: the console.
5. **Session renewal** (In progress: built for a single agent). The operator
   has decided that the engine renews a session itself instead of asking the
   outgoing agent to hand over, and that a coordinator is renewed after 40
   turns or 3 compactions. Built: the limits, counting, the fresh session's
   context from the records, the ledger, `hammer agent renew` and
   `hammer agent note`, the list of an agent's sessions, the agent's own
   request for the ledger (kind `note`), and the status of agents, tasks
   and open questions in a coordinator's brief at every turn, so also in a
   fresh session. Still to build: a profile change at renewal, and sessions
   on the status board. The design:
   - A session cannot be made smaller from outside, so renewal means a fresh
     session. The agent keeps its name, role, mailbox and history in hammer;
     only the tool session underneath changes.
   - The engine assembles the fresh session's context from its own records:
     the original instructions verbatim, the operator's messages, every agent
     and pair with its status, open questions, and each turn's input and
     reply. No model summarizes these.
   - The agent records decisions and their reasons with a request of kind
     `note` during its normal turns. That ledger carries the reasoning that
     exists nowhere else.
   - Detail stays on disk. The fresh session is given the paths of the full
     turn records and reads them when it needs them.
   - The engine counts turns itself and reads compactions from the tool's
     output where the tool reports them; where it does not, the turn count
     alone decides. Reasoning the agent never recorded is the part that can
     still be lost.
6. **Other AI tools under the engine** (Scoped). The engine's live scenario
   repeated on Claude Code, Codex and Antigravity; a successful Grok turn;
   permission and extra-directory options exercised on each tool; models read
   from the tools that list them. Increment 1 already builds and reads their
   turns.

7. **Troubleshooting agent** (Scoped; proposed by the operator). When a turn
   fails, times out or ends without what it owed, the engine gives a
   troubleshooting agent the turn's record and asks for a diagnosis and a
   recommended next step, records the answer, and delivers it to the troubled
   agent as the input of a new turn. It needs only the engine, so it can
   follow Increment 2. Limits that keep it inside constraints 4 and 6:
   - It is off unless a campaign has an agent with the `troubleshooter` role,
     whose tool and model the configuration already sets.
   - It may advise and cause one retry per blocked turn. A second failure of
     the same turn goes to the operator.
   - It never changes a model, effort, permission or scope. A recommendation
     to change one is shown to the operator and waits.
   - A refused turn is not sent to it for a retry: the troubled agent cannot
     run, and the cause is configuration. The troubleshooter may only explain
     the refusal and name the profile change that would lift it.
   - A failure of the troubleshooter itself goes to the operator.

   Not built. What is built beside it is narrower and is not this
   increment: hammer's own agent, SysQ (named `sys-q`), is asked what an
   agent meant by a request that does not fit hammer's rules, or by a
   reply that owed a report and made none. hammer takes its answer only
   if it passes the rules an agent's own request passes, keeps the kind
   the agent wrote and uses only the agent's own names and lines, so it
   stays inside constraints 4 and 6 in the same way. It is never given a
   failed turn. [How hammer works](../../../how-it-works.md#when-hammer-cannot-read-a-request)
   describes it.

## Whole-plan acceptance outcomes

| ID | Outcome | How it is shown |
| --- | --- | --- |
| W1 | On a machine with only Python 3.12 or later, Git and Copilot CLI 1.0.125, copying one file installs hammer and its skills, and `doctor` reports it ready | Run on such a machine, with the commands and output retained |
| W2 | From the console, the operator has a coordinator assign a planning pair and an implementation pair, and each pair reaches joint completion with its positions, handoffs, checks and assessments on record | A live campaign on Copilot with two models; scripted equivalents in the suite |
| W3 | An agent at its threshold, or on request, is replaced by a successor that continues the task under the same decisions and limits; the console shows current and retired generations | Scripted in the suite; live for a coordinator and for a driver |
| W4 | A turn that ends without what it owed, fails, or exceeds its time limit becomes a visible state with its reason, and never a silent stall | Suite scenarios for each case |
| W5 | Stopping hammer and starting it again continues the campaign without repeating or losing a turn | Suite scenarios, including a stop in mid-turn |
| W6 | Nothing shipped depends on Orca or Node.js | `tests/test_independence.py` |
| W7 | The suite passes on Python 3.12.10 and 3.14.5 | Suite runs on both |

## Open operator decisions

Each states its effect and a recommendation. None blocks Increment 2 except
where noted.

1. **Operator surface.** Recommended: the operator works in hammer's console
   and every agent, the coordinator included, runs headless. The alternative,
   chatting with the coordinator in the AI tool's own interface while it calls
   hammer, keeps that interface's conveniences but puts counting and
   succession back on hooks and blocking waits. Affects Increments 4 and 5.
   Decided in part: the operator chose a browser view as the surface for
   watching agents and intervening, and it is built. The console stays
   line-oriented and is where the conversation with the coordinator will
   happen. Still open: whether the target machine lets a program listen on
   `127.0.0.1` and a browser open that address. Where it does not, every
   intervention exists as a command, and the terminal watchers and static
   report described in [how hammer works](../../../how-it-works.md#what-is-not-built)
   would be built.
2. **Permissions for headless turns.** A headless Copilot turn denies any tool
   use that no allow rule covers. Recommended: allow all tools inside a pair's
   worktree and deny pushing and publishing by rule, if the target machine's
   policy permits. Needed before Increment 3 runs real work; Increment 2 only
   passes the setting through.
3. **Supervised review workflow.** Recommended: leave the four-seat review and
   adjudication out of this plan and reconsider after Increment 5. Including
   it adds binding, quality profiles and six more roles.
4. **Hammer home.** Recommended: `~/.hammer`, overridden by `HAMMER_HOME`.
   Increment 2 is built on this recommendation; say so if you want another
   place before it lands.
5. **Facts about the target machine.** Whether Git is available for
   worktrees, which Copilot models are enabled, and whether policy allows
   `--allow-all-tools`. Affects decisions 2 and the profiles a campaign can
   use.

## Unverified

- Python 3.14.5 is not installed where hammer is developed.
- Copilot turns are verified on 1.0.125 only. Whether its JSON output reports
  compactions in headless mode is not yet observed; Increment 5 depends on it.
- The engine has run on Windows only. Ending a tool's process tree on Linux
  and macOS is written and has never run.
- No successful Grok turn has been observed: the account's usage balance
  was exhausted. Its reader follows Grok's own guide and a recorded refusal.
- No live turn on any tool has used the option that runs tools without
  confirmation, and no live turn has changed a file.
- Claude Code, Codex and Antigravity turns are verified on one version each;
  [compatibility](../../../compatibility.rst) names them.
- Linux and macOS.
- The browser view has shown the suite's stand-in tool and one real Codex
  turn, in Chrome on the development machine. How promptly the other tools
  write their records during a turn, and whether a tool accepts another
  model when it resumes a session, are not observed. The page has not been
  tried with a screen reader.
- A fresh session's first turn has completed only on the stand-in tool. On
  Codex one started and used its records, and the service refused the turn.

## Proposed commit subject

`feat: lay foundations for the peer runtime`
