# Plan 001, Increment 2: Turn engine

> **Archived: this increment is not current.** Its work was merged and
> released in hammer 9000.42.1; the status below was not updated. It is kept
> as the record of the engine's contract and of the two independent
> reviews. [How hammer works](../../../how-it-works.md) and the
> [architecture](../../../architecture.rst) describe the engine as it is, and
> [compatibility](../../../compatibility.rst) records what was observed.

**In progress.** Implemented on the `feat/build` branch; not reviewed or
landed. Depends on [Increment 1: Foundations](01-foundations.md). Enables
messages and pairs, which add what agents say to each other on top of the
engine that runs them.

## Objective

hammer runs one or more agents through successive turns in a campaign, keeps
a complete record of each turn, survives being stopped, and turns every
failure into a named state the operator can see and act on. No agent talks to
another yet: the operator supplies each agent's input.

## Observable behavior

1. The operator creates a campaign for a workspace directory and sets the
   tool, model and optional effort of each role.
2. The operator adds an agent with a name and a role and queues a brief for
   it.
3. The engine starts a turn for every agent that has queued input and no turn
   running, up to a concurrency limit. The first turn starts a session; later
   turns resume it.
4. When a turn ends, its command, raw output, error output and result are on
   record, and the agent's status and turn count are current.
5. A status command prints each agent's name, role, status, turn count and,
   when blocked, the reason.
6. The operator ends one running turn without ending the others.
7. The operator watches and steers the campaign from a page in a browser on
   the same machine, and sets each role's tool and model there.

The commands are `hammer config init|show|set|unset`,
`hammer campaign new|list|status`,
`hammer agent add|send|note|stop|retry|release|renew`, `hammer run` and
`hammer view`; `README.md` lists them.

## Contract

**Storage.** The hammer home is the `HAMMER_HOME` directory, or `~/.hammer`
when the variable is unset. A campaign is `campaigns/<id>/` under it. State
files are UTF-8 JSON with a `format` name and a `version` of 1, written to a
temporary file and renamed into place. hammer refuses, without changing it, a
state file whose format or version it does not recognize.

```text
<home>/config.toml                      the default tool, each tool's model, roles, pair sets, profiles
<home>/campaigns/<name>/
  campaign.json                         name, workspace, settings
  config.toml                           this campaign's own values (optional)
  engine.lock                           held while an engine runs this campaign
  agents/<agent>/
    agent.json                          name, role or profile, session, status, counts
    stop.json                           a request to end the running turn, removed when it ends
    inbox/<NNN>.md                      queued input, oldest first
    turns/<NNN>/
      input/<NNN>.md                    the queued input this turn took
      brief.md                          what this turn was given
      command.json                      the command, directory and environment overrides
      output.jsonl                      everything the tool printed
      stderr.txt
      result.json                       outcome, exit status, session, reply, model, times
```

Ordinals are three digits from `001`. A finished turn directory is never
written again.

**Roles, models and profiles.** The operator decided that the model is set
for each role, because on a machine with one tool the roles differ only in
their models. `config.toml` holds `[defaults] provider`, the tool a role
uses when it names none; a `[models]` table that names the model for each
tool; `[roles.<role>]` tables for `coordinator`, `coordinator-reviewer` and
`troubleshooter`; and `[pairs.<set>.writer]` and `[pairs.<set>.reviewer]`
tables for the peer writer and peer reviewer of a named pair set, of which
`default` always exists. Each role table may set `provider`, `model` and
`effort`. A role's tool is its own, else the default; its model is its own,
else the one set for its tool; with neither, the role is refused with both
places named. `[profiles.<name>]` tables remain for an agent with none of
the roles; a profile must name its `provider`.

The campaign file is read after the home file. Its default tool and its
model for a tool replace the home's; for a role or a member of a pair set it
replaces only the keys it sets; a profile defined in both is taken whole
from the campaign. An unknown key, role or tool, a missing `provider` in a
profile or an empty value fails with the file and key named. hammer ships no
model; `hammer config init` writes a file that lists every tool and role and
chooses nothing.

The files are read at the start of every turn. A changed model is asked for
in the same session. A changed tool starts a fresh session from the records,
as session renewal does. `hammer config set` and the browser view change a
file as text, keep its other lines, and write nothing unless the result
reads back as the old content plus the change.

**Turn input.** A turn consumes every item in the agent's inbox at the moment
it starts, in order. Its brief is those items under a short generated heading
that states the agent's name, the campaign and the turn number. The prompt
passed to the tool is one line naming the brief's absolute path. The tool is
granted access to the agent's directory where it documents a way to grant
one for that kind of turn; where it does not, the turn runs without the grant
and its command record says so.

**Outcomes.** Each turn ends with exactly one outcome:

| Outcome | Condition | Agent status after |
| --- | --- | --- |
| `completed` | The tool exited 0 and printed a result with exit status 0 | `idle`, or `queued` when input arrived meanwhile |
| `failed` | Any other exit, or no result record | `blocked`, with the exit status and the tool's error messages |
| `timed-out` | The turn exceeded the campaign's time limit; the engine ended the tool and its child processes | `blocked` |
| `interrupted` | The engine was stopped during the turn, or found a turn with no result, as after a crash | `blocked`, keeping any session the tool had already reported |
| `refused` | The command could not be built for the installed tool | `blocked`, with the launch error |

A blocked agent runs nothing until the operator retries or releases it. Retry
redelivers the input of the unfinished turn in a new turn, in the recorded
session or, when asked, in a new one. Release clears the block without
redelivering and leaves input queued since then in place. The engine never
retries by itself and never changes a model, effort or permission to make a
turn succeed. Stopping the engine ends the turns that are running as
`interrupted`.

**Recovery.** A turn's `result.json` decides the agent's state after it. The
engine writes the result first and derives the agent's state from it in one
step that can be repeated, so an engine that stops between the two loses
neither a block nor a session: the next engine applies the result. A stored
record of another format or version stops the engine and is left unchanged.

**One change at a time.** Every change to an agent's state file or inbox, by
the engine or by a command, is made while holding an operating-system lock
on a file in the agent's directory. An input's number comes from a count
kept in the agent's state that only rises, and an input is written whole
under another name and then put in place.

**Attestation.** The session identity recorded for an agent is the one the
tool reported. When a turn reports a session or a model different from the
one requested, the turn's outcome stands and the agent is `blocked` with both
values named. A completed turn that reports no session also blocks the
agent, because a later turn could not continue it. A tool that names no model
in its output, as Codex and Antigravity do, is compared on the session alone.

**Settings.** A campaign records its time limit per turn (default 120
minutes), its concurrency limit (default 4) and whether turns may use all
tools without confirmation (default no). An agent never has two turns running.

**One engine.** The engine holds an operating-system lock on `engine.guard`
for as long as it lives, and `engine.lock` records its process and host. A
second engine for the same campaign refuses to start and names the holder.
Because the lock ends with its process, a record left by an engine that died
on this host is replaced, and two engines that find it cannot both take the
campaign. A record from another host is reported and left, because a lock
taken on one machine is not always seen from another.

## Acceptance scenarios

Scenarios E1 to E10 run in the suite against a stand-in tool: a Python script
the tests register as a provider and run as a real child process, which can
answer, resume, fail, print nothing, hang or report a different model.

| ID | Scenario | Expected |
| --- | --- | --- |
| E1 | One agent, one queued brief | One `completed` turn with all five record files; the reported session is recorded |
| E2 | A second brief for the same agent | A second turn that resumes the same session; turn count 2 |
| E3 | The engine is stopped between turns and started again | The next turn resumes the same session |
| E4 | The tool exits nonzero, and separately prints no result | `failed`; agent `blocked` with the reason; retry delivers the same input in a new turn |
| E5 | The tool hangs beyond the time limit | `timed-out`; the tool and its children are no longer running |
| E6 | The engine is killed during a turn and started again | The turn is `interrupted`; nothing reruns until the operator retries |
| E7 | A second engine starts on a running campaign | It refuses and names the holder |
| E8 | The tool reports a model other than the one requested | Agent `blocked`, naming requested and reported models |
| E9 | Three agents with queued input and a concurrency limit of 2 | Never more than two turns at once, never two for one agent, all three finish |
| E10 | Malformed profiles and unrecognized state files | Refused with the file and key named; files unchanged |
| E11 | Two turns of one agent on live Copilot 1.0.125 | Both `completed`, same session; recorded in [compatibility](../../../compatibility.rst), not in the suite |
| E12 | The engine stops after recording a result and before the agent's state, for a failed and for a completed turn | The next engine applies the result: the block or the session is kept and no turn reruns |
| E13 | Senders queue input while a consumer takes it; a retry is cut short; a release follows a cut-short retry | Every number is used once, no input is lost or replaced, and a released input is not delivered |
| E14 | Two engines find a record left by a dead engine | Exactly one takes the campaign |
| E15 | The tool cannot be started, or the engine is stopped before the tool starts | The turn is `failed` or `interrupted` and no agent is left marked running |
| E16 | Roles on one tool with a model each; a model changed between turns; a role moved to another tool; a role with no model | Each turn asks for its role's model; the changed model is asked for in the same session; the moved role starts a fresh session; the turn of the role with no model is `refused` and its input kept |
| E17 | The configuration is changed from the command line and from the browser view, in files with comments and in files written in forms hammer does not edit | The value is set and every other line kept, or nothing is written and the reason is given |
| E18 | The operator stops one of the running turns | That turn is `interrupted` with the reason, its agent is blocked, and the other turns continue |
| E19 | The browser view is asked without its token, by another host or origin, or for a path | Refused; with the token it shows the campaign and its actions do what the commands do |

### Where each scenario is checked

| ID | Check | Result |
| --- | --- | --- |
| E1 | `tests/test_engine.py`: `TurnTests.test_one_queued_input_becomes_one_recorded_completed_turn` | Passes |
| E2 | `TurnTests.test_input_that_arrives_during_a_turn_gets_a_second_turn_in_the_same_session`, `test_a_turn_takes_everything_queued_in_order` | Passes |
| E3 | `TurnTests.test_a_new_engine_continues_the_session_an_earlier_one_started` | Passes |
| E4 | `FailureTests.test_a_failed_turn_blocks_the_agent_until_the_operator_retries`, `test_a_tool_that_prints_no_result_has_failed_even_when_it_exits_cleanly`, `test_a_released_agent_does_not_receive_its_unfinished_input_again` | Passes |
| E5 | `FailureTests.test_a_turn_beyond_its_time_limit_is_ended_with_everything_it_started` | Passes on Windows; other platforms unverified |
| E6 | `FailureTests.test_a_turn_left_running_by_a_killed_engine_is_interrupted_and_does_not_rerun`, `test_stopping_the_engine_ends_running_turns_as_interrupted` | Passes on Windows; other platforms unverified |
| E7 | `tests/test_engine.py`: `LockTests` | Passes |
| E8 | `FailureTests.test_a_reported_model_other_than_the_requested_one_blocks_the_agent`, `test_a_reported_session_other_than_the_requested_one_blocks_the_agent_and_is_recorded`, `test_a_completed_turn_that_reports_no_session_blocks_the_agent` | Passes |
| E9 | `TurnTests.test_no_more_turns_run_at_once_than_the_limit_and_never_two_for_one_agent` | Passes |
| E10 | `tests/test_store.py`: `ProfileTests`, `CampaignTests.test_a_state_file_of_another_format_or_version_is_refused_and_left_unchanged`, `test_a_setting_of_the_wrong_kind_is_refused_by_name_and_never_converted`, `AgentTests.test_an_agent_record_that_describes_another_agent_or_no_agent_is_refused`; `tests/test_engine.py`: `RecoveryTests.test_a_record_of_another_format_stops_the_engine_and_is_left_unchanged` | Passes |
| E11 | `hammer run` on live Copilot 1.0.125, and also on Codex 0.180.0 | Both turns `completed` in one session on each tool, and the second recalled the first |
| E12 | `tests/test_engine.py`: `RecoveryTests` | Passes |
| E13 | `tests/test_store.py`: `AgentTests.test_senders_and_a_consumer_working_at_once_never_share_a_number_or_lose_an_input`; `tests/test_engine.py`: `FailureTests.test_a_retry_cut_short_can_be_repeated_and_never_replaces_another_input`, `test_releasing_keeps_input_queued_since_and_drops_what_a_cut_short_retry_queued` | Passes |
| E14 | `LockTests.test_of_two_engines_that_find_a_dead_holder_only_one_takes_the_campaign` | Passes |
| E15 | `FailureTests.test_a_tool_that_cannot_be_started_fails_the_turn_instead_of_hanging_the_engine`, `test_stopping_the_engine_before_the_tool_starts_leaves_no_agent_marked_running` | Passes |
| E16 | `tests/test_roles.py`: `RoleTests`, `AgentRoleTests`, `RoleTurnTests` | Passes |
| E17 | `tests/test_roles.py`: `EditTests`, `RoleCommandTests`; `tests/test_view.py`: `SettingsTests` | Passes |
| E18 | `tests/test_view.py`: `ActionTests`; in Chrome, recorded in [compatibility](../../../compatibility.rst) | Passes |
| E19 | `tests/test_view.py`: `ProtectionTests`, `StateTests`, `ActionTests`, `CommandTests`; in Chrome, recorded in compatibility | Passes |

### Independent review

An agent on Codex 0.180.0 with the model `gpt-6.3-astra`, run through
`hammer run` against a snapshot of the first implementation, reported 24
findings and 13 gaps in the tests. Each finding was checked against the code
and all 24 were acted on. E12 to E15 come from that review. Two of its
recommendations were taken in a narrower form, for the reasons given:

- **Process containment on Windows.** The tool is now created suspended and
  placed in its job before it runs, which closes the gap the review found.
  When Windows refuses the job the turn still runs and its result says the
  tree was not held, where the review recommended refusing the launch: on a
  managed machine that refuses jobs, a refusal would make hammer unusable.
- **Reading output.** A turn's whole output is still read into memory when
  the turn ends. Reading it record by record waits for the commands that
  follow a running turn.

A second review by the same tool and model, run the same way against the
browser view, the roles and the engine as first committed, reported 17
findings on use and accessibility, 2 on what the documents say about
security, 21 defects and 7 suggestions. Each was checked against the code
and all 40 findings were acted on. The most serious were a stop that could
reach a turn other than the one shown, one text box shared by every agent,
a changed value that lost the comment after it, and an agent made before
the session's tool was recorded resuming another tool's session. Six of the
seven suggestions were built, one of them in part: the page has a larger
text button and leaves a single-pane layout and a high-contrast theme to
the browser and to Windows. The seventh, checking the page with Narrator
and NVDA, could not be done where the work was done, and
[compatibility](../../../compatibility.rst) records it as not observed.

## Uncertainties

- **Ending a tool and its children.** Settled on Windows: each turn's
  process is created suspended and placed in a job that ends every member
  when it is closed, so a time limit, a stop and an engine that dies all end
  the whole tree. Whether security software on a managed machine objects to
  a process created suspended is not known. On other
  platforms the process leads its own process group, which the engine ends on
  a time limit or a stop; a tool left by an engine that died is not ended
  there, and none of this has run on those platforms.
- **Whether managed policy on the target machine permits running all tools
  without confirmation** does not block this increment, which only passes the
  setting through. It is open decision 2 in the
  [overview](00-peer-runtime.md#open-operator-decisions).
- **Tools that do not name their model.** Codex and Antigravity output names
  no model, so the attestation rule can compare only the session for them.
  The turn's result records the model as unreported.
- **Resumed Codex turns** document no working-directory or extra-directory
  option on 0.180.0. The engine starts every tool in the campaign's
  workspace, which covers the first. Settled for the second by observation: a
  resumed Codex turn read its brief from the agent's directory without a
  grant.
- **Standard input.** Codex waits on standard input unless it is closed, so
  the engine closes it for every tool.
- **The hammer home location** is open decision 4 in the overview. The
  default above stands unless the operator chooses otherwise before landing.

## Exit criteria

E1 to E10 and E12 to E19 pass on Python 3.12 and on the newest interpreter
available, E11 is recorded, `README.md`, the architecture and compatibility pages describe the
engine as built, and the terms campaign, agent, turn, profile and outcome are
defined once in the architecture page.

## Proposed landing subject

`feat: run agents through recorded turns`
