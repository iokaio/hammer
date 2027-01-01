# hammer documents

| Read this | To |
| --- | --- |
| [How to use hammer](how-to-use.md) | Put hammer on a machine, start a campaign, run it, watch it, and carry on after a restart or a failed turn. Start here. It has the commands for a Mac, where hammer is experimental. |
| [Agent tools and MCP](mcp.md) | See how agents look up models and correct requests during a turn, read each call, and turn the tools on or off. |
| [How hammer works](how-it-works.md) | See what hammer is made of, what happens in a turn, what hammer refuses, what the browser view shows and what is not built, with diagrams, screen captures and the evidence for each claim. |
| [Compatibility](compatibility.rst) | Check which behavior was observed on which version of Python and of each AI tool, and what has not been observed. |
| [Architecture](architecture.rst) | Understand the design: the modules, the records and the rules they follow. |

`diagrams/` holds the pictures the documents use. Each diagram has its
source beside it as a `.mmd` file; the screen captures of the browser view
are taken from the real page.

hammer's own page carries a tutorial as well: run `hammer` and choose
**Tutorial**. It walks through a first project on the page itself.

The [README](../README.md) at the top of the repository says what works
today, and [CONTRIBUTING.md](../CONTRIBUTING.md) says how to change hammer.

## Roadmap

`roadmap/` holds plans for work that is not built. Each is revised before
it is built.

| Plan | What it proposes |
| --- | --- |
| [Watch hammer from a second terminal](roadmap/console.md) | `hammer watch`, a read-only screen in another terminal, with mockups. |

## Archive

`archive/` holds documents that are no longer current. Each says so at its
top. They are kept for the reasons and the evidence they record, not as a
description of hammer.

| Document | What it was |
| --- | --- |
| [Plan 001: Peer runtime](archive/plans/001-peer-runtime/00-peer-runtime.md), with [Increment 1](archive/plans/001-peer-runtime/01-foundations.md) and [Increment 2](archive/plans/001-peer-runtime/02-turn-engine.md) | The plan hammer 9000.42.1 was built from: the reasons for the design, each increment's acceptance, and two independent reviews. |
| [A second hammer in TypeScript and Node.js](archive/node.md) | A study of what a port would take. No such program exists. |

The release tree preserves the [console mockups](https://github.com/iokaio/hammer/tree/9000.42.1/docs/mockups)
and [earlier console design](https://github.com/iokaio/hammer/blob/9000.42.1/docs/how-it-works.md#the-console-which-is-planned).
Those examples illustrate a proposal. The released terminal commands are
listed in the [command reference](../README.md#commands).
