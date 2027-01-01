# Security policy

## Report a vulnerability

Report it privately, not in a public issue.

Use GitHub's private vulnerability reporting: on the
[repository's Security tab](https://github.com/iokaio/hammer/security),
choose "Report a vulnerability". If that button is not offered, open an
issue that says only that you have a security report, with no detail, and a
maintainer will arrange a private way to send it.

Say what the problem is, how to reproduce it, which version or commit you
used, and what an attacker could do with it. You will get a reply. Please
give the maintainers time to fix the problem before you publish it.

## Supported versions

Fixes are made on the `main` branch and go into the next release. Only the
newest release is supported.

## What hammer protects, and what it does not

hammer runs AI command-line tools on your machine with your account, and
keeps its records as files you own. These are the boundaries it is built to
hold, and a way through any of them is a vulnerability:

- **The browser view.** The view listens on `127.0.0.1` only. Every
  request must name the view as its host. The page, tutorial and bundled
  picture can load without a token. The API requires a token made when the
  view starts. Changes also require JSON and the view's own origin. The
  page cannot be framed and runs only its own script and styles.
- **The choice of a campaign.** With `hammer start` or plain `hammer` in a terminal,
  the page can
  list the names of the folders inside a directory and start a campaign in
  one. It is given folder names only and no file's name or contents. Both
  requests are refused once a campaign is chosen. A page opened for one
  campaign never has them.
- **Agent access.** An operator can set access when creating or opening
  a campaign and change it on the page or with `hammer campaign allow-tools`.
  The page checks the host, origin and token for access changes just as
  for other actions. No agent request can change access. SysQ always runs
  restricted. Opening a campaign preserves its setting unless the operator
  changes it. A record without an access setting opens restricted.
- **Agent tools.** The AI tool starts a server for one agent and turn.
  It talks over standard input and output and opens no network port.
  hammer checks the running turn and the sender's role. It gives SysQ
  no agent tools. Requests take effect only after a successful turn and
  adding an agent still needs your approval. See [Agent tools and MCP](docs/mcp.md).
- **The models a tool offers.** The page can ask hammer which models an AI
  tool lists and whether the tool can run turns. hammer then runs that
  tool's own listing and help commands. The request names one of the tools
  hammer knows and nothing else: no command, option or path is taken from
  it, and it needs the token like any other.
- **Ending a tool.** On Windows hammer tries to put the tool and its
  children in a job before the tool starts working. Closing that job
  ends the processes, including when the engine dies. If Windows refuses
  the job, hammer still runs the tool. It asks Windows to end the process
  tree on stop or timeout. In that case a lost engine can leave processes
  running.
- **The configuration file.** A change made by `hammer config set` or by
  the browser view writes only the values that were changed and refuses a
  change it cannot make safely.
- **Tool and model selection.** hammer refuses a turn when it cannot
  request the chosen settings. It blocks the agent when the tool reports
  a different model. Some tools omit the model, and hammer cannot verify
  a choice the tool does not report.

These are outside what hammer can protect, and are not vulnerabilities in
it:

- **Software already running as you**, and anyone who can read the hammer
  home. The records include prompts, replies, tool arguments and answers.
- **The address hammer prints for its page.** It is a key for as long as the
  command runs. Anyone who has the whole address and can run a program on
  the machine can read the campaign and steer its agents. Do not share it.
- **What an agent does.** New campaigns default to **full access**, including
  those created by `hammer ask`. Your agents can run commands and read,
  change or delete files anywhere your account can, without confirmation.
  The workspace is only the starting directory. Codex runs without its
  sandbox. An agent running as you could run hammer commands itself or
  change the campaign records directly, even with agent tools off.
  A campaign name, agent name and turn number identify the turn. They
  are no proof of who started the server. Use only tools, inputs and
  projects you trust with that access.
  Choose **Restricted** or create the campaign with `--restricted` to keep
  each AI tool's own rules outside hammer's agent tools. Those rules can
  still permit commands and writes.
  Changes apply to future turns. They do not revoke a running turn's access.
- **The AI tools themselves** and the services they talk to. Report those
  problems to their makers.

[How hammer works](docs/how-it-works.md#what-protects-it) describes the
view's protections in full.
