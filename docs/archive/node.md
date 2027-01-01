# A second hammer in TypeScript and Node.js

> **Archived: a study, not a description of hammer.** It weighs writing a
> second hammer in TypeScript for Node.js. No such program exists and none
> was started, and nothing replaces this study. hammer is the Python program
> that [How hammer works](../how-it-works.md) describes, and it needs only
> Python and an AI command-line tool that is already installed. The line and
> test counts below were taken from the code at different times while it was
> being developed. They do not all describe the released 9000.42.1 and are
> not kept up to date.

**A full port is feasible if the rules allow a separate Node distribution
and the target lets Node call the operating system directly.** Budget
**17,000 to 26,500 new lines** including tools and tests. I would fund a
Windows trial before committing to the rest. On the Node checked here,
v24.15.0 on Windows x64, the public APIs fall short of two guarantees.
Two engines must never both own a campaign, and a tool in a Windows job
must die with all its helpers if the engine dies.

Three things decide the cost.

1. Can the approved Node build take Python's locks and control a Windows
   process tree before the tool has a chance to start a helper?
2. How much of Python's TOML reader must be written again for both programs
   to accept the same operator files and preserve comments?
3. Can the owner support two implementations of each change, including
   crash recovery and real turns on five AI tools?

Try Node 26.15.1 with its built-in foreign function interface (FFI) on
the intended machine. If only Node 24 is allowed or native calls are
forbidden, defer the full port. A separately shipped native helper or
weaker process guarantees would require another decision.

The [work in order](#the-work-in-order) gives the estimate by stage.
The [decisions before starting](#decisions-before-starting) cover target
policy, compatibility and the cost of supporting both versions.

hammer's own agent, SysQ, was built after the study. The counts and
estimates here were brought up to it, and
[hammer's own agent, SysQ](#hammers-own-agent-sysq) says what a Node
program must do to support it. It changes none of the three questions
above.

## What would ship

Give the operator one file, `hammer.cjs`, to copy into its own directory.
The equivalent of `python hammer.pyz doctor` would be
`node hammer.cjs doctor`. The target needs the approved Node executable
and an AI command-line tool. It needs no Python, npm, compiler, package
installation, network download or unpacking step.

### Which Node

Use **26.15.1 as the provisional floor for the full port**. This is a
specific candidate to qualify. No Node release has yet run this port.
There are two different requirements.

- **Running TypeScript already works on the installed Node.** On
  v24.15.0, `process.features.typescript` reported `strip`. A plain
  `.ts` file ran without flags, even with a string assigned to a variable
  declared as a number. An enum failed with
  `ERR_UNSUPPORTED_TYPESCRIPT_SYNTAX`. It ran with
  `--experimental-transform-types` and an experimental warning. The
  [24.15.0 TypeScript manual](https://nodejs.org/download/release/v24.15.0/docs/api/typescript.html)
  dates stable type stripping to 24.12.0. Node removes erasable types,
  does no type checking and ignores `tsconfig.json`. Use explicit file
  extensions and type-only imports for direct source runs. Avoid syntax
  that needs JavaScript generated for it.
- **Calling the operating system is the reason to try a newer Node.**
  On v24.15.0 the built-in module list and exported file and child
  process functions showed no `node:ffi`, TOML reader, `flock` or
  per-child job API. The
  [26.15.1 FFI manual](https://nodejs.org/download/release/v26.15.1/docs/api/ffi.html)
  dates `node:ffi` to 26.1.0 and calls it experimental. A build may omit
  it, `--no-experimental-ffi` can disable it and the permission model
  requires `--allow-ffi` when in use. A wrong native signature or buffer
  lifetime can crash the engine. Qualify that specific build first,
  including its access to system libraries, before considering an earlier
  floor.

The local checks also found `--test` and `--experimental-sea-config` in
`node --help`, exercised `util.parseArgs` with a flag and a positional
argument, and confirmed HTTP, crypto, readline and test exports.
These observations apply to **v24.15.0**. The Node 26 case rests on its
published API, with no local execution evidence.

### How to make the file

Build the release on a development machine. A folder of erasable TypeScript
and assets could run directly, but type stripping neither combines modules
nor supplies the pages and skills. Python's [builder](../../tools/build_pyz.py)
uses `zipapp` with `hammer.entry:run` and reads resources inside the archive.
Node has no corresponding command that runs this tree from a zip.

Use a pinned TypeScript compiler and matching `@types/node` for development.
Check types, emit CommonJS targeting conservative JavaScript syntax, then
use a small Node build tool to wrap the emitted modules in functions
indexed by relative module name. Restrict imports to that fixed table and
Node built-ins. Include the pages and bundle as a table of bytes encoded
in base64 and decoded with `Buffer`. Check every relative import and asset,
reject external imports and produce the file in `dist/`. Keep the entry
check parseable on older Node versions. The entire file must parse before
its first line runs. Test that failure path on an older executable.

This avoids a bundler dependency. With no development packages a similar
packer could use [`module.stripTypeScriptTypes`](https://nodejs.org/download/release/v24.15.0/docs/api/module.html)
and a restricted module convention. On 24.15.0 that API stripped a type
and emitted an experimental warning. It would leave static checking to
another tool. Prefer the compiler.

A [single executable application](https://nodejs.org/download/release/v24.15.0/docs/api/single-executable-applications.html)
also carries Node itself. The 24.15.0 procedure prepares a blob, copies a
binary and injects the blob. That adds a binary per platform and architecture
and raises a new signing and approval question. A script uses the Node the
machine already permits.

### Rules that would change

Keep the Python distribution independent. Amend [AGENTS.md](../../AGENTS.md)
and the scope and acceptance checks of [Plan 001](plans/001-peer-runtime/00-peer-runtime.md)
before starting the port.

| Rule | Recommended wording or effect |
| --- | --- |
| One runtime | Each distribution runs on its named interpreter and the installed AI tool alone. Neither may invoke or require the other. Keep the prohibition on Node references and helpers throughout `src/hammer`, including shared material. Keep the ban on the former orchestration product in both. |
| Standard library and tests | Use only built-ins at run time and in tests, with `unittest` for Python and `node:test` for Node. Permit direct calls to OS libraries through built-ins, as Python already does with `ctypes`. Forbid npm runtime and test packages, native add-ons and separately installed helpers. Explicitly allow pinned compiler and declaration packages only for development builds and type checks. The existing rule bars runtime and test dependencies. The build allowance makes its scope clear, as `pyproject.toml` already separates setuptools from runtime dependencies. |
| Versions and checks | Retain Python 3.12 and the early interpreter check. Give Node its own minimum and early diagnostic. Run each suite on its floor and newest available supported interpreter, then run shared cases on both artifacts. Keep live tools out of both suites. Record runtime, OS, tool version and observations separately. |
| Layout and suggestions | Keep Python in `src/hammer`. Put the second program outside `src`. Let each provider module read one version-labelled fallback catalogue or check its copy against the same cases. Replace the requirement to keep suggestions specifically in `providers.py` with the equivalent rule for both. |
| Data | Default to `.hammer` beside either copied file or at the source root. Preserve `HAMMER_HOME`. Distinguish automatic storage from an explicit command to install skills into a provider's personal or project directory. Keep Python's installed-package home exception specific to Python. |

Keep Windows support, explicit UTF-8, short single-line pointers to briefs,
copying without links, probing from help and output, operator choice of any
model and refusal of unsupported settings. Every page action still needs a
documented command. Keep one `HAL 9000.42.N` release number on both commands
and pages. Only the last number rises. Update the README, both user guides,
architecture and compatibility record in the same change as the behavior.
Keep the provenance, refresh and skill size rules.

## What there is to port

There are **18,700 physical lines of Python** at HAL 9000.42.1 with the
request channel and SysQ included. Counts include comments, docstrings, blank lines
and a final line without a line feed. Pages, skill files and recorded tool
output are separate. The program runs one tool invocation per turn. The
engine waits between turns, so a different process must be able to pick up
the work from disk.

### Program

These 16 files in [src/hammer](../../src/hammer) total **9,180 lines**.

| File | Lines | Responsibility | Python facilities |
| --- | ---: | --- | --- |
| `__init__.py` | 5 | Defines the version and its display line. | String constants only. |
| `__main__.py` | 3 | Calls the package entry point. | Relative import only. |
| `compat.py` | 21 | Checks the interpreter and explains a refusal. | `sys.version_info` |
| `entry.py` | 26 | Checks before importing the CLI, protects legacy consoles and exits with the command status. | `sys` streams, `reconfigure`, `SystemExit` |
| `cli.py` | 1,600 | Implements commands, help, first use, diagnostics, plan monitoring, engine and view lifetime, follows the turn that took an input, and prints and decides SysQ's readings. | `argparse`, `concurrent.futures`, `threading`, `time`, `platform`, `sys`, `pathlib`, `json`, terminal I/O. It also imports `re`. |
| `providers.py` | 496 | Finds five tools, probes help, reads four model lists and caches suggestions. | `shutil.which`, `subprocess`, `os`, `threading`, `dataclasses`, `re`, `json` |
| `launch.py` | 547 | Builds and checks each new or resumed command and reads a finished turn. | `dataclasses`, `json`, Unicode string methods |
| `process.py` | 248 | Tests liveness, starts the tool, redirects streams and ends its tree. | `subprocess`, `os`, `sys`, `signal`, `time`, `ctypes.wintypes` and Win32 calls |
| `store.py` | 1,354 | Locates home, edits settings, resolves roles, guards files, keeps the name and role `sys-q` for hammer's own agent and manages campaigns, agents, input, stops, retries and notes. | `pathlib`, `os`, `sys`, `contextlib`, `msvcrt` or `fcntl`, `time`, `datetime`, `tomllib`, `json`, `copy`, `math`, `re`, `dataclasses` |
| `engine.py` | 810 | Holds the campaign, schedules turns, writes briefs and results, recovers work, renews sessions and runs SysQ apart from the workspace in a fresh session each turn. | `queue`, `threading`, `socket`, `uuid`, `os`, `pathlib`, `dataclasses` |
| `requests.py` | 2,048 | Checks calls and reply blocks, decides who may ask, routes work and answers, tracks pairs, limits and reports, writes guidance, and asks SysQ what an unreadable request meant and checks its answer. | `re`, built-in collections and the store |
| `mcp.py` | 270 | Serves the eight agent tools for one turn over standard input and output and records each call. | `json`, `dataclasses`, `pathlib` |
| `records.py` | 296 | Renders five event streams and tails complete records by byte offset. | `json`, `os.fstat`, `pathlib`, binary seek and read |
| `view.py` | 1,025 | Builds page and CLI data, checks changes, serves the chooser and campaign, and opens the browser. | `http.server`, `socket`, `threading`, `urllib.parse`, `secrets`, `hmac`, `html`, `webbrowser`, `importlib.resources`, `datetime`, `json`, `os`, `sys`, `string`, `pathlib` |
| `skills.py` | 382 | Validates the bundle, supplies role text and installs, verifies or removes copies by digest. | `importlib.resources`, `hashlib`, `json`, `pathlib`, `os`, `shutil`, `re`, `dataclasses` |
| `plans.py` | 49 | Validates printable fields in a separate plan snapshot and formats its status. | `json`, `pathlib`, Unicode string methods |

Agent tools add the [stdio server](../../src/hammer/mcp.py) and
[offline tests](../../tests/test_mcp.py) with a client in the stand-in tool.
Keep the [call and recovery rules](#agent-tools-and-request-recovery)
when porting them.

The scope includes requests, a coordinator, writer and reviewer exchanges,
the page that decides requests, and SysQ, hammer's own agent for a
request it cannot read. The planned console, separate worktrees,
independent positions before review and automatic troubleshooting are future
work. The [architecture](../architecture.rst) and the plan distinguish them.

### Development tools and tests

Only the packaging tool has to be different. The three [tools](../../tools)
total **956 lines**. Keep one maintainer workflow for refreshing the bundle.
Give the live scenarios a choice of command to run.

| File | Lines | Responsibility and Python facilities | Node equivalent |
| --- | ---: | --- | --- |
| `build_pyz.py` | 38 | Uses `argparse`, `sys`, `pathlib` and `zipapp` to pack `src`, excluding caches and egg metadata. | Build the script and resource table described above. |
| `sync_skills.py` | 73 | Uses `argparse`, `sys`, `pathlib`, `subprocess`, `shutil`, `json` and `hashlib` to read committed Git blobs, licence and source revision, then record digests. | Keep the Python refresher. An independent refresher would use `child_process.execFile` with Git, raw buffers, `fs`, JSON and `crypto`. Neither build needs a refresh. |
| `live_check.py` | 845 | Uses `argparse`, `itertools`, `sys`, `os`, `pathlib`, `tempfile`, `shutil`, `subprocess`, `json` and `time` to run nine scenarios in isolated homes and retain failures. It imports Python providers and starts Python explicitly. | Share scenario definitions. Provide a Node driver using `util.parseArgs`, `process`, `os.tmpdir`, `fs.mkdtemp`, `fs.rm`, `spawn`, JSON and timers. Probe through the implementation under test. |

The [tests](../../tests) total **8,564 lines** including two helpers.
The 13 test modules define **484 tests**. All use `unittest` and
`pathlib`. The table lists their other main dependencies. The helpers run
a real child without an AI account.

| File | Lines | What it checks or supplies | Other Python facilities |
| --- | ---: | --- | --- |
| `stand_in.py` | 56 | Injects a probe and command and runs an engine that a test can kill. | `sys`, `pathlib` |
| `stand_in_tool.py` | 202 | Reads the brief, scripts replies per agent and turn, lets only its script speak for `sys-q`, records sessions and timing, emits Copilot or Codex records and can hang with a child. | `pathlib`, `argparse`, `json`, `os`, `re`, `subprocess`, `sys`, `time`, `uuid` |
| `test_commands.py` | 1,101 | Exercises short commands, first use, waiting for an engine, page actions, requests and the chooser. | `mock`, `contextlib`, `io`, `types`, `json`, `re`, `os`, `sys`, `shutil`, `tempfile`, `threading`, `time`, `urllib.request/error` |
| `test_engine.py` | 924 | Checks concurrency, failure, child cleanup, recovery, locks, probes, grants and renewal. | `mock`, `json`, `os`, `sys`, `socket`, `subprocess`, `tempfile`, `time` |
| `test_entry.py` | 236 | Checks old syntax, streams, doctor, help, version and an isolated archive. | `ast`, `mock`, `dataclasses`, `contextlib`, `io`, `os`, `sys`, `subprocess`, `tempfile` |
| `test_independence.py` | 31 | Scans everything shipped in the Python package except bytecode caches for banned references. | `re` |
| `test_launch.py` | 427 | Compares arguments, refusals and five readers against examples and fixtures. | `json` |
| `test_providers.py` | 352 | Checks discovery, help boundaries, version reports, suggestions and simultaneous callers. | `mock`, `contextlib`, `io`, `dataclasses`, `json`, `threading`, `time` |
| `test_requests.py` | 2,034 | Exercises fences, authority, approvals, questions, pair rounds, limits, replay, briefs and page decisions, and SysQ: its input, each check on its answer, both settings, the fall-backs, stops and the kept name. | `mock`, `json`, `tempfile`, `urllib.request/error` |
| `test_roles.py` | 569 | Checks inheritance, old agents, safe edits, races and changing a running agent's tool or model. | `mock`, `contextlib`, `io`, `json`, `os`, `tempfile`, `tomllib` |
| `test_skills.py` | 335 | Checks provenance, role instructions, destinations, rollback, links and ownership. | `mock`, `contextlib`, `io`, `hashlib`, `json`, `os`, `tempfile`, Windows `_winapi` |
| `test_status.py` | 82 | Checks provider hints, plan errors, printing and repeated reads. | `mock`, `contextlib`, `io`, `json`, `tempfile` |
| `test_store.py` | 540 | Checks home, settings, migration defaults, guards and concurrent inbox use. | `mock`, `contextlib`, `io`, `json`, `os`, `shutil`, `tempfile`, `threading` |
| `test_view.py` | 1,085 | Checks real HTTP responses, policies, settings, stale actions, record offsets, the picture and command lifetime. | `mock`, `contextlib`, `io`, `dataclasses`, `json`, `os`, `re`, `sys`, `subprocess`, `tempfile`, `threading`, `time`, `urllib.request/error` |

Use `node:test`, subtests, cleanup hooks and `node:assert/strict`. Replace
patching, `SimpleNamespace`, dataclass replacement and redirected
`StringIO` with injected functions, plain records, object copies and
captured streams. Use `mock.method` where appropriate. Use `node:http`
for clients that control headers and inspect error responses, and
`node:net` for raw requests. Make temporary directories outside the
checkout. Create test junctions with `fs.symlink` in junction mode where
permitted. There is no equivalent to `ast.parse(feature_version=...)`
in Node's built-ins. Check the actual artifact with older Node binaries.

## Where Node needs more work

File ownership and process lifetime need operating-system tests before
the rest of the program is worth translating. The other large pieces are
the configuration reader and the behavior behind each command.

### Locks and file replacement

Use the same OS locks, even if the first release supports switching
implementations only while a campaign is stopped. A CLI sender, a separate
viewer and an engine can all be running at once in a single implementation.

- [store.py](../../src/hammer/store.py) opens a persistent guard file. On
  Windows `msvcrt.locking` takes a nonblocking lock on one byte at offset
  zero. On POSIX `fcntl.flock` takes an exclusive nonblocking lock on the
  file. Closing the handle or losing the process releases the lock.
  Ordinary writers retry every 20 ms for up to 30 seconds. The engine
  tries its lifetime guard up to 11 times, 50 ms apart, because a
  command that asks whether an engine is running takes the same guard
  for an instant to find out.
- [Node's file API](https://nodejs.org/download/release/v24.15.0/docs/api/fs.html)
  has exclusive creation (`wx`). A file created that way survives a crash.
  A directory lock has the same problem. Removing either after a timeout
  can admit two owners. A process-local mutex or SQLite transaction would
  also leave Python's existing writers unaware of Node's lock.
- In the trial, open a non-inheritable Windows file handle and use
  [LockFileEx](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-lockfileex)
  on the same byte, exclusive and immediate, then unlock and close it.
  On POSIX call [flock](https://man7.org/linux/man-pages/man2/flock.2.html)
  on an open descriptor with the platform's own constants. Keep handles
  alive through the protected operation and close in `finally`. Prove
  mutual exclusion in both directions, including two opens in one process,
  a killed owner and a child left alive. Prefer local disks until other
  filesystems have passed these tests.

Keep `engine.guard` separate from the descriptive `engine.lock`. Only
after acquiring the guard may an engine replace a readable same-host
record. It refuses unreadable and foreign-host records. PID checks inform
the display and waiters. They cannot establish ownership because PIDs are
reused, so a command that finds the record's PID alive also tries the
guard for an instant, and reports no engine when it gets it. Preserve `campaign.guard`, `config.toml.guard`, `requests.guard`
and each `agent.guard`, and the two that make creation safe:
`campaigns.guard` in the home, held while a campaign is created, and
`agents.guard` in a campaign, held while an agent is added. Requests may take an agent lock while holding the
requests lock. Never take those two in reverse order.

Write complete files beside their destinations, close them and use
`fs.rename` for the `os.replace` operations. Python names each temporary
file with its process and thread numbers. Node has one thread, so use a
counter or a random part to keep temporary names distinct when several
asynchronous operations share a PID. Keep bounded retries
for Windows sharing failures (Python tries up to 40 times, 50 ms apart).
Test readers with files open, a denied rename and a crash during an inbox
move. Whole-file replacement does not make a sequence of writes atomic
or establish durability after power loss.

### Running and stopping tools

The Windows job belongs to **one turn**. Killing a child PID alone leaves
no way to account for every helper it started.

[process.py](../../src/hammer/process.py) uses `Popen` with a new process
group and suspended creation. Through `ctypes` it creates a kill-on-close
job, assigns the suspended tool and finds its threads to resume them.
A failed resume ends the child. A stop or timeout terminates the job.
Closing the last job handle also covers normal tool exit and engine death.
When assignment fails Python runs the tool, records `not held` and the
reason, and tries `taskkill /T /F /PID` on stop or timeout. That fallback
depends on an external OS command, a live parent and sufficient permission.
It cannot clean up after the engine is killed.

[Node's child process API](https://nodejs.org/download/release/v24.15.0/docs/api/child_process.html)
does not expose that suspended launch and per-turn job sequence.
Even the [Windows implementation in Node 24.15.0](https://github.com/nodejs/node/blob/v24.15.0/deps/uv/src/win/process.c)
uses a global job with silent breakaway. That provides no per-turn handle
for hammer to close. A watcher that attaches after spawn leaves a race.

Try `CreateProcessW` with suspended creation through FFI, explicit UTF-16
arguments, working directory and environment, and only the intended
standard handles inherited. Set up a separate
[Windows job](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects),
[assign the process](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-assignprocesstojobobject)
and resume its primary thread using the returned handle. Check structure
layouts, error reporting, nested job restrictions and closing every handle.
Poll without blocking the server. Exercise denial separately and tell the
operator when the tree is unheld. On a managed machine I would require
both versions to refuse a turn if the job and approved fallback are
unavailable. That would change today's Python behavior.

On POSIX use `child_process.spawn` with `detached` to lead a new session
and process group. Keep watching the child. Signal the negative group ID
with `process.kill` and `SIGKILL` on stop, timeout and final cleanup, then
reap the child. A helper that leaves the group can escape. As in Python,
killing the engine prevents its cleanup code from running. Test Linux and
macOS separately. For liveness, signal zero and distinguish absence from
permission denial. Compare Windows results with Python's `OpenProcess` and
`GetExitCodeProcess`, including access denied.

Ignore stdin and direct stdout and stderr to separate binary files.
Avoid buffering a long turn in an `exec` result. Race the exit against
the deadline and stop event, record one conclusion and finish cleanup
before releasing the engine guard. Python polls the child at most 100 ms
apart. A timeout or stop has a null exit status.

### Reading and editing TOML

Keep TOML. Changing formats would make the operator maintain two files
and break switching between programs. Node 24.15.0 has no `tomllib`
equivalent and the [26.15.1 module list](https://nodejs.org/download/release/v26.15.1/docs/api/index.html)
lists no TOML parser. Vendoring a third-party parser would still introduce
a runtime dependency.

Python already writes TOML by hand. The extra work is reading it reliably
twice. Implement every form that can describe a valid hammer configuration,
including quoted and dotted keys, tables, inline tables, escaped and
literal strings and multiline forms. Detect duplicates, conflicting tables,
invalid escapes and trailing syntax. Reject values that cannot meet the
schema. Test accepted and refused files against `tomllib` on the supported
Pythons. A reader for just the template would exclude files Python can use.

Preserve these steps in `set_values`.

1. Validate keys and values. With the file guard held, read the original
   bytes, decode strictly, parse and check the schema. Compare any values
   the page says it last saw.
2. Apply changes to a deep copy. Independently edit the original lines,
   quoting strings with JSON string escaping, replacing a template
   placeholder, adding a missing table or deleting a key's line as needed.
   Keep comments, indentation and each line's own ending.
3. Parse the result, compare its structure with the expected copy and
   validate it again. Skip a no-op. Recheck the original bytes before
   publishing. Refuse an unsafe edit without writing anything. Python
   can read a dotted assignment that its line editor cannot safely change.
   An external editor need not honor the guard, so the last comparison
   still leaves a small race.

### Probes, commands and records

Keep five separate adapters. Use the same executable for the probe and
the turn. Implement `shutil.which` with `path.delimiter`, `fs.stat`,
executable access checks and Windows `PATHEXT` and search rules. Test
spaces, multiple matches, missing executables, replacement on disk and
case variants of environment keys. Try `agy` before `antigravity`.
Preserve `COPILOT_AUTO_UPDATE=false`.

Use asynchronous child processes for probes. Capture combined help and
error output, including a command that fails. Python merges streams at
source. Separate pipes may reorder them. Keep the 30-second probe and
15-second model-list timeouts. Match options at help-line boundaries and
probe Codex resume separately. A version only describes where an
installation stands. Cache successful engine probes by provider and
check the saved path's nanosecond modification time and size. Ask again
on failure or a changed file. Share one in-flight promise per tool for
concurrent model requests, as `providers.Once` does.

| Tool | Models to offer | What can change the outcome |
| --- | --- | --- |
| Copilot | Read the quoted list under `model` in `help config`. | Take the last non-subagent reply and its model, check the integer result code and count compactions. |
| Claude Code | Offer the eight version-labelled suggestions when there is no listing command. | Read init, ignore nested replies, count compact boundaries and require an explicit result error flag. |
| Codex | Read visible entries by priority from `debug models`. | Use the thread ID, the last agent message and completion or failure. Resume has its own supported options. |
| Antigravity | Read tab-separated names from `models`. | Resume the conversation and check the nested result for `SUCCESS`. |
| Grok | Read bullets and the default mark from `models`. | Use `--resume=ID`, preserve spaces between text pieces and check the end reason. A cancelled turn can exit zero. |

Deduplicate and filter listed suggestions, limit them to 60 and explain
any fallback with its source version. Keep unlisted names usable. Preserve
the difference between requested and reported models. Codex, Antigravity
and Grok readers return no reported model. Build argument arrays with only
documented settings, including grants and permission flags. Refuse any
requested capability the tool cannot express.

A prompt must be printable, at most 2,000 characters, nonblank and free
of a leading option hyphen. It points to the brief. Check **every**
argument. For `.cmd` and `.bat` the Python builder also rejects double
quotes, percent, caret, ampersand, pipe, angle brackets and exclamation
mark. [Windows command shims](https://nodejs.org/download/release/v24.15.0/docs/api/child_process.html#spawning-bat-and-cmd-files-on-windows)
need a command interpreter. Use a dedicated, tested quoting path for
`cmd.exe`, including the executable path itself. Keep native executables
out of the shell. Test arguments received, including trailing backslashes
and Unicode, for probes and turns. Refuse any invocation that cannot be
passed faithfully.

Keep the two output readers. [launch.py](../../src/hammer/launch.py) extracts
the final result from JSON objects split on LF and skips noise.
[records.py](../../src/hammer/records.py) also describes intermediate events
and shows unknown or malformed records. Use positional `fs.read`, `fstat`
and `Buffer` to advance by bytes. Read 1 MiB at a time, extending to
32 MiB when no LF appears. Leave a partial line for the next poll, accept
a final unterminated record and advance with a notice on an overlong
record. Preserve the next offset and `more` flag. Test a multibyte
character split across reads.

### Commands and the browser

The CLI has 24 top-level commands, including the `mcp` entry point and
six groups with 33 actions between them. Preserve `campaign show` as an
alias for `campaign status`. [`util.parseArgs`](https://nodejs.org/download/release/v24.15.0/docs/api/util.html#utilparseargsconfig)
can split flags and positionals. Write the rest of `argparse` behavior
from a command table. Include nested actions, optional and repeated
arguments, exclusive choices, numeric ranges, defaults, `--`, help at
each level, the ordered first-run explanation and useful error hints.
Keep success at 0, command failure at 1 and usage errors at 2. Test
documented syntax and abbreviations Python accepts.

Use `process.stdin.isTTY` and `process.stdout.isTTY` together and
`node:readline/promises` for questions. With no command a terminal
opens the chooser and a pipe gets help. Explicit `start` asks nothing
in the terminal. A first interactive `ask` prompts only for missing
choices. Short commands resolve a unique workspace and agent or list
the ambiguity. Keep `status` for both campaign and plan, and `monitor`
for a plan file.

Keep the different lifetimes of the three page commands. `view` serves
only the page. `run --view` also watches for input. `start` waits for a
campaign choice and runs its engine unless one is already running.
Stopping a separate viewer must leave the engine alone.

`ask` follows the **first turn that took its input**. It waits for an
existing engine or runs just the named agent until that turn has a result.
It checks again for withdrawal, a block or a stopped engine. The raw
reply goes to stdout and progress to stderr. `show` lists calls to
hammer with each answer and resulting request. It can display request
summaries in place of blocks, the command and brief with `--sent`, or
events with `--output`. Keep these distinct from the JSON views.

Use [`node:http`](https://nodejs.org/download/release/v24.15.0/docs/api/http.html)
and `URL` with a fixed base. Match Python's last nonblank query value
where a key repeats. Test URL normalization, duplicate headers and early
parser errors. Preserve the following boundaries in
[view.py](../../src/hammer/view.py).

- Bind only `127.0.0.1`, normally on port zero, then use the actual
  port. Windows Python sets `SO_EXCLUSIVEADDRUSE`. Node's
  [`exclusive` option](https://nodejs.org/download/release/v24.15.0/docs/api/net.html#serverlistenoptions-callback)
  controls handle sharing among cluster workers. Test competing binds
  explicitly. Resolve any difference before claiming the same protection.
- Check Host on **every** route against `127.0.0.1:PORT` or
  `localhost:PORT`. Serve only `/`, `/tutorial` and `/hal.png` without a
  token. Generate 24 random bytes per viewer with `crypto.randomBytes`
  and encode as base64url. The printed URL carries the secret after
  `#`. The page stores it per tab, removes it from the address and sends
  `X-Hammer-Token` on API calls. Compare byte lengths before
  [`crypto.timingSafeEqual`](https://nodejs.org/download/release/v24.15.0/docs/api/crypto.html#cryptotimingsafeequala-b).
  Keep it out of request logs. Anyone with local access and the URL can
  steer the campaign.
- Require POST Origin in the same two HTTP origins, JSON content type,
  a declared length of 0 to 1,000,000 bytes and a validated object.
  Count bytes as they arrive, handle aborts and drain rejected bodies
  only up to the 16,000,000-byte allowance before closing. Grant no
  cross-origin preflight. Test wrong host, origin, token, type, length,
  stale turn, stale setting, invalid number and malformed UTF-8.
- Substitute a fresh 16-byte nonce per HTML response. Keep restrictive
  content policies, frame denial, no sniffing, no referrer and no caching.
  The tutorial runs no script. Supply a small HTML escape function for
  its version. Keep the PNG binary.
- Serialize campaign selection. Only the unbound chooser can browse
  whole directory paths, returning folder names (up to 2,000), or bind
  once to an existing or new campaign. Build record paths on the server
  from validated identifiers. Keep the HTTP routes for state, places,
  models, needs, settings, agent, turn, queued input, output, campaign
  selection and actions. Map each action to a command, including
  `retry-fresh` to `retry --new-session` and `allow-tools` to
  `campaign allow-tools`. Map `agent-tools` to `campaign agent-tools`.
  Show both choices when starting or
  opening a campaign and in the header. Only commands change the message
  limit or set what is done with SysQ's readings.

Node has no `webbrowser.open`. Always print and flush the URL. Unless
`--no-browser` was given, try the OS default handler on the generated
loopback URL only, for example `ShellExecuteW` on Windows, `open` on
macOS or `xdg-open` where available on Linux. These facilities may be
absent on a managed machine. If opening fails, leave the server running
and tell the operator how to open the URL. If listening fails, explain
the error and keep the CLI usable.

### Other standard-library differences

Most remaining features have close equivalents. Keep the following
differences visible in tests.

| Python behavior | Node implementation |
| --- | --- |
| `sys`, `platform`, `socket.gethostname`, `os.environ`, `os.getpid` and exit | Use `process.versions.node`, `platform`, `arch`, `env`, `pid`, `argv`, `execPath`, `cwd()` and `node:os` for release and hostname. Set `process.exitCode` and drain streams before returning. |
| `pathlib`, `os.path`, `scandir`, `walk`, `shutil` and drive enumeration | Use `node:path`, `fs` or `fs/promises`, `readdir` with directory entries, `realpath`, `stat`, `lstat`, copy, rename, unlink and guarded recursive removal. Implement tilde expansion with `os.homedir`, Windows case normalization and A–Z drive tests. On 24.15.0 `path.win32.isAbsolute` accepted `\work`. The chooser must reject a rooted path missing a drive and test UNC paths separately. |
| UTF-8 text, binary files and stream errors | Use `Buffer` and explicit UTF-8. Use fatal `TextDecoder` with BOM handling chosen to match Python for input, settings and state. Use replacement decoding for noisy tool output. Match universal newline reads where Python uses text mode. Preserve raw bytes for hashes, captured streams and TOML edits. Python text writes can produce CRLF for JSON on Windows. Briefs, guides and ledger writes specify LF. Node needs explicit line endings. Test redirected streams, non-ASCII paths and legacy consoles. Python's `backslashreplace` has no automatic counterpart for a legacy encoding. |
| `dataclasses`, default factories, sets, tuples, `copy.deepcopy`, `math.isfinite` | Use typed records with fresh defaults, arrays, `Map`, `Set`, `structuredClone` and `Number.isFinite`. Validate at runtime. Use own keys or null-prototype maps for operator-supplied names. |
| `json` and strict integer checks | Use `JSON.parse` and `JSON.stringify`. Distinguish absent from null, arrays from objects and booleans from counts. JavaScript collapses `1.0` and `1` and rounds large integers. On 24.15.0 the reviver's `context.source` retained both `1.0` and `9007199254740993`. Check integer spelling where Python requires an integer and agree a safe range or retain exact values. Never rewrite rounded state. |
| `re`, `str.isprintable`, slicing, `splitlines` and sorting | Translate patterns to Unicode-aware `RegExp` with explicit flags, full-string checks and escaping. Reproduce Python's character categories and line separators where used. Count code points for size limits and excerpts. JavaScript string lengths count UTF-16 units. Sort ordinals numerically, even beyond 999. |
| `datetime`, `time`, `uuid`, `hashlib` | Format UTC `Date` values to seconds with `+00:00`. Use monotonic `performance.now()` for deadlines and `process.hrtime.bigint()` for test timing. Use `crypto.randomUUID` and `createHash` with SHA-256 over bytes. |
| Threads, events, futures, queues, context managers and interrupts | Use bounded asynchronous tasks, promises, a serialized completion queue, timers, `AbortController`, `try/finally` and `SIGINT` handling. Never block the event loop while awaiting a lock, process or browser decision. Use `worker_threads` for expensive synchronous work if measured delays require it. Cancellation must still end the tree. |

## What both programs would share

Share the files a person reads, the files a tool produces and the rules
for changing campaign state. Implement those rules twice. Neither program
should need the other's executable, source or package manager once built.

- Keep [pages](../../src/hammer/pages) and [bundle](../../src/hammer/bundle)
  as the single originals in the Python resource tree. Read them as data
  at Node build time. This keeps Python package data, the independence
  scan and the bundle's LF rules in place. Put TypeScript and its tests in `node/src`
  and `node/tests`, its builder under `tools/`, shared cases under
  `tests/cases/` and both outputs under `dist/`. Putting Node under
  `src/` would put it in the current zipapp even outside `src/hammer`.
- Reuse `view.html` (2,172 lines of markup, styles and script),
  `tutorial.html` (201 lines) and `hal.png` (104,857 bytes). Keep the
  nonce and version placeholders, draft behavior, request cards, 1.5-second
  polls and 3,000-line output window. Share one set of guides with separate
  launch examples and compatibility entries.
- Reuse all **670 lines** of bundle text. The five `SKILL.md` files are
  `clarify-artifact` (45), `write-for-agents` (81), `write-for-humans`
  (43), `hammer-coordinator` (136) and `hammer-pair` (81). Two identical
  108-line references, the 21-line MIT licence and 47-line
  `provenance.json` complete it. Refresh the first three skills only
  through the sync tool. Verify file digests and the source record and
  keep each skill under 15,000 characters. The last two supply role
  instructions directly, without frontmatter, even if never installed.
  The engine writes the full request guide to `guide.md` each turn.
  A resumed brief points back to it. The role's `method.md` is also
  refreshed, so `show --sent` can show today's referenced files alongside
  the historical brief.
- Duplicate the installer. Parse the limited frontmatter by hand. Preserve
  provider directories, environment overrides, scope and `--dest`. Copy
  the source licence where applicable. Match `.hammer-skills.json`
  (format `hammer skill installation`, version 1), slash-separated names
  and SHA-256 digests. Check all conflicts first. Honor explicit force for
  changed or foreign copies where allowed, never for links. Test junctions
  and nested links on Windows. Stage and verify beside the old directory,
  move the old copy aside and roll back a failed replacement or manifest
  update. Verify and uninstall across implementations.
- Share the **154 lines** in [fixtures](../../tests/fixtures). Copilot has
  86 lines of help and two six-line turns. Codex has four lines each for
  new and resumed turns and five for failure. Claude has nine, Antigravity
  four and Grok 11, 16 and three for new, cancelled and refused turns.
  Keep them byte-for-byte. Extract further examples currently embedded
  in Python tests into shared cases.

### Could one open the other's campaign?

**Yes, by design, once the interchange tests pass.** Support a stopped
campaign first on the same machine, with the same home, workspace,
account and installed tools. Stop all writers before switching. A copied
home does not move a provider's private sessions, make old absolute paths
valid or clear a foreign engine lock. Sharing a live home is a stronger
promise. Defer it until mixed processes have passed the lock and recovery
tests.

Resolve the script location from `__dirname` in the built file and
identify the repository root in source mode. A relative `HAMMER_HOME`
becomes absolute before a tool changes directory. Python also recognizes
a copied package and uses the personal home for a package in
`site-packages` or `dist-packages`. Keep ordinary data out of the workspace
and user profile. The default workspace offered by the page is the
launch directory.

Specify [the on-disk layout](../how-to-use.md#where-everything-is-kept)
down to file names, JSON types, required and optional fields, defaults,
ordering and when a reader may act. Each state file below carries
`version` 1 and the indicated `format`. This version is independent of HAL's.

| Location | Contract |
| --- | --- |
| Home and `campaigns/NAME/` | Each can hold `config.toml`. Campaign defaults, per-tool models and named profiles replace earlier entries. Roles and pair members override only the keys set. Resolve the role's own tool before the default and its own model before that tool's model. Read again each turn. |
| Campaign | `campaign.json` (`hammer campaign`) records name, absolute workspace, creation time and limits. Defaults for new campaigns are 7,200 seconds, four concurrent turns, full access unless `--restricted`, renewal after 40 turns or three compactions, 30 agent messages, and `decisions` set to `apply`. Preserve stored `allow_all_tools` and read a missing value as false. `engine.lock` (`hammer engine lock`) records PID, host and start. |
| `agents/NAME/` | `agent.json` (`hammer agent`) holds profile or role and pair set, counters, status, running and blocked records, session identity, provider, history and renewal. `stop.json` (`hammer stop request`) names a turn. Keep `ledger.md`, `guide.md`, optional `method.md` and `inbox/NNN.md`. |
| Agent's `turns/NNN/` | Preserve moved `input/NNN.md`, `brief.md`, `command.json` (`hammer turn command`), raw `output.jsonl`, `stderr.txt`, `result.json` (`hammer turn result`) and `requests.json` (`hammer turn requests`). A refused turn may lack command and output. Preserve requested and reported values separately. |
| Campaign work | `requests/NNN.json` (`hammer request`) holds sender, turn, request index, originating tool if any, fields, decision and notification state, and for a request SysQ was asked about the block as written and how it was read. `requests/state.json` (`hammer requests state`) holds the passed count, held messages and any unfinished `handoff` or `ending` of a shared task. `tasks/NAME.json` (`hammer task`) tracks assignment, current holder, tag, reports, positions, reminders and rounds. |

Refuse unknown formats or versions without changing the file. Specify
legacy defaults for missing limits, input counts, roles and session
providers. Keep counters monotonic, ordinals padded to at least three
digits and names subject to the same validation. Reserve input numbers
before publishing. Move all waiting input in order under the agent guard.
An idle agent with input appears queued. Retry restores matching input
numbers and release drops unfinished input. Both keep new input.

### What happens after a restart

Treat the order of writes as part of the file format. A turn can be
complete before its consequences have reached the next agent.

[The engine](../../src/hammer/engine.py) schedules at most one turn per agent
within the campaign limit. It writes a brief with guidance, current work
and input, marks the agent running, checks for refusal or a stop before
launch and records the command. It resumes by reported identity. A new
session may have a generated UUID if the provider accepts one. A change
of model alone keeps the session. A changed or unknown session provider,
a renewal request or either limit starts a fresh one with original
instructions, ledger, an index of earlier turns and the latest five in
full.

The result is authoritative. Store it before settling the agent and
handling requests. A successful process still needs a successful tool
result. Preserve all five outcomes, `completed`, `failed`, `interrupted`,
`timed-out` and `refused`. Even a completion blocks the agent if the
session is missing or a reported session or model disagrees. Keep the
reason separate from the outcome. On recovery, reapply an unsettled
result once. A begun turn without a result becomes interrupted, using
any output already captured when a command exists. Never rerun it
automatically.

### Agent tools and request recovery

Port [the server](../../src/hammer/mcp.py) as an entry point for one turn.
Keep the [tool names, inputs and answers](../mcp.md) compatible.
The AI tool launches it with the campaign, agent, turn and home. Reserve
standard output for UTF-8 JSON-RPC lines. Keep the definition local to
that turn and probe the options for both new and resumed sessions.
Read a missing `agent_tools` setting as `on` for both full and restricted
access. A turn can fall back to request blocks without
changing the campaign's access.

Keep the offer in `command.json`, the startup marker `mcp.started`, the
call log `calls.json` (`hammer tool calls`) and the result's `mcp_started`
flag. Take the campaign requests lock before the agent lock when checking
the running turn and recording a call. Use the agent lock to close the
turn. A lookup that releases the locks must check the turn again.

[The request channel](../../src/hammer/requests.py) processes accepted calls
before fenced `hammer-request` blocks in a completed, unblocked turn.
Use the same checks for both. A refused call takes no request number.
An identical retry or a block repeating a call makes no second request.
Preserve the limit of 100 calls and 20 requests, and the separate mapping
of reply blocks to request numbers. Ignore examples inside another fence.
Preserve the following rules.

- Only a coordinator can request `add-agent` or `assign`. All agents can
  `report`, `ask`, `answer` and `note`. Agent creation and operator
  questions wait for a decision. An approval cannot silently change another
  agent's shared role. A note goes to the sender's ledger.
- Deliver tagged inputs, check who owns a task or question and track who
  has been told. After one reminder, another missing report or question
  makes a task silent. Notify the assigner of silence or failure. A pair
  needs one writer and one reviewer. Agreement ends the task. A third
  request for changes sends both positions back to the assigner.
- Count agent messages, hold excess deliveries in order and let the
  operator reset the count with `request carry-on`. Zero holds all counted
  messages. Preserve the exemptions for operator responses. Write the
  per-turn request numbers last. Recover by sender, turn and request index,
  using the delivery tags and ledger markers to avoid repeating work.

An assignment to `role: peer-writer` waits on the campaign's list. Save
the chosen writer, its input number and the message count in one write
before queueing the input, so either program can finish a handoff the
other began and neither chooses again. Keep request order, one turn for
each task and the rule that only tasks marked `parallel: yes` overlap.
Share the cases of `SharedTests` in `tests/test_requests.py`.

For a completed turn that made no request by tool or block and owes no
task report, share the
English promise cases in `tests/test_requests.py`. Prefer missing a
promise to spending a turn on a doubtful match. Keep the neutral status
and skip the follow-up while the sender has a request in `waiting`,
`deciding` or `suggested`, or another agent still owes it an answer.
Otherwise a match queues one counted input tagged
`[hammer follow-up, turn N]`. Never follow up on a turn that received
one. Preserve `promise`, `follow_up_held` and
`follow_up_to` in the turn's `requests.json` when present. Compare
`request_status` in both programs' turn JSON, including the neutral
status for wording the rule misses and `missed` for a follow-up that
elicits no request. This check uses no SysQ turn.

**Replay needs more tests before promising exactly-once delivery.**
The repeat tests cover a missing turn marker, a recorded result whose
requests have yet to be read, a writer's report carried out a second time
and a `carry-on` stopped between queuing a message and striking it off
the held list. The last two were gaps this study found: a repeated report
opened a second round, and `carry_on` cleared the held list before it
delivered. Both are fixed in Python, with those tests. One limit remains:
`_seen`, which keeps an input from being queued twice, looks only in the
inbox and the agent's last five turns. Interrupt each write deliberately,
agree the recovery behavior, and hold both implementations to the same
cases before qualifying interchange.

### hammer's own agent, SysQ

SysQ was built after this study was written, and this section and the
counts above were added for it. **It adds no new demand on the operating
system.** SysQ's turns are ordinary turns, so the locks, the process tree
and the server need nothing more. The cost is in the request channel,
where it roughly doubles the rules a port must reproduce exactly:
`requests.py` grew from 879 to 1,426 lines and its tests from 35 to 65.

What it does: when a request block's form is wrong, or a completed turn
owed a report and made none, hammer asks an agent of its own what the
sender meant, and takes the answer only if it passes fixed checks.
[How hammer works](../how-it-works.md#when-hammer-cannot-read-a-request)
walks through it with real records. A Node program must match the
following, and each item needs shared cases.

**Names and the setting.**

- The agent's name and its role are both `sys-q`. Prose, the page and
  messages call it `SysQ`. Keep the two constants apart: `sys-q` is the
  folder `agents/sys-q/`, the argument in commands and the TOML table
  `[roles.sys-q]`; `SysQ` never appears in a path or a key.
- Refuse `sys-q` as the name of an operator's agent and as its role, in
  `agent add`, in the page's form and in an `add-agent` request. Offer
  the other five roles only. An agent is hammer's own only when its name
  **and** its role are `sys-q`. A campaign that already holds an
  operator's agent of that name keeps it, and hammer then asks nothing
  there and says why.
- `campaign.json` gains the setting `decisions`: `off`, `suggest` or
  `apply`. A campaign written before it has none and reads as `apply`.
  `campaign new --decisions` and `campaign decisions NAME VALUE` set it.
  No page action does.
- The configuration template gains `[roles.sys-q]` under a comment line.
  The TOML editor must keep that comment and accept the hyphenated bare
  key, as it already must for `coordinator-reviewer`.

**Two kinds of refusal.** Python raises `Unclear`, a subclass of the
store's error, for a fault of form, and the plain error for a request
the sender may not make. In TypeScript return a tagged result or throw
two classes, and never decide by matching message text. Which fault is
which is part of the contract. Unclear: an unreadable block, a missing
or unknown kind, a header the kind lacks or does not have, missing text,
an unknown role, a malformed task name, both or neither of `to` and
`pair`, an agent or task that does not exist, an outcome the task does
not take, and an answer to what is not a question put to the sender.
Everything else is refused at once. The messages are contract too: each
goes into SysQ's brief and into the agent's next brief word for word.

**Records.** The format number of a request stays 1, so pin these in
the schema both programs validate against.

| Where | What is new |
| --- | --- |
| `requests/NNN.json` | States `deciding` (SysQ is asked), `suggested` (a reading waits for the operator) and `nothing` (a report was looked for and not found). `written` holds the block as the agent wrote it. `missing` names the task of a report that was owed; such a request has `index` null, because no block stands for it. `interpreted` holds `by`, `turn`, `taken`, `why`, the `original` kind, fields and text, a `reading` that was set aside, and `applied_by` when the operator applied it. |
| A turn's `requests.json` | `looked_for`, the numbers of the requests made for reports the turn owed. SysQ's own turns write an empty list of requests. |
| `agents/sys-q/` | An ordinary agent directory. Its inbox holds one input for each agent's turn hammer could not read, which begins `[hammer decision, AGENT turn N]`. |
| `request list --json`, the page's state | `suggested`, `deciding` and `decisions`; each agent has `system`; the state names `sys-q` and `SysQ`. |

A program that predates SysQ does not know these states and fields, and
the format number does not tell it so. Build the port from this tree, and put a campaign with a
request in each new state into the interchange tests.

**What hammer sends.** The input queued for SysQ, and the brief of its
turn, are built from fixed sentences, the sender's allowed kinds, the
campaign's names and the sender's whole reply. Both programs should
produce the same bytes for the same campaign, because the brief is the
whole of what the model is told and a difference is a difference in
behavior. Two details are easy to lose:

- The reply and the block are quoted inside a fence one backtick longer
  than the longest run of backticks in them, and never shorter than
  three.
- The brief is whole at every turn. It includes the operator's notes
  from SysQ's ledger under their own heading, and no guide or skill
  file is written for SysQ.

**How the engine runs it.** For hammer's own agent the engine starts the
tool in the agent's directory and not in the workspace, never resumes,
never renews, grants no extra directory and never passes the option that
lets tools act without asking, whatever the campaign says. An engine
limited to some agents, as `ask` uses, asks SysQ only if `sys-q` is
among them. The operator cannot queue input for it; a note is allowed.

**Reading the answer.** SysQ answers with fenced blocks tagged
`hammer-decision`. Use one block reader for both tags. Apply the checks
in Python's order, since the first that fails supplies the recorded
reason: an answer exists for the request's number; it can be read; the
verdict is `repair`; the request it gives passes the sender's own
checks; for an owed report it is a report on that task or a question;
otherwise it keeps the written kind where that was a known kind; each
name in `to`, `pair`, `task`, `name`, `set`, `tool`, `model` and
`question` is written in the sender's reply; and each non-empty line of
its text is a whole line of the reply, compared without the marks that
set a line in a list, in bold, in code, under a heading or in a
quotation. A part of a line does not pass.

The last two checks compare normalized text, and JavaScript's defaults
differ from Python's in every function they use. Write each by hand and
pin it with shared cases:

| Python | What it does | Where JavaScript differs |
| --- | --- | --- |
| `str.lower()` then `re.sub(r"[^a-z0-9]+", " ", ...)` | Reduces a name and the reply to lower-case ASCII words | `toLowerCase()` agrees on ASCII; test letters whose lower case is or contains an ASCII letter, such as the Kelvin sign and dotted capital I |
| `str.split()` with no argument | Collapses whitespace | Python also splits on U+001C to U+001F and not on U+FEFF; `\s` is the reverse |
| `re.sub(r"^\s*(?:[-+*]\|\d+[.)])\s+", "", line)` then removal of `*`, `_`, a backtick, `#` and `>` | Takes the list marker and the marks of emphasis from a line of the reply and of SysQ's text before the two are compared | Python's `\s` and `\d` match every Unicode space and decimal digit in text; JavaScript's `\d` matches `0` to `9` only, and its `\s` differs as in the row above |
| `str.splitlines()` | Splits the reply and SysQ's text into lines | It also splits on vertical tab, form feed, U+001C to U+001E, U+0085, U+2028 and U+2029; `split(/\r?\n/)` does not |
| `str.isascii()` and `str.isdigit()` on the number of a request or a question | Accepts plain digits only | Use `/^[0-9]+$/`. `isdigit` alone accepts a superscript two, which then fails to convert; that stopped the Python engine until this section was written, and `NumberTests` now holds it |

**Order of writes.** These steps extend
[What happens after a restart](#what-happens-after-a-restart), and each
must be repeatable:

1. Record the request as `deciding`, then queue SysQ's input once for
   that agent's turn, found again by its tag.
2. Hold back the check of what the turn owed, and hammer's answer to the
   agent, until none of the turn's requests is `deciding` or
   `suggested`.
3. When SysQ's turn ends, record the reading in the request before
   carrying it out. A request found `accepted` with a reading when the
   turn is read again is finished, not read again.
4. A turn of SysQ that did not complete, a blocked SysQ and a campaign
   switched to `off` meanwhile end every request that waited as it would
   have ended without SysQ: refused with the first reason, or `nothing`
   followed by the usual reminder.
5. A reading of new work is `suggested` in every setting. `request
   apply` checks the reading again before acting, and `request keep`
   ends the request as written. Both then run the held-back check.
6. A task reminded in a turn is not marked silent when that same turn is
   read again. Python had this wrong until SysQ's tests found it.

**Commands and the page.** The command table gains `campaign decisions`,
`request apply` and `request keep`, which makes 32 actions in the six
groups, and `--decisions` on `campaign new`. The page gains the actions
`apply` and `keep`, 15 in all, each mapped to its command. `status`,
`request list` and `request show` print the reading, its reason and the
block as written. The shared page already holds SysQ's label, cards and
steering, and needs only the state fields above.

**Tests and live checks.** Turn the 28 tests of `SysQTests`,
`KeptNameTests`, `SysQCommandTests`, `OwedTwiceTests` and `NumberTests`
into shared cases first: they script the agents' replies and SysQ's answers, so the
same JSON can drive both programs. The Node stand-in tool needs the same
rule as Python's, that `sys-q` says only what its script gives it. The
live scenario `decisions` adds one campaign for each tool and one with
mixed tools, 12 or 13 turns each.

Allow **1,000 to 1,500 more lines** for all of this, most of it in stage
5 of [the work in order](#the-work-in-order). Python took 1,384: 649 in
the program, 152 in the live check and 583 in tests.

## How to keep the two the same

Make a change to behavior one change to the repository. Start with a
shared failing case, implement both sides, then update the common guides
and release both builds together. Keep language-specific tests for the
details that cannot be observed from a command. A versioned format change
needs readers, migration tests and a refusal path for older programs before
either writer uses it.

1. Give each suite a small runner for the same JSON cases. Specify initial
   files, environment, working directory, arguments, stdin, scripted tool
   records, expected status, stdout, stderr and resulting files. Run each
   distribution alone. Compare parsed JSON, ordered arrays and stable
   messages. Normalize only specified differences such as root paths,
   clocks, PIDs, generated IDs and interpreter diagnostics. Match IDs
   consistently across files. Compare edited TOML and installed bytes
   exactly. Test refusals by proving the old bytes remain.
2. Provide a real Node stand-in child so the Node suite needs no Python.
   Reuse the brief directives, per-turn scripts and recorded streams.
   Inject the probe and command at the engine boundary as the Python tests
   do. For packaged CLI tests, put disposable stand-ins on an isolated
   search path. Test native executables and shims separately. Keep the
   production program free of test-only switches.
3. On a development host with both runtimes, create, queue and run with
   one, then read, resume, retry, approve, renew and recover with the other.
   Reverse the order. Race six senders with a consumer, two engines with
   one stale record and two changes based on one old value. Kill the holder
   during each write and verify input numbers, task rounds and child PIDs.
4. Drive both HTTP servers with the same requests and compare their JSON
   with the matching CLI results. Assert every action has a command and
   first-run help lists it. Repeat browser checks for drafts, keyboard
   use, long output, settings and request approvals against both builds.
   The existing Chrome checks use a driver outside the suite.
5. Run from a clean folder without the checkout, the other interpreter
   or a package installation. Check version, doctor, home, skill digests,
   picture and tutorial. Keep `test_independence.py` intact and add a
   corresponding Node import and artifact check. A source scan alone
   cannot prove either distribution runs independently.

### Cost of live checks

Budget **about 230 to 242 real turns per implementation**, or **460 to
484 for both**, for one successful pass with all five tools. These are
estimates from the intended exchanges in [live_check.py](../../tools/live_check.py).

| Scenario | Calculation | Turns |
| --- | --- | ---: |
| Alone | Each tool recalls a word in a second turn. | 10 |
| Together | Five agents take two turns each in one campaign, up to four at once by default. | 10 |
| Relay | Each of five handoffs uses a writer and a reviewer. The script carries the reply. | 10 |
| Promises | Each tool answers an ordinary question, promises a reviewer and makes the request after one follow-up. | 15 |
| Requests | Each tool runs its own campaign with a coordinator, checker, writer, reviewer and approved helper. Allow 13 or 14 turns per campaign. | 65–70 |
| Mixed | The same request sequence runs once more with the five seats on different tools. | 13–14 |
| Decisions | Each tool runs a campaign with a coordinator, three agents told to make one mistake each, and SysQ; one more campaign puts the seats on different tools. Allow 12 or 13 turns for each of the six. | 72–78 |
| Pair | Each tool's coordinator is asked for a pair in one campaign as its first turn and in another as its second. | 15 |
| Tools | Each tool's coordinator takes two turns with restricted access and two with full access. | 20 |

The first run of each request campaign takes one coordinator turn,
one checker turn for two reports, four turns for two pair rounds and
one or two coordinator turns to receive the results, depending on
batching. Approval and an operator answer lead to three more turns
to assign, report and receive the helper's task. A question between
agents takes three turns to ask, answer and record the answer.

A decisions campaign takes five coordinator turns, five turns of the
three agents and two or three turns of SysQ, which reads two agents'
replies in one turn when they end together. The six campaigns of the
Python run recorded in the [compatibility record](../compatibility.rst)
took 64 to 198 seconds each.

Unready tools and failures can shorten the run. Extra requests, reminders,
model coverage and retries can increase it. The script defaults to ten
minutes **per turn**. This gives neither a wall-clock estimate nor a price.
Both runs use real accounts and quotas. Run the affected scenarios when
an adapter changes and the full matrix before a supported release. Record
tool, model, permissions, OS and interpreter alongside the result.

The [compatibility record](../compatibility.rst) documents Windows 11 Python
runs with Copilot 1.0.125, Claude Code 2.1.358, Codex 0.180.0,
Antigravity 1.6.7 and Grok 1.0.122. The [plan](plans/001-peer-runtime/00-peer-runtime.md)
also reports live assignment and reporting on all five. The earlier
scripted relays prove a different interaction. Neither establishes Node
support or a live pair changing files.

For later changes, allow roughly twice the implementation and review
work for a change to the engine, store or providers, plus the comparison
runs. A page-only edit or copied skill refresh is made once and checked
twice. A change to the file format can cost more than twice as much because
it needs both directions of interchange and interruption tests. These are
planning allowances, not measurements of developer time.

## The work in order

Decide whether to proceed after the first stage. The estimates count new
handwritten program, tool and test lines together, excluding copied assets,
generated JavaScript and documentation. They assume five current adapters,
one shared page and bundle, a reader covering hammer's accepted TOML, one
local home and no new features. The 18,700 existing Python lines are the
baseline. The extra work is chiefly the OS bindings, parser, packaging
and comparisons between runtimes.

| Stage | Deliverable and check | New lines |
| --- | --- | ---: |
| 1. Prove the OS calls. | Demonstrate mixed guard ownership, suspended launch, helpers, timeout, stop, abrupt engine death, refused jobs and exclusive loopback binding on managed Windows. Repeat group and lock checks on POSIX before claiming it. Stop if the required guarantees cannot be met. | 2,000–3,000 |
| 2. Ship a small independent command. | Build the single file with version, resources, home lookup and a shared case runner. Run it outside the checkout, compare bytes and check an old interpreter's refusal. | 1,000–2,000 |
| 3. Open a home safely. | Deliver TOML reading and editing, campaigns, roles, inboxes, guards and skill installation. Pass byte comparisons, old-file, conflict, junction, rollback and concurrent writer cases. | 4,000–6,000 |
| 4. Run one turn. | Deliver the probes, listings, command builders, child runner and both record readers. Replay every fixture and test arguments, partial records and failed starts with the stand-in. | 2,000–3,000 |
| 5. Continue a campaign. | Deliver scheduling, renewal, recovery, request decisions, limits, pairs and SysQ with its checks. Pass interruption and interchange cases with both programs starting the work in turn, a request in each state among them. | 3,800–6,000 |
| 6. Complete the operator commands and server. | Deliver all help, short and explicit commands, plan monitoring, browser launch and page APIs. Pass CLI, HTTP, browser and action-to-command checks. | 3,100–5,200 |
| 7. Qualify both releases. | Finish the live driver, clean-machine checks and release comparisons. Run the suites and live matrix, update the guides and record evidence for each build. | 1,100–1,300 |

## Decisions before starting

Proceed only if the first two decisions have a workable answer and the
owner can maintain both versions.

| Decision | Recommendation |
| --- | --- |
| Which machines count? | Obtain the allowed Node build and policy for each target. Start with Windows x64 and a writable program directory. Verify loopback, desktop opening, shims and system utilities there. Keep other platforms unverified until exercised. |
| May hammer use experimental FFI? | Permit only built-in access to system libraries after the trial succeeds. If unavailable, defer full parity. A native add-on would change the dependency rule and distribution. A new lock protocol would require changing Python and excluding older writers. |
| How much configuration and campaign compatibility? | Preserve accepted TOML and version 1 records. Support stopped handover first. Resolve replay gaps jointly. Require separate proof for mixed live writers and network storage. |
| Which development dependencies? | Allow the compiler and Node declarations for development only. Keep runtime and tests free of packages and distribute one script. |
| Who carries later changes? | Require both implementations, shared cases and both compatibility records in each release. If that recurring work cannot be funded, keep one supported runtime. |

All 362 Python tests of the tree this study read passed on Windows with
3.12.10 and 3.13.12 outside a restricted sandbox. In the sandbox the simulated job-refusal test left
a helper running and its output file open. The cause was not isolated.
One repeat also stalled waiting for another engine in an `ask` test before
a complete rerun passed. Include both cases in the target trial.

The tree has since grown to 484 tests with SysQ and the corrections a
later review led to. They pass on Windows with 3.12.10 and 3.13.12.

Python 3.14, Node 26 execution, managed-machine policy, POSIX behavior,
cross-runtime recovery, browser behavior and real AI turns through Node
remain unverified here. No evidence yet establishes the time or account
cost of a full live pass, a real file-changing pair or how often tools
report compactions in headless use.
