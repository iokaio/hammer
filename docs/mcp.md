# Tools that agents use to reach hammer

Suppose you ask a coordinator to find a reviewer and give it a task.
The coordinator can reach hammer in two ways.

- **A request block** is text in the agent's final reply. hammer reads it
  after the turn has ended, so an agent that made a mistake hears of it only
  in a later turn.
- **A tool** is something the agent calls while it works. hammer answers at
  once. The agent can look up names before it asks, and correct a refused
  request in the same turn.

Both ways use the same checks. A new reviewer still needs your approval.
Once you approve, the coordinator can assign the work in a later turn.
hammer sets up its tools where the AI tool supports them. Otherwise the
agent uses request blocks.

The Model Context Protocol (MCP) lets an AI tool discover what another
program can do and call it for an answer. That program is called a
server. Here it is hammer itself, started by the AI tool as a child process.
It talks through standard input and output, opens no network port and needs
only the Python that already runs hammer.

## Turn them on or off

The tools are on unless you turn them off, for all five AI tools, with full
and with restricted access.

| To | Command | On the page |
| --- | --- | --- |
| Choose for a new campaign | `hammer campaign new NAME --agent-tools on` or `off` | "Agent tools", where you start the campaign |
| Change a campaign | `hammer campaign agent-tools NAME on` or `off` | "Agent tools" when opening the campaign or at the top of the page |
| See the choice | `hammer campaign show NAME` | the same place |

A change applies from each agent's next turn, even in a continued session.
With `off`, agents still make requests in their final replies: a
coordinator all six kinds, other agents the four they may use. Their
briefs and guides supply names and model suggestions.
Turning the tools on leaves agent access unchanged.

## What an agent can call

Every agent that gets the tools sees the same names. hammer checks
the caller's role on each call. In the table, italics mark optional
arguments. Use text for arguments unless the table specifies an array
or a positive integer. Only `text` may run to several lines.

| Tool | Arguments (*optional*) | What it does |
| --- | --- | --- |
| `list_models` | *tool* | Names the AI tools hammer accepts and the campaign's default tool and model. With `tool`, returns suggested models and their source, or says the tool is missing. An unknown tool gets the accepted names. |
| `show_campaign` | none | Shows the agents and pairs, the caller's tasks, every open limit, the questions it must answer and its requests that wait for you. |
| `add_agent` | name, role, *set*, *tool*, *model*, *text* | A coordinator asks you to add an agent. The tool and model are suggestions you can change. Use `text` to explain the job. An existing name or an unknown role is refused. |
| `assign_task` | task, text, one of to, pair or role, *parallel* | A coordinator gives the full brief in `text`. Use `to` for an agent, `pair` for a named pair set or `role` for the next free peer writer. Only `role` accepts `parallel`. |
| `report_task` | task, outcome, text, *open_limits*, *closed_limits*, *outside_changes* | Reports on a task the caller holds. The outcome is `done`, `failed` or `blocked`. The reviewer of a pair uses `agree` or `changes` in place of `done`. Use `open_limits` as an array of descriptions. Use `closed_limits` as an array of positive limit numbers on the report that completes a later task. |
| `ask_question` | text, *to*, *outside_changes* | Set `to` to another agent's name or `operator` for you. If omitted, the question goes to you unless a non-coordinator is asking and the campaign has exactly one coordinator. Then it goes to that coordinator. |
| `answer_question` | question, text | Gives the answer to the agent that asked. The positive integer identifies an unanswered question put to the caller. |
| `add_note` | text | Saves a nonempty note in the caller's ledger for fresh sessions. |
| `record_limit` | text, *task* | A coordinator records one open limit, tied to an existing task when given. |
| `disclose_outside_change` | text | Any agent tells the operator of one change outside the project and its scratch folder. `outside_changes` on `report_task` and `ask_question` is an array of such descriptions. The operator sees each as a notice until marked seen. |

The first two only look something up. The other tools make requests, each the
same as the [kind of request block](how-it-works.md#what-an-agent-may-ask-for)
with that purpose.

Agent, task and pair set names use lower-case letters and digits, with
single hyphens between words. The limit is 64 characters including the
hyphens. The name `sys-q` is reserved
for hammer's own agent. For `add_agent`, choose `coordinator`, `coordinator-reviewer`,
`troubleshooter`, `peer-writer` or `peer-reviewer` for the role. Only the
last two take a `set`. Omit it to use the pair set named `default`.

An agent cannot address work or a question to itself or SysQ. A task
report must name a task the caller currently holds and an outcome allowed
for that task. A new agent awaiting approval cannot receive work yet.

### Giving work to the next free writer

The coordinator can call `assign_task` once per task in the same turn.
These arguments put a task on the [shared list](how-to-use.md#shared-tasks).

```json
{"task":"check-index","role":"peer-writer","parallel":"yes","text":"Check links in index.md. Report broken links. Change no files."}
```

Only `peer-writer` is accepted for `role` in `assign_task`. A writer
reports directly to the coordinator. If the campaign has no peer writer,
the call says so and the task waits. New writers need approval. Use `"yes"` only
when the task can safely overlap all other marked work. Omit `parallel`
or use `"no"` to run alone among shared tasks. The shared list takes
writers based in the original workspace. Named pair assignments can
also go to pairs whose operator enabled a separate copy. Their turns
and `show_campaign` name the working directory. Ask the operator if you
need a copy or a join. Those actions are available on the page and
through the `hammer copy` commands. [Give pairs separate copies](how-to-use.md#give-pairs-separate-copies)

The assignment reserves its task name while waiting, open or silent.
`show_campaign` shows the giver the state, who has each task and why
shared tasks wait. An outstanding question can keep a writer busy after
it reports. The list gives the question number and who owes the answer.
Use `answer_question` for questions put to you. The
handoff costs one message when a writer is chosen. At the limit the
task waits without a writer. The engine starts a separate turn for
each task. The writer reports with `report_task` as usual.

### What it is told

| Answer | Meaning |
| --- | --- |
| `Request accepted for processing when this turn completes. Do not repeat it in your reply.` | It passed the checks. hammer carries it out when the turn completes. |
| `Request accepted. It will wait for the operator when this turn completes.` | It passed the checks. You will decide. |
| Acceptance followed by “The campaign has no peer writer yet.” | The shared task will wait for a writer. |
| Anything else from a request | Refused. The text says why and, where it can, what would be accepted. |

**Acceptance means the request is saved for the end of the turn.** hammer
acts only when the turn completes and the agent remains unblocked. If
the turn fails, runs out of time or is stopped, nothing comes of its
requests. Conditions may also have changed by then, so
hammer checks each request again and refuses it if it no longer fits. It
then tells the agent in its next turn, as with a block.

The [rules for request blocks](how-it-works.md#what-hammer-refuses-in-a-request)
also apply to calls. These checks matter when an agent retries.

- An unknown argument gets the list of accepted arguments. A wrong type
  gets the expected type. A required `text` must contain more than spaces.
- Repeating an accepted call with identical arguments returns the first
  answer. A second proposal for the same agent name, assignment of the
  same task, report on the same task or answer to the same question is
  otherwise refused in that turn.
- One turn allows 20 requests across both methods and 100 calls in all.
  Lookups, refusals and identical retries count only toward the call limit.
- hammer refuses calls once you ask to stop the turn, the turn ends or
  the engine stops. SysQ gets no agent tools.

A refused call makes no request, so SysQ is never asked about it.

If a turn ends with no request at all and its reply promises one, as in
"I'll add a reviewer", hammer
[asks the agent once](how-it-works.md#when-an-agent-promises-a-request) to
make it. An accepted call counts as a request. A refused one does not.

### One exchange

This is from a live run on Claude Code 2.1.358 with restricted access, as
`hammer agent show` prints it. The agent was told to use a wrong name first.
The text about where the list comes from is shortened.

```text
--- calls to hammer ---
Call 1, list_models
{"tool": "claude"}
claude: claude-fable-5-2, claude-opus-5-6, claude-sonnet-5-6, claude-haiku-5-5, [...]
Call 2, add_agent, refused, corrected by call 3
{"name": "Helper One", "role": "troubleshooter", "text": "Look at failures in the project."}
agent name 'Helper One' must be lower-case words joined by single hyphens, at most 64 characters
Call 3, add_agent, request 1
{"name": "helper-one", "role": "troubleshooter", "text": "Look at failures in the project."}
Request accepted. It will wait for the operator when this turn completes.
```

The turn then completed and request 1 waited for a decision.

```text
request 1, add an agent: add helper-one as troubleshooter
  waits for you: hammer request approve [...]
```

With a block, the agent would have learned about the name in its next turn.

## Read what an agent called

- On the page, open the agent's turn. Its heading counts the calls, and the
  opened turn shows each one with its arguments and its answer. A refused
  call says which later call corrected it, or that none did. hammer infers
  this from a later successful call to the same tool. It looks for a
  matching subject or a change to just one argument. Check the arguments
  if the agent made several similar requests.
- `hammer agent show CAMPAIGN AGENT` prints the same. `--turn N` chooses an
  earlier turn, and `--json` is for a script.
- A request made with a tool says so beside its number on the page.

The "Agent tools" line tells you what happened in that turn.

| It says | Meaning |
| --- | --- |
| `Given` | hammer offered the tools. On a completed turn this also means the server initialized. |
| `Given, but the AI tool never started hammer's server, ...` | The agent had request blocks only. |
| `Not given: ...` | hammer did not offer the tools, and says why. |

On disk, `calls.json` in the turn's folder holds the recorded calls in
order. Calls refused before hammer can record them, such as a call after
the turn ends or beyond the 100-call limit, do not appear. The file
`mcp.started` marks initialization.

## When each way is used

hammer chooses the instructions when it builds each turn's command.

1. SysQ gets no tools, and neither does a campaign with agent tools off.
2. The installed AI tool must document, in its own help, the options hammer
   needs. `hammer doctor` shows the result as "agent tools", for new and for
   resumed turns.
3. If hammer offers its tools, the brief names them and tells the agent
   to read `blocks.md` only if they are missing or do not answer.
   Otherwise the brief directs the agent to use request blocks.

On a successful turn hammer reads the accepted calls first, then any
blocks in the final reply. If an agent asks for the same thing both
ways, hammer makes one request of it.

## How hammer starts the server

The AI tool starts the server using the engine's own Python interpreter
and copy of hammer. The command takes this form.

```text
hammer mcp CAMPAIGN AGENT --turn N --home DIR
```

The engine supplies these values. At each call the server checks that the
engine is running, the agent is still on that turn and the command record
offered the tools. A server left over from a previous turn can still list
the tools but can no longer use them.

On Windows, the turn's load figures include the server when it runs inside
the tool's job.

### Where the definition goes

AI tools usually read their list of MCP servers from a file in your profile
or in the project. hammer does not touch either. It passes a definition with
the command of each turn, and the file, where one is needed, lies in hammer's
own records. This was chosen because nothing has to be removed afterwards,
the tools do not appear in your own sessions, and two agents running at once
in one project each get their own server. A file in the project would also
not have worked everywhere: in a new project, Copilot, Codex and Grok did not
load it.

| AI tool | How the definition is given | How restricted access lets hammer's tools through |
| --- | --- | --- |
| Codex | `--config mcp_servers.hammer={...}` | `default_tools_approval_mode='approve'` in that definition |
| Copilot | `--additional-mcp-config @FILE` | `--allow-tool=hammer` |
| Claude Code | `--mcp-config FILE` | `--allowedTools mcp__hammer` |
| Antigravity | `--add-dir` gives it the agent's folder in hammer's home, including the plugin under `.agents/plugins/hammer` | `--settings FILE` allows `mcp(hammer_hammer/*)` |
| Grok | `--agent FILE` | `--allow "MCPTool(hammer__*)"` |

Each allow rule names hammer's server alone. With restricted access the AI
tool's own rules still govern other actions. Those rules may already allow
other tools to run. hammer leaves your own MCP settings alone.

The AI tools can still keep their own history and caches.

- **Antigravity keeps a copy.** It writes the descriptions of hammer's tools
  to its own profile, in `.gemini/antigravity-cli/mcp/hammer_hammer`. The
  copy names no campaign. hammer neither writes nor removes it, and you can
  delete it.
- **Grok runs a slightly different agent.** The file that carries the
  definition replaces Grok's default agent. On 1.0.122 the instructions it
  then received lacked one paragraph on checking web pages in a browser and
  one tool for sending feedback, and had one more tool for waiting on
  commands.
- **A copy on Copilot.** Copilot can keep tool descriptions too. hammer asks
  it not to with `disableToolCache`, and no new copy was seen.

## What was observed

On Windows 11 with Python 3.12.10, each AI tool ran a first turn and
a second turn in the same session under each access setting.

| AI tool | Version | Model | Restricted access | Full access |
| --- | --- | --- | --- | --- |
| Codex | 0.180.0 | `gpt-6.3-astra` | worked | worked |
| Copilot | 1.0.125 | `claude-sonnet-5.5` | worked | worked |
| Claude Code | 2.1.358 | `claude-haiku-5-5` | worked | worked |
| Antigravity | 1.6.7 | `gemini-4-carbon-low` | worked | worked |
| Grok | 1.0.122 | `grok-4.7` | worked | worked |

"Worked" means that in the first turn the agent looked up models and
corrected a refused name. In the second it saved a note and asked a
question. Both the new agent and the question waited for the operator.

Separate trials with a test server showed why a call can go unanswered.

- **Codex** in a restricted, untrusted folder cancelled requests without
  the approval setting for hammer's server. The agent used blocks instead.
  In a timeout test, Codex stopped waiting for a call but the server still
  finished it. Check the turn's calls before repeating a request.
- **Copilot** waited 45 seconds for startup and 90 seconds for a call.
  A separate shell command still needed approval and was refused.
- **Claude Code** stops waiting for a server that takes longer than 30
  seconds to start. The turn went on without the tools. Once connected,
  it waited 90 seconds for a call.
- **Antigravity** waited through both the slow startup and the slow call.
- **Grok** ends the whole turn when something needs approval. In one trial,
  where a test server took 45 seconds to start, Grok called a tool by a
  wrong name, which needed approval, and the turn was cancelled. With
  hammer's own server, 17 restricted Grok turns of one check completed out of
  17, the same as with request blocks.

[Compatibility](compatibility.rst#agent-tools) has the runs. Other versions,
macOS and Linux, and a machine where a policy limits MCP servers have not
been tried.

## What the checks cover

hammer applies the same rules to calls and request blocks.

- The role of the agent whose turn it is decides what is allowed. A call
  cannot name another sender.
- No tool changes access, a limit, or another agent's AI tool or model. A
  new agent always waits for you, and you choose its tool and model when you
  approve it.
- Messages between agents count against the campaign's limit, as with
  blocks.

These checks cannot stop a program that runs as you. An agent with full
access can run commands. It could start `hammer mcp` itself for a turn that
is running, run `hammer request approve`, or edit hammer's files. Turning the
tools off does not change that, and neither do request blocks. With
restricted access the AI tool's own rules decide which commands run. See
[SECURITY.md](../SECURITY.md).

Anyone who can read the campaign files can read recorded arguments and
answers in plain text.

## When it does not work

Start with the turn's "Agent tools" line. If hammer could not offer
tools, the brief explains request blocks.

| What you see | What to do |
| --- | --- |
| `Not given: Agent tools are off for this campaign` | `hammer campaign agent-tools NAME on` |
| `Not given: ... does not document ...` | The installed AI tool lacks an option hammer needs. Run `hammer doctor`. Update the AI tool if you may, or go on with blocks. |
| `Given, but the AI tool never started hammer's server` | The AI tool refused or failed to start it. See below. |
| A call answered "being changed by another hammer process ... try again" | Another hammer command held the records for a moment. The agent is told to try again. |
| The engine says a turn's requests "could not be read" | It tries again before that agent's next turn, and when it next starts. The message names the cause. |
| A Grok turn ended as cancelled | It called something that needed your approval, which Grok does not survive in a turn without a person. Retry it, or turn agent tools off. |

On a locked-down machine, check whether local policy allows MCP servers
and programs started by other programs.

1. Run `hammer doctor`. "agent tools: new and resumed turns" means the AI
   tool documents what hammer needs. It does not show that a policy allows
   it.
2. Run one turn and read its "Agent tools" line.
3. If the server was never started, read `stderr.txt` and `output.jsonl` in
   the turn's folder, where an AI tool usually says what it refused.
4. If your policy permits it, test discovery from a terminal. Replace
   `CAMPAIGN` and `AGENT` with names from your campaign and `DIR` with
   the data folder printed by `hammer doctor`. Quote the path if it has
   spaces. Run the first line, then type the second and press Enter.
   It should answer with one line that lists ten tools. Press Ctrl+C to end
   it.

   ```text
   hammer mcp CAMPAIGN AGENT --turn 1 --home DIR
   {"jsonrpc":"2.0","id":1,"method":"tools/list"}
   ```

5. If your organization forbids MCP servers, turn agent tools off. Nothing
   else in hammer depends on them.
