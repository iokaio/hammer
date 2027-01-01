# Watch hammer from a second terminal

> **Planned, not built.** No release has `hammer watch`. This proposal was
> written on 2027-01-01 against hammer 9000.42.1 and will be revised before
> anyone builds it. [What is not built](../how-it-works.md#what-is-not-built)
> lists what else is missing.
>
> The probes described here ran during the design. Their scripts and output
> are not in this repository, so repeat the ones a future design relies on.

Add a read-only `hammer watch` command. Open it while the originating terminal runs the campaign. The screen shows all agents, highlights work waiting for you, and follows one agent's turn. Keep decisions on the page and in the commands hammer already has.

[The eight screen mockups](console-mockups.html) open from disk, and the picture below shows them. The sample campaign is `orders` in `D:\work\orders-service`. The main board is 80 columns by 24 rows. The 40-column sample stacks the same information. The browser-closed example shows what the watcher can observe after the page is gone. Its caption supplies the scenario.

![Eight mockups of the proposed hammer watch screen: the board, one agent followed, work waiting for you, an idle engine, a narrow terminal, the browser closed, the engine stopped and updates gone stale](console-mockups.png)

## Use the watcher

Run `hammer watch orders` from a second terminal. Run `hammer watch orders impl-a` to open on that agent. These are the proposed forms of `hammer watch [CAMPAIGN] [AGENT]`.

The watcher uses the same hammer home as the engine. The default comes from the program's location, so use the same installation. If the originating terminal set `HAMMER_HOME`, set it to the same absolute directory in the second terminal. `hammer start` prints that directory. A named campaign works from any directory. With no name, match the current directory to the campaign's recorded workspace, as `hammer view` does. If there are several matches, list them and ask for a name on the command line. With no match, show the names available in this home. One watcher shows one campaign. Open another terminal to see another campaign at the same time.

A live board needs an engine release that publishes watch data. An older engine can keep running while the watcher explains that no live data is available. The current commands `hammer campaign status orders` and `hammer agent show orders impl-a --output` remain available.

| Key | Action |
| --- | --- |
| ↑ / ↓ | Move the selection on the board or scroll in the turn view. |
| Enter | Follow the selected agent or the sender of the selected request. |
| Page Up / Page Down | Move one screenful in the current list or output. |
| End | Return to the newest output and follow the agent's next turn. |
| Esc | Return to the board or dismiss help. |
| ? | Show all keys and the commands for the active view. |
| q or Ctrl+C | Leave this watcher. |

Scrolling up holds your place while output arrives. Follow mode resumes at the newest lines with End. Resizing reflows the frame and keeps the selected agent and scroll position where possible. Narrow terminals show one pane at a time. A very small window asks you to enlarge it or use plain mode.

Use `--plain` to print changed status and new lines to normal scrollback. Use `--once` to print the latest available snapshot and return. Both use plain UTF-8 text. Redirection, a pipe, or a terminal without the required screen and input capabilities selects plain mode automatically. On Windows, check the actual input and output handles with `GetConsoleMode`. Plain mode uses no escape sequences and needs only Ctrl+C to leave a continuous watch.

The old plan's console is an engine terminal with a prompt for the coordinator. This proposal takes the second-terminal role of the old `watch` mock and gives it a board. One selected turn keeps navigation and scrolling small. The prompt interleaving problem disappears because all keys act on the view. Use the existing `hammer agent show ... --output` for earlier turns and the page or a separate command for interventions.

## What happens when the browser closes

**Close the page or quit the browser and leave the originating terminal running.** With `hammer start` after choosing a campaign, or `hammer run orders --view`, the server stays up and the engine continues. Active turns continue and newly queued input can start a turn under the normal scheduling rules. Questions and approvals stay in the campaign until you act. If you close the page before choosing a campaign in `hammer start`, the chooser waits and that command has yet to start an engine.

In a Windows run with the test suite's stand-in tool, we closed the hammer tab during turn 1 in both launch modes. In the `start` case we also quit Chrome while the turn was still running. Turn 1 finished, input sent from another command started and finished turn 2, and the question stayed waiting. Opening the original full address brought back the same campaign and question. The original address is in the first terminal. Treat it as a key. If you no longer have it, run `hammer view orders` to create a fresh address for the same campaign. We checked that this second page server serves the existing engine and that stopping it leaves the engine and its turn running.

The watcher keeps showing turns and needs for attention while the feed is fresh. Its help gives both ways back to the page. The closed-browser caption describes the example. The screen itself reports engine activity and says the run continues without the page. Hammer keeps no browser-presence record, so the watcher uses neither browser detection nor the page key.

| What you do | What happens today and what Watch can show |
| --- | --- |
| Press Ctrl+C in the originating engine terminal | The engine asks its running tools to stop, records interrupted turns, and shuts down. Its own page server closes. The Windows probe observed the interrupted turn, released guard, closed server, and preserved question. A final Watch frame can report a clean stop. |
| Close the originating terminal | If the terminal ends the engine process, the engine and its own page server end. A terminal or shell that leaves the process alive can leave both running. We tested termination of the process and Ctrl+C. We did not test a terminal window's Close button. |
| Kill the engine process | We force-killed a Windows origin. Its page stopped and its tool exited because it was held in a Windows Job. The turn's old record still said running and had no result. The next engine start recorded an interruption and blocked the agent. A tool outside a Job, or in a separate POSIX process group, can survive an abrupt engine death. Watch shows the last snapshot as stale until it gets new evidence. |
| Put the computer to sleep | Sleep was untested. Expect progress and updates to pause while the host suspends. On wake, treat an old snapshot as stale until a new one arrives. Whether a turn resumes, fails, or times out depends on the tool and the platform's clocks. |

A `hammer view` terminal serves the page alone. `hammer start` can also serve the page alone when it finds an existing engine. Stopping a page-only process leaves the separate engine running. The engine and server lifetimes come from `cli._start`, `cli._run`, `cli._view`, `Viewer.serve`, and `Engine.run`. Turn recovery and tool containment are in `Engine._recover` and `process.run`.

## Data and updates

Reuse the rules behind the browser's agent and attention lists and the provider event decoder in `records.py`. Extract the small, pure display formatters from `view.py` and `requests.py`. The browser's full state reader scans more records than the watcher needs and calls the engine holder check. That check can open and acquire the engine guard. Keep those calls off the watcher path.

An engine with Watch support publishes a compact, disposable view of the campaign under `campaigns/NAME/watch/` in its hammer home. The producer takes its data from the engine's existing reads of `campaign.json` and `agent.json`, inbox filenames for queue counts, and the command and result fields that the engine already handles. Request attention comes from the existing request recovery and mutation paths. Capture the waiting request number, sender, source turn, kind and excerpt when the engine seeds the feed or a command or page commits a request change. Use the existing request transaction order so a late update cannot undo a newer decision in the display. The normal store stays authoritative. Pass captured values through a bounded, nonblocking queue to an engine-owned publisher thread. It writes only to the observation directory and takes no campaign guard. A request changed by a separate CLI uses the same revision order and publishes its derived update after the authoritative commit. Observation I/O failure can delay the display and must leave turn scheduling and command success independent.

The watcher lists campaign directories and reads completed board and attention snapshots from the selected campaign's `watch/` directory. It opens only the selected turn's `agents/AGENT/turns/NNN/output.jsonl` for live tool events, with the decoder chosen from the recorded turn command in the snapshot. Validate campaign, agent and turn identifiers before forming paths. A workspace path is display text and a campaign match. The watcher reads no workspace files. Its only storage outside the terminal is the data it holds in memory.

Publish a board heartbeat about once a second and on important changes. Check for new snapshots about every 1.5 seconds. Check selected output about every half second, with more reading spread across ticks if it is busy. Repaint on new data, keys or resize. Display local clock time. Compute elapsed time from the recorded turn start and quiet time from the last output write. Keep those values at the last observed state when the feed is stale. Start with a five-second freshness threshold. An orderly-stop frame records a known stop for that generation. An old frame with no such marker means engine state is unknown. An empty running engine is a third state.

Publish each complete JSON frame by renaming a temporary file to a fresh name. A reader that misses a frame, finds invalid UTF-8, or sees an unreadable document keeps the last good one and retries at the next poll. Follow output by byte offset. Leave an unfinished line for the next read, except for the final fragment once a result closes the turn. Start with a 256 KiB tail budget and a buffer of up to 2,000 lines or 512 KiB, whichever fills first. Mark omitted history. For a record that exceeds the byte budget, show one marker and skip to its next newline across bounded reads. A tool can buffer its own output, so an empty pane means no output has reached the records yet. The original history stays available. Use `hammer agent show orders impl-a --turn 4 --output` to read a recorded turn.

Treat every string from the records as text. Show control characters, including escape, C0 and C1 controls, and bidirectional format controls, as visible escapes. Turn newlines into display rows and expand tabs before clipping to cells. Use conservative width handling for Unicode the terminal cannot place reliably. The renderer alone emits cursor or styling sequences. Show blocked and waiting in words and with emphasis where available. Keep the `>` selection marker in monochrome and honor `NO_COLOR`.

## Why watching leaves the run in control

The watcher has read handles for immutable observation snapshots and the selected append stream. It has no write handles in the campaign. It acquires no engine, agent, request, or configuration lock. It neither opens process handles nor signals an engine or tool. It starts no subprocess and uses no port. Interventions printed on the screen are commands for you to run separately.

Windows is the reason to isolate snapshots. Holding a default Python reader open blocked replacement, rename and deletion in our tests. Explicit read, write and delete sharing let us rename an open source, delete it, and share an output stream. It still blocked the current `os.replace` when the reader held the destination. We reproduced `store.write_state` failing with WinError 5 after about two seconds. Hold the destination open in one process and try to update it in another. The old bytes remain, and the next write succeeds after the reader closes. Even a short-lived reader can be suspended.

The publisher uses a new name for each frame. A watcher never holds the destination of a future publication. Keep few recent frames and cap the bytes under `watch/`. If a reader pins an old file, skip that cleanup. At the cap, drop observation updates and let the board become stale. The engine can still write its own files. The tool's output is initially opened in `wb` and then written in place. The watcher opens it with read access and read, write and delete sharing on Windows. It closes the handle after each bounded read. If that open is unavailable, keep the board and label the output unavailable.

Several watchers use the same feed independently. Nothing waits for their acknowledgment. The operating system closes a killed watcher's handles. We verified a derived file could be removed after killing its reader, and that the authoritative write succeeded while it was held. Ordinary exit and Ctrl+C restore the second terminal's modes. A forced kill can leave that terminal's display modes needing a reset. The first terminal and its engine have no watcher-owned state to recover.

## How to build it

Use a small terminal renderer that writes a whole bounded frame with VT cursor and erase sequences. Keep one selected pane and a fixed set of reading keys. Probe the actual handles before using screen mode. On Windows, use `ctypes` to enable VT output and `msvcrt.kbhit` / `getwch` for keys. On macOS and Linux, use `termios` and `select` with a TTY that supports the required sequences. Keep Ctrl+C available and restore saved settings on ordinary exit. A native Windows renderer alongside Unix `curses` is possible, but would leave two rendering implementations to maintain. Plain lines are the simpler fallback and can ship first.

On Windows 11 build 26300, Python 3.12.10 and 3.13.12 drew cells with clear and cursor-home, read q and Up, and restored the console mode in a controlled native console. A Python 3.12.10 pseudoconsole probe also drew at 80 by 24 and read q. A redirected handle failed the native console-mode check even though one input handle reported `isatty()` true. We did not test macOS, Linux, a physical terminal-window close, sleep, or live AI output. Browser runs used Chrome 159.0.8154.113 and the suite's stand-in against HAL 9000.42.1 at `bb991e7`. Sharing probes used local NTFS.

Allow about four to seven engineering days for implementation and tests, plus time with target terminals. Add the command in `cli.py`, a watcher and terminal adapter, and an observation publisher. Add capture points in `engine.py` and `requests.py`. Extract display rules from `view.py` and make `records.py` accept a bounded reader. Update the user and architecture docs and record the tested versions in `docs/compatibility.rst`. Use only the Python 3.12 standard library.

1. Prove bounded publication and `watch --plain --once` first. Test status and request updates from another CLI process, failure of observation writes, stopped and stale states, several readers, and the Windows replace and append cases.
2. Add selected output and the full screen. Use `unittest` and the stand-in to check partial and oversized records, control characters, scrolling, resize, no-color and redirected paths, Ctrl+C, and a watcher killed during a turn.
3. Run the suite on Python 3.12 and the newest available interpreter. Check actual terminals on Windows, macOS and Linux before claiming support for them. Repeat the browser-close and reopen case with the watcher present.

## Open choices

- **Steering.** Keep v1 read-only. Continue to answer, approve, retry and stop through the page or their existing commands. Revisit action keys if watching exposes a concrete need.
- **Rollout.** Build the isolated feed and plain reader first. Make the full-screen board the default where the terminal check passes, with `--plain` always available.
