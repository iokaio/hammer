# Plan 001, Increment 2: Turn engine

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

1. The operator creates a campaign for a workspace directory and defines
   profiles of tool, model and optional effort.
2. The operator adds an agent with a name and profile and queues a brief for
   it.
3. The engine starts a turn for every agent that has queued input and no turn
   running, up to a concurrency limit. The first turn starts a session; later
   turns resume it.
4. When a turn ends, its command, raw output, error output and result are on
   record, and the agent's status and turn count are current.
5. A status command prints each agent's name, profile, status, turn count and,
   when blocked, the reason.

The commands are `hammer config init|show`, `hammer campaign new|list|status`,
`hammer agent add|send|retry|release` and `hammer run`; `README.md` lists
them.

## Contract

**Storage.** The hammer home is the `HAMMER_HOME` directory, or `~/.hammer`
when the variable is unset. A campaign is `campaigns/<id>/` under it. State
files are UTF-8 JSON with a `format` name and a `version` of 1, written to a
temporary file and renamed into place. hammer refuses, without changing it, a
state file whose format or version it does not recognize.

```text
<home>/config.toml                      each tool's model, and profiles (optional)
<home>/campaigns/<name>/
  campaign.json                         name, workspace, settings
  config.toml                           this campaign's models and profiles (optional)
  engine.lock                           held while an engine runs this campaign
  agents/<agent>/
    agent.json                          name, profile as requested, session, status, counts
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

**Models and profiles.** `config.toml` holds a `[models]` table that names
the model for each tool, and `[profiles.<name>]` tables with `provider` and
optional `model` and `effort`. A profile without a model uses the one set for
its tool; with neither, the profile is refused with both places named. The
campaign file is read after the home file: its model for a tool replaces the
home's, and a profile defined in both is taken whole from the campaign. An
unknown key, an unknown tool, a missing `provider` or an empty value fails
with the file and key named. hammer ships no model and no profile;
`hammer config init` writes a file that lists every tool and chooses nothing.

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
| `interrupted` | The engine found the turn recorded as running with no live process, as after a crash | `blocked` |
| `refused` | The command could not be built for the installed tool | `blocked`, with the launch error |

A blocked agent runs nothing until the operator retries or releases it. Retry
redelivers the input of the unfinished turn in a new turn, in the recorded
session or, when asked, in a new one. Release clears the block without
redelivering. The engine never retries by itself and never changes a model,
effort or permission to make a turn succeed. Stopping the engine ends the
turns that are running as `interrupted`.

**Attestation.** The session identity recorded for an agent is the one the
tool reported. When a turn reports a session or a model different from the
one requested, the turn's outcome stands and the agent is `blocked` with both
values named. A completed turn that reports no session also blocks the
agent, because a later turn could not continue it. A tool that names no model
in its output, as Codex and Antigravity do, is compared on the session alone.

**Settings.** A campaign records its time limit per turn (default 120
minutes), its concurrency limit (default 4) and whether turns may use all
tools without confirmation (default no). An agent never has two turns running.

**One engine.** `engine.lock` records the process and host. A second engine
for the same campaign refuses to start and names the holder. A lock whose
process is no longer running on the same host is replaced; a lock from
another host is reported and left.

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
| E11 | Two turns of one agent on live Copilot 1.0.125 | Both `completed`, same session; recorded in [compatibility](../../compatibility.rst), not in the suite |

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
| E8 | `FailureTests.test_a_reported_model_other_than_the_requested_one_blocks_the_agent`, `test_a_completed_turn_that_reports_no_session_blocks_the_agent` | Passes |
| E9 | `TurnTests.test_no_more_turns_run_at_once_than_the_limit_and_never_two_for_one_agent` | Passes |
| E10 | `tests/test_store.py`: `ProfileTests`, `CampaignTests.test_a_state_file_of_another_format_or_version_is_refused_and_left_unchanged` | Passes |
| E11 | `hammer run` on live Copilot 1.0.125, and also on Codex 0.180.0 | Both turns `completed` in one session on each tool, and the second recalled the first |

## Uncertainties

- **Ending a tool and its children.** Settled on Windows: each turn's
  process is placed in a job that ends every member when it is closed, so a
  time limit, a stop and an engine that dies all end the whole tree. On other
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

E1 to E10 pass on Python 3.12 and on the newest interpreter available, E11 is
recorded, `README.md`, the architecture and compatibility pages describe the
engine as built, and the terms campaign, agent, turn, profile and outcome are
defined once in the architecture page.

## Proposed landing subject

`feat: run agents through recorded turns`
