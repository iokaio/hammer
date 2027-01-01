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

hammer has no released version yet. Fixes are made on the `main` branch.

## What hammer protects, and what it does not

hammer runs AI command-line tools on your machine with your account, and
keeps its records as files you own. These are the boundaries it is built to
hold, and a way through any of them is a vulnerability:

- **The browser view.** `hammer`, `hammer view` and `hammer run --view`
  listen on `127.0.0.1` only. Every request for data or for a change must
  carry a token made when the view starts; a request must name the view as
  its host; a change must come from the view's own page as JSON; the page
  cannot be framed and runs no script or style but its own; and, for a
  campaign, no file path is taken from a request.
- **The choice of a campaign.** Started with no command, hammer's page can
  list the names of the folders inside a directory and start a campaign in
  one. It is given folder names only and no file's name or contents, it
  never creates a campaign whose turns may use every tool without
  confirmation, and both requests are refused once a campaign is chosen. A
  page opened for one campaign never has them.
- **The models a tool offers.** The page can ask hammer which models an AI
  tool lists and whether the tool can run turns. hammer then runs that
  tool's own listing and help commands. The request names one of the tools
  hammer knows and nothing else: no command, option or path is taken from
  it, and it needs the token like any other.
- **The tutorial page.** It is served without the token because it holds
  nothing of yours: it is the same text on every machine, runs no script
  and asks the server for nothing.
- **Ending a tool.** On Windows a turn's tool and everything it started are
  ended when the turn is stopped, runs past its time limit, or loses its
  engine.
- **The configuration file.** A change made by `hammer config set` or by
  the browser view writes only the values that were changed and refuses a
  change it cannot make safely.
- **No silent substitution.** hammer refuses a turn it cannot run with the
  tool, model and effort that were asked for.

These are outside what hammer can protect, and are not vulnerabilities in
it:

- **Software already running as you**, and anyone who can read the hammer
  home. The records hold every prompt and every reply.
- **The address hammer prints for its page.** It is a key for as long as the
  command runs. Anyone who has the whole address and can run a program on
  the machine can read the campaign and steer its agents. Do not share it.
- **What an agent does.** An AI tool acts with the permissions you give it.
  A campaign created with `--allow-all-tools` lets every turn use every
  tool without confirmation, so an agent can change or delete files and run
  commands in the workspace and beyond it.
- **The AI tools themselves** and the services they talk to. Report those
  problems to their makers.

[How hammer works](docs/how-it-works.md#what-protects-it) describes the
view's protections in full.
