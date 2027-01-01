# hammer documents

| Read this | To |
| --- | --- |
| [How to use hammer](how-to-use.md) | Put hammer on a machine, start a campaign, run it, watch it, and carry on after a restart or a failed turn. Start here. It has the commands for a Mac, where hammer is experimental. |
| [Agent tools and MCP](mcp.md) | See how agents look up models and correct requests during a turn, read each call, and turn the tools on or off. |
| [How hammer works](how-it-works.md) | See what is built and what is planned, what happens in a turn, what hammer refuses, and what the browser view shows, with diagrams, screen captures and the evidence for each claim. |
| [Compatibility](compatibility.rst) | Check which behavior was observed on which version of Python and of each AI tool, and what has not been observed. |
| [Architecture](architecture.rst) | Understand the design: the modules, the records and the rules they follow. |
| [The plan](plans/001-peer-runtime/00-peer-runtime.md) | Follow the order of work toward a coordinator that directs pairs of agents, and the decisions still open. |

`diagrams/` holds the pictures the documents use. Each diagram has its
source beside it as a `.mmd` file; the screen captures of the browser view
are taken from the real page. `mockups/` holds the pages the two mockup
pictures of proposed terminal tools were drawn from.

hammer's own page carries a tutorial as well: run `hammer` and choose
**Tutorial**. It walks through a first project on the page itself.

The [README](../README.md) at the top of the repository says what works
today, and [CONTRIBUTING.md](../CONTRIBUTING.md) says how to change hammer.
