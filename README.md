# Hammer Agent Layer (HAL 9000.42.2)

hammer runs AI command-line tools as a team. Give a coordinator a goal,
approve the agents it requests, and follow their work in a browser or
terminal. Each agent works in turns. You can read the input, tool output
and reply for each turn, send more instructions, or stop a turn.

You need Python 3.12 or later and at least one installed, signed-in tool
such as GitHub Copilot CLI, Claude Code, Codex, Antigravity or Grok.
hammer uses only the Python standard library and runs independently of
Orca and Node.js.

**New campaigns start with full access.** Agents can run commands and
change or delete files anywhere your account can, including outside the
project, without asking. Codex runs without its sandbox. To keep each
tool's permission rules, choose **Restricted** before starting the campaign
or use `hammer campaign new NAME --restricted` before your first `hammer ask`.
Read [what the access settings allow](SECURITY.md#what-hammer-protects-and-what-it-does-not)
before giving agents work.

## Start here

1. Download `hammer.pyz` from [hammer.ioka.io](https://hammer.ioka.io) or
   the [latest release](https://github.com/iokaio/hammer/releases/latest).
   For a source build, run `python tools/build_pyz.py` from the repository
   root and use `dist/hammer.pyz`.
2. Put the file in its own folder outside your project. The default data
   folder, `.hammer`, sits beside the file. Run the file from a terminal,
   giving its path if the terminal is open elsewhere.

   ```powershell
   python C:\tools\hammer\hammer.pyz
   ```

3. In the browser, choose the directory where the agents will work and
   check **Agent access** before you start the campaign. Under **Agents**,
   add a coordinator. Choose a tool and model if prompted. Select the
   coordinator and send a small task under **Steer**, such as
   “Read README.md and tell me how to run the tests. Change no files.”
4. Watch **Tool output** and read the reply under **Turns**. Open
   **Tutorial** for a guided first project. Press Ctrl+C in the terminal
   to stop hammer. Run it again to reopen a campaign.

On Windows, the page and `hammer status` show the load from running turns.
Open a finished turn or run `hammer agent show` to see its recorded peak.

The examples below use `hammer` for the command that runs the file.
[How to use hammer](docs/how-to-use.md#before-you-start) shows how to
define that shortcut, run from source and
[find or move your data](docs/how-to-use.md#where-everything-is-kept).
For a machine without a browser, follow the
[terminal walkthrough](docs/how-to-use.md#in-the-terminal-hammer-ask).

## What works today

- A coordinator can assign work to an agent, a writer and reviewer pair,
  or the next available peer writer. You approve new agents, answer
  questions and decide when to continue after the message limit.
- Agents can use [hammer's tools](docs/mcp.md) during a turn or put
  requests in their final reply. hammer acts after a successful turn.
  Its own agent, SysQ, can help [interpret unclear requests](docs/how-it-works.md#when-hammer-cannot-read-a-request).
- Writers, reviewers and coordinators can record [open limits](docs/how-to-use.md#open-limits).
  They stay visible until a later task closes them or you accept them.
- Each turn has a scratch folder. [Outside-change notices](docs/how-to-use.md#outside-change-notices)
  stay in view until you mark them seen.
- hammer records turns, blocks an agent after a failed turn and can start
  a fresh session from the records.
  [Recovery instructions](docs/how-to-use.md#carry-on-after-an-interruption)
  cover restarting the engine, retrying input and releasing an agent.

Agents share the campaign workspace by default. Give concurrent tasks
separate files there. With Git, you can give each pair its own worktree
under the hammer home and join their commits in a separate checkout.
See [pair copies](docs/how-to-use.md#give-pairs-separate-copies).
One writer and reviewer pair on two models has
[changed a real project through hammer](docs/compatibility.rst#a-pair-that-changed-a-real-project).
Its agents reported passing tests. An independent review of the changes
then found two defects and two gaps in the tests.

The [compatibility record](docs/compatibility.rst) lists the Windows 11
checks on Python 3.12.10 and 3.13.12, tool versions, live trials and gaps.
Python 3.14 and Linux are unverified.
[macOS is experimental](docs/how-to-use.md#on-a-mac-experimental).
See [how hammer works](docs/how-it-works.md) for the turn sequence,
[what is missing](docs/how-it-works.md#what-is-not-built) and the
[architecture](docs/architecture.rst) for the design.

## Run agents

In a terminal, run `hammer doctor` to check the installed tools. To try
one turn in a project, open a terminal there and run these commands in a
directory without an existing campaign.

```sh
hammer campaign new demo --restricted
hammer ask "Read README.md and summarise this project. Change no files."
hammer show
```

On first use in a terminal, `ask` prompts for missing tool and model
settings and adds the coordinator `lead` to the empty campaign. For
scripts, [set the tool and model first](docs/how-to-use.md#2-say-which-tool-and-model-each-role-uses)
and name the agent and campaign explicitly.

You can set different models for different roles in `config.toml`.
Replace these examples with names your tool accepts. Use `hammer models copilot`
to see suggestions for Copilot. The corresponding settings are also
available under **Roles and models** on the page.

```toml
[defaults]
provider = "copilot"

[models]
copilot = "the-model-name"

[roles.coordinator]
model = "a-larger-model"

[pairs.default.writer]
model = "a-fast-model"

[pairs.default.reviewer]
model = "a-careful-model"
```

A role can set its own tool, model and effort.
[Role settings](docs/how-it-works.md#which-tool-and-model-each-role-uses)
explain which values apply to the next turn.

## Let agents work together

In the same campaign, add a second agent and give the coordinator a task
for it. Run the whole campaign so that both agents can take turns.

```sh
hammer agent add demo checker --role coordinator-reviewer
hammer agent send demo lead "Give checker a task named read-readme. Ask it to read README.md and report how to run the tests. Change no files."
hammer run demo
hammer task list demo
hammer request list demo
```

Use [the walkthrough](docs/how-to-use.md#7-let-agents-work-together)
to follow a request through approval, assignment and reporting, or
[manage a list of shared tasks](docs/how-to-use.md#shared-tasks).

## Commands

`hammer --help` lists the commands, the short way and the order of a first
run, the words hammer uses, and what a script needs to know.
`hammer COMMAND --help` and `hammer COMMAND ACTION --help` explain each one.

The short forms use the campaign for your current directory and its only
non-system agent when those choices are unambiguous. To choose a campaign,
use `--campaign NAME` on the short agent commands. For `status`, `run` and
`view`, supply the name as a positional argument. In these lists brackets
mark optional arguments and a vertical bar separates alternatives.

```sh
hammer                                         # open hammer in your browser; the same as hammer start
hammer start [--port N] [--no-browser]
hammer ask TEXT [--to AGENT]                   # give input, run the turn, print the reply; or --file PATH
hammer send TEXT [--to AGENT]                  # queue input, or use --file PATH
hammer show [AGENT] [--turn N] [--sent] [--output] [--list] [--ledger] [--json]
hammer status [NAME] [--json]                  # a campaign's agents, running-turn load and engine state
hammer withdraw [AGENT] [--input N]            # take queued input back
hammer stop [AGENT] [--turn N]
hammer retry [AGENT] [--new-session] [--turn N]
hammer release [AGENT] [--turn N]
hammer renew [AGENT]
hammer note TEXT [--to AGENT]                  # or --file PATH
hammer run [NAME] [--watch] [--view] [--port N] [--no-browser]
hammer view [NAME] [--port N] [--no-browser]
```

For [scripts](docs/how-to-use.md#for-scripts-and-for-agents-that-drive-hammer),
use explicit names. With `show`, choose a single turn, `--list` or
`--ledger`. Use `--output` only for a single turn without `--json`.
The `mcp` command is normally started by the AI tool.

```sh
hammer doctor                                  # where the data is; Python, AI tools and skills
hammer providers [--probe]                     # list AI tools; --probe runs each one
hammer models [TOOL] [--json]                  # model names to choose from, as each tool lists them
hammer skills list                             # skills carried in this copy
hammer skills install [NAME ...] --provider copilot [--scope project]
hammer skills verify --provider copilot
hammer skills uninstall [NAME ...] --provider copilot
hammer config init                             # write a config.toml to fill in; config set does this too
hammer config show [CAMPAIGN]                  # the tool and model each role uses
hammer config set KEY VALUE [--campaign NAME]  # for example roles.coordinator.model
hammer config unset KEY [--campaign NAME]
hammer campaign new NAME [--workspace DIR] [--time-limit MINUTES] [--concurrency N] [--restricted | --allow-all-tools]
                                               #   [--renew-turns N] [--renew-compactions N] [--message-limit N]
                                               #   [--decisions off|suggest|apply] [--agent-tools on|off]
hammer campaign list
hammer campaign status NAME [--json]           # each agent's status, turns and block reason; whether an engine runs
hammer campaign show NAME [--json]             # same as campaign status, including the agent tools setting
hammer campaign agent-tools NAME on|off        # offer hammer's tools or use request blocks only from the next turn
hammer campaign limit NAME N                   # how many messages agents may pass each other before hammer holds them
hammer campaign allow-tools NAME on|off        # let the campaign's tools act without asking, or stop
hammer campaign decisions NAME off|suggest|apply   # what hammer does with a request it cannot read by its rules
hammer copy list NAME [--json]
hammer copy enable NAME [--pair SET] --acknowledge-git
hammer copy disable NAME [--pair SET]
hammer copy join NAME
hammer copy remove NAME --pair SET
hammer agent add CAMPAIGN NAME --role ROLE [--set NAME]   # or --profile PROFILE
hammer agent send CAMPAIGN NAME TEXT           # or --file PATH
hammer agent show CAMPAIGN NAME [--turn N] [--sent] [--output] [--list] [--ledger] [--json]
hammer agent withdraw CAMPAIGN NAME [--input N]   # take queued input back
hammer agent retry CAMPAIGN NAME [--new-session] [--turn N]
hammer agent release CAMPAIGN NAME [--turn N]
hammer agent stop CAMPAIGN NAME [--turn N]     # end the agent's running turn, or only turn N
hammer agent renew CAMPAIGN NAME               # a fresh session at the next turn
hammer agent note CAMPAIGN NAME TEXT           # a decision and its reason; or --file PATH
hammer request list CAMPAIGN [--all] [--json]  # what agents asked for; what waits for you
hammer request show CAMPAIGN N [--json]        # one request in full
hammer request approve CAMPAIGN N [--tool TOOL] [--model MODEL]   # add the agent a request asks for
hammer request decline CAMPAIGN N [TEXT]       # turn a request down, with a reason; or --file PATH
hammer request answer CAMPAIGN N TEXT          # answer an agent's question; or --file PATH
hammer request apply CAMPAIGN N                # act on a request as SysQ read it
hammer request keep CAMPAIGN N                 # set SysQ's reading aside; the request ends as written
hammer request carry-on CAMPAIGN               # deliver the messages held at the limit
hammer task list CAMPAIGN [--json]             # the tasks agents gave each other
hammer task withdraw CAMPAIGN N                # shared work still waiting or with an idle writer, by request number
hammer limit list CAMPAIGN [--all] [--json]    # open limits, with history if requested
hammer limit accept CAMPAIGN N                 # record that you accept an open limit
hammer notice list CAMPAIGN [--all] [--json]   # outside-change notices, including seen ones with --all
hammer notice seen CAMPAIGN N                  # mark a notice seen
hammer scratch list CAMPAIGN [--json]          # bytes kept in each turn's scratch folder; changes nothing
hammer mcp CAMPAIGN AGENT --turn N --home DIR  # serve agent tools over standard input and output
hammer status examples/plan.json               # show a plan status file
hammer --version                               # prints HAL 9000.42.2
hammer monitor examples/plan.json --interval 5 # reread it until Ctrl-C
```

Installing skills is optional. The default destination is the provider's
personal skill folder. Use the same destination for install, verify and
uninstall. `--scope project` targets a project, `--project DIR` selects
which one, and `--dest DIR` specifies the skill directory directly.
Check the [replacement rules](docs/how-it-works.md#skills) before using
`--force` to install or uninstall.

## Contribute

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md)
says how to propose a change and what a change must keep true,
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) says how we treat each other, and
[SECURITY.md](SECURITY.md) says how to report a vulnerability privately.
[CHANGELOG.md](CHANGELOG.md) lists what each version changed.

## License

hammer is licensed under the [Apache License 2.0](LICENSE). Of the skills it
carries under `src/hammer/bundle/skills`, `hammer-coordinator` and
`hammer-pair` are written for hammer and are under the same license. The
other three are copied unchanged from the peer skills project under the MIT
License, whose text is in
[`src/hammer/bundle/LICENSE-peer-skills-and-workflows`](src/hammer/bundle/LICENSE-peer-skills-and-workflows);
`src/hammer/bundle/provenance.json` records where each skill came from.
